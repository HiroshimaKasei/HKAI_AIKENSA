"""Thread-safe event bus: hardware/engine threads publish, asyncio consumers (WebSockets) subscribe.

Publishers never block. Each subscriber has a bounded queue; when it is full the oldest event is
dropped, so a slow browser can never stall the inspection pipeline.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Event:
    type: str
    data: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "ts": self.ts, "data": self.data}


class _Subscriber:
    def __init__(self, loop: asyncio.AbstractEventLoop, maxsize: int) -> None:
        self.loop = loop
        self.queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=maxsize)

    def offer(self, ev: Event) -> None:
        """Runs on the subscriber's loop."""
        if self.queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self.queue.get_nowait()
        self.queue.put_nowait(ev)


class EventBus:
    def __init__(self, history: int = 200) -> None:
        self._subs: set[_Subscriber] = set()
        self._lock = threading.Lock()
        self._history: deque[Event] = deque(maxlen=history)

    def publish(self, type_: str, **data: Any) -> Event:
        ev = Event(type=type_, data=data)
        with self._lock:
            self._history.append(ev)
            subs = list(self._subs)
        for s in subs:
            try:
                s.loop.call_soon_threadsafe(s.offer, ev)
            except RuntimeError:  # loop closed
                with self._lock:
                    self._subs.discard(s)
        log.debug("event %s %s", type_, data)
        return ev

    def recent(self, limit: int = 50) -> list[Event]:
        with self._lock:
            return list(self._history)[-limit:]

    @contextlib.asynccontextmanager
    async def subscribe(self, maxsize: int = 256) -> AsyncIterator[asyncio.Queue[Event]]:
        sub = _Subscriber(asyncio.get_running_loop(), maxsize)
        with self._lock:
            self._subs.add(sub)
        try:
            yield sub.queue
        finally:
            with self._lock:
                self._subs.discard(sub)
