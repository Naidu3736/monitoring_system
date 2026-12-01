from threading import Lock
from typing import ClassVar

import pyudev
from pc_monitoring.client.pc_client import ClientPC
from pc_monitoring.monitor import DeviceInfo, DeviceType, Monitor


class MonitorLinux(Monitor):
    LINUX_FILTERS: ClassVar[dict[DeviceType, dict[str, str]]] = {
        DeviceType.KEYBOARD: {"subsystem": "usb", "device_type": "usb_device"},
        DeviceType.MOUSE: {"subsystem": "usb", "device_type": "usb_device"},
        DeviceType.MONITOR: {"subsystem": "drm", "device_type": "drm_minor"},
    }

    def __init__(self, client: ClientPC | None = None):
        super().__init__()
        self._context = pyudev.Context()
        self._monitor = pyudev.Monitor.from_netlink(context=self._context)
        self._observer: pyudev.MonitorObserver | None = None
        self._devices_lock = Lock()
        self._client = client

        self.__set_filters_by()
        self.__load_connected_devices()

    def __set_filters_by(self):
        for device_type in DeviceType:
            filter_config = self.LINUX_FILTERS[device_type]
            subsystem = filter_config.get("subsystem")
            devtype = filter_config.get("device_type")

            if devtype:
                self._monitor.filter_by(subsystem=subsystem, device_type=devtype)
            else:
                self._monitor.filter_by(subsystem=subsystem)

    def __load_connected_devices(self):
        seen_devices: set[str] = set()

        for filter_config in self.LINUX_FILTERS.values():
            devices = self._context.list_devices(
                subsystem=filter_config["subsystem"],
                DEVTYPE=filter_config.get("device_type"),
            )

            for device in devices:
                device_id = self.__get_device_id(device)
                if device_id in seen_devices:
                    continue

                seen_devices.add(device_id)
                device_info = self._get_device_info(device)
                self._on_device_connected(device_info)

    def __handle_event(self, device: pyudev.Device):
        if device.action not in {"add", "remove", "change"}:
            return

        if device.action == "change" and device.subsystem != "drm":
            return

        device_id = self.__get_device_id(device)
        if device.action == "remove":
            with self._devices_lock:
                stored = self._devices.get(device_id)
            device_info = (
                self._get_device_info(device) if stored is None else stored.copy()
            )
        else:
            device_info = self._get_device_info(device)

        if device.action == "remove":
            device_info["action"] = "remove"
            self._on_device_disconnected(device_id)
        else:
            self._on_device_connected(device_info)

        # self._print_device_info(device_info)
        if self._client is not None:
            self._client.send_report(device_info)

    def start_monitor(self):
        if self._is_running:
            return

        self._observer = pyudev.MonitorObserver(
            monitor=self._monitor, callback=self.__handle_event, name="MonitorLinux"
        )

        self._observer.start()
        self._is_running = True

    def stop_monitor(self):
        if not self._is_running:
            return

        if not self._observer:
            return

        self._observer.stop()
        self._observer = None

        self._is_running = False

    def _on_device_connected(self, device_info: DeviceInfo) -> None:
        device_id = self.__get_device_id(device_info)
        with self._devices_lock:
            self._devices[device_id] = device_info.copy()

    def _on_device_disconnected(self, device_id: str) -> None:
        with self._devices_lock:
            _ = self._devices.pop(device_id, None)

    def get_connected_devices(self) -> list[DeviceInfo]:
        with self._devices_lock:
            return [device.copy() for device in self._devices.values()]

    def _print_device_info(self, device_info: DeviceInfo) -> None:
        print(f"Name: {device_info['device_name']}")
        print(f"Action: {device_info['action']}")
        print(f"System name: {device_info['sys_name']}")
        print("-" * 50)

    @staticmethod
    def __get_device_id(device: object) -> str:
        if isinstance(device, dict):
            return str(device["sys_name"])
        if isinstance(device, pyudev.Device):
            return str(device.sys_name)
        raise TypeError("Se esperaba un dispositivo pyudev o un reporte")

    def _get_device_info(self, device: object) -> DeviceInfo:
        if not isinstance(device, pyudev.Device):
            raise TypeError("Se esperaba un dispositivo pyudev")
        name = (
            device.get("ID_MODEL")
            or device.get("ID_MODEL_ENC")
            or device.get("ID_SERIAL")
            or device.get("DEVNAME")
            or device.sys_name
        )

        return {
            "device_name": str(name),
            "action": device.action or "add",
            "sys_name": str(device.sys_name),
        }
