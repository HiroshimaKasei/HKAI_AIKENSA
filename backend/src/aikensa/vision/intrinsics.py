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


# -- quality of a saved lens calibration (calibration page) --------------------------------------
GOOD_VIEWS = 3  # a cell seen in this many views constrains the distortion there


@dataclass(frozen=True)
class LensQuality:
    grid: tuple[int, int]  # (cols, rows)
    views: list[list[int]]  # rows x cols: views with corners in the cell
    corners: list[list[int]]  # rows x cols: corners in the cell (all views)
    error_px: list[list[float | None]]  # rows x cols: mean reprojection error, None = no corners
    level: list[list[str]]  # rows x cols: good / thin / none / poor
    points: list[tuple[float, float, float]]  # (x, y, error px) of the corners, thinned out
    view_rms_px: list[float | None]  # per view, re-measured with the saved lens (None = pose failed)
    covered: float  # share of cells at level "good"
    edge_shift_px: float  # largest distortion correction along the image border
    corner_shift_px: list[float]  # correction at the 4 image corners (TL, TR, BR, BL)


def lens_quality(
    views: list[BoardDetection],
    spec: BoardSpec,
    lens: Lens,
    grid: tuple[int, int] = (12, 8),
    poor_px: float = 1.0,
    max_points: int = 3000,
) -> LensQuality:
    """Where on the image a lens calibration is backed by data and how well it fits there.

    Each view's board pose is solved again with the saved lens; the corners are reprojected and the
    error is averaged per image cell. A cell with no corners is extrapolated by the lens model (level
    ``none``), with fewer than ``GOOD_VIEWS`` views it is ``thin``, with a mean error above ``poor_px`` it is
    ``poor``."""
    w, h = lens.image_size
    cols, rows = grid
    nviews = np.zeros((rows, cols), np.int32)
    ncorn = np.zeros((rows, cols), np.int32)
    err_sum = np.zeros((rows, cols), np.float64)
    pts: list[tuple[float, float, float]] = []
    view_rms: list[float | None] = []
    k, d = lens.camera_matrix, lens.dist_coeffs
    for v in views:
        if v.count < 4:
            view_rms.append(None)
            continue
        obj, img = view_object_image_points(v, spec)
        ok, rvec, tvec = cv2.solvePnP(obj, img, k, d)
        if not ok:
            view_rms.append(None)
            continue
        proj, _ = cv2.projectPoints(obj, rvec, tvec, k, d)
        p = img.reshape(-1, 2).astype(np.float64)
        e = np.linalg.norm(proj.reshape(-1, 2) - p, axis=1)
        view_rms.append(float(np.sqrt(np.mean(e**2))))
        cx = np.clip((p[:, 0] / w * cols).astype(int), 0, cols - 1)
        cy = np.clip((p[:, 1] / h * rows).astype(int), 0, rows - 1)
        hit = np.zeros((rows, cols), bool)
        hit[cy, cx] = True
        nviews += hit
        np.add.at(ncorn, (cy, cx), 1)
        np.add.at(err_sum, (cy, cx), e)
        pts.extend(zip(p[:, 0].tolist(), p[:, 1].tolist(), e.tolist(), strict=True))
    if len(pts) > max_points:
        step = len(pts) / max_points
        pts = [pts[int(i * step)] for i in range(max_points)]
    err = np.where(ncorn > 0, err_sum / np.maximum(ncorn, 1), np.nan)
    level = np.full((rows, cols), "good", object)
    level[nviews < GOOD_VIEWS] = "thin"
    level[(ncorn > 0) & (err > poor_px)] = "poor"
    level[ncorn == 0] = "none"
    # distortion correction along the border (how much the lens model moves edge pixels)
    n = 64
    xs, ys = np.linspace(0, w - 1, n), np.linspace(0, h - 1, n)
    border = np.concatenate(
        [
            np.c_[xs, np.zeros(n)],
            np.c_[np.full(n, w - 1), ys],
            np.c_[xs, np.full(n, h - 1)],
            np.c_[np.zeros(n), ys],
        ]
    )
    shift = np.linalg.norm(lens.undistort_points(border) - border, axis=1)
    corners4 = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float64)
    cshift = np.linalg.norm(lens.undistort_points(corners4) - corners4, axis=1)
    return LensQuality(
        grid=grid,
        views=nviews.tolist(),
        corners=ncorn.tolist(),
        error_px=[[None if np.isnan(x) else round(float(x), 3) for x in row] for row in err],
        level=level.tolist(),
        points=[(round(x, 1), round(y, 1), round(e, 3)) for x, y, e in pts],
        view_rms_px=view_rms,
        covered=float(np.mean(level == "good")),
        edge_shift_px=float(shift.max()),
        corner_shift_px=[round(float(x), 2) for x in cshift],
    )


# -- 180 deg image rotation (Settings → カメラ) -------------------------------------------------------
def rotation_180(image_size: tuple[int, int]) -> np.ndarray:
    """Pixel map of an image turned 180 deg: (x, y) -> (w-1-x, h-1-y), pixel centres. Its own inverse."""
    w, h = image_size
    return np.array([[-1.0, 0.0, w - 1.0], [0.0, -1.0, h - 1.0], [0.0, 0.0, 1.0]])


def rotate_lens_180(
    camera_matrix: np.ndarray, dist_coeffs: np.ndarray, image_size: tuple[int, int]
) -> tuple[np.ndarray, np.ndarray]:
    """The same lens seen through an image turned 180 deg - exact, no recalibration.

    Turning the image is x, y -> -x, -y in normalised camera coordinates: the principal point is mirrored,
    focal lengths, skew and the radial terms stay, and the odd terms of OpenCV's model change sign
    (tangential p1, p2; thin prism s1..s4; tilt tau_x, tau_y)."""
    w, h = image_size
    k = np.asarray(camera_matrix, np.float64).copy()
    k[0, 2] = (w - 1) - k[0, 2]
    k[1, 2] = (h - 1) - k[1, 2]
    d = np.asarray(dist_coeffs, np.float64).reshape(-1).copy()
    for i in (2, 3, 8, 9, 10, 11, 12, 13):
        if i < len(d):
            d[i] = -d[i]
    return k, d


def rotate_points_180(points: np.ndarray, image_size: tuple[int, int]) -> np.ndarray:
    w, h = image_size
    p = np.asarray(points, np.float64).reshape(-1, 2)
    return np.c_[(w - 1) - p[:, 0], (h - 1) - p[:, 1]]
