"""Websocket streams end as soon as the client goes away (終了 used to wait 15 s for /ws/events)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi import WebSocketDisconnect

from aikensa.api.streams import stream_until_closed


class FakeSocket:
    """receive() reports a disconnect after ``after`` seconds (None = never)."""

    def __init__(self, after: float | None) -> None:
        self.after = after

    async def receive(self) -> dict[str, Any]:
        if self.after is None:
            await asyncio.Event().wait()
        await asyncio.sleep(self.after or 0)
        return {"type": "websocket.disconnect", "code": 1000}


def test_a_closed_socket_stops_a_quiet_stream() -> None:
    stopped: list[str] = []

    async def quiet() -> None:  # like /ws/events between two pings: never sends
        try:
            await asyncio.sleep(60)
        finally:
            stopped.append("cancelled")

    async def main() -> float:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        await stream_until_closed(FakeSocket(0.05), quiet)  # type: ignore[arg-type]
        return loop.time() - t0

    assert asyncio.run(main()) < 1.0
    assert stopped == ["cancelled"]


def test_the_stream_ending_ends_it_and_errors_are_kept() -> None:
    async def gone() -> None:
        raise WebSocketDisconnect(1001)

    async def broken() -> None:
        raise ValueError("bug")

    asyncio.run(stream_until_closed(FakeSocket(None), gone))  # type: ignore[arg-type]  # a socket gone: just ends
    with pytest.raises(ValueError, match="bug"):  # a real error is not hidden
        asyncio.run(stream_until_closed(FakeSocket(None), broken))  # type: ignore[arg-type]
