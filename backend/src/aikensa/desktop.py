"""Native full-screen window for the station PC (pywebview -> Microsoft Edge WebView2).

Why not plain Edge kiosk mode: a dedicated window is not affected by browser updates, pop-ups,
swipe navigation or zoom settings, and it is one process the auto-start task can supervise.

The window shows a local "connecting..." page until the backend answers, so the start order of
backend and UI at Windows logon does not matter.
"""

from __future__ import annotations

import logging
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

_WAIT_HTML = """<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
background:#101418;color:#cfd8dc;font-family:'Segoe UI','Yu Gothic UI',sans-serif}
.b{text-align:center}.t{font-size:48px;font-weight:700;letter-spacing:4px}
.s{margin-top:16px;font-size:20px;opacity:.8}.m svg{width:120px;height:120px;margin-bottom:20px}
</style></head><body><div class="b"><div class="m">{logo}</div>
<div class="t">AIKENSA</div><div class="s">サーバー起動待ち… / Waiting for server…</div>
</div></body></html>"""


def _backend_ready(url: str) -> bool:
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/health", timeout=2) as r:
            return bool(r.status == 200)
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


def wait_html(logo_file: Path | None = None) -> str:
    """The page shown until the server answers, with the AIKENSA mark when its file is there."""
    logo = ""
    if logo_file is not None and logo_file.is_file():
        logo = logo_file.read_text(encoding="utf-8")
    return _WAIT_HTML.replace("{logo}", logo)


class WindowApi:
    """Called from the page as ``window.pywebview.api.<name>()`` (private attributes are not exposed)."""

    def __init__(self) -> None:
        self._window: object | None = None

    def close(self) -> None:
        window = self._window
        if window is not None:
            window.destroy()  # type: ignore[attr-defined]


def run_desktop(
    url: str, fullscreen: bool = True, wait_s: float = 120.0, logo_file: Path | None = None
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

    api = WindowApi()
    window = webview.create_window(
        WINDOW_TITLE,  # found by title when a second start brings it to the front
        html=wait_html(logo_file),
        fullscreen=fullscreen,
        width=1920,
        height=1080,
        background_color="#101418",
        js_api=api,  # window.pywebview.api.close() — the UI closes the window after 終了
    )
    api._window = window

    def navigate_when_ready() -> None:
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            if _backend_ready(url):
                window.load_url(url)
                return
            time.sleep(1.0)
        window.evaluate_js(
            "document.querySelector('.s').textContent="
            "'サーバーに接続できません / Cannot reach server: " + url + "'"
        )

    threading.Thread(target=navigate_when_ready, daemon=True).start()
    webview.start(private_mode=False)
    return 0
