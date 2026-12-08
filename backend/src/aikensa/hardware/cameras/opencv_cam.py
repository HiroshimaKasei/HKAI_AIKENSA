"""UVC / DirectShow camera through OpenCV (the legacy 23GO capture path).

Not yet validated on station hardware (Phase 2), but usable with any webcam for development.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from aikensa.domain.station import CameraRequirements
from aikensa.hardware.cameras.base import CameraDriver, CameraError, UnsupportedCameraError

_BACKENDS = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF, "any": cv2.CAP_ANY}


class OpenCVCamera(CameraDriver):
    def __init__(
        self,
        camera_id: str,
        index: int,
        backend: str = "dshow",
        fourcc: str | None = "MJPG",
        resolution: tuple[int, int] | None = None,
        fps: float | None = None,
        req: CameraRequirements | None = None,
    ) -> None:
        super().__init__(camera_id)
        self.req = req or CameraRequirements(enforce=False)
        self.index = index
        self.backend = backend
        self.fourcc = fourcc
        self.resolution = resolution
        self.fps = fps
        self._cap: cv2.VideoCapture | None = None

    def open(self) -> None:
        cap = cv2.VideoCapture(self.index, _BACKENDS[self.backend])
        if not cap.isOpened():
            raise CameraError(f"cannot open camera index {self.index} ({self.backend})")
        if self.fourcc:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*self.fourcc))
        if self.resolution:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.resolution[0])
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.resolution[1])
        if self.fps:
            cap.set(cv2.CAP_PROP_FPS, self.fps)
        self._cap = cap
        size = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        problem = self.req.size_problem(size, f"camera index {self.index}")
        if problem:
            raise UnsupportedCameraError(f"camera not supported: {problem}")

    def read(self) -> np.ndarray:
        if self._cap is None:
            raise CameraError("camera not open")
        ok, img = self._cap.read()
        if not ok or img is None:
            raise CameraError(f"read failed on camera index {self.index}")
        return img

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def describe(self) -> dict[str, Any]:
        info: dict[str, Any] = {"index": self.index, "backend": self.backend}
        if self._cap is not None:
            info["actual_resolution"] = [
                int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            ]
            info["actual_fps"] = float(self._cap.get(cv2.CAP_PROP_FPS))
        return info
