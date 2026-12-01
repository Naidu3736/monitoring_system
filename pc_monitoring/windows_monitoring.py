import re
from threading import Event, Lock, Thread
from typing import Any, Callable, Dict, List, Optional

import pythoncom
import wmi

from pc_monitoring.client.pc_client import ClientPC
from pc_monitoring.monitor import Monitor

# Dispositivo USB físico: USB\VID_xxxx&PID_xxxx\<serie>, sin &MI_ (interfaz)
_USB_DEVICE = re.compile(r'^USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4}\\[^\\]+$')


def _is_usb_device(device: Any) -> bool:
    pnp_id = str(getattr(device, 'PNPDeviceID', None) or '').upper()
    return bool(_USB_DEVICE.match(pnp_id))


class MonitorWindows(Monitor):
    # (clase WMI, notificaciones que se vigilan, filtro opcional)
    WATCHES = (
        ('Win32_PnPEntity', ('Creation', 'Deletion'), _is_usb_device),
        ('Win32_DesktopMonitor', ('Creation', 'Deletion', 'Modification'), None),
    )

    NOTIFICATIONS = {
        'Creation': 'add',
        'Deletion': 'remove',
        'Modification': 'change',
    }

    def __init__(self, client: Optional[ClientPC] = None):
        super().__init__()
        self._client = client
        self._devices_lock = Lock()
        self._stop_event = Event()
        self._workers: List[Thread] = []
        self._is_running = False
        self._wmi = wmi.WMI()

        self.__load_connected_devices()

    def __load_connected_devices(self):
        seen_devices = set()

        for class_name, _, predicate in self.WATCHES:
            for device in getattr(self._wmi, class_name)():
                if predicate and not predicate(device):
                    continue

                device_id = self.__get_device_id(device)
                if device_id in seen_devices:
                    continue

                seen_devices.add(device_id)
                device_info = self._get_device_info(device)
                device_info['action'] = 'add'
                self._on_device_connected(device_info)

    def start_monitor(self):
        if self._is_running:
            return

        self._stop_event.clear()
        self._workers = []

        for class_name, notifications, predicate in self.WATCHES:
            for notification in notifications:
                worker = Thread(
                    target=self.__consume_watcher,
                    args=(class_name, notification, predicate),
                    name=f'MonitorWindows-{class_name}-{notification}',
                    daemon=True,
                )
                worker.start()
                self._workers.append(worker)

        self._is_running = True

    def stop_monitor(self):
        if not self._is_running:
            return

        self._stop_event.set()
        for worker in self._workers:
            worker.join(timeout=2)

        self._workers = []
        self._is_running = False

    def __consume_watcher(
        self,
        class_name: str,
        notification: str,
        predicate: Optional[Callable[[Any], bool]],
    ):
        pythoncom.CoInitialize()
        try:
            connection = wmi.WMI()
            watcher = connection.watch_for(
                notification_type=notification,
                wmi_class=class_name,
            )
            action = self.NOTIFICATIONS[notification]

            while not self._stop_event.is_set():
                try:
                    device = watcher(timeout_ms=1000)
                except wmi.x_wmi_timed_out:
                    continue

                if predicate and not predicate(device):
                    continue

                device_info = self._get_device_info(device)
                device_info['action'] = action
                device_id = device_info['sys_name']

                if action == 'remove':
                    with self._devices_lock:
                        stored = self._devices.get(device_id)
                    if stored is None:
                        continue
                    device_info['device_name'] = stored['device_name']
                    self._on_device_disconnected(device_id)
                else:
                    with self._devices_lock:
                        already_known = device_id in self._devices
                    if action == 'add' and already_known:
                        continue
                    self._on_device_connected(device_info)

                self.__send_report(device_info)
        finally:
            pythoncom.CoUninitialize()

    def _on_device_connected(self, device_info: dict):
        device_id = device_info['sys_name']
        with self._devices_lock:
            self._devices[device_id] = dict(device_info)

    def _on_device_disconnected(self, device_id: str):
        with self._devices_lock:
            self._devices.pop(device_id, None)

    def _on_device_desconnected(self, device_id: str):
        self._on_device_disconnected(device_id)

    def get_connected_devices(self) -> List[dict]:
        with self._devices_lock:
            return [dict(device) for device in self._devices.values()]

    def _get_device_info(self, device: Any) -> Dict[str, Any]:
        device_id = self.__get_device_id(device)
        return {
            'device_name': self.__get_property(device, 'Name') or device_id,
            'action': 'change',
            'sys_name': device_id,
        }

    @staticmethod
    def __get_device_id(device: Any) -> str:
        return (
            MonitorWindows.__get_property(device, 'PNPDeviceID')
            or MonitorWindows.__get_property(device, 'DeviceID')
            or MonitorWindows.__get_property(device, 'Name')
        )

    @staticmethod
    def __get_property(device: Any, name: str) -> Optional[str]:
        value = getattr(device, name, None)
        return str(value) if value is not None else None

    def __send_report(self, device_info: dict):
        if self._client is not None:
            self._client.send_report(device_info)