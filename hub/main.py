import logging
import os
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from dotenv import dotenv_values, load_dotenv
from hub.alerts.alert import Alert
from hub.alerts.alert_manager import AlertManager
from hub.alerts.email_alert import EmailAlert
from hub.alerts.telegram_alert import TelegramAlert
from hub.server.server import Server


@dataclass(frozen=True)
class TelegramConfig:
    token: str


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    username: str
    password: str
    sender: str
    use_tls: bool


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    log_file: str | None
    lab_name: str
    telegram: TelegramConfig | None
    smtp: SmtpConfig | None


def _load_telegram() -> TelegramConfig | None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")

    if not token:
        return None
    return TelegramConfig(token=token)


def _load_smtp() -> SmtpConfig | None:
    host = os.getenv("SMTP_HOST")
    port = os.getenv("SMTP_PORT")
    username = os.getenv("SMTP_USERNAME")
    password = os.getenv("SMTP_PASSWORD")
    sender = os.getenv("SMTP_SENDER")

    if not any((host, username, password, sender)):
        return None

    if not (host and port and username and password and sender):
        required = {
            "SMTP_HOST": host,
            "SMTP_PORT": port,
            "SMTP_USERNAME": username,
            "SMTP_PASSWORD": password,
            "SMTP_SENDER": sender,
        }
        missing = [name for name, value in required.items() if not value]
        raise RuntimeError(
            f"Configuración SMTP incompleta; faltan: {', '.join(missing)}"
        )

    try:
        smtp_port = int(port)
    except ValueError as error:
        raise RuntimeError("SMTP_PORT debe ser un número entero") from error

    return SmtpConfig(
        host=host,
        port=smtp_port,
        username=username,
        password=password,
        sender=sender,
        use_tls=os.getenv("SMTP_USE_TLS", "true").lower() == "true",
    )


def _load_alert_log_file() -> str | None:
    configured = os.getenv("ALERT_LOG_FILE")
    if configured is not None and not configured.strip():
        return None
    log_file = Path(configured or "logs/alerts.log")
    data_directory = os.getenv("MONITORING_DATA_DIR")
    if data_directory and not log_file.is_absolute():
        log_file = Path(data_directory) / log_file
    return str(log_file)


def load_config() -> Config:
    env_path = Path(__file__).parent / ".env"
    _ = load_dotenv(env_path)
    lab_name = os.getenv("LAB_NAME") or dotenv_values(env_path).get("LAB_NAME")

    try:
        port = int(os.getenv("HUB_PORT", "5000"))
    except ValueError as error:
        raise RuntimeError("HUB_PORT debe ser un número entero") from error

    return Config(
        host=os.getenv("HUB_HOST", "0.0.0.0"),
        port=port,
        log_file=_load_alert_log_file(),
        lab_name=(lab_name or "").strip() or "Sin especificar",
        telegram=_load_telegram(),
        smtp=_load_smtp(),
    )


def build_alerts(config: Config) -> list[Alert]:
    alerts: list[Alert] = []

    if config.telegram:
        alerts.append(TelegramAlert(config.telegram.token))

    if config.smtp:
        alerts.append(
            EmailAlert(
                smtp_host=config.smtp.host,
                smtp_port=config.smtp.port,
                username=config.smtp.username,
                password=config.smtp.password,
                sender=config.smtp.sender,
                use_tls=config.smtp.use_tls,
            )
        )

    return alerts


def run(stop_event: Event | None = None) -> None:
    config = load_config()
    logging.basicConfig(level=logging.INFO)

    alert_manager = AlertManager(
        alerts=build_alerts(config),
        log_file=config.log_file,
    )
    server = Server(
        host=config.host,
        port=config.port,
        alert_manager=alert_manager,
        lab_name=config.lab_name,
    )

    try:
        server.start()
        logging.getLogger(__name__).info(
            "Hub escuchando en %s:%s", config.host, config.port
        )
        server.serve_forever(stop_event)
    finally:
        alert_manager.close()


def main() -> None:
    run()


if __name__ == "__main__":
    main()
