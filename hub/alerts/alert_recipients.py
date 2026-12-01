import json
import os
import re
import tempfile
from collections.abc import Iterable
from pathlib import Path

_HUB_DIRECTORY = Path(__file__).parents[1]
_DATA_DIRECTORY = Path(os.getenv("MONITORING_DATA_DIR", str(_HUB_DIRECTORY)))
ALERT_RECIPIENTS_FILE = _DATA_DIRECTORY / ".alert_recipients.json"
_EMAIL_KEY = "email"
_TELEGRAM_KEY = "telegram"


def parse_recipients(values: str | Iterable[str]) -> tuple[str, ...]:
    candidates = re.split(r"[,;]", values) if isinstance(values, str) else values
    recipients: list[str] = []
    seen: set[str] = set()

    for candidate in candidates:
        address = candidate.strip()
        if not address:
            continue
        if not re.fullmatch(r"[^@\s]+@[^@\s]+", address):
            raise ValueError(f"Dirección de correo inválida: {address}")
        if address.casefold() not in seen:
            seen.add(address.casefold())
            recipients.append(address)

    return tuple(recipients)


def parse_chat_ids(values: str | Iterable[str]) -> tuple[str, ...]:
    candidates = values.splitlines() if isinstance(values, str) else values
    chat_ids: list[str] = []
    seen: set[str] = set()

    for candidate in candidates:
        chat_id = candidate.strip()
        if not chat_id:
            continue
        if any(character.isspace() for character in chat_id):
            raise ValueError(f"Chat ID inválido: {chat_id}")
        if chat_id.casefold() not in seen:
            seen.add(chat_id.casefold())
            chat_ids.append(chat_id)

    return tuple(chat_ids)


def _load_store(path: Path) -> dict[str, list[str]]:
    if not path.exists():
        return {_EMAIL_KEY: [], _TELEGRAM_KEY: []}

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Archivo de destinatarios inválido: {path}") from error

    if not isinstance(data, dict):
        raise RuntimeError(f"El archivo de destinatarios debe ser un objeto: {path}")

    email = data.get(_EMAIL_KEY, [])
    telegram = data.get(_TELEGRAM_KEY, [])
    if not all(
        isinstance(values, list) and all(isinstance(value, str) for value in values)
        for values in (email, telegram)
    ):
        raise RuntimeError(
            f"El archivo de destinatarios tiene listas inválidas: {path}"
        )

    return {
        _EMAIL_KEY: list(parse_recipients(email)),
        _TELEGRAM_KEY: list(parse_chat_ids(telegram)),
    }


def load_recipients(path: Path = ALERT_RECIPIENTS_FILE) -> tuple[str, ...]:
    return tuple(_load_store(path)[_EMAIL_KEY])


def load_chat_ids(path: Path = ALERT_RECIPIENTS_FILE) -> tuple[str, ...]:
    return tuple(_load_store(path)[_TELEGRAM_KEY])


def _write_store(store: dict[str, list[str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(store, temporary_file, indent=2)
            temporary_file.write("\n")

        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _save_values(key: str, values: Iterable[str], path: Path) -> None:
    store = _load_store(path)
    store[key] = list(values)
    _write_store(store, path)


def save_recipients(
    recipients: Iterable[str],
    path: Path = ALERT_RECIPIENTS_FILE,
) -> None:
    _save_values(_EMAIL_KEY, parse_recipients(recipients), path)


def save_chat_ids(
    chat_ids: Iterable[str],
    path: Path = ALERT_RECIPIENTS_FILE,
) -> None:
    _save_values(_TELEGRAM_KEY, parse_chat_ids(chat_ids), path)
