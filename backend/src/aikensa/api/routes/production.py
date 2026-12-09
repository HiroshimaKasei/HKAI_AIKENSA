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
_DAY = r"^\d{4}-\d{2}-\d{2}$"
_CSV_HEADER = [
    "id", "time", "station", "recipe", "part_number", "status", "reason", "reason_text",
    "inspector", "ppms", "input_status", "cycle_ms", "labels", "values_mm", "results",
]  # fmt: skip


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
    ) -> None:
        self.kw: dict[str, Any] = {
            "recipe_id": recipe_id, "day": day, "status": status,
            "day_from": day_from, "day_to": day_to, "q": q,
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
    lang: str = Query("ja", pattern="^(ja|en)$"),
) -> Response:
    """The filtered inspections as CSV (UTF-8 with BOM so Excel reads Japanese), at most 100 000 rows."""
    import csv
    import io

    def work() -> bytes:
        rows = state.runtime.results.recent(100_000, **f.kw)
        reasons = state.runtime.inspector.library.reasons
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\r\n")
        w.writerow(_CSV_HEADER)
        for r in rows:
            m = r.get("measurements") or {}
            text = ""
            if r["reason"] and reasons is not None:
                try:
                    text = reasons.text(r["reason"]).get(lang) or ""
                except Exception:
                    text = ""
            w.writerow([
                r["id"], r["ts"], r["station"], r["recipe_id"], r["part_number"], r["status"],
                r["reason"] or "", text, r["inspector_id"] or "", r["ppms"] or "", r["input_status"],
                "" if r["duration_ms"] is None else round(r["duration_ms"]),
                " ".join(str(x) for x in m.get("labels") or []),
                " ".join("" if v is None else f"{v:.2f}" for v in m.get("values") or []),
                " ".join("1" if v else "0" for v in m.get("results") or []),
            ])  # fmt: skip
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
