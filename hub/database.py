import json
import os
import sqlite3
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HUB_DIRECTORY = Path(__file__).resolve().parent
DATA_DIRECTORY = Path(os.getenv("MONITORING_DATA_DIR", str(HUB_DIRECTORY)))


def get_database_path() -> Path:
    return DATA_DIRECTORY / "monitoring.db"


class Database:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else get_database_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self.path, timeout=30)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._initialize()

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _initialize(self) -> None:
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                username TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'operator',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS laboratories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            );

            CREATE TABLE IF NOT EXISTS lab_rows (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                laboratory_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                UNIQUE(laboratory_id, name),
                FOREIGN KEY(laboratory_id) REFERENCES laboratories(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS pcs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                laboratory_id INTEGER NOT NULL,
                row_id INTEGER,
                name TEXT NOT NULL,
                online INTEGER NOT NULL DEFAULT 0,
                last_seen TEXT,
                UNIQUE(laboratory_id, name),
                FOREIGN KEY(laboratory_id) REFERENCES laboratories(id) ON DELETE CASCADE,
                FOREIGN KEY(row_id) REFERENCES lab_rows(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS recipients (
                channel TEXT NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY(channel, value)
            );

            CREATE TABLE IF NOT EXISTS log_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL,
                category TEXT NOT NULL,
                pc_name TEXT,
                lab_name TEXT,
                device_name TEXT,
                action TEXT,
                message TEXT NOT NULL,
                details TEXT,
                delivered INTEGER,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS alert_deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                log_entry_id INTEGER,
                channel TEXT NOT NULL,
                destination TEXT,
                success INTEGER NOT NULL,
                error_message TEXT,
                sent_at TEXT NOT NULL,
                FOREIGN KEY(log_entry_id) REFERENCES log_entries(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_log_entries_created_at
                ON log_entries(created_at);
            CREATE INDEX IF NOT EXISTS idx_log_entries_pc_name
                ON log_entries(pc_name);
            CREATE INDEX IF NOT EXISTS idx_log_entries_level
                ON log_entries(level);
            CREATE INDEX IF NOT EXISTS idx_pcs_laboratory
                ON pcs(laboratory_id);
            """
        )
        self._connection.commit()

    def get_setting(self, key: str, default: str | None = None) -> str | None:
        row = self._connection.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return default
        return str(row["value"])

    def set_setting(self, key: str, value: str) -> None:
        self._connection.execute(
            """
            INSERT INTO settings(key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        self._connection.commit()

    def migrate_json(self, json_path: str | Path, importer: str) -> bool:
        path = Path(json_path)
        marker = f"migrated_json:{path}"
        if self.get_setting(marker) == "1":
            return False
        if not path.exists():
            self.set_setting(marker, "1")
            return False

        try:
            data: Any = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return False

        with self._connection:
            if importer == "laboratories" and isinstance(data, dict):
                for lab_name, rows in data.items():
                    if not isinstance(lab_name, str) or not isinstance(rows, dict):
                        continue
                    lab_id = self._insert_laboratory(lab_name)
                    for row_name, pcs in rows.items():
                        if not isinstance(row_name, str) or not isinstance(pcs, list):
                            continue
                        row_id = self._insert_row(lab_id, row_name)
                        for pc_name in pcs:
                            if isinstance(pc_name, str):
                                self._insert_pc(lab_id, row_id, pc_name)
            elif importer == "users" and isinstance(data, dict):
                timestamp = _utc_now()
                for username, password_hash in data.items():
                    if isinstance(username, str) and isinstance(password_hash, str):
                        self._connection.execute(
                            """
                            INSERT OR IGNORE INTO users(
                                username, password_hash, role, updated_at
                            ) VALUES (?, ?, 'operator', ?)
                            """,
                            (username, password_hash, timestamp),
                        )
            elif importer == "preferences" and isinstance(data, dict):
                for key, value in data.items():
                    if isinstance(key, str):
                        self.set_setting(f"ui.{key}", str(value))
        self.set_setting(marker, "1")
        return True

    def _insert_laboratory(self, name: str) -> int:
        self._connection.execute(
            "INSERT OR IGNORE INTO laboratories(name) VALUES (?)", (name,)
        )
        row = self._connection.execute(
            "SELECT id FROM laboratories WHERE name = ?", (name,)
        ).fetchone()
        if row is None:
            raise RuntimeError(f"No se pudo crear el laboratorio {name}")
        return int(row["id"])

    def _insert_row(self, laboratory_id: int, name: str) -> int:
        self._connection.execute(
            "INSERT OR IGNORE INTO lab_rows(laboratory_id, name) VALUES (?, ?)",
            (laboratory_id, name),
        )
        row = self._connection.execute(
            "SELECT id FROM lab_rows WHERE laboratory_id = ? AND name = ?",
            (laboratory_id, name),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"No se pudo crear la fila {name}")
        return int(row["id"])

    def _insert_pc(self, laboratory_id: int, row_id: int, name: str) -> None:
        self._connection.execute(
            """
            INSERT OR IGNORE INTO pcs(laboratory_id, row_id, name)
            VALUES (?, ?, ?)
            """,
            (laboratory_id, row_id, name),
        )

    def list_recipients(self, channel: str) -> tuple[str, ...]:
        rows = self._connection.execute(
            "SELECT value FROM recipients WHERE channel = ? ORDER BY value",
            (channel,),
        ).fetchall()
        return tuple(str(row["value"]) for row in rows)

    def replace_recipients(self, channel: str, values: Iterable[str]) -> None:
        with self._connection:
            self._connection.execute(
                "DELETE FROM recipients WHERE channel = ?", (channel,)
            )
            self._connection.executemany(
                "INSERT OR IGNORE INTO recipients(channel, value) VALUES (?, ?)",
                ((channel, value) for value in values),
            )

    def migrate_recipients(self, json_path: str | Path) -> bool:
        path = Path(json_path)
        if self.get_setting("recipients.migrated") == "1":
            return False
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                data = {}
            if isinstance(data, dict):
                email = data.get("email", [])
                telegram = data.get("telegram", [])
                if isinstance(email, list):
                    self.replace_recipients(
                        "email",
                        (value for value in email if isinstance(value, str)),
                    )
                if isinstance(telegram, list):
                    self.replace_recipients(
                        "telegram",
                        (value for value in telegram if isinstance(value, str)),
                    )
        self.set_setting("recipients.migrated", "1")
        return True

    def get_users(self) -> dict[str, str]:
        rows = self._connection.execute(
            "SELECT username, password_hash FROM users ORDER BY username"
        ).fetchall()
        return {str(row["username"]): str(row["password_hash"]) for row in rows}

    def set_users(self, users: dict[str, str]) -> None:
        timestamp = _utc_now()
        with self._connection:
            existing = {
                str(row["username"])
                for row in self._connection.execute("SELECT username FROM users")
            }
            incoming = set(users)
            for username in existing - incoming:
                self._connection.execute(
                    "DELETE FROM users WHERE username = ?", (username,)
                )
            for username, password_hash in users.items():
                self._connection.execute(
                    """
                    INSERT INTO users(username, password_hash, role, updated_at)
                    VALUES (?, ?, 'operator', ?)
                    ON CONFLICT(username) DO UPDATE SET
                        password_hash = excluded.password_hash,
                        updated_at = excluded.updated_at
                    """,
                    (username, password_hash, timestamp),
                )

    def get_laboratories(self) -> dict[str, dict[str, list[str]]]:
        laboratories: dict[str, dict[str, list[str]]] = {}
        lab_rows = self._connection.execute(
            "SELECT id, name FROM laboratories ORDER BY name"
        ).fetchall()
        for lab in lab_rows:
            lab_id = int(lab["id"])
            rows: dict[str, list[str]] = {}
            for row in self._connection.execute(
                "SELECT id, name FROM lab_rows WHERE laboratory_id = ? ORDER BY name",
                (lab_id,),
            ):
                row_id = int(row["id"])
                pc_rows = self._connection.execute(
                    "SELECT name FROM pcs WHERE row_id = ? ORDER BY name",
                    (row_id,),
                ).fetchall()
                rows[str(row["name"])] = [str(pc["name"]) for pc in pc_rows]
            laboratories[str(lab["name"])] = rows
        return laboratories

    def set_laboratories(self, laboratories: dict[str, dict[str, list[str]]]) -> None:
        with self._connection:
            incoming_labs = set(laboratories)
            existing_labs = {
                str(row["name"])
                for row in self._connection.execute("SELECT name FROM laboratories")
            }
            for lab_name in existing_labs - incoming_labs:
                self._connection.execute(
                    "DELETE FROM laboratories WHERE name = ?", (lab_name,)
                )
            for lab_name, rows in laboratories.items():
                lab_id = self._insert_laboratory(lab_name)
                incoming_rows = set(rows)
                existing_rows = {
                    str(row["name"])
                    for row in self._connection.execute(
                        "SELECT name FROM lab_rows WHERE laboratory_id = ?",
                        (lab_id,),
                    )
                }
                for row_name in existing_rows - incoming_rows:
                    self._connection.execute(
                        "DELETE FROM lab_rows WHERE laboratory_id = ? AND name = ?",
                        (lab_id, row_name),
                    )
                for row_name, pcs in rows.items():
                    row_id = self._insert_row(lab_id, row_name)
                    incoming_pcs = set(pcs)
                    existing_pcs = {
                        str(pc["name"])
                        for pc in self._connection.execute(
                            "SELECT name FROM pcs WHERE laboratory_id = ? AND row_id = ?",
                            (lab_id, row_id),
                        )
                    }
                    for pc_name in existing_pcs - incoming_pcs:
                        self._connection.execute(
                            "DELETE FROM pcs WHERE laboratory_id = ? AND row_id = ? AND name = ?",
                            (lab_id, row_id, pc_name),
                        )
                    for pc_name in pcs:
                        self._insert_pc(lab_id, row_id, pc_name)

    def ensure_discovered_pc(self, pc_name: str) -> None:
        pc_name = pc_name.strip().upper()
        if not pc_name:
            return
        with self._connection:
            existing = self._connection.execute(
                "SELECT 1 FROM pcs WHERE name = ? LIMIT 1", (pc_name,)
            ).fetchone()
            if existing is not None:
                return
            lab_id = self._insert_laboratory("DETECTADAS")
            row_id = self._insert_row(lab_id, "SIN ASIGNAR")
            self._insert_pc(lab_id, row_id, pc_name)

    def set_pc_online(self, pc_name: str, online: bool) -> None:
        pc_name = pc_name.strip().upper()
        if not pc_name:
            return
        with self._connection:
            self._connection.execute(
                """
                UPDATE pcs
                SET online = ?, last_seen = ?
                WHERE name = ?
                """,
                (int(online), _utc_now() if online else None, pc_name),
            )

    def add_log(
        self,
        *,
        level: str,
        category: str,
        message: str,
        pc_name: str | None = None,
        lab_name: str | None = None,
        device_name: str | None = None,
        action: str | None = None,
        details: str | None = None,
        delivered: bool | None = None,
    ) -> int:
        cursor = self._connection.execute(
            """
            INSERT INTO log_entries(
                level, category, pc_name, lab_name, device_name,
                action, message, details, delivered, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                level,
                category,
                pc_name,
                lab_name,
                device_name,
                action,
                message,
                details,
                None if delivered is None else int(delivered),
                _utc_now(),
            ),
        )
        self._connection.commit()
        lastrowid = cursor.lastrowid
        return int(lastrowid) if lastrowid is not None else 0

    def list_logs(self, limit: int = 200) -> list[dict[str, object]]:
        rows = self._connection.execute(
            """
            SELECT * FROM log_entries
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def list_logs_after(self, last_id: int, limit: int = 200) -> list[dict[str, object]]:
        rows = self._connection.execute(
            """
            SELECT * FROM log_entries
            WHERE id > ?
            ORDER BY id
            LIMIT ?
            """,
            (last_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def list_online_pcs(self) -> set[str]:
        rows = self._connection.execute(
            "SELECT name FROM pcs WHERE online = 1"
        ).fetchall()
        return {str(row["name"]) for row in rows}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
