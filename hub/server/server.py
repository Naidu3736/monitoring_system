import json
import selectors
import socket
from collections.abc import Callable
from threading import Event
from typing import TypedDict, TypeGuard

from hub.alerts.alert_manager import AlertManager


class DeviceReport(TypedDict):
    pc_name: str
    device_name: str
    action: str
    sys_name: str


def _is_device_report(value: object) -> TypeGuard[DeviceReport]:
    if not isinstance(value, dict):
        return False

    return all(
        isinstance(value.get(field), str)
        for field in ("pc_name", "device_name", "action", "sys_name")
    )


def _is_callback(value: object) -> TypeGuard[Callable[[socket.socket], None]]:
    return callable(value)


class Server:
    def __init__(
        self,
        host: str,
        port: int,
        alert_manager: AlertManager,
        timeout: float | None = None,
        lab_name: str = "Sin especificar",
    ):
        self._host = host
        self._port = port
        self._alert_manager = alert_manager
        self._timeout = timeout
        self._lab_name = lab_name
        self._socket: socket.socket | None = None
        self._sel = selectors.DefaultSelector()
        self._buffers: dict[int, bytearray] = {}

    def start(self) -> None:
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind((self._host, self._port))
        self._socket.listen()
        self._socket.setblocking(False)
        _ = self._sel.register(self._socket, selectors.EVENT_READ, self._accept)

    def serve_forever(self, stop_event: Event | None = None) -> None:
        try:
            while stop_event is None or not stop_event.is_set():
                timeout = self._timeout
                if stop_event is not None:
                    timeout = min(timeout, 1.0) if timeout is not None else 1.0
                events = self._sel.select(timeout=timeout)
                for key, _ in events:
                    callback: object = key.data
                    fileobj = key.fileobj
                    if not isinstance(fileobj, socket.socket) or not _is_callback(
                        callback
                    ):
                        raise TypeError("El selector contiene una conexión inválida")
                    callback(fileobj)
        except KeyboardInterrupt:
            pass
        finally:
            self.close()

    def _accept(self, sock: socket.socket) -> None:
        """El listener tiene una conexión pendiente."""
        client, addr = sock.accept()
        client.setblocking(False)
        self._buffers[client.fileno()] = bytearray()
        _ = self._sel.register(client, selectors.EVENT_READ, self._read)
        print(f"[+] {addr}")

    def _read(self, sock: socket.socket) -> None:
        fd = sock.fileno()
        data = sock.recv(4096)
        if not data:
            self._disconnect(sock)
            return

        buf = self._buffers[fd]
        buf.extend(data)

        while b"\n" in buf:
            line, _, rest = buf.partition(b"\n")
            buf.clear()
            buf.extend(rest)
            if line:
                try:
                    payload: object = json.loads(line)
                except json.JSONDecodeError as error:
                    print(f"[!] JSON inválido de {sock.getpeername()}: {error}")
                    continue
                if not _is_device_report(payload):
                    print(f"[!] Reporte inválido de {sock.getpeername()}")
                    continue
                self._on_message(sock, payload)

    def _on_message(self, sock: socket.socket, report: DeviceReport) -> None:
        print(f"[<] {sock.getpeername()}: {report}")
        action_labels = {
            "add": "Conectado",
            "remove": "Desconectado",
            "change": "Actualizado",
        }
        self._alert_manager.process(
            message=(
                f"📍 Laboratorio: {self._lab_name}\n"
                f"⚡ Evento: {action_labels.get(report['action'], report['action'])}\n"
                f"🔌 Dispositivo: {report['device_name']}\n"
                f"🆔 Identificador: {report['sys_name']}"
            ),
            device=report["pc_name"],
        )

    def _disconnect(self, sock: socket.socket) -> None:
        _ = self._buffers.pop(sock.fileno(), None)
        _ = self._sel.unregister(sock)
        sock.close()

    def close(self) -> None:
        for key in list(self._sel.get_map().values()):
            _ = self._sel.unregister(key.fileobj)
            if isinstance(key.fileobj, socket.socket):
                key.fileobj.close()
        self._sel.close()
        self._socket = None
