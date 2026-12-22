"""Synthetic camera images of calibration boards with *known* lens and pose.

Used by the round-trip tests and by ``aikensa calib synth-scene`` (a simulated calibration station):
render -> detect -> calibrate -> compare with the ground truth.
"""

from __future__ import annotations

import cv2
import numpy as np

from aikensa.domain.calibration import BoardSpec, CanvasSpec
from aikensa.vision.boards import render_board, render_canvas
from aikensa.vision.intrinsics import Lens


def render_camera_view(
    plane_img: np.ndarray,
    und_to_plane: np.ndarray,
    image_size: tuple[int, int],
    lens: Lens | None = None,
    fill: int = 255,
) -> np.ndarray:
    """Image a planar picture: raw px -> (undistort) -> undistorted px -> ``und_to_plane`` -> plane px."""
    w, h = image_size
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float64), np.arange(h, dtype=np.float64))
    raw = np.stack([xs.ravel(), ys.ravel()], axis=1)
    und = lens.undistort_points(raw) if lens is not None else raw
    plane = cv2.perspectiveTransform(und.reshape(-1, 1, 2), und_to_plane).reshape(h, w, 2).astype(np.float32)
    return cv2.remap(
        plane_img,
        plane[..., 0],
        plane[..., 1],
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=fill,
    )


def board_px_to_metric(spec: BoardSpec, px_per_square: int) -> np.ndarray:
    """Board image px (pixel centre) -> board object coordinates (same units as square_length)."""
    k = spec.square_length / px_per_square
    return np.array([[k, 0, 0.5 * k], [0, k, 0.5 * k], [0, 0, 1]], np.float64)


def pose_plane_to_und(camera_matrix: np.ndarray, rvec: np.ndarray, tvec: np.ndarray) -> np.ndarray:
    """Homography board object plane (z=0) -> undistorted camera px."""
    r, _ = cv2.Rodrigues(np.asarray(rvec, np.float64))
    return camera_matrix @ np.column_stack([r[:, 0], r[:, 1], np.asarray(tvec, np.float64).reshape(3)])


def random_board_views(
    spec: BoardSpec,
    lens: Lens,
    n: int,
    rng: np.random.Generator,
    px_per_square: int = 24,
    max_tilt_deg: float = 35.0,
    fill_fraction: tuple[float, float] = (0.45, 0.8),
) -> list[np.ndarray]:
    """``n`` gray images of the board at random positions/tilts, partly leaving the frame sometimes."""
    board_img = render_board(spec, px_per_square, margin_px=px_per_square)
    pad = np.array([[1, 0, -px_per_square], [0, 1, -px_per_square], [0, 0, 1]], np.float64)  # margin
    to_metric = board_px_to_metric(spec, px_per_square) @ pad
    w, h = lens.image_size
    fx = lens.camera_matrix[0, 0]
    bw, bh = spec.squares[0] * spec.square_length, spec.squares[1] * spec.square_length
    out = []
    for _ in range(n):
        z = fx * bw / (w * rng.uniform(*fill_fraction))
        tilt = np.deg2rad(rng.uniform(-max_tilt_deg, max_tilt_deg, 2))
        rvec = np.array([tilt[0], tilt[1], np.deg2rad(rng.uniform(-15, 15))])
        # board centre somewhere in the image (normalized), then shift so the centre lands there
        c = np.array([rng.uniform(0.25, 0.75) * w, rng.uniform(0.25, 0.75) * h])
        r, _ = cv2.Rodrigues(rvec)
        centre_obj = r @ np.array([bw / 2, bh / 2, 0])
        ray = np.linalg.inv(lens.camera_matrix) @ np.array([c[0], c[1], 1.0])
        tvec = ray * z - centre_obj
        plane_to_und = pose_plane_to_und(lens.camera_matrix, rvec, tvec) @ to_metric
        out.append(render_camera_view(board_img, np.linalg.inv(plane_to_und), lens.image_size, lens))
    return out


def template_view(
    canvas: CanvasSpec,
    template: BoardSpec,
    und_to_canvas: np.ndarray,
    lens: Lens | None,
    image_size: tuple[int, int],
    canvas_img: np.ndarray | None = None,
) -> np.ndarray:
    """What a camera with homography ``und_to_canvas`` sees of the template board lying on the jig."""
    if canvas_img is None:
        canvas_img = render_canvas(canvas, template, px_per_square=max(8, round(canvas.square_px)))
    return render_camera_view(canvas_img, und_to_canvas, image_size, lens)


def demo_lens(
    image_size: tuple[int, int], fx: float | None = None, k1: float = -0.12, k2: float = 0.25
) -> Lens:
    w, h = image_size
    f = fx or 1.6 * w
    k = np.array([[f, 0, w / 2 - 0.5 + 0.013 * w], [0, f * 1.001, h / 2 - 0.5 - 0.011 * h], [0, 0, 1]])
    return Lens(k, np.array([k1, k2, 0.0004, -0.0003, 0.0]), image_size)


def demo_homographies(
    canvas: CanvasSpec, image_size: tuple[int, int], cameras: list[str]
) -> dict[str, np.ndarray]:
    """1 to 8 cameras side by side over the canvas width, each with some overlap and its own perspective
    (undistorted camera px -> canvas px)."""
    w, h = image_size
    cw, ch = canvas.width, canvas.height
    src = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float32)
    n = len(cameras)
    out = {}
    for i, cam in enumerate(cameras):
        half = (0.5 / n + (0.06 / n if n > 1 else 0.0)) * cw  # 12 % of a camera's share overlaps
        cx = (i + 0.5) / n * cw
        hh = min(half * h / w, 0.5 * ch)  # the camera's aspect ratio
        k = 0.02 * half * (1 if i % 2 == 0 else -1)
        cy = 0.5 * ch
        dst = np.array(
            [[cx - half, cy - hh + k], [cx + half, cy - hh], [cx + half, cy + hh - k], [cx - half, cy + hh]]
        )
        out[cam] = cv2.getPerspectiveTransform(src, dst.astype(np.float32)).astype(np.float64)
    return out


def demo_two_camera_homographies(canvas: CanvasSpec, image_size: tuple[int, int]) -> dict[str, np.ndarray]:
    """Two cameras looking at the left / right part of the canvas with some overlap and perspective."""
    w, h = image_size
    cw, ch = canvas.width, canvas.height
    src = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float64)
    left = np.array([[0.02 * cw, 0.03 * ch], [0.57 * cw, 0.0], [0.56 * cw, 0.97 * ch], [0.03 * cw, 1.0 * ch]])
    right = np.array(
        [[0.44 * cw, 0.01 * ch], [0.98 * cw, 0.04 * ch], [0.99 * cw, 0.99 * ch], [0.45 * cw, 0.98 * ch]]
    )
    return {
        "cam1": cv2.getPerspectiveTransform(src.astype(np.float32), left.astype(np.float32)).astype(
            np.float64
        ),
        "cam2": cv2.getPerspectiveTransform(src.astype(np.float32), right.astype(np.float32)).astype(
            np.float64
        ),
    }
