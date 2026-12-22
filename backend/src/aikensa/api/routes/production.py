"""Production API: the operator screen (part selection, inspect, counters) and the results DB."""

from __future__ import annotations

import asyncio
import contextlib
import time
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, WebSocket
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from aikensa.api.deps import AppState, get_state, get_ws_state
from aikensa.api.schemas import (
    CounterActionIn,
    CountersOut,
    OperatorIn,
    PartPpmsIn,
    ProductionStatusOut,
    ProductionSummaryOut,
    PromptDoneIn,
    RateOut,
    RecipeInfoOut,
    ResultDetailOut,
    ResultRowOut,
    SelectPartIn,
    TriggerOut,
)
from aikensa.api.streams import stream_until_closed
from aikensa.calibration.service import CalibrationError
from aikensa.domain.results import OperatorEntry
from aikensa.engine.part_image import Plane, part_plane
from aikensa.engine.part_settings import rect_windows
from aikensa.imageio import encode_jpeg
from aikensa.results.export import CSV_HEADER, csv_row
from aikensa.results.images import resolve
from aikensa.runtime.layouts import place
from aikensa.runtime.production import ProductionError

router = APIRouter(tags=["production"])


def _status(state: AppState) -> dict[str, Any]:
    return state.runtime.production.status()


@router.get("/api/production", response_model=ProductionStatusOut)
def production_status(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return _status(state)


def _live_plan(
    state: AppState, part: str, window: str | None, max_w: int, max_h: int, position: int | None = None
) -> tuple[str, Plane, float]:
    """(calibration profile, plane, scale) of a part's live view: the part image, or one window of it.
    ``position``: where the selected layout has it, instead of the part's own crop."""
    r = state.runtime.inspector.recipe(part)  # this PC's crop and windows
    src = r.image
    if position is not None:
        layout = state.runtime.production.layout
        if layout is None or not 1 <= position <= len(layout.positions):
            raise KeyError(f"no position {position} in the selected layout")
        src = place(src, layout.positions[position - 1])
    profile = src.calibration_profile
    if not profile:
        raise ValueError(f"{part}: the part has no calibration profile (no merged image)")
    win = None
    if window:
        wins = rect_windows(r)
        if window not in wins:
            raise KeyError(f"{part}: step '{window}' has no window")
        win = wins[window]
    plane = part_plane(src, win)
    w, h = plane[1]
    return profile, plane, min(1.0, max_w / w, max_h / h)


@router.websocket("/ws/production/live")
async def part_live(
    websocket: WebSocket,
    part: str,
    window: str | None = None,
    max_width: int = 1400,
    max_height: int = 1400,
    fps: float = 6.0,
    position: int | None = None,
    state: AppState = Depends(get_ws_state),
) -> None:
    """Live view of a part as the inspection sees it: binary JPEG frames of the part image (both cameras
    merged straight onto the part's crop, its own adjustment applied), or of one window of it
    (``window`` = step id, e.g. the 型部 detection). Only the shown area is computed, at its own
    resolution. ``position``: the part at this position of the selected layout. A text message
    ``{"error": ...}`` reports problems (no calibration, unknown window ...); the stream keeps trying.
    No new picture while an inspection runs: its merge and its AI go first (a layout shows one stream per
    position)."""
    await websocket.accept()
    svc = state.runtime.calibration
    period = 1.0 / min(max(fps, 0.5), 15.0)
    quality = state.station.ui.preview_jpeg_quality
    mw, mh = min(max(max_width, 32), 4096), min(max(max_height, 32), 4096)

    async def stream() -> None:
        plan: tuple[str, Plane, float] | None = None
        planned = 0.0
        while True:
            t0 = time.monotonic()
            if state.runtime.production.state == "busy":
                await asyncio.sleep(0.05)
                continue
            try:
                if plan is None or t0 - planned > 2.0:  # the crop / windows can change while the page is open
                    plan = await run_in_threadpool(_live_plan, state, part, window, mw, mh, position)
                    planned = t0
                profile, plane, scale = plan
                img, _missing = await run_in_threadpool(svc.merge, profile, scale, False, part, None, plane)
                await websocket.send_bytes(await run_in_threadpool(encode_jpeg, img, quality, None))
            except (CalibrationError, KeyError, ValueError) as exc:
                plan = None
                await websocket.send_json({"error": str(exc).strip("'\"")})
                await asyncio.sleep(2.0)
            await asyncio.sleep(max(period - (time.monotonic() - t0), 0))

    try:
        await stream_until_closed(websocket, stream)
    finally:
        with contextlib.suppress(Exception):
            await websocket.close()


@router.get("/api/production/summary", response_model=ProductionSummaryOut)
async def production_summary(
    day: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="YYYY-MM-DD; default today"),
    state: AppState = Depends(get_state),
) -> ProductionSummaryOut:
    """Dashboard / 出来高 metrics of one day: counts, 良品率, 稼働時間, parts per hour, per hour, NG reasons,
    per part, daily check, and the day before for comparison."""

    def work() -> ProductionSummaryOut:
        rt = state.runtime
        try:
            d = date.fromisoformat(day) if day else date.today()
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        out = rt.production_summary(d)
        prev = rt.production_summary(d - timedelta(days=1))
        keys = RateOut.model_fields.keys()
        out["previous"] = {k: prev[k] for k in keys} if prev["total"] else None
        return ProductionSummaryOut.model_validate(out)

    return await run_in_threadpool(work)


@router.get("/api/production/parts", response_model=list[RecipeInfoOut])
def production_parts(state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    """The parts this station inspects (station file ``parts.enabled``), for the part selection screen."""
    prod = state.runtime.production
    infos = state.runtime.inspector.library.infos()
    return [i.to_json() for i in infos if prod.enabled(i.id)]


@router.put("/api/production/part", response_model=ProductionStatusOut)
def select_part(body: SelectPartIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    try:
        state.runtime.production.select_part(body.recipe_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'\"")) from None
    except (ProductionError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from None
    return _status(state)


@router.put("/api/production/operator", response_model=ProductionStatusOut)
def set_operator(body: OperatorIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    state.runtime.production.set_operator(OperatorEntry(inspector_id=body.inspector_id, ppms=body.ppms))
    return _status(state)


@router.put("/api/production/ppms", response_model=ProductionStatusOut)
def set_part_ppms(body: PartPpmsIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    """PPMS of one part of the selected layout (with several parts each one is a lot of its own)."""
    try:
        state.runtime.production.set_part_ppms(body.part, body.ppms)
    except ProductionError as exc:
        raise HTTPException(409, str(exc)) from None
    return _status(state)


@router.post("/api/production/trigger", response_model=TriggerOut)
def trigger(state: AppState = Depends(get_state)) -> TriggerOut:
    """The software inspect button (same as the PLC button). The result arrives as an ``inspection.result``
    event and in ``GET /api/production``."""
    _, accepted, why = state.runtime.trigger("ui")
    return TriggerOut(accepted=accepted, reason=why)


@router.post("/api/production/prompt-done", response_model=ProductionStatusOut)
def prompt_done(body: PromptDoneIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    """確認 on the 拘束 / 梱包 prompt of a result: the part timer, paused by it, goes on. Nothing else
    changes; a prompt that is not the current one is ignored."""
    state.runtime.production.prompt_done(body.result_id)
    return _status(state)


@router.post("/api/production/counters", response_model=CountersOut)
def counters(body: CounterActionIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    prod = state.runtime.production
    try:
        if body.action == "reset":
            c = prod.reset_lot(body.note, body.part)
        else:
            c = prod.adjust(body.ok_delta, body.ng_delta, body.note, body.part)
    except ProductionError as exc:
        raise HTTPException(409, str(exc)) from None
    return c.to_json()


@router.get("/api/production/last.jpg", response_class=Response)
def last_image(state: AppState = Depends(get_state)) -> Response:
    """The last result image (annotated), downsized for the screen."""
    jpg = state.runtime.production.last_jpeg
    if jpg is None:
        raise HTTPException(404, "no result yet")
    return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/api/production/positions/{no}.jpg", response_class=Response)
def position_image(no: int, state: AppState = Depends(get_state)) -> Response:
    """The picture of one position of the last press on a layout (annotated), downsized for the screen."""
    jpg = state.runtime.production.position_jpegs.get(no)
    if jpg is None:
        raise HTTPException(404, "no result yet")
    return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# -- results DB ---------------------------------------------------------------------------------
_DAY = r"^\d{4}-\d{2}-\d{2}$"


def results_of_kind(state: AppState, kind: str | None) -> dict[str, list[str]]:
    """Store filter for ``production`` / ``daily_check`` (日常点検 gauge) results; None = both."""
    if kind is None:
        return {}
    gauges = [i.id for i in state.runtime.inspector.library.infos() if i.kind == "daily_check"]
    return {"recipes" if kind == "daily_check" else "not_recipes": gauges}


class _ResultQuery:
    """Filters shared by the list and the CSV export."""

    def __init__(
        self,
        recipe_id: str | None = None,
        day: str | None = Query(None, pattern=_DAY),
        status: str | None = Query(None, pattern="^(OK|NG|RECHECK)$"),
        day_from: str | None = Query(None, pattern=_DAY, description="First day (YYYY-MM-DD), inclusive"),
        day_to: str | None = Query(None, pattern=_DAY, description="Last day (YYYY-MM-DD), inclusive"),
        q: str | None = Query(None, max_length=64, description="Part number, inspector or PPMS contains"),
        reason: str | None = Query(None, max_length=64, description="NG / RECHECK reason code"),
        kind: str | None = Query(
            None,
            pattern="^(production|daily_check)$",
            description="Only production, or only 日常点検 gauge measurements (default: both)",
        ),
        state: AppState = Depends(get_state),
    ) -> None:
        self.kw: dict[str, Any] = {
            "recipe_id": recipe_id, "day": day, "status": status,
            "day_from": day_from, "day_to": day_to, "q": q, "reason": reason,
            **results_of_kind(state, kind),
        }  # fmt: skip


@router.get("/api/results", response_model=list[ResultRowOut])
async def results(
    state: AppState = Depends(get_state),
    f: _ResultQuery = Depends(),
    limit: int = Query(50, ge=1, le=1000),
    before_id: int | None = Query(None, ge=1, description="Only rows older than this id (next page)"),
) -> list[dict[str, Any]]:
    """Inspections of this station, newest first."""
    return await run_in_threadpool(lambda: state.runtime.results.recent(limit, before_id=before_id, **f.kw))


@router.get("/api/results.csv", response_class=Response)
async def results_csv(
    state: AppState = Depends(get_state),
    f: _ResultQuery = Depends(),
    lang: str = Query("ja", pattern="^(ja|en|id)$"),
) -> Response:
    """The filtered inspections as CSV (UTF-8 with BOM so Excel reads Japanese), at most 100 000 rows."""
    import csv
    import io

    def work() -> bytes:
        rows = state.runtime.results.recent(100_000, **f.kw)
        reasons = state.runtime.inspector.library.reasons
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\r\n")
        w.writerow(CSV_HEADER)
        for r in rows:
            w.writerow(csv_row(r, reasons, lang))
        return out.getvalue().encode("utf-8-sig")  # BOM: Excel then reads the Japanese text

    data = await run_in_threadpool(work)
    name = f"aikensa_{state.runtime.config.id}_{f.kw['day'] or f.kw['day_from'] or 'all'}.csv"
    return Response(
        data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/api/results/{rid}", response_model=ResultDetailOut)
def result(rid: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    r = state.runtime.results.inspection(rid)
    if r is None:
        raise HTTPException(404, f"result {rid} not found")
    root = state.runtime.images_root
    # a recorded image may be gone: deleted after the retention days (Settings page)
    return {
        **r,
        "image_raw_exists": bool(r.get("image_raw")) and resolve(root, r["image_raw"]) is not None,
        "image_result_exists": bool(r.get("image_result")) and resolve(root, r["image_result"]) is not None,
    }


@router.get("/api/results/{rid}/{kind}.jpg", response_class=FileResponse)
def result_image(rid: int, kind: str, state: AppState = Depends(get_state)) -> FileResponse:
    if kind not in ("nama", "kekka"):
        raise HTTPException(404, "image kind is nama or kekka")
    r = state.runtime.results.inspection(rid)
    rel = None if r is None else r["image_raw" if kind == "nama" else "image_result"]
    p = resolve(state.runtime.images_root, rel) if rel else None
    if p is None:
        raise HTTPException(404, "image not found")
    return FileResponse(p, media_type="image/jpeg")
