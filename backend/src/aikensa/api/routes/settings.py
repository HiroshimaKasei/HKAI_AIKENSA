"""Settings page: machine-local settings (camera roles and controls, PLC input timing, MySQL connection,
SAM 2 model)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from aikensa.api.deps import AppState, get_state
from aikensa.api.schemas import (
    AreaLevelOut,
    BrightnessMatchIn,
    BrightnessMatchOut,
    CameraAssignIn,
    CameraControlsIn,
    CameraControlsOut,
    CameraRequirementsOut,
    CameraRoleOut,
    CameraSettingsOut,
    DioSettingsIn,
    DioSettingsOut,
    DioTestIn,
    DiscoveredCamera,
    DisplaySettingsIn,
    DisplaySettingsOut,
    ImageSettingsIn,
    ImageSettingsOut,
    IoAddressIn,
    IoTestIn,
    IoTestOut,
    IoTimingIn,
    IoTimingOut,
    MetricsSettingsIn,
    MetricsSettingsOut,
    MySqlCheckIn,
    MySqlCheckOut,
    MySqlSettingsIn,
    MySqlSettingsOut,
    SamApplyIn,
    SamPartStepOut,
    SamSettingsIn,
    SamSettingsOut,
    WhiteBalanceIn,
    WhiteBalanceOut,
)
from aikensa.domain.recipe import PartFile
from aikensa.domain.station import IC4CameraConfig, device_id
from aikensa.engine.inference_settings import inference_steps, step_values
from aikensa.engine.library import Inspector
from aikensa.engine.part_settings import load_regions
from aikensa.hardware.cameras.base import CameraError
from aikensa.runtime.local_settings import load_camera_assignment, settings_dir
from aikensa.runtime.pc_station import base_station
from aikensa.vision.white_balance import AreaError, Rect

router = APIRouter(tags=["settings"])
T = TypeVar("T")


def discovered(state: AppState) -> tuple[list[DiscoveredCamera], str | None]:
    """Connected IC4 cameras, each marked supported or not (with the reason) and with its current role."""
    from aikensa.hardware.cameras.ic4_cam import list_devices, sdk_problem

    cfg = state.runtime.config
    req = cfg.camera_requirements
    roles = {c.serial: c.id for c in cfg.cameras if isinstance(c, IC4CameraConfig)}
    out = []
    for d in list_devices():
        problem = req.model_problem(d["model"])
        out.append(
            DiscoveredCamera(
                **d, supported=problem is None, reason=problem, assigned_to=roles.get(d["serial"])
            )
        )
    return out, sdk_problem()


def camera_settings(state: AppState, moved: list[str] | None = None) -> CameraSettingsOut:
    rt = state.runtime
    cfg = rt.config
    paths = rt.paths
    base = base_station(paths, cfg.id)
    in_file = {c.id: c for c in base.cameras}  # a camera taken away runs until the restart
    devices, problem = discovered(state)
    roles = []
    for c in cfg.cameras:
        stream = rt.cameras.get(c.id)
        st = stream.describe() if stream else {}
        info = st.get("driver_info") or {}
        roles.append(
            CameraRoleOut(
                id=c.id,
                name=c.name,
                driver=c.driver,
                device=device_id(c),
                station_device=device_id(in_file.get(c.id, c)),
                state=st.get("state", "stopped"),
                fps=st.get("fps", 0.0),
                max_fps=st.get("max_fps", c.fps),
                width=st.get("width"),
                height=st.get("height"),
                last_error=st.get("last_error"),
                model=info.get("model"),
                rotate_180=c.rotate_180,
                station_rotate_180=in_file.get(c.id, c).rotate_180,
                hw_rotation=info.get("hw_rotation"),
                station_fps=in_file.get(c.id, c).fps,
            )
        )
    local = settings_dir(paths, cfg.id) / "cameras.yaml"
    req = cfg.camera_requirements
    return CameraSettingsOut(
        station=cfg.id,
        requirements=CameraRequirementsOut(
            enforce=req.enforce, resolution=req.resolution, models=req.models, reason=req.reason
        ),
        cameras=roles,
        devices=devices,
        sdk_problem=problem,
        local_file=local.relative_to(paths.data_dir).as_posix()
        if load_camera_assignment(paths, cfg.id)
        else None,
        moved=moved or [],
    )


@router.get("/api/settings/cameras", response_model=CameraSettingsOut)
async def get_camera_settings(state: AppState = Depends(get_state)) -> CameraSettingsOut:
    """Camera roles (which physical camera is cam1 / cam2), connected cameras and their support status."""
    return await run_in_threadpool(camera_settings, state)


@router.put("/api/settings/cameras", response_model=CameraSettingsOut)
async def put_camera_settings(
    body: CameraAssignIn, state: AppState = Depends(get_state)
) -> CameraSettingsOut:
    """Assign physical cameras to camera ids on this machine and restart the cameras that changed.
    With ``move_calibration`` the lens / homography / adjustment records follow the physical camera."""

    def work() -> CameraSettingsOut:
        moved = state.runtime.assign_cameras(body.cameras, body.move_calibration, body.rotate_180, body.fps)
        state.station = state.runtime.config
        return camera_settings(state, moved)

    try:
        return await run_in_threadpool(work)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0]) if exc.args else "not found") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/api/settings/cameras/{camera_id}/controls", response_model=CameraControlsOut)
async def get_camera_controls(camera_id: str, state: AppState = Depends(get_state)) -> CameraControlsOut:
    """Image controls of a camera (exposure, gain, white balance, hue, ...) with live values and ranges."""
    try:
        data = await run_in_threadpool(state.runtime.camera_controls, camera_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0]) if exc.args else "not found") from None
    return CameraControlsOut.model_validate(data)


@router.put("/api/settings/cameras/{camera_id}/controls", response_model=CameraControlsOut)
async def put_camera_controls(
    camera_id: str, body: CameraControlsIn, state: AppState = Depends(get_state)
) -> CameraControlsOut:
    """Apply controls live (applied on the camera's own capture thread); ``save`` stores them for this
    station so they are re-applied at every start."""

    def work() -> CameraControlsOut:
        failed = state.runtime.set_camera_controls(camera_id, body.values, body.save)
        state.station = state.runtime.config
        return CameraControlsOut.model_validate(
            {**state.runtime.camera_controls(camera_id), "failed": failed}
        )

    try:
        return await run_in_threadpool(work)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0]) if exc.args else "not found") from None
    except CameraError as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def check_area(rect: Rect) -> None:
    x, y, w, h = rect
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1):
        raise HTTPException(422, "the area must lie inside the picture (parts of 0..1)")


async def area_work(work: Callable[[], T]) -> T:
    """Run ``work`` on an area of the live view; its problems become codes the page explains."""
    try:
        return await run_in_threadpool(work)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0]) if exc.args else "not found") from None
    except AreaError as exc:
        raise HTTPException(409, {"code": exc.code, "message": str(exc)}) from None
    except CameraError as exc:
        raise HTTPException(409, {"code": "camera", "message": str(exc)}) from None


@router.post("/api/settings/cameras/{camera_id}/white-balance", response_model=WhiteBalanceOut)
async def white_balance_area(
    camera_id: str, body: WhiteBalanceIn, state: AppState = Depends(get_state)
) -> WhiteBalanceOut:
    """White balance from an area of the live view (something white or grey): the camera's red / blue ratios
    give it the wanted colour (neutral by default), auto white balance off; ``save`` keeps them for this
    station (locked)."""
    check_area(body.rect)

    def work() -> WhiteBalanceOut:
        white = (body.white.r_g, body.white.b_g) if body.white else None
        out = state.runtime.white_balance_area(camera_id, body.rect, body.save, white)
        state.station = state.runtime.config
        return WhiteBalanceOut.model_validate(
            {**out, "controls": {**state.runtime.camera_controls(camera_id), "failed": []}}
        )

    return await area_work(work)


@router.get("/api/settings/cameras/{camera_id}/area", response_model=AreaLevelOut)
async def camera_area(
    camera_id: str, x: float, y: float, w: float, h: float, state: AppState = Depends(get_state)
) -> AreaLevelOut:
    """Mean colour and brightness of an area of the camera's newest picture (parts of the frame, 0..1)."""
    rect = (x, y, w, h)
    check_area(rect)
    return await area_work(lambda: AreaLevelOut.model_validate(state.runtime.area_level(camera_id, rect)))


@router.post("/api/settings/cameras/{camera_id}/brightness-match", response_model=BrightnessMatchOut)
async def match_brightness_area(
    camera_id: str, body: BrightnessMatchIn, state: AppState = Depends(get_state)
) -> BrightnessMatchOut:
    """Change the camera's gain or exposure time until a white area of the live view has the brightness
    ``target``; auto exposure and auto gain go off and the values are saved for this camera."""
    check_area(body.rect)

    def work() -> BrightnessMatchOut:
        out = state.runtime.match_brightness_area(camera_id, body.rect, body.target, body.by)
        state.station = state.runtime.config
        return BrightnessMatchOut.model_validate(
            {**out, "controls": {**state.runtime.camera_controls(camera_id), "failed": []}}
        )

    return await area_work(work)


# -- PLC input timing ------------------------------------------------------------------------------
@router.get("/api/settings/io", response_model=IoTimingOut)
async def get_io_timing(state: AppState = Depends(get_state)) -> IoTimingOut:
    """PLC input timing: poll interval and debounce (a press must last poll + debounce to count)."""
    return IoTimingOut.model_validate(state.runtime.io_timing())


@router.put("/api/settings/io", response_model=IoTimingOut)
async def put_io_timing(body: IoTimingIn, state: AppState = Depends(get_state)) -> IoTimingOut:
    """Save the timing on this PC (null = station file value) and apply it immediately."""

    def work() -> IoTimingOut:
        out = state.runtime.set_io_timing(body.poll_interval_ms, body.debounce_ms)
        state.station = state.runtime.config
        return IoTimingOut.model_validate(out)

    return await run_in_threadpool(work)


@router.put("/api/settings/io/address", response_model=IoTimingOut)
async def put_io_address(body: IoAddressIn, state: AppState = Depends(get_state)) -> IoTimingOut:
    """The SiO unit's address on this PC (null = station file value). Saved, then the I/O reconnects at once.
    409 while an inspection is running, 422 when the station has no SiO unit."""

    def work() -> IoTimingOut:
        try:
            out = state.runtime.set_io_address(body.host, body.port)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        state.station = state.runtime.config
        return IoTimingOut.model_validate(out)

    return await run_in_threadpool(work)


@router.post("/api/settings/io/test", response_model=IoTestOut)
async def test_io_address(body: IoTestIn, state: AppState = Depends(get_state)) -> IoTestOut:
    """接続テスト: connect to a SiO unit and read its inputs once (never writes an output; nothing saved)."""
    out = await run_in_threadpool(state.runtime.test_io_address, body.host, body.port)
    return IoTestOut.model_validate(out)


# -- PLC connection and what its inputs / outputs do -----------------------------------------------
@router.get("/api/settings/dio", response_model=DioSettingsOut)
async def get_dio(state: AppState = Depends(get_state)) -> DioSettingsOut:
    """Protocol, address and the function of every input and output."""
    return DioSettingsOut.model_validate(await run_in_threadpool(state.runtime.dio_settings))


@router.put("/api/settings/dio", response_model=DioSettingsOut)
async def put_dio(body: DioSettingsIn, state: AppState = Depends(get_state)) -> DioSettingsOut:
    """Save on this PC (null = back to the station file) and connect again. 409 while an inspection runs."""

    def work() -> DioSettingsOut:
        try:
            out = state.runtime.set_dio(body.io)
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        state.station = state.runtime.config
        return DioSettingsOut.model_validate(out)

    return await run_in_threadpool(work)


@router.post("/api/settings/dio/test", response_model=IoTestOut)
async def test_dio(body: DioTestIn, state: AppState = Depends(get_state)) -> IoTestOut:
    """接続テスト: connect and read the inputs once (never writes an output; nothing saved)."""
    return IoTestOut.model_validate(await run_in_threadpool(state.runtime.test_dio, body.io))


# -- production metrics ---------------------------------------------------------------------------
@router.get("/api/settings/metrics", response_model=MetricsSettingsOut)
async def get_metrics_settings(state: AppState = Depends(get_state)) -> MetricsSettingsOut:
    """稼働時間 rule: how long a gap between inspections may be before the line counts as stopped."""
    return MetricsSettingsOut.model_validate(state.runtime.metrics_settings())


@router.put("/api/settings/metrics", response_model=MetricsSettingsOut)
async def put_metrics_settings(
    body: MetricsSettingsIn, state: AppState = Depends(get_state)
) -> MetricsSettingsOut:
    """Save on this PC (null = station file value); the dashboard uses it at once."""
    return MetricsSettingsOut.model_validate(
        await run_in_threadpool(lambda: state.runtime.set_metrics(body.idle_gap_min))
    )


# -- 検査 page display -----------------------------------------------------------------------------
@router.get("/api/settings/display", response_model=DisplaySettingsOut)
async def get_display_settings(state: AppState = Depends(get_state)) -> DisplaySettingsOut:
    """How long the 検査 page shows a result before it goes back to the live view (this PC's default)."""
    return DisplaySettingsOut.model_validate(state.runtime.display_settings())


@router.put("/api/settings/display", response_model=DisplaySettingsOut)
async def put_display_settings(
    body: DisplaySettingsIn, state: AppState = Depends(get_state)
) -> DisplaySettingsOut:
    """Save on this PC (null = station file value). A part can override it (part page)."""
    return DisplaySettingsOut.model_validate(
        await run_in_threadpool(lambda: state.runtime.set_display(body.result_hold_s, body.result_line_width))
    )


# -- inspection image retention --------------------------------------------------------------------
@router.get("/api/settings/images", response_model=ImageSettingsOut)
async def get_image_settings(state: AppState = Depends(get_state)) -> ImageSettingsOut:
    """How long the inspection images (nama / kekka) are kept, and how much space they use now."""
    return ImageSettingsOut.model_validate(await run_in_threadpool(state.runtime.image_retention.settings))


@router.put("/api/settings/images", response_model=ImageSettingsOut)
async def put_image_settings(body: ImageSettingsIn, state: AppState = Depends(get_state)) -> ImageSettingsOut:
    """Save on this PC (null = station file value, 0 = keep forever). The cleanup then runs in the background:
    images of older days are deleted, the results DB keeps every row."""
    return ImageSettingsOut.model_validate(
        await run_in_threadpool(state.runtime.image_retention.set_keep_days, body.keep_images_days)
    )


# -- MySQL connection ------------------------------------------------------------------------------
@router.get("/api/settings/mysql", response_model=MySqlSettingsOut)
async def get_mysql_settings(state: AppState = Depends(get_state)) -> MySqlSettingsOut:
    """The central MySQL connection of this PC (the password itself is never returned)."""
    return MySqlSettingsOut.model_validate(state.runtime.mysql_settings())


@router.put("/api/settings/mysql", response_model=MySqlSettingsOut)
async def put_mysql_settings(body: MySqlSettingsIn, state: AppState = Depends(get_state)) -> MySqlSettingsOut:
    """Save host / port / user / password (encrypted for this Windows user) and restart the sender.
    ``enabled: null`` = follow the station file."""

    def work() -> MySqlSettingsOut:
        out = state.runtime.set_mysql(body.model_dump(exclude_unset=True))
        state.station = state.runtime.config
        return MySqlSettingsOut.model_validate(out)

    return await run_in_threadpool(work)


@router.post("/api/settings/mysql/check", response_model=MySqlCheckOut)
async def check_mysql(
    body: MySqlCheckIn | None = None, state: AppState = Depends(get_state)
) -> MySqlCheckOut:
    """Read-only connection test: connects, reads the server version, the table's columns and row count.
    Writes nothing."""
    values = body.model_dump(exclude_none=True) if body else None
    return MySqlCheckOut.model_validate(await run_in_threadpool(state.runtime.check_mysql, values))


# -- SAM 2 (parts that outline with SAM, e.g. the 日常点検 gauge) -------------------------------------------
def _sam_parts(state: AppState) -> list[SamPartStepOut]:
    """Every sam_refine step of this PC's parts with its box expansion: one row per part file and step, and
    one more for a variant that has its own values."""
    insp = state.runtime.inspector
    rows: list[SamPartStepOut] = []
    seen: set[tuple[str, str, str | None]] = set()
    for pf in insp.library.files().values():
        raw_variants = pf.raw.get("variants") or {}
        for rid in pf.recipe_ids():
            variant = rid.partition("/")[2] or None
            try:
                c = insp.compiled(rid)
            except Exception:  # an invalid part is reported on its own page
                continue
            for s in inference_steps(c):
                if not s["expand_keys"]:
                    continue
                patch = ((raw_variants.get(variant) or {}).get("steps") or {}).get(s["step"]) or {}
                own = variant if any(k in patch for k in s["expand_keys"]) else None
                key = (pf.file_id, s["step"], own)
                if key in seen:
                    continue
                seen.add(key)
                # the file's own name for a value of every variant, the variant's name for its own value
                base = pf.raw.get("name") if isinstance(pf.raw.get("name"), dict) else {}
                name = (
                    {"ja": c.recipe.name.ja, "en": c.recipe.name.en, "id": c.recipe.name.id}
                    if own
                    else {
                        "ja": base.get("ja") or c.recipe.name.ja,
                        "en": base.get("en") or c.recipe.name.en,
                        "id": base.get("id") or c.recipe.name.id,
                    }
                )
                rows.append(
                    SamPartStepOut(
                        recipe_id=rid,
                        file_id=pf.file_id,
                        variant=own,
                        name=name,
                        step=s["step"],
                        enabled=s["enabled"],
                        margin_px=s["margin_px"],
                        margin=s["margin"],
                        **_program_values(insp, state.runtime.config.id, pf, s["step"]),
                    )
                )
    return rows


def _program_values(insp: Inspector, station: str, pf: PartFile, step: str) -> dict[str, Any]:
    """A built-in part: the program's box expansion and whether this PC has its own."""
    if not pf.builtin:
        return {}
    program = step_values(pf.resolve(pf.variants[0] if pf.variants else None), step)
    mine = load_regions(insp.paths, station, pf.file_id).steps.get(step) or {}
    return {
        "builtin": True,
        "local": any(k in mine for k in ("margin_px", "margin")),
        "program_margin_px": program.get("margin_px"),
        "program_margin": program.get("margin"),
    }


def _sam_out(state: AppState) -> SamSettingsOut:
    return SamSettingsOut.model_validate({**state.runtime.sam.state(), "parts": _sam_parts(state)})


@router.get("/api/settings/sam", response_model=SamSettingsOut)
async def get_sam_settings(state: AppState = Depends(get_state)) -> SamSettingsOut:
    """The SAM 2 model this PC uses (downloaded by the program), the parts' SAM slots, the download in
    progress and every part's box expansion before SAM."""
    try:
        return await run_in_threadpool(_sam_out, state)
    except (FileNotFoundError, ValueError) as exc:  # config/models/sam2.yaml missing / invalid
        raise HTTPException(500, str(exc)) from None


@router.put("/api/settings/sam", response_model=SamSettingsOut)
async def put_sam_settings(body: SamSettingsIn, state: AppState = Depends(get_state)) -> SamSettingsOut:
    """Save the choice on this PC (data/settings/sam.yaml). Nothing is downloaded or linked: that is
    ``POST /api/settings/sam/apply``."""

    def work() -> SamSettingsOut:
        try:
            state.runtime.sam.save_settings(body.model, body.auto_download)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return _sam_out(state)

    return await run_in_threadpool(work)


@router.post("/api/settings/sam/apply", response_model=SamSettingsOut)
async def apply_sam(body: SamApplyIn | None = None, state: AppState = Depends(get_state)) -> SamSettingsOut:
    """Download the model (unless this PC has it) in the background, then link it to the SAM slots of the
    parts that use SAM (sam_refine: the daily-check gauge; other parts are never touched). Follow ``job``
    (GET): an error names every source that failed; nothing is linked then. 409 while a download is
    running."""

    def work() -> SamSettingsOut:
        try:
            state.runtime.sam.apply(body.model if body else None)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None
        return _sam_out(state)

    return await run_in_threadpool(work)


@router.post("/api/settings/sam/cancel", response_model=SamSettingsOut)
async def cancel_sam(state: AppState = Depends(get_state)) -> SamSettingsOut:
    """Stop the running download (nothing is linked)."""
    state.runtime.sam.cancel()
    return await run_in_threadpool(_sam_out, state)
