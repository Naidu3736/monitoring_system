import json
import platform
import socket
from collections.abc import Mapping
from threading import RLock
from typing import Literal

from pc_monitoring.monitor import DeviceInfo


class ClientPC:
    def __init__(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        pc_name: str | None = None,
    ):
        self._host = host
        self._port = port
        self._timeout = timeout
        self._pc_name = pc_name or platform.node()
        self._socket: socket.socket | None = None
        self._socket_lock = RLock()

    def connect(self):
        with self._socket_lock:
            if self._socket is not None:
                return

            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                s.settimeout(self._timeout)
                s.connect((self._host, self._port))
            except OSError as e:
                s.close()
                raise ConnectionError(f"No se pudo conectar: {e}")
            self._socket = s

    def send_report(self, report: DeviceInfo) -> None:
        self._send_message({"pc_name": self._pc_name, **report})

    def send_system_event(
        self, action: Literal["startup", "shutdown", "reconnected", "heartbeat"]
    ) -> None:
        self._send_message(
            {
                "event_type": "system",
                "pc_name": self._pc_name,
                "action": action,
            }
        )

    def _send_message(self, message_data: Mapping[str, object]) -> None:
        message = (json.dumps(message_data, separators=(",", ":")) + "\n").encode(
            "utf-8"
        )
        with self._socket_lock:
            for attempt in range(2):
                if self._socket is None:
                    try:
                        self.connect()
                    except ConnectionError:
                        if attempt == 0:
                            continue
                        raise

                if self._socket is None:
                    raise ConnectionError("ClientPC no esta conectado")

                try:
                    self._socket.sendall(message)
                    return
                except OSError as error:
                    self._socket.close()
                    self._socket = None
                    if attempt == 1:
                        raise ConnectionError(
                            f"No se pudo enviar el reporte: {error}"
                        ) from error

    def close(self):
        with self._socket_lock:
            if self._socket is not None:
                self._socket.close()
                self._socket = None
