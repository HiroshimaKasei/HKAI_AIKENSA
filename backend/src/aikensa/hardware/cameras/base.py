"""Camera driver interface and the shared ``Frame`` type.

Drivers must return a freshly allocated array from ``read()`` (never a reused buffer).

Rules (see AGENTS.md):
* Drivers return **BGR uint8** images.
* A ``Frame`` image is read-only and never mutated after creation; consumers that need to draw
  must ``frame.image.copy()`` first. This is what prevents the legacy cross-thread memory crashes.
"""

from __future__ import annotations

import abc
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np


class CameraError(RuntimeError):
    """Recoverable capture failure; the stream will retry. ``kind`` tells the operator screen which advice
    to show (see ``CameraStatus.error_kind``)."""

    kind = "error"


class UnsupportedCameraError(CameraError):
    """The connected camera is not one the station can inspect with (model / resolution). The message says
    why; the stream shows it and checks again slowly (the camera may be replaced)."""

    kind = "unsupported"


class CameraNotFoundError(CameraError):
    """The configured camera is not connected (``none_connected``: no camera at all is connected)."""

    def __init__(self, message: str, *, none_connected: bool = False) -> None:
        super().__init__(message)
        self.kind = "none_connected" if none_connected else "not_found"


class CameraNotChosenError(CameraError):
    """No camera (serial) is assigned to this role yet."""

    kind = "not_chosen"


@dataclass(frozen=True)
class Frame:
    camera_id: str
    image: np.ndarray  # HxWx3 BGR uint8, read-only
    seq: int
    timestamp: float = field(default_factory=time.time)

    @property
    def width(self) -> int:
        return int(self.image.shape[1])

    @property
    def height(self) -> int:
        return int(self.image.shape[0])


class CameraDriver(abc.ABC):
    """One physical (or simulated) camera. Methods are called from a single capture thread."""

    #: True when the driver applies ``rotate_180`` itself (e.g. sensor flip in hardware).
    handles_rotation: bool = False

    def __init__(self, camera_id: str) -> None:
        self.camera_id = camera_id

    @abc.abstractmethod
    def open(self) -> None: ...

    @abc.abstractmethod
    def read(self) -> np.ndarray:
        """Return the next BGR frame. Raise ``CameraError`` on a recoverable failure."""

    @abc.abstractmethod
    def close(self) -> None: ...

    def controls(self) -> list[dict[str, Any]]:
        """Adjustable image controls with current value and range (call from the capture thread only)."""
        return []

    def apply_controls(self, values: Any) -> list[str]:
        """Apply a ``CameraControls``; returns the names that could not be set (capture thread only)."""
        raise CameraError("this camera has no adjustable image controls")

    def describe(self) -> dict[str, Any]:
        return {}
