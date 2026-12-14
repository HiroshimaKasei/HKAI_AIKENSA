"""Inference settings of a part's AI steps: model input size and confidence threshold.

Every step that runs a model has its own values in the part file (``imgsz`` / ``image_size`` for SAHI,
``conf`` / ``min_confidence`` for a classifier; a ``sam_refine`` step: how much larger the detection box
is before it goes to SAM, ``margin_px`` + ``margin`` = part of the box size). They belong to the model +
part, not to a PC, so they live in the part file (every station that uses it). The 検出ビューア tries values
without saving (``apply_values``), then ``part_edit.set_step_values`` writes them (backup + undo like the
nominal values).
"""

from __future__ import annotations

import logging
from typing import Any

from aikensa.domain.recipe import Recipe
from aikensa.engine.registry import STEPS
from aikensa.engine.runner import CompiledRecipe

log = logging.getLogger(__name__)
CONF_KEYS = ("conf", "min_confidence")
SIZE_KEYS = ("imgsz", "image_size")
MIN_SIZE, MAX_SIZE, SIZE_STEP = 32, 4096, 32
EXPAND_KEYS = ("margin_px", "margin")  # sam_refine: the detection box is made larger by these
MAX_MARGIN_PX, MAX_MARGIN = 500, 2.0  # = SamRefineParams limits


def keys_of(step_type: str) -> tuple[str | None, str | None]:
    """(confidence key, image size key) of a step type; (None, None) when it runs no model."""
    st = STEPS.get(step_type)
    if st is None or "model" not in st.params.model_fields:
        return None, None
    fields = st.params.model_fields
    conf = next((k for k in CONF_KEYS if k in fields), None)
    return conf, next((k for k in SIZE_KEYS if k in fields), None)


def expand_keys(step_type: str) -> tuple[str, ...]:
    """The box expansion keys a model step has (a sam_refine step: margin_px, margin)."""
    st = STEPS.get(step_type)
    if st is None or "model" not in st.params.model_fields:
        return ()
    return tuple(k for k in EXPAND_KEYS if k in st.params.model_fields)


def has_values(step_type: str) -> bool:
    return keys_of(step_type) != (None, None) or bool(expand_keys(step_type))


def inference_steps(c: CompiledRecipe) -> list[dict[str, Any]]:
    """The model steps of a compiled recipe with their current values."""
    out = []
    for s in c.steps:
        ck, sk = keys_of(s.type.name)
        ek = expand_keys(s.type.name)
        if ck is None and sk is None and not ek:
            continue
        p = s.params
        out.append(
            {
                "step": s.cfg.id,
                "type": s.type.name,
                "label": s.cfg.label,
                "enabled": s.cfg.enabled,
                "note": s.cfg.note,
                "model": getattr(p, "model", None),
                "conf_key": ck,
                "conf": getattr(p, ck) if ck else None,
                "conf_default": type(p).model_fields[ck].default if ck else None,
                "size_key": sk,
                "imgsz": getattr(p, sk) if sk else None,
                "slice": list(p.slice) if hasattr(p, "slice") else None,  # SAHI tile [h, w]
                "expand_keys": list(ek),
                "margin_px": getattr(p, "margin_px", None) if "margin_px" in ek else None,
                "margin": getattr(p, "margin", None) if "margin" in ek else None,
            }
        )
    return out


def check_values(step_type: str, values: dict[str, Any]) -> dict[str, Any]:
    """Only this step type's confidence / size / box expansion keys, with valid values. Raises ValueError."""
    ck, sk = keys_of(step_type)
    ek = expand_keys(step_type)
    out: dict[str, Any] = {}
    for k, v in values.items():
        if k in ("conf", "confidence") and ck:
            if v is None or not 0 <= float(v) <= 1:
                raise ValueError("confidence must be between 0 and 1")
            out[ck] = round(float(v), 4)
        elif k in ("imgsz", "image_size") and sk:
            if v is not None:
                v = int(v)
                if not MIN_SIZE <= v <= MAX_SIZE:  # ultralytics rounds up to a multiple of 32 itself
                    raise ValueError(f"image size: from {MIN_SIZE} to {MAX_SIZE} px")
            out[sk] = v
        elif k == "margin_px" and k in ek:
            if v is None or not 0 <= float(v) <= MAX_MARGIN_PX or float(v) != int(float(v)):
                raise ValueError(f"box expansion: a whole number of pixels from 0 to {MAX_MARGIN_PX}")
            out[k] = int(float(v))
        elif k == "margin" and k in ek:
            if v is None or not 0 <= float(v) <= MAX_MARGIN:
                raise ValueError(f"box expansion: from 0 to {MAX_MARGIN:g} (part of the box size)")
            out[k] = round(float(v), 4)
        else:
            raise ValueError(f"'{k}' cannot be set on a {step_type} step")
    return out


def apply_values(recipe: Recipe, values: dict[str, dict[str, Any]]) -> Recipe:
    """The recipe with trial values per step id (``{step: {conf, imgsz}}``), for a run that saves nothing."""
    if not values:
        return recipe
    known = {s.id for s in recipe.pipeline}
    unknown = sorted(set(values) - known)
    if unknown:
        raise ValueError(f"unknown steps: {unknown}")
    steps = []
    for s in recipe.pipeline:
        if s.id in values:
            data = s.model_dump()
            data.update(check_values(s.step, values[s.id]))
            steps.append(type(s).model_validate(data))
        else:
            steps.append(s)
    return recipe.model_copy(update={"pipeline": steps})


def own_keys(step_type: str) -> tuple[str, ...]:
    """The step's own parameter names these settings change (e.g. conf, imgsz, margin_px, margin)."""
    ck, sk = keys_of(step_type)
    return tuple(k for k in (ck, sk) if k) + expand_keys(step_type)


def step_values(recipe: Recipe, step_id: str) -> dict[str, Any]:
    """The values (``own_keys``) a step runs with, defaults included (e.g. the program's values of a part that
    comes with the program, before this PC's own)."""
    s = next(s for s in recipe.pipeline if s.id == step_id)
    st = STEPS.get(s.step)
    if st is None:
        return {}
    p = st.params.model_validate(s.params)
    return {k: getattr(p, k) for k in own_keys(s.step)}


def apply_local(recipe: Recipe, values: dict[str, dict[str, Any]]) -> Recipe:
    """The recipe with a PC's saved values (``{step: {param: value}}``, parameter names as in the part file:
    a part that comes with the program keeps them in the PC's settings). Steps that are gone, keys that are
    not inference values and values the step refuses are left out (logged), never a failed inspection."""
    steps = []
    for s in recipe.pipeline:
        own = {k: v for k, v in (values.get(s.id) or {}).items() if k in own_keys(s.step)}
        if own:
            data = s.model_dump()
            data.update(own)
            try:
                s = type(s).model_validate(data)
            except ValueError as exc:
                log.warning("%s step %s: this PC's values %s not used: %s", recipe.id, s.id, own, exc)
        steps.append(s)
    return recipe.model_copy(update={"pipeline": steps})
