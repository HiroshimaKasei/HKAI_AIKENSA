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

Crops depend on where the part sits on this station's canvas, so they are local like the calibration (and
a ``git pull`` of the part library never conflicts with them). Every save keeps the previous file in
``history/``.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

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


class PartRegions(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_: int = Field(1, alias="schema")
    updated_at: str | None = None
    regions: dict[str, dict[str, Rect]] = {}
    operator: dict[Literal["bundle", "pack"], PromptOverride] = {}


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
