"""Simulated cameras: replay image files, or generate a synthetic test pattern."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from aikensa.hardware.cameras.base import CameraDriver, CameraError
from aikensa.imageio import imread

log = logging.getLogger(__name__)


def _message_frame(text: str, size: tuple[int, int] = (1280, 720)) -> np.ndarray:
    w, h = size
    img = np.full((h, w, 3), 40, np.uint8)
    cv2.putText(img, text, (40, h // 2), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 200, 255), 2, cv2.LINE_AA)
    return img


class FileCamera(CameraDriver):
    """Cycles through the images in a folder. Japanese / non-ASCII paths are supported."""

    def __init__(self, camera_id: str, folder: Path, pattern: str = "*.png", loop: bool = True) -> None:
        super().__init__(camera_id)
        self.folder = folder
        self.pattern = pattern
        self.loop = loop
        self._files: list[Path] = []
        self._idx = 0

    def open(self) -> None:
        self._files = (
            sorted(p for p in self.folder.glob(self.pattern) if p.is_file()) if self.folder.is_dir() else []
        )
        self._idx = 0
        if not self._files:
            log.warning("FileCamera %s: no '%s' images in %s", self.camera_id, self.pattern, self.folder)

    def read(self) -> np.ndarray:
        if not self._files:
            return _message_frame(f"NO IMAGES: {self.folder.name}/{self.pattern}")
        if self._idx >= len(self._files):
            if not self.loop:
                raise CameraError("end of image folder")
            self._idx = 0
        path = self._files[self._idx]
        self._idx += 1
        img = imread(path)
        if img is None:
            raise CameraError(f"cannot decode {path.name}")
        return img

    def close(self) -> None:
        self._files = []

    @property
    def current_file(self) -> Path | None:
        return self._files[self._idx - 1] if self._files and self._idx > 0 else None

    def describe(self) -> dict[str, Any]:
        cur = self.current_file
        return {"folder": str(self.folder), "files": len(self._files), "current": cur.name if cur else None}


class SyntheticCamera(CameraDriver):
    """A dark rubber strip with evenly spaced bright 'clips' scrolling slowly, plus an overlay."""

    def __init__(self, camera_id: str, resolution: tuple[int, int] = (1920, 1080)) -> None:
        super().__init__(camera_id)
        self.w, self.h = resolution
        self._t0 = time.monotonic()
        self._n = 0
        self._base: np.ndarray | None = None

    def open(self) -> None:
        grad = np.linspace(70, 140, self.w, dtype=np.uint8)
        base = np.repeat(np.repeat(grad[None, :, None], self.h, axis=0), 3, axis=2)
        y0, y1 = int(self.h * 0.42), int(self.h * 0.58)
        base[y0:y1] = (25, 25, 25)
        self._base = base

    def read(self) -> np.ndarray:
        if self._base is None:
            self.open()
        assert self._base is not None
        img = self._base.copy()
        self._n += 1
        elapsed = time.monotonic() - self._t0
        pitch = max(self.w // 10, 40)
        shift = int(elapsed * 40) % pitch
        cy, cw, ch = self.h // 2, max(self.w // 60, 8), int(self.h * 0.12)
        for x in range(shift, self.w, pitch):
            cv2.rectangle(img, (x - cw, cy - ch // 2), (x + cw, cy + ch // 2), (215, 215, 215), -1)
        scale = max(self.w / 1600, 0.6)
        cv2.putText(
            img,
            f"{self.camera_id}  SYNTHETIC  #{self._n}  {time.strftime('%H:%M:%S')}",
            (int(30 * scale), int(60 * scale)),
            cv2.FONT_HERSHEY_SIMPLEX,
            scale,
            (255, 255, 255),
            max(int(2 * scale), 1),
            cv2.LINE_AA,
        )
        return img

    def close(self) -> None:
        self._base = None

    def describe(self) -> dict[str, Any]:
        return {"resolution": [self.w, self.h]}
