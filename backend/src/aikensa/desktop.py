"""Native full-screen window for the station PC (pywebview -> Microsoft Edge WebView2).

Why not plain Edge kiosk mode: a dedicated window is not affected by browser updates, pop-ups,
swipe navigation or zoom settings, and it is one process the auto-start task can supervise.

The window opens first, before the update check and the server: it shows a local loading page at once
(so nobody double-clicks the shortcut again), with the start-up steps written to ``data/logs/startup.json``
(``core.startup_status``) by the start scripts and the server, and loads the UI as soon as the server answers.
The start order of backend and window at Windows logon does not matter.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from aikensa.core import startup_status

log = logging.getLogger(__name__)

# A status older than this (last change before the window opened) belongs to an earlier start.
STALE_S = 30 * 60
# Steps that may take minutes without a sign of life (git fetch, uv sync, npm build): no time-out then.
LONG_STEPS = ("update", "install")

# the loading page: logo, steps, elapsed time, error panel; own ja / en texts (no i18n before the UI loads)
LOADING_PAGE = Path(__file__).parent / "assets" / "loading.html"


def _backend_ready(url: str) -> bool:
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/health", timeout=2) as r:
            return bool(r.status == 200)
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


def loading_html(logo_file: Path | None = None, url: str = "", logs_dir: Path | None = None) -> str:
    """The page shown until the server answers, with the AIKENSA mark when its file is there."""
    logo = ""
    if logo_file is not None and logo_file.is_file():
        logo = logo_file.read_text(encoding="utf-8")
    return (
        LOADING_PAGE.read_text(encoding="utf-8")
        .replace("__LOGO__", logo)
        .replace("__URL__", json.dumps(url))
        .replace("__LOGS__", json.dumps(str(logs_dir or "")))
    )


def loading_view(
    status: dict[str, Any] | None, now: float, opened: float, ready: bool, wait_s: float
) -> dict[str, Any]:
    """What the loading page shows: the steps of this start, and an error when it failed or takes too long.

    ``status`` = core.startup_status.read(); ``opened`` = when the window opened;
    ``ready`` = the server answers.
    """
    if status is not None and float(status.get("updated") or 0) < opened - STALE_S:
        status = None  # an earlier start
    steps: dict[str, dict[str, Any]] = dict((status or {}).get("steps") or {})
    rows = [{"id": k, **steps[k]} for k in LONG_STEPS if isinstance(steps.get(k), dict)]
    busy = any(r.get("state") == "running" for r in rows)  # update / install: may take minutes
    server = steps.get("server") if isinstance(steps.get("server"), dict) else None
    if ready:
        server = {"state": "done", "code": "ready", "args": {}}
    elif server is None or server.get("state") == "done":  # done but not answering: it has stopped since
        server = {"state": "pending" if busy else "running", "code": "waiting", "args": {}}
    rows.append({"id": "server", **server})
    rows.append({"id": "screen", "state": "running" if ready else "pending", "code": "loading", "args": {}})
    for r in rows:
        r.setdefault("code", "")
        r["args"] = r.get("args") or {}

    error: dict[str, Any] | None = None
    if not ready:
        last = max(opened, float((status or {}).get("updated") or 0))
        failed = [r for r in rows if r.get("state") == "failed"]
        if failed:
            error = {"code": "failed", "args": failed[0]["args"]}
        elif not busy and now - last > wait_s:
            error = {"code": "timeout", "args": {}}
    since = float(status.get("session") or opened) if status else opened
    return {"steps": rows, "since": since, "error": error}


class WindowApi:
    """Called from the page as ``window.pywebview.api.<name>()`` (private attributes are not exposed)."""

    def __init__(self) -> None:
        self._window: object | None = None

    def close(self) -> None:
        window = self._window
        if window is not None:
            window.destroy()  # type: ignore[attr-defined]


def run_desktop(
    url: str,
    fullscreen: bool = True,
    wait_s: float = 120.0,
    logo_file: Path | None = None,
    logs_dir: Path | None = None,
) -> int:
    try:
        import webview
    except ImportError:
        print("pywebview is not installed. Run: uv sync --extra desktop   (in backend/)")
        return 2

    from aikensa.core.single_instance import WINDOW_TITLE

    # pywebview blocks downloads by default: the part export (.zip) and the results CSV would do nothing.
    # Allowed, WebView2 saves them like Edge does (the Downloads folder, with its download bubble).
    webview.settings["ALLOW_DOWNLOADS"] = True

    opened = time.time()
    api = WindowApi()
    window = webview.create_window(
        WINDOW_TITLE,  # found by title when a second start brings it to the front
        html=loading_html(logo_file, url, logs_dir),
        fullscreen=fullscreen,
        width=1920,
        height=1080,
        background_color="#101418",
        js_api=api,  # window.pywebview.api.close() — the UI closes the window after 終了
    )
    api._window = window
    status_path = startup_status.status_file(logs_dir) if logs_dir is not None else None
    stop = threading.Event()  # the window was closed
    ready = threading.Event()  # the server answers

    def poll_server() -> None:
        # its own thread: on Windows a refused connection takes ~2 s, the page must not wait for that
        while not stop.is_set() and not ready.is_set():
            if _backend_ready(url):
                ready.set()
                return
            stop.wait(0.5)

    def show_progress() -> None:
        while not stop.is_set():
            status = startup_status.read(status_path) if status_path is not None else None
            is_ready = ready.is_set()
            view = loading_view(status, time.time(), opened, is_ready, wait_s)
            with contextlib.suppress(Exception):  # the page may not be there yet / any more
                window.evaluate_js(f"window.aikensaStatus&&window.aikensaStatus({json.dumps(view)})")
            if is_ready:
                stop.wait(0.3)  # let "opening the screen" show for a moment
                window.load_url(url)
                return
            stop.wait(0.5)

    threading.Thread(target=poll_server, daemon=True).start()
    threading.Thread(target=show_progress, daemon=True).start()
    try:
        webview.start(private_mode=False)
    finally:
        stop.set()
    return 0
