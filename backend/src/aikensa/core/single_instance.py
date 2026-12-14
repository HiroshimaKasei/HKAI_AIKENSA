"""One AIKENSA per PC: a Windows named mutex held for the life of the process.

Two servers on one PC would each load every AI model on the GPU and fight over the cameras and the PLC, so
``aikensa serve`` refuses to start while another server runs (on any port, station or Windows session), and
``aikensa supervise`` the same for a second supervisor. ``aikensa app`` (the station window) brings the open
window to the front instead of opening a second one.

Windows frees the mutex when the process ends, even after a crash, so there is never a stale lock to clean up.
``AIKENSA_SINGLE_INSTANCE=0`` turns the guard off (development only: two stations side by side).
"""

from __future__ import annotations

import os
import sys

ERROR_ALREADY_EXISTS = 183
# exit code of `serve` when another server already runs (the supervisor waits instead of restarting fast)
ALREADY_RUNNING_EXIT = 75

SERVER = "Global\\AIKENSA-server"  # all Windows sessions: there is one GPU
SUPERVISOR = "Global\\AIKENSA-supervisor"
WINDOW = "Local\\AIKENSA-window"  # per logged-on user: the window lives on that desktop

WINDOW_TITLE = "AIKENSA"


def enabled() -> bool:
    return os.environ.get("AIKENSA_SINGLE_INSTANCE", "1").strip().lower() not in ("0", "false", "no", "off")


class InstanceLock:
    """Holds a named mutex. ``acquired`` is False when another process already holds the same name."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.acquired = True
        self._handle: int | None = None
        if sys.platform != "win32" or not enabled():
            return
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
        handle = k32.CreateMutexW(None, False, name)
        if not handle:  # cannot create (rights): do not block the station over it
            return
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            k32.CloseHandle(wintypes.HANDLE(handle))
            self.acquired = False
            return
        self._handle = handle

    def release(self) -> None:
        if self._handle is not None:
            import ctypes
            from ctypes import wintypes

            ctypes.WinDLL("kernel32").CloseHandle(wintypes.HANDLE(self._handle))
            self._handle = None

    def __enter__(self) -> InstanceLock:
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


def wait_for_lock(name: str, timeout_s: float, poll_s: float = 0.25) -> InstanceLock:
    """Try to take ``name`` until ``timeout_s`` has passed (another process may be ending right now)."""
    import time

    deadline = time.monotonic() + timeout_s
    lock = InstanceLock(name)
    while not lock.acquired and time.monotonic() < deadline:
        time.sleep(poll_s)
        lock = InstanceLock(name)
    return lock


def bring_window_to_front(title: str = WINDOW_TITLE) -> bool:
    """Restore and focus the open station window. False when it was not found."""
    if sys.platform != "win32":
        return False
    import ctypes

    user32 = ctypes.WinDLL("user32")
    user32.FindWindowW.restype = ctypes.c_void_p
    hwnd = user32.FindWindowW(None, title)
    if not hwnd:
        return False
    sw_restore = 9
    if user32.IsIconic(ctypes.c_void_p(hwnd)):
        user32.ShowWindow(ctypes.c_void_p(hwnd), sw_restore)
    user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    return True
