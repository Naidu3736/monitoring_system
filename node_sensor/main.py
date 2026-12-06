"""Puente entre el cerebro (ESP32 por USB) y el hub.

Corre en la misma computadora que el hub (o en cualquier PC de la red):
    python -m node_sensor.main             (con el cerebro conectado por USB)
    python -m node_sensor.main --demo      (prueba automática, sin cerebro)
    python -m node_sensor.main --simular   (escribes tú lo que manda el cerebro)
La configuración se toma de node_sensor/.env (ver .env.example).
"""

import logging
import os
import signal
import sys
import time
from pathlib import Path
from threading import Event, Thread
from types import FrameType

from dotenv import load_dotenv
from node_sensor.bridge import Bridge, BridgeConfig
from node_sensor.client.node_client import NodeClient

logger = logging.getLogger("node_sensor")

ESPRESSIF_USB_VID = 0x303A  # XIAO ESP32-S3/C3 con USB nativo
SERIAL_CHIP_HINTS = ("CP210", "CH340", "CH910", "SILICON LABS", "WCH")


def _parse_dongle_map(raw: str) -> dict[str, str]:
    """'DONGLE_01=PC_CCOX_01, DONGLE_02=PC_CCOX_02' -> {...}"""
    mapping: dict[str, str] = {}
    for item in raw.split(","):
        if "=" not in item:
            continue
        dongle_id, pc_name = (part.strip() for part in item.split("=", 1))
        if dongle_id and pc_name:
            mapping[dongle_id] = pc_name
    return mapping


def _parse_hhmm(value: str) -> int:
    hours, minutes = value.strip().split(":")
    return int(hours) * 60 + int(minutes)


def load_config() -> tuple[dict[str, str | int | float], BridgeConfig]:
    _ = load_dotenv(Path(__file__).parent / ".env")

    try:
        server = {
            "host": os.getenv("SERVER_HOST", "127.0.0.1"),
            "port": int(os.getenv("SERVER_PORT", "5050")),
            "timeout": float(os.getenv("SERVER_TIMEOUT", "5")),
        }
        closing_from = os.getenv("CLOSING_FROM", "").strip()
        closing_to = os.getenv("CLOSING_TO", "").strip()
        closing = (
            (_parse_hhmm(closing_from), _parse_hhmm(closing_to))
            if closing_from and closing_to
            else None
        )
        bridge = BridgeConfig(
            lab_name=os.getenv("LAB_NAME", "LABORATORIO").strip() or "LABORATORIO",
            dongle_to_pc=_parse_dongle_map(os.getenv("DONGLES", "")),
            dongle_timeout_s=float(os.getenv("DONGLE_TIMEOUT", "35")),
            outage_min_dongles=int(os.getenv("OUTAGE_MIN_DONGLES", "3")),
            outage_window_s=float(os.getenv("OUTAGE_WINDOW", "5")),
            closing_hours=closing,
        )
    except ValueError as error:
        raise RuntimeError(f"Valor inválido en node_sensor/.env: {error}") from error

    return server, bridge


def find_brain_port() -> str | None:
    from serial.tools import list_ports

    for port in list_ports.comports():
        if port.vid == ESPRESSIF_USB_VID:
            return port.device
    for port in list_ports.comports():
        description = f"{port.description} {port.manufacturer or ''}".upper()
        if any(hint in description for hint in SERIAL_CHIP_HINTS):
            return port.device
    return None


def run(stop_event: Event | None = None) -> None:
    import serial

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    server, bridge_config = load_config()
    configured_port = os.getenv("SERIAL_PORT", "").strip()
    baud = int(os.getenv("SERIAL_BAUD", "115200"))
    stop = stop_event or Event()

    client = NodeClient(
        host=str(server["host"]),
        port=int(server["port"]),
        timeout=float(server["timeout"]),
    )
    bridge = Bridge(bridge_config, send=client.send_report)
    brain_was_connected = False

    while not stop.is_set():
        port = configured_port or find_brain_port()
        if not port:
            logger.warning("No se encontró el cerebro por USB; reintentando...")
            stop.wait(5)
            bridge.tick()
            client.flush()
            continue

        try:
            ser = serial.Serial()
            ser.port, ser.baudrate, ser.timeout = port, baud, 1
            ser.dtr = False  # evita reiniciar el ESP32 al abrir el puerto
            ser.rts = False
            ser.open()
        except (serial.SerialException, OSError) as error:
            logger.warning("No se pudo abrir %s: %s", port, error)
            stop.wait(3)
            continue

        logger.info("Cerebro conectado en %s", port)
        if not brain_was_connected:
            bridge.brain_connected(True, port)
            brain_was_connected = True

        try:
            with ser:
                while not stop.is_set():
                    raw = ser.readline()
                    if raw:
                        bridge.handle_line(raw.decode("utf-8", "ignore"))
                    bridge.tick()
                    client.flush()
        except (serial.SerialException, OSError) as error:
            logger.warning("Se perdió el cerebro (%s): %s", port, error)
            bridge.brain_connected(False, port)
            brain_was_connected = False
            time.sleep(3)

    client.close()


DEMO_SCRIPT: list[tuple[float, str, str]] = [
    # (segundos de espera, línea que "manda el cerebro", explicación)
    (2, "@D,DONGLE_ESTACION_PC_01,0,-50", "El dongle aparece con energía (no alerta)"),
    (3, "@D,DONGLE_ESTACION_PC_01,0,-50", "Latido normal (no alerta)"),
    (3, "@D,DONGLE_ESTACION_PC_01,1,-50", "¡Desconectan el CPU! (alerta en ~5 s)"),
    (3, "@D,DONGLE_ESTACION_PC_01,1,-50", "El dongle repite el aviso (no duplica)"),
    (5, "@D,DONGLE_ESTACION_PC_01,0,-50", "Lo vuelven a conectar (alerta de reconexión)"),
]


def simulate(stop: Event, demo: bool) -> None:
    """Prueba el puente SIN cerebro: las líneas se escriben a mano o se reproducen."""
    from queue import Empty, Queue

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    server, bridge_config = load_config()
    client = NodeClient(
        host=str(server["host"]),
        port=int(server["port"]),
        timeout=float(server["timeout"]),
    )
    bridge = Bridge(bridge_config, send=client.send_report)
    lines: Queue[str] = Queue()

    if demo:
        def play() -> None:
            for wait, line, explanation in DEMO_SCRIPT:
                if stop.wait(wait):
                    return
                print(f"\n>>> {explanation}\n    cerebro: {line}")
                lines.put(line)
            print("\n>>> Demo terminada. Ctrl+C para salir.")

        Thread(target=play, daemon=True).start()
    else:
        print(
            "MODO SIMULACIÓN: escribe lo que mandaría el cerebro y presiona Enter.\n"
            "  @D,DONGLE_ESTACION_PC_01,1,-50   -> desconectan el CPU\n"
            "  @D,DONGLE_ESTACION_PC_01,0,-50   -> lo reconectan\n"
            "Ctrl+C para salir."
        )

        def read_keyboard() -> None:
            while not stop.is_set():
                try:
                    lines.put(input())
                except EOFError:
                    return

        Thread(target=read_keyboard, daemon=True).start()

    while not stop.is_set():
        try:
            bridge.handle_line(lines.get(timeout=0.5))
        except Empty:
            pass
        bridge.tick()
        client.flush()
    client.close()


def main() -> None:
    stop = Event()

    def _stop(_signum: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    if "--demo" in sys.argv or "--simular" in sys.argv:
        simulate(stop, demo="--demo" in sys.argv)
    else:
        run(stop)


if __name__ == "__main__":
    main()
