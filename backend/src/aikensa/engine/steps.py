"""Core recipe steps.

Legacy-parity notes (docs/LEGACY_NOTES.md): pitch centres can be ``trunc`` (legacy ``int()``), distances are
``math.sqrt`` like legacy ``calclength``, and rounding is Python ``round(x, 1)`` (round-half-even on doubles),
applied after the total is summed from unrounded values.
"""

from __future__ import annotations

import itertools
import math
from typing import Annotated, Any, Literal

import cv2
import numpy as np
from pydantic import Field, model_validator

from aikensa.domain.recipe import Recipe
from aikensa.engine.regions import Region, RegionImage, cut, square_crop
from aikensa.engine.registry import (
    ClassKey,
    ModelName,
    RunContext,
    SpecClasses,
    SpecValues,
    StepError,
    StepParams,
    StepRef,
    register,
)
from aikensa.engine.types import (
    Check,
    Classified,
    ClassifiedItem,
    Detection,
    Detections,
    MarkingFound,
    Measurements,
    Point,
    PointValue,
    Presence,
    SamShape,
    Scalar,
    final_outcome,
)
from aikensa.inference.backend import SliceParams

Outcome = Literal["OK", "NG"]


def _matches(d: Detection, keys: list[ClassKey]) -> bool:
    return any((d.cls == k) if isinstance(k, int) else (d.name == k) for k in keys)


def _detections(ctx: RunContext, step_id: str) -> list[Detection]:
    out = ctx.output(step_id)
    if not isinstance(out, Detections):
        raise StepError(f"step '{step_id}' does not produce detections")
    return out.items


def _point(ctx: RunContext, step_id: str) -> Point | None:
    out = ctx.output(step_id)
    if not isinstance(out, PointValue):
        raise StepError(f"step '{step_id}' does not produce a point")
    return out.point


# ================================================================================================
# Inference
# ================================================================================================
class DetectSahiParams(StepParams):
    model: ModelName
    roi: Region | None = None
    slice: tuple[int, int] = Field(description="Slice [height, width] px")
    overlap: tuple[float, float] = Field((0.0, 0.2), description="Overlap ratio [height, width]")
    conf: float = Field(0.5, ge=0, le=1)
    image_size: int | None = Field(None, description="Model input size; empty = the checkpoint's own")
    postprocess: Literal["GREEDYNMM", "NMM", "NMS", "LSNMS"] = "GREEDYNMM"
    match_metric: Literal["IOS", "IOU"] = "IOS"
    match_threshold: float = Field(0.2, ge=0, le=1)
    class_agnostic: bool = True
    standard_pred: bool = Field(False, description="Also run once on the whole (resized) image")


@register("detect_sahi", DetectSahiParams, "inference", "Sliced YOLO detection (SAHI) for long parts")
def detect_sahi(ctx: RunContext, p: DetectSahiParams) -> Detections:
    r = cut(ctx.image, p.roi)
    params = SliceParams(
        slice_hw=p.slice, overlap_hw=p.overlap, image_size=p.image_size, postprocess=p.postprocess,
        match_metric=p.match_metric, match_threshold=p.match_threshold, class_agnostic=p.class_agnostic,
        standard_pred=p.standard_pred,
    )  # fmt: skip
    dets = ctx.need_backend().detect_sliced(ctx.model(p.model), r.image, conf=p.conf, params=params)
    return Detections([d.shifted(r.dx, r.dy) for d in dets])


class DetectYoloParams(StepParams):
    model: ModelName
    roi: Region | None = None
    conf: float = Field(0.25, ge=0, le=1)
    iou: float | None = Field(None, ge=0, le=1, description="NMS IoU; empty = ultralytics default (0.7)")
    imgsz: int | None = None
    max_det: int | None = Field(None, ge=1)


@register("detect_yolo", DetectYoloParams, "inference", "YOLO detection on the image or a region")
def detect_yolo(ctx: RunContext, p: DetectYoloParams) -> Detections:
    r = cut(ctx.image, p.roi)
    dets = ctx.need_backend().detect(
        ctx.model(p.model), r.image, conf=p.conf, iou=p.iou, imgsz=p.imgsz, max_det=p.max_det
    )
    return Detections([d.shifted(r.dx, r.dy) for d in dets])


class SamRefineParams(StepParams):
    source: StepRef = Field(description="Detections to refine (e.g. the gauge box found by YOLO)")
    model: ModelName = Field(description="A SAM model (task: sam), e.g. SAM 2 tiny / base")
    margin: float = Field(
        0.1, ge=0, le=2,
        description="The box given to SAM is the detection box made larger by this part of its width / "
        "height on every side (a YOLO box may cut the ends off)",
    )  # fmt: skip
    margin_px: int = Field(8, ge=0, le=500, description="… plus this many pixels on every side")
    context: float = Field(
        0.25, ge=0, le=4,
        description="SAM looks at a crop around the enlarged box, this part of its size larger on every "
        "side: the object fills most of SAM's 1024 px input, so its outline keeps the image's own resolution",
    )  # fmt: skip
    measure: Literal["rotated", "box"] = Field(
        "rotated",
        description="rotated = length / width of the smallest rotated rectangle around the mask (a slightly "
        "tilted gauge keeps its true length); box = the mask's upright bounding box",
    )
    max_change: float = Field(
        0.3,
        gt=0,
        le=5,
        description="A mask whose length differs from the detection box by more than this part of it is not "
        "used (SAM outlined something else): that detection is dropped, never measured from the YOLO box",
    )


@register(
    "sam_refine", SamRefineParams, "inference",
    "Exact outline of each detection with SAM (box prompt): YOLO finds it, SAM measures it",
)  # fmt: skip
def sam_refine(ctx: RunContext, p: SamRefineParams) -> Detections:
    """Two-step detection: each detection box (enlarged by ``margin``) is the prompt of a SAM model that runs
    on a crop around it; the box is replaced by the extent of the largest piece of the mask (``measure``). The
    result is a box with the same class / confidence, so ``span`` / ``count_check`` work on it unchanged. A
    detection without a usable mask is dropped (an ``empty(...)`` verdict rule reports it)."""
    model = ctx.model(p.model)
    if model.task != "sam":
        raise StepError(f"model '{p.model}' is a {model.task} model, not a SAM model (task: sam)")
    dets = _detections(ctx, p.source)
    H, W = ctx.image.shape[:2]
    out: list[Detection] = []
    shapes: list[SamShape] = []
    for d in dets:
        mx, my = d.w * p.margin + p.margin_px, d.h * p.margin + p.margin_px
        bx1, by1 = max(0.0, d.x1 - mx), max(0.0, d.y1 - my)
        bx2, by2 = min(float(W), d.x2 + mx), min(float(H), d.y2 + my)
        cx_, cy_ = (bx2 - bx1) * p.context, (by2 - by1) * p.context
        x0, y0 = max(0, int(bx1 - cx_)), max(0, int(by1 - cy_))
        x1, y1 = min(W, math.ceil(bx2 + cx_)), min(H, math.ceil(by2 + cy_))
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        crop = ctx.image[y0:y1, x0:x1]
        masks = ctx.need_backend().segment_boxes(model, crop, [(bx1 - x0, by1 - y0, bx2 - x0, by2 - y0)])
        r = _mask_extent(masks[0] if masks else None, p.measure)
        prompt = (bx1, by1, bx2, by2)
        if r is None:
            shapes.append(SamShape(prompt, used=False))
            continue
        cx, cy, length, width, outline, corners = r
        shape = SamShape(
            prompt,
            tuple((x + x0, y + y0) for x, y in outline),
            tuple((x + x0, y + y0) for x, y in corners),
        )
        if abs(length - max(d.w, d.h)) > p.max_change * max(d.w, d.h):
            shapes.append(SamShape(shape.prompt, shape.outline, shape.rect, used=False))
            continue
        shapes.append(shape)
        cx, cy = cx + x0, cy + y0
        if d.h > d.w:  # an upright object: the long side is its height
            length, width = width, length
        out.append(
            Detection(
                cx - length / 2,
                cy - width / 2,
                cx + length / 2,
                cy + width / 2,
                d.cls,
                d.name,
                d.conf,
                cx,
                cy,
            )
        )
    return Detections(out, sam=shapes)


Pts = tuple[tuple[float, float], ...]


def _mask_extent(mask: np.ndarray | None, measure: str) -> tuple[float, float, float, float, Pts, Pts] | None:
    """Centre, long side and short side (px, pixel edges) of the largest connected piece of a bool mask, with
    its outline and the rectangle measured (corners, pixel edges) for the result image."""
    if mask is None or not mask.any():
        return None
    m = mask.astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    if n < 2:
        return None
    k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    piece = (labels == k).astype(np.uint8)
    contours, _ = cv2.findContours(piece, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    outline: Pts = ()
    if contours:  # pixel centres + 0.5 = the middle of the outline pixels, in the boxes' pixel-edge system
        c = max(contours, key=cv2.contourArea).reshape(-1, 2)
        outline = tuple((float(x) + 0.5, float(y) + 0.5) for x, y in c)
    if measure == "box":
        x, y, w, h = (int(stats[k, i]) for i in (0, 1, 2, 3))
        long, short = (w, h) if w >= h else (h, w)
        box: Pts = ((x, y), (x + w, y), (x + w, y + h), (x, y + h))
        return x + w / 2, y + h / 2, float(long), float(short), outline, box
    ys, xs = np.nonzero(piece)
    (cx, cy), (rw, rh), ang = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))
    # minAreaRect works on pixel centres (pixel i at i); boxes use pixel edges (pixel i spans i .. i+1): one
    # pixel more is edge to edge, as in the box mode, and the centre moves by half a pixel
    long, short = max(rw, rh) + 1.0, min(rw, rh) + 1.0
    corners = cv2.boxPoints(((float(cx) + 0.5, float(cy) + 0.5), (rw + 1.0, rh + 1.0), ang))
    rect_pts: Pts = tuple((float(x), float(y)) for x, y in corners)
    return float(cx) + 0.5, float(cy) + 0.5, long, short, outline, rect_pts


class KeypointPointParams(StepParams):
    model: ModelName
    roi: Region | None = None
    conf: float = Field(0.5, ge=0, le=1)
    iou: float | None = None
    imgsz: int | None = None
    instance: int = Field(0, ge=0, description="Which detected instance (0 = highest confidence)")
    keypoint: int = Field(0, ge=0)
    min_keypoint_conf: float | None = Field(None, ge=0, le=1, description="Empty = no check (legacy)")
    truncate: bool = Field(False, description="int() the coordinates (legacy 7GO)")
    round_px: bool = Field(
        False,
        description="int(round()) the coordinates after the ROI offset (Python half-to-even; legacy 7GO "
        "roof / rad core / lock). Not together with truncate.",
    )

    @model_validator(mode="after")
    def _one_rounding(self) -> KeypointPointParams:
        if self.truncate and self.round_px:
            raise ValueError("choose truncate or round_px, not both")
        return self


@register(
    "keypoint_point", KeypointPointParams, "inference", "One keypoint (e.g. part end) from a pose model"
)
def keypoint_point(ctx: RunContext, p: KeypointPointParams) -> PointValue:
    r = cut(ctx.image, p.roi)
    inst = ctx.need_backend().pose(ctx.model(p.model), r.image, conf=p.conf, iou=p.iou, imgsz=p.imgsz)
    if len(inst) <= p.instance or inst[p.instance].keypoints.shape[0] <= p.keypoint:
        return PointValue(None)
    x, y, c = (float(v) for v in inst[p.instance].keypoints[p.keypoint])
    kc = None if math.isnan(c) else c
    if p.min_keypoint_conf is not None and (kc is None or kc < p.min_keypoint_conf):
        return PointValue(None)
    x, y = x + r.dx, y + r.dy
    if p.truncate:
        x, y = float(int(x)), float(int(y))
    elif p.round_px:
        x, y = float(round(x)), float(round(y))  # round() of a float is an int already
    return PointValue(Point(x, y, kc))


class SegmentPresenceParams(StepParams):
    model: ModelName
    roi: Region | None = None
    conf: float = Field(0.5, ge=0, le=1)
    imgsz: int | None = None
    retina_masks: bool = False
    min_instances: int = Field(1, ge=1)


@register("segment_presence", SegmentPresenceParams, "inference", "Is the part there? (segmentation masks)")
def segment_presence(ctx: RunContext, p: SegmentPresenceParams) -> Presence:
    r = cut(ctx.image, p.roi)
    found = ctx.need_backend().segment_masks(
        ctx.model(p.model), r.image, conf=p.conf, imgsz=p.imgsz, retina_masks=p.retina_masks
    )
    n = len(found)
    mask = window_mask(ctx.image.shape[:2], r, p.roi.pad if p.roi else 0, [m.polygon for m in found])
    return Presence(n >= p.min_instances, {"instances": n}, mask if n else None)


def window_mask(size: tuple[int, int], r: RegionImage, pad: int, polygons: list[np.ndarray]) -> np.ndarray:
    """Masks found in a (padded) window, on a part-image sized mask: each outline filled with int()
    corners on the padded window, the padding cut off, the window put at its place (legacy 658217UA0A
    create_masks + combined_mask). Nothing outside the window."""
    full = np.zeros(size, np.uint8)
    ch, cw = r.image.shape[:2]
    canvas = np.zeros((ch, cw), np.uint8)
    for poly in polygons:
        if len(poly) >= 3:
            cv2.fillPoly(canvas, [np.asarray(poly, np.float64).astype(np.int32)], 255)
    x0, y0 = round(r.dx) + pad, round(r.dy) + pad  # the window's corner in the part image
    win = canvas[pad : ch - pad, pad : cw - pad]
    h, w = size
    sx0, sy0 = max(0, -x0), max(0, -y0)
    x1, y1 = min(w, x0 + win.shape[1]), min(h, y0 + win.shape[0])
    if x1 > max(x0, 0) and y1 > max(y0, 0):
        full[max(y0, 0) : y1, max(x0, 0) : x1] = win[sy0 : sy0 + y1 - max(y0, 0), sx0 : sx0 + x1 - max(x0, 0)]
    return full


class MaskEdgePointParams(StepParams):
    masks: list[StepRef] = Field(description="segment_presence steps whose masks are joined (left + right)")
    chain: StepRef = Field(description="Sorted clip detections: the scan starts at the outermost clip")
    side: Literal["left", "right"]
    y_offset: int = Field(0, ge=-2000, le=2000, description="Scan row = clip centre y + this (- = up)")
    center: Literal["float", "trunc"] = Field("float", description="Clip centre the scan starts from")


@register(
    "mask_edge_point", MaskEdgePointParams, "measure",
    "Part end where the segmentation mask ends, scanning outward from the outermost clip",
)  # fmt: skip
def mask_edge_point(ctx: RunContext, p: MaskEdgePointParams) -> PointValue:
    """Legacy find_edge_point_mask (658217UA0A / UJ0A): from the outermost clip centre, step 1 px outward
    on row int(cy + y_offset) until the joined mask is 0 there; that x is the end (y = the clip centre's).
    The mask never ends: the image border (0 / width - 1)."""
    chain = _detections(ctx, p.chain)
    outs = [ctx.output(s) for s in p.masks]
    masks = [o.mask for o in outs if isinstance(o, Presence) and o.mask is not None]
    if not chain or not masks:
        return PointValue(None)
    mask = masks[0] if len(masks) == 1 else np.bitwise_or.reduce(np.stack(masks), axis=0)
    h, w = mask.shape
    x, y = _center(chain[0] if p.side == "left" else chain[-1], p.center)
    row = int(y + p.y_offset)
    if not 0 <= row < h:
        raise StepError(f"scan row {row} is outside the {h} px high part image (y offset {p.y_offset})")
    line = mask[row]
    step = -1 if p.side == "left" else 1
    while 0 <= x < w:
        if line[int(x)] == 0:
            return PointValue(Point(x, y))
        x += step
    return PointValue(Point(0.0 if p.side == "left" else float(w - 1), y))


# ================================================================================================
# Logic
# ================================================================================================
class FilterSortParams(StepParams):
    source: StepRef
    keep_classes: list[ClassKey] | None = None
    drop_classes: list[ClassKey] = Field(default_factory=list)
    min_conf: float | None = Field(None, ge=0, le=1)
    sort: Literal["x", "y", "none"] = Field("x", description="x = by left edge (legacy bbox.minx)")
    roi: Region | None = Field(
        None, description="Keep only detections whose centre is in this window (日常点検: gauge position)"
    )


@register("filter_sort", FilterSortParams, "logic", "Keep / drop classes and sort detections")
def filter_sort(ctx: RunContext, p: FilterSortParams) -> Detections:
    dets = _detections(ctx, p.source)
    if p.roi is not None:
        r = cut(ctx.image, p.roi.model_copy(update={"pad": 0}))
        h, w = r.image.shape[:2]
        dets = [d for d in dets if r.dx <= d.cx < r.dx + w and r.dy <= d.cy < r.dy + h]
    if p.keep_classes is not None:
        dets = [d for d in dets if _matches(d, p.keep_classes)]
    if p.drop_classes:
        dets = [d for d in dets if not _matches(d, p.drop_classes)]
    if p.min_conf is not None:
        dets = [d for d in dets if d.conf >= p.min_conf]
    if p.sort == "x":
        dets = sorted(dets, key=lambda d: d.x1)
    elif p.sort == "y":
        dets = sorted(dets, key=lambda d: d.y1)
    return Detections(dets)


class CountCheckParams(StepParams):
    source: StepRef
    expect: int | None = Field(None, ge=0)
    expect_len_of: str | None = Field(None, json_schema_extra={"x-ref": "spec"})
    mode: Literal["exact", "at_least", "at_most"] = Field(
        "exact", description="exact = the same number; at_least / at_most = a minimum / maximum"
    )

    @model_validator(mode="after")
    def _one(self) -> CountCheckParams:
        if (self.expect is None) == (self.expect_len_of is None):
            raise ValueError("give exactly one of expect / expect_len_of")
        return self


@register("count_check", CountCheckParams, "logic", "Number of detections")
def count_check(ctx: RunContext, p: CountCheckParams) -> Check:
    n = len(_detections(ctx, p.source))
    want = p.expect if p.expect is not None else len(ctx.spec_values(p.expect_len_of or ""))
    ok = n >= want if p.mode == "at_least" else n <= want if p.mode == "at_most" else n == want
    return Check(ok, [ok], ok, [want], [n], p.source)


class RegionClassifyParams(StepParams):
    roi: Region = Field(description="The window of the part image that is classified")
    model: ModelName
    imgsz: int | None = None
    classes: dict[str, Annotated[Literal["OK", "NG"], Field()]] = Field(
        description="Classifier class name -> meaning. Unknown classes count as NG."
    )
    min_confidence: float = Field(0.0, ge=0, le=1)
    below_confidence: Literal["NG", "OK", "recheck"] = "NG"

    @model_validator(mode="after")
    def _rect(self) -> RegionClassifyParams:
        if self.roi.rect is None and self.roi.strip is None:
            raise ValueError("roi needs a rect (or a strip)")
        return self


@register(
    "region_classify",
    RegionClassifyParams,
    "classify",
    "Classify one window of the part image (e.g. a label / marking is right)",
)
def region_classify(ctx: RunContext, p: RegionClassifyParams) -> Classified:
    r = cut(ctx.image, p.roi)
    h, w = r.image.shape[:2]
    (pr,) = ctx.need_backend().classify(ctx.model(p.model), [r.image], imgsz=p.imgsz)
    label, conf = pr.top1
    outcome: Any = p.classes.get(label, "NG")
    if conf < p.min_confidence:
        outcome = p.below_confidence
    box = Detection(r.dx, r.dy, r.dx + w, r.dy + h, -1, label, conf, r.dx + w / 2, r.dy + h / 2)
    return Classified([ClassifiedItem(0, box, label, conf, outcome, None, r.image)], source="window")


class ClassSequenceParams(StepParams):
    source: StepRef
    expect: SpecClasses
    by: Literal["id", "name"] = "id"
    mode: Literal["exact", "positional"] = Field(
        "exact", description="exact = same length and order (legacy list ==); positional = per position"
    )


@register("class_sequence_check", ClassSequenceParams, "logic", "Clip types in the expected order")
def class_sequence_check(ctx: RunContext, p: ClassSequenceParams) -> Check:
    actual: list[Any] = [d.cls if p.by == "id" else d.name for d in _detections(ctx, p.source)]
    expect = ctx.spec_values(p.expect)
    if p.by == "id":
        expect = [int(e) for e in expect]
    count_ok = len(actual) == len(expect)
    per = [i < len(actual) and actual[i] == e for i, e in enumerate(expect)]
    ok = actual == expect if p.mode == "exact" else (count_ok and all(per))
    return Check(ok, per, count_ok, expect, actual, p.source)


# ================================================================================================
# Second-stage classification
# ================================================================================================
class CropSpec(StepParams):
    mode: Literal["fixed", "bbox_expand"] = "fixed"
    size: int = Field(128, ge=8, le=2048, description="fixed: square side in px")
    expand: float = Field(0.25, ge=0, le=3, description="bbox_expand: margin as a fraction of the box")
    center: Literal["round", "trunc"] = Field("round", description="How the crop centre is made integer")
    border: Literal["replicate", "constant"] = "replicate"


class SelectSpec(StepParams):
    positions: list[int] | None = Field(
        None,
        description="Clip numbers of the sorted chain (1 = first clip, -1 = last). Only these clips are "
        "checked; when the chain has the wrong clip count (a count / class-sequence check on it fails) "
        "nothing is checked (the part is NG for the count already). None = every clip.",
    )
    classes: list[ClassKey] | None = None
    which: Literal["all", "first", "last", "all_but_first", "all_but_last"] = "all"

    @model_validator(mode="after")
    def _no_zero(self) -> SelectSpec:
        if self.positions is not None and any(p == 0 for p in self.positions):
            raise ValueError("positions count from 1 (first clip) or -1 (last clip); 0 is not a position")
        return self


OUTCOME_SUFFIXES = ("uncertain", "ok", "ng")


def source_parts(source: str) -> tuple[str, str | None]:
    """``"hanire.ok"`` -> ``("hanire", "ok")``; a plain step id -> ``(id, None)``."""
    base, dot, kind = source.rpartition(".")
    return (base, kind) if dot and kind in OUTCOME_SUFFIXES else (source, None)


class CropClassifyParams(StepParams):
    source: str = Field(
        description="Detections step id (the clip chain); '<crop_classify id>.uncertain' for a "
        "second-opinion stage; '<crop_classify id>.ok' / '.ng' for a compound check (only the clips that "
        "check found OK / NG)",
        json_schema_extra={"x-ref": "step-or-uncertain"},
    )
    select: SelectSpec = SelectSpec()
    crop: CropSpec = CropSpec()
    model: ModelName
    imgsz: int | None = None
    classes: dict[str, Annotated[Literal["OK", "NG"], Field()]] = Field(
        description="Classifier class name -> meaning. Unknown classes count as NG."
    )
    min_confidence: float = Field(0.0, ge=0, le=1)
    below_confidence: str = Field(
        "NG", description="NG | OK | recheck | id of the next crop_classify step (cascade)"
    )


def resolve_positions(positions: list[int], n: int) -> set[int]:
    """Clip numbers (1 = first, -1 = last) -> chain indexes (0-based) within a chain of ``n`` clips."""
    return {p - 1 if p > 0 else n + p for p in positions if -n <= p <= n and p != 0}


def _select(items: list[tuple[int, Detection]], s: SelectSpec, n: int) -> list[tuple[int, Detection]]:
    if s.positions is not None:
        keep = resolve_positions(s.positions, n)
        items = [(i, d) for i, d in items if i in keep]
    if s.classes is not None:
        items = [(i, d) for i, d in items if _matches(d, s.classes)]
    if not items:
        return []
    return {
        "all": items,
        "first": items[:1],
        "last": items[-1:],
        "all_but_first": items[1:],
        "all_but_last": items[:-1],
    }[s.which]


def _crop(ctx: RunContext, d: Detection, c: CropSpec) -> Any:
    rnd = round if c.center == "round" else int
    cx, cy = int(rnd(d.cx)), int(rnd(d.cy))
    if c.mode == "fixed":
        return square_crop(ctx.image, cx, cy, c.size, c.border)
    side = max(8, round(max(d.w, d.h) * (1 + 2 * c.expand)))
    return square_crop(ctx.image, cx, cy, side, c.border)


def expected_clips(recipe: Recipe, chain: str) -> list[int]:
    """The clip counts that count / class-sequence checks on ``chain`` expect (from their settings, so the
    order of the steps does not matter)."""

    def values(ref: Any) -> list[Any]:
        v = recipe.spec.get(ref) if isinstance(ref, str) else ref
        if not isinstance(v, list):
            raise ValueError(ref)
        return v

    out = []
    for s in recipe.pipeline:
        if not s.enabled or s.params.get("source") != chain:
            continue
        try:
            if s.step == "class_sequence_check":
                out.append(len(values(s.params["expect"])))
            elif s.step == "count_check":
                e = s.params.get("expect")
                out.append(int(e) if e is not None else len(values(s.params.get("expect_len_of"))))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _count_wrong(ctx: RunContext, chain: str, n: int) -> bool:
    """Does a count / class-sequence check on ``chain`` expect another number of clips?"""
    return any(want != n for want in expected_clips(ctx.recipe, chain))


@register(
    "crop_classify", CropClassifyParams, "classify", "Crop each detection and classify it (e.g. 半入れ)"
)
def crop_classify(ctx: RunContext, p: CropClassifyParams) -> Classified:
    base, kind = source_parts(p.source)
    if kind is not None:
        parent = ctx.output(base)
        if not isinstance(parent, Classified):
            raise StepError(f"'{p.source}' is not a crop_classify output")
        root = parent.root
    else:
        root = p.source
    chain = _detections(ctx, root) if root is not None else []
    if kind == "uncertain":
        items = [(i.index, i.detection) for i in parent.uncertain_for(ctx.current_step)]
    elif kind is not None:  # compound: only the clips the earlier check found OK / NG
        want = kind.upper()
        picked = [(i.index, i.detection) for i in parent.items if final_outcome(ctx.outputs, i) == want]
        items = _select(picked, p.select, len(chain))
    else:
        items = _select(list(enumerate(chain)), p.select, len(chain))
    skipped = None
    positional = p.select.positions is not None and kind != "uncertain" and root is not None
    if positional and _count_wrong(ctx, root or "", len(chain)):
        items, skipped = [], "count"
    crops = [_crop(ctx, d, p.crop) for _, d in items]
    probs = ctx.need_backend().classify(ctx.model(p.model), crops, imgsz=p.imgsz) if crops else []
    out = []
    for (idx, det), crop, pr in zip(items, crops, probs, strict=True):
        label, conf = pr.top1
        outcome: Any = p.classes.get(label, "NG")
        nxt = None
        if conf < p.min_confidence:
            if p.below_confidence in ("NG", "OK", "recheck"):
                outcome = p.below_confidence
            else:
                outcome, nxt = "uncertain", p.below_confidence
        out.append(ClassifiedItem(idx, det, label, conf, outcome, nxt, crop))
    return Classified(out, p.source, root, skipped)


# ================================================================================================
# Measurement
# ================================================================================================
def _dist(a: tuple[float, float], b: tuple[float, float], mode: str) -> float:
    if mode == "dx":
        return abs(a[0] - b[0])
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)


def _center(d: Detection, mode: str) -> tuple[float, float]:
    return (float(int(d.cx)), float(int(d.cy))) if mode == "trunc" else (d.cx, d.cy)


class PitchChainParams(StepParams):
    chain: StepRef = Field(description="Sorted clip detections")
    start: StepRef | None = Field(None, description="Point step for the left end (adds end -> first clip)")
    end: StepRef | None = Field(None, description="Point step for the right end (adds last clip -> end)")
    distance: Literal["euclid", "dx"] = "euclid"
    inner_center: Literal["float", "trunc"] = Field("trunc", description="Clip centres between clips")
    end_center: Literal["float", "trunc"] = Field("trunc", description="Clip centre used for end segments")
    end_point_y: Literal["point", "clip"] = Field(
        "point", description="clip = the end point takes the clip centre's y (legacy 808387UA1A)"
    )
    exclude_inner: list[int] = Field([], description="Clip->clip segments left out (index, negative ok)")
    trim: tuple[int, int] = Field((0, 0), description="Drop this many segments at the start / end")
    append: list[StepRef] = Field([], description="Scalar measurements appended (e.g. katabu mark pitch)")
    append_tables: list[StepRef] = Field(
        [], description="Measurement tables appended after `append` (e.g. clip heights, one value per clip)"
    )
    total: bool = Field(False, description="Append the sum (of unrounded values)")
    total_skip: list[StepRef] = Field(
        [], description="`append` values left out of TOTAL (e.g. marking distances: not a length of the part)"
    )
    total_of: Literal["all", "chain", "no_tables"] = Field(
        "all",
        description="chain = sum only the end / clip segments, not appended values (legacy 658207LE0A); "
        "no_tables = the segments and `append` values, not the per-clip tables (clip heights)",
    )
    total_from: Literal["raw", "rounded"] = Field(
        "raw", description="rounded = sum the values rounded to `decimals` (legacy 658207LE0A)"
    )
    decimals: int | None = Field(1, ge=0, le=4)
    mm_per_px: float | None = Field(None, gt=0)


@register("pitch_chain", PitchChainParams, "measure", "Pitch table from end points and clip centres")
def pitch_chain(ctx: RunContext, p: PitchChainParams) -> Measurements:
    k = ctx.mm_per_px(p.mm_per_px)
    chain = _detections(ctx, p.chain)
    segs: list[tuple[float, tuple[Point, Point] | None]] = []
    ends = [_point(ctx, e) for e in (p.start, p.end) if e is not None]
    if chain and any(e is None for e in ends):
        return Measurements(
            [], [], [], []
        )  # an end was not found: nothing measurable (verdict: missing(end))

    def end_seg(pt: Point | None, clip: Detection) -> None:
        c = _center(clip, p.end_center)
        assert pt is not None
        e = (pt.x, c[1] if p.end_point_y == "clip" else pt.y)
        segs.append((_dist(c, e, p.distance) * k, (Point(*c), Point(*e))))

    if chain and p.start is not None:
        end_seg(_point(ctx, p.start), chain[0])
    inner: list[tuple[float, tuple[Point, Point] | None]] = []
    for a, b in itertools.pairwise(chain):
        ca, cb = _center(a, p.inner_center), _center(b, p.inner_center)
        inner.append((_dist(ca, cb, p.distance) * k, (Point(*ca), Point(*cb))))
    if inner and p.exclude_inner:
        drop = {i % len(inner) for i in p.exclude_inner if -len(inner) <= i < len(inner)}
        inner = [s for i, s in enumerate(inner) if i not in drop]
    segs += inner
    if chain and p.end is not None:
        end_seg(_point(ctx, p.end), chain[-1])
    a, b = p.trim
    segs = segs[a : len(segs) - b] if b else segs[a:]
    n_chain = len(segs)
    skip: set[int] = set()  # indexes of appended values left out of TOTAL
    for ref in p.append:
        sc = ctx.output(ref)
        if not isinstance(sc, Scalar):
            raise StepError(f"'{ref}' is not a scalar measurement")
        if sc.value is not None:
            if ref in p.total_skip:
                skip.add(len(segs))
            segs.append((sc.value, sc.segment))
    raw: list[float | None] = [s[0] for s in segs]
    geo = [s[1] for s in segs]
    n_scalar = len(raw)
    for ref in p.append_tables:
        tb = ctx.output(ref)
        if not isinstance(tb, Measurements):
            raise StepError(f"'{ref}' is not a measurement table")
        raw += tb.raw
        geo += [tb.segments[i] if i < len(tb.segments) else None for i in range(len(tb.raw))]
    labels = [f"P{i + 1}" for i in range(len(raw))]

    def rnd(v: float | None) -> float | None:
        return None if v is None or p.decimals is None else round(v, p.decimals)

    if p.total and raw:
        part = {"chain": raw[:n_chain], "no_tables": raw[:n_scalar]}.get(p.total_of, raw)
        part = [v for i, v in enumerate(part) if i not in skip]
        if p.total_from == "rounded" and p.decimals is not None:
            part = [rnd(v) for v in part]
        raw.append(None if any(v is None for v in part) else sum(v for v in part if v is not None))
        geo.append(None)
        labels.append("TOTAL")
    values = [rnd(v) for v in raw] if p.decimals is not None else list(raw)
    return Measurements(values, raw, labels, geo)


class ClipKeypointOffsetParams(StepParams):
    source: StepRef = Field(description="Clip detections (one value per detection, in their order)")
    model: ModelName = Field(description="Pose model run on a padded crop around each detection")
    pad: int = Field(84, ge=0, description="px added around the box (floor / ceil), clipped to the image")
    conf: float = Field(0.2, ge=0, le=1)
    iou: float | None = None
    imgsz: int | None = None
    instance: int = Field(0, ge=0)
    keypoint: int = Field(0, ge=0)
    axis: Literal["y", "x"] = Field("y", description="y = vertical offset (clip height), x = horizontal")
    reference: Literal["crop_centre", "box_centre", "keypoint"] = Field(
        "crop_centre",
        description="Measured from: crop_centre = the middle of the padded crop (legacy 658207LE0A; it moves "
        "when the crop is cut off at the image edge), box_centre = the middle of the clip box, keypoint = "
        "another keypoint of the same instance (ref_keypoint, e.g. the seal surface)",
    )
    ref_keypoint: int = Field(1, ge=0, description="reference: keypoint - the keypoint measured from")
    decimals: int | None = Field(1, ge=0, le=4)
    mm_per_px: float | None = Field(None, gt=0)


@register(
    "clip_keypoint_offset",
    ClipKeypointOffsetParams,
    "measure",
    "Per clip: distance of a pose keypoint from the centre of the padded clip crop (e.g. clip height)",
)
def clip_keypoint_offset(ctx: RunContext, p: ClipKeypointOffsetParams) -> Measurements:
    k = ctx.mm_per_px(p.mm_per_px)
    h, w = ctx.image.shape[:2]
    raw: list[float | None] = []
    geo: list[tuple[Point, Point] | None] = []
    details: list[dict[str, Any]] = []
    need = max(p.keypoint, p.ref_keypoint) if p.reference == "keypoint" else p.keypoint
    for d in _detections(ctx, p.source):
        x1, y1 = max(math.floor(d.x1) - p.pad, 0), max(math.floor(d.y1) - p.pad, 0)
        x2, y2 = min(math.ceil(d.x2) + p.pad, w), min(math.ceil(d.y2) + p.pad, h)
        clip = [round(v, 1) for v in (d.x1, d.y1, d.x2, d.y2)]
        info: dict[str, Any] = {"box": [x1, y1, x2, y2], "clip": clip, "kp": None, "ref": None}
        details.append(info)
        inst = []
        if x2 > x1 and y2 > y1:
            crop = ctx.image[y1:y2, x1:x2]
            inst = ctx.need_backend().pose(ctx.model(p.model), crop, conf=p.conf, iou=p.iou, imgsz=p.imgsz)
        if len(inst) <= p.instance or inst[p.instance].keypoints.shape[0] <= need:
            raw.append(None)  # no keypoint: that position is NG (legacy None)
            geo.append(None)
            continue
        kps = inst[p.instance].keypoints
        kx, ky = float(kps[p.keypoint][0]) + x1, float(kps[p.keypoint][1]) + y1  # part-image px
        if p.reference == "keypoint":
            rx, ry = float(kps[p.ref_keypoint][0]) + x1, float(kps[p.ref_keypoint][1]) + y1
        elif p.reference == "box_centre":
            rx, ry = d.cx, d.cy
        else:
            rx, ry = x1 + (x2 - x1) / 2, y1 + (y2 - y1) / 2
        raw.append(abs(ky - ry) * k if p.axis == "y" else abs(kx - rx) * k)
        end = Point(kx, ry) if p.axis == "y" else Point(rx, ky)
        geo.append((Point(kx, ky), end))
        info["kp"] = [round(kx, 1), round(ky, 1)]
        info["ref"] = [round(rx, 1), round(ry, 1)]
    values = [None if v is None else round(v, p.decimals) if p.decimals is not None else v for v in raw]
    return Measurements(values, raw, [f"H{i + 1}" for i in range(len(raw))], geo, details)


class MarkerPitchParams(StepParams):
    source: StepRef = Field(description="Detections of the marker model (clip + mark classes)")
    clip_class: ClassKey
    mark_class: ClassKey
    pick: Literal["rightmost", "leftmost", "first_two"] = Field(
        description="rightmost / leftmost clip and mark; first_two = first two boxes in model output order "
        "(legacy CTRPLR)"
    )
    mark_point: Literal["center", "left_edge", "right_edge"] = "center"
    truncate: bool = True
    decimals: int | None = Field(1, ge=0, le=4)
    zero_is_missing: bool = Field(False, description="A distance of exactly 0 counts as not found")
    mm_per_px: float | None = Field(None, gt=0)


@register("marker_pitch", MarkerPitchParams, "measure", "Distance clip <-> side marking (型部)")
def marker_pitch(ctx: RunContext, p: MarkerPitchParams) -> Scalar:
    dets = _detections(ctx, p.source)

    def pt(d: Detection) -> tuple[float, float]:
        x = d.cx
        if _matches(d, [p.mark_class]):
            x = (
                d.cx - d.w / 2
                if p.mark_point == "left_edge"
                else d.cx + d.w / 2
                if p.mark_point == "right_edge"
                else x
            )
        return (float(int(x)), float(int(d.cy))) if p.truncate else (x, d.cy)

    if p.pick == "first_two":
        if len(dets) < 2:
            return Scalar(None)
        a, b = pt(dets[0]), pt(dets[1])
    else:
        clips = sorted((pt(d) for d in dets if _matches(d, [p.clip_class])), key=lambda q: q[0])
        marks = sorted((pt(d) for d in dets if _matches(d, [p.mark_class])), key=lambda q: q[0])
        if not clips or not marks:
            return Scalar(None)
        i = -1 if p.pick == "rightmost" else 0
        a, b = clips[i], marks[i]
    raw = _dist(a, b, "euclid") * ctx.mm_per_px(p.mm_per_px)
    if p.zero_is_missing and raw == 0:
        return Scalar(None, raw)
    value = round(raw, p.decimals) if p.decimals is not None else raw
    return Scalar(value, raw, (Point(*a), Point(*b)))


class GapMarkingParams(StepParams):
    source: StepRef = Field(
        description="Detections with the markings: the clip detector's (markings between clips) or a window "
        "detector's (型部 …)"
    )
    classes: list[ClassKey] = Field(min_length=1, description="The marking expected (its class / colours)")
    wrong_classes: list[ClassKey] = Field(
        [], description="A marking of these classes in its place = wrong colour (verdict wrong(step))"
    )
    chain: StepRef | None = Field(
        None, description="Sorted clip chain: the marking is looked for in one gap of it. None = anywhere in "
        "`source` (a window detector)"
    )  # fmt: skip
    gap: int = Field(0, ge=0, description="With chain: 0 = before C1, k = between Ck and Ck+1, n = after Cn")
    measure: Literal["none", "left", "right"] = Field(
        "none",
        description="none = only there or not; left / right = distance (mm) from the point left / right: "
        "with a chain the clip (or the part end, `start` / `end`) beside the gap, without one the nearest "
        "`ref_classes` detection on that side",
    )
    ref_classes: list[ClassKey] = Field([], description="Without a chain: the clip(s) measured from")
    start: StepRef | None = Field(None, description="Left part end (gap 0, measure left)")
    end: StepRef | None = Field(None, description="Right part end (gap n, measure right)")
    mark_point: Literal["center", "left_edge", "right_edge"] = "center"
    center: Literal["float", "trunc"] = Field("trunc", description="Clip / marking centres (as pitch_chain)")
    distance: Literal["euclid", "dx"] = "euclid"
    decimals: int | None = Field(1, ge=0, le=4)
    mm_per_px: float | None = Field(None, gt=0)


@register(
    "gap_marking",
    GapMarkingParams,
    "measure",
    "A marking in one gap of the clip chain (or in a window): there, right colour, distance",
)
def gap_marking(ctx: RunContext, p: GapMarkingParams) -> MarkingFound:
    dets = _detections(ctx, p.source)
    want = [d for d in dets if _matches(d, p.classes)]
    bad = [d for d in dets if p.wrong_classes and _matches(d, p.wrong_classes)]
    rnd = (lambda v: float(int(v))) if p.center == "trunc" else float
    left_pt: Point | None = None
    right_pt: Point | None = None
    gap: int | None = None
    area: tuple[float, float, float, float] | None = None
    if p.chain is not None:
        chain = _detections(ctx, p.chain)
        n = len(chain)
        gap = min(p.gap, n)
        lo = chain[gap - 1].cx if gap >= 1 else -math.inf
        hi = chain[gap].cx if gap < n else math.inf
        want = [d for d in want if lo <= d.cx < hi]
        bad = [d for d in bad if lo <= d.cx < hi]
        if gap >= 1:
            left_pt = Point(rnd(chain[gap - 1].cx), rnd(chain[gap - 1].cy))
        elif p.start is not None:
            left_pt = _point(ctx, p.start)
        if gap < n:
            right_pt = Point(rnd(chain[gap].cx), rnd(chain[gap].cy))
        elif p.end is not None:
            right_pt = _point(ctx, p.end)
        if n:  # the place looked in: between the neighbour clip centres (or ends / image border), clip height
            x0 = left_pt.x if left_pt is not None else 0.0
            x1 = right_pt.x if right_pt is not None else float(ctx.image.shape[1])
            area = (x0, min(d.y1 for d in chain), x1, max(d.y2 for d in chain))
    want.sort(key=lambda d: d.x1)
    bad.sort(key=lambda d: d.x1)
    names = [d.name for d in sorted(want + bad, key=lambda d: d.x1)]
    seen = {"gap": gap, "names": names, "items": want, "wrong_items": bad, "area": area}
    if not want:
        return MarkingFound(None, found=False, wrong=bool(bad), **seen)  # type: ignore[arg-type]
    m = want[0]
    mx = m.x1 if p.mark_point == "left_edge" else m.x2 if p.mark_point == "right_edge" else m.cx
    mp = Point(rnd(mx), rnd(m.cy))
    if p.measure == "none":
        return MarkingFound(None, None, (mp, mp), found=True, wrong=bool(bad), **seen)  # type: ignore[arg-type]
    if p.chain is None:  # the nearest reference detection on that side
        refs = [d for d in dets if p.ref_classes and _matches(d, p.ref_classes)]
        side = [d for d in refs if (d.cx < m.cx if p.measure == "left" else d.cx > m.cx)]
        if side:
            r = max(side, key=lambda d: d.cx) if p.measure == "left" else min(side, key=lambda d: d.cx)
            ref: Point | None = Point(rnd(r.cx), rnd(r.cy))
        else:
            ref = None
    else:
        ref = left_pt if p.measure == "left" else right_pt
    if ref is None:  # nothing to measure from: the value is missing (the pitch table is short -> NG)
        return MarkingFound(None, None, (mp, mp), found=True, wrong=bool(bad), **seen)  # type: ignore[arg-type]
    raw = _dist((ref.x, ref.y), (mp.x, mp.y), p.distance) * ctx.mm_per_px(p.mm_per_px)
    value = round(raw, p.decimals) if p.decimals is not None else raw
    return MarkingFound(value, raw, (ref, mp), found=True, wrong=bool(bad), **seen)  # type: ignore[arg-type]


class SpanParams(StepParams):
    source: StepRef = Field(description="Detections (e.g. the two ends of a gauge)")
    classes: list[ClassKey] = Field([], description="Only these classes (empty = all)")
    mode: Literal["box_width", "outer_edges", "centers"] = Field(
        "box_width",
        description="box_width = width of the one detected box (日常点検 gauge: one box over the gauge; "
        "any other number of boxes = nothing measured); outer_edges = left edge of the leftmost box to the "
        "right edge of the rightmost box; centers = first to last box centre",
    )
    min_count: int = Field(1, ge=1, description="outer_edges / centers: fewer detections = nothing measured")
    decimals: int | None = Field(2, ge=0, le=4)
    column: str = Field("L", description="Name of the value in the result table")
    mm_per_px: float | None = Field(None, gt=0)


@register("span", SpanParams, "measure", "Overall length across the detections (日常点検 gauge)")
def span(ctx: RunContext, p: SpanParams) -> Measurements:
    dets = sorted(
        (d for d in _detections(ctx, p.source) if not p.classes or _matches(d, p.classes)), key=lambda d: d.cx
    )
    if (len(dets) != 1) if p.mode == "box_width" else (len(dets) < p.min_count):
        return Measurements([], [], [], [])
    a, b = dets[0], dets[-1]
    y = sum(d.cy for d in dets) / len(dets)
    if p.mode in ("box_width", "outer_edges"):
        x0 = min(d.cx - d.w / 2 for d in dets)
        x1 = max(d.cx + d.w / 2 for d in dets)
    else:
        x0, x1 = a.cx, b.cx
    raw = (x1 - x0) * ctx.mm_per_px(p.mm_per_px)
    value = round(raw, p.decimals) if p.decimals is not None else raw
    return Measurements([value], [raw], [p.column], [(Point(x0, y), Point(x1, y))])


class ToleranceCheckParams(StepParams):
    source: StepRef = Field(description="Measurements (pitch_chain)")
    spec: SpecValues
    tol: SpecValues = Field(
        description="Tolerance on the + side, and on the - side too unless tol_minus is given: passes when "
        "spec - tol_minus <= measured <= spec + tol"
    )
    tol_minus: SpecValues | None = Field(
        None,
        json_schema_extra={"x-ref": "spec"},
        description="Tolerance on the - side when it differs from the + side (asymmetric). None = tol.",
    )
    display_tol: SpecValues | None = Field(
        None,
        json_schema_extra={"x-ref": "spec"},
        description="Tolerance SHOWN to the operator (pitch table, kekka image), e.g. the drawing tolerance "
        "while tol is loosened / tightened for the line. Display only: OK / NG always uses tol. None = tol.",
    )
    display_tol_minus: SpecValues | None = Field(
        None,
        json_schema_extra={"x-ref": "spec"},
        description="Displayed - side tolerance when it differs. None = display_tol (or the judging - side "
        "when display_tol is not set either).",
    )


@register("tolerance_check", ToleranceCheckParams, "measure", "Each value within nominal ± tolerance")
def tolerance_check(ctx: RunContext, p: ToleranceCheckParams) -> Check:
    m = ctx.output(p.source)
    if not isinstance(m, Measurements):
        raise StepError(f"'{p.source}' is not a measurement table")
    spec = [float(v) for v in ctx.spec_values(p.spec)]
    tol = [float(v) for v in ctx.spec_values(p.tol)]
    minus = [float(v) for v in ctx.spec_values(p.tol_minus)] if p.tol_minus is not None else tol
    if len(spec) != len(tol) or len(spec) != len(minus):
        raise StepError(f"spec has {len(spec)} values but tolerance {len(tol)} / {len(minus)}")
    count_ok = len(m.values) == len(spec)
    # symmetric: exactly the legacy abs(spec - v) <= tol (same IEEE result on both sides)
    per = [
        count_ok and v is not None and (abs(s - v) <= tp if tp == tm else (v - s <= tp and s - v <= tm))
        for s, v, tp, tm in zip(spec, m.values, tol, minus, strict=False)
    ]
    per += [False] * (len(spec) - len(per))
    return Check(count_ok and all(per), per, count_ok, spec, list(m.values), p.source)
