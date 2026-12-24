"""Calibration wizard (intrinsics per camera, homography per profile) and the merged canvas."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import time
from collections.abc import Callable
from typing import Literal, TypeVar

import cv2
from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import ConfigDict, ValidationError

from aikensa.api.deps import AppState, get_state, get_ws_state
from aikensa.api.schemas import (
    AddViewOut,
    CalibrationLayoutOut,
    CalibrationStatusOut,
    DetectionOut,
    HomographyOut,
    IntrinsicsSolveOut,
    LensQualityOut,
    MergeAdjustOut,
    MergeCaptureOut,
    MergedSampleOut,
    MergeInfoOut,
    ViewsOut,
)
from aikensa.api.streams import stream_until_closed
from aikensa.calibration.board_options import load_board_options
from aikensa.calibration.service import AdjustDraft, CalibrationError, CalibrationService
from aikensa.domain.calibration import DEFAULT_SET, MAX_CAMERAS, MergeAdjust
from aikensa.imageio import encode_jpeg, imread
from aikensa.vision import boards
from aikensa.vision.board_pdf import board_pdf

log = logging.getLogger(__name__)
router = APIRouter(tags=["calibration"])

T = TypeVar("T")
BoardQuery = Literal["intrinsic", "template"]
SetQuery = Query(DEFAULT_SET, description="Camera set whose template board is meant")


def _svc(state: AppState) -> CalibrationService:
    return state.runtime.calibration


async def _call(fn: Callable[[], T]) -> T:
    """Run blocking calibration work off the event loop and map errors to HTTP codes."""
    try:
        return await run_in_threadpool(fn)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0]) if exc.args else "not found") from None
    except CalibrationError as exc:
        raise HTTPException(422, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/api/calibration", response_model=CalibrationStatusOut)
async def calibration_status(state: AppState = Depends(get_state)) -> CalibrationStatusOut:
    return CalibrationStatusOut.model_validate(await _call(_svc(state).status))


@router.get("/api/calibration/layout/{profile}", response_model=CalibrationLayoutOut)
async def calibration_layout(profile: str, state: AppState = Depends(get_state)) -> CalibrationLayoutOut:
    """Placement guide: where the template board should be in each camera, and where it is now."""
    return CalibrationLayoutOut.model_validate(await _call(lambda: _svc(state).layout(profile)))


@router.post("/api/calibration/refresh", response_model=list[str])
async def refresh(state: AppState = Depends(get_state)) -> list[str]:
    """Recompute stale homographies from their stored corner points."""
    return await _call(_svc(state).refresh)


@router.post("/api/calibration/cameras/{camera_id}/detect", response_model=DetectionOut)
async def detect(
    camera_id: str,
    board: BoardQuery = "intrinsic",
    profile: str = SetQuery,
    state: AppState = Depends(get_state),
) -> DetectionOut:
    svc = _svc(state)
    det, img = await _call(lambda: svc.detect(camera_id, board, profile))
    jpeg = await run_in_threadpool(encode_jpeg, img, 80, 1280)
    spec = svc.board(board, profile)
    w, h = det.image_size
    hm = boards.board_to_image(det, spec)
    return DetectionOut(
        camera_id=camera_id,
        board=board,
        corners=det.count,
        total_corners=spec.corner_count,
        markers=det.marker_count,
        min_corners=spec.min_corners,
        image_width=w,
        image_height=h,
        points=[(float(x) / w, float(y) / h) for x, y in det.corners],
        ids=[int(i) for i in det.ids],
        board_squares=(spec.squares[0], spec.squares[1]),
        board_to_image=None if hm is None else [[float(v) for v in row] for row in hm],
        image_jpeg_b64=base64.b64encode(jpeg).decode("ascii"),
    )


@router.get("/api/calibration/cameras/{camera_id}/views", response_model=ViewsOut)
async def views(camera_id: str, state: AppState = Depends(get_state)) -> ViewsOut:
    return ViewsOut.model_validate(await _call(lambda: _svc(state).views_status(camera_id)))


@router.post("/api/calibration/cameras/{camera_id}/views", response_model=AddViewOut)
async def add_view(camera_id: str, state: AppState = Depends(get_state)) -> AddViewOut:
    """Capture the current frame as an intrinsic-board view (rejected views are not kept)."""
    return AddViewOut.model_validate(await _call(lambda: _svc(state).add_view(camera_id)))


@router.delete("/api/calibration/cameras/{camera_id}/views", response_model=ViewsOut)
async def clear_views(camera_id: str, state: AppState = Depends(get_state)) -> ViewsOut:
    return ViewsOut.model_validate(await _call(lambda: _svc(state).clear_views(camera_id)))


@router.delete("/api/calibration/cameras/{camera_id}/views/{index}", response_model=ViewsOut)
async def remove_view(camera_id: str, index: int, state: AppState = Depends(get_state)) -> ViewsOut:
    return ViewsOut.model_validate(await _call(lambda: _svc(state).remove_view(camera_id, index)))


@router.post("/api/calibration/cameras/{camera_id}/intrinsics", response_model=IntrinsicsSolveOut)
async def solve_intrinsics(
    camera_id: str, save: bool = False, state: AppState = Depends(get_state)
) -> IntrinsicsSolveOut:
    """Calibrate the lens from the captured views; ``save=true`` stores it (old one goes to history)."""
    return IntrinsicsSolveOut.model_validate(
        await _call(lambda: _svc(state).solve_intrinsics(camera_id, save))
    )


@router.get("/api/calibration/cameras/{camera_id}/intrinsics/quality", response_model=LensQualityOut)
async def lens_quality(camera_id: str, state: AppState = Depends(get_state)) -> LensQualityOut:
    """Coverage and fit of the saved lens calibration per image cell (first call detects the corners of the
    saved views, a few seconds)."""
    return LensQualityOut.model_validate(await _call(lambda: _svc(state).lens_quality(camera_id)))


@router.get(
    "/api/calibration/board/{board}.png",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
)
async def board_image(
    board: BoardQuery,
    px: int = Query(24, ge=8, le=200, description="Pixels per square"),
    profile: str = SetQuery,
    state: AppState = Depends(get_state),
) -> Response:
    """The board pattern as printed (gray PNG), so screens can show its real markers and orientation."""
    spec = _svc(state).board(board, profile)
    img = await run_in_threadpool(boards.render_board, spec, px)
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise HTTPException(500, "cannot encode the board image")
    return Response(buf.tobytes(), media_type="image/png", headers={"Cache-Control": "max-age=600"})


@router.get(
    "/api/calibration/boards/{key}.pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def board_print(
    key: str,
    cameras: int | None = Query(None, ge=1, le=MAX_CAMERAS, description="Only the columns they need"),
    state: AppState = Depends(get_state),
) -> Response:
    """A board of the catalogue to print in its true size (100 %)."""

    def work() -> tuple[bytes, str]:
        o = next((x for x in load_board_options(state.runtime.paths) if x.key == key), None)
        if o is None:
            raise KeyError(f"unknown board '{key}'")
        cols = o.board.squares[0] if cameras is None else o.columns_for(cameras)
        title = f"AIKENSA {o.key}"
        name = f"aikensa-board-{o.key}-{cols}x{o.board.squares[1]}.pdf"
        return board_pdf(o.board, o.square_mm, columns=cols, page_mm=o.page_mm, title=title), name

    data, name = await _call(work)
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    return Response(data, media_type="application/pdf", headers=headers)


@router.get(
    "/api/calibration/cameras/{camera_id}/intrinsics/views/{index}.jpg",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
async def lens_view_image(
    camera_id: str,
    index: int,
    max_width: int = Query(960, ge=64, le=4096),
    state: AppState = Depends(get_state),
) -> Response:
    """One saved view of the current lens calibration (0-based), downscaled."""
    q = await _call(lambda: _svc(state).lens_quality(camera_id))
    files = q["files"]
    if not 0 <= index < len(files) or not q["views_dir"]:
        raise HTTPException(404, f"no view {index}")
    path = _svc(state).store.data_dir / q["views_dir"] / files[index]
    img = await run_in_threadpool(imread, path)
    if img is None:
        raise HTTPException(404, f"cannot read {files[index]}")
    if q["views_rotated"]:  # saved before the camera image was turned: show it the way the camera sees now
        img = cv2.rotate(img, cv2.ROTATE_180)
    data = await run_in_threadpool(encode_jpeg, img, 85, max_width)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@router.post(
    "/api/calibration/profiles/{profile}/cameras/{camera_id}/homography", response_model=HomographyOut
)
async def homography(
    profile: str, camera_id: str, save: bool = False, state: AppState = Depends(get_state)
) -> HomographyOut:
    """Camera -> canvas homography from the template board in the current frame."""
    return HomographyOut.model_validate(
        await _call(lambda: _svc(state).estimate_homography(profile, camera_id, save))
    )


# --------------------------------------------------------------------------------------------
# Merged canvas
# --------------------------------------------------------------------------------------------
PartQuery = Query(None, description="Recipe id: apply that part's own adjustment on top of the profile")
SampleQuery = Query(
    None, description="A saved merged canvas (GET /api/merge/{profile}/samples) instead of the live cameras"
)
DraftQuery = Query(
    None,
    description='Unsaved adjustment to preview, JSON: {"target": "profile"|"part", "camera": id, "dx", "dy", '
    '"scale", "rotate_deg"}',
)


class _DraftIn(MergeAdjust):
    model_config = ConfigDict(extra="forbid", frozen=True)
    target: Literal["profile", "part"]
    camera: str


def _draft(raw: str | None) -> AdjustDraft | None:
    if not raw:
        return None
    try:
        d = _DraftIn.model_validate_json(raw)
    except ValidationError as exc:
        raise HTTPException(422, f"bad draft: {exc.errors(include_url=False)}") from None
    adj = MergeAdjust(dx=d.dx, dy=d.dy, scale=d.scale, rotate_deg=d.rotate_deg)
    return AdjustDraft(d.target, d.camera, adj)


def _check_part_profile(state: AppState, part: str, profile: str) -> None:
    """A part adjustment belongs to the profile the part's recipe is inspected on."""
    try:
        recipe = state.runtime.inspector.library.recipe(part)
    except (KeyError, ValueError):
        raise HTTPException(404, f"recipe '{part}' not found") from None
    want = recipe.image.calibration_profile
    if want != profile:
        raise HTTPException(422, f"recipe '{part}' is inspected on profile '{want}', not '{profile}'")


@router.get("/api/merge/{profile}/adjust", response_model=MergeAdjustOut)
async def merge_adjust(
    profile: str, part: str | None = PartQuery, state: AppState = Depends(get_state)
) -> MergeAdjustOut:
    """Manual merge corrections: the profile's, and the part's on top of it."""
    if part:
        _check_part_profile(state, part, profile)
    return MergeAdjustOut.model_validate(await _call(lambda: _svc(state).adjust_info(profile, part)))


@router.put("/api/merge/{profile}/adjust/{camera_id}", response_model=MergeAdjustOut)
async def set_merge_adjust(
    profile: str,
    camera_id: str,
    adjust: MergeAdjust,
    part: str | None = Query(None, description="Save as this part's own adjustment instead of the profile's"),
    state: AppState = Depends(get_state),
) -> MergeAdjustOut:
    """Save one camera's manual correction (all zero / scale 1 = remove it).
    The previous file goes to history."""
    svc = _svc(state)
    if part:
        _check_part_profile(state, part, profile)

    def work() -> MergeAdjustOut:
        if part:
            svc.set_part_adjust(part, profile, camera_id, adjust)
        else:
            svc.set_profile_adjust(profile, camera_id, adjust)
        return MergeAdjustOut.model_validate(svc.adjust_info(profile, part))

    return await _call(work)


def _crop(img, scale: float, x: int | None, y: int | None, w: int | None, h: int | None):  # type: ignore[no-untyped-def]
    if None in (x, y, w, h):
        return img
    assert x is not None and y is not None and w is not None and h is not None
    x0, y0 = max(0, int(x * scale)), max(0, int(y * scale))
    x1, y1 = int((x + w) * scale), int((y + h) * scale)
    out = img[y0:y1, x0:x1]
    if out.size == 0:
        raise CalibrationError("crop is outside the canvas")
    return out


@router.get("/api/merge/{profile}", response_model=MergeInfoOut)
async def merge_info(
    profile: str,
    scale: float | None = Query(None, gt=0, le=1),
    part: str | None = PartQuery,
    draft: str | None = DraftQuery,
    state: AppState = Depends(get_state),
) -> MergeInfoOut:
    svc = _svc(state)
    s = scale or svc.cfg.preview_scale
    d = _draft(draft)
    m = await _call(lambda: svc.merger(profile, s, part, d))
    fp = {
        cam: [((px + 0.5) / m.scale - 0.5, (py + 0.5) / m.scale - 0.5) for px, py in pts]
        for cam, pts in m.footprints().items()
    }
    return MergeInfoOut(
        profile=profile,
        scale=m.scale,
        width=m.size[0],
        height=m.size[1],
        canvas_width=m.canvas_size[0],
        canvas_height=m.canvas_size[1],
        cameras=m.camera_ids,
        footprints=fp,
    )


@router.get(
    "/api/merge/{profile}/snapshot.jpg",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}},
)
async def merge_snapshot(
    profile: str,
    scale: float | None = Query(None, gt=0, le=1, description="Canvas scale; default preview_scale"),
    x: int | None = Query(None, ge=0, description="Crop, full-canvas px"),
    y: int | None = Query(None, ge=0),
    w: int | None = Query(None, gt=0),
    h: int | None = Query(None, gt=0),
    quality: int = Query(90, ge=30, le=100),
    part: str | None = PartQuery,
    draft: str | None = DraftQuery,
    sample: str | None = SampleQuery,
    state: AppState = Depends(get_state),
) -> Response:
    svc = _svc(state)
    s = scale or svc.cfg.preview_scale
    d = _draft(draft)

    def work() -> bytes:
        if sample:
            img = svc.merged_sample(profile, sample, s)
        else:
            img, _missing = svc.merge(profile, s, part=part, draft=d)
        return encode_jpeg(_crop(img, s, x, y, w, h), quality, None)

    data = await _call(work)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/api/merge/{profile}/samples", response_model=list[MergedSampleOut])
async def merge_samples(profile: str, state: AppState = Depends(get_state)) -> list[MergedSampleOut]:
    """Saved merged canvases of a profile (データ保存 on the merge page), newest first."""
    return [
        MergedSampleOut.model_validate(s) for s in await _call(lambda: _svc(state).merged_samples(profile))
    ]


@router.post("/api/merge/{profile}/capture", response_model=MergeCaptureOut)
async def merge_capture(profile: str, state: AppState = Depends(get_state)) -> MergeCaptureOut:
    """Save one full-resolution merged canvas (data/samples/merged/<profile>/)."""
    return MergeCaptureOut.model_validate(await _call(lambda: _svc(state).capture_merged(profile)))


@router.websocket("/ws/merge/{profile}/preview")
async def merge_preview(
    websocket: WebSocket,
    profile: str,
    fps: float = 5.0,
    scale: float | None = None,
    part: str | None = None,
    state: AppState = Depends(get_ws_state),
) -> None:
    """Binary JPEG frames of the merged canvas. A text message ``{"error": ...}`` reports problems."""
    svc = _svc(state)
    await websocket.accept()
    s = min(max(scale or svc.cfg.preview_scale, 0.05), 0.5)
    period = 1.0 / min(max(fps, 0.5), 15.0)
    quality = state.station.ui.preview_jpeg_quality

    async def stream() -> None:
        while True:
            t0 = time.monotonic()
            try:
                img, _missing = await run_in_threadpool(lambda: svc.merge(profile, s, part=part))
                data = await run_in_threadpool(encode_jpeg, img, quality, None)
                await websocket.send_bytes(data)
            except (CalibrationError, KeyError) as exc:
                await websocket.send_json({"error": str(exc)})
                await asyncio.sleep(2.0)
            await asyncio.sleep(max(period - (time.monotonic() - t0), 0))

    try:
        await stream_until_closed(websocket, stream)
    finally:
        with contextlib.suppress(Exception):
            await websocket.close()
