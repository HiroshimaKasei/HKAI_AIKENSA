"""The station window (pywebview) allows downloads: part export .zip and results CSV are plain links."""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from aikensa import desktop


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
