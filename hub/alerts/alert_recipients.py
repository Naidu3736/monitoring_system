import re
from collections.abc import Iterable
from pathlib import Path

from hub.database import DATA_DIRECTORY, Database

ALERT_RECIPIENTS_FILE = DATA_DIRECTORY / ".alert_recipients.json"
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


def load_recipients(path: Path = ALERT_RECIPIENTS_FILE) -> tuple[str, ...]:
    del path
    with Database() as database:
        if not database.get_setting("recipients.migrated") == "1":
            database.migrate_recipients(ALERT_RECIPIENTS_FILE)
        values = database.list_recipients(_EMAIL_KEY)
    return tuple(parse_recipients(values))


def load_chat_ids(path: Path = ALERT_RECIPIENTS_FILE) -> tuple[str, ...]:
    del path
    with Database() as database:
        if not database.get_setting("recipients.migrated") == "1":
            database.migrate_recipients(ALERT_RECIPIENTS_FILE)
        values = database.list_recipients(_TELEGRAM_KEY)
    return tuple(parse_chat_ids(values))


def save_recipients(
    recipients: Iterable[str],
    path: Path = ALERT_RECIPIENTS_FILE,
) -> None:
    del path
    with Database() as database:
        database.replace_recipients(_EMAIL_KEY, parse_recipients(recipients))


def save_chat_ids(
    chat_ids: Iterable[str],
    path: Path = ALERT_RECIPIENTS_FILE,
) -> None:
    del path
    with Database() as database:
        database.replace_recipients(_TELEGRAM_KEY, parse_chat_ids(chat_ids))
