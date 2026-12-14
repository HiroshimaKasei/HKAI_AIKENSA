from __future__ import annotations

import asyncio
import contextlib
import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from aikensa.api.deps import AppState, get_state, get_ws_state
from aikensa.api.schemas import CameraStatusOut, DiscoverOut
from aikensa.api.streams import stream_until_closed
from aikensa.imageio import encode_jpeg

log = logging.getLogger(__name__)
router = APIRouter(tags=["cameras"])


@router.get("/api/cameras", response_model=list[CameraStatusOut])
def list_cameras(state: AppState = Depends(get_state)) -> list[CameraStatusOut]:
    return [CameraStatusOut.model_validate(s.describe()) for s in state.runtime.cameras.values()]


@router.get("/api/cameras/discover", response_model=DiscoverOut)
def discover_cameras(state: AppState = Depends(get_state)) -> DiscoverOut:
    """Physically connected cameras, whether each is supported (and why not) and which role uses it."""
    from aikensa.api.routes.settings import discovered

    devices, problem = discovered(state)
    return DiscoverOut(ic4=devices, sdk_problem=problem)


@router.get(
    "/api/cameras/{camera_id}/snapshot.jpg",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
async def snapshot(
    camera_id: str,
    max_width: int | None = Query(None, ge=64, le=8192),
    quality: int = Query(90, ge=30, le=100),
    state: AppState = Depends(get_state),
) -> Response:
    try:
        stream = state.runtime.camera(camera_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None
    frame = stream.latest()
    if frame is None:
        raise HTTPException(503, f"camera '{camera_id}' has no frame yet ({stream.status.state})")
    data = await run_in_threadpool(encode_jpeg, frame.image, quality, max_width)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.websocket("/ws/cameras/{camera_id}/preview")
async def preview(
    websocket: WebSocket,
    camera_id: str,
    fps: float = 10.0,
    max_width: int | None = None,
    state: AppState = Depends(get_ws_state),
) -> None:
    """Binary JPEG frames at most ``fps`` per second. Each message is one complete JPEG."""
    try:
        stream = state.runtime.camera(camera_id)
    except KeyError:
        await websocket.close(code=4404, reason="unknown camera")
        return
    await websocket.accept()
    ui = state.station.ui
    width = min(max_width or ui.preview_max_width, 4096)
    period = 1.0 / min(max(fps, 0.5), 30.0)

    async def frames() -> None:
        last_seq = -1
        while True:
            t0 = time.monotonic()
            frame = await run_in_threadpool(stream.wait_next, last_seq, 1.0)
            if frame is None:  # no new frame (camera stopped / error): back off, keep the socket open
                await asyncio.sleep(0.25)
                continue
            last_seq = frame.seq
            data = await run_in_threadpool(encode_jpeg, frame.image, ui.preview_jpeg_quality, width)
            await websocket.send_bytes(data)
            await asyncio.sleep(max(period - (time.monotonic() - t0), 0))

    try:
        await stream_until_closed(websocket, frames)
    finally:
        with contextlib.suppress(Exception):
            await websocket.close()
