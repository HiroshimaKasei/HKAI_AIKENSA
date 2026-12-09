"""ChArUco boards: construction from a :class:`BoardSpec`, detection, drawing, printable images.

Thread safety: board objects are cached and only read; a new ``CharucoDetector`` is made per call.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass

import cv2
import numpy as np

from aikensa.domain.calibration import BoardSpec, CanvasSpec


class BoardError(ValueError):
    pass


@functools.lru_cache(maxsize=16)
def make_board(spec: BoardSpec) -> cv2.aruco.CharucoBoard:
    dict_id = getattr(cv2.aruco, spec.dictionary, None)
    if not isinstance(dict_id, int):
        raise BoardError(f"unknown ArUco dictionary '{spec.dictionary}'")
    dictionary = cv2.aruco.getPredefinedDictionary(dict_id)
    if spec.marker_count > dictionary.bytesList.shape[0]:
        raise BoardError(
            f"{spec.dictionary} has {dictionary.bytesList.shape[0]} markers; "
            f"board {spec.squares} needs {spec.marker_count}"
        )
    board = cv2.aruco.CharucoBoard(spec.squares, spec.square_length, spec.marker_length, dictionary)
    board.setLegacyPattern(spec.legacy_pattern)
    return board


@dataclass(frozen=True)
class BoardDetection:
    """ChArUco corners found in one image (raw image pixels, pixel-centre convention)."""

    corners: np.ndarray  # (N, 2) float32
    ids: np.ndarray  # (N,) int32
    marker_count: int
    image_size: tuple[int, int]  # (width, height)

    @property
    def count(self) -> int:
        return len(self.ids)


def to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def detect(image: np.ndarray, spec: BoardSpec) -> BoardDetection:
    """Detect ChArUco corners of ``spec`` in a BGR or gray image."""
    gray = to_gray(image)
    detector = cv2.aruco.CharucoDetector(make_board(spec))
    ch_corners, ch_ids, _m_corners, m_ids = detector.detectBoard(gray)
    size = (gray.shape[1], gray.shape[0])
    n_markers = 0 if m_ids is None else len(m_ids)
    if ch_ids is None or len(ch_ids) == 0:
        return BoardDetection(np.zeros((0, 2), np.float32), np.zeros(0, np.int32), n_markers, size)
    return BoardDetection(
        ch_corners.reshape(-1, 2).astype(np.float32), ch_ids.reshape(-1).astype(np.int32), n_markers, size
    )


def is_well_spread(det: BoardDetection, spec: BoardSpec) -> bool:
    """Corners must span at least 2 board rows and 2 columns (collinear points break the solvers)."""
    if det.count < 4:
        return False
    cols = det.ids % (spec.squares[0] - 1)
    rows = det.ids // (spec.squares[0] - 1)
    return len(np.unique(cols)) >= 2 and len(np.unique(rows)) >= 2


def board_corner_grid(spec: BoardSpec) -> np.ndarray:
    """(corner_count, 2) column/row index (in squares, 1-based from the outer corner) of each id."""
    n_cols = spec.squares[0] - 1
    ids = np.arange(spec.corner_count)
    return np.stack([ids % n_cols + 1, ids // n_cols + 1], axis=1).astype(np.float64)


def board_to_image(det: BoardDetection, spec: BoardSpec) -> np.ndarray | None:
    """Homography from board coordinates (in squares: (0, 0) = the outer corner before column 1 / row 1,
    (cols, rows) = the opposite one) to image pixels, fitted to the detected corners. It draws the whole
    board, its orientation and its column / row numbers over the camera image. None below 6 corners or
    when the fit fails (all corners on one line)."""
    if det.count < 6:
        return None
    grid = board_corner_grid(spec)[np.asarray(det.ids, int)]
    if len(np.unique(grid[:, 0])) < 2 or len(np.unique(grid[:, 1])) < 2:
        return None
    h, _ = cv2.findHomography(grid.astype(np.float32), np.asarray(det.corners, np.float32), 0)
    return None if h is None else h


def canvas_corner_positions(canvas: CanvasSpec, spec: BoardSpec) -> np.ndarray:
    """Canvas pixel position of every ChArUco corner id of the template board, (corner_count, 2)."""
    grid = board_corner_grid(spec)
    return np.asarray(canvas.board_origin_px, np.float64) + grid * canvas.square_px


def fit_canvas(image: np.ndarray, spec: BoardSpec) -> tuple[CanvasSpec, float]:
    """Fit a :class:`CanvasSpec` to a template image (e.g. the legacy template PNG).

    Returns the spec and the max fit residual in px (should be well below 1).
    """
    det = detect(image, spec)
    if det.count < spec.corner_count // 2:
        raise BoardError(f"only {det.count}/{spec.corner_count} template corners found")
    grid = board_corner_grid(spec)[det.ids]
    # x = ox + gx*s, y = oy + gy*s  -> least squares in (ox, oy, s)
    n = det.count
    a = np.zeros((2 * n, 3))
    a[:n, 0], a[:n, 2] = 1, grid[:, 0]
    a[n:, 1], a[n:, 2] = 1, grid[:, 1]
    b = np.concatenate([det.corners[:, 0], det.corners[:, 1]]).astype(np.float64)
    (ox, oy, s), *_ = np.linalg.lstsq(a, b, rcond=None)
    resid = float(np.abs(a @ np.array([ox, oy, s]) - b).max())
    h, w = image.shape[:2]
    spec_out = CanvasSpec(
        width=w, height=h, board_origin_px=(round(ox, 3), round(oy, 3)), square_px=round(s, 4)
    )
    return spec_out, resid


def render_board(spec: BoardSpec, px_per_square: int, margin_px: int = 0) -> np.ndarray:
    """Gray image of the board, exactly ``px_per_square`` per square (for printing / tests)."""
    if px_per_square < 8:
        raise BoardError("px_per_square must be >= 8")
    size = (spec.squares[0] * px_per_square, spec.squares[1] * px_per_square)
    img = make_board(spec).generateImage(size, marginSize=0, borderBits=1)
    if margin_px:
        img = cv2.copyMakeBorder(img, *(margin_px,) * 4, cv2.BORDER_CONSTANT, value=255)
    return img


def render_canvas(canvas: CanvasSpec, spec: BoardSpec, px_per_square: int = 40) -> np.ndarray:
    """Gray canvas image with the template board placed exactly as ``canvas`` defines (for tests)."""
    board = render_board(spec, px_per_square)
    k = canvas.square_px / px_per_square
    ox, oy = canvas.board_origin_px
    # Pixel-centre coordinates: board corner c (in squares) is at board pixel c*p - 0.5 and must land on
    # canvas pixel origin + c*s  ->  x_canvas = origin + (x_board + 0.5) * k
    m = np.array([[k, 0, ox + 0.5 * k], [0, k, oy + 0.5 * k]], np.float64)
    return cv2.warpAffine(board, m, (canvas.width, canvas.height), flags=cv2.INTER_LINEAR, borderValue=255)


def draw_detection(
    image: np.ndarray, det: BoardDetection, color: tuple[int, int, int] = (0, 255, 0)
) -> np.ndarray:
    """Copy of ``image`` (BGR) with detected corners drawn; size of marks scales with the image."""
    out = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR) if image.ndim == 2 else image.copy()
    r = max(3, round(max(out.shape[:2]) / 400))
    for x, y in det.corners:
        cv2.circle(out, (round(float(x)), round(float(y))), r, color, -1, cv2.LINE_AA)
    return out
