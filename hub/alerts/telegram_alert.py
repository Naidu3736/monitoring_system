from html import escape

import requests

from .alert import Alert
from .alert_recipients import load_chat_ids


class TelegramAlert(Alert):
    def __init__(
        self,
        bot_token: str,
        timeout: float = 10.0,
    ) -> None:
        if not bot_token:
            raise ValueError("bot_token no puede estar vacío")
        if timeout <= 0:
            raise ValueError("timeout debe ser mayor que cero")

        self._url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        self._timeout = timeout

    def send_alert(self, message: str, device: str) -> None:
        chat_ids = load_chat_ids()
        if not chat_ids:
            raise RuntimeError("No hay chat IDs de Telegram configurados")

        text = (
            f"🔔 <b>Alerta de monitoreo</b>\n\n"
            f"💻 <b>Equipo:</b> {escape(device)}\n\n"
            f"{escape(message)}"
        )
        failures: list[str] = []

        for chat_id in chat_ids:
            try:
                response = requests.post(
                    self._url,
                    data={
                        "chat_id": chat_id,
                        "text": text,
                        "parse_mode": "HTML",
                    },
                    timeout=self._timeout,
                )
                response.raise_for_status()
                payload = response.json()
                if not payload.get("ok", False):
                    description = payload.get("description", "Error desconocido")
                    raise RuntimeError(str(description))
            except (requests.RequestException, RuntimeError) as error:
                failures.append(f"{chat_id}: {error}")

        if failures:
            raise RuntimeError(
                f"No se pudieron enviar alertas a Telegram: {'; '.join(failures)}"
            )
