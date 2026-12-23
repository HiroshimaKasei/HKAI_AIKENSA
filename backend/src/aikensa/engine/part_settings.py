"""Machine-local part settings, layered on top of the recipe.

Since 2026-12-10 a production part's values (crop, windows, mm/px, tolerances, 拘束 / 梱包 intervals, result
time) are saved in its part file; this file keeps the 日常点検's crop / windows / scale, and values a PC still
has for a part from before ("leftovers": they apply until moved into the part file or discarded)::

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
      image_quad: { RH: [[505, 1328], [6177, 1328], [6177, 2670], [505, 2670]] }  # variant -> canvas
                                                 # corners TL, TR, BR, BL of a warp-cut part (warp only)
      rotation: { RH: 0.4 }                      # variant -> degrees (+ = clockwise on screen): the crop
                                                 # frame turns around its centre (a tilted template board)
      steps:                                     # a part that comes with the program (日常点検 gauge):
        refine: { margin: 0.12, margin_px: 10 }  # step -> AI values of this PC, all variants (missing =
                                                 # the program's value; conf / imgsz / margin / margin_px)

Crops depend on where the part sits on this station's canvas, so they are local like the calibration (and
a ``git pull`` of the part library never conflicts with them). Every save keeps the previous file in
``history/``.
"""

from __future__ import annotations

import copy
import logging
import shutil
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import cv2
import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict, Field

from aikensa.core.files import replace_file
from aikensa.core.paths import AppPaths
from aikensa.domain.recipe import CountPrompt, ImageSource, Recipe

log = logging.getLogger(__name__)
Rect = tuple[int, int, int, int]
Point = tuple[float, float]
Quad = tuple[Point, Point, Point, Point]  # canvas corners TL, TR, BR, BL of the part image
MAX_ROTATION = 45.0  # degrees a crop frame can be turned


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
    result_hold_s: Annotated[float, Field(ge=0, le=600)] | None = None  # 検査 page, all variants of the file
    pitch: dict[str, dict[str, PitchOverride]] = {}
    scale: dict[str, Annotated[float, Field(gt=0, le=10)]] = {}
    image_rect: dict[str, Rect] = {}
    image_quad: dict[str, Quad] = {}
    rotation: dict[str, Annotated[float, Field(ge=-MAX_ROTATION, le=MAX_ROTATION)]] = {}
    steps: dict[str, dict[str, float | int | None]] = Field(
        {}, description="Built-in part: step id -> this PC's AI values (missing = the program's)"
    )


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
        shutil.copy2(p, hist / f"{file_id}-{stamp}.yaml")  # never missing for a reader
    data = data.model_copy(update={"updated_at": datetime.now().isoformat(timespec="seconds")})
    body = data.model_dump(mode="json", by_alias=True, exclude_none=True)
    body["image_rect"] = {v: list(r) for v, r in data.image_rect.items()}
    body["image_quad"] = {v: [list(p) for p in q] for v, q in data.image_quad.items()}
    body["regions"] = {
        v: {s: list(r) for s, r in steps.items()} for v, steps in data.regions.items() if steps
    }
    tmp = p.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(body, sort_keys=True, allow_unicode=True), encoding="utf-8")
    replace_file(tmp, p)
    return p


# The values of a part that comes with the program (日常点検 gauge) that a PC sets and another PC may take:
# the canvas crop (rectangle or corners) and its rotation, mm/px, the windows of the positions and the
# tolerances (its file is never edited, so they are saved here). They travel together (package ``settings``,
# アセット管理): a window is in pixels of its crop and mm/px was measured on it. The AI values (``steps``: SAM
# border …) belong to this PC's SAM model and stay.
GAUGE_FIELDS = ("image_rect", "image_quad", "rotation", "scale", "regions", "pitch")


def gauge_values(data: PartRegions) -> dict[str, Any]:
    """The gauge values of a PC settings file (empty ones left out: the same as none)."""
    body = data.model_dump(mode="json", include=set(GAUGE_FIELDS), exclude_none=True)
    body["regions"] = {v: steps for v, steps in body.get("regions", {}).items() if steps}
    body["pitch"] = {v: steps for v, steps in body.get("pitch", {}).items() if steps}
    return {k: v for k, v in body.items() if v}


def with_gauge_values(mine: PartRegions, theirs: PartRegions) -> PartRegions:
    """This PC's settings with the gauge values of ``theirs`` (everything else stays this PC's)."""
    return mine.model_copy(update={k: copy.deepcopy(getattr(theirs, k)) for k in GAUGE_FIELDS})


def leftover_fields(data: PartRegions, key: str) -> list[str]:
    """A part's values still on this PC (variant ``key``; 拘束 / 梱包 and result time: the whole file)."""
    out = [a for a in ("scale", "image_rect", "image_quad", "rotation") if key in getattr(data, a)]
    if data.regions.get(key):
        out.append("regions")
    if data.pitch.get(key):
        out.append("pitch")
    if data.operator:
        out.append("operator")
    if data.result_hold_s is not None:
        out.append("result_hold_s")
    return out


def variant_key(recipe_id: str) -> str:
    return recipe_id.partition("/")[2]


SHARED_KEY = "*"  # geometry key of a part file whose variants share one crop (日常点検)


def geometry_key(recipe: Recipe, recipe_id: str) -> str:
    """Key of the scale / canvas crop / rotation of ``recipe_id`` in the PC settings. The positions of a
    日常点検 file (kind: daily_check) are windows of ONE crop, so they share one key: moving the crop on one
    position moves it for all. Every other part keeps a crop per variant."""
    return SHARED_KEY if recipe.kind == "daily_check" else variant_key(recipe_id)


def rect_windows(recipe: Recipe) -> dict[str, Rect]:
    """step id -> roi rectangle [x, y, w, h] (part-image px) of every step that looks at a window."""
    out: dict[str, Rect] = {}
    for s in recipe.pipeline:
        roi = s.params.get("roi")
        if isinstance(roi, dict) and roi.get("rect") is not None:
            out[s.id] = tuple(int(v) for v in roi["rect"])  # type: ignore[assignment]
    return out


def fit_window(rect: Rect, size: tuple[int, int]) -> Rect:
    """A window moved by ``shift`` (keeps its canvas place when the crop moved), then made to fit inside a
    part image of ``size``: shrunk if larger, pushed in if it sticks out."""
    x, y, w, h = (int(v) for v in rect)
    big_w, big_h = size
    w, h = min(w, big_w), min(h, big_h)
    x = min(max(0, x), big_w - w)
    y = min(max(0, y), big_h - h)
    return (x, y, w, h)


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


# steps that look at a crop around each detection of another step, and the value that sizes the crop
_AROUND = {"crop_classify", "clip_keypoint_offset"}


def window_shapes(step_type: str) -> list[str]:
    """The window shapes a step type can be given on the part page: ``full`` (whole part image; only when
    its ``roi`` may be left out), ``strip`` (left / right, ``px`` wide), ``rect`` ([x, y, w, h]); ``around``
    for a crop around each detection (its size / margin); [] = no window to set."""
    from aikensa.engine import steps  # noqa: F401  (registers the core steps)
    from aikensa.engine.registry import STEPS

    if step_type in _AROUND:
        return ["around"]
    st = STEPS.get(step_type)
    field = st.params.model_fields.get("roi") if st else None
    if field is None:
        return []
    return (["full"] if not field.is_required() else []) + ["strip", "rect"]


def window_steps(recipe: Recipe) -> list[dict[str, Any]]:
    """Every step that looks at the part image with a model or a window, and which part of the image:
    ``rect`` (a window [x, y, w, h]), ``strip`` (a left / right strip ``px`` wide), ``around`` (a crop
    around each detection of another step: ``crop_classify`` size / expand, ``clip_keypoint_offset`` margin)
    or ``full``; ``shapes`` = what it can be changed to (``window_shape_values``)."""
    out = []
    for s in recipe.pipeline:
        roi = s.params.get("roi")
        model = s.params.get("model")
        if not isinstance(roi, dict) and model is None:
            continue
        item: dict[str, Any] = {"step": s.id, "step_type": s.step, "model": model, "enabled": s.enabled,
                                "kind": "full", "rect": None, "strip": None, "px": None,
                                "source": None, "shapes": window_shapes(s.step)}  # fmt: skip
        if isinstance(roi, dict):
            item.update(pad=int(roi.get("pad") or 0), pad_value=int(roi.get("pad_value", 255)))
        if isinstance(roi, dict) and roi.get("rect") is not None:
            item.update(kind="rect", rect=tuple(int(v) for v in roi["rect"]))
        elif isinstance(roi, dict) and roi.get("strip") is not None:
            item.update(kind="strip", strip=roi["strip"], px=int(roi.get("px") or 0))
        elif s.step == "crop_classify":
            crop = s.params.get("crop") or {}
            if crop.get("mode", "fixed") == "bbox_expand":
                item.update(kind="around", around="expand", expand=float(crop.get("expand", 0.25)))
            else:
                item.update(kind="around", around="size", px=int(crop.get("size", 128)))
            item.update(source=s.params.get("source"))
        elif s.step == "clip_keypoint_offset":
            item.update(kind="around", around="pad", px=int(s.params.get("pad", 84)),
                        source=s.params.get("source"))  # fmt: skip
        out.append(item)
    return out


def with_window_shape(recipe: Recipe, step_id: str, kind: str, **kw: Any) -> Recipe:
    """The recipe with another window on one step (a test, nothing saved); same checks as a save."""
    values = window_shape_values(recipe, step_id, kind, **kw)
    steps = []
    for s in recipe.pipeline:
        if s.id != step_id:
            steps.append(s)
            continue
        data = s.model_dump()
        for path, value in values.items():
            node, *rest = path[2:]
            keys = [node, *rest]
            cur = data
            for k in keys[:-1]:
                if not isinstance(cur.get(k), dict):
                    cur[k] = {}
                cur = cur[k]
            if value is None:
                cur.pop(keys[-1], None)
            else:
                cur[keys[-1]] = value
        steps.append(type(s).model_validate(data))
    return recipe.model_copy(update={"pipeline": steps})


def window_shape_values(
    recipe: Recipe,
    step_id: str,
    kind: str,
    *,
    strip: str | None = None,
    px: int | None = None,
    rect: Rect | None = None,
    expand: float | None = None,
) -> dict[tuple[str, ...], Any]:
    """The part-file values (``part_edit.set_values``) that give a step this window: the whole part image, a
    left / right strip ``px`` wide, a rectangle, or (``around``) the crop size / margin around each detection.
    The window's padding is kept."""
    step = next((s for s in recipe.pipeline if s.id == step_id), None)
    if step is None:
        raise KeyError(f"step '{step_id}' not found in {recipe.id}")
    shapes = window_shapes(step.step)
    if kind not in shapes:
        allowed = ", ".join(shapes) or "none"
        raise ValueError(
            f"step '{step_id}' ({step.step}) cannot have a '{kind}' window (possible: {allowed})"
        )
    base: tuple[str, ...] = ("steps", step_id)
    if kind == "around":
        if step.step == "clip_keypoint_offset":
            if px is None or not 0 <= px <= 2048:
                raise ValueError("the margin around each detection is 0 .. 2048 px")
            return {(*base, "pad"): int(px)}
        crop = step.params.get("crop") or {}
        if crop.get("mode", "fixed") == "bbox_expand":
            if expand is None or not 0 <= expand <= 3:
                raise ValueError("the margin around each box is 0 .. 3 (fraction of the box)")
            return {(*base, "crop", "expand"): float(expand)}
        if px is None or not 8 <= px <= 2048:
            raise ValueError("the crop around each detection is 8 .. 2048 px")
        return {(*base, "crop", "size"): int(px)}
    roi = step.params.get("roi")
    # the padding stays; the whole roi is written at once (shape keys first, as in a hand-written file)
    keep = {k: roi[k] for k in ("pad", "pad_value") if isinstance(roi, dict) and k in roi}
    r = (*base, "roi")
    size = part_image_size(recipe)
    if kind == "full":  # an roi with only its padding = the whole image, padded
        return {r: keep or None}
    if kind == "strip":
        if strip not in ("left", "right"):
            raise ValueError("a strip is 'left' or 'right'")
        if px is None or px <= 0 or (size and px > size[0]):
            raise ValueError(f"strip width {px}: 1 .. {size[0] if size else '?'} px (the part image width)")
        return {r: {"strip": strip, "px": int(px), **keep}}
    if rect is None:
        raise ValueError("a rectangle needs [x, y, w, h]")
    x, y, w, h = rect
    if w <= 0 or h <= 0 or x < 0 or y < 0:
        raise ValueError(f"window {list(rect)}: x, y must be >= 0 and width, height > 0")
    if size and (x + w > size[0] or y + h > size[1]):
        raise ValueError(f"window {list(rect)} goes outside the {size[0]}x{size[1]} part image")
    return {r: {"rect": [int(v) for v in rect], **keep}}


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


def warp_quad(src: ImageSource) -> Quad | None:
    """Canvas corners (TL, TR, BR, BL) of a warp-cut part image; None for a rectangle."""
    if src.warp is None or src.size is None:
        return None
    w, h = src.size
    out = np.array([[[0, 0], [w, 0], [w, h], [0, h]]], np.float64)
    pts = cv2.perspectiveTransform(out, np.linalg.inv(np.asarray(src.warp, np.float64)))[0]
    return tuple((round(float(x), 2), round(float(y), 2)) for x, y in pts)  # type: ignore[return-value]


def rect_quad(rect: Rect) -> Quad:
    x, y, w, h = rect
    return ((x, y), (x + w, y), (x + w, y + h), (x, y + h))


def quad_rect(quad: Quad, tol: float = 0.5) -> Rect | None:
    """The rectangle a quad is, when its sides are parallel to the canvas (else None)."""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = quad
    if max(abs(y0 - y1), abs(x1 - x2), abs(y2 - y3), abs(x3 - x0)) > tol:
        return None
    return (round(x0), round(y0), round(x1 - x0), round(y3 - y0))


def rotate_quad(quad: Quad, degrees: float) -> Quad:
    """The quad turned around its centre (+ = clockwise on screen: image y points down)."""
    if not degrees:
        return quad
    a = np.deg2rad(degrees)
    c, s = float(np.cos(a)), float(np.sin(a))
    cx = sum(p[0] for p in quad) / 4
    cy = sum(p[1] for p in quad) / 4
    return tuple((cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in quad)  # type: ignore[return-value]


def quad_warp(quad: Quad, size: tuple[int, int]) -> list[list[float]]:
    w, h = size
    dst = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    return cv2.getPerspectiveTransform(np.float32(quad), dst).tolist()  # type: ignore[no-any-return]


def quad_size(quad: Quad, old_quad: Quad, old_size: tuple[int, int]) -> tuple[int, int]:
    """Part image size for new corners at the same scale (mm per px) as before: each side grows / shrinks with
    the mean length of its two edges on the canvas (top + bottom: width, left + right: height)."""

    def d(a: tuple[float, float], b: tuple[float, float]) -> float:
        return float(np.hypot(a[0] - b[0], a[1] - b[1]))

    tl, tr, br, bl = quad
    otl, otr, obr, obl = old_quad
    w = old_size[0] * (d(tl, tr) + d(bl, br)) / max(d(otl, otr) + d(obl, obr), 1e-9)
    h = old_size[1] * (d(tl, bl) + d(tr, br)) / max(d(otl, obl) + d(otr, obr), 1e-9)
    return max(8, round(w)), max(8, round(h))


def windows_outside(recipe: Recipe, size: tuple[int, int]) -> list[str]:
    """Steps whose window (roi.rect) would not fit a part image of ``size``."""
    return [
        s["step"]
        for s in rect_steps(recipe)
        if s["rect"][0] + s["rect"][2] > size[0] or s["rect"][1] + s["rect"][3] > size[1]
    ]


def check_image_quad(recipe: Recipe, quad: Quad, canvas: tuple[int, int] | None = None) -> None:
    if recipe.image.warp is None:
        raise ValueError(f"{recipe.id} is cut from the canvas with a rectangle, not a warp")
    pts = np.asarray(quad, np.float64)
    if pts.shape != (4, 2) or not np.isfinite(pts).all():
        raise ValueError("a 4-corner crop needs 4 points [x, y]")
    if canvas and (
        pts.min() < -0.5 or (pts[:, 0] > canvas[0] + 0.5).any() or (pts[:, 1] > canvas[1] + 0.5).any()
    ):
        raise ValueError(f"4-corner crop goes outside the {canvas[0]}x{canvas[1]} canvas")
    if not cv2.isContourConvex(pts.astype(np.float32)) or cv2.contourArea(pts.astype(np.float32)) < 16:
        raise ValueError("4-corner crop must be a convex quadrilateral (corners TL, TR, BR, BL)")


def apply_geometry(
    recipe: Recipe,
    mm_per_px: float | None,
    rect: Rect | None,
    quad: Quad | None = None,
    rotation: float | None = None,
) -> Recipe:
    """The recipe with this station's scale (mm per pixel) and canvas crop: a rectangle for a recipe cut
    with a rectangle, 4 corners for one cut with a warp (the part image size stays the part file's), then
    the crop frame turned by ``rotation`` degrees (a turned rectangle is cut with a warp of the same size,
    so mm per pixel does not change). A crop of the other kind is ignored."""
    upd: dict[str, Any] = {}
    if mm_per_px is not None:
        upd["mm_per_px"] = mm_per_px
    image = recipe.image
    if rect is not None and image.rect is not None:
        image = image.model_copy(update={"rect": tuple(int(v) for v in rect)})
    if quad is not None and image.warp is not None and image.size is not None:
        image = image.model_copy(update={"warp": quad_warp(quad, (int(image.size[0]), int(image.size[1])))})
    if rotation is not None:
        image = image.model_copy(update={"rotation": float(rotation)})
    if image is not recipe.image:
        upd["image"] = image
    return recipe.model_copy(update=upd) if upd else recipe


def check_tolerances(values: Tolerances, n: int, what: str) -> None:
    if len(values) != n:
        raise ValueError(f"{what}: {len(values)} values, but the pitch table has {n}")
    if any(not (0 <= v <= 1000) for v in values):
        raise ValueError(f"{what}: every tolerance must be between 0 and 1000 mm")


def apply_pitch(recipe: Recipe, ov: dict[str, PitchOverride]) -> Recipe:
    """The recipe with this station's tolerances (steps that are gone or not tolerance checks are ignored, and
    so is a list whose length no longer fits the part file's nominal values, e.g. after a clip was added)."""
    if not ov:
        return recipe
    steps = []
    for s in recipe.pipeline:
        o = ov.get(s.id)
        if o is not None and s.step == "tolerance_check" and not o.empty():
            data = s.model_dump()
            spec = data.get("spec")
            n = len(recipe.spec.get(spec, [])) if isinstance(spec, str) else len(spec or [])
            for k in PITCH_FIELDS:
                v = getattr(o, k)
                if v is not None and len(v) != n:
                    return _without_pitch_override(recipe, s.id, ov)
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


def _without_pitch_override(recipe: Recipe, sid: str, ov: dict[str, PitchOverride]) -> Recipe:
    """A leftover that no longer fits is ignored as a whole (never half applied)."""
    log.warning("%s: this PC's old tolerances of %s no longer fit the part file; ignored", recipe.id, sid)
    return apply_pitch(recipe, {k: v for k, v in ov.items() if k != sid})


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
