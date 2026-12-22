from __future__ import annotations

import asyncio
import contextlib

from fastapi import APIRouter, Depends, HTTPException, WebSocket
from pydantic import BaseModel, Field

from aikensa.api.deps import AppState, get_state, get_ws_state
from aikensa.api.schemas import IoStatusOut
from aikensa.api.streams import stream_until_closed
from aikensa.hardware.io.sim import SimIo

router = APIRouter(tags=["io"])


class InputChange(BaseModel):
    value: bool | None = Field(None, description="Set the input to this value")
    pulse_ms: int | None = Field(None, ge=10, le=5000, description="Or press-and-release for this long")


class TriggerResponse(BaseModel):
    count: int
    accepted: bool = True
    reason: str | None = None  # why not: no_part / busy


def _sim(state: AppState) -> SimIo:
    sim = state.runtime.sim_io
    if sim is None:
        raise HTTPException(409, "inputs can only be changed on a simulated I/O unit (driver: sim)")
    return sim


@router.get("/api/io", response_model=IoStatusOut | None)
def io_state(state: AppState = Depends(get_state)) -> IoStatusOut | None:
    now = state.runtime.io_state()
    return None if now is None else IoStatusOut.model_validate(now)


@router.post("/api/io/sim/inputs/{bit}", status_code=204)
def set_sim_input(bit: int, body: InputChange, state: AppState = Depends(get_state)) -> None:
    sim = _sim(state)
    try:
        if body.pulse_ms is not None:
            sim.pulse_input(bit, body.pulse_ms)
        elif body.value is not None:
            sim.set_input(bit, body.value)
        else:
            raise HTTPException(422, "give either 'value' or 'pulse_ms'")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/api/trigger", response_model=TriggerResponse)
def manual_trigger(state: AppState = Depends(get_state)) -> TriggerResponse:
    """Software inspect button (same effect as the PLC trigger input)."""
    n, accepted, why = state.runtime.trigger("ui")
    return TriggerResponse(count=n, accepted=accepted, reason=why)


@router.websocket("/ws/events")
async def events(websocket: WebSocket, state: AppState = Depends(get_ws_state)) -> None:
    """JSON event stream: {type, ts, data}. Sends a 'hello' with recent history first."""
    await websocket.accept()

    async def stream() -> None:
        async with state.bus.subscribe() as queue:
            await websocket.send_json(
                {
                    "type": "hello",
                    "data": {
                        "station": state.station.id,
                        "recent": [e.to_dict() for e in state.bus.recent(50)],
                    },
                }
            )
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15)
                    await websocket.send_json(ev.to_dict())
                except TimeoutError:
                    await websocket.send_json({"type": "ping"})

    try:
        await stream_until_closed(websocket, stream)
    finally:
        with contextlib.suppress(Exception):
            await websocket.close()
