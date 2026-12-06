import json
import logging
import select
import socket
import time
from collections import deque
from threading import RLock
from typing import TypedDict

logger = logging.getLogger(__name__)


class DeviceReport(TypedDict):
    """Mismo formato que espera hub/server/server.py."""

    pc_name: str
    device_name: str
    action: str
    sys_name: str


class NodeClient:
    """Cliente TCP hacia el hub, con reconexión automática.

    A diferencia de un envío directo, si el hub no está disponible los reportes
    se guardan en una cola (hasta ``max_pending``) y se reenvían al reconectar,
    para no perder alertas por un reinicio del hub.
    """

    def __init__(
        self,
        host: str,
        port: int,
        timeout: float | None = 5.0,
        retry_seconds: float = 5.0,
        max_pending: int = 200,
    ) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout
        self._retry_seconds = retry_seconds
        self._socket: socket.socket | None = None
        self._pending: deque[bytes] = deque(maxlen=max_pending)
        self._last_attempt = 0.0
        self._lock = RLock()

    def send_report(self, report: DeviceReport) -> None:
        message = (json.dumps(report, separators=(",", ":")) + "\n").encode("utf-8")
        with self._lock:
            self._pending.append(message)
            self.flush()

    def flush(self) -> None:
        """Intenta mandar todo lo pendiente. Se puede llamar periódicamente."""
        with self._lock:
            if not self._pending:
                return
            if self._socket is not None and self._peer_closed():
                logger.warning("El hub cerró la conexión; reconectando")
                self._drop_socket()
            if self._socket is None and not self._try_connect():
                return
            while self._pending:
                message = self._pending[0]
                try:
                    assert self._socket is not None
                    self._socket.sendall(message)
                except OSError as error:
                    logger.warning("Se perdió la conexión con el hub: %s", error)
                    self._drop_socket()
                    return
                self._pending.popleft()

    def _try_connect(self) -> bool:
        now = time.monotonic()
        if now - self._last_attempt < self._retry_seconds:
            return False
        self._last_attempt = now

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(self._timeout)
            sock.connect((self._host, self._port))
        except OSError as error:
            sock.close()
            logger.warning(
                "No se pudo conectar al hub %s:%s (%s); reintentando en %ss",
                self._host,
                self._port,
                error,
                self._retry_seconds,
            )
            return False

        self._socket = sock
        logger.info("Conectado al hub %s:%s", self._host, self._port)
        return True

    def _peer_closed(self) -> bool:
        """El hub nunca nos manda datos: si el socket "tiene algo que leer",
        es que el otro lado se cerró. Sin esto, el primer envío después de que
        el hub se apaga parece exitoso y el reporte se perdería."""
        assert self._socket is not None
        try:
            readable, _, _ = select.select([self._socket], [], [], 0)
            if not readable:
                return False
            return self._socket.recv(1, socket.MSG_PEEK) == b""
        except (OSError, ValueError):
            return True

    def _drop_socket(self) -> None:
        if self._socket is not None:
            try:
                self._socket.close()
            finally:
                self._socket = None

    @property
    def pending(self) -> int:
        return len(self._pending)

    def close(self) -> None:
        with self._lock:
            self.flush()
            self._drop_socket()
