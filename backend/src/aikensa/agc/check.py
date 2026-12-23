"""The check of one tray position (a strip image): port of the legacy ``JXX_Check`` (AIKENSA_AGC
``parts_config/AGC/JXX_KENSA.py``).

1. vertical band (top / bottom / top half; only when ``crop_height`` is smaller than the strip) + side trims;
2. left and right end tiles (``left_width`` / ``right_width``): a keypoint model finds two classes (named in
   the part file: WS, MARKER); Δx = x(second) - x(first), each the mean of the keypoints of its best detection
   (best = mean keypoint confidence, else box confidence; below ``yolo_conf`` is ignored). OK when Δx lies in
   the side's ``dx_range``; a class not found = NG (``missing``);
3. optional centre tiles between the two end tiles: a classifier per tile, every tile must be ``ok_class``;
4. OK = both sides OK and (centre off, or every tile OK).

Differences from the legacy (docs/AGC_LEGACY_NOTES.md §6): a side / centre that is switched off is not run at
all and is reported as ``off`` (the legacy ran it and forced OK: "debug bypass"); there is no global debug
mode that turns everything OK. The centre tiles are classified in one batch instead of one call per tile.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from aikensa.agc.parts import Pad, PhaseCheck, SideCheck
from aikensa.inference.backend import InferenceBackend, ModelHandle, PoseInstance

GREEN, RED, BLUE, GREY = (0, 255, 0), (0, 0, 255), (255, 0, 0), (160, 160, 160)


@dataclass
class SideResult:
    enabled: bool
    ok: bool  # True when switched off (it does not make the position NG)
    dx: float | None = None
    found: bool = False  # both classes found
    dx_range: tuple[float, float] = (0.0, 0.0)
    roi: tuple[int, int, int, int] = (0, 0, 0, 0)  # x, y, w, h in the strip
    points: dict[int, tuple[float, float]] = field(default_factory=dict)  # 0 = first, 1 = second -> (x, y)

    @property
    def state(self) -> str:
        if not self.enabled:
            return "off"
        if not self.found:
            return "missing"
        return "ok" if self.ok else "ng"

    def to_json(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "dx": None if self.dx is None else round(self.dx, 2),
            "range": list(self.dx_range),
            "roi": list(self.roi),
        }


@dataclass
class TileResult:
    roi: tuple[int, int, int, int]
    cls: int | None
    conf: float | None
    ok: bool

    def to_json(self) -> dict[str, Any]:
        return {
            "roi": list(self.roi),
            "cls": self.cls,
            "conf": None if self.conf is None else round(self.conf, 3),
            "ok": self.ok,
        }


@dataclass
class StripResult:
    ok: bool
    left: SideResult
    right: SideResult
    center: list[TileResult] | None  # None = centre off / not configured
    center_enabled: bool = False
    annotated: np.ndarray | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "left": self.left.to_json(),
            "right": self.right.to_json(),
            "center": None if self.center is None else [t.to_json() for t in self.center],
            "center_enabled": self.center_enabled,
        }


# -- geometry (legacy helpers, same rules) -----------------------------------------------------------
def crop_vertical(
    img: np.ndarray, from_top: bool, from_bottom: bool, height: int | None, top_half: bool
) -> tuple[np.ndarray, int]:
    """(band, y offset). Nothing is cut when ``height`` is missing or not smaller than the image."""
    h = img.shape[0]
    if height is None or height <= 0 or height >= h:
        return img, 0
    if from_bottom:
        from_top = False
    if from_top:
        return img[:height], 0
    if from_bottom:
        y0 = max(0, h - height)
        return img[y0:], y0
    if top_half:
        return img[: max(1, h // 2)], 0
    return img, 0


def side_trim(img: np.ndarray, left: int, right: int) -> tuple[np.ndarray, int]:
    w = img.shape[1]
    x0 = max(0, int(left))
    x1 = max(x0, w - int(right))
    return img[:, x0:x1], x0


def end_tiles(w: int, h: int, left_w: int, right_w: int) -> tuple[tuple[int, int, int, int], ...]:
    """Left and right tile (x, y, w, h); shrunk in proportion when they do not fit side by side."""
    lw = int(max(1, min(left_w, w)))
    rw = int(max(1, min(right_w, w)))
    if lw + rw > w:
        total = lw + rw
        lw = int(lw * (w / total))
        rw = max(1, w - lw)
    return (0, 0, lw, h), (w - rw, 0, rw, h)


def sliding_windows(width: int, tile_w: int, overlap_pct: float) -> list[tuple[int, int]]:
    """(x, w) of the centre tiles; the last one is aligned to the right edge."""
    tile_w = max(1, int(tile_w))
    step = max(1, round(tile_w * (1.0 - float(overlap_pct) / 100.0)))
    out = []
    x = 0
    while x + tile_w < width:
        out.append((x, tile_w))
        x += step
    if width > 0:
        out.append((max(0, width - tile_w), tile_w))
    return out


def _pad(img: np.ndarray, pad: Pad) -> np.ndarray:
    pt, pb, pl, pr = (int(v) for v in pad)
    if not any((pt, pb, pl, pr)):
        return img
    return cv2.copyMakeBorder(img, pt, pb, pl, pr, borderType=cv2.BORDER_CONSTANT, value=(0, 0, 0))


# -- sides -------------------------------------------------------------------------------------------
def best_points(
    found: list[PoseInstance],
    offset: tuple[int, int],
    pad: Pad,
    tile_wh: tuple[int, int],
    min_conf: float,
    classes: tuple[str, str] | None = None,
) -> dict[int, tuple[float, float]]:
    """0 = the first, 1 = the second of ``classes`` (None: the model's class ids 0 and 1) -> mean keypoint
    (strip px) of its best detection. Keypoints are moved back from the padded tile to the strip and clamped
    to the tile (legacy ``_extract_pose_from_results_with_unpad``)."""
    ox, oy = offset
    pt, _pb, pl, _pr = pad
    tw, th = tile_wh
    best: dict[int, tuple[float, tuple[float, float]]] = {}
    for inst in found:
        kp = np.asarray(inst.keypoints, dtype=float)
        if kp.ndim != 2 or kp.shape[0] == 0:
            continue
        kconf = kp[:, 2] if kp.shape[1] > 2 else np.full(kp.shape[0], np.nan)
        score = float(np.nanmean(kconf)) if not np.all(np.isnan(kconf)) else float(inst.box.conf)
        if score < min_conf:
            continue
        if classes is None:
            cls = int(inst.box.cls)
        elif inst.box.name in classes:
            cls = classes.index(inst.box.name)
        else:
            continue
        if cls in best and best[cls][0] >= score:
            continue
        x = np.clip(kp[:, 0] - pl + ox, ox, ox + tw)
        y = np.clip(kp[:, 1] - pt + oy, oy, oy + th)
        best[cls] = (score, (float(np.mean(x)), float(np.mean(y))))
    return {c: p for c, (_s, p) in best.items()}


def check_side(
    backend: InferenceBackend,
    model: ModelHandle | None,
    side: SideCheck,
    tile: np.ndarray,
    roi: tuple[int, int, int, int],
    phase: PhaseCheck,
) -> SideResult:
    out = SideResult(enabled=side.enabled, ok=True, dx_range=side.dx_range, roi=roi)
    if not side.enabled:
        return out
    if model is None:
        raise ValueError(f"no model for '{side.model}'")
    found = backend.pose(
        model,
        _pad(tile, side.pad),
        conf=phase.yolo_conf,
        iou=phase.yolo_iou,
        imgsz=phase.imgsz_side,
        max_det=2,
    )
    pts = best_points(found, (roi[0], roi[1]), side.pad, (roi[2], roi[3]), phase.yolo_conf, side.classes)
    out.points = pts
    out.found = 0 in pts and 1 in pts
    if out.found:
        out.dx = pts[1][0] - pts[0][0]
        lo, hi = side.dx_range
        out.ok = lo <= out.dx <= hi
    else:
        out.ok = False
    return out


# -- whole strip -------------------------------------------------------------------------------------
def check_strip(
    image: np.ndarray,
    phase: PhaseCheck,
    models: dict[str, ModelHandle],
    backend: InferenceBackend,
    annotate: bool = True,
) -> StripResult:
    """Check one position strip (BGR). ``models`` maps the part's model names to loaded handles."""
    if image is None or image.ndim != 3:
        raise ValueError("a BGR strip image is needed")
    band, oy = crop_vertical(
        image, phase.crop_from_top, phase.crop_from_bottom, phase.crop_height, phase.crop_top_half_fallback
    )
    proc, ox = side_trim(band, phase.trim_left, phase.trim_right)
    h, w = proc.shape[:2]
    lroi, rroi = end_tiles(w, h, phase.left_width, phase.right_width)

    def glob(r: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        return (r[0] + ox, r[1] + oy, r[2], r[3])

    def tile(r: tuple[int, int, int, int]) -> np.ndarray:
        return proc[r[1] : r[1] + r[3], r[0] : r[0] + r[2]]

    left = check_side(backend, models.get(phase.left.model), phase.left, tile(lroi), glob(lroi), phase)
    right = check_side(backend, models.get(phase.right.model), phase.right, tile(rroi), glob(rroi), phase)

    center: list[TileResult] | None = None
    c = phase.center
    if c is not None and c.enabled:
        handle = models.get(c.model)
        if handle is None:
            raise ValueError(f"no model for '{c.model}'")
        if handle.task != "classify":
            raise ValueError(f"centre check needs a classifier, '{c.model}' is a {handle.task} model")
        x0 = max(0, min(lroi[2], w))
        x1 = max(x0, min(w - rroi[2], w))
        windows = sliding_windows(x1 - x0, c.tile_width, c.overlap_pct)
        tiles = [_pad(proc[0:h, x0 + x : x0 + x + tw], c.pad) for x, tw in windows]
        probs = backend.classify(handle, tiles, imgsz=phase.imgsz_center) if tiles else []
        center = []
        for (x, tw), pr in zip(windows, probs, strict=True):
            i = int(np.argmax(pr.probs)) if pr.probs else None
            conf = float(pr.probs[i]) if i is not None else None
            ok = i is not None and c.ok_class in (i, pr.names[i])  # a name; an older part file has the id
            center.append(TileResult((x0 + x + ox, oy, tw, h), i, conf, ok))

    lr_ok = left.ok and right.ok
    center_ok = True if center is None else (bool(center) and all(t.ok for t in center))
    res = StripResult(
        ok=lr_ok and center_ok, left=left, right=right, center=center, center_enabled=center is not None
    )
    if annotate:
        res.annotated = draw_strip(image, res)
    return res


def draw_strip(image: np.ndarray, res: StripResult) -> np.ndarray:
    """The result picture of one strip (a copy): keypoints, side borders and labels, centre tiles."""
    out = image.copy()
    for side, tag, dot in ((res.left, "LEFT", GREEN), (res.right, "RIGHT", BLUE)):
        x, y, w, h = side.roi
        for px, py in side.points.values():
            cv2.circle(out, (int(px), int(py)), 3, dot, -1, cv2.LINE_AA)
        color = GREY if side.state == "off" else (GREEN if side.ok else RED)
        cv2.rectangle(out, (x, y), (x + w - 1, y + h - 1), color, 3 if side.enabled else 1, cv2.LINE_AA)
        label = {"off": "OFF", "missing": "MISSING", "ok": "OK", "ng": "NG"}[side.state]
        text = f"{tag} {label}" + (f" {side.dx:+.1f}" if side.dx is not None else "")
        cv2.putText(out, text, (x + 6, max(18, y + 22)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2, cv2.LINE_AA)
    for t in res.center or []:
        x, y, w, h = t.roi
        color = GREEN if t.ok else RED
        cv2.rectangle(out, (x, y), (x + w - 1, y + h - 1), color, 1, cv2.LINE_AA)
        if not t.ok:
            cv2.putText(
                out, "NG", (x + 6, max(18, y + 22)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 1, cv2.LINE_AA
            )
    return out
