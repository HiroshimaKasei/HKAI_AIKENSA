"""AGC machine (branch agc): the 検査 screen, 設定 → AGC, the I/O page's registers and the virtual PLC.

Every route answers 404 on a station without ``agc:`` in its station file.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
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
    markers: int = 0
    result: dict[str, Any] = Field(description="positions, words, counts (agc/tray.py TrayResult.to_json)")


class AgcStatusOut(BaseModel):
    part: AgcPartRef | None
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


class AgcSettingValues(BaseModel):
    camera: str
    tape_camera: str | None
    plc_host: str
    plc_port: int
    allow_shutdown: bool
    pause_ms: int
    no_part_wait_ms: int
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
    no_part_wait_ms: int | None = Field(None, ge=0, le=30000)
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


@router.get("/api/agc/markers/{side}.jpg", responses={200: {"content": {"image/jpeg": {}}}})
async def agc_marker(
    side: Literal["left", "right"],
    source: Literal["live", "set", "tape", "reinspection"] = "live",
    state: AppState = Depends(get_state),
) -> Response:
    """A tray marker crop: ``live`` from a fresh frame, otherwise the one of that phase's result."""
    m = _agc(state)
    if source == "live":
        try:
            jpegs = await run_in_threadpool(m.controller.live_markers)
        except Exception as exc:
            raise HTTPException(503, f"no live picture: {exc}") from None
    else:
        view = m.controller.last.get(source)
        jpegs = view.markers if view else []
    i = 0 if side == "left" else 1
    if i >= len(jpegs):
        raise HTTPException(404, "no marker picture")
    return Response(jpegs[i], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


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


class AgcMySqlPrepareOut(BaseModel):
    ok: bool
    error: str | None
    done: list[str]


@router.post("/api/agc/mysql/prepare", response_model=AgcMySqlPrepareOut)
def agc_mysql_prepare(state: AppState = Depends(get_state)) -> AgcMySqlPrepareOut:
    """設定 → AGC → テーブルを準備: the AGC database / table / missing columns and indexes, as the legacy app
    made them (the login of 設定 → MySQL needs CREATE / ALTER rights). Never drops or changes a column."""
    return AgcMySqlPrepareOut.model_validate(_agc(state).mysql.prepare())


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


# -- 検査結果 (AGC runs) -------------------------------------------------------------------------------
class AgcRunsQuery(BaseModel):
    day_from: str | None = None
    day_to: str | None = None
    part_id: str | None = None
    phase: str | None = None
    trigger: str | None = None
    verdict: Literal["ok", "ng", "none"] | None = None
    text: str | None = None


def _runs(m: AgcMachine, q: AgcRunsQuery, before_id: int | None, limit: int) -> list[dict[str, Any]]:
    return m.store.query_runs(
        q.day_from, q.day_to, q.part_id, q.phase, q.trigger, q.verdict, q.text, before_id, limit
    )


@router.get("/api/agc/results", response_model=list[AgcRunOut])
def agc_results(
    day_from: str | None = None,
    day_to: str | None = None,
    part_id: str | None = None,
    phase: str | None = None,
    trigger: str | None = None,
    verdict: Literal["ok", "ng", "none"] | None = None,
    text: str | None = None,
    before_id: int | None = None,
    limit: int = 100,
    state: AppState = Depends(get_state),
) -> list[AgcRunOut]:
    """Tray inspections newest first (filters as the 検査結果 page; page back with ``before_id``)."""
    q = AgcRunsQuery(
        day_from=day_from,
        day_to=day_to,
        part_id=part_id,
        phase=phase,
        trigger=trigger,
        verdict=verdict,
        text=text,
    )
    rows = _runs(_agc(state), q, before_id, max(1, min(limit, 500)))
    return [AgcRunOut.model_validate(r) for r in rows]


CSV_COLUMNS = [
    "id",
    "ts",
    "part_id",
    "partName",
    "phase",
    "instruction",
    "trigger",
    "lotNumber",
    "serialNumber",
    "inspector",
    "ok",
    "ng",
    "absent",
    "pallet_error",
    "source",
    "duration_ms",
]


@router.get("/api/agc/results.csv", responses={200: {"content": {"text/csv": {}}}})
def agc_results_csv(
    day_from: str | None = None,
    day_to: str | None = None,
    part_id: str | None = None,
    phase: str | None = None,
    trigger: str | None = None,
    verdict: Literal["ok", "ng", "none"] | None = None,
    text: str | None = None,
    state: AppState = Depends(get_state),
) -> Response:
    """The filtered runs as CSV (UTF-8 with BOM for Excel), at most 100 000 rows."""
    q = AgcRunsQuery(
        day_from=day_from,
        day_to=day_to,
        part_id=part_id,
        phase=phase,
        trigger=trigger,
        verdict=verdict,
        text=text,
    )
    rows = _runs(_agc(state), q, None, 100_000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([*CSV_COLUMNS, *(f"pos{i}" for i in range(1, 6))])
    for r in rows:
        pos = [p.get("state") for p in r["detail"].get("positions", [])]
        w.writerow([*(r.get(c) for c in CSV_COLUMNS), *(pos + [""] * 5)[:5]])
    name = f"agc_results_{q.day_from or 'all'}_{q.day_to or 'all'}.csv"
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/api/agc/results/{run_id}/images/{pos}.jpg", responses={200: {"content": {"image/jpeg": {}}}})
def agc_result_image(
    run_id: int, pos: int, kind: Literal["nama", "kekka"] = "kekka", state: AppState = Depends(get_state)
) -> Response:
    """A saved position picture of a run (absent positions have none; the image retention deletes old
    days)."""
    m = _agc(state)
    r = m.store.run(run_id)
    rel = (r or {}).get("detail", {}).get("images", {}).get(str(pos)) if r else None
    if not r or not rel or not r.get("image_dir"):
        raise HTTPException(404, "no picture")
    verdict, name = rel.split("/", 1)
    base = Path(r["image_dir"]).resolve()
    f = (base / verdict / kind / name).resolve()
    root = m.rt.images_root.resolve() if m.rt.images_root else None
    if root is None or not f.is_relative_to(root) or not f.is_file():
        raise HTTPException(404, "picture deleted or not found")
    return Response(f.read_bytes(), media_type="image/jpeg")


# -- part editor ------------------------------------------------------------------------------------
@router.get("/api/agc/parts/{part_id}")
def agc_part(part_id: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    """The part file (domain AgcPart, as JSON)."""
    try:
        return _agc(state).part_json(part_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None


@router.put("/api/agc/parts/{part_id}")
def agc_save_part(part_id: str, body: dict[str, Any], state: AppState = Depends(get_state)) -> dict[str, Any]:
    """Save the part file (checked; the old one is kept). 422 = not valid."""
    try:
        return _agc(state).save_part(part_id, body)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/api/agc/parts/{part_id}/history", response_model=list[str])
def agc_part_history(part_id: str, state: AppState = Depends(get_state)) -> list[str]:
    return _agc(state).part_history(part_id)


@router.post("/api/agc/parts/{part_id}/history/{stamp}/restore")
def agc_part_restore(part_id: str, stamp: str, state: AppState = Depends(get_state)) -> dict[str, Any]:
    try:
        return _agc(state).restore_part(part_id, stamp)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


class AgcPartTestIn(BaseModel):
    part: dict[str, Any]
    phase: PhaseName = "set"


class AgcPartTestOut(BaseModel):
    result: dict[str, Any]
    duration_ms: float
    strips: list[str] = Field(description="annotated position pictures, base64 JPEG")
    markers: list[str] = Field(description="tray marker crops left / right, base64 JPEG")


@router.post("/api/agc/parts/test", response_model=AgcPartTestOut)
async def agc_part_test(body: AgcPartTestIn, state: AppState = Depends(get_state)) -> AgcPartTestOut:
    """Inspect a fresh frame with the part as edited (not saved, not stored, nothing to the PLC)."""
    m = _agc(state)
    try:
        out = await run_in_threadpool(m.test_part, body.part, body.phase)
    except AgcBusy as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except Exception as exc:
        raise HTTPException(503, f"{type(exc).__name__}: {exc}") from None
    return AgcPartTestOut.model_validate(out)


@router.get("/api/agc/frame.jpg", responses={200: {"content": {"image/jpeg": {}}}})
async def agc_frame(width: int = 1536, state: AppState = Depends(get_state)) -> Response:
    """A fresh frame of the inspection camera; headers X-Frame-Width / X-Frame-Height give its full size."""
    m = _agc(state)
    try:
        jpeg, (w, h) = await run_in_threadpool(m.frame_jpeg, max(320, min(width, 3072)))
    except Exception as exc:
        raise HTTPException(503, f"no picture: {exc}") from None
    return Response(
        jpeg,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store",
            "X-Frame-Width": str(w),
            "X-Frame-Height": str(h),
            "Access-Control-Expose-Headers": "X-Frame-Width, X-Frame-Height",
        },
    )


class AgcPlcFieldsIn(BaseModel):
    """Virtual PLC by meaning; only the fields given are written."""

    part_number: int | None = Field(None, ge=0, le=65535)
    lot: str | None = Field(None, max_length=26, description='as shown, e.g. "ISSKG,0000033937"')
    serial: str | None = Field(None, max_length=10, description='10 digits, e.g. "0000141065"')
    iv4_ok: int | None = Field(None, ge=0, le=65535)
    iv4_ng: int | None = Field(None, ge=0, le=65535)
    instruction: int | None = Field(None, ge=0, le=65535)


@router.post("/api/agc/virtual-plc/fields", status_code=204)
def agc_virtual_plc_fields(body: AgcPlcFieldsIn, state: AppState = Depends(get_state)) -> None:
    """Development stations (``agc.virtual_plc``): what the PLC would write, by meaning (the I/O page)."""
    try:
        _agc(state).write_plc_fields(body.model_dump(exclude_none=True))
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
