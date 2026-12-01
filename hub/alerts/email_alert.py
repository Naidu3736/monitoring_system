import smtplib
from email.message import EmailMessage
from pathlib import Path

from .alert import Alert
from .alert_recipients import ALERT_RECIPIENTS_FILE, load_recipients


class EmailAlert(Alert):
    def __init__(
        self,
        smtp_host: str,
        smtp_port: int,
        username: str,
        password: str,
        sender: str,
        use_tls: bool = True,
        timeout: float = 10.0,
        recipients_file: Path = ALERT_RECIPIENTS_FILE,
    ) -> None:
        required_values = {
            "smtp_host": smtp_host,
            "username": username,
            "password": password,
            "sender": sender,
        }
        missing = [name for name, value in required_values.items() if not value]
        if missing:
            raise ValueError(f"Valores SMTP faltantes: {', '.join(missing)}")
        if smtp_port <= 0:
            raise ValueError("smtp_port debe ser mayor que cero")
        if timeout <= 0:
            raise ValueError("timeout debe ser mayor que cero")

        self._smtp_host = smtp_host
        self._smtp_port = smtp_port
        self._username = username
        self._password = password
        self._sender = sender
        self._recipients_file = recipients_file
        self._use_tls = use_tls
        self._timeout = timeout

    def send_alert(self, message: str, device: str) -> None:
        recipients = load_recipients(self._recipients_file)
        if not recipients:
            raise RuntimeError("No hay destinatarios de correo configurados")

        email = EmailMessage()
        email["From"] = self._sender
        email["To"] = ", ".join(recipients)
        email["Subject"] = f"Alerta de monitoreo: {device}"
        email.set_content(f"Dispositivo: {device}\n\n{message}")

        with smtplib.SMTP(
            self._smtp_host,
            self._smtp_port,
            timeout=self._timeout,
        ) as smtp:
            _ = smtp.ehlo()
            if self._use_tls:
                _ = smtp.starttls()
                _ = smtp.ehlo()
            _ = smtp.login(self._username, self._password)
            _ = smtp.send_message(email, to_addrs=recipients)
