import logging
import os
import signal
import sys
from collections.abc import Callable
from pathlib import Path
from threading import Event
from types import FrameType
from typing import TypedDict

from dotenv import load_dotenv
from pc_monitoring.client.pc_client import ClientPC
from pc_monitoring.monitor import Monitor
from pc_monitoring.windows_shutdown import WindowsShutdownListener

logger = logging.getLogger(__name__)


def _register_windows_shutdown_handler(
    stop_event: Event,
    shutdown_event: Event,
    shutdown_send_complete: Event,
) -> Callable[[int], bool]:
    import win32api
    import win32con

    def handle_console_control(control_type: int) -> bool:
        if control_type != win32con.CTRL_SHUTDOWN_EVENT:
            return False
        shutdown_event.set()
        stop_event.set()
        _ = shutdown_send_complete.wait(timeout=5)
        return True

    win32api.SetConsoleCtrlHandler(handle_console_control, True)
    return handle_console_control


def _unregister_windows_shutdown_handler(
    handler: Callable[[int], bool],
) -> None:
    import win32api

    win32api.SetConsoleCtrlHandler(handler, False)


class Config(TypedDict):
    host: str
    port: int
    timeout: float
    pc_name: str


def load_config() -> Config:
    _ = load_dotenv(Path(__file__).parent / ".env")

    host = os.getenv("SERVER_HOST")
    if not host:
        raise RuntimeError("Falta la variable SERVER_HOST")

    try:
        port = int(os.getenv("SERVER_PORT", "5050"))
        timeout = float(os.getenv("SERVER_TIMEOUT", "5"))
    except ValueError as error:
        raise RuntimeError(
            "SERVER_PORT debe ser entero y SERVER_TIMEOUT debe ser numérico"
        ) from error

    return {
        "host": host,
        "port": port,
        "timeout": timeout,
        "pc_name": os.getenv("PC_NAME", "PC_CCOX_XX"),
    }


def create_monitor(client: ClientPC) -> Monitor:
    if sys.platform.startswith("linux"):
        from pc_monitoring.linux_monitoring import MonitorLinux

        return MonitorLinux(client=client)

    if sys.platform == "win32":
        from pc_monitoring.windows_monitoring import MonitorWindows

        return MonitorWindows(client=client)

    raise OSError(f"Unsupported operating system: {sys.platform}")


def main(
    stop_event: Event | None = None,
    shutdown_event: Event | None = None,
) -> None:
    config = load_config()
    service_stop_event = stop_event or Event()
    system_shutdown_event = shutdown_event or Event()
    shutdown_send_complete = Event()
    console_shutdown_handler: Callable[[int], bool] | None = None
    windows_shutdown_listener: WindowsShutdownListener | None = None

    if stop_event is None:

        def stop_monitor(_signum: int, _frame: FrameType | None) -> None:
            system_shutdown_event.set()
            service_stop_event.set()

        signal.signal(signal.SIGINT, stop_monitor)
        signal.signal(signal.SIGTERM, stop_monitor)

    client = ClientPC(**config)
    monitor = create_monitor(client)
    connected_once = False

    try:
        if stop_event is None and sys.platform == "win32":
            console_shutdown_handler = _register_windows_shutdown_handler(
                service_stop_event,
                system_shutdown_event,
                shutdown_send_complete,
            )
            windows_shutdown_listener = WindowsShutdownListener(
                service_stop_event,
                system_shutdown_event,
                shutdown_send_complete,
            )

        monitor.start_monitor()
        while not service_stop_event.is_set():
            try:
                client.connect()
            except ConnectionError:
                if service_stop_event.wait(5):
                    break
                continue

            action = "reconnected" if connected_once else "startup"
            try:
                client.send_system_event(action)
            except ConnectionError:
                client.close()
                if service_stop_event.wait(5):
                    break
                continue
            connected_once = True

            while not service_stop_event.wait(30):
                try:
                    client.send_system_event("heartbeat")
                except ConnectionError:
                    client.close()
                    break

        if system_shutdown_event.is_set():
            try:
                logger.info("Enviando la señal de apagado al Hub")
                client.send_system_event("shutdown")
                logger.info("Señal de apagado enviada al Hub")
            except ConnectionError as error:
                logger.warning("No se pudo notificar el apagado al Hub: %s", error)
            finally:
                shutdown_send_complete.set()
    finally:
        shutdown_send_complete.set()
        monitor.stop_monitor()
        client.close()
        if console_shutdown_handler is not None:
            _unregister_windows_shutdown_handler(console_shutdown_handler)
        if windows_shutdown_listener is not None:
            windows_shutdown_listener.close()


if __name__ == "__main__":
    main()
