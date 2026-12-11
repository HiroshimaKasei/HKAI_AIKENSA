"""Quit AIKENSA from the UI (the 終了 button).

``aikensa serve`` registers how to stop its uvicorn server; ``POST /api/system/quit`` calls
:func:`request_quit`. The server then shuts down cleanly (cameras, PLC and the results store are closed by the
app's lifespan) and the process exits with :data:`QUIT_EXIT`, which tells ``aikensa supervise`` and
``scripts/run.ps1`` that the stop was wanted: no restart, no "press a key" pause.

:func:`request_restart` (a new kind of machine chosen for this PC) stops the same way but exits with
:data:`RESTART_EXIT`: the supervisor and ``run.ps1`` start the server again at once.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

QUIT_EXIT = 76  # exit code of `aikensa serve` after a quit from the UI (75 = already running)
RESTART_EXIT = 77  # exit code of `aikensa serve` when the UI asked for a restart

_lock = threading.Lock()
_handler: Callable[[], None] | None = None
_requested = False
_restart = False


def set_quit_handler(handler: Callable[[], None] | None) -> None:
    """Register how to stop the server (None = quitting is not available, e.g. `serve --reload`)."""
    global _handler, _requested, _restart
    with _lock:
        _handler, _requested, _restart = handler, False, False


def can_quit() -> bool:
    with _lock:
        return _handler is not None


def quit_requested() -> bool:
    with _lock:
        return _requested


def restart_requested() -> bool:
    with _lock:
        return _restart


def request_restart(delay_s: float = 0.5) -> bool:
    """Stop the server and have it started again (exit code RESTART_EXIT). False = not available."""
    global _restart
    with _lock:
        if _handler is None:
            return False
        _restart = True
    return request_quit(delay_s, restart=True)


def request_quit(delay_s: float = 0.5, *, restart: bool = False) -> bool:
    """Stop the server after ``delay_s`` (so the HTTP answer still reaches the UI). False = not available."""
    global _requested
    with _lock:
        handler = _handler
        if handler is None:
            return False
        _requested = not restart
    timer = threading.Timer(delay_s, handler)
    timer.daemon = True
    timer.start()
    return True
