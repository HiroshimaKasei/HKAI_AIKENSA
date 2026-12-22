"""Calibration round trips with known ground truth: render boards -> detect -> solve -> compare.

Both boards are tested: the intrinsic board (24x16, DICT_4X4_250) and the template board
(30x20, AprilTag 36h10), on a reduced canvas so the tests run fast.
"""

from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
import yaml

from aikensa.calibration.store import CalibrationStore
from aikensa.domain.calibration import (
    LEGACY_CANVAS,
    LEGACY_INTRINSIC_BOARD,
    LEGACY_TEMPLATE_BOARD,
    BoardSpec,
    CanvasSpec,
    HomographyProfile,
    IntrinsicsRecord,
    MergeAdjust,
)
from aikensa.vision import boards, homography, intrinsics, synthetic
from aikensa.vision.boards import BoardError
from aikensa.vision.intrinsics import Lens
from aikensa.vision.merge import CameraWarp, CanvasMerger, MergeError

SIZE = (1280, 854)
SMALL_CANVAS = CanvasSpec(width=1688, height=910, board_origin_px=(200.0, 25.3), square_px=42.9)


@pytest.fixture(scope="module")
def lens() -> Lens:
    return synthetic.demo_lens(SIZE)


@pytest.fixture(scope="module")
def solved(lens: Lens) -> intrinsics.IntrinsicsResult:
    imgs = synthetic.random_board_views(LEGACY_INTRINSIC_BOARD, lens, 12, np.random.default_rng(1))
    dets = [boards.detect(i, LEGACY_INTRINSIC_BOARD) for i in imgs]
    good = [d for d in dets if intrinsics.check_view(d, LEGACY_INTRINSIC_BOARD) is None]
    assert len(good) >= 8
    return intrinsics.calibrate(good, LEGACY_INTRINSIC_BOARD)


# -- boards ------------------------------------------------------------------------------------
T0 = datetime(2026, 1, 1)


def test_legacy_boards_use_new_charuco_layout() -> None:
    """Even-row boards differ between OpenCV layouts; ours must detect fully only with the new one."""
    for spec in (LEGACY_INTRINSIC_BOARD, LEGACY_TEMPLATE_BOARD):
        assert spec.squares[1] % 2 == 0  # the risky case
        img = boards.render_board(spec, 40, margin_px=40)
        assert boards.detect(img, spec).count == spec.corner_count
        legacy = spec.model_copy(update={"legacy_pattern": True})
        assert boards.detect(img, legacy).count < spec.corner_count // 2


def test_board_spec_validation() -> None:
    with pytest.raises(ValueError):
        BoardSpec(dictionary="DICT_4X4_50", squares=(5, 4), square_length=1, marker_length=1)
    with pytest.raises(BoardError):  # 30x20 board needs 300 markers, dictionary has 50
        boards.make_board(
            BoardSpec(dictionary="DICT_4X4_50", squares=(30, 20), square_length=1, marker_length=0.8)
        )
    with pytest.raises(BoardError):
        boards.make_board(
            BoardSpec(dictionary="DICT_NOPE", squares=(5, 4), square_length=1, marker_length=0.8)
        )


def test_canvas_render_matches_analytic_positions() -> None:
    img = boards.render_canvas(SMALL_CANVAS, LEGACY_TEMPLATE_BOARD, px_per_square=43)
    det = boards.detect(img, LEGACY_TEMPLATE_BOARD)
    assert det.count == LEGACY_TEMPLATE_BOARD.corner_count
    expected = boards.canvas_corner_positions(SMALL_CANVAS, LEGACY_TEMPLATE_BOARD)[det.ids]
    assert np.abs(expected - det.corners).max() < 0.3
    fitted, resid = boards.fit_canvas(img, LEGACY_TEMPLATE_BOARD)
    assert resid < 0.3
    assert fitted.square_px == pytest.approx(SMALL_CANVAS.square_px, abs=0.01)
    assert fitted.board_origin_px == pytest.approx(SMALL_CANVAS.board_origin_px, abs=0.1)


LEGACY_TEMPLATE = (
    Path(__file__).resolve().parents[3]
    / "AIKENSA7GO/aikensa/core/tools/homography_template/homography_template_border.png"
)


@pytest.mark.skipif(not LEGACY_TEMPLATE.is_file(), reason="legacy repo not next to this one")
def test_legacy_canvas_constant_matches_legacy_template() -> None:
    from aikensa.imageio import imread

    img = imread(LEGACY_TEMPLATE)
    det = boards.detect(img, LEGACY_TEMPLATE_BOARD)
    assert det.count == LEGACY_TEMPLATE_BOARD.corner_count
    expected = boards.canvas_corner_positions(LEGACY_CANVAS, LEGACY_TEMPLATE_BOARD)[det.ids]
    assert np.abs(expected - det.corners).max() < 0.5
    assert (img.shape[1], img.shape[0]) == (LEGACY_CANVAS.width, LEGACY_CANVAS.height)


# -- intrinsics ----------------------------------------------------------------------------------
def test_intrinsics_round_trip(lens: Lens, solved: intrinsics.IntrinsicsResult) -> None:
    k, k0 = solved.lens.camera_matrix, lens.camera_matrix
    assert solved.rms_px < 0.5
    assert k[0, 0] == pytest.approx(k0[0, 0], rel=0.01)
    assert k[1, 1] == pytest.approx(k0[1, 1], rel=0.01)
    assert abs(k[0, 2] - k0[0, 2]) < 5 and abs(k[1, 2] - k0[1, 2]) < 5
    # undistortion agrees with the truth across the image (what the merge actually depends on)
    grid = np.stack(np.meshgrid(np.linspace(0, SIZE[0] - 1, 9), np.linspace(0, SIZE[1] - 1, 7)), -1).reshape(
        -1, 2
    )
    a, b = solved.lens.undistort_points(grid), lens.undistort_points(grid)
    # A small focal-length difference is a projective change the homography absorbs; what must agree is
    # the remaining (non-projective) distortion error after the best homography between the two.
    h, _ = cv2.findHomography(a, b, 0)
    resid = cv2.perspectiveTransform(a.reshape(-1, 1, 2), h).reshape(-1, 2) - b
    assert np.abs(resid).max() < 0.5


def test_view_checks() -> None:
    spec = LEGACY_INTRINSIC_BOARD
    empty = boards.BoardDetection(np.zeros((0, 2), np.float32), np.zeros(0, np.int32), 0, SIZE)
    assert intrinsics.check_view(empty, spec) is not None
    ids = np.arange(20, dtype=np.int32)  # first row only -> collinear
    line = boards.BoardDetection(np.c_[ids * 10.0, np.zeros(20)].astype(np.float32), ids, 0, SIZE)
    assert "line" in (intrinsics.check_view(line, spec) or "")
    assert not intrinsics.view_moved(line, line)


def test_lens_scaled_matches_resized_points(lens: Lens) -> None:
    half = lens.scaled(0.5)
    p = np.array([[100.0, 50.0], [1200.0, 800.0], [640.0, 427.0]])
    full = lens.undistort_points(p)
    small = half.undistort_points((p + 0.5) * 0.5 - 0.5)
    assert np.abs(((full + 0.5) * 0.5 - 0.5) - small).max() < 1e-6


# -- homography + merge ------------------------------------------------------------------------
@pytest.fixture(scope="module")
def two_cam_scene(lens: Lens) -> dict:
    hs = synthetic.demo_two_camera_homographies(SMALL_CANVAS, SIZE)
    canvas_img = boards.render_canvas(SMALL_CANVAS, LEGACY_TEMPLATE_BOARD, px_per_square=43)
    views = {
        cam: synthetic.template_view(SMALL_CANVAS, LEGACY_TEMPLATE_BOARD, h, lens, SIZE, canvas_img)
        for cam, h in hs.items()
    }
    return {"truth": hs, "views": views, "canvas_img": canvas_img}


def test_homography_round_trip(two_cam_scene: dict, solved: intrinsics.IntrinsicsResult) -> None:
    grid = np.stack(np.meshgrid(np.linspace(0, SIZE[0] - 1, 9), np.linspace(0, SIZE[1] - 1, 7)), -1).reshape(
        -1, 2
    )
    for cam, view in two_cam_scene["views"].items():
        det = boards.detect(view, LEGACY_TEMPLATE_BOARD)
        res = homography.estimate(
            det.corners, det.ids, SMALL_CANVAS, LEGACY_TEMPLATE_BOARD, SIZE, solved.lens
        )
        assert res.rms_px < 0.5 and res.n_inliers == res.n_corners
        # raw pixel -> canvas, through the solved lens + H vs the true lens + H
        true_lens = synthetic.demo_lens(SIZE)
        got = cv2.perspectiveTransform(solved.lens.undistort_points(grid).reshape(-1, 1, 2), res.matrix)
        want = cv2.perspectiveTransform(
            true_lens.undistort_points(grid).reshape(-1, 1, 2), two_cam_scene["truth"][cam]
        )
        assert np.abs(got - want).max() < 1.5, cam


def test_homography_rejects_too_few_corners() -> None:
    pts = np.array([[0, 0], [10, 0], [0, 10], [10, 10]], np.float64)
    with pytest.raises(BoardError):
        homography.estimate(pts, np.array([0, 1, 29, 30]), SMALL_CANVAS, LEGACY_TEMPLATE_BOARD, SIZE)


def test_merge_reproduces_template(two_cam_scene: dict, solved: intrinsics.IntrinsicsResult) -> None:
    warps = []
    for cam, view in two_cam_scene["views"].items():
        det = boards.detect(view, LEGACY_TEMPLATE_BOARD)
        res = homography.estimate(
            det.corners, det.ids, SMALL_CANVAS, LEGACY_TEMPLATE_BOARD, SIZE, solved.lens
        )
        warps.append(CameraWarp(cam, res.matrix, SIZE, solved.lens))
    frames = {c: cv2.cvtColor(v, cv2.COLOR_GRAY2BGR) for c, v in two_cam_scene["views"].items()}
    merger = CanvasMerger((SMALL_CANVAS.width, SMALL_CANVAS.height), warps)
    canvas, missing = merger.merge(frames)
    assert missing == [] and canvas.shape == (SMALL_CANVAS.height, SMALL_CANVAS.width, 3)
    det = boards.detect(canvas, LEGACY_TEMPLATE_BOARD)
    assert det.count == LEGACY_TEMPLATE_BOARD.corner_count  # the seam does not break the board
    expected = boards.canvas_corner_positions(SMALL_CANVAS, LEGACY_TEMPLATE_BOARD)[det.ids]
    assert np.abs(expected - det.corners).max() < 1.0

    # preview scale: smaller canvas, same geometry
    small, _ = CanvasMerger((SMALL_CANVAS.width, SMALL_CANVAS.height), warps, scale=0.5).merge(frames)
    assert small.shape[:2] == (455, 844)

    # missing camera -> reported, other camera still drawn
    part, missing = merger.merge({"cam1": frames["cam1"]})
    assert missing == ["cam2"] and part.any()

    # wrong frame size is refused instead of producing a wrong merge
    with pytest.raises(MergeError):
        merger.merge({"cam1": frames["cam1"][:100], "cam2": frames["cam2"]})


def test_fused_map_equals_legacy_two_step(lens: Lens) -> None:
    """One remap (undistort + H fused) == legacy remap-then-warpPerspective, up to interpolation noise."""
    h = synthetic.demo_two_camera_homographies(SMALL_CANVAS, SIZE)["cam1"]
    rng = np.random.default_rng(0)
    img = cv2.GaussianBlur(rng.integers(0, 255, (SIZE[1], SIZE[0], 3), dtype=np.uint8), (0, 0), 3)
    m1, m2 = cv2.initUndistortRectifyMap(
        lens.camera_matrix, lens.dist_coeffs, None, lens.camera_matrix, SIZE, cv2.CV_32FC1
    )
    legacy = cv2.warpPerspective(
        cv2.remap(img, m1, m2, cv2.INTER_LINEAR), h, (SMALL_CANVAS.width, SMALL_CANVAS.height)
    )
    fused, _ = CanvasMerger(
        (SMALL_CANVAS.width, SMALL_CANVAS.height), [CameraWarp("cam1", h, SIZE, lens)]
    ).merge({"cam1": img})
    both = (legacy.sum(2) > 0) & (fused.sum(2) > 0)
    both = cv2.erode(both.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)  # ignore borders
    diff = np.abs(legacy.astype(int) - fused.astype(int))[both]
    assert diff.mean() < 1.0 and np.percentile(diff, 99) <= 3


# -- store -------------------------------------------------------------------------------------
def test_store_archives_previous_versions(tmp_path: Path) -> None:
    store = CalibrationStore(tmp_path / "calibration")
    rec = IntrinsicsRecord(
        id="a",
        camera_id="cam1",
        created_at=datetime.now(),
        image_size=(10, 10),
        camera_matrix=np.eye(3).tolist(),
        dist_coeffs=[0, 0, 0, 0, 0],
    )
    store.save_intrinsics(rec)
    store.save_intrinsics(rec.model_copy(update={"id": "b"}))
    loaded = store.load_intrinsics("cam1")
    assert loaded is not None and loaded.id == "b"
    assert len(list(store.history_dir.glob("intrinsics-cam1-*.yaml"))) == 1
    with pytest.raises(ValueError):
        store.intrinsics_path("../evil")


def test_a_calibration_file_is_parsed_once_per_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every live picture and every press asks for the homographies: read again only when changed."""
    store = CalibrationStore(tmp_path / "lab")
    path = store.save_profile(HomographyProfile(name="default", canvas=LEGACY_CANVAS, updated_at=T0))
    parsed: list[int] = []
    load = yaml.safe_load
    monkeypatch.setattr(yaml, "safe_load", lambda text: parsed.append(1) or load(text))

    # just written: a rewrite within the same step of the file clock could keep the stamp, so nothing is kept
    store.load_profile("default")
    store.load_profile("default")
    assert len(parsed) == 2

    old = time.time_ns() - 10_000_000_000
    os.utime(path, ns=(old, old))
    first = store.load_profile("default")
    assert first is not None
    first.adjust["cam1"] = MergeAdjust(dx=5)  # a loaded profile is changed before it is saved: only a copy
    again = store.load_profile("default")
    assert again is not None and again.adjust == {}
    assert len(parsed) == 3

    store.save_profile(first)
    changed = store.load_profile("default")
    assert changed is not None and changed.adjust["cam1"].dx == 5
    path.unlink()
    assert store.load_profile("default") is None


def test_board_to_image_shows_board_and_orientation() -> None:
    """The board fitted to the detected corners: (0, 0) = outer corner before column 1 / row 1. A board
    turned 180° puts that corner at the other end of the image (the orientation check on the 校正 page)."""
    spec = LEGACY_TEMPLATE_BOARD
    cols, rows = spec.squares
    img = boards.render_board(spec, 24, margin_px=30)
    for turned in (False, True):
        im = cv2.rotate(img, cv2.ROTATE_180) if turned else img
        h_img, w_img = im.shape[:2]
        hm = boards.board_to_image(boards.detect(im, spec), spec)
        assert hm is not None
        pts = cv2.perspectiveTransform(np.array([[[0, 0], [cols, rows]]], np.float64), hm)[0]
        start, end = (30 - 0.5, 30 - 0.5), (30 + cols * 24 - 0.5, 30 + rows * 24 - 0.5)
        if turned:
            start, end = (
                (w_img - 1 - start[0], h_img - 1 - start[1]),
                (w_img - 1 - end[0], h_img - 1 - end[1]),
            )
        assert np.allclose(pts[0], start, atol=1.5) and np.allclose(pts[1], end, atol=1.5)
    few = boards.BoardDetection(np.zeros((3, 2), np.float32), np.arange(3), 0, (10, 10))
    assert boards.board_to_image(few, spec) is None
