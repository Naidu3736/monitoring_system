import json
import os
import selectors
import socket
from pathlib import Path
from typing import Any, TypeGuard

from dotenv import load_dotenv
from hub.alerts.alert import Alert
from hub.alerts.alert_manager import AlertManager
from hub.alerts.alert_recipients import load_chat_ids, load_recipients
from hub.alerts.email_alert import EmailAlert
from hub.alerts.telegram_alert import TelegramAlert
from hub.server.server import DeviceReport, Server
from PyQt6.QtCore import QThread, pyqtSignal

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE_PATH = REPOSITORY_ROOT / "hub" / ".env"
_ = load_dotenv(ENV_FILE_PATH, override=False)


def _get_log_path() -> Path:
    log_path = Path(os.getenv("ALERT_LOG_FILE") or "logs/alerts.log")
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


def _is_device_report(value: object) -> TypeGuard[DeviceReport]:
    if not isinstance(value, dict):
        return False
    return all(
        isinstance(value.get(field), str)
        for field in ("pc_name", "device_name", "action", "sys_name")
    )


def leer_config_env() -> dict[str, str]:
    """Lee la configuración del Hub desde su archivo .env."""
    _ = load_dotenv(ENV_FILE_PATH, override=True)
    return {key: os.getenv(key, "").strip() for key in ENV_KEYS_CONFIG}


def guardar_config_env(valores: dict[str, str]) -> Path:
    """Guarda la configuración en hub/.env preservando las demás líneas."""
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


def construir_alertas_desde_env(
    override: bool = False,
) -> tuple[list[Alert], bool, bool]:
    """Construye los canales usando credenciales .env y destinatarios compartidos."""
    _ = load_dotenv(ENV_FILE_PATH, override=override)

    alerts: list[Alert] = []
    chat_ids = load_chat_ids()
    email_recipients = load_recipients()

    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tiene_tg = bool(tg_token and chat_ids)
    if tiene_tg:
        alerts.append(TelegramAlert(tg_token))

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
            smtp_port = int(smtp_port_text)
        except ValueError as error:
            raise RuntimeError("SMTP_PORT debe ser un número entero") from error

        if email_recipients:
            alerts.append(
                EmailAlert(
                    smtp_host=smtp_host,
                    smtp_port=smtp_port,
                    username=smtp_username,
                    password=smtp_password,
                    sender=smtp_sender,
                    use_tls=os.getenv("SMTP_USE_TLS", "true").lower() == "true",
                )
            )
            tiene_smtp = True

    return alerts, tiene_tg, tiene_smtp


class GuiInterceptServer(Server):
    """Conecta los eventos TCP del Hub con las señales de la interfaz."""

    def __init__(
        self,
        host: str,
        port: int,
        alert_manager: AlertManager,
        bridge_thread: "HubServerThread",
    ) -> None:
        super().__init__(host=host, port=port, alert_manager=alert_manager, timeout=0.5)
        self._bridge = bridge_thread
        self._running = False
        self._peer_addrs: dict[int, str] = {}
        self._fd_pc_names: dict[int, str] = {}

    def serve_loop(self) -> None:
        self._running = True
        try:
            while self._running:
                events = self._sel.select(timeout=self._timeout)
                for key, _ in events:
                    callback = key.data
                    callback(key.fileobj)
        except Exception as error:
            if self._running:
                self._bridge.log_signal.emit(f"[ERROR SOCKET HUB] {error}")
        finally:
            self.close()

    def stop_loop(self) -> None:
        self._running = False

    def _accept(self, sock: socket.socket) -> None:
        client, address = sock.accept()
        client.setblocking(False)
        fd = client.fileno()
        peer = f"{address[0]}:{address[1]}"
        self._buffers[fd] = bytearray()
        self._peer_addrs[fd] = peer
        self._sel.register(client, selectors.EVENT_READ, self._read)
        self._bridge.agente_conectado.emit(peer)
        self._bridge.log_signal.emit(f"Nuevo agente conectado al Hub desde <b>{peer}</b>.")

    def _read(self, sock: socket.socket) -> None:
        fd = sock.fileno()
        try:
            data = sock.recv(4096)
        except OSError:
            self._disconnect(sock)
            return

        if not data:
            self._disconnect(sock)
            return

        buf = self._buffers[fd]
        buf.extend(data)

        while b"\n" in buf:
            line, _, rest = buf.partition(b"\n")
            buf.clear()
            buf.extend(rest)
            if not line:
                continue

            try:
                report = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                peer = self._peer_addrs.get(fd, "desconocido")
                self._bridge.log_signal.emit(
                    f"<span style='color:#f59e0b;'>"
                    f"Mensaje JSON inválido desde {peer}: {error}</span>"
                )
                continue

            if not _is_device_report(report):
                self._bridge.log_signal.emit(
                    f"Reporte inválido recibido desde "
                    f"{self._peer_addrs.get(fd, 'desconocido')}."
                )
                continue
            self._on_message(sock, report)

    def _on_message(self, sock: socket.socket, report: DeviceReport) -> None:
        fd = sock.fileno()
        pc_name = report["pc_name"].strip().upper()
        peer = self._peer_addrs.get(fd, "desconocido")
        self._fd_pc_names[fd] = pc_name

        payload: dict[str, Any] = dict(report)
        payload["peer"] = peer
        self._bridge.reporte_recibido.emit(payload)

        message = (
            f"Acción '{report['action']}' en el dispositivo "
            f"'{report['device_name']}/{report['sys_name']}'"
        )
        delivered = self._alert_manager.process(message=message, device=pc_name)
        self._bridge.alerta_procesada.emit(pc_name, delivered)

    def _disconnect(self, sock: socket.socket) -> None:
        fd = sock.fileno()
        peer = self._peer_addrs.pop(fd, "desconocido")
        pc_name = self._fd_pc_names.pop(fd, "")
        super()._disconnect(sock)
        self._bridge.agente_desconectado.emit(pc_name, peer)
        if pc_name:
            self._bridge.log_signal.emit(
                f"<span style='color:#f59e0b;'>Agente <b>{pc_name}</b> "
                f"({peer}) desconectado del Hub.</span>"
            )
        else:
            self._bridge.log_signal.emit(
                f"<span style='color:#94a3b8;'>"
                f"Conexión de agente ({peer}) cerrada.</span>"
            )


class HubServerThread(QThread):
    reporte_recibido = pyqtSignal(dict)  # pyright: ignore[reportCallIssue]
    alerta_procesada = pyqtSignal(str, bool)  # pyright: ignore[reportCallIssue]
    log_signal = pyqtSignal(str)  # pyright: ignore[reportCallIssue]
    canales_configurados = pyqtSignal(bool, bool)  # pyright: ignore[reportCallIssue]
    hub_estado_cambiado = pyqtSignal(bool, str)  # pyright: ignore[reportCallIssue]
    agente_conectado = pyqtSignal(str)  # pyright: ignore[reportCallIssue]
    agente_desconectado = pyqtSignal(str, str)  # pyright: ignore[reportCallIssue]

    def __init__(self) -> None:
        super().__init__()
        self._server: GuiInterceptServer | None = None
        self._alert_manager: AlertManager | None = None
        self.log_file_path = DEFAULT_LOG_PATH

    def run(self) -> None:
        try:
            alerts, tiene_tg, tiene_smtp = construir_alertas_desde_env()
            self.canales_configurados.emit(tiene_tg, tiene_smtp)
            self.log_file_path = _get_log_path()
            self._alert_manager = AlertManager(
                alerts=alerts,
                log_file=self.log_file_path,
            )

            host = os.getenv("HUB_HOST", "0.0.0.0")
            try:
                port = int(os.getenv("HUB_PORT", "5050"))
            except ValueError as error:
                raise RuntimeError("HUB_PORT debe ser un número entero") from error

            self._server = GuiInterceptServer(
                host=host,
                port=port,
                alert_manager=self._alert_manager,
                bridge_thread=self,
            )
            self._server.start()
            self.hub_estado_cambiado.emit(True, f"{host}:{port}")
            self.log_signal.emit(
                f"Hub escuchando agentes en <b>{host}:{port}</b> "
                f"(Log: <i>{self.log_file_path}</i>)"
            )
            self._server.serve_loop()
        except Exception as error:
            self.canales_configurados.emit(False, False)
            self.hub_estado_cambiado.emit(False, "Error de configuración o puerto")
            self.log_signal.emit(
                f"<span style='color:#f43f5e;'>No se pudo iniciar el Hub: "
                f"{error}</span>"
            )
        finally:
            if self._alert_manager is not None:
                self._alert_manager.close()

    def recargar_canales(self) -> tuple[bool, bool]:
        """Recarga credenciales .env y actualiza los canales en caliente."""
        alerts, tiene_tg, tiene_smtp = construir_alertas_desde_env(override=True)
        if self._alert_manager is not None:
            self._alert_manager.replace_alerts(alerts)
        self.canales_configurados.emit(tiene_tg, tiene_smtp)
        self.log_signal.emit(
            "Canales de alerta recargados desde hub/.env "
            f"(Telegram: {'activo' if tiene_tg else 'sin configurar'}, "
            f"SMTP: {'activo' if tiene_smtp else 'sin configurar'})."
        )
        return tiene_tg, tiene_smtp

    def detener(self) -> None:
        if self._server is not None:
            self._server.stop_loop()
        self.wait(1500)
