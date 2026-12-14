"""The station window (pywebview): downloads allowed (part export .zip, results CSV) and the loading page."""

from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any

import pytest

from aikensa import desktop
from aikensa.core import startup_status


def test_station_window_allows_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.ModuleType("webview")
    fake.settings = {"ALLOW_DOWNLOADS": False}  # type: ignore[attr-defined]

    class Window:
        def load_url(self, url: str) -> None: ...

        def evaluate_js(self, js: str) -> None: ...

    calls: list[str] = []

    def create_window(*_a: Any, **_k: Any) -> Window:
        return Window()

    def start(**_k: Any) -> None:
        calls.append("start")

    fake.create_window = create_window  # type: ignore[attr-defined]
    fake.start = start  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "webview", fake)
    monkeypatch.setattr(desktop, "_backend_ready", lambda _url: False)

    assert desktop.run_desktop("http://127.0.0.1:1", fullscreen=False, wait_s=0) == 0
    assert fake.settings["ALLOW_DOWNLOADS"] is True  # type: ignore[attr-defined]
    assert calls == ["start"]


# --- the loading page: shown at once, follows data/logs/startup.json until the server answers -------------


def test_startup_status_steps_are_merged_and_reset(tmp_path: Path) -> None:
    f = startup_status.status_file(tmp_path / "logs")
    assert startup_status.read(f) is None
    startup_status.write(f, "update", "done", "up_to_date", head="abc1234")
    startup_status.write(f, "server", "running", "starting")
    st = startup_status.read(f)
    assert st is not None and set(st["steps"]) == {"update", "server"}
    assert st["steps"]["update"] == {"state": "done", "code": "up_to_date", "args": {"head": "abc1234"}}
    startup_status.reset(f)
    assert startup_status.read(f)["steps"] == {}  # type: ignore[index]
    f.write_text("{broken", encoding="utf-8")
    assert startup_status.read(f) is None  # never raises: the page then shows the plain waiting state


def test_startup_status_reads_the_powershell_file(tmp_path: Path) -> None:
    # Set-StartupStatus (scripts/_common.ps1) writes the same format; ConvertTo-Json of PowerShell 5.1
    f = tmp_path / "startup.json"
    f.write_text(
        '{"steps":{"update":{"args":{"n":"3"},"code":"behind","state":"done"}},'
        '"session":1765700000.123,"updated":1765700001.5}',
        encoding="utf-8-sig",
    )
    st = startup_status.read(f)
    assert st is not None and st["steps"]["update"]["args"] == {"n": "3"}


def _ids(view: dict[str, Any]) -> list[tuple[str, str, str]]:
    return [(r["id"], r["state"], r["code"]) for r in view["steps"]]


def test_loading_view_follows_the_start() -> None:
    t0 = 1_000_000.0
    st = {
        "session": t0,
        "updated": t0 + 5,
        "steps": {
            "update": {"state": "done", "code": "behind", "args": {"n": "2"}},
            "install": {"state": "running", "code": "ui", "args": {}},
        },
    }
    v = desktop.loading_view(st, t0 + 600, t0, ready=False, wait_s=120)
    assert _ids(v) == [
        ("update", "done", "behind"),
        ("install", "running", "ui"),
        ("server", "pending", "waiting"),  # starts after the update
        ("screen", "pending", "loading"),
    ]
    assert v["error"] is None  # an npm build may take minutes: no time-out while it runs
    assert v["since"] == t0

    st["steps"]["install"] = {"state": "done", "code": "done", "args": {}}  # type: ignore[index]
    st["steps"]["server"] = {"state": "running", "code": "runtime", "args": {}}  # type: ignore[index]
    v = desktop.loading_view(st, t0 + 60, t0, ready=False, wait_s=120)
    assert v["error"] is None and ("server", "running", "runtime") in _ids(v)
    assert desktop.loading_view(st, t0 + 600, t0, ready=False, wait_s=120)["error"]["code"] == "timeout"

    v = desktop.loading_view(st, t0 + 61, t0, ready=True, wait_s=120)
    assert _ids(v)[-2:] == [("server", "done", "ready"), ("screen", "running", "loading")]
    assert v["error"] is None


def test_loading_view_shows_a_failed_start_and_ignores_an_old_one() -> None:
    t0 = 1_000_000.0
    failed = {
        "session": t0,
        "updated": t0 + 3,
        "steps": {"server": {"state": "failed", "code": "failed", "args": {"code": "1"}}},
    }
    v = desktop.loading_view(failed, t0 + 4, t0, ready=False, wait_s=120)
    assert v["error"] == {"code": "failed", "args": {"code": "1"}}

    old = {**failed, "updated": t0 - desktop.STALE_S - 1}  # yesterday's start: not this one
    v = desktop.loading_view(old, t0 + 4, t0, ready=False, wait_s=120)
    assert _ids(v) == [("server", "running", "waiting"), ("screen", "pending", "loading")]
    assert v["error"] is None

    # "server done" but it does not answer: it has stopped since, keep waiting
    done = {"session": t0, "updated": t0, "steps": {"server": {"state": "done", "code": "ready"}}}
    assert ("server", "running", "waiting") in _ids(desktop.loading_view(done, t0 + 1, t0, False, 120))


def test_loading_page_gets_the_address_and_log_folder(tmp_path: Path) -> None:
    html = desktop.loading_html(None, 'http://127.0.0.1:8000/"x', tmp_path)
    assert "__URL__" not in html and "__LOGS__" not in html and "__LOGO__" not in html
    assert '"http://127.0.0.1:8000/\\"x"' in html  # a JS string, quotes escaped
    assert "window.aikensaStatus" in html and "もう一度ダブルクリック" in html
