from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest

from aikensa.hardware.cameras.base import CameraDriver
from aikensa.hardware.cameras.sim import FileCamera, SyntheticCamera
from aikensa.hardware.cameras.stream import CameraStream
from aikensa.imageio import imread, imwrite


def test_imageio_roundtrip_japanese_path(tmp_path: Path) -> None:
    p = tmp_path / "新しいフォルダー" / "画像.png"
    img = np.random.default_rng(0).integers(0, 255, (20, 30, 3), dtype=np.uint8)
    imwrite(p, img)
    back = imread(p)
    assert back is not None
    assert np.array_equal(back, img)


def test_file_camera_cycles_and_loops(home: Path) -> None:
    cam = FileCamera("c", home / "data" / "samples" / "日本語フォルダ")
    cam.open()
    values = [int(cam.read()[0, 0, 0]) for _ in range(3)]
    assert values == [50, 100, 50]


def test_file_camera_empty_folder_gives_placeholder(tmp_path: Path) -> None:
    cam = FileCamera("c", tmp_path / "missing")
    cam.open()
    assert cam.read().shape == (720, 1280, 3)


def test_synthetic_camera_shape() -> None:
    cam = SyntheticCamera("c", (320, 240))
    cam.open()
    assert cam.read().shape == (240, 320, 3)


class _Marker(CameraDriver):
    def open(self) -> None: ...

    def close(self) -> None: ...

    def read(self) -> np.ndarray:
        img = np.zeros((2, 2, 3), np.uint8)
        img[0, 0] = 255  # top-left marker
        return img


def test_stream_frames_are_read_only_and_rotated() -> None:
    stream = CameraStream(_Marker("g"), "test", max_fps=100, rotate_180=True)
    stream.start()
    try:
        frame = stream.wait_next(-1, timeout=2)
        assert frame is not None
        assert frame.image[1, 1, 0] == 255  # marker moved to bottom-right
        with pytest.raises(ValueError):
            frame.image[0, 0, 0] = 1
        assert stream.status.state == "running"
    finally:
        stream.stop()
    assert stream.status.state == "stopped"


class _Flaky(CameraDriver):
    attempts = 0

    def open(self) -> None:
        _Flaky.attempts += 1
        if _Flaky.attempts < 2:
            raise RuntimeError("not plugged in")

    def close(self) -> None: ...

    def read(self) -> np.ndarray:
        return np.zeros((4, 4, 3), np.uint8)


def test_stream_recovers_from_open_failure() -> None:
    stream = CameraStream(_Flaky("f"), "test", max_fps=50)
    stream.start()
    try:
        deadline = time.monotonic() + 5
        while stream.status.state != "running" and time.monotonic() < deadline:
            time.sleep(0.05)
        assert stream.status.state == "running"
    finally:
        stream.stop()
