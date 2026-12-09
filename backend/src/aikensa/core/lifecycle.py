"""Quit AIKENSA from the UI (the 終了 button).

``aikensa serve`` registers how to stop its uvicorn server; ``POST /api/system/quit`` calls
:func:`request_quit`. The server then shuts down cleanly (cameras, PLC and the results store are closed by the
app's lifespan) and the process exits with :data:`QUIT_EXIT`, which tells ``aikensa supervise`` and
``scripts/run.ps1`` that the stop was wanted: no restart, no "press a key" pause.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

QUIT_EXIT = 76  # exit code of `aikensa serve` after a quit from the UI (75 = already running)

_lock = threading.Lock()
_handler: Callable[[], None] | None = None
_requested = False


def set_quit_handler(handler: Callable[[], None] | None) -> None:
    """Register how to stop the server (None = quitting is not available, e.g. `serve --reload`)."""
    global _handler, _requested
    with _lock:
        _handler, _requested = handler, False


def can_quit() -> bool:
    with _lock:
        return _handler is not None


def quit_requested() -> bool:
    with _lock:
        return _requested


def request_quit(delay_s: float = 0.5) -> bool:
    """Stop the server after ``delay_s`` (so the HTTP answer still reaches the UI). False = not available."""
    global _requested
    with _lock:
        handler = _handler
        if handler is None:
            return False
        _requested = True
    timer = threading.Timer(delay_s, handler)
    timer.daemon = True
    timer.start()
    return True
