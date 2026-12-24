"""The number of cameras of a machine is locked once it is chosen (設定 → カメラ).

Parts, homographies and layouts belong to the cameras they were made with, so a change is a step of its own:
somebody unlocks it on the Settings page, changes it, and saving locks it again. The lock is on for every PC
whose number of cameras was chosen (station file: ``cameras_decided``). Only the running program knows that it
is open now: a restart, or 15 minutes, closes it. It has nothing to do with the engineering password.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

log = logging.getLogger(__name__)

UNLOCKED_S = 15 * 60


class CameraLockedError(RuntimeError):
    pass


class CameraLock:
    def __init__(self, decided: Callable[[], bool]) -> None:
        self._decided = decided
        self._until = 0.0
        self._lock = threading.Lock()

    @property
    def seconds_left(self) -> int | None:
        """How long it stays open (None = nobody unlocked it)."""
        left = self._until - time.monotonic()
        return round(left) if left > 0 else None

    @property
    def locked(self) -> bool:
        return self.seconds_left is None and self._decided()

    def open(self) -> None:
        with self._lock:
            self._until = time.monotonic() + UNLOCKED_S
        log.warning("the number of cameras is unlocked for %d min", UNLOCKED_S // 60)

    def close(self) -> None:
        with self._lock:
            self._until = 0.0

    def check(self) -> None:
        if self.locked:
            raise CameraLockedError(
                "the number of cameras and the camera sets are locked: unlock them on 設定 → カメラ first"
            )
