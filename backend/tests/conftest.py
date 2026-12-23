from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from aikensa.core.settings import Settings
from aikensa.imageio import imwrite

REPO_ROOT = Path(__file__).resolve().parents[2]

TEST_STATION = """\
id: test
name: テスト
cameras:
  - id: cam1
    driver: file
    path: samples/日本語フォルダ
    fps: 20
  - id: cam2
    driver: synthetic
    resolution: [320, 240]
    fps: 20
io:
  driver: sim
  poll_interval_ms: 5
  trigger: { input: 0, debounce_ms: 10 }
"""


@pytest.fixture(autouse=True)
def _no_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never download anything (SAM 2 weights: only file:// sources work)."""
    monkeypatch.setenv("AIKENSA_NO_DOWNLOAD", "1")


@pytest.fixture(autouse=True)
def _names_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """The part files get class names in a thread at the start: done before a test goes on, or its result
    would depend on how busy the PC is."""
    from aikensa.runtime.station import StationRuntime

    start = StationRuntime.start

    def and_wait(self: StationRuntime) -> None:
        start(self)
        for t in threading.enumerate():
            if t.name == "class-names":
                t.join(30)

    monkeypatch.setattr(StationRuntime, "start", and_wait)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """A throw-away install root with one test station and two sample images (Japanese path)."""
    stations = tmp_path / "config" / "stations"
    stations.mkdir(parents=True)
    (stations / "test.yaml").write_text(TEST_STATION, encoding="utf-8")
    samples = tmp_path / "data" / "samples" / "日本語フォルダ"
    for i in range(2):
        img = np.full((60, 80, 3), 50 * (i + 1), np.uint8)
        imwrite(samples / f"img_{i}.png", img)
    return tmp_path


@pytest.fixture
def settings(home: Path) -> Settings:
    return Settings(station="test", home=home)


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    from aikensa.api.app import create_app

    app = create_app(settings, configure_logging=False)
    with TestClient(app) as c:
        yield c
