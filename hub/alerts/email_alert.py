import smtplib
from email.message import EmailMessage
from html import escape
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
        email["Subject"] = f"🔔 Alerta de monitoreo — {device}"
        email.set_content(
            f"🔔 ALERTA DE MONITOREO\n\n"
            f"💻 Equipo: {device}\n\n"
            f"{message}\n\n"
            "Este es un mensaje automático del sistema de monitoreo."
        )
        email.add_alternative(
            (
                "<html><body style='margin:0;padding:24px;background:#f1f5f9;"
                "font-family:Arial,sans-serif;color:#172033'>"
                "<div style='max-width:560px;margin:auto;padding:28px;"
                "background:#fff;border-radius:12px;border:1px solid #dbe3ee'>"
                "<div style='font-size:13px;font-weight:bold;letter-spacing:1px;"
                "color:#2563eb'>MONITOREO</div>"
                "<h2 style='margin:10px 0 22px'>🔔 Alerta de dispositivo</h2>"
                "<p style='margin:0 0 18px;padding:12px 14px;"
                "background:#eff6ff;border-radius:8px'>"
                f"💻 <strong>Equipo:</strong> {escape(device)}</p>"
                "<div style='line-height:1.7;white-space:pre-line'>"
                f"{escape(message)}</div>"
                "<hr style='margin:24px 0;border:0;border-top:1px solid #e2e8f0'>"
                "<small style='color:#64748b'>Mensaje automático del sistema "
                "de monitoreo.</small></div></body></html>"
            ),
            subtype="html",
        )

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
