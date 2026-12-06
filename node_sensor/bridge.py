"""Lógica del puente: convierte los mensajes del cerebro en reportes para el hub.

El cerebro (ESP32 conectado por USB a la computadora del hub) reenvía cada
mensaje ESP-NOW de los dongles como una línea de texto:

    @D,<id_dongle>,<estado>,<rssi>      estado: 0 = CPU con energía, 1 = sin energía

Los dongles mandan un "latido" cada pocos segundos y repiten su estado, así que
aquí NO se reenvía cada línea: solo los cambios de estado. También se detecta:
  - dongles que dejan de mandar latidos (fuera de alcance, dañados o sin batería)
  - varios dongles sin energía a la vez (corte de luz o cierre del laboratorio),
    que se reporta como un solo evento en vez de una alerta por equipo.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from node_sensor.client.node_client import DeviceReport

logger = logging.getLogger(__name__)

# Etiquetas que se muestran en la alerta (campo device_name del reporte)
LABEL_POWER_LOST = "Dongle de energía: CPU desconectado"
LABEL_POWER_BACK = "Dongle de energía: CPU reconectado"
LABEL_SIGNAL_LOST = "Dongle sin señal (fuera de alcance, dañado o sin batería)"
LABEL_SIGNAL_BACK = "Dongle volvió a responder"
LABEL_BRAIN_LOST = "Cerebro (ESP32 receptor) desconectado del USB"
LABEL_BRAIN_BACK = "Cerebro (ESP32 receptor) conectado"


@dataclass(frozen=True)
class BridgeConfig:
    lab_name: str = "LABORATORIO"
    dongle_to_pc: dict[str, str] = field(default_factory=dict)
    dongle_timeout_s: float = 35.0
    outage_min_dongles: int = 3
    outage_window_s: float = 5.0
    closing_hours: tuple[int, int] | None = None  # minutos desde medianoche (desde, hasta)


@dataclass
class _DongleState:
    power: int
    last_seen: float
    rssi: int
    offline: bool = False


def parse_brain_line(line: str) -> tuple[str, int, int] | None:
    """'@D,ID,1,-50' -> ('ID', 1, -50). Devuelve None si la línea no es de un dongle."""
    if not line.startswith("@D,"):
        return None
    parts = line.strip().split(",")
    if len(parts) < 4 or not parts[1]:
        return None
    try:
        power = int(parts[2])
        rssi = int(parts[3])
    except ValueError:
        return None
    if power not in (0, 1):
        return None
    return parts[1], power, rssi


def in_closing_hours(hours: tuple[int, int] | None, now: time.struct_time) -> bool:
    if hours is None:
        return False
    start, end = hours
    minute = now.tm_hour * 60 + now.tm_min
    if start <= end:
        return start <= minute < end
    return minute >= start or minute < end  # cruza la medianoche


class Bridge:
    def __init__(
        self,
        config: BridgeConfig,
        send: Callable[[DeviceReport], None],
        clock: Callable[[], float] = time.monotonic,
        local_time: Callable[[], time.struct_time] = time.localtime,
    ) -> None:
        self._config = config
        self._send = send
        self._clock = clock
        self._local_time = local_time
        self._dongles: dict[str, _DongleState] = {}
        self._pending_power_loss: dict[str, float] = {}

    # ---------- entradas ----------
    def handle_line(self, line: str) -> None:
        parsed = parse_brain_line(line)
        if parsed is None:
            if line.strip():
                logger.debug("Cerebro: %s", line.strip())
            return
        self.handle_dongle(*parsed)

    def handle_dongle(self, dongle_id: str, power: int, rssi: int) -> None:
        now = self._clock()
        state = self._dongles.get(dongle_id)

        if state is None:
            self._dongles[dongle_id] = _DongleState(power, now, rssi)
            logger.info(
                "Dongle detectado: %s (%s), energía=%s, señal=%s dBm",
                dongle_id,
                self._pc_name(dongle_id),
                "sí" if power == 0 else "NO",
                rssi,
            )
            if power == 1:
                self._pending_power_loss[dongle_id] = now
            return

        state.last_seen = now
        state.rssi = rssi
        if state.offline:
            state.offline = False
            self._report(dongle_id, LABEL_SIGNAL_BACK, "add")

        if power == state.power:
            return
        state.power = power

        if power == 1:
            # Se decide en tick(): ¿robo/desconexión o corte de luz general?
            self._pending_power_loss[dongle_id] = now
        elif dongle_id in self._pending_power_loss:
            del self._pending_power_loss[dongle_id]  # parpadeo: no se avisa
        else:
            self._report(dongle_id, LABEL_POWER_BACK, "add")

    def brain_connected(self, connected: bool, detail: str = "") -> None:
        label = LABEL_BRAIN_BACK if connected else LABEL_BRAIN_LOST
        logger.info("%s %s", label, detail)
        self._send(
            {
                "pc_name": self._config.lab_name,
                "device_name": label,
                "action": "add" if connected else "remove",
                "sys_name": detail or "cerebro",
            }
        )

    # ---------- revisión periódica ----------
    def tick(self) -> None:
        now = self._clock()
        self._resolve_power_losses(now)
        self._check_timeouts(now)

    def _resolve_power_losses(self, now: float) -> None:
        if not self._pending_power_loss:
            return
        if now - min(self._pending_power_loss.values()) < self._config.outage_window_s:
            return

        ids = list(self._pending_power_loss)
        self._pending_power_loss.clear()

        if len(ids) >= self._config.outage_min_dongles:
            if in_closing_hours(self._config.closing_hours, self._local_time()):
                logger.info(
                    "Cierre del laboratorio: %s equipos sin energía (normal)", len(ids)
                )
                return
            self._send(
                {
                    "pc_name": self._config.lab_name,
                    "device_name": f"Posible corte de luz: {len(ids)} equipos "
                    "perdieron energía al mismo tiempo",
                    "action": "change",
                    "sys_name": ", ".join(sorted(ids)),
                }
            )
            return

        for dongle_id in ids:
            state = self._dongles.get(dongle_id)
            if state is not None and state.power == 1:
                self._report(dongle_id, LABEL_POWER_LOST, "remove")

    def _check_timeouts(self, now: float) -> None:
        for dongle_id, state in self._dongles.items():
            if state.offline:
                continue
            if now - state.last_seen > self._config.dongle_timeout_s:
                state.offline = True
                self._report(dongle_id, LABEL_SIGNAL_LOST, "remove")

    # ---------- utilidades ----------
    def _pc_name(self, dongle_id: str) -> str:
        return self._config.dongle_to_pc.get(dongle_id, dongle_id)

    def _report(self, dongle_id: str, label: str, action: str) -> None:
        report: DeviceReport = {
            "pc_name": self._pc_name(dongle_id),
            "device_name": label,
            "action": action,
            "sys_name": dongle_id,
        }
        logger.info("Reporte: %s", report)
        self._send(report)
