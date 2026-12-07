import logging
from collections.abc import Callable
from threading import Event, Thread
from typing import Protocol, cast

logger = logging.getLogger(__name__)
_SHUTDOWN_SEND_WAIT_SECONDS = 5
_ENDSESSION_LOGOFF = 0x80000000
_ENDSESSION_CLOSEAPP = 0x00000001


class _WindowClass(Protocol):
    hInstance: int
    lpszClassName: str
    lpfnWndProc: Callable[[int, int, int, int], int]


class WindowsShutdownListener:
    def __init__(
        self,
        stop_event: Event,
        shutdown_event: Event,
        shutdown_send_complete: Event,
    ) -> None:
        self._stop_event = stop_event
        self._shutdown_event = shutdown_event
        self._shutdown_send_complete = shutdown_send_complete
        self._ready = Event()
        self._startup_error: Exception | None = None
        self._window_handle: int | None = None
        self._thread = Thread(
            target=self._run,
            name="WindowsShutdownListener",
            daemon=True,
        )
        self._thread.start()
        if not self._ready.wait(timeout=5):
            raise TimeoutError("No se pudo iniciar el listener de apagado de Windows")
        if self._startup_error is not None:
            raise RuntimeError(
                "No se pudo registrar el listener de apagado de Windows"
            ) from self._startup_error

    def _run(self) -> None:
        try:
            import win32api
            import win32gui

            class_name = (
                f"MonitoringClientShutdownWindow-{win32api.GetCurrentProcessId()}"
            )
            instance = win32api.GetModuleHandle(None)
            native_window_class = win32gui.WNDCLASS()
            window_class = cast(_WindowClass, cast(object, native_window_class))
            window_class.hInstance = instance
            window_class.lpszClassName = class_name
            window_class.lpfnWndProc = self._window_proc
            class_atom = win32gui.RegisterClass(native_window_class)
            self._window_handle = win32gui.CreateWindow(
                class_atom,
                class_name,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                instance,
                None,
            )
            self._ready.set()
            win32gui.PumpMessages()
            win32gui.UnregisterClass(class_atom, instance)
        except Exception as error:
            if not self._ready.is_set():
                self._startup_error = error
                self._ready.set()
                return
            logger.exception("Falló el listener de apagado de Windows")

    def _window_proc(
        self,
        window_handle: int,
        message: int,
        wparam: int,
        lparam: int,
    ) -> int:
        import win32con
        import win32gui

        if message == win32con.WM_QUERYENDSESSION:
            return 1

        if message == win32con.WM_ENDSESSION:
            if wparam and self._is_system_shutdown(lparam):
                self._notify_shutdown()
                _ = self._shutdown_send_complete.wait(
                    timeout=_SHUTDOWN_SEND_WAIT_SECONDS
                )
            return 0

        if message == win32con.WM_CLOSE:
            win32gui.DestroyWindow(window_handle)
            return 0

        if message == win32con.WM_DESTROY:
            win32gui.PostQuitMessage(0)
            return 0

        return int(win32gui.DefWindowProc(window_handle, message, wparam, lparam))

    @staticmethod
    def _is_system_shutdown(reason: int) -> bool:
        return (reason & (_ENDSESSION_LOGOFF | _ENDSESSION_CLOSEAPP)) == 0

    def _notify_shutdown(self) -> None:
        self._shutdown_event.set()
        self._stop_event.set()

    def close(self) -> None:
        if self._window_handle is None:
            return

        import win32con
        import win32gui

        win32gui.PostMessage(self._window_handle, win32con.WM_CLOSE, 0, 0)
        self._thread.join(timeout=2)
        if self._thread.is_alive():
            logger.warning("El listener de apagado de Windows no terminó a tiempo")
