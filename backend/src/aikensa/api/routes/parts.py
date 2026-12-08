"""Part recipes, step catalogue, model aliases, "test on image" (never touches PLC / counters / results)."""

from __future__ import annotations

import base64
import re
import uuid
from collections.abc import Callable
from typing import Literal, TypeVar

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from aikensa.api.deps import AppState, get_state
from aikensa.api.schemas import (
    AliasDetailOut,
    AssignIn,
    AssignOut,
    InspectionOut,
    ModelAliasOut,
    ModelDetailOut,
    ModelInfoOut,
    PartModelsOut,
    PartOperatorIn,
    PartOperatorOut,
    PartRegionsOut,
    RecipeDetailOut,
    RecipeInfoOut,
    RegionIn,
    StepTypeOut,
)
from aikensa.calibration.service import CalibrationError
from aikensa.engine.library import Inspector
from aikensa.engine.model_assign import check_assignment
from aikensa.engine.model_check import part_model_report
from aikensa.engine.part_image import make_part_image
from aikensa.engine.part_settings import (
    PromptOverride,
    check_rect,
    load_regions,
    rect_steps,
    regions_path,
    save_regions,
    variant_key,
)
from aikensa.engine.registry import catalogue
from aikensa.engine.runner import RecipeError
from aikensa.imageio import encode_jpeg
from aikensa.inference.backend import BackendUnavailable
from aikensa.inference.checkpoint import CheckpointError, checkpoint_info
from aikensa.inference.registry import ModelEntry, ModelRegistry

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


@router.get("/api/parts/{recipe_id:path}/image.jpg", response_class=Response)
async def part_image(
    recipe_id: str,
    state: AppState = Depends(get_state),
    max_width: int = Query(4096, ge=64, le=8192),
) -> Response:
    """The part image cut from the live merged canvas (this station's merge adjustments applied)."""
    insp = _insp(state)

    def work() -> bytes:
        recipe = insp.library.recipe(recipe_id)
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
