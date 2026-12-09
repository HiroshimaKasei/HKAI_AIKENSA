"""Part recipes, step catalogue, model aliases, "test on image" (never touches PLC / counters / results)."""

from __future__ import annotations

import base64
import logging
import re
import uuid
from collections.abc import Callable
from typing import Literal, TypeVar

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from aikensa.api.deps import AppState, get_state
from aikensa.api.schemas import (
    AliasDetailOut,
    AssignIn,
    AssignOut,
    InspectionOut,
    ModelAliasOut,
    ModelDetailOut,
    ModelInfoOut,
    PartGeometryIn,
    PartGeometryOut,
    PartModelsOut,
    PartNominalIn,
    PartOperatorIn,
    PartOperatorOut,
    PartPitchIn,
    PartPitchOut,
    PartRegionsOut,
    RecipeDetailOut,
    RecipeInfoOut,
    RegionIn,
    StepTypeOut,
)
from aikensa.calibration.service import CalibrationError
from aikensa.domain.recipe import PartFile
from aikensa.engine import thumbnails
from aikensa.engine.library import Inspector
from aikensa.engine.model_assign import check_assignment
from aikensa.engine.model_check import part_model_report
from aikensa.engine.part_edit import PartEditError, set_nominal, undo_last
from aikensa.engine.part_edit import backups as part_backups
from aikensa.engine.part_image import make_part_image
from aikensa.engine.part_settings import (
    PitchOverride,
    PromptOverride,
    check_image_rect,
    check_rect,
    check_tolerances,
    load_regions,
    part_image_size,
    rect_steps,
    regions_path,
    save_regions,
    variant_key,
)
from aikensa.engine.registry import catalogue
from aikensa.engine.runner import RecipeError, compile_recipe, main_check, pitch_spec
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
    return {k: v.model_dump() for k, v in cat.reasons.items()} if cat else {}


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
) -> ModelDetailOut:
    """Upload a trained checkpoint (raw file body). It is checked (an ultralytics checkpoint that loads),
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


@router.post("/api/models/assign", response_model=AssignOut)
async def assign_model(body: AssignIn, state: AppState = Depends(get_state)) -> AssignOut:
    """Link a checkpoint to a recipe model slot: point the slot's alias at it (the previous checkpoint stays
    in the alias history). ``dry_run`` only reports the checks (task, loadable, class ids / names)."""
    insp = _insp(state)

    def work() -> AssignOut:
        chk = check_assignment(insp.registry, insp.compiled(body.recipe_id), body.model, body.sha256)
        applied = False
        if not body.dry_run:
            if chk.blocking:
                raise HTTPException(409, "; ".join(chk.blocking))
            if chk.warnings and not body.force:
                raise HTTPException(409, "; ".join(chk.warnings) + " (confirm to link anyway)")
            assert chk.alias is not None
            insp.registry.set_alias(chk.alias, body.sha256, body.note)
            applied = True
        return AssignOut.model_validate({**chk.to_json(), "applied": applied})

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
        reports, checks = part_model_report(insp.registry, insp.compiled(recipe_id))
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
    base = pf.resolve(variant_key(recipe_id) or None)
    local = load_regions(insp.paths, station, file_id).regions
    mine = local.get(variant_key(recipe_id), {})
    steps = [
        {**s, "recipe_rect": s["rect"], "rect": mine.get(s["step"], s["rect"]), "local": s["step"] in mine}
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

    return PartRegionsOut.model_validate(
        {
            "recipe_id": recipe_id,
            "image_size": part_image_size(base),
            "steps": steps,
            "siblings": siblings,
            "file": str(path) if path.is_file() else None,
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
        base = insp.library.recipe(recipe_id)
        data = load_regions(insp.paths, station, file_id)
        regions = {v: dict(r) for v, r in data.regions.items()}
        mine = regions.setdefault(variant, {})
        if body.rect is None:
            if step_id not in {s["step"] for s in rect_steps(base)}:
                raise KeyError(f"step '{step_id}' has no rectangle crop in {recipe_id}")
            mine.pop(step_id, None)
        else:
            check_rect(base, step_id, body.rect)
            mine[step_id] = body.rect
        save_regions(insp.paths, station, file_id, data.model_copy(update={"regions": regions}))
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
            "every": e.every if e else None,
            "reset_count": bool(e and e.reset_count),
            "recipe_every": b.every if b else None,
            "recipe_reset_count": bool(b and b.reset_count),
            "local": kind in local,
        }
    path = regions_path(insp.paths, station, file_id)
    out["file"] = str(path) if path.is_file() else None
    return PartOperatorOut.model_validate(out)


@router.get("/api/parts/{recipe_id:path}/operator", response_model=PartOperatorOut)
async def part_operator(recipe_id: str, state: AppState = Depends(get_state)) -> PartOperatorOut:
    """拘束 / 梱包 prompt intervals of a part: part file value and this station's setting."""
    return await _call(lambda: _operator(state, recipe_id))


@router.put("/api/parts/{recipe_id:path}/operator", response_model=PartOperatorOut)
async def set_part_operator(
    recipe_id: str, body: PartOperatorIn, state: AppState = Depends(get_state)
) -> PartOperatorOut:
    """Set this station's 拘束 or 梱包 interval for the part file (all its variants): ``every`` 0 = no prompt,
    null = back to the part file. The old settings file goes to history."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]

    def work() -> PartOperatorOut:
        insp.recipe(recipe_id, local=False)  # KeyError for an unknown part
        data = load_regions(insp.paths, station, file_id)
        ops = dict(data.operator)
        if body.every is None:
            ops.pop(body.kind, None)
        else:
            ops[body.kind] = PromptOverride(every=body.every, reset_count=body.reset_count)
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
            "nominal_backups": len(part_backups(insp.paths, file_id)),
        }
    )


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


@router.post("/api/parts/{recipe_id:path}/nominal/undo", response_model=PartPitchOut)
async def undo_part_nominal(recipe_id: str, state: AppState = Depends(get_state)) -> PartPitchOut:
    """Put the previous version of the part file back (its last change, whichever variant it was)."""
    insp = _insp(state)

    def work() -> PartPitchOut:
        pf, _ = _part_file(state, recipe_id)
        try:
            undo_last(pf, insp.library.reasons, insp.paths)
        except PartEditError as exc:
            raise HTTPException(409, str(exc)) from None
        log.info("part file %s: last change undone", pf.path)
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _pitch(state, recipe_id)

    return await _call(work)


@router.get("/api/parts/{recipe_id:path}/pitch", response_model=PartPitchOut)
async def part_pitch(recipe_id: str, state: AppState = Depends(get_state)) -> PartPitchOut:
    """Pitch table of a part: nominal values, judging and displayed tolerance (part file and this station)."""
    return await _call(lambda: _pitch(state, recipe_id))


@router.put("/api/parts/{recipe_id:path}/pitch", response_model=PartPitchOut)
async def set_part_pitch(
    recipe_id: str, body: PartPitchIn, state: AppState = Depends(get_state)
) -> PartPitchOut:
    """Set this station's tolerances for one variant: ``tol`` decides OK / NG, ``display_tol`` is only
    shown to the operator (pitch table, kekka image). A field left out is kept; null = back to the part
    file."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]

    def work() -> PartPitchOut:
        fs = pitch_spec(compile_recipe(insp.recipe(recipe_id, local=False), insp.library.reasons))
        if fs is None:
            raise HTTPException(409, f"{recipe_id} has no pitch check (tolerance_check step)")
        upd: dict[str, list[float] | None] = {}
        for name in body.model_fields_set:
            v = getattr(body, name)
            if v is not None:
                check_tolerances(v, len(fs["spec"]), name)
            upd[name] = v
        data = load_regions(insp.paths, station, file_id)
        key, step = variant_key(recipe_id), fs["step"]
        pitch = {k: dict(v) for k, v in data.pitch.items()}
        cur = pitch.get(key, {}).get(step) or PitchOverride()
        new = cur.model_copy(update=upd)
        variant = pitch.setdefault(key, {})
        if new.empty():
            variant.pop(step, None)
        else:
            variant[step] = new
        if not variant:
            pitch.pop(key)
        save_regions(insp.paths, station, file_id, data.model_copy(update={"pitch": pitch}))
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _pitch(state, recipe_id)

    return await _call(work)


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
    key = variant_key(recipe_id)
    canvas = state.runtime.calibration.cfg.canvas
    path = regions_path(insp.paths, station, file_id)
    return PartGeometryOut(
        recipe_id=recipe_id,
        kind=base.kind,
        file_mm_per_px=base.mm_per_px,
        mm_per_px=eff.mm_per_px,
        local_mm_per_px=key in data.scale,
        rect_mode=base.image.rect is not None,
        file_image_rect=base.image.rect,
        image_rect=eff.image.rect,
        local_image_rect=key in data.image_rect and base.image.rect is not None,
        part_image_size=part_image_size(eff),
        canvas_size=(canvas.width, canvas.height),
        gauge_mm_per_px=gauge_scale(state),
        file=str(path) if path.is_file() else None,
    )


@router.get("/api/parts/{recipe_id:path}/geometry", response_model=PartGeometryOut)
async def part_geometry(recipe_id: str, state: AppState = Depends(get_state)) -> PartGeometryOut:
    """Scale (mm per pixel) and canvas crop of a part: part file and this station."""
    return await _call(lambda: _geometry(state, recipe_id))


@router.put("/api/parts/{recipe_id:path}/geometry", response_model=PartGeometryOut)
async def set_part_geometry(
    recipe_id: str, body: PartGeometryIn, state: AppState = Depends(get_state)
) -> PartGeometryOut:
    """Set this station's scale / canvas crop for one variant. A field left out is kept; null = back to the
    part file's value."""
    insp = _insp(state)
    station = state.runtime.config.id
    file_id = recipe_id.partition("/")[0]

    def work() -> PartGeometryOut:
        base = insp.recipe(recipe_id, local=False)
        data = load_regions(insp.paths, station, file_id)
        key = variant_key(recipe_id)
        scale, rects = dict(data.scale), dict(data.image_rect)
        if "mm_per_px" in body.model_fields_set:
            if body.mm_per_px is None or abs(body.mm_per_px - base.mm_per_px) < 1e-12:
                scale.pop(key, None)
            else:
                scale[key] = body.mm_per_px
        if "image_rect" in body.model_fields_set:
            canvas = state.runtime.calibration.cfg.canvas
            if body.image_rect is None or tuple(body.image_rect) == base.image.rect:
                rects.pop(key, None)
            else:
                check_image_rect(base, body.image_rect, (canvas.width, canvas.height))
                rects[key] = body.image_rect
        new = data.model_copy(update={"scale": scale, "image_rect": rects})
        save_regions(insp.paths, station, file_id, new)
        state.runtime.bus.publish("production.settings", part=recipe_id)
        return _geometry(state, recipe_id)

    return await _call(work)


@router.get("/api/parts/{recipe_id:path}/image.jpg", response_class=Response)
async def part_image(
    recipe_id: str,
    state: AppState = Depends(get_state),
    max_width: int = Query(4096, ge=64, le=8192),
) -> Response:
    """The part image cut from the live merged canvas (this station's merge adjustments applied)."""
    insp = _insp(state)

    def work() -> bytes:
        recipe = insp.recipe(recipe_id)  # this station's crop
        canvas, missing = state.runtime.calibration.merge(
            recipe.image.calibration_profile, 1.0, fresh=True, part=recipe_id
        )
        if missing:
            raise CalibrationError(f"no frame from {missing}")
        img = make_part_image(canvas, recipe.image)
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


@router.post("/api/parts/{recipe_id:path}/test", response_model=InspectionOut)
async def test_part(
    recipe_id: str,
    request: Request,
    source: Literal["upload", "canvas"] = Query(
        "upload", description="upload: request body is an image (PNG/JPEG); canvas: the live merged canvas"
    ),
    upload_is: Literal["part", "canvas"] = Query(
        "part", description="Is the uploaded image the part or a canvas?"
    ),
    image: bool = Query(True, description="Return the annotated image"),
    state: AppState = Depends(get_state),
) -> InspectionOut:
    """Run a recipe on an image and return the verdict + trace. A sandbox: nothing is stored or signalled."""
    insp = _insp(state)
    body = await request.body() if source == "upload" else b""
    if source == "upload" and not body:
        raise HTTPException(422, "send the image as the request body")
    if len(body) > MAX_UPLOAD:
        raise HTTPException(413, "image too large")

    def work() -> InspectionOut:
        c = insp.compiled(recipe_id)
        if source == "upload":
            img = cv2.imdecode(np.frombuffer(body, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError("cannot decode the image")
            if upload_is == "canvas":
                img = make_part_image(img, c.recipe.image)
        else:
            canvas, missing = state.runtime.calibration.merge(
                c.recipe.image.calibration_profile, 1.0, fresh=True, part=recipe_id
            )
            if missing:
                raise CalibrationError(f"no frame from {missing}")
            img = make_part_image(canvas, c.recipe.image)
        res, annotated = insp.inspect(recipe_id, img, with_image=image)
        out = InspectionOut.model_validate(res.to_json())
        if annotated is not None:
            out.image_jpeg_b64 = base64.b64encode(encode_jpeg(annotated, 85)).decode("ascii")
        return out

    return await _call(work)
