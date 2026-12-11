"""データ収集 (data acquisition): capture images only, into a folder, for training new models.

See ``runtime/acquisition.py``. Nothing here inspects, counts or writes results / MySQL.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool

from aikensa.api.deps import AppState, get_state
from aikensa.api.schemas import (
    AcquisitionArmIn,
    AcquisitionArmOut,
    AcquisitionBrowseOut,
    AcquisitionCaptureOut,
    AcquisitionFileOut,
    AcquisitionFolderOut,
    AcquisitionOut,
)
from aikensa.calibration.service import CalibrationError
from aikensa.domain.acquisition import AcquisitionSettings
from aikensa.imageio import encode_jpeg, imread
from aikensa.runtime.acquisition import AcquisitionError, browse, count_images

router = APIRouter(tags=["acquisition"])
T = TypeVar("T")


async def _call(fn: Callable[[], T], status: int = 409) -> T:
    try:
        return await run_in_threadpool(fn)
    except (AcquisitionError, CalibrationError) as exc:
        raise HTTPException(status, str(exc)) from None
    except KeyError as exc:
        raise HTTPException(404, f"not found: {exc.args[0] if exc.args else ''}") from None


def _out(state: AppState) -> AcquisitionOut:
    acq = state.runtime.acquisition
    s = acq.settings()
    try:
        target = acq.target(s)
    except AcquisitionError:  # a file edited by hand with a bad folder: show it, refuse captures
        target = acq.root(s)
    return AcquisitionOut(
        settings=s,
        root=str(acq.root(s)),
        default_root=str(acq.default_root),
        target=str(target),
        target_images=count_images(target),
        armed=acq.armed(),
        armed_left_s=round(acq.armed_left(), 1),
        count=acq.count,
        cameras=[c.id for c in state.runtime.config.cameras],
        profiles=state.runtime.calibration.store.list_profiles(),
    )


@router.get("/api/acquisition", response_model=AcquisitionOut)
async def acquisition(state: AppState = Depends(get_state)) -> AcquisitionOut:
    """This PC's data acquisition settings, the target folder and whether the PLC button captures."""
    return await _call(lambda: _out(state))


@router.put("/api/acquisition/settings", response_model=AcquisitionOut)
async def set_acquisition(body: AcquisitionSettings, state: AppState = Depends(get_state)) -> AcquisitionOut:
    """Save where and what to capture (per PC)."""

    def work() -> AcquisitionOut:
        state.runtime.acquisition.save_settings(body)
        return _out(state)

    return await _call(work, 422)


@router.post("/api/acquisition/capture", response_model=AcquisitionCaptureOut)
async def capture(state: AppState = Depends(get_state)) -> AcquisitionCaptureOut:
    """Take one shot now and save it into the target folder."""
    out = await _call(lambda: state.runtime.acquisition.capture("ui"))
    return AcquisitionCaptureOut.model_validate(out)


@router.post("/api/acquisition/arm", response_model=AcquisitionArmOut)
async def arm(body: AcquisitionArmIn, state: AppState = Depends(get_state)) -> AcquisitionArmOut:
    """While armed (a lease the page renews) the PLC inspect button captures instead of inspecting."""
    acq = state.runtime.acquisition
    left = acq.arm(body.on)
    return AcquisitionArmOut(armed=left > 0, left_s=round(left, 1))


@router.get("/api/acquisition/recent", response_model=list[AcquisitionFileOut])
async def recent(
    limit: int = Query(24, ge=1, le=200), state: AppState = Depends(get_state)
) -> list[AcquisitionFileOut]:
    """The newest images of the target folder."""
    files = await _call(lambda: state.runtime.acquisition.recent(limit))
    return [AcquisitionFileOut.model_validate(f) for f in files]


@router.get("/api/acquisition/folders", response_model=list[AcquisitionFolderOut])
async def folders(state: AppState = Depends(get_state)) -> list[AcquisitionFolderOut]:
    """Folders under the base folder (two levels) with their image counts."""
    rows = await _call(lambda: state.runtime.acquisition.subfolders())
    return [AcquisitionFolderOut.model_validate(r) for r in rows]


@router.get("/api/acquisition/browse", response_model=AcquisitionBrowseOut)
async def browse_folders(
    path: str | None = Query(None, description="Full path; empty = the drives"),
) -> AcquisitionBrowseOut:
    """Folder names of this PC for the base-folder 参照 dialog (the station's disks; never file names)."""
    return AcquisitionBrowseOut.model_validate(await _call(lambda: browse(path), status=400))


@router.get("/api/acquisition/image/{name}", responses={200: {"content": {"image/jpeg": {}}}})
async def image(
    name: str,
    w: int = Query(320, ge=32, le=4096, description="Width of the JPEG"),
    state: AppState = Depends(get_state),
) -> Response:
    """A thumbnail of an image in the target folder (by file name only)."""

    def work() -> bytes:
        img = imread(state.runtime.acquisition.image_path(name))
        if img is None:
            raise AcquisitionError(f"cannot read {name}")
        return encode_jpeg(img, 85, max_width=w)

    data = await _call(work, 400)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})
