"""検査ビルダー: the inspection layouts of this PC (several parts with one press; domain/layout.py)."""

from __future__ import annotations

import base64
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from aikensa.api.deps import AppState, get_state
from aikensa.api.schemas import (
    LayoutOut,
    LayoutPartOut,
    LayoutProblemOut,
    LayoutsOut,
    LayoutTestIn,
    LayoutTestOut,
    LayoutTestPositionOut,
)
from aikensa.calibration.service import CalibrationError
from aikensa.domain.layout import InspectionLayout
from aikensa.imageio import encode_jpeg
from aikensa.runtime.production import ProductionError, overall

router = APIRouter(tags=["layouts"])
TEST_WIDTH = 1600


def _problems(state: AppState, layout: InspectionLayout) -> list[LayoutProblemOut]:
    return [
        LayoutProblemOut(no=p.no, code=p.code, detail=p.detail, level=p.level)
        for p in state.runtime.layouts.problems(layout)
    ]


def _out(state: AppState, layout: InspectionLayout) -> LayoutOut:
    problems = _problems(state, layout)
    return LayoutOut(
        layout=layout,
        problems=problems,
        usable=not any(p.level == "error" for p in problems),
        selected=state.runtime.production.selected == layout.key,
    )


def _get(state: AppState, lid: str) -> InspectionLayout:
    try:
        return state.runtime.layouts.get(lid)
    except KeyError as exc:
        raise HTTPException(404, str(exc).strip("'\"")) from None


def _saveable(state: AppState, layout: InspectionLayout) -> None:
    """A layout that cannot be inspected is not saved: the operator would find out at the machine."""
    bad = [p for p in _problems(state, layout) if p.level == "error"]
    if bad:
        what = ", ".join(f"P{p.no}: {p.code}" + (f" ({p.detail})" if p.detail else "") for p in bad)
        raise HTTPException(422, f"the layout cannot be used: {what}")


@router.get("/api/layouts", response_model=LayoutsOut)
def layouts(state: AppState = Depends(get_state)) -> LayoutsOut:
    rows, broken = state.runtime.layouts.all()
    return LayoutsOut(layouts=[_out(state, x) for x in rows], broken=broken)


@router.get("/api/layouts/parts", response_model=list[LayoutPartOut])
def layout_parts(state: AppState = Depends(get_state)) -> list[dict[str, Any]]:
    """The parts a position can hold, with their own crop frame on the canvas (where it starts)."""
    return state.runtime.layouts.part_frames()


@router.post("/api/layouts/check", response_model=list[LayoutProblemOut])
def check(body: InspectionLayout, state: AppState = Depends(get_state)) -> list[LayoutProblemOut]:
    """What is wrong with a layout being edited. Nothing is saved."""
    return _problems(state, body)


@router.post("/api/layouts/test", response_model=LayoutTestOut)
async def test(body: LayoutTestIn, state: AppState = Depends(get_state)) -> LayoutTestOut:
    """Inspect every position of a layout (also an unsaved one) with the pictures of now, or with saved merged
    canvases. Nothing is stored, counted or sent to the PLC; sensors are not asked."""
    rt = state.runtime

    def work() -> LayoutTestOut:
        layout = body.layout
        _saveable(state, layout)
        if rt.production.state == "busy":
            raise HTTPException(409, "an inspection is running: try again in a moment")
        todo = layout.numbered()
        recipes = {p.part: rt.inspector.recipe(p.part) for _, p in todo}
        try:
            images = rt.production.capture_layout(todo, recipes, body.samples)
        except KeyError as exc:
            raise HTTPException(404, str(exc).strip("'\"")) from None
        except (ProductionError, CalibrationError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from None
        out = []
        for no, p in todo:
            res, kekka = rt.inspector.inspect(p.part, images[no])
            picture = encode_jpeg(kekka if kekka is not None else images[no], 85, TEST_WIDTH)
            out.append(
                LayoutTestPositionOut(
                    no=no,
                    part=p.part,
                    state="EMPTY" if res.nothing_found and p.empty == "skip" else res.status,
                    reason=res.reason,
                    message=res.message,
                    measurements=res.measurements,
                    duration_ms=round(res.duration_ms, 1),
                    image_jpeg_b64=base64.b64encode(picture).decode("ascii"),
                )
            )
        return LayoutTestOut.model_validate({"status": overall([r.state for r in out]), "positions": out})

    return await run_in_threadpool(work)


@router.post("/api/layouts", response_model=LayoutOut)
def create(body: InspectionLayout, state: AppState = Depends(get_state)) -> LayoutOut:
    _saveable(state, body)
    layout = state.runtime.layouts.create(body)
    state.runtime.bus.publish("layouts.changed", layout=layout.id)
    return _out(state, layout)


@router.put("/api/layouts/{lid}", response_model=LayoutOut)
def save(lid: str, body: InspectionLayout, state: AppState = Depends(get_state)) -> LayoutOut:
    """Save a layout. The one selected for inspection is used from the next press on (its last result leaves
    the screen); refused while an inspection runs."""
    _get(state, lid)
    layout = body.model_copy(update={"id": lid})
    _saveable(state, layout)
    prod = state.runtime.production
    if prod.selected == layout.key and prod.state == "busy":
        raise HTTPException(409, "an inspection is running: try again in a moment")
    state.runtime.layouts.save(layout)
    try:
        prod.layout_saved(layout)
    except ProductionError as exc:
        raise HTTPException(409, str(exc)) from None
    state.runtime.bus.publish("layouts.changed", layout=lid)
    return _out(state, layout)


@router.delete("/api/layouts/{lid}", response_model=LayoutsOut)
def delete(lid: str, state: AppState = Depends(get_state)) -> LayoutsOut:
    """Remove a layout (its file goes to ``layouts/deleted/``). Results stay. Refused while it is selected."""
    layout = _get(state, lid)
    if state.runtime.production.selected == layout.key:
        raise HTTPException(409, f"{layout.name.ja} is selected for inspection: select something else first")
    state.runtime.layouts.delete(lid)
    state.runtime.bus.publish("layouts.changed", layout=lid, deleted=True)
    return layouts(state)
