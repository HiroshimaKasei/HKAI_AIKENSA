"""AGC machine (branch agc): the 検査 screen, 設定 → AGC, the I/O page's registers and the virtual PLC.

Every route answers 404 on a station without ``agc:`` in its station file.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from aikensa.agc.machine import AgcBusy, AgcMachine
from aikensa.api.deps import AppState, get_state

router = APIRouter(tags=["agc"])

PhaseName = Literal["set", "tape", "reinspection"]


def _agc(state: AppState) -> AgcMachine:
    if state.runtime.agc is None:
        raise HTTPException(404, "this station is not an AGC machine")
    return state.runtime.agc


# -- models -----------------------------------------------------------------------------------------
class AgcPartRef(BaseModel):
    id: str
    name: dict[str, str | None]
    plc_code: int
    positions: int | None = None


class AgcPlcWords(BaseModel):
    part_number: int
    instruction: int
    iv4_lot: bool


class AgcServerOut(BaseModel):
    host: str
    port: int
    listening: bool
    clients: int
    connected: bool
    error: str | None


class AgcMySqlOut(BaseModel):
    state: str
    last_error: str | None
    database: str
    table: str
    pending: int
    oldest: str | None


class AgcPair(BaseModel):
    ok: int
    ng: int


class AgcCountersOut(BaseModel):
    part: int
    lot: str | None
    lot_counts: AgcPair
    today: AgcPair
    today_total: int = Field(description="本日合計: OK + NG positions of today, every AGC part")
    per_hour: float = Field(description="時間当たり (breaks taken out)")


class AgcPhaseOut(BaseModel):
    phase: PhaseName
    ts: str
    part_id: str
    lot: str | None
    serial: str | None
    source: str
    jpegs: int
    result: dict[str, Any] = Field(description="positions, words, counts (agc/tray.py TrayResult.to_json)")


class AgcStatusOut(BaseModel):
    part: AgcPartRef | None
    manual_part: str | None
    lot: str | None
    serial: str | None
    plc: AgcPlcWords | None
    busy: PhaseName | None
    statuses: list[str | None] = Field(
        description="per position: absent / set_ok / set_ng / tape_ok / tape_ng"
    )
    last: dict[str, AgcPhaseOut]
    counters: AgcCountersOut | None
    camera: str
    tape_camera: str | None
    server: AgcServerOut
    mysql: AgcMySqlOut
    parts: list[AgcPartRef]
    virtual_plc: bool


class AgcInspectIn(BaseModel):
    phase: PhaseName


class AgcAdjustIn(BaseModel):
    ok_delta: int = Field(0, ge=-1000, le=1000)
    ng_delta: int = Field(0, ge=-1000, le=1000)


class AgcManualPartIn(BaseModel):
    part_id: str | None = Field(
        None, description="日常点検: this part instead of the PLC's; None = the PLC's"
    )


class AgcSettingValues(BaseModel):
    camera: str
    tape_camera: str | None
    plc_host: str
    plc_port: int
    allow_shutdown: bool
    pause_ms: int
    mysql_database: str
    mysql_table: str


class AgcSettingsIn(BaseModel):
    """Only the keys sent change. null = back to the station file; tape_camera "" = no tape camera."""

    camera: str | None = None
    tape_camera: str | None = None
    plc_host: str | None = None
    plc_port: int | None = Field(None, ge=1, le=65535)
    allow_shutdown: bool | None = None
    pause_ms: int | None = Field(None, ge=0, le=2000)
    mysql_database: str | None = None
    mysql_table: str | None = None


class AgcCameraRef(BaseModel):
    id: str
    driver: str


class AgcSettingsOut(BaseModel):
    values: AgcSettingValues
    station: AgcSettingValues = Field(description="the station file's values (what 元に戻す gives)")
    local: list[str] = Field(description="settings this PC changed")
    cameras: list[AgcCameraRef]
    virtual_plc: bool
    server: AgcServerOut
    mysql: AgcMySqlOut


class AgcRegistersOut(BaseModel):
    read: dict[str, int | list[int]]
    write: dict[str, int]
    decoded: dict[str, Any]
    map: dict[str, Any]
    ts: str


class AgcPlcWriteIn(BaseModel):
    words: dict[int, int] = Field(description="register address -> value (0..65535)")


class AgcRunOut(BaseModel):
    id: int
    ts: str
    part_id: str
    partName: int
    phase: str
    instruction: int
    trigger: str
    lotNumber: str | None
    serialNumber: str | None
    inspector: str | None
    ok: int
    ng: int
    absent: int
    pallet_error: int
    source: str
    duration_ms: float | None
    detail: dict[str, Any]


# -- routes -----------------------------------------------------------------------------------------
@router.get("/api/agc/status", response_model=AgcStatusOut)
def agc_status(state: AppState = Depends(get_state)) -> AgcStatusOut:
    return AgcStatusOut.model_validate(_agc(state).status())


@router.get("/api/agc/strips/{index}.jpg", responses={200: {"content": {"image/jpeg": {}}}})
async def agc_strip(
    index: int,
    source: Literal["live", "set", "tape", "reinspection"] = "live",
    state: AppState = Depends(get_state),
) -> Response:
    """One position (1..n): ``live`` = cut from a fresh frame; otherwise the result picture of that phase."""
    m = _agc(state)
    if source == "live":
        try:
            jpegs = await run_in_threadpool(m.controller.live_strips)
        except Exception as exc:
            raise HTTPException(503, f"no live picture: {exc}") from None
    else:
        view = m.controller.last.get(source)
        jpegs = view.jpegs if view else []
    if not 1 <= index <= len(jpegs):
        raise HTTPException(404, "no picture for this position")
    return Response(jpegs[index - 1], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/api/agc/inspect", status_code=202)
def agc_inspect(body: AgcInspectIn, state: AppState = Depends(get_state)) -> None:
    """Inspect the tray now (検査 / テープ検査 buttons): stored and shown, never written to the PLC."""
    m = _agc(state)
    if m.controller.part is None:
        raise HTTPException(409, "no part selected")
    m.controller.request(body.phase, "ui")


@router.post("/api/agc/counters", response_model=AgcCountersOut | None)
def agc_adjust(body: AgcAdjustIn, state: AppState = Depends(get_state)) -> AgcCountersOut | None:
    try:
        c = _agc(state).adjust(body.ok_delta, body.ng_delta)
    except LookupError as exc:
        raise HTTPException(409, str(exc)) from None
    return AgcCountersOut.model_validate(c) if c else None


@router.post("/api/agc/counters/reset", response_model=AgcCountersOut | None)
def agc_reset(state: AppState = Depends(get_state)) -> AgcCountersOut | None:
    try:
        c = _agc(state).reset_lot()
    except LookupError as exc:
        raise HTTPException(409, str(exc)) from None
    return AgcCountersOut.model_validate(c) if c else None


@router.put("/api/agc/manual-part", status_code=204)
def agc_manual_part(body: AgcManualPartIn, state: AppState = Depends(get_state)) -> None:
    try:
        _agc(state).controller.set_manual_part(body.part_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/api/agc/runs", response_model=list[AgcRunOut])
def agc_runs(limit: int = 50, state: AppState = Depends(get_state)) -> list[AgcRunOut]:
    rows = _agc(state).store.recent_runs(max(1, min(limit, 500)))
    return [AgcRunOut.model_validate(r) for r in rows]


@router.get("/api/agc/settings", response_model=AgcSettingsOut)
def agc_settings(state: AppState = Depends(get_state)) -> AgcSettingsOut:
    return AgcSettingsOut.model_validate(_agc(state).settings())


@router.put("/api/agc/settings", response_model=AgcSettingsOut)
def agc_set_settings(body: AgcSettingsIn, state: AppState = Depends(get_state)) -> AgcSettingsOut:
    try:
        out = _agc(state).set_settings(body.model_dump(exclude_unset=True))
    except AgcBusy as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return AgcSettingsOut.model_validate(out)


@router.get("/api/agc/registers", response_model=AgcRegistersOut)
def agc_registers(state: AppState = Depends(get_state)) -> AgcRegistersOut:
    return AgcRegistersOut.model_validate(_agc(state).registers())


@router.post("/api/agc/virtual-plc", status_code=204)
def agc_virtual_plc(body: AgcPlcWriteIn, state: AppState = Depends(get_state)) -> None:
    """Development stations (``agc.virtual_plc``): write words as the PLC would."""
    try:
        _agc(state).write_plc(body.words)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except (ValueError, IndexError) as exc:
        raise HTTPException(422, str(exc)) from None
