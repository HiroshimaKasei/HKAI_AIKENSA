"""Timer per part on the 検査 page: the seconds of the part file (``operator.timer``) count down, and below 0.

One :class:`PartTimer` belongs to the production controller, so the operator screen shows the same time after
a reload, in a second window, and after a visit to another page. It only counts: no result, counter or PLC
output depends on it.

- It starts full when a part is selected, and again with every result (OK / NG / RECHECK): that is when the
  next part begins. A capture that failed gives no result, so the time goes on where it was.
- It pauses while an inspection runs and while a 拘束 / 梱包 prompt waits for 確認 (or the next inspection).
- After a program start it waits, full, for the first result: nobody works on the remembered part yet.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any, Literal

from aikensa.domain.sounds import Prompt

Pause = Literal["inspect"] | Prompt


class PartTimer:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._known = False  # the part's seconds were read at least once
        self._seconds: float | None = None  # None = off for this part
        self._started = False
        self._pause: Pause | None = None
        self._elapsed = 0.0  # counted before _since
        self._since: float | None = None  # counting since

    def _count(self) -> None:
        """Add the time counted up to now; go on only when started and not paused."""
        now = self._clock()
        if self._since is not None:
            self._elapsed += now - self._since
        self._since = now if self._started and self._pause is None else None

    def _restart(self, seconds: float | None, pause: Pause | None) -> None:
        self._known, self._seconds, self._started, self._pause = True, seconds, True, pause
        self._elapsed, self._since = 0.0, None
        self._count()

    def restart(self, seconds: float | None, prompt: Prompt | None = None) -> None:
        """Full again: a part was selected, or a result came (with its 拘束 / 梱包 prompt: paused at once)."""
        with self._lock:
            self._restart(seconds, prompt if seconds is not None else None)

    def sync(self, seconds: float | None) -> None:
        """The part's setting now: switched on or changed while the part is in use = full again."""
        with self._lock:
            if not self._known:
                self._known, self._seconds = True, seconds
            elif seconds != self._seconds:
                self._restart(seconds, self._pause if self._pause == "inspect" else None)

    def inspecting(self) -> None:
        """An inspection starts (a prompt still open counts as done: the next part is on the jig)."""
        with self._lock:
            self._pause = "inspect"
            self._count()

    def inspected(self) -> None:
        """The inspection ended; without a result the time goes on where it was."""
        with self._lock:
            if self._pause == "inspect":
                self._pause = None
                self._count()

    def prompt_done(self) -> bool:
        """確認 on the prompt; False when none was holding the timer."""
        with self._lock:
            if self._pause is None or self._pause == "inspect":
                return False
            self._pause = None
            self._count()
            return True

    def snapshot(self) -> dict[str, Any] | None:
        """What the 検査 page shows; None = off. ``remaining_s`` is negative once the time is over."""
        with self._lock:
            if self._seconds is None:
                return None
            self._count()
            state = "paused" if self._pause else "running" if self._started else "waiting"
            return {
                "seconds": self._seconds,
                "remaining_s": round(self._seconds - self._elapsed, 2),
                "state": state,
                "pause": self._pause,
            }
