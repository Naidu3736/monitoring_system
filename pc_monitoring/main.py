import os
import signal
import sys
from pathlib import Path
from threading import Event
from types import FrameType
from typing import TypedDict

from dotenv import load_dotenv
from pc_monitoring.client.pc_client import ClientPC
from pc_monitoring.monitor import Monitor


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


def main(stop_event: Event | None = None) -> None:
    config = load_config()
    service_stop_event = stop_event or Event()

    if stop_event is None:

        def stop_monitor(_signum: int, _frame: FrameType | None) -> None:
            service_stop_event.set()

        signal.signal(signal.SIGINT, stop_monitor)
        signal.signal(signal.SIGTERM, stop_monitor)

    client = ClientPC(**config)
    monitor = create_monitor(client)

    try:
        client.connect()
        monitor.start_monitor()
        service_stop_event.wait()
    finally:
        monitor.stop_monitor()
        client.close()


if __name__ == "__main__":
    main()
