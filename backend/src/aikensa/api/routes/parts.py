"""Part recipes, step catalogue, model aliases, "test on image" (never touches PLC / counters / results)."""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import asdict
from typing import Any, Literal, TypeVar

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from aikensa.api.deps import AppState, get_state
from aikensa.api.routes.uploads import take_upload
from aikensa.api.routes.variants import undo_file
from aikensa.api.schemas import (
    AliasDetailOut,
    AssignIn,
    AssignOut,
    ClipChainEditIn,
    ClipChainOut,
    ClipChainPreviewOut,
    ClipChainTestOut,
    ClipCheckOut,
    ClipColumnOut,
    ClipEndsOut,
    ClipHeightOut,
    ClipHeightTestOut,
    ClipMarkFoundOut,
    ClipMarkingsOut,
    ClipMarkItemOut,
    ClipMarkResultOut,
    ClipModelOut,
    ClipResultOut,
    ClipStageOut,
    GeometryCopyIn,
    GeometryCopyOut,
    InferenceSettingsOut,
    InferenceStepIn,
    InferenceStepOut,
    InspectionOut,
    LinkCheckModelIn,
    LinkCheckModelOut,
    LocalSettingsIn,
    ModelAliasOut,
    ModelDetailOut,
    ModelInfoOut,
    OwnSlotIn,
    OwnSlotOut,
    PartGeometryIn,
    PartGeometryOut,
    PartModelsOut,
    PartNominalIn,
    PartOperatorIn,
    PartOperatorOut,
    PartPitchIn,
    PartPitchOut,
    PartRegionsOut,
    PartTimerSettings,
    RecipeDetailOut,
    RecipeInfoOut,
    RegionIn,
    RegionPadIn,
    RegionTestIn,
    RegionTestOut,
    ResultHoldIn,
    StepTypeOut,
    WindowCheckEnableIn,
    WindowCheckIn,
    WindowCheckOut,
    WindowChecksOut,
    WindowFitOut,
    WindowShapeIn,
)
from aikensa.calibration.service import CalibrationError
from aikensa.domain.recipe import PartFile, PartTimerConfig, prompt_every
from aikensa.engine import clip_chain, own_slot, thumbnails, window_checks
from aikensa.engine.annotate import annotate, height_crop
from aikensa.engine.class_names import too_old_for
from aikensa.engine.inference_settings import (
    apply_values,
    check_values,
    has_values,
    inference_steps,
    step_values,
)
from aikensa.engine.library import Inspector
from aikensa.engine.model_assign import check_assignment
from aikensa.engine.model_check import part_model_report
from aikensa.engine.part_edit import (
    PartEditError,
    get_value,
    set_nominal,
    set_step_values,
    set_values,
    where_written,
)
from aikensa.engine.part_edit import backups as part_backups
from aikensa.engine.part_image import make_part_image
from aikensa.engine.part_settings import (
    GAUGE_FIELDS,
    SHARED_KEY,
    PitchOverride,
    apply_regions,
    check_image_quad,
    check_image_rect,
    check_rect,
    check_tolerances,
    fit_window,
    geometry_key,
    leftover_fields,
    load_regions,
    part_image_size,
    quad_rect,
    quad_size,
    quad_warp,
    rect_quad,
    rect_steps,
    rect_windows,
    regions_path,
    rotate_quad,
    save_regions,
    variant_key,
    warp_quad,
    window_shape_values,
    window_shapes,
    window_steps,
    windows_outside,
    with_window_shape,
)
from aikensa.engine.registry import catalogue
from aikensa.engine.runner import RecipeError, chain_segments, compile_recipe, main_check, pitch_spec
from aikensa.engine.types import (
    Check,
    Classified,
    Detections,
    MarkingFound,
    Measurements,
    Scalar,
    final_outcome,
)
from aikensa.imageio import encode_jpeg
from aikensa.inference.backend import BackendUnavailable
from aikensa.inference.checkpoint import CheckpointError, checkpoint_info
from aikensa.inference.registry import ModelEntry, ModelRegistry

log = logging.getLogger(__name__)
router = APIRouter(tags=["parts"])
T = TypeVar("T")
MAX_UPLOAD = 64 * 1024 * 1024
MAX_MODEL_UPLOAD = 2 * 1024 * 1024 * 1024  # checkpoints are 5 - 300 MB
MODEL_FILE = re.compile(r"^[^\/:*?\"<>|]{1,120}\.pt$", re.IGNORECASE)


def _insp(state: AppState) -> Inspector:
    return state.runtime.inspector


async def _call(fn: Callable[[], T]) -> T:
    try:
        return await run_in_threadpool(fn)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0]) if exc.args else "not found") from None
    except FileNotFoundError as exc:
        raise HTTPException(409, f"model file missing: {exc}") from None
    except BackendUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    except (RecipeError, CalibrationError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/api/parts", response_model=list[RecipeInfoOut])
async def list_parts(state: AppState = Depends(get_state)) -> list[RecipeInfoOut]:
    infos = await _call(_insp(state).library.infos)
    return [RecipeInfoOut.model_validate(i.to_json()) for i in infos]


@router.get("/api/steps", response_model=list[StepTypeOut])
async def list_steps() -> list[StepTypeOut]:
    return [StepTypeOut.model_validate(s) for s in catalogue()]


@router.get("/api/reasons", response_model=dict[str, dict[str, str | bool]])
async def list_reasons(state: AppState = Depends(get_state)) -> dict[str, dict[str, str | bool]]:
    """NG / RECHECK reason catalogue (config/reasons.yaml): code -> texts."""
    cat = _insp(state).library.reasons
    return {k: v.model_dump(exclude_none=True) for k, v in cat.reasons.items()} if cat else {}


@router.get("/api/models", response_model=list[ModelAliasOut])
async def list_models(state: AppState = Depends(get_state)) -> list[ModelAliasOut]:
    reg = _insp(state).registry
    files = {e.sha256: e.file for e in reg.entries()}
    return [ModelAliasOut(alias=a, sha256=s, file=files.get(s)) for a, s in sorted(reg.aliases().items())]


@router.get("/api/models/detail", response_model=ModelDetailOut)
async def model_detail(
    state: AppState = Depends(get_state),
    alias: str | None = Query(None, description="e.g. 828XXW0X0P/clip@current"),
    sha256: str | None = Query(None),
) -> ModelDetailOut:
    """Class ids / names, task, keypoints and training size of a registered checkpoint."""
    reg = _insp(state).registry
    if (alias is None) == (sha256 is None):
        raise HTTPException(422, "give exactly one of alias / sha256")

    def load() -> ModelDetailOut:
        return _detail(reg, reg.resolve_alias(alias) if alias else reg.entry(sha256 or ""))

    return await _call(load)


def _detail(reg: ModelRegistry, e: ModelEntry) -> ModelDetailOut:
    info, error = None, None
    try:
        info = ModelInfoOut.model_validate(reg.info(e.sha256))
    except Exception as exc:  # unreadable checkpoint: show why
        error = f"{type(exc).__name__}: {exc}"
    return ModelDetailOut(
        sha256=e.sha256,
        file=e.file,
        source=e.source,
        added_at=e.added_at,
        aliases=reg.alias_of(e.sha256),
        info=info,
        error=error,
    )


@router.get("/api/models/all", response_model=list[ModelDetailOut])
async def list_checkpoints(state: AppState = Depends(get_state)) -> list[ModelDetailOut]:
    """Every checkpoint in the store, newest first (also those no alias points at, e.g. just imported)."""
    reg = _insp(state).registry
    return await _call(
        lambda: [_detail(reg, e) for e in sorted(reg.entries(), key=lambda e: e.added_at, reverse=True)]
    )


@router.post("/api/models/import", response_model=ModelDetailOut)
async def import_model(
    request: Request,
    state: AppState = Depends(get_state),
    filename: str = Query(..., description="original file name (.pt)"),
    upload: str | None = Query(None, description="A finished /api/uploads id instead of a body (big files)"),
) -> ModelDetailOut:
    """Upload a trained checkpoint (raw file body, or ``upload`` = a file sent in pieces to /api/uploads).
    It is checked (an ultralytics checkpoint that loads),
    stored by SHA-256 and its classes are read. Nothing uses it until it is linked to a recipe model slot."""
    name = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if not MODEL_FILE.match(name):
        raise HTTPException(422, "a .pt checkpoint file name is expected")
    reg = _insp(state).registry
    incoming = reg.dir / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    tmp = incoming / f"{uuid.uuid4().hex}.part"
    try:
        size = 0
        if upload:
            size = take_upload(state.runtime.paths, upload, tmp)
            if size > MAX_MODEL_UPLOAD:
                raise HTTPException(413, "checkpoint larger than 2 GB")
        else:
            with tmp.open("wb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_MODEL_UPLOAD:
                        raise HTTPException(413, "checkpoint larger than 2 GB")
                    await run_in_threadpool(f.write, chunk)
        if size == 0:
            raise HTTPException(422, "empty upload")

        def store() -> ModelDetailOut:
            try:
                info = checkpoint_info(tmp)
            except CheckpointError as exc:
                raise HTTPException(422, str(exc)) from None
            if info["blocking"]:
                missing = ", ".join(info["blocking"])
                raise HTTPException(422, f"{name} needs modules that are not installed: {missing}")
            return _detail(reg, reg.add(tmp, source=f"upload: {name}", name=name))

        return await _call(store)
    finally:
        tmp.unlink(missing_ok=True)


def _all_compiled(insp: Any) -> list[Any]:
    """Every recipe of this PC that compiles (an invalid one is reported on its own page)."""
    out = []
    for i in insp.library.infos():
        with contextlib.suppress(Exception):
            out.append(insp.compiled(i.id))
    return out


@router.post("/api/models/assign", response_model=AssignOut)
async def assign_model(body: AssignIn, state: AppState = Depends(get_state)) -> AssignOut:
    """Link a checkpoint to a recipe model slot: point the slot's alias at it (the previous checkpoint stays
    in the alias history). ``dry_run`` only reports the checks (task, loadable, class ids / names)."""
    insp = _insp(state)

    def work() -> AssignOut:
        if not body.dry_run:
            insp.name_classes()  # every part with this slot, with the model linked until now
        c, sha, classes = insp.compiled(body.recipe_id), body.sha256, body.classes
        pf = insp.library.files()[body.recipe_id.partition("/")[0]]
        others = _all_compiled(insp)
        chk = check_assignment(insp.registry, c, body.model, sha, others=others, classes=classes)
        apart: list[str] = []  # other parts on the slot that lose a class and fit the model linked now
        if chk.alias and chk.current_sha256 and chk.others_lost:
            files = insp.library.files()
            lost = {rid.partition("/")[0] for rid in chk.others_lost} - {pf.file_id}
            if lost and all(
                own_slot.can_split(files[f]) and own_slot.model_for(insp, files[f], chk.alias) is not None
                for f in lost
            ):
                apart = sorted(lost)
        if apart and body.keep_others:
            others = [o for o in others if (o.recipe.id or "").partition("/")[0] not in apart]
            chk = check_assignment(insp.registry, c, body.model, sha, others=others, classes=classes)
        if not chk.by_name and too_old_for(insp.paths, pf, insp.registry, body.sha256):
            chk.warnings.append(
                "the part lists its clips by class id of an older model that is not on this PC: they may "
                "mean other clips here. Take a newer version of the part"
            )
        applied = False
        if not body.dry_run:
            if chk.blocking:
                raise HTTPException(409, "; ".join(chk.blocking))
            if chk.warnings and not body.force:
                raise HTTPException(409, "; ".join(chk.warnings) + " (confirm to link anyway)")
            assert chk.alias is not None
            if body.classes:  # the same model with these class names
                chk.new_sha256 = insp.registry.with_classes(body.sha256, body.classes).sha256
            with state.runtime.part_files:  # between two inspections
                for f in apart if body.keep_others else []:
                    note = f"kept: {chk.new_sha256[:12]} does not have every class of this part"
                    own_slot.own_slot(insp, f, chk.alias, note)
                insp.registry.set_alias(chk.alias, chk.new_sha256, body.note)
                insp.name_classes()  # a part that had no model until now
            state.runtime.models_changed({chk.alias})  # loaded now, not at the operator's next press
            applied = True
        names = {i: (was, now) for i, (was, now) in insp.registry.class_names(body.sha256).items()}
        new = insp.registry.check_names(body.sha256, body.classes) if body.classes else {}
        every = [{"id": i, "trained": was, "name": new.get(i, now)} for i, (was, now) in names.items()]
        return AssignOut.model_validate(
            {**chk.to_json(), "applied": applied, "model_classes": every, "apart": apart}
        )

    return await _call(work)


@router.post("/api/models/own-slot", response_model=OwnSlotOut)
async def own_model_slot(body: OwnSlotIn, state: AppState = Depends(get_state)) -> OwnSlotOut:
    """A part file leaves a model slot it shares with other parts and gets its own, with the newest model of
    that slot that has every class it asks for (e.g. HOLE); the other parts keep theirs."""
    insp = _insp(state)

    def work() -> OwnSlotOut:
        insp.name_classes([body.file_id])
        if len(own_slot.parts_on(insp, body.alias)) < 2:
            raise HTTPException(409, f"no other part uses '{body.alias}': link the model to it instead")
        new, sha = own_slot.own_slot(insp, body.file_id, body.alias, f"own slot, taken from {body.alias}")
        assert sha is not None
        return OwnSlotOut(file_id=body.file_id, alias=new, sha256=sha)

    return await _call(work)


@router.get("/api/models/alias", response_model=AliasDetailOut)
async def alias_detail(alias: str = Query(...), state: AppState = Depends(get_state)) -> AliasDetailOut:
    """Current checkpoint of an alias, its earlier ones (rollback targets) and the recipes that use it."""
    insp = _insp(state)

    def load() -> AliasDetailOut:
        reg = insp.registry
        d = reg.alias_detail(alias)
        files = {e.sha256: e.file for e in reg.entries()}
        used = []
        for i in insp.library.infos():
            if not i.valid:
                continue
            try:
                if any(m.alias == alias for m in insp.library.recipe(i.id).models.values()):
                    used.append(i.id)
            except Exception:  # an invalid recipe is reported on its own page
                continue
        d["file"] = files.get(d["sha256"])
        d["history"] = [{**h, "file": files.get(h["sha256"])} for h in d["history"]]
        return AliasDetailOut.model_validate({**d, "used_by": used})

    return await _call(load)


@router.get("/api/parts/{recipe_id:path}/models", response_model=PartModelsOut)
async def part_models(recipe_id: str, state: AppState = Depends(get_state)) -> PartModelsOut:
    """The recipe's models and every class id / name it uses, checked against the checkpoints."""
    insp = _insp(state)

    def load() -> PartModelsOut:
        reports, checks = part_model_report(insp.registry, insp.compiled(recipe_id), with_off=True)
        return PartModelsOut.model_validate(
            {
                "recipe_id": recipe_id,
                "models": [vars(r) for r in reports],
                "classes": [c.to_json() for c in checks],
            }
        )

    return await _call(load)


def _regions(state: AppState, recipe_id: str) -> PartRegionsOut:
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]
    pf = insp.library.files().get(file_id)
    if pf is None:
        raise KeyError(f"part '{file_id}' not found")
    if recipe_id not in pf.recipe_ids():
        raise KeyError(f"recipe '{recipe_id}' not found")
    variant = variant_key(recipe_id) or None
    base = pf.resolve(variant)
    local = load_regions(insp.paths, station, file_id).regions
    mine = local.get(variant_key(recipe_id), {})
    daily = base.kind == "daily_check"
    steps = [
        {
            **s,
            "recipe_rect": s["rect"],
            "rect": mine.get(s["step"], s["rect"]),
            "local": s["step"] in mine,
            "applies_to": [variant or ""]
            if daily
            else where_written(pf, variant, ("steps", s["step"], "roi", "rect")),
        }
        for s in rect_steps(base)
    ]
    siblings = []
    for rid in pf.recipe_ids():
        if rid == recipe_id:
            continue
        theirs = local.get(variant_key(rid), {})
        rects = {
            s["step"]: theirs.get(s["step"], s["rect"])
            for s in rect_steps(pf.resolve(variant_key(rid) or None))
        }
        siblings.append({"recipe_id": rid, "rects": rects})
    path = regions_path(insp.paths, station, file_id)
    from aikensa.engine.part_settings import part_image_size

    # the part image as cut on this PC (a 日常点検 crop is this PC's own): the size the windows are drawn
    # on, and the size a save / test checks them against
    here = insp.recipe(recipe_id)
    return PartRegionsOut.model_validate(
        {
            "recipe_id": recipe_id,
            "image_size": part_image_size(here),
            "steps": steps,
            "windows": [
                {
                    **w,
                    "applies_to": [variant or ""]
                    if daily
                    else where_written(pf, variant, ("steps", w["step"], "roi")),
                }
                for w in window_steps(insp.recipe(recipe_id))
            ],
            "siblings": siblings,
            "file": str(path) if path.is_file() else None,
            "storage": "pc" if daily else "part_file",
            "part_file": _part_file_rel(insp, file_id),
        }
    )


@router.get("/api/parts/{recipe_id:path}/regions", response_model=PartRegionsOut)
async def part_regions(recipe_id: str, state: AppState = Depends(get_state)) -> PartRegionsOut:
    """Crop rectangles of a recipe (e.g. the 型部 crop): part file value and this station's setting."""
    return await _call(lambda: _regions(state, recipe_id))


@router.put("/api/parts/{recipe_id:path}/regions/{step_id}", response_model=PartRegionsOut)
async def set_part_region(
    recipe_id: str, step_id: str, body: RegionIn, state: AppState = Depends(get_state)
) -> PartRegionsOut:
    """Set (or reset with rect = null) one crop rectangle for this station; the old file goes to history."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id, variant = recipe_id.partition("/")[0], variant_key(recipe_id)

    def work() -> PartRegionsOut:
        base = insp.recipe(recipe_id)  # this PC's crop: a window must fit the part image cut here
        data = load_regions(insp.paths, station, file_id)
        regions = {v: dict(r) for v, r in data.regions.items()}
        mine = regions.setdefault(variant, {})
        if body.rect is None:
            if step_id not in {s["step"] for s in rect_steps(base)}:
                raise KeyError(f"step '{step_id}' has no rectangle crop in {recipe_id}")
            mine.pop(step_id, None)
        else:
            check_rect(base, step_id, body.rect)
            if base.kind == "daily_check":  # each position's window is this PC's
                mine[step_id] = body.rect
            else:  # a part: into the part file; this PC's leftover value goes
                pf, v = _part_file(state, recipe_id)
                path = ("steps", step_id, "roi", "rect")
                set_values(pf, v, {path: list(body.rect)}, insp.library.reasons, insp.paths)
                mine.pop(step_id, None)
        if not mine:
            regions.pop(variant, None)
        if regions != data.regions:
            save_regions(insp.paths, station, file_id, data.model_copy(update={"regions": regions}))
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _regions(state, recipe_id)

    return await _call(work)


@router.put("/api/parts/{recipe_id:path}/regions/{step_id}/shape", response_model=PartRegionsOut)
async def set_window_shape(
    recipe_id: str, step_id: str, body: WindowShapeIn, state: AppState = Depends(get_state)
) -> PartRegionsOut:
    """Which part of the part image a step looks at: the whole image, a left / right strip, a rectangle, or
    the crop around each detection (size / margin). Saved in the part file (backup + undo); padding kept."""
    insp = _insp(state)

    def work() -> PartRegionsOut:
        base = insp.recipe(recipe_id)  # this PC's part image: a window must fit it
        if base.kind == "daily_check":
            raise ValueError("the 日常点検 gauge windows are set as rectangles on this PC")
        values = window_shape_values(
            base, step_id, body.kind, strip=body.strip, px=body.px, rect=body.rect, expand=body.expand
        )
        pf, v = _part_file(state, recipe_id)
        set_values(pf, v, values, insp.library.reasons, insp.paths)
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _regions(state, recipe_id)

    return await _call(work)


@router.put("/api/parts/{recipe_id:path}/regions/{step_id}/padding", response_model=PartRegionsOut)
async def set_region_padding(
    recipe_id: str, step_id: str, body: RegionPadIn, state: AppState = Depends(get_state)
) -> PartRegionsOut:
    """Padding of one window: a border of ``pad`` px (colour ``pad_value``) around the window before the
    model sees it (legacy segmentation strips: 512 px white). Saved in the part file (backup + undo)."""
    insp = _insp(state)

    def work() -> PartRegionsOut:
        base = insp.recipe(recipe_id)
        if base.kind == "daily_check":
            raise ValueError("the 日常点検 gauge windows have no padding setting")
        step = next((s for s in base.pipeline if s.id == step_id), None)
        if step is None or "rect" not in window_shapes(step.step):  # whole image too: padded
            raise KeyError(f"step '{step_id}' has no window in {recipe_id}")
        pf, v = _part_file(state, recipe_id)
        values: dict[tuple[str, ...], Any] = {
            ("steps", step_id, "roi", "pad"): body.pad or None,  # 0 / 255 are the defaults: no key
            ("steps", step_id, "roi", "pad_value"): None if body.pad_value == 255 else body.pad_value,
        }
        set_values(pf, v, values, insp.library.reasons, insp.paths)
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _regions(state, recipe_id)

    return await _call(work)


def _operator(state: AppState, recipe_id: str) -> PartOperatorOut:
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]
    base = insp.recipe(recipe_id, local=False)
    eff = insp.recipe(recipe_id)
    local = load_regions(insp.paths, station, file_id).operator
    out: dict[str, object] = {"recipe_id": recipe_id}
    for kind in ("bundle", "pack"):
        b, e = getattr(base.operator, kind), getattr(eff.operator, kind)
        out[kind] = {
            "every": prompt_every(e),
            "reset_count": bool(e and e.reset_count),
            "recipe_every": prompt_every(b),
            "recipe_reset_count": bool(b and b.reset_count),
            "local": kind in local,
        }
    pc = float(state.runtime.display_settings()["result_hold_s"])
    mine = load_regions(insp.paths, station, file_id).result_hold_s
    out["result_hold"] = {
        "seconds": eff.operator.result_hold_s if eff.operator.result_hold_s is not None else pc,
        "recipe_seconds": base.operator.result_hold_s,
        "pc_seconds": pc,
        "local": mine is not None,
    }
    if eff.kind == "part":
        out["timer"] = (eff.operator.timer or PartTimerConfig()).model_dump()
    path = regions_path(insp.paths, station, file_id)
    out["file"] = str(path) if path.is_file() else None
    out["part_file"] = _part_file_rel(insp, file_id)
    out["backups"] = len(part_backups(insp.paths, file_id))
    return PartOperatorOut.model_validate(out)


def _part_source_image(state: AppState, recipe: Any, recipe_id: str, sample: str | None) -> np.ndarray:
    """The part image cut from a saved merged canvas (``sample``) or from the live cameras."""
    calib = state.runtime.calibration
    profile = recipe.image.calibration_profile
    if sample:
        canvas = calib.merged_sample(profile, sample)
    else:
        canvas, missing = calib.merge(profile, 1.0, fresh=True, part=recipe_id)
        if missing:
            raise CalibrationError(f"no frame from {missing}")
    return make_part_image(canvas, recipe.image)


def _with_padding(recipe: Any, step_id: str, pad: int | None, pad_value: int | None) -> Any:
    """The recipe with another padding on one window (a test, not saved)."""
    steps = []
    for s in recipe.pipeline:
        roi = s.params.get("roi")
        if s.id == step_id and (isinstance(roi, dict) or "rect" in window_shapes(s.step)):
            new = dict(roi or {})  # a whole-image window gets an roi with only its padding
            if pad is not None:
                new["pad"] = pad
            if pad_value is not None:
                new["pad_value"] = pad_value
            steps.append(type(s).model_validate({**s.model_dump(), "roi": new}))
        else:
            steps.append(s)
    return recipe.model_copy(update={"pipeline": steps})


# what the window test also shows: every instance the model finds down to this confidence
_CANDIDATE_CONF = 0.05


def _candidates(insp: Any, recipe: Any, step: Any, window: np.ndarray) -> list[dict[str, Any]] | None:
    """Keypoint / segmentation windows: every instance the model finds in the (padded) window, also those
    under the step's confidence (``below``), so a test that finds "nothing" shows why. None = not such a
    step, or its model is not usable here (the step's own error is shown)."""
    if step.step not in ("keypoint_point", "segment_presence"):
        return None
    sp = step.params
    name = sp.get("model")
    try:
        handle = insp.registry.handle(name, recipe.models[name])
        backend = insp.backend
    except Exception:  # not linked / no ML stack: the trial reports it
        return None
    conf = float(sp.get("conf", 0.5))
    low = min(_CANDIDATE_CONF, conf)
    out: list[dict[str, Any]] = []
    if step.step == "keypoint_point":
        k = int(sp.get("keypoint", 0))
        found = backend.pose(handle, window, conf=low, iou=sp.get("iou"), imgsz=sp.get("imgsz"))
        for inst in found:
            b = inst.box
            point = None
            if inst.keypoints.shape[0] > k:
                point = (float(inst.keypoints[k][0]), float(inst.keypoints[k][1]))
            box = (b.x1, b.y1, b.x2, b.y2)
            out.append({"name": b.name or name, "conf": b.conf, "box": box, "point": point, "label": None,
                        "below": b.conf < conf})  # fmt: skip
    else:
        for m in backend.segment_masks(
            handle, window, conf=low, imgsz=sp.get("imgsz"), retina_masks=bool(sp.get("retina_masks"))
        ):
            poly = [(float(x), float(y)) for x, y in m.polygon]
            if len(poly) < 3:
                continue
            xs, ys = [p[0] for p in poly], [p[1] for p in poly]
            out.append({"name": name, "conf": m.conf, "box": (min(xs), min(ys), max(xs), max(ys)),
                        "polygon": poly, "label": None, "below": m.conf < conf})  # fmt: skip
    return out


_DRAW_COLORS = [(0, 200, 255), (80, 220, 80), (255, 140, 60), (220, 80, 220), (60, 60, 255), (255, 255, 0)]


@router.post("/api/parts/{recipe_id:path}/regions/{step_id}/test", response_model=RegionTestOut)
async def test_region(
    recipe_id: str,
    step_id: str,
    body: RegionTestIn,
    state: AppState = Depends(get_state),
    sample: str | None = Query(None, description="Cut from this saved merged canvas instead of the cameras"),
) -> RegionTestOut:
    """切り出しツール: run the recipe up to one step (with a window being tried, not saved) and return the
    window with what the step found. Nothing is stored or signalled."""
    from aikensa.engine.regions import Region, cut

    insp = _insp(state)

    def work() -> RegionTestOut:
        recipe = insp.recipe(recipe_id)
        if body.shape is not None:
            sh = body.shape
            recipe = with_window_shape(
                recipe, step_id, sh.kind, strip=sh.strip, px=sh.px, rect=sh.rect, expand=sh.expand
            )
        elif body.rect is not None:
            check_rect(recipe, step_id, body.rect)
            recipe = apply_regions(recipe, {step_id: body.rect})
        if body.pad is not None or body.pad_value is not None:
            recipe = _with_padding(recipe, step_id, body.pad, body.pad_value)
        step = next((s for s in recipe.pipeline if s.id == step_id), None)
        if step is None:
            raise KeyError(f"step '{step_id}' is not in {recipe_id}")
        img = _part_source_image(state, recipe, recipe_id, sample)
        _, res = insp.trial(recipe, img, until=step_id)
        roi = step.params.get("roi")
        win = cut(img, Region.model_validate(roi) if isinstance(roi, dict) else None)
        x0, y0 = round(win.dx), round(win.dy)
        crop = np.ascontiguousarray(win.image).copy()
        out = res.outputs.get(step_id)
        dets: list[dict[str, Any]] = []
        items = getattr(out, "items", None)
        if items is not None:  # Detections / Classified
            for it in items:
                d = getattr(it, "detection", it)
                label = getattr(it, "label", None)
                dets.append(
                    {"name": d.name, "conf": getattr(it, "conf", None) if label is not None else d.conf,
                     "box": (d.x1 - x0, d.y1 - y0, d.x2 - x0, d.y2 - y0), "label": label}
                )  # fmt: skip
        pt = getattr(out, "point", None)
        if pt is not None:
            dets.append({"name": step.params.get("model") or step_id, "conf": pt.conf,
                         "point": (pt.x - x0, pt.y - y0)})  # fmt: skip
        cands = _candidates(insp, recipe, step, win.image)
        if cands is not None:  # every instance the model finds, also under the step's confidence
            dets = cands
        # draw: boxes / points with class name and confidence (line width follows the window size)
        lw = max(1, round(max(crop.shape[:2]) / 400))
        names = sorted({d["name"] for d in dets})
        for d in dets:
            col = _DRAW_COLORS[names.index(d["name"]) % len(_DRAW_COLORS)]
            text = f"{d.get('label') or d['name']} {d['conf']:.2f}" if d["conf"] is not None else d["name"]
            if d.get("below"):
                col = (150, 150, 150)
                text += f" < {step.params.get('conf')}"
            if d.get("polygon"):
                pts = np.array([[round(x), round(y)] for x, y in d["polygon"]], np.int32)
                cv2.polylines(crop, [pts], True, col, lw)
                anchor_pt = (int(pts[:, 0].min()), max(12 * lw, int(pts[:, 1].min()) - 4))
            elif d.get("point"):
                px, py = (round(v) for v in d["point"])
                cv2.drawMarker(crop, (px, py), col, cv2.MARKER_CROSS, 24 * lw, 2 * lw)
                anchor_pt = (px + 6 * lw, max(12 * lw, py - 6 * lw))
                if d.get("box"):
                    bx1, by1, bx2, by2 = (round(v) for v in d["box"])
                    cv2.rectangle(crop, (bx1, by1), (bx2, by2), col, max(1, lw // 2))
            elif d.get("box"):
                bx1, by1, bx2, by2 = (round(v) for v in d["box"])
                cv2.rectangle(crop, (bx1, by1), (bx2, by2), col, lw)
                anchor_pt = (bx1, max(12 * lw, by1 - 4))
            cv2.putText(crop, text, anchor_pt, cv2.FONT_HERSHEY_SIMPLEX, 0.45 * lw, (0, 0, 0), 3 * lw)
            cv2.putText(crop, text, anchor_pt, cv2.FONT_HERSHEY_SIMPLEX, 0.45 * lw, col, lw)
        if crop.shape[1] > 2400:
            f = 2400 / crop.shape[1]
            crop = cv2.resize(crop, (2400, max(1, round(crop.shape[0] * f))), interpolation=cv2.INTER_AREA)
        err = next((f"{e.id}: {e.error}" for e in res.trace if e.error), None)
        h, w = win.image.shape[:2]
        p = int(roi.get("pad") or 0) if isinstance(roi, dict) else 0
        return RegionTestOut.model_validate(
            {
                "step": step_id,
                "step_type": step.step,
                "region": (x0 + p, y0 + p, w - 2 * p, h - 2 * p),
                "image_size": (img.shape[1], img.shape[0]),
                "model_size": (w, h),
                "detections": dets,
                "error": err,
                "ms": res.duration_ms,
                "image_jpeg_b64": base64.b64encode(encode_jpeg(crop, 88)).decode("ascii"),
            }
        )

    return await _call(work)


@router.get("/api/parts/{recipe_id:path}/operator", response_model=PartOperatorOut)
async def part_operator(recipe_id: str, state: AppState = Depends(get_state)) -> PartOperatorOut:
    """拘束 / 梱包 prompt intervals of a part: part file value and this station's setting."""
    return await _call(lambda: _operator(state, recipe_id))


@router.put("/api/parts/{recipe_id:path}/result-hold", response_model=PartOperatorOut)
async def set_part_result_hold(
    recipe_id: str, body: ResultHoldIn, state: AppState = Depends(get_state)
) -> PartOperatorOut:
    """検査 page result time of the part, **saved in the part file** (every station): seconds the result stays
    on screen before the live view comes back, 0 = until switched. ``pc_default`` removes it from the part
    file (each PC's default applies). Either drops this PC's old value; null alone only drops it."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]

    def work() -> PartOperatorOut:
        insp.recipe(recipe_id, local=False)  # KeyError for an unknown part
        path = ("operator", "result_hold_s")
        if body.seconds is not None or body.pc_default:
            pf, variant = _part_file(state, recipe_id)
            value = None if body.pc_default else round(float(body.seconds or 0), 1)
            set_values(pf, variant, {path: value}, insp.library.reasons, insp.paths)
        data = load_regions(insp.paths, station, file_id)
        if data.result_hold_s is not None:
            save_regions(insp.paths, station, file_id, data.model_copy(update={"result_hold_s": None}))
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _operator(state, recipe_id)

    return await _call(work)


@router.put("/api/parts/{recipe_id:path}/timer", response_model=PartOperatorOut)
async def set_part_timer(
    recipe_id: str, body: PartTimerSettings, state: AppState = Depends(get_state)
) -> PartOperatorOut:
    """Timer per part on the 検査 page, **saved in the part file** (every station). Off keeps the seconds. The
    part selected on 検査 starts again with a full timer."""
    insp = _insp(state)

    def work() -> PartOperatorOut:
        base = insp.recipe(recipe_id, local=False)  # KeyError for an unknown part
        if base.kind != "part":
            raise HTTPException(422, f"{recipe_id}: a daily-check gauge has no timer")
        seconds = round(body.seconds, 1)
        default = PartTimerConfig()
        if base.operator.timer is not None or (body.enabled, seconds) != (default.enabled, default.seconds):
            pf, variant = _part_file(state, recipe_id)
            values = {
                ("operator", "timer", "enabled"): body.enabled,
                ("operator", "timer", "seconds"): seconds,
            }
            set_values(pf, variant, values, insp.library.reasons, insp.paths)
            log.info("part file %s: timer %s, %s s from %s", pf.path, body.enabled, seconds, recipe_id)
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _operator(state, recipe_id)

    return await _call(work)


@router.put("/api/parts/{recipe_id:path}/operator", response_model=PartOperatorOut)
async def set_part_operator(
    recipe_id: str, body: PartOperatorIn, state: AppState = Depends(get_state)
) -> PartOperatorOut:
    """拘束 or 梱包 interval of the part, **saved in the part file** (every station; text and sound stay):
    ``every`` 0 = no prompt. Drops this PC's old value of that prompt; null only drops it."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]

    def work() -> PartOperatorOut:
        base = insp.recipe(recipe_id, local=False)  # KeyError for an unknown part
        if body.every is not None:
            _prompt_to_file(state, recipe_id, base, body.kind, body.every, body.reset_count)
        data = load_regions(insp.paths, station, file_id)
        if body.kind in data.operator:
            ops = {k: v for k, v in data.operator.items() if k != body.kind}
            save_regions(insp.paths, station, file_id, data.model_copy(update={"operator": ops}))
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _operator(state, recipe_id)

    return await _call(work)


def _pitch(state: AppState, recipe_id: str) -> PartPitchOut:
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]
    base = compile_recipe(insp.recipe(recipe_id, local=False), insp.library.reasons)
    fs = pitch_spec(base)
    if fs is None:
        return PartPitchOut(recipe_id=recipe_id)
    main = main_check(base)
    has_display = main is not None and getattr(main.params, "display_tol", None) is not None
    file_display = fs["tol"] if has_display else None
    file_display_m = (
        fs["tol_minus"] if has_display or getattr(main.params, "display_tol_minus", None) else None
    )
    ov = load_regions(insp.paths, station, file_id).pitch.get(variant_key(recipe_id), {}).get(fs["step"])
    path = regions_path(insp.paths, station, file_id)
    pf, variant = _part_file(state, recipe_id)
    tol_at = _tol_locations(pf.resolve(variant), fs["step"])["tol"] or ("steps", fs["step"], "tol")
    applies = (
        _local_pitch_keys(state, pf, fs["step"], len(fs["spec"]))
        if pf.builtin
        else where_written(pf, variant, tol_at)
    )
    return PartPitchOut.model_validate(
        {
            "recipe_id": recipe_id,
            "table": pitch_spec(insp.compiled(recipe_id)),
            "file_judge_tol": fs["judge_tol"],
            "file_judge_tol_minus": fs["judge_tol_minus"],
            "file_display_tol": file_display,
            "file_display_tol_minus": file_display_m,
            "local_judge_tol": bool(ov and (ov.tol is not None or ov.tol_minus is not None)),
            "local_display_tol": bool(
                ov and (ov.display_tol is not None or ov.display_tol_minus is not None)
            ),
            "file": str(path) if path.is_file() else None,
            "part_file": _part_file_rel(insp, file_id),
            "nominal_backups": 0 if pf.builtin else len(part_backups(insp.paths, file_id)),
            "applies_to": applies,
            "builtin": pf.builtin,
        }
    )


_TOL_PAIRS = (("tol", "tol_minus"), ("display_tol", "display_tol_minus"))


def _tol_locations(rec: Any, sid: str) -> dict[str, tuple[str, ...] | None]:
    """Where each tolerance of a tolerance check is in the part file: a named spec list (``tol: tolerance`` ->
    ``("spec", "tolerance")``), a list in the step itself, or None (not set)."""
    out: dict[str, tuple[str, ...] | None] = {}
    for f in (f for pair in _TOL_PAIRS for f in pair):
        v = get_value(rec, ("steps", sid, f))
        out[f] = ("spec", v) if isinstance(v, str) else (("steps", sid, f) if v is not None else None)
    return out


def _local_pitch_keys(state: AppState, pf: PartFile, sid: str, n: int) -> list[str]:
    """Variants (keys of this PC's settings) whose pitch check is ``sid`` with ``n`` columns."""
    insp = _insp(state)
    keys = []
    for rid in pf.recipe_ids():
        try:
            fs = pitch_spec(compile_recipe(insp.recipe(rid, local=False), insp.library.reasons))
        except Exception:  # an invalid variant is reported on its own page
            continue
        if fs is not None and fs["step"] == sid and len(fs["spec"]) == n:
            keys.append(variant_key(rid))
    return keys


def _pitch_to_local(
    state: AppState, recipe_id: str, want: dict[str, list[float] | None], variant_only: bool
) -> None:
    """A part that comes with the program (日常点検 gauge): its file is never edited, so its tolerances are
    this PC's (``data/settings/<station>/parts/<file>.yaml``, ``pitch``; アセット管理 sends them with its
    crop). Written for every variant with the same pitch columns, or with ``variant_only`` for this one. A
    + side sent as None goes back to the program's value; a - side None = symmetric."""
    insp = _insp(state)
    station = state.runtime.config.id
    pf, _ = _part_file(state, recipe_id)
    fs = pitch_spec(compile_recipe(insp.recipe(recipe_id, local=False), insp.library.reasons))
    if fs is None:
        raise HTTPException(409, f"{recipe_id} has no pitch check (tolerance_check step)")
    sid, n = fs["step"], len(fs["spec"])
    keys = [variant_key(recipe_id)] if variant_only else _local_pitch_keys(state, pf, sid, n)
    upd: dict[str, list[float] | None] = {}
    for plus, minus in _TOL_PAIRS:
        if plus not in want and minus not in want:
            continue
        pv, mv = want.get(plus), want.get(minus)
        if pv is None and mv is not None:
            raise HTTPException(422, f"send {plus} together with {minus}")
        for f, v in ((plus, pv), (minus, mv)):
            if v is not None:
                check_tolerances(v, n, f)
            upd[f] = None if v is None else [float(x) for x in v]
    if not upd:
        return
    data = load_regions(insp.paths, station, pf.file_id)
    pitch = {k: dict(v) for k, v in data.pitch.items()}
    for key in keys:
        new = (pitch.get(key, {}).get(sid) or PitchOverride()).model_copy(update=upd)
        steps = pitch.setdefault(key, {})
        if new.empty():
            steps.pop(sid, None)
        else:
            steps[sid] = new
        if not steps:
            pitch.pop(key)
    save_regions(insp.paths, station, pf.file_id, data.model_copy(update={"pitch": pitch}))
    log.info("%s: this PC's tolerances %s saved for %s", pf.file_id, sorted(upd), keys)


def _pitch_to_file(
    state: AppState, recipe_id: str, want: dict[str, list[float] | None], variant_only: bool
) -> None:
    """Write tolerances of the part's pitch check into the part file. ``want``: ``tol`` / ``display_tol`` =
    the + side; ``tol_minus`` / ``display_tol_minus`` = the - side when it differs (None = symmetric). A value
    goes where the file has it (a named spec list is changed in place); a new - side / shown tolerance goes
    into the step. Written for every variant that shares this variant's judging tolerance, else (or with
    ``variant_only``) for this variant only."""
    insp = _insp(state)
    pf, variant = _part_file(state, recipe_id)
    rec = pf.resolve(variant)
    fs = pitch_spec(compile_recipe(rec, insp.library.reasons))
    if fs is None:
        raise HTTPException(409, f"{recipe_id} has no pitch check (tolerance_check step)")
    sid, n = fs["step"], len(fs["spec"])
    loc = _tol_locations(rec, sid)
    values: dict[tuple[str, ...], Any] = {}

    def put(field: str, v: list[float]) -> None:
        check_tolerances(v, n, field)
        path = loc[field] or ("steps", sid, field)
        if path in values and values[path] != [float(x) for x in v]:
            path = ("steps", sid, field)  # one spec list named by two fields, now with different values
        values[path] = [float(x) for x in v]

    for plus, minus in _TOL_PAIRS:
        pv = want.get(plus)
        if pv is None:
            if want.get(minus) is not None:
                raise HTTPException(422, f"send {plus} together with {minus}")
            continue
        put(plus, pv)
        mv = want.get(minus)
        if mv is not None:
            put(minus, mv)
        elif loc[minus] is not None:
            put(minus, pv)  # symmetric: the - side the file has follows the + side
    if not values:
        return
    only = bool(variant_only) and variant is not None
    if variant is not None and not only:
        shared = set(where_written(pf, variant, loc["tol"] or ("steps", sid, "tol")))
        same_count = all(
            len((pitch_spec(compile_recipe(pf.resolve(v), insp.library.reasons)) or {}).get("spec", [])) == n
            for v in shared
            if v
        )
        only = not same_count or any(set(where_written(pf, variant, p)) != shared for p in values)
    set_values(pf, variant, values, insp.library.reasons, insp.paths, variant_only=only)
    changed = sorted(".".join(k) for k in values)
    log.info("part file %s: tolerances %s set from %s", pf.path, changed, recipe_id)


def _prompt_to_file(
    state: AppState, recipe_id: str, base: Any, kind: str, every: int, reset_count: bool | None
) -> None:
    """拘束 / 梱包 interval into the part file (0 = off; a missing prompt that stays off is not added)."""
    insp = _insp(state)
    cur = getattr(base.operator, kind)
    values: dict[tuple[str, ...], Any] = {}
    if cur is not None or every > 0:
        values[("operator", kind, "every")] = int(every)
        if reset_count is not None and (cur is not None or reset_count):
            values[("operator", kind, "reset_count")] = bool(reset_count)
    if values:
        pf, variant = _part_file(state, recipe_id)
        set_values(pf, variant, values, insp.library.reasons, insp.paths)
        log.info("part file %s: %s every %s from %s", pf.path, kind, every, recipe_id)


def _part_file_rel(insp: Inspector, file_id: str) -> str | None:
    pf = insp.library.files().get(file_id)
    if pf is None or pf.path is None:
        return None
    try:
        return pf.path.relative_to(insp.paths.home).as_posix()
    except ValueError:
        return str(pf.path)


@router.put("/api/parts/{recipe_id:path}/nominal", response_model=PartPitchOut)
async def set_part_nominal(
    recipe_id: str, body: PartNominalIn, state: AppState = Depends(get_state)
) -> PartPitchOut:
    """Change the nominal values of one variant **in the part file** (every station that uses this file).
    Only that list changes in the file; the previous file is kept for undo (data/parts/<file>/history/)."""
    insp = _insp(state)

    def work() -> PartPitchOut:
        pf, variant = _part_file(state, recipe_id)
        try:
            set_nominal(pf, variant, list(body.spec), insp.library.reasons, insp.paths)
        except PartEditError as exc:
            raise HTTPException(422, str(exc)) from None
        log.info("nominal values of %s set to %s in %s", recipe_id, body.spec, pf.path)
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _pitch(state, recipe_id)

    return await _call(work)


def _inference(state: AppState, recipe_id: str) -> InferenceSettingsOut:
    insp = _insp(state)
    pf, variant = _part_file(state, recipe_id)
    c = insp.compiled(recipe_id)
    mine = load_regions(insp.paths, state.runtime.config.id, pf.file_id).steps if pf.builtin else {}
    program_recipe = pf.resolve(variant) if pf.builtin else None
    reports, _ = part_model_report(insp.registry, c)
    by_name = {r.name: r for r in reports}
    raw_variants = pf.raw.get("variants") or {}
    steps = []
    for s in inference_steps(c):
        rep = by_name.get(s["model"])
        trained = (rep.info or {}).get("imgsz") if rep else None
        if isinstance(trained, list):
            trained = max(trained) if trained else None
        own = [k for k in (s["conf_key"], s["size_key"], *s["expand_keys"]) if k]

        def overrides(v: str, sid: str = s["step"], keys: list[str] = own) -> bool:
            p = ((raw_variants.get(v) or {}).get("steps") or {}).get(sid) or {}
            return any(k in p for k in keys)

        scope = "variant" if variant is not None and overrides(variant) else "all"
        if pf.builtin:
            scope = "all"  # this PC's values apply to every position
        steps.append(
            InferenceStepOut(
                **s,
                alias=rep.alias if rep else None,
                model_status=rep.status if rep else "not_registered",  # type: ignore[arg-type]
                trained_imgsz=int(trained) if isinstance(trained, (int, float)) else None,
                scope=scope,  # type: ignore[arg-type]
                variants=[] if scope == "variant" else [v for v in pf.variants if not overrides(v)],
                local_keys=[k for k in own if k in (mine.get(s["step"]) or {})],
                program=step_values(program_recipe, s["step"]) if program_recipe else {},
            )
        )
    return InferenceSettingsOut(
        recipe_id=recipe_id,
        part_file=_part_file_rel(insp, pf.file_id),
        steps=steps,
        backups=0 if pf.builtin else len(part_backups(insp.paths, pf.file_id)),
        builtin=pf.builtin,
    )


def _save_local_values(state: AppState, pf: PartFile, step_id: str, vals: dict[str, Any] | None) -> None:
    """A built-in part: this PC's values of a step (None = back to the program's). A value equal to the
    program's is not kept, so a later program update of it applies here too."""
    insp = _insp(state)
    station = state.runtime.config.id
    data = load_regions(insp.paths, station, pf.file_id)
    steps = {k: dict(v) for k, v in data.steps.items()}
    if vals is None:
        steps.pop(step_id, None)
    else:
        program = step_values(pf.resolve(pf.variants[0] if pf.variants else None), step_id)
        mine = steps.setdefault(step_id, {})
        for k, v in vals.items():
            if program.get(k) == v:
                mine.pop(k, None)
            else:
                mine[k] = v
        if not mine:
            steps.pop(step_id)
    save_regions(insp.paths, station, pf.file_id, data.model_copy(update={"steps": steps}))


@router.get("/api/parts/{recipe_id:path}/inference", response_model=InferenceSettingsOut)
async def get_part_inference(recipe_id: str, state: AppState = Depends(get_state)) -> InferenceSettingsOut:
    """The AI steps of a part with their model input size and confidence threshold (part file values)."""
    return await _call(lambda: _inference(state, recipe_id))


@router.put("/api/parts/{recipe_id:path}/inference/{step_id}", response_model=InferenceSettingsOut)
async def set_part_inference(
    recipe_id: str, step_id: str, body: InferenceStepIn, state: AppState = Depends(get_state)
) -> InferenceSettingsOut:
    """Write a step's confidence / image size / box expansion (sam_refine) **into the part file** (every
    station that uses it). Only those values change in the file; the previous file is kept for undo
    (``POST …/nominal/undo``)."""
    insp = _insp(state)

    def work() -> InferenceSettingsOut:
        pf, variant = _part_file(state, recipe_id)
        step = next((s for s in pf.resolve(variant).pipeline if s.id == step_id), None)
        if step is None:
            raise KeyError(f"step '{step_id}' not found")
        if not has_values(step.step):
            raise HTTPException(422, f"step '{step_id}' runs no model")
        try:
            vals = check_values(step.step, body.values)
            if pf.builtin:
                if "note" in body.model_fields_set:
                    raise PartEditError(f"{pf.file_id} comes with the program: notes are written there")
                if vals:
                    _save_local_values(state, pf, step_id, vals)
            elif vals:
                set_step_values(pf, variant, step_id, vals, insp.library.reasons, insp.paths)
            if "note" in body.model_fields_set:
                note = " ".join((body.note or "").split()) or None  # one line, no blank note
                pf, variant = _part_file(state, recipe_id)
                set_values(pf, variant, {("steps", step_id, "note"): note}, insp.library.reasons, insp.paths)
        except (PartEditError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from None
        log.info("inference values of %s step %s set to %s in %s", recipe_id, step_id, vals, pf.path)
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _inference(state, recipe_id)

    return await _call(work)


@router.delete("/api/parts/{recipe_id:path}/inference/{step_id}/local", response_model=InferenceSettingsOut)
async def reset_part_inference(
    recipe_id: str, step_id: str, state: AppState = Depends(get_state)
) -> InferenceSettingsOut:
    """A part that comes with the program: drop this PC's values of a step (the program's apply again)."""

    def work() -> InferenceSettingsOut:
        pf, _ = _part_file(state, recipe_id)
        if not pf.builtin:
            raise HTTPException(422, f"{pf.file_id}: its values are in its part file (use undo)")
        _save_local_values(state, pf, step_id, None)
        log.info("inference values of %s step %s: back to the program's", recipe_id, step_id)
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _inference(state, recipe_id)

    return await _call(work)


@router.post("/api/parts/{recipe_id:path}/nominal/undo", response_model=PartPitchOut)
async def undo_part_nominal(recipe_id: str, state: AppState = Depends(get_state)) -> PartPitchOut:
    """Put the previous version of the part file back (its last change, whichever variant it was). The answer
    is the pitch table of ``recipe_id``, or of the file's first part when the undo took that variant away (a
    rename / an added variant undone)."""

    def work() -> PartPitchOut:
        pf, _ = _part_file(state, recipe_id)
        try:
            undo_file(state, pf)
        except PartEditError as exc:
            raise HTTPException(409, str(exc)) from None
        now = _insp(state).library.files().get(pf.file_id)
        ids = ([f"{pf.file_id}/{v}" for v in now.variants] or [pf.file_id]) if now else [recipe_id]
        return _pitch(state, recipe_id if recipe_id in ids else ids[0])

    return await _call(work)


@router.get("/api/parts/{recipe_id:path}/pitch", response_model=PartPitchOut)
async def part_pitch(recipe_id: str, state: AppState = Depends(get_state)) -> PartPitchOut:
    """Pitch table of a part: nominal values, judging and displayed tolerance (part file and this station)."""
    return await _call(lambda: _pitch(state, recipe_id))


@router.put("/api/parts/{recipe_id:path}/pitch", response_model=PartPitchOut)
async def set_part_pitch(
    recipe_id: str, body: PartPitchIn, state: AppState = Depends(get_state)
) -> PartPitchOut:
    """Tolerances of one variant, **saved in the part file** (every station): ``tol`` decides OK / NG,
    ``display_tol`` is only shown to the operator (pitch table, kekka image). A field left out is kept. Drops
    this PC's old value of what was sent; ``tol`` / ``display_tol`` null only drops it."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]

    def work() -> PartPitchOut:
        fs = pitch_spec(compile_recipe(insp.recipe(recipe_id, local=False), insp.library.reasons))
        if fs is None:
            raise HTTPException(409, f"{recipe_id} has no pitch check (tolerance_check step)")
        sent = body.model_fields_set - {"variant_only"}
        want = {f: getattr(body, f) for f in sent}
        if _part_file(state, recipe_id)[0].builtin:  # its file comes with the program: this PC's values
            _pitch_to_local(state, recipe_id, want, bool(body.variant_only))
            state.runtime.bus.publish("production.settings", part=recipe_id)
            return _pitch(state, recipe_id)
        _pitch_to_file(state, recipe_id, want, bool(body.variant_only))
        data = load_regions(insp.paths, station, file_id)
        key, step = variant_key(recipe_id), fs["step"]
        cur = data.pitch.get(key, {}).get(step)
        if cur is not None:
            drop = {f: None for plus, minus in _TOL_PAIRS if {plus, minus} & sent for f in (plus, minus)}
            new = cur.model_copy(update=drop)
            pitch = {k: dict(v) for k, v in data.pitch.items()}
            if new.empty():
                pitch[key].pop(step, None)
            else:
                pitch[key][step] = new
            if not pitch[key]:
                pitch.pop(key)
            save_regions(insp.paths, station, file_id, data.model_copy(update={"pitch": pitch}))
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _pitch(state, recipe_id)

    return await _call(work)


# --------------------------------------------------------------------------------------------
# クリップ構成: the clip chain editor (docs/WORKFLOW_DESIGN.md §3.2, §5.4)
# --------------------------------------------------------------------------------------------
def _model_slot(insp: Inspector, rec: Any, name: str) -> ClipModelOut:
    """A model slot with its class names (None when the checkpoint is not available here)."""
    ref = rec.models[name]
    out: dict[str, Any] = {"name": name, "task": ref.task, "alias": ref.alias, "status": "ok"}
    try:
        handle = insp.registry.handle(name, ref)
        info = insp.registry.info(handle.sha256) if ref.alias else None
        if info is None:
            info = checkpoint_info(handle.path)
        out["classes"] = {int(k): str(v) for k, v in (info.get("names") or {}).items()}
        out["imgsz"] = info.get("imgsz")
        kpt = info.get("kpt_shape")
        if isinstance(kpt, list) and kpt:
            out["keypoints"] = int(kpt[0])
        out["sha256"] = handle.sha256
        if ref.alias:
            a = insp.registry.alias_detail(ref.alias)
            out.update(since=a.get("since"), note=a.get("note"), file=insp.registry.entry(handle.sha256).file)
        if info.get("task") != ref.task:
            out["status"] = "error"
    except (KeyError, FileNotFoundError):
        out["status"] = "not_registered"
    except Exception as exc:  # an unreadable checkpoint: report, never break the page
        log.warning("model %s of %s: %s", name, rec.id, exc)
        out["status"] = "error"
    return ClipModelOut.model_validate(out)


def _detector(insp: Inspector, rec: Any) -> ClipModelOut | None:
    ch = clip_chain.describe(rec)
    return _model_slot(insp, rec, ch.detector) if ch and ch.detector in rec.models else None


_COLUMN_KINDS = {"end": "end", "inner": "inner", "total": "total"}


def _chain_view(
    state: AppState, recipe_id: str, pf: PartFile, variant: str | None, scope: list[str | None] | None
) -> ClipChainOut:
    insp = _insp(state)
    rec = pf.resolve(variant)
    base: dict[str, Any] = {
        "recipe_id": recipe_id,
        "variants": pf.variants,
        "part_file": _part_file_rel(insp, pf.file_id),
        "backups": len(part_backups(insp.paths, pf.file_id)),
    }
    det = _detector(insp, rec)
    ch = clip_chain.describe(rec, det.classes if det else None)
    if ch is None:
        return ClipChainOut(
            **base, available=False, problem="this part has no pitch table over a clip chain (pitch_chain)"
        )
    cols = []
    tols = clip_chain._list_values(rec, ch).get("tol") or []
    for i, (a, b) in enumerate(ch.spans):
        k = clip_chain.col_key((a, b))
        kind = clip_chain._kind(k)
        cols.append(
            ClipColumnOut(
                key=k, label=ch.labels[i] if i < len(ch.labels) else f"P{i + 1}", a=a, b=b,
                kind=_COLUMN_KINDS.get(kind, "table" if kind.startswith("table") else "other"),  # type: ignore[arg-type]
                nominal=ch.nominal[i], tol=tols[i] if i < len(tols) else None,
            )
        )  # fmt: skip
    slots = {n: _model_slot(insp, rec, n) for n, m in rec.models.items() if m.task == "classify"}
    checks = []
    for r in ch.checks:
        slot = slots.get(r.model)
        names = list((slot.classes or {}).values()) if slot else []
        unmapped = [c for c in names if c not in r.classes]
        state = (
            "missing" if slot is None or slot.status == "not_registered"
            else "error" if slot.status != "ok"
            else "classes" if unmapped
            else "ok"
        )  # fmt: skip
        checks.append(
            ClipCheckOut(
                id=r.id, model=r.model, parent=r.parent, after=r.after, clips=r.clips, all_clips=r.all_clips,  # type: ignore[arg-type]
                which=r.which, class_filter=r.class_filter, classes=r.classes,
                min_confidence=r.min_confidence,
                below=r.below, crop_size=r.crop_size, enabled=r.enabled, note=r.note,
                reasons=list(dict.fromkeys(x for x, _ in r.rules)), model_state=state, unmapped=unmapped,  # type: ignore[arg-type]
            )
        )  # fmt: skip
    if scope is None:
        scope = clip_chain.scope_of(pf, variant, False)
    h = ch.height
    height = None
    if h is not None and h.model in rec.models:
        height = ClipHeightOut(
            id=h.id, model=_model_slot(insp, rec, h.model), pad=h.pad, reference=h.reference,  # type: ignore[arg-type]
            keypoint=h.keypoint, ref_keypoint=h.ref_keypoint, conf=h.conf, imgsz=h.imgsz, enabled=h.enabled,
        )  # fmt: skip
    ends = None
    if ch.ends is not None:
        e = ch.ends
        steps = {s.id: s for s in rec.pipeline}

        def slot_of(sid: str | None) -> ClipModelOut | None:
            m = steps[sid].params.get("model") if sid in steps else None
            return _model_slot(insp, rec, m) if m in rec.models else None

        ends = ClipEndsOut(
            method=e.method, keypoint=e.keypoint, edge=e.edge, mask_steps=e.mask_steps,  # type: ignore[arg-type]
            y_offset=e.y_offset, keypoint_model=slot_of(e.keypoint[0] if e.keypoint else None),
            mask_model=slot_of(e.mask_steps[0] if e.mask_steps else None),
        )  # fmt: skip
    return ClipChainOut(
        **base, available=True, clips=ch.clips, columns=cols, exclude=[i + 1 for i in ch.exclude],
        has_start=ch.has_start, has_end=ch.has_end, types=ch.types, type_by=ch.type_by,  # type: ignore[arg-type]
        keep=ch.keep, stale_classes=clip_chain.stale_classes(rec, ch, det.classes if det else None),
        detector=det, checks=checks, classifiers=list(slots.values()),
        applies_to=[v or "" for v in scope], height=height, total_of=ch.total_of, ends=ends,
        markings=ClipMarkingsOut.model_validate(asdict(ch.markings)) if ch.markings else None,
        marks=[_mark_item(insp, rec, m) for m in ch.marks], image_size=part_image_size(rec),
        marking_classes=_marking_classes(det, ch),
    )  # fmt: skip


def _marking_classes(det: ClipModelOut | None, ch: clip_chain.Chain) -> list[str]:
    """The detector's classes that the chain does not keep as clips (marking candidates)."""
    if det is None or not det.classes or ch.keep is None:
        return []
    keep = ch.keep
    return [
        n for n in det.classes.values() if not any(clip_chain._same_class(n, k, det.classes) for k in keep)
    ]


def _mark_item(insp: Inspector, rec: Any, m: clip_chain.MarkItem) -> ClipMarkItemOut:
    data = asdict(m)
    data["model"] = _model_slot(insp, rec, m.model) if m.model and m.model in rec.models else None
    return ClipMarkItemOut.model_validate(data)


def _ready_models(insp: Inspector, rec: Any) -> dict[str, list[str]]:
    """Classifier slots with a usable model on this PC -> its class names (for the draft's model rules)."""
    out = {}
    for n, m in rec.models.items():
        if m.task == "classify":
            s = _model_slot(insp, rec, n)
            if s.status == "ok" and s.classes is not None:
                out[n] = list(s.classes.values())
    return out


def _chain_draft(state: AppState, recipe_id: str, body: ClipChainEditIn) -> clip_chain.Draft:
    insp = _insp(state)
    pf, variant = _part_file(state, recipe_id)
    rec = pf.resolve(variant)
    det = _detector(insp, rec)
    d = clip_chain.start_draft(
        pf, variant, body.variant_only, det.classes if det else None, _ready_models(insp, rec)
    )
    clip_chain.apply_ops(d, body.ops)
    clip_chain.verify(d, insp.library.reasons)
    return d


@router.get("/api/parts/{recipe_id:path}/clip-chain", response_model=ClipChainOut)
async def part_clip_chain(recipe_id: str, state: AppState = Depends(get_state)) -> ClipChainOut:
    """クリップ構成: clips, their expected types, the pitch columns and the checks per clip (part file)."""

    def work() -> ClipChainOut:
        pf, variant = _part_file(state, recipe_id)
        return _chain_view(state, recipe_id, pf, variant, None)

    return await _call(work)


@router.post("/api/parts/{recipe_id:path}/clip-chain/preview", response_model=ClipChainPreviewOut)
async def preview_clip_chain(
    recipe_id: str, body: ClipChainEditIn, state: AppState = Depends(get_state)
) -> ClipChainPreviewOut:
    """The chain after the edits and the part-file lines they change. Nothing is saved."""

    def work() -> ClipChainPreviewOut:
        d = _chain_draft(state, recipe_id, body)
        return ClipChainPreviewOut(
            chain=_chain_view(state, recipe_id, d.pf, d.variant, d.scope),
            diff=d.diff(),
            flagged=sorted(d.flagged),
            switched_off=d.switched_off,
            touched=sorted(d.touched),
            applies_to=[v or "" for v in d.scope],
        )

    return await _call(work)


@router.put("/api/parts/{recipe_id:path}/clip-chain", response_model=ClipChainOut)
async def save_clip_chain(
    recipe_id: str, body: ClipChainEditIn, state: AppState = Depends(get_state)
) -> ClipChainOut:
    """Save the edits **into the part file** (every station that uses it) as one change: backup first, undo
    with ``POST …/nominal/undo``."""
    insp = _insp(state)

    def work() -> ClipChainOut:
        d = _chain_draft(state, recipe_id, body)
        clip_chain.save(d, insp.library.reasons, insp.paths)
        log.info("part file %s: clip chain edited from %s: %s", d.original.path, recipe_id, body.ops)
        state.runtime.bus.publish("production.settings", part=recipe_id)
        pf, variant = _part_file(state, recipe_id)
        return _chain_view(state, recipe_id, pf, variant, None)

    return await _call(work)


# -- window checks (a detector or a classifier on one window of the part image) ------------------------
def _slots_ready(insp: Inspector, rec: Any) -> tuple[list[ClipModelOut], dict[str, str]]:
    slots = [_model_slot(insp, rec, n) for n in rec.models]
    return slots, {s.name: s.task for s in slots if s.status == "ok"}


def _window_checks(state: AppState, recipe_id: str) -> WindowChecksOut:
    insp = _insp(state)
    pf, variant = _part_file(state, recipe_id)
    rec = pf.resolve(variant)
    slots, ready = _slots_ready(insp, rec)
    checks = []
    for c in window_checks.list_checks(rec):
        task = "detect" if c.kind == "detect" else "classify"
        st = "ok" if ready.get(c.model) == task else "missing" if c.model not in ready else "error"
        checks.append(WindowCheckOut.model_validate({**c.__dict__, "model_state": st}))
    size = part_image_size(rec)
    return WindowChecksOut(
        recipe_id=recipe_id, part_image_size=size, checks=checks, models=slots,
        applies_to=list(pf.variants or []),
    )  # fmt: skip


def _window_edit(
    state: AppState, recipe_id: str, fn: Callable[[window_checks.Edit, dict[str, str]], None]
) -> None:
    insp = _insp(state)
    pf, variant = _part_file(state, recipe_id)
    _, ready = _slots_ready(insp, pf.resolve(variant))
    e = window_checks.start(pf)
    fn(e, ready)
    window_checks.save(e, insp.library.reasons, insp.paths)
    state.runtime.bus.publish("production.settings", part=recipe_id)


@router.get("/api/parts/{recipe_id:path}/window-checks", response_model=WindowChecksOut)
async def part_window_checks(recipe_id: str, state: AppState = Depends(get_state)) -> WindowChecksOut:
    """ウィンドウ検査: the checks on one window of the part image, and the part's model slots."""
    return await _call(lambda: _window_checks(state, recipe_id))


@router.post("/api/parts/{recipe_id:path}/window-checks", response_model=WindowChecksOut)
async def add_window_check(
    recipe_id: str, body: WindowCheckIn, state: AppState = Depends(get_state)
) -> WindowChecksOut:
    """Add a window check **to the part file** (every variant; backup first, undo with ``…/nominal/undo``).
    Saved switched off while its model slot has no usable model on this PC."""

    def work() -> WindowChecksOut:
        op = body.model_dump()
        _window_edit(state, recipe_id, lambda e, ready: window_checks.add(e, op, ready))
        log.info("part file of %s: window check %s added (%s)", recipe_id, body.id, body.kind)
        return _window_checks(state, recipe_id)

    return await _call(work)


@router.put("/api/parts/{recipe_id:path}/window-checks/{check_id}/enabled", response_model=WindowChecksOut)
async def enable_window_check(
    recipe_id: str, check_id: str, body: WindowCheckEnableIn, state: AppState = Depends(get_state)
) -> WindowChecksOut:
    """Switch a window check on (needs a usable model) or off, for every variant."""

    def work() -> WindowChecksOut:
        _window_edit(
            state, recipe_id, lambda e, ready: window_checks.set_enabled(e, check_id, body.on, ready)
        )
        return _window_checks(state, recipe_id)

    return await _call(work)


@router.delete("/api/parts/{recipe_id:path}/window-checks/{check_id}", response_model=WindowChecksOut)
async def remove_window_check(
    recipe_id: str, check_id: str, state: AppState = Depends(get_state)
) -> WindowChecksOut:
    """Remove a window check: its steps and verdict rules (the model slot stays). Undo restores it."""

    def work() -> WindowChecksOut:
        _window_edit(state, recipe_id, lambda e, _ready: window_checks.remove(e, check_id))
        log.info("part file of %s: window check %s removed", recipe_id, check_id)
        return _window_checks(state, recipe_id)

    return await _call(work)


@router.post("/api/parts/{recipe_id:path}/clip-chain/link-model", response_model=LinkCheckModelOut)
async def link_check_model(
    recipe_id: str, body: LinkCheckModelIn, state: AppState = Depends(get_state)
) -> LinkCheckModelOut:
    """Link a checkpoint to a check's model slot (the slot's alias moves, as on the Models page) and save the
    check's class mapping for the new model's classes into the part file (backup first) in the same step.
    ``dry_run`` only reports. The mapping is written first: should the link then fail, the old model's
    classes without OK / NG count as NG (never OK)."""
    insp = _insp(state)

    def work() -> LinkCheckModelOut:
        pf, variant = _part_file(state, recipe_id)
        rec = pf.resolve(variant)
        det = _detector(insp, rec)
        ch = clip_chain.describe(rec, det.classes if det else None)
        row = next((r for r in ch.checks if r.id == body.check), None) if ch else None
        if row is None:
            raise HTTPException(404, f"'{body.check}' is not a check on the clips of {recipe_id}")
        try:
            info = insp.registry.info(body.sha256)
        except KeyError:
            raise HTTPException(404, f"model {body.sha256[:12]} is not imported on this PC") from None
        names = [str(v) for _, v in sorted((info.get("names") or {}).items())]
        given = body.classes or {}
        mapping = {
            n: given.get(n) or row.classes.get(n) or ("OK" if n.upper() == "OK" else "NG") for n in names
        }
        unmapped = [n for n in names if body.classes is not None and n not in body.classes]
        chk = check_assignment(
            insp.registry, insp.compiled(recipe_id), row.model, body.sha256, row.id, _all_compiled(insp)
        )
        out = LinkCheckModelOut(
            check=AssignOut.model_validate(chk.to_json()),
            model_classes=names,
            classes=mapping,
            mapping_changes=mapping != row.classes,
            unmapped=unmapped,
        )
        if body.dry_run:
            return out
        if chk.blocking:
            raise HTTPException(409, "; ".join(chk.blocking))
        if unmapped:
            raise HTTPException(409, f"choose OK or NG for: {', '.join(unmapped)}")
        if chk.warnings and not body.force:
            raise HTTPException(409, "; ".join(chk.warnings) + " (confirm to link anyway)")
        assert chk.alias is not None
        with state.runtime.part_files:  # the classes and the model change as one, between two inspections
            if out.mapping_changes:
                d = clip_chain.start_draft(pf, variant, False, det.classes if det else None)
                clip_chain.apply_ops(d, [{"op": "set_classes", "check": row.id, "classes": mapping}])
                clip_chain.verify(d, insp.library.reasons)
                clip_chain.save(d, insp.library.reasons, insp.paths)
            insp.registry.set_alias(chk.alias, body.sha256, body.note)
        state.runtime.models_changed({chk.alias})
        log.info(
            "model %s linked to %s/%s (check %s), classes %s", body.sha256[:12], recipe_id, row.model, row.id,
            mapping,
        )  # fmt: skip
        state.runtime.bus.publish("production.settings", part=recipe_id)
        out.applied = True
        return out

    return await _call(work)


@router.post("/api/parts/{recipe_id:path}/clip-chain/test", response_model=ClipChainTestOut)
async def test_clip_chain(
    recipe_id: str,
    request: Request,
    source: Literal["upload", "canvas", "sample"] = Query("canvas"),
    sample: str | None = Query(None, description="source=sample: the saved merged canvas"),
    upload_is: Literal["part", "canvas"] = Query("part"),
    edit: str | None = Query(None, description="JSON ClipChainEditIn: try the edits (not saved)"),
    image: bool = Query(True, description="Return the annotated image"),
    state: AppState = Depends(get_state),
) -> ClipChainTestOut:
    """試す: run the part (with the unsaved edits) on one image; per clip: type found and every check's
    result. A sandbox: nothing is stored or signalled."""
    insp = _insp(state)
    body = await request.body() if source == "upload" else b""
    if source == "upload" and not body:
        raise HTTPException(422, "send the image as the request body")
    if source == "sample" and not sample:
        raise HTTPException(422, "source=sample needs sample=<name>")
    if len(body) > MAX_UPLOAD:
        raise HTTPException(413, "image too large")
    try:
        edits = ClipChainEditIn.model_validate_json(edit) if edit else None
    except ValueError as exc:
        raise HTTPException(422, f"edit: {exc}") from None

    def work() -> ClipChainTestOut:
        pf, variant = _part_file(state, recipe_id)
        if edits is not None and edits.ops:
            d = _chain_draft(state, recipe_id, edits)
            rec, names = d.pf.resolve(variant), d.names
        else:
            rec = pf.resolve(variant)
            det = _detector(insp, rec)
            names = det.classes if det else None
        rec = insp.localize(rec, recipe_id)
        ch = clip_chain.describe(rec, names)
        if ch is None:
            raise HTTPException(409, f"{recipe_id} has no clip chain")
        img = _test_image(state, rec, recipe_id, source, sample, upload_is, body)
        tc, res = insp.trial(rec, img)
        found = res.outputs.get(ch.chain)
        dets = found.items if isinstance(found, Detections) else []
        clips = [
            ClipResultOut(
                clip=i + 1, cls=x.cls, name=x.name, conf=round(x.conf, 4), x=round(x.cx, 1), y=round(x.cy, 1)
            )
            for i, x in enumerate(dets)
        ]
        skipped = []
        for row in ch.checks:
            out = res.outputs.get(row.id)
            if not isinstance(out, Classified):
                continue
            if out.skipped:
                skipped.append(row.id)
            for it in out.items:
                if 0 <= it.index < len(clips):
                    clips[it.index].checks.append(
                        ClipStageOut(
                            check=row.id, outcome=it.outcome, final=final_outcome(res.outputs, it),
                            label=it.label, conf=None if it.conf is None else round(it.conf, 4),
                        )
                    )  # fmt: skip
        measured: dict[str, float | None] = {}
        m = res.outputs.get(ch.pitch)
        pstep: Any = next(s for s in tc.steps if s.cfg.id == ch.pitch).params
        segs = chain_segments(pstep, len(dets)) if dets else None
        if isinstance(m, Measurements) and segs is not None and len(segs) == len(m.values):
            measured = {clip_chain.col_key(s): v for s, v in zip(segs, m.values, strict=True)}
        heights = _height_views(ch, res, img, segs, image) if ch.height is not None else []
        marks, order_ok = _mark_views(ch, res, dets)
        mark_results = [
            ClipMarkResultOut(id=m.id, found=o.found, wrong=o.wrong, gap=o.gap, names=o.names, value=o.value)
            for m in ch.marks
            if isinstance(o := res.outputs.get(m.id), MarkingFound)
        ]
        mark_results += [
            ClipMarkResultOut(
                id=m.id, found=o.value is not None, wrong=False, gap=None, names=[], value=o.value
            )
            for m in ch.marks
            if m.step_type == "marker_pitch" and isinstance(o := res.outputs.get(m.id), Scalar)
        ]
        out = InspectionOut.model_validate(res.to_json())
        if image:
            out.image_jpeg_b64 = base64.b64encode(
                encode_jpeg(annotate(tc, res, img, insp.line_width), 85)
            ).decode("ascii")
        return ClipChainTestOut(
            inspection=out, detected=len(dets), clips=clips, measured=measured, skipped=skipped,
            heights=heights,
            marks=marks, order_ok=order_ok, mark_results=mark_results,
        )  # fmt: skip

    return await _call(work)


def _mark_views(
    ch: clip_chain.Chain, res: Any, clips: list[Any]
) -> tuple[list[ClipMarkFoundOut], bool | None]:
    """試す: the markings found (detections of the order filter that are not clips) and the order check."""
    mk = ch.markings
    if mk is None:
        return [], None
    found = res.outputs.get(mk.source)
    items = found.items if isinstance(found, Detections) else []
    cxs = [x.cx for x in clips]
    marks = [
        ClipMarkFoundOut(
            cls=x.cls, name=x.name, conf=round(x.conf, 4), x=round(x.cx, 1), gap=sum(c < x.cx for c in cxs)
        )
        for x in items
        if x.cls in mk.classes or x.name in mk.classes
    ]
    chk = res.outputs.get(mk.step)
    return marks, (chk.ok if isinstance(chk, Check) else None)


def _height_views(
    ch: clip_chain.Chain, res: Any, img: np.ndarray, segs: list[tuple[str, str]] | None, pictures: bool
) -> list[ClipHeightTestOut]:
    """試す: each clip's height crop, its value and whether the pitch check found it within tolerance."""
    assert ch.height is not None
    hm = res.outputs.get(ch.height.id)
    if not isinstance(hm, Measurements) or hm.details is None:
        return []
    chk = res.outputs.get(ch.check)
    keys = [clip_chain.col_key(s) for s in segs] if segs else []
    out = []
    for i, det in enumerate(hm.details):
        key = f"{ch.height.id}@C{i + 1}"
        ok = None
        if isinstance(chk, Check) and key in keys and keys.index(key) < len(chk.results):
            ok = bool(chk.results[keys.index(key)])
        view = None
        if pictures:
            status = None if ok is None else "OK" if ok else "NG"
            pic = height_crop(img, det, ch.height.axis, status)
            view = base64.b64encode(encode_jpeg(pic, 85)).decode("ascii")
        out.append(
            ClipHeightTestOut(
                clip=i + 1, value=hm.values[i] if i < len(hm.values) else None, ok=ok, box=det["box"],
                kp=det.get("kp"), ref=det.get("ref"), image_jpeg_b64=view,
            )
        )  # fmt: skip
    return out


def gauge_scale(state: AppState) -> float | None:
    """mm per pixel of this station's 日常点検 gauge (first enabled daily-check recipe), None = none."""
    insp = _insp(state)
    for info in insp.library.infos():
        if info.kind == "daily_check" and info.valid and state.runtime.production.enabled(info.id):
            try:
                return insp.recipe(info.id).mm_per_px
            except Exception:  # an invalid file is reported on the 日常点検 page
                return None
    return None


def _geometry(state: AppState, recipe_id: str) -> PartGeometryOut:
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]
    base = insp.recipe(recipe_id, local=False)
    eff = insp.recipe(recipe_id)
    data = load_regions(insp.paths, station, file_id)
    key = geometry_key(base, recipe_id)
    canvas = state.runtime.calibration.cfg.canvas_of(base.image.calibration_profile)
    path = regions_path(insp.paths, station, file_id)
    rect, quad, rotation = _crop_of(base, data, key)
    corners = quad if quad is not None else (rect_quad(rect) if rect is not None else None)
    pf, variant = _part_file(state, recipe_id)
    daily = base.kind == "daily_check"
    crop_path = ("image", "rect") if base.image.rect is not None else ("image", "warp")
    return PartGeometryOut(
        recipe_id=recipe_id,
        kind=base.kind,
        file_mm_per_px=base.mm_per_px,
        mm_per_px=eff.mm_per_px,
        local_mm_per_px=key in data.scale,
        rect_mode=base.image.rect is not None,
        file_image_rect=base.image.rect,
        image_rect=rect,
        local_image_rect=key in data.image_rect and base.image.rect is not None,
        file_warp_quad=_quad_out(warp_quad(base.image)),
        warp_quad=_quad_out(quad),
        local_warp_quad=key in data.image_quad and base.image.warp is not None,
        rotation_deg=rotation,
        outline=_quad_out(rotate_quad(corners, rotation)) if corners is not None else None,
        part_image_size=part_image_size(eff),
        camera_set=base.image.calibration_profile,
        camera_set_known=base.image.calibration_profile in state.runtime.calibration.cfg.profile_names,
        canvas_size=(canvas.width, canvas.height),
        gauge_mm_per_px=gauge_scale(state),
        file=str(path) if path.is_file() else None,
        storage="pc" if daily else "part_file",
        part_file=_part_file_rel(insp, file_id),
        file_rotation_deg=base.image.rotation,
        applies_to=[variant or ""] if daily else where_written(pf, variant, crop_path),
        scale_applies_to=[variant or ""] if daily else where_written(pf, variant, ("mm_per_px",)),
        backups=len(part_backups(insp.paths, file_id)),
        leftover=bool(_leftovers(base, data, recipe_id)),
    )


_PC_ONLY = set(GAUGE_FIELDS)  # 日常点検: per PC on purpose (its file comes with the program)


def _leftovers(base: Any, data: Any, recipe_id: str) -> list[str]:
    """Values a part still has on this PC from before they moved into the part file (they apply)."""
    found = leftover_fields(data, variant_key(recipe_id))
    return [f for f in found if f not in _PC_ONLY] if base.kind == "daily_check" else found


@router.get("/api/parts/{recipe_id:path}/geometry", response_model=PartGeometryOut)
async def part_geometry(recipe_id: str, state: AppState = Depends(get_state)) -> PartGeometryOut:
    """Scale (mm per pixel) and canvas crop of a part: part file and this station."""
    return await _call(lambda: _geometry(state, recipe_id))


def _crop_of(base: Any, data: Any, key: str) -> tuple[Any, Any, float]:
    """This station's rectangle / 4 corners (before rotation) and rotation of a part."""
    rect = (data.image_rect.get(key) or base.image.rect) if base.image.rect is not None else None
    quad = None
    if base.image.warp is not None:
        quad = data.image_quad.get(key) or warp_quad(base.image)
    return rect, quad, float(data.rotation.get(key, base.image.rotation))


def _quad_out(q: Any) -> list[tuple[float, float]] | None:
    return None if q is None else [(round(x, 1), round(y, 1)) for x, y in q]


def _apply_geometry(state: AppState, recipe_id: str, body: PartGeometryIn) -> list[WindowFitOut]:
    """Save this station's geometry. Returns the windows moved / shrunk to fit a changed shared crop."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]
    base = insp.recipe(recipe_id, local=False)
    if base.kind != "daily_check":
        _geometry_to_file(state, recipe_id, base, body)
        return []
    if body.camera_set is not None:
        raise ValueError("the 日常点検 gauge is measured on the main camera set")
    data = load_regions(insp.paths, station, file_id)
    key = geometry_key(base, recipe_id)  # 日常点検: the crop of every position at once
    scale, rects, quads = dict(data.scale), dict(data.image_rect), dict(data.image_quad)
    rotation = dict(data.rotation)
    regions = {k: dict(v) for k, v in data.regions.items()}
    fitted: list[WindowFitOut] = []
    if "rotation_deg" in body.model_fields_set:
        if not body.rotation_deg:  # null or 0
            rotation.pop(key, None)
        else:
            rotation[key] = round(float(body.rotation_deg), 3)
    if "mm_per_px" in body.model_fields_set:
        if body.mm_per_px is None or abs(body.mm_per_px - base.mm_per_px) < 1e-12:
            scale.pop(key, None)
        else:
            scale[key] = body.mm_per_px
    if "image_rect" in body.model_fields_set:
        canvas = state.runtime.calibration.cfg.canvas_of(base.image.calibration_profile)
        old_rect = rects.get(key) or base.image.rect
        if body.image_rect is None or tuple(body.image_rect) == base.image.rect:
            rects.pop(key, None)
        else:
            check_image_rect(base, body.image_rect, (canvas.width, canvas.height))
            rects[key] = body.image_rect
        new_rect = rects.get(key) or base.image.rect
        if key == SHARED_KEY and old_rect is not None and new_rect is not None:
            # 日常点検: the crop is set first; the positions' windows (left / centre / right of it) move with
            # it and are fitted inside it (pushed in, shrunk if larger) instead of blocking the change
            size = (int(new_rect[2]), int(new_rect[3]))
            for rid in insp.library.files()[file_id].recipe_ids():
                vk = variant_key(rid)
                own = regions.setdefault(vk, {})
                for step, file_rect in rect_windows(insp.recipe(rid, local=False)).items():
                    cur = tuple(own.get(step) or file_rect)
                    new = fit_window(cur, size)  # type: ignore[arg-type]
                    if new == tuple(file_rect):
                        own.pop(step, None)
                    else:
                        own[step] = new
                    if new != cur:
                        fitted.append(WindowFitOut(recipe_id=rid, step=step, before=cur, after=new))  # type: ignore[arg-type]
                if not own:
                    regions.pop(vk, None)
    if "warp_quad" in body.model_fields_set:
        canvas = state.runtime.calibration.cfg.canvas_of(base.image.calibration_profile)
        fq = warp_quad(base.image)
        q = body.warp_quad
        if q is None or (
            fq is not None
            and max(abs(a - b) for p, r in zip(q, fq, strict=True) for a, b in zip(p, r, strict=True)) < 0.5
        ):
            quads.pop(key, None)
        else:
            quad = tuple((float(x), float(y)) for x, y in q)
            check_image_quad(base, quad, (canvas.width, canvas.height))  # type: ignore[arg-type]
            quads[key] = quad  # type: ignore[assignment]
    new = data.model_copy(
        update={
            "scale": scale,
            "image_rect": rects,
            "image_quad": quads,
            "rotation": rotation,
            "regions": regions,
        }
    )
    save_regions(insp.paths, station, file_id, new)
    state.runtime.bus.publish("production.settings", part=recipe_id)
    return fitted


_GEOMETRY_FIELDS = {"mm_per_px": "scale", "image_rect": "image_rect", "warp_quad": "image_quad"}


def _geometry_to_file(state: AppState, recipe_id: str, base: Any, body: PartGeometryIn) -> None:
    """A part's crop / rotation / scale go into the part file (same on every station); this PC's leftover
    value of each field sent is dropped (a null only drops it)."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]
    key = variant_key(recipe_id)
    cal = state.runtime.calibration.cfg
    canvas = cal.canvas_of(body.camera_set or base.image.calibration_profile)
    fs = body.model_fields_set
    values: dict[tuple[str, ...], Any] = {}
    if body.camera_set is not None and body.camera_set != base.image.calibration_profile:
        if body.camera_set not in cal.profile_names:
            raise ValueError(f"this station has no camera set '{body.camera_set}'")
        size = (canvas.width, canvas.height)
        if base.image.rect is not None and body.image_rect is None:
            check_image_rect(base, base.image.rect, size)
        if base.image.warp is not None and body.warp_quad is None and (q := warp_quad(base.image)):
            check_image_quad(base, q, size)
        values[("image", "calibration_profile")] = body.camera_set
    if body.mm_per_px is not None:
        values[("mm_per_px",)] = float(body.mm_per_px)
    if body.image_rect is not None:
        check_image_rect(base, body.image_rect, (canvas.width, canvas.height))
        new = (int(body.image_rect[2]), int(body.image_rect[3]))  # a rectangle's part image is the rectangle
        old_rect = base.image.rect
        if old_rect is not None and new != (int(old_rect[2]), int(old_rect[3])):
            outside = windows_outside(base, new)
            if outside:
                raise ValueError(
                    f"the part image would be {new[0]} × {new[1]} px: window(s) of "
                    f"{', '.join(outside)} would be outside it: move / shrink them first."
                )
        values[("image", "rect")] = [int(v) for v in body.image_rect]
    if body.warp_quad is not None:
        quad = tuple((float(x), float(y)) for x, y in body.warp_quad)
        check_image_quad(base, quad, (canvas.width, canvas.height))  # type: ignore[arg-type]
        fq = warp_quad(base.image)
        moved = (
            fq is None
            or max(abs(a - b) for p, r in zip(quad, fq, strict=True) for a, b in zip(p, r, strict=True))
            >= 0.5
        )
        if moved:  # the same corners give a slightly different matrix: keep the file's
            old = (int(base.image.size[0]), int(base.image.size[1]))
            # corners dragged apart / together: the part image grows / shrinks so mm per px stays
            size = quad_size(quad, fq, old) if fq is not None else old  # type: ignore[arg-type]
            if max(abs(size[0] - old[0]), abs(size[1] - old[1])) <= 1:
                size = old  # a move (or a rotation-free nudge): same size
            if size != old:
                outside = windows_outside(base, size)
                if outside:
                    raise ValueError(
                        f"the part image would be {size[0]} × {size[1]} px: window(s) of "
                        f"{', '.join(outside)} would be outside it: move / shrink them first."
                    )
                values[("image", "size")] = [size[0], size[1]]
            values[("image", "warp")] = quad_warp(quad, size)  # type: ignore[arg-type]
    if body.rotation_deg is not None:
        rot = round(float(body.rotation_deg), 3)
        if rot or base.image.rotation:
            values[("image", "rotation")] = rot or None  # straight = no line in the file
    if values:
        pf, variant = _part_file(state, recipe_id)
        only = bool(body.variant_only) and variant is not None
        set_values(pf, variant, values, insp.library.reasons, insp.paths, variant_only=only)
        log.info("part file %s: %s set from %s", pf.path, sorted(".".join(k) for k in values), recipe_id)
    data = load_regions(insp.paths, station, file_id)
    upd: dict[str, Any] = {}
    for field, attr in [*_GEOMETRY_FIELDS.items(), ("rotation_deg", "rotation")]:
        cur = getattr(data, attr)
        if field in fs and key in cur:
            upd[attr] = {k: v for k, v in cur.items() if k != key}
    if upd:
        save_regions(insp.paths, station, file_id, data.model_copy(update=upd))
    state.runtime.bus.publish("production.settings", part=recipe_id)


def _local_settings(state: AppState, recipe_id: str, action: str) -> None:
    """Move a part's leftover per-PC values (crop / rotation / scale / windows, tolerances, 拘束 / 梱包,
    result time) into the part file, or drop them. The 日常点検 keeps crop / windows / scale here."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]
    base = insp.recipe(recipe_id, local=False)
    daily = base.kind == "daily_check"
    key = variant_key(recipe_id)
    data = load_regions(insp.paths, station, file_id)
    if action == "adopt":
        _adopt_settings(state, recipe_id, base, data)
    if not daily:
        _adopt_geometry(state, recipe_id, base, data, action)
    data = load_regions(insp.paths, station, file_id)
    pitch = {k: v for k, v in data.pitch.items() if k != key}
    upd2: dict[str, Any] = {"pitch": pitch, "operator": {}, "result_hold_s": None}
    save_regions(insp.paths, station, file_id, data.model_copy(update=upd2))
    state.runtime.bus.publish("production.settings", part=recipe_id)


def _adopt_settings(state: AppState, recipe_id: str, base: Any, data: Any) -> None:
    """Leftover tolerances, 拘束 / 梱包 and result time of this PC into the part file."""
    insp = _insp(state)
    ov = data.pitch.get(variant_key(recipe_id), {})
    fs = pitch_spec(insp.compiled(recipe_id))  # with this PC's values
    if fs is not None and fs["step"] in ov:
        o = ov[fs["step"]]
        want: dict[str, list[float] | None] = {}
        if o.tol is not None or o.tol_minus is not None:
            asym = fs["judge_tol_minus"] != fs["judge_tol"]
            want |= {"tol": fs["judge_tol"], "tol_minus": fs["judge_tol_minus"] if asym else None}
        if o.display_tol is not None or o.display_tol_minus is not None:
            asym = fs["tol_minus"] != fs["tol"]
            want |= {"display_tol": fs["tol"], "display_tol_minus": fs["tol_minus"] if asym else None}
        _pitch_to_file(state, recipe_id, want, False)
    for kind, o in data.operator.items():
        cur = getattr(insp.recipe(recipe_id, local=False).operator, kind)
        _prompt_to_file(state, recipe_id, base, kind, o.every, o.reset_count if cur or o.every else None)
    if data.result_hold_s is not None:
        pf, variant = _part_file(state, recipe_id)
        path = ("operator", "result_hold_s")
        set_values(pf, variant, {path: float(data.result_hold_s)}, insp.library.reasons, insp.paths)


def _adopt_geometry(state: AppState, recipe_id: str, base: Any, data: Any, action: str) -> None:
    """Leftover crop / rotation / scale / windows of a part: into the part file (adopt), then off this PC."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]
    key = variant_key(recipe_id)
    if action == "adopt":
        eff = insp.recipe(recipe_id)
        values: dict[tuple[str, ...], Any] = {}
        if key in data.scale:
            values[("mm_per_px",)] = eff.mm_per_px
        if key in data.image_rect and base.image.rect is not None:
            values[("image", "rect")] = list(data.image_rect[key])
        if key in data.image_quad and base.image.warp is not None:
            values[("image", "warp")] = quad_warp(data.image_quad[key], tuple(base.image.size))  # type: ignore[arg-type]
        if key in data.rotation:
            values[("image", "rotation")] = data.rotation[key] or None
        for step, rect in data.regions.get(key, {}).items():
            if step in {s["step"] for s in rect_steps(base)}:
                values[("steps", step, "roi", "rect")] = list(rect)
        pf, variant = _part_file(state, recipe_id)
        for path, value in values.items():  # one variant's value: shared only if the others have it too
            others = [v for v in where_written(pf, variant, path) if v != (variant or "")]
            same = all(get_value(insp.recipe(f"{file_id}/{o}"), path) == get_value(eff, path) for o in others)
            set_values(pf, variant, {path: value}, insp.library.reasons, insp.paths, variant_only=not same)
            pf, _ = _part_file(state, recipe_id)
        log.info("part file %s: this PC's values of %s moved in", pf.path, recipe_id)
    data = load_regions(insp.paths, station, file_id)
    regions = {k: v for k, v in data.regions.items() if k != key}
    upd: dict[str, Any] = {"regions": regions}
    for attr in ("scale", "image_rect", "image_quad", "rotation"):
        upd[attr] = {k: v for k, v in getattr(data, attr).items() if k != key}
    save_regions(insp.paths, station, file_id, data.model_copy(update=upd))


@router.post("/api/parts/{recipe_id:path}/local-settings", response_model=PartGeometryOut)
async def part_local_settings(
    recipe_id: str, body: LocalSettingsIn, state: AppState = Depends(get_state)
) -> PartGeometryOut:
    """A part's crop / scale / window values still on this PC: move them into the part file, or drop them."""

    def work() -> PartGeometryOut:
        _local_settings(state, recipe_id, body.action)
        return _geometry(state, recipe_id)

    return await _call(work)


def _area_for(src: PartGeometryOut, tg: PartGeometryOut) -> dict[str, Any]:
    """The source's crop area in the target's form. A part (saved in its part file) takes another size too:
    its part image follows the frame at its own mm per pixel (rectangle 1:1, 4 corners: ``quad_size``) and
    the save refuses a size its windows would not fit. A 日常点検 gauge (per PC) only takes the same size."""
    if src.part_image_size != tg.part_image_size and tg.storage != "part_file":
        s, t = src.part_image_size or (0, 0), tg.part_image_size or (0, 0)
        raise ValueError(f"part image size {t[0]}x{t[1]} differs from {s[0]}x{s[1]}")
    turn = {"rotation_deg": src.rotation_deg or None}  # the crop's angle goes with it
    src_quad = src.warp_quad if src.warp_quad is not None else rect_quad(src.image_rect)  # type: ignore[arg-type]
    if not tg.rect_mode:
        return {"warp_quad": [list(p) for p in src_quad], **turn}
    if src.rect_mode:
        return {"image_rect": src.image_rect, **turn}
    rect = quad_rect(tuple(tuple(p) for p in src_quad))  # type: ignore[arg-type]
    if rect is None:
        raise ValueError("the source's 4 corners are tilted: a rectangle part cannot take them")
    return {"image_rect": rect, **turn}


@router.post("/api/parts/{recipe_id:path}/geometry/copy", response_model=list[GeometryCopyOut])
async def copy_part_geometry(
    recipe_id: str, body: GeometryCopyIn, state: AppState = Depends(get_state)
) -> list[GeometryCopyOut]:
    """Give other parts this part's crop area (and / or mm per pixel) on this station. Each target is
    saved on its own: one that cannot take it (a warped part image, a crop too large) is reported."""

    def work() -> list[GeometryCopyOut]:
        if not body.area and not body.mm_per_px:
            raise ValueError("choose what to copy (crop area / mm per pixel)")
        src = _geometry(state, recipe_id)
        if body.area and src.image_rect is None and src.warp_quad is None:
            raise ValueError(f"{recipe_id} has no crop area to copy")
        out: list[GeometryCopyOut] = []
        for target in dict.fromkeys(body.targets):
            if target == recipe_id:
                continue
            try:
                fields: dict[str, Any] = {}
                tg = _geometry(state, target)
                if body.area:
                    fields.update(_area_for(src, tg))
                    if tg.camera_set != src.camera_set:  # the numbers only mean something on that canvas
                        fields["camera_set"] = src.camera_set
                if body.mm_per_px:
                    fields["mm_per_px"] = src.mm_per_px
                # a value the part file shares with variants that were not chosen: this variant only
                pf, variant = _part_file(state, target)
                shared = set(tg.applies_to)
                if body.mm_per_px:
                    shared |= set(where_written(pf, variant, ("mm_per_px",)))
                chosen = {
                    variant_key(t) for t in [*body.targets, recipe_id] if t.partition("/")[0] == pf.file_id
                }
                fields["variant_only"] = bool(shared - chosen) and tg.storage == "part_file"
                _apply_geometry(state, target, PartGeometryIn(**fields))
                out.append(GeometryCopyOut(recipe_id=target, ok=True))
            except (KeyError, ValueError, RecipeError) as exc:
                out.append(GeometryCopyOut(recipe_id=target, ok=False, error=str(exc).strip("'\"")))
        log.info("geometry of %s copied to %s: %s", recipe_id, [o.recipe_id for o in out if o.ok], fields)
        return out

    return await _call(work)


@router.put("/api/parts/{recipe_id:path}/geometry", response_model=PartGeometryOut)
async def set_part_geometry(
    recipe_id: str, body: PartGeometryIn, state: AppState = Depends(get_state)
) -> PartGeometryOut:
    """Set this station's scale / canvas crop for one variant. A field left out is kept; null = back to the
    part file's value."""

    def work() -> PartGeometryOut:
        fitted = _apply_geometry(state, recipe_id, body)
        out = _geometry(state, recipe_id)
        out.windows_fitted = fitted
        return out

    return await _call(work)


@router.get("/api/parts/{recipe_id:path}/image.jpg", response_class=Response)
async def part_image(
    recipe_id: str,
    state: AppState = Depends(get_state),
    max_width: int = Query(4096, ge=64, le=8192),
    sample: str | None = Query(None, description="Cut from this saved merged canvas instead of the cameras"),
    window: str | None = Query(None, description="Only this step's window (roi rect) of the part image"),
) -> Response:
    """The part image cut from the live merged canvas (this station's merge adjustments applied), or from
    a saved merged canvas; with ``window`` only that step's window (e.g. one 日常点検 gauge position)."""
    insp = _insp(state)

    def work() -> bytes:
        recipe = insp.recipe(recipe_id)  # this station's crop
        calib = state.runtime.calibration
        profile = recipe.image.calibration_profile
        if sample:
            canvas = calib.merged_sample(profile, sample)
        else:
            canvas, missing = calib.merge(profile, 1.0, fresh=True, part=recipe_id)
            if missing:
                raise CalibrationError(f"no frame from {missing}")
        img = make_part_image(canvas, recipe.image)
        if window:
            win = rect_windows(recipe).get(window)
            if win is None:
                raise KeyError(f"step '{window}' of {recipe_id} has no window (roi rect)")
            x, y, w, h = win
            img = img[y : y + h, x : x + w]
        if img.shape[1] > max_width:
            f = max_width / img.shape[1]
            img = cv2.resize(img, (max_width, max(1, round(img.shape[0] * f))), interpolation=cv2.INTER_AREA)
        return encode_jpeg(img, 90)

    return Response(await _call(work), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# --------------------------------------------------------------------------------------------
# Part picture (品番選択 cards)
# --------------------------------------------------------------------------------------------
PictureScope = Query(
    "variant", description="variant = this variant only; file = every variant of the part file"
)


def _part_file(state: AppState, recipe_id: str) -> tuple[PartFile, str | None]:
    file_id, _, variant = recipe_id.partition("/")
    pf = _insp(state).library.files().get(file_id)
    if pf is None:
        raise KeyError(f"part '{file_id}' not found")
    if variant and variant not in pf.variants:
        raise KeyError(f"{file_id}: unknown variant '{variant}'")
    return pf, variant or None


def _recipe_info(state: AppState, recipe_id: str) -> RecipeInfoOut:
    info = next((i for i in _insp(state).library.infos() if i.id == recipe_id), None)
    if info is None:
        raise KeyError(f"recipe '{recipe_id}' not found")
    return RecipeInfoOut.model_validate(info.to_json())


@router.get("/api/parts/{recipe_id:path}/thumbnail", response_class=FileResponse)
async def part_thumbnail(recipe_id: str, state: AppState = Depends(get_state)) -> FileResponse:
    """The part's picture (see ``engine/thumbnails.py``: thumbnail: in the part file, or an uploaded one)."""

    def work() -> FileResponse:
        pf, variant = _part_file(state, recipe_id)
        pic, _ = thumbnails.find(pf, variant)
        if pic is None:
            raise KeyError(f"{recipe_id} has no picture")
        return FileResponse(
            pic,
            media_type=thumbnails.MEDIA_TYPES.get(pic.suffix.lower(), "application/octet-stream"),
            headers={"Cache-Control": "max-age=86400"},  # the URL carries the version (?v=)
        )

    return await _call(work)


@router.put("/api/parts/{recipe_id:path}/thumbnail", response_model=RecipeInfoOut)
async def set_part_thumbnail(
    recipe_id: str,
    request: Request,
    state: AppState = Depends(get_state),
    scope: thumbnails.Scope = PictureScope,
) -> RecipeInfoOut:
    """Upload a picture (raw file body: .jpg / .png / .webp / .bmp). It is stored as a JPEG of at most 640 px
    next to the part file (<file>.<variant>.jpg, or <file>.jpg for every variant). A ``thumbnail:`` written
    in the part file wins and cannot be replaced here."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > thumbnails.MAX_UPLOAD:
            raise HTTPException(413, "picture larger than 20 MB")

    def work() -> RecipeInfoOut:
        pf, variant = _part_file(state, recipe_id)
        if thumbnails.declared(pf, variant):
            raise HTTPException(409, "the part file sets thumbnail: for this part; change it there")
        if scope == "variant" and variant is None:
            raise HTTPException(422, f"{recipe_id} has no variants: use scope=file")
        thumbnails.save(pf, variant if scope == "variant" else None, bytes(data))
        state.runtime.bus.publish("parts.changed", part=recipe_id)
        return _recipe_info(state, recipe_id)

    return await _call(work)


@router.delete("/api/parts/{recipe_id:path}/thumbnail", response_model=RecipeInfoOut)
async def delete_part_thumbnail(
    recipe_id: str, state: AppState = Depends(get_state), scope: thumbnails.Scope = PictureScope
) -> RecipeInfoOut:
    """Remove the uploaded picture of this variant (or of the whole part file)."""

    def work() -> RecipeInfoOut:
        pf, variant = _part_file(state, recipe_id)
        if scope == "variant" and variant is None:
            raise HTTPException(422, f"{recipe_id} has no variants: use scope=file")
        if not thumbnails.delete(pf, variant if scope == "variant" else None):
            raise KeyError(f"{recipe_id}: no uploaded picture to remove")
        state.runtime.bus.publish("parts.changed", part=recipe_id)
        return _recipe_info(state, recipe_id)

    return await _call(work)


@router.get("/api/parts/{recipe_id:path}", response_model=RecipeDetailOut)
async def get_part(recipe_id: str, state: AppState = Depends(get_state)) -> RecipeDetailOut:
    insp = _insp(state)
    info = next((i for i in await _call(insp.library.infos) if i.id == recipe_id), None)
    if info is None:
        raise HTTPException(404, f"recipe '{recipe_id}' not found")
    recipe = await _call(lambda: insp.library.recipe(recipe_id))
    return RecipeDetailOut(
        info=RecipeInfoOut.model_validate(info.to_json()),
        recipe=recipe.model_dump(mode="json", by_alias=True),
    )


def _test_image(
    state: AppState, recipe: Any, recipe_id: str, source: str, sample: str | None, upload_is: str, body: bytes
) -> np.ndarray:
    """The part image to test on: an uploaded part / canvas image, a saved merged canvas or the cameras."""
    if source == "upload":
        img = cv2.imdecode(np.frombuffer(body, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("cannot decode the image")
        return make_part_image(img, recipe.image) if upload_is == "canvas" else img
    if source == "sample":
        return _part_source_image(state, recipe, recipe_id, sample)
    canvas, missing = state.runtime.calibration.merge(
        recipe.image.calibration_profile, 1.0, fresh=True, part=recipe_id
    )
    if missing:
        raise CalibrationError(f"no frame from {missing}")
    return make_part_image(canvas, recipe.image)


@router.post("/api/parts/{recipe_id:path}/test", response_model=InspectionOut)
async def test_part(
    recipe_id: str,
    request: Request,
    source: Literal["upload", "canvas", "sample"] = Query(
        "upload",
        description="upload: request body is an image (PNG/JPEG); canvas: the live merged canvas; "
        "sample: a saved merged canvas (データ保存, see ``sample``)",
    ),
    sample: str | None = Query(None, description="source=sample: the saved merged canvas"),
    upload_is: Literal["part", "canvas"] = Query(
        "part", description="Is the uploaded image the part or a canvas?"
    ),
    image: bool = Query(True, description="Return the annotated image"),
    values: str | None = Query(
        None, description='Trial inference values, not saved: JSON {"<step>": {"conf": 0.4, "imgsz": 1280}}'
    ),
    state: AppState = Depends(get_state),
) -> InspectionOut:
    """Run a recipe on an image and return the verdict + trace. A sandbox: nothing is stored or signalled."""
    insp = _insp(state)
    trial: dict[str, dict[str, Any]] = {}
    if values:
        try:
            trial = json.loads(values)
            if not isinstance(trial, dict) or not all(isinstance(v, dict) for v in trial.values()):
                raise ValueError
        except ValueError:
            raise HTTPException(422, 'values: JSON {"<step>": {"conf": …, "imgsz": …}}') from None
    body = await request.body() if source == "upload" else b""
    if source == "upload" and not body:
        raise HTTPException(422, "send the image as the request body")
    if source == "sample" and not sample:
        raise HTTPException(422, "source=sample needs sample=<name>")
    if len(body) > MAX_UPLOAD:
        raise HTTPException(413, "image too large")

    def work() -> InspectionOut:
        c = insp.compiled(recipe_id)
        img = _test_image(state, c.recipe, recipe_id, source, sample, upload_is, body)
        if trial:
            tc, res = insp.trial(apply_values(insp.recipe(recipe_id), trial), img)
            annotated = annotate(tc, res, img, insp.line_width) if image else None
        else:
            res, annotated = insp.inspect(recipe_id, img, with_image=image)
        out = InspectionOut.model_validate(res.to_json())
        if annotated is not None:
            out.image_jpeg_b64 = base64.b64encode(encode_jpeg(annotated, 85)).decode("ascii")
        return out

    return await _call(work)
