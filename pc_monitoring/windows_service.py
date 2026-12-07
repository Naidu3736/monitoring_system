import os
import sys
from pathlib import Path
from threading import Event
from typing import cast, final

PROJECT_ROOT = Path(__file__).resolve().parents[1]
_ = sys.path.insert(0, str(PROJECT_ROOT))

import servicemanager  # noqa: E402
import win32service  # noqa: E402
import win32serviceutil  # noqa: E402
from pc_monitoring.main import main  # noqa: E402


@final
class MonitoringClientService(win32serviceutil.ServiceFramework):
    _svc_name_ = "MonitoringClient"
    _svc_display_name_ = "Monitoring System Client"
    _svc_description_ = "Monitors devices and reports changes to the hub."

    def __init__(self, args: list[str]) -> None:
        super().__init__(args)
        self._stop_event = Event()
        self._shutdown_event = Event()

    def SvcStop(self) -> None:
        self.ReportServiceStatus(  # pyright: ignore[reportUnknownMemberType]
            win32service.SERVICE_STOP_PENDING
        )
        self._stop_event.set()

    def SvcShutdown(self) -> None:
        self.ReportServiceStatus(  # pyright: ignore[reportUnknownMemberType]
            win32service.SERVICE_STOP_PENDING
        )
        self._shutdown_event.set()
        self._stop_event.set()

    def SvcDoRun(self) -> None:
        os.chdir(PROJECT_ROOT)
        servicemanager.LogInfoMsg("Monitoring Client service starting.")
        main(self._stop_event, self._shutdown_event)


if __name__ == "__main__":
    raise SystemExit(
        cast(
            int,
            win32serviceutil.HandleCommandLine(  # pyright: ignore[reportUnknownMemberType]
                MonitoringClientService,
                serviceClassString=str(Path(__file__).resolve().with_suffix(""))
                + ".MonitoringClientService",
            ),
        )
    )
