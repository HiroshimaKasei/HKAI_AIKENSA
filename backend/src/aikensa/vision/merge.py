"""Merge camera frames onto the canvas.

Legacy did, per camera and frame: ``remap`` (undistort) -> ``warpPerspective`` to the full canvas ->
``putmask``. Here the undistortion and the homography are fused into **one** remap map per camera
(``initUndistortRectifyMap`` with ``newCameraMatrix = H @ K``), computed once and limited to the
camera's footprint on the canvas: one interpolation instead of two, less memory and time per frame.
Draw order follows the list of warps (later cameras overwrite the overlap, legacy: cam2 over cam1).
Pixels a camera does not see stay black.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from aikensa.vision.intrinsics import Lens


class MergeError(RuntimeError):
    pass


@dataclass(frozen=True)
class CameraWarp:
    camera_id: str
    homography: np.ndarray  # undistorted px (raw px when lens is None) -> canvas px, full scale
    image_size: tuple[int, int]  # (width, height) of the frames
    lens: Lens | None = None


def _scale_matrix(f: float) -> np.ndarray:
    """Pixel-centre scaling, consistent with ``cv2.resize``: x' = (x + 0.5) * f - 0.5."""
    return np.array([[f, 0, 0.5 * f - 0.5], [0, f, 0.5 * f - 0.5], [0, 0, 1]], np.float64)


def _translation(dx: float, dy: float) -> np.ndarray:
    return np.array([[1, 0, dx], [0, 1, dy], [0, 0, 1]], np.float64)


def footprint(h: np.ndarray, size: tuple[int, int], lens: Lens | None, n: int = 32) -> np.ndarray:
    """Outline of a camera image on the canvas, (4n, 2): the image border, distorted as the lens does it."""
    w, hh = size
    t = np.linspace(0, 1, n, endpoint=False)
    edge = np.concatenate(
        [
            np.c_[t * (w - 1), np.zeros(n)],
            np.c_[np.full(n, w - 1), t * (hh - 1)],
            np.c_[(1 - t) * (w - 1), np.full(n, hh - 1)],
            np.c_[np.zeros(n), (1 - t) * (hh - 1)],
        ]
    )
    if lens is not None:
        edge = lens.undistort_points(edge)
    return cv2.perspectiveTransform(edge.reshape(-1, 1, 2), h).reshape(-1, 2)


def row_coverage(prints: dict[str, np.ndarray]) -> list[tuple[str, float, float]]:
    """From where to where the cameras of a row see the canvas, left to right: (camera, x0, x1). Taken in the
    middle half of the height that all of them see, where it is narrowest. Empty when there is no such height
    (cameras in a grid)."""
    if not prints:
        return []
    top = max(float(p[:, 1].min()) for p in prints.values())
    bottom = min(float(p[:, 1].max()) for p in prints.values())
    if bottom - top < 0.5 * min(float(np.ptp(p[:, 1])) for p in prints.values()):
        return []
    out = []
    for cam, p in prints.items():
        q = np.roll(p, -1, axis=0)
        spans = []
        for f in (0.25, 0.5, 0.75):
            y = top + f * (bottom - top)
            hit = (p[:, 1] <= y) != (q[:, 1] <= y)
            a, b = p[hit], q[hit]
            x = a[:, 0] + (y - a[:, 1]) / (b[:, 1] - a[:, 1]) * (b[:, 0] - a[:, 0])
            spans.append((float(x.min()), float(x.max())))
        out.append((cam, max(s[0] for s in spans), min(s[1] for s in spans)))
    return sorted(out, key=lambda s: s[1])


@dataclass
class _Plan:
    warp: CameraWarp
    src_size: tuple[int, int]  # frame size after source scaling
    roi: tuple[int, int, int, int]  # x, y, w, h on the output canvas
    map1: np.ndarray
    map2: np.ndarray
    footprint: np.ndarray  # (N, 2) output-canvas px polygon


class CanvasMerger:
    """Precomputed maps for one profile at one output scale. Immutable after construction; ``merge``
    is thread-safe (it only reads the maps)."""

    def __init__(
        self,
        canvas_size: tuple[int, int],
        warps: list[CameraWarp],
        scale: float = 1.0,
        offsets: dict[str, tuple[float, float]] | None = None,
        source_scale: float | None = None,
    ) -> None:
        if not warps:
            raise MergeError("no camera has a homography")
        if not 0 < scale <= 1:
            raise MergeError("scale must be in (0, 1]")
        self.scale = scale
        self.canvas_size = canvas_size
        self.size = (max(1, round(canvas_size[0] * scale)), max(1, round(canvas_size[1] * scale)))
        # Shrink sources roughly to the output resolution (anti-aliasing + speed); camera px are a bit
        # smaller than canvas px, so keep a little margin.
        f = source_scale if source_scale is not None else min(1.0, scale * 1.25)
        self.source_scale = f
        s_out = _scale_matrix(scale)
        self._plans: list[_Plan] = []
        for w in warps:
            dx, dy = (offsets or {}).get(w.camera_id, (0.0, 0.0))
            lens = w.lens.scaled(f) if (w.lens is not None and f != 1.0) else w.lens
            src_size = (round(w.image_size[0] * f), round(w.image_size[1] * f))
            h_eff = s_out @ _translation(dx, dy) @ w.homography @ np.linalg.inv(_scale_matrix(f))
            outline = footprint(h_eff, src_size, lens)
            roi = self._roi(outline)
            if roi is None:
                continue  # camera not on the canvas at all
            x, y, rw, rh = roi
            k = lens.camera_matrix if lens is not None else np.eye(3)
            dist = lens.dist_coeffs if lens is not None else None
            p = _translation(-x, -y) @ h_eff @ k
            m1, m2 = cv2.initUndistortRectifyMap(k, dist, np.eye(3), p, (rw, rh), cv2.CV_16SC2)
            self._plans.append(_Plan(w, src_size, roi, m1, m2, outline))
        if not self._plans:
            raise MergeError("no camera image lands on the canvas - check the homographies")

    # -- geometry --------------------------------------------------------------------------------
    def _roi(self, footprint: np.ndarray) -> tuple[int, int, int, int] | None:
        W, H = self.size
        fp = footprint[np.all(np.isfinite(footprint), axis=1)]
        if len(fp) == 0:
            return None
        x0 = int(np.clip(np.floor(fp[:, 0].min()) - 2, 0, W))
        y0 = int(np.clip(np.floor(fp[:, 1].min()) - 2, 0, H))
        x1 = int(np.clip(np.ceil(fp[:, 0].max()) + 3, 0, W))
        y1 = int(np.clip(np.ceil(fp[:, 1].max()) + 3, 0, H))
        if x1 <= x0 or y1 <= y0:
            return None
        return x0, y0, x1 - x0, y1 - y0

    @property
    def camera_ids(self) -> list[str]:
        return [p.warp.camera_id for p in self._plans]

    def footprints(self) -> dict[str, list[tuple[float, float]]]:
        """Outline of each camera's image on the output canvas (output px)."""
        return {p.warp.camera_id: [(float(x), float(y)) for x, y in p.footprint] for p in self._plans}

    # -- merging ---------------------------------------------------------------------------------
    def merge(self, frames: dict[str, np.ndarray]) -> tuple[np.ndarray, list[str]]:
        """Returns (canvas BGR, missing camera ids). Frames must have the calibrated size."""
        W, H = self.size
        canvas = np.zeros((H, W, 3), np.uint8)
        missing: list[str] = []
        for p in self._plans:
            img = frames.get(p.warp.camera_id)
            if img is None:
                missing.append(p.warp.camera_id)
                continue
            fw, fh = p.warp.image_size
            if img.shape[:2] != (fh, fw):
                raise MergeError(
                    f"{p.warp.camera_id}: frame is {img.shape[1]}x{img.shape[0]}, "
                    f"calibration is for {fw}x{fh}"
                )
            if img.ndim == 2:
                img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
            if p.src_size != (fw, fh):
                img = cv2.resize(img, p.src_size, interpolation=cv2.INTER_AREA)
            x, y, rw, rh = p.roi
            region = np.ascontiguousarray(canvas[y : y + rh, x : x + rw])
            out = cv2.remap(
                img, p.map1, p.map2, cv2.INTER_LINEAR, dst=region, borderMode=cv2.BORDER_TRANSPARENT
            )
            canvas[y : y + rh, x : x + rw] = out
        return canvas, missing
