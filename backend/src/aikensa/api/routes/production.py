"""Production API: the operator screen (part selection, inspect, counters) and the results DB."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from aikensa.api.deps import AppState, get_state
from aikensa.api.schemas import (
    CounterActionIn,
    CountersOut,
    OperatorIn,
    ProductionStatusOut,
    ProductionSummaryOut,
    RateOut,
    RecipeInfoOut,
    ResultDetailOut,
    ResultRowOut,
    SelectPartIn,
    TriggerOut,
)
from aikensa.domain.results import OperatorEntry
from aikensa.results.images import resolve
from aikensa.runtime.production import ProductionError

router = APIRouter(tags=["production"])


def _status(state: AppState) -> dict[str, Any]:
    return state.runtime.production.status()


@router.get("/api/production", response_model=ProductionStatusOut)
def production_status(state: AppState = Depends(get_state)) -> dict[str, Any]:
    return _status(state)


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


@router.post("/api/production/trigger", response_model=TriggerOut)
def trigger(state: AppState = Depends(get_state)) -> TriggerOut:
    """The software inspect button (same as the PLC button). The result arrives as an ``inspection.result``
    event and in ``GET /api/production``."""
    _, accepted, why = state.runtime.trigger("ui")
    return TriggerOut(accepted=accepted, reason=why)


@router.post("/api/production/counters", response_model=CountersOut)
def counters(body: CounterActionIn, state: AppState = Depends(get_state)) -> dict[str, Any]:
    prod = state.runtime.production
    try:
        if body.action == "reset":
            c = prod.reset_lot(body.note)
        else:
            c = prod.adjust(body.ok_delta, body.ng_delta, body.note)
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


# -- results DB ---------------------------------------------------------------------------------
@router.get("/api/results", response_model=list[ResultRowOut])
async def results(
    state: AppState = Depends(get_state),
    limit: int = Query(50, ge=1, le=1000),
    recipe_id: str | None = None,
    day: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    status: str | None = Query(None, pattern="^(OK|NG|RECHECK)$"),
) -> list[dict[str, Any]]:
    return await run_in_threadpool(state.runtime.results.recent, limit, recipe_id, day, status)


@router.get("/api/results/{rid}", response_model=ResultDetailOut)
def result(rid: int, state: AppState = Depends(get_state)) -> dict[str, Any]:
    r = state.runtime.results.inspection(rid)
    if r is None:
        raise HTTPException(404, f"result {rid} not found")
    return r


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
