"""セットアップ: setting up a station PC as a checklist, and which parts are ready to inspect (read only)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool

from aikensa.api.deps import AppState, get_state
from aikensa.api.schemas import PartStatusOut, SetupOut
from aikensa.runtime.setup_status import part_status, setup_status

router = APIRouter(tags=["setup"])


@router.get("/api/setup", response_model=SetupOut)
async def get_setup(state: AppState = Depends(get_state)) -> SetupOut:
    """The onboarding steps of this PC: install (GPU), cameras, lens calibration, homography, parts + models,
    password. Each step is ok / warn / todo with one line per camera, profile or part."""
    return SetupOut.model_validate(
        await run_in_threadpool(setup_status, state.runtime, locked=state.lock.password_set)
    )


@router.get("/api/part-status", response_model=list[PartStatusOut])
async def get_part_status(state: AppState = Depends(get_state)) -> list[PartStatusOut]:
    """Every part: enabled here, valid, its AI models ready (file, task, class ids), crop set on this PC."""
    rows = await run_in_threadpool(part_status, state.runtime)
    return [PartStatusOut.model_validate(r) for r in rows]
