import os
from pathlib import Path

from dotenv import load_dotenv
from hub.alerts.alert_recipients import load_chat_ids, load_recipients

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE_PATH = REPOSITORY_ROOT / "hub" / ".env"
_ = load_dotenv(ENV_FILE_PATH, override=False)


def _get_log_path() -> Path | None:
    configured = os.getenv("ALERT_LOG_FILE")
    if configured is not None and not configured.strip():
        return None
    log_path = Path(configured or "logs/alerts.log")
    if log_path.is_absolute():
        return log_path

    data_directory = os.getenv("MONITORING_DATA_DIR")
    if data_directory:
        data_path = Path(data_directory)
        if not data_path.is_absolute():
            data_path = REPOSITORY_ROOT / data_path
        return data_path / log_path

    return REPOSITORY_ROOT / log_path


DEFAULT_LOG_PATH = _get_log_path()

ENV_KEYS_CONFIG = (
    "TELEGRAM_BOT_TOKEN",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USERNAME",
    "SMTP_PASSWORD",
    "SMTP_SENDER",
    "SMTP_USE_TLS",
    "HUB_HOST",
    "HUB_PORT",
)


def leer_config_env() -> dict[str, str]:
    _ = load_dotenv(ENV_FILE_PATH, override=True)
    return {key: os.getenv(key, "").strip() for key in ENV_KEYS_CONFIG}


def guardar_config_env(valores: dict[str, str]) -> Path:
    lineas_existentes: list[str] = []
    if ENV_FILE_PATH.exists():
        lineas_existentes = ENV_FILE_PATH.read_text(encoding="utf-8").splitlines()

    pendientes = dict(valores)
    nuevas_lineas: list[str] = []

    for linea in lineas_existentes:
        stripped = linea.strip()
        if not stripped or stripped.startswith("#") or "=" not in linea:
            nuevas_lineas.append(linea)
            continue

        clave = linea.split("=", 1)[0].strip()
        if clave in pendientes:
            valor = pendientes.pop(clave).replace("\n", "").replace("\r", "")
            nuevas_lineas.append(f"{clave}={valor}")
            os.environ[clave] = valor
        else:
            nuevas_lineas.append(linea)

    for clave, valor in pendientes.items():
        limpio = valor.replace("\n", "").replace("\r", "")
        nuevas_lineas.append(f"{clave}={limpio}")
        os.environ[clave] = limpio

    ENV_FILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    ENV_FILE_PATH.write_text("\n".join(nuevas_lineas) + "\n", encoding="utf-8")
    return ENV_FILE_PATH


def leer_estado_canales(override: bool = False) -> tuple[bool, bool]:
    _ = load_dotenv(ENV_FILE_PATH, override=override)
    tiene_telegram = bool(
        os.getenv("TELEGRAM_BOT_TOKEN", "").strip() and load_chat_ids()
    )

    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_port_text = os.getenv("SMTP_PORT", "").strip()
    smtp_username = os.getenv("SMTP_USERNAME", "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD", "").strip()
    smtp_sender = os.getenv("SMTP_SENDER", "").strip()
    smtp_values = (smtp_host, smtp_username, smtp_password, smtp_sender)
    tiene_smtp = False

    if any(smtp_values):
        required = {
            "SMTP_HOST": smtp_host,
            "SMTP_PORT": smtp_port_text,
            "SMTP_USERNAME": smtp_username,
            "SMTP_PASSWORD": smtp_password,
            "SMTP_SENDER": smtp_sender,
        }
        missing = [key for key, value in required.items() if not value]
        if missing:
            raise RuntimeError(
                f"Configuración SMTP incompleta; faltan: {', '.join(missing)}"
            )
        try:
            int(smtp_port_text)
        except ValueError as error:
            raise RuntimeError("SMTP_PORT debe ser un número entero") from error
        tiene_smtp = bool(load_recipients())

    return tiene_telegram, tiene_smtp
