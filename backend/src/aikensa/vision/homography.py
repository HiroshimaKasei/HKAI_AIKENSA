"""Camera -> canvas homography from the template board.

Same idea as the legacy ``calculateHomography_template`` (match ChArUco ids against the template,
``cv2.findHomography(RANSAC, 5.0)``) with three improvements:

* template corner positions come from the canvas spec (exact) instead of re-detecting the template PNG;
* corners are detected on the raw frame and undistorted as *points* (no image resampling);
* the RANSAC result is refined by least squares on the inliers and its error is reported.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from aikensa.domain.calibration import BoardSpec, CanvasSpec
from aikensa.vision.boards import BoardDetection, BoardError, canvas_corner_positions, is_well_spread
from aikensa.vision.intrinsics import Lens


@dataclass(frozen=True)
class HomographyResult:
    matrix: np.ndarray  # (3, 3): undistorted camera px -> canvas px
    n_corners: int
    n_inliers: int
    rms_px: float  # canvas px, inliers
    max_px: float
    footprint: np.ndarray  # (4, 2) canvas px of the frame corners (TL, TR, BR, BL)


def estimate(
    image_points: np.ndarray,
    corner_ids: np.ndarray,
    canvas: CanvasSpec,
    board: BoardSpec,
    image_size: tuple[int, int],
    lens: Lens | None = None,
    ransac_threshold_px: float = 5.0,
) -> HomographyResult:
    """``image_points`` are raw frame px of template corners ``corner_ids``."""
    ids = np.asarray(corner_ids, np.int64).reshape(-1)
    pts = np.asarray(image_points, np.float64).reshape(-1, 2)
    if len(ids) != len(pts):
        raise BoardError("image_points and corner_ids differ in length")
    if np.any(ids < 0) or np.any(ids >= board.corner_count):
        raise BoardError("corner id outside the template board")
    if len(ids) < board.min_corners:
        raise BoardError(f"only {len(ids)} template corners (need {board.min_corners})")
    det = BoardDetection(pts.astype(np.float32), ids.astype(np.int32), 0, image_size)
    if not is_well_spread(det, board):
        raise BoardError("template corners lie on one line")
    src = lens.undistort_points(pts) if lens is not None else pts
    dst = canvas_corner_positions(canvas, board)[ids]
    h, mask = cv2.findHomography(src, dst, cv2.RANSAC, ransac_threshold_px)
    if h is None:
        raise BoardError("homography estimation failed")
    inl = mask.reshape(-1).astype(bool)
    if inl.sum() < max(board.min_corners, 4):
        raise BoardError(f"only {int(inl.sum())} RANSAC inliers")
    h_ref, _ = cv2.findHomography(src[inl], dst[inl], 0)
    if h_ref is not None:
        h = h_ref
    h = h / h[2, 2]
    proj = cv2.perspectiveTransform(src.reshape(-1, 1, 2), h).reshape(-1, 2)
    err = np.linalg.norm(proj - dst, axis=1)[inl]
    w, hh = image_size
    frame = np.array([[0, 0], [w - 1, 0], [w - 1, hh - 1], [0, hh - 1]], np.float64)
    if lens is not None:
        frame = lens.undistort_points(frame)
    footprint = cv2.perspectiveTransform(frame.reshape(-1, 1, 2), h).reshape(-1, 2)
    return HomographyResult(
        matrix=h,
        n_corners=len(ids),
        n_inliers=int(inl.sum()),
        rms_px=float(np.sqrt(np.mean(err**2))),
        max_px=float(err.max()),
        footprint=footprint,
    )
