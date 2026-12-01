from abc import ABC, abstractmethod
from enum import Enum
from typing import TypedDict


class DeviceType(Enum):
    KEYBOARD = "keyboard"
    MOUSE = "mouse"
    MONITOR = "monitor"


class DeviceInfo(TypedDict):
    device_name: str
    action: str
    sys_name: str


class Monitor(ABC):
    def __init__(self):
        self._devices: dict[str, DeviceInfo] = {}
        self._is_running = False

    @abstractmethod
    def start_monitor(self) -> None:
        pass

    @abstractmethod
    def stop_monitor(self) -> None:
        pass

    @abstractmethod
    def _on_device_connected(self, device_info: DeviceInfo) -> None:
        pass

    @abstractmethod
    def _on_device_disconnected(self, device_id: str) -> None:
        pass

    @abstractmethod
    def get_connected_devices(self) -> list[DeviceInfo]:
        pass

    @abstractmethod
    def _get_device_info(self, device: object) -> DeviceInfo:
        pass
