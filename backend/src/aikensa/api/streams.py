"""Server -> client websocket streams (events, camera / merge / part live views).

None of them reads from its socket, so without a watcher a closed socket is only noticed on the next send:
``/ws/events`` sends nothing for up to 15 s, and uvicorn waits for every open stream before the process
exits, so 終了 (and a restart) took 15 s. :func:`stream_until_closed` ends a stream as soon as the client
goes away or the server shuts down.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable

from fastapi import WebSocket, WebSocketDisconnect

# a send / receive on a socket that is gone: the stream simply ends
GONE = (WebSocketDisconnect, RuntimeError)


async def _closed(websocket: WebSocket) -> None:
    """Returns when the client closes the socket (messages from the client are ignored)."""
    with contextlib.suppress(*GONE):
        while (await websocket.receive())["type"] != "websocket.disconnect":
            pass


async def stream_until_closed(websocket: WebSocket, stream: Callable[[], Awaitable[None]]) -> None:
    """Run ``stream()`` (an accepted socket's send loop) until it ends or the socket closes; stop both."""
    tasks = [asyncio.ensure_future(stream()), asyncio.ensure_future(_closed(websocket))]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    for t in done:
        exc = None if t.cancelled() else t.exception()
        if exc is not None and not isinstance(exc, GONE):
            raise exc
