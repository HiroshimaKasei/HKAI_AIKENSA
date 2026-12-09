"""Machine-local part settings set from the UI: crop rectangles (e.g. the 型部 / katabu crop) per variant.

The part file (``config/parts/...``) holds the default; an engineer adjusts a crop on the Settings page and
the value is stored for this station only, layered on top of the recipe::

    data/settings/<station>/parts/<file id>.yaml
      schema: 1
      regions:
        RH: { katabu_det: [5350, 70, 480, 240] }   # variant ("" = part without variants) -> step -> rect
        LH: { katabu_det: [560, 70, 480, 240] }
      operator:                                  # 拘束 / 梱包 prompts, all variants of the file
        bundle: { every: 10 }                    # 0 = off; no entry = the part file's value
        pack: { every: 150, reset_count: true }
      pitch:                                     # variant -> tolerance check step -> tolerances
        RH: { pitch_ok: { tol: [3.0, 1.7, ...], display_tol: [3.0, 1.5, ...] } }   # missing = the part file's
        LH: { pitch_ok: { tol: [1.0, ...], tol_minus: [0.5, ...] } }            # asymmetric: +1.0 / -0.5
      scale: { RH: 0.1601 }                      # variant -> mm per part-image pixel (missing = part file's)
      image_rect: { 1_LEFT: [880, 1500, 1600, 1000] }  # variant -> canvas crop [x, y, w, h] (rect only)

Crops depend on where the part sits on this station's canvas, so they are local like the calibration (and
a ``git pull`` of the part library never conflicts with them). Every save keeps the previous file in
``history/``.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from aikensa.core.paths import AppPaths
from aikensa.domain.recipe import CountPrompt, Recipe

Rect = tuple[int, int, int, int]


class PromptOverride(BaseModel):
    """This station's 拘束 / 梱包 interval for a part (``every`` 0 = no prompt)."""

    model_config = ConfigDict(extra="forbid")

    every: int = Field(ge=0, le=100_000)
    reset_count: bool | None = Field(None, description="None = the part file's value (pack: reset the lot)")


PROMPT_KINDS = ("bundle", "pack")
Tolerances = list[float]


PITCH_FIELDS = ("tol", "tol_minus", "display_tol", "display_tol_minus")


class PitchOverride(BaseModel):
    """This station's tolerances for a tolerance check: ``tol`` decides OK / NG, ``display_tol`` is only
    what the operator sees (pitch table, kekka image). None = the part file's value."""

    model_config = ConfigDict(extra="forbid")

    tol: Tolerances | None = None
    tol_minus: Tolerances | None = Field(None, description="- side when it differs from tol (asymmetric)")
    display_tol: Tolerances | None = None
    display_tol_minus: Tolerances | None = None

    def empty(self) -> bool:
        return all(getattr(self, k) is None for k in PITCH_FIELDS)


class PartRegions(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_: int = Field(1, alias="schema")
    updated_at: str | None = None
    regions: dict[str, dict[str, Rect]] = {}
    operator: dict[Literal["bundle", "pack"], PromptOverride] = {}
    pitch: dict[str, dict[str, PitchOverride]] = {}
    scale: dict[str, Annotated[float, Field(gt=0, le=10)]] = {}
    image_rect: dict[str, Rect] = {}


def regions_path(paths: AppPaths, station: str, file_id: str) -> Path:
    return paths.settings_dir / station / "parts" / f"{file_id}.yaml"


def load_regions(paths: AppPaths, station: str | None, file_id: str) -> PartRegions:
    if station is None:
        return PartRegions()
    p = regions_path(paths, station, file_id)
    if not p.is_file():
        return PartRegions()
    return PartRegions.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")) or {})


def save_regions(paths: AppPaths, station: str, file_id: str, data: PartRegions) -> Path:
    p = regions_path(paths, station, file_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    if p.is_file():
        hist = p.parent / "history"
        hist.mkdir(exist_ok=True)
        os.replace(p, hist / f"{file_id}-{stamp}.yaml")
    data = data.model_copy(update={"updated_at": datetime.now().isoformat(timespec="seconds")})
    body = data.model_dump(mode="json", by_alias=True, exclude_none=True)
    body["image_rect"] = {v: list(r) for v, r in data.image_rect.items()}
    body["regions"] = {
        v: {s: list(r) for s, r in steps.items()} for v, steps in data.regions.items() if steps
    }
    tmp = p.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(body, sort_keys=True, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, p)
    return p


def variant_key(recipe_id: str) -> str:
    return recipe_id.partition("/")[2]


def part_image_size(recipe: Recipe) -> tuple[int, int] | None:
    src = recipe.image
    if src.rect is not None:
        return int(src.rect[2]), int(src.rect[3])
    if src.size is not None:
        return int(src.size[0]), int(src.size[1])
    return None


def rect_steps(recipe: Recipe) -> list[dict[str, Any]]:
    """Steps that look at a rectangle of the part image (``roi: {rect: [x, y, w, h]}``)."""
    out = []
    for s in recipe.pipeline:
        roi = s.params.get("roi")
        if isinstance(roi, dict) and roi.get("rect") is not None:
            out.append(
                {
                    "step": s.id,
                    "step_type": s.step,
                    "model": s.params.get("model"),
                    "enabled": s.enabled,
                    "rect": tuple(int(v) for v in roi["rect"]),
                }
            )
    return out


def check_rect(recipe: Recipe, step_id: str, rect: Rect) -> None:
    if step_id not in {s["step"] for s in rect_steps(recipe)}:
        raise KeyError(f"step '{step_id}' has no rectangle crop in {recipe.id}")
    x, y, w, h = rect
    if w <= 0 or h <= 0 or x < 0 or y < 0:
        raise ValueError(f"crop {list(rect)}: x, y must be >= 0 and width, height > 0")
    size = part_image_size(recipe)
    if size and (x + w > size[0] or y + h > size[1]):
        raise ValueError(f"crop {list(rect)} goes outside the {size[0]}x{size[1]} part image")


def apply_regions(recipe: Recipe, rects: dict[str, Rect]) -> Recipe:
    """The recipe with this station's crop rectangles (unknown steps are ignored: the part file changed)."""
    if not rects:
        return recipe
    steps = []
    for s in recipe.pipeline:
        roi = s.params.get("roi")
        if s.id in rects and isinstance(roi, dict) and roi.get("rect") is not None:
            data = s.model_dump()
            data["roi"] = {**roi, "rect": list(rects[s.id])}
            steps.append(type(s).model_validate(data))
        else:
            steps.append(s)
    return recipe.model_copy(update={"pipeline": steps})


def check_image_rect(recipe: Recipe, rect: Rect, canvas: tuple[int, int] | None = None) -> None:
    if recipe.image.rect is None:
        raise ValueError(f"{recipe.id} is cut from the canvas with a warp, not a rectangle")
    x, y, w, h = rect
    if w <= 0 or h <= 0 or x < 0 or y < 0:
        raise ValueError(f"image rect {list(rect)}: x, y must be >= 0 and width, height > 0")
    if canvas and (x + w > canvas[0] or y + h > canvas[1]):
        raise ValueError(f"image rect {list(rect)} goes outside the {canvas[0]}x{canvas[1]} canvas")


def apply_geometry(recipe: Recipe, mm_per_px: float | None, rect: Rect | None) -> Recipe:
    """The recipe with this station's scale (mm per pixel) and canvas crop (only for a recipe cut with a
    rectangle; a rectangle for a warp recipe is ignored)."""
    upd: dict[str, Any] = {}
    if mm_per_px is not None:
        upd["mm_per_px"] = mm_per_px
    if rect is not None and recipe.image.rect is not None:
        upd["image"] = recipe.image.model_copy(update={"rect": tuple(int(v) for v in rect)})
    return recipe.model_copy(update=upd) if upd else recipe


def check_tolerances(values: Tolerances, n: int, what: str) -> None:
    if len(values) != n:
        raise ValueError(f"{what}: {len(values)} values, but the pitch table has {n}")
    if any(not (0 <= v <= 1000) for v in values):
        raise ValueError(f"{what}: every tolerance must be between 0 and 1000 mm")


def apply_pitch(recipe: Recipe, ov: dict[str, PitchOverride]) -> Recipe:
    """The recipe with this station's tolerances (steps that are gone or not tolerance checks are ignored)."""
    if not ov:
        return recipe
    steps = []
    for s in recipe.pipeline:
        o = ov.get(s.id)
        if o is not None and s.step == "tolerance_check" and not o.empty():
            data = s.model_dump()
            for k in PITCH_FIELDS:
                v = getattr(o, k)
                if v is not None:
                    data[k] = list(v)
            # a symmetric + side set on this PC without its own - side: symmetric (not the file's - side)
            if o.tol is not None and o.tol_minus is None:
                data["tol_minus"] = None
            if o.display_tol is not None and o.display_tol_minus is None:
                data["display_tol_minus"] = None
            steps.append(type(s).model_validate(data))
        else:
            steps.append(s)
    return recipe.model_copy(update={"pipeline": steps})


def apply_operator(recipe: Recipe, ov: dict[str, PromptOverride]) -> Recipe:
    """The recipe with this station's 拘束 / 梱包 intervals (text and sound stay the part file's)."""
    if not ov:
        return recipe
    op = recipe.operator
    upd: dict[str, CountPrompt | None] = {}
    for kind, o in ov.items():
        cur: CountPrompt | None = getattr(op, kind)
        if o.every == 0:
            upd[kind] = None
            continue
        reset = o.reset_count if o.reset_count is not None else (cur.reset_count if cur else False)
        upd[kind] = (cur or CountPrompt(every=o.every)).model_copy(
            update={"every": o.every, "reset_count": reset}
        )
    return recipe.model_copy(update={"operator": op.model_copy(update=upd)})
