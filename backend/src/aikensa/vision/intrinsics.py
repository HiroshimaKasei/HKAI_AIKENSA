"""Per-camera lens calibration (camera matrix + distortion) from intrinsic-board views."""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from aikensa.domain.calibration import BoardSpec
from aikensa.vision.boards import BoardDetection, BoardError, is_well_spread, make_board


@dataclass(frozen=True)
class Lens:
    """What the merge needs from a calibration: K, distortion and the frame size they belong to."""

    camera_matrix: np.ndarray  # (3, 3) float64
    dist_coeffs: np.ndarray  # (N,) float64
    image_size: tuple[int, int]  # (width, height)

    def undistort_points(self, pts: np.ndarray) -> np.ndarray:
        """Raw px -> undistorted px (same camera matrix, like the legacy undistort)."""
        p = np.asarray(pts, np.float64).reshape(-1, 1, 2)
        return cv2.undistortPoints(p, self.camera_matrix, self.dist_coeffs, P=self.camera_matrix).reshape(
            -1, 2
        )

    def scaled(self, f: float) -> Lens:
        """Same lens for frames resized by factor ``f`` (pixel-centre convention)."""
        k = self.camera_matrix.copy()
        k[0, 0] *= f
        k[1, 1] *= f
        k[0, 1] *= f
        k[0, 2] = (k[0, 2] + 0.5) * f - 0.5
        k[1, 2] = (k[1, 2] + 0.5) * f - 0.5
        w, h = self.image_size
        return Lens(k, self.dist_coeffs, (round(w * f), round(h * f)))


@dataclass
class IntrinsicsResult:
    lens: Lens
    rms_px: float
    per_view_rms_px: list[float]
    std_fx_fy_cx_cy: list[float]
    n_views: int
    flags: dict[str, bool] = field(default_factory=dict)


def view_object_image_points(det: BoardDetection, spec: BoardSpec) -> tuple[np.ndarray, np.ndarray]:
    obj, img = make_board(spec).matchImagePoints(det.corners.reshape(-1, 1, 2), det.ids.reshape(-1, 1))
    return obj.astype(np.float32), img.astype(np.float32)


def check_view(det: BoardDetection, spec: BoardSpec) -> str | None:
    """Reason a view is unusable, or None if it is fine."""
    if det.count < spec.min_corners:
        return f"only {det.count} corners (need {spec.min_corners})"
    if not is_well_spread(det, spec):
        return "corners lie on one line"
    return None


def view_moved(prev: BoardDetection, det: BoardDetection, min_px: float = 8.0) -> bool:
    """False when ``det`` shows the board where ``prev`` did (duplicate views add no information)."""
    common, i1, i2 = np.intersect1d(prev.ids, det.ids, return_indices=True)
    if len(common) < 4:
        return True
    return float(np.median(np.linalg.norm(prev.corners[i1] - det.corners[i2], axis=1))) >= min_px


def coverage_grid(
    views: list[BoardDetection], image_size: tuple[int, int], grid: tuple[int, int] = (6, 4)
) -> list[list[int]]:
    """Number of views with corners in each image cell (rows x cols). Corners near the edges matter
    most for the distortion estimate."""
    w, h = image_size
    cols, rows = grid
    out = np.zeros((rows, cols), np.int32)
    for v in views:
        if v.count == 0:
            continue
        cx = np.clip((v.corners[:, 0] / w * cols).astype(int), 0, cols - 1)
        cy = np.clip((v.corners[:, 1] / h * rows).astype(int), 0, rows - 1)
        hit = np.zeros_like(out, dtype=bool)
        hit[cy, cx] = True
        out += hit
    return out.tolist()


def calibrate(
    views: list[BoardDetection], spec: BoardSpec, *, fix_k3: bool = True, fix_tangential: bool = False
) -> IntrinsicsResult:
    if len(views) < 3:
        raise BoardError(f"need at least 3 views, have {len(views)}")
    sizes = {v.image_size for v in views}
    if len(sizes) != 1:
        raise BoardError(f"views have different image sizes: {sorted(sizes)}")
    image_size = sizes.pop()
    obj_pts, img_pts = [], []
    for v in views:
        if (reason := check_view(v, spec)) is not None:
            raise BoardError(f"unusable view: {reason}")
        o, i = view_object_image_points(v, spec)
        obj_pts.append(o)
        img_pts.append(i)
    flags = 0
    if fix_k3:
        flags |= cv2.CALIB_FIX_K3
    if fix_tangential:
        flags |= cv2.CALIB_ZERO_TANGENT_DIST
    rms, k, dist, _r, _t, std_int, _std_ext, per_view = cv2.calibrateCameraExtended(
        obj_pts, img_pts, image_size, None, None, flags=flags
    )
    if not np.isfinite(rms) or not np.all(np.isfinite(k)):
        raise BoardError("calibration did not converge")
    return IntrinsicsResult(
        lens=Lens(k.astype(np.float64), dist.reshape(-1).astype(np.float64), image_size),
        rms_px=float(rms),
        per_view_rms_px=[float(x) for x in per_view.reshape(-1)],
        std_fx_fy_cx_cy=[float(x) for x in std_int.reshape(-1)[:4]],
        n_views=len(views),
        flags={"fix_k3": fix_k3, "fix_tangential": fix_tangential},
    )
