"""Inference settings of a part's AI steps: model input size and confidence threshold.

Every step that runs a model has its own values in the part file (``imgsz`` / ``image_size`` for SAHI, and
``conf`` / ``min_confidence`` for a classifier). They belong to the model + part, not to a PC, so they live in
the part file (every station that uses it). The 検出ビューア tries values without saving (``apply_values``),
then ``part_edit.set_step_values`` writes them (backup + undo like the nominal values).
"""

from __future__ import annotations

from typing import Any

from aikensa.domain.recipe import Recipe
from aikensa.engine.registry import STEPS
from aikensa.engine.runner import CompiledRecipe

CONF_KEYS = ("conf", "min_confidence")
SIZE_KEYS = ("imgsz", "image_size")
MIN_SIZE, MAX_SIZE, SIZE_STEP = 32, 4096, 32


def keys_of(step_type: str) -> tuple[str | None, str | None]:
    """(confidence key, image size key) of a step type; (None, None) when it runs no model."""
    st = STEPS.get(step_type)
    if st is None or "model" not in st.params.model_fields:
        return None, None
    fields = st.params.model_fields
    conf = next((k for k in CONF_KEYS if k in fields), None)
    return conf, next((k for k in SIZE_KEYS if k in fields), None)


def inference_steps(c: CompiledRecipe) -> list[dict[str, Any]]:
    """The model steps of a compiled recipe with their current values."""
    out = []
    for s in c.steps:
        ck, sk = keys_of(s.type.name)
        if ck is None and sk is None:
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
            }
        )
    return out


def check_values(step_type: str, values: dict[str, Any]) -> dict[str, Any]:
    """Only this step type's confidence / size keys, with valid values. Raises ValueError."""
    ck, sk = keys_of(step_type)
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
