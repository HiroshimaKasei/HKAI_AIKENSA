"""Core recipe steps.

Legacy-parity notes (docs/LEGACY_NOTES.md): pitch centres can be ``trunc`` (legacy ``int()``), distances are
``math.sqrt`` like legacy ``calclength``, and rounding is Python ``round(x, 1)`` (round-half-even on doubles),
applied after the total is summed from unrounded values.
"""

from __future__ import annotations

import itertools
import math
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from aikensa.engine.regions import Region, cut, square_crop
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
    Measurements,
    Point,
    PointValue,
    Presence,
    Scalar,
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
    n = ctx.need_backend().segment(
        ctx.model(p.model), r.image, conf=p.conf, imgsz=p.imgsz, retina_masks=p.retina_masks
    )
    return Presence(n >= p.min_instances, {"instances": n})


# ================================================================================================
# Logic
# ================================================================================================
class FilterSortParams(StepParams):
    source: StepRef
    keep_classes: list[ClassKey] | None = None
    drop_classes: list[ClassKey] = Field(default_factory=list)
    min_conf: float | None = Field(None, ge=0, le=1)
    sort: Literal["x", "y", "none"] = Field("x", description="x = by left edge (legacy bbox.minx)")


@register("filter_sort", FilterSortParams, "logic", "Keep / drop classes and sort detections")
def filter_sort(ctx: RunContext, p: FilterSortParams) -> Detections:
    dets = _detections(ctx, p.source)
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

    @model_validator(mode="after")
    def _one(self) -> CountCheckParams:
        if (self.expect is None) == (self.expect_len_of is None):
            raise ValueError("give exactly one of expect / expect_len_of")
        return self


@register("count_check", CountCheckParams, "logic", "Number of detections")
def count_check(ctx: RunContext, p: CountCheckParams) -> Check:
    n = len(_detections(ctx, p.source))
    want = p.expect if p.expect is not None else len(ctx.spec_values(p.expect_len_of or ""))
    return Check(n == want, [n == want], n == want, [want], [n], p.source)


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
    classes: list[ClassKey] | None = None
    which: Literal["all", "first", "last", "all_but_first", "all_but_last"] = "all"


class CropClassifyParams(StepParams):
    source: str = Field(
        description="Detections step id, or '<crop_classify id>.uncertain' for a second-opinion stage",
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


def _select(items: list[tuple[int, Detection]], s: SelectSpec) -> list[tuple[int, Detection]]:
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


@register(
    "crop_classify", CropClassifyParams, "classify", "Crop each detection and classify it (e.g. 半入れ)"
)
def crop_classify(ctx: RunContext, p: CropClassifyParams) -> Classified:
    if p.source.endswith(".uncertain"):
        parent = ctx.output(p.source.removesuffix(".uncertain"))
        if not isinstance(parent, Classified):
            raise StepError(f"'{p.source}' is not a crop_classify output")
        items = [(i.index, i.detection) for i in parent.uncertain_for(ctx.current_step)]
    else:
        items = _select(list(enumerate(_detections(ctx, p.source))), p.select)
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
    return Classified(out, p.source)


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
    total: bool = Field(False, description="Append the sum (of unrounded values)")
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
    for ref in p.append:
        sc = ctx.output(ref)
        if not isinstance(sc, Scalar):
            raise StepError(f"'{ref}' is not a scalar measurement")
        if sc.value is not None:
            segs.append((sc.value, sc.segment))
    raw = [s[0] for s in segs]
    geo = [s[1] for s in segs]
    labels = [f"P{i + 1}" for i in range(len(raw))]
    if p.total and raw:
        raw.append(sum(raw))
        geo.append(None)
        labels.append("TOTAL")
    values = [round(v, p.decimals) for v in raw] if p.decimals is not None else list(raw)
    return Measurements(values, raw, labels, geo)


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


class ToleranceCheckParams(StepParams):
    source: StepRef = Field(description="Measurements (pitch_chain)")
    spec: SpecValues
    tol: SpecValues = Field(description="Symmetric tolerance; |spec - measured| <= tol passes")


@register("tolerance_check", ToleranceCheckParams, "measure", "Each value within nominal ± tolerance")
def tolerance_check(ctx: RunContext, p: ToleranceCheckParams) -> Check:
    m = ctx.output(p.source)
    if not isinstance(m, Measurements):
        raise StepError(f"'{p.source}' is not a measurement table")
    spec = [float(v) for v in ctx.spec_values(p.spec)]
    tol = [float(v) for v in ctx.spec_values(p.tol)]
    if len(spec) != len(tol):
        raise StepError(f"spec has {len(spec)} values but tolerance {len(tol)}")
    count_ok = len(m.values) == len(spec)
    per = [count_ok and abs(s - v) <= t for s, v, t in zip(spec, m.values, tol, strict=False)]
    per += [False] * (len(spec) - len(per))
    return Check(count_ok and all(per), per, count_ok, spec, list(m.values), p.source)
