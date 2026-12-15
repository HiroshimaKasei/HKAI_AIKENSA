"""Inspections come first on the GPU.

The production controller says here when an inspection (or the warm-up of a part) begins and ends. Whoever
else uses the GPU (the local AI assistant) registers and gets out of the way in between. Without a listener
nothing happens: AIKENSA then works exactly as without the assistant.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class GpuGuest:
    pause: Callable[[], None]  # an inspection begins: stop using the GPU now (called on the trigger's thread)
    resume: Callable[[], None]
    part_loaded: Callable[[str], None]  # the models of this part were just loaded (inspection thread)


class GpuPriority:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running = 0
        self._guest: GpuGuest | None = None
        self._idle = threading.Event()
        self._idle.set()

    def register(self, guest: GpuGuest | None) -> None:
        with self._lock:
            self._guest = guest
            if guest is not None and self._running:
                self._call(guest.pause)

    @property
    def busy(self) -> bool:
        return not self._idle.is_set()

    def wait_idle(self, timeout: float | None = None) -> bool:
        return self._idle.wait(timeout)

    def begin(self) -> None:
        with self._lock:  # pause and resume never overtake each other
            self._running += 1
            if self._running == 1:
                self._idle.clear()
                if self._guest:
                    self._call(self._guest.pause)

    def end(self) -> None:
        with self._lock:
            self._running -= 1
            if self._running == 0:
                self._idle.set()
                if self._guest:
                    self._call(self._guest.resume)

    @contextmanager
    def inspection(self) -> Iterator[None]:
        self.begin()
        try:
            yield
        finally:
            self.end()

    def part_loaded(self, part: str) -> None:
        guest = self._guest
        if guest:
            self._call(guest.part_loaded, part)

    @staticmethod
    def _call(fn: Callable[..., None], *args: object) -> None:
        try:
            fn(*args)
        except Exception as exc:  # never disturb an inspection
            log.error("GPU guest: %s", exc)
