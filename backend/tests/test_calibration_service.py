"""Calibration service + API on a simulated two-camera station (rendered boards, known geometry)."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.calibration.service import CalibrationError, CalibrationService
from aikensa.core.paths import AppPaths
from aikensa.core.settings import Settings
from aikensa.domain.calibration import LEGACY_INTRINSIC_BOARD, LEGACY_TEMPLATE_BOARD, CanvasSpec
from aikensa.domain.station import StationConfig
from aikensa.imageio import imwrite
from aikensa.vision import boards, synthetic

SIZE = (1280, 854)
CANVAS = CanvasSpec(width=1688, height=910, board_origin_px=(200.0, 25.3), square_px=42.9)

STATION = {
    "id": "calib",
    "name": "calibration test",
    "cameras": [
        {"id": "cam1", "driver": "file", "path": "samples/cam1", "fps": 20},
        {"id": "cam2", "driver": "file", "path": "samples/cam2", "fps": 20},
    ],
    "io": {"driver": "sim"},
    "calibration": {
        "canvas": CANVAS.model_dump(mode="json"),
        "profiles": ["default", "high"],
        "intrinsics": {"min_views": 6},
    },
}


@pytest.fixture(scope="module")
def scene() -> dict:
    lens = synthetic.demo_lens(SIZE)
    hs = synthetic.demo_two_camera_homographies(CANVAS, SIZE)
    canvas_img = boards.render_canvas(CANVAS, LEGACY_TEMPLATE_BOARD, px_per_square=43)
    tmpl = {
        cam: cv2.cvtColor(
            synthetic.template_view(CANVAS, LEGACY_TEMPLATE_BOARD, h, lens, SIZE, canvas_img),
            cv2.COLOR_GRAY2BGR,
        )
        for cam, h in hs.items()
    }
    views = [
        cv2.cvtColor(v, cv2.COLOR_GRAY2BGR)
        for v in synthetic.random_board_views(LEGACY_INTRINSIC_BOARD, lens, 9, np.random.default_rng(3))
    ]
    return {"template": tmpl, "views": views}


class FakeCameras:
    """Frame getter: each camera shows whatever image the test puts in front of it."""

    def __init__(self) -> None:
        self.current: dict[str, np.ndarray] = {}

    def __call__(self, camera_id: str, fresh: bool) -> np.ndarray | None:
        return self.current.get(camera_id)


@pytest.fixture
def svc(tmp_path: Path) -> tuple[CalibrationService, FakeCameras]:
    station = StationConfig.model_validate(STATION)
    cams = FakeCameras()
    return CalibrationService(station, AppPaths(tmp_path, tmp_path / "data"), cams), cams


def test_full_wizard_flow(svc: tuple[CalibrationService, FakeCameras], scene: dict) -> None:
    s, cams = svc
    # 1) homographies first, without lens calibration (allowed; raw px)
    for cam in ("cam1", "cam2"):
        cams.current[cam] = scene["template"][cam]
        out = s.estimate_homography("default", cam, save=True)
        assert out["saved"] and not out["undistorted"]
    st = s.status()
    assert st["profiles"][0]["ready"] and not st["profiles"][1]["ready"]

    # 2) intrinsic views for cam1: template image is rejected, a repeated view is rejected
    cams.current["cam1"] = scene["template"]["cam1"]
    assert not s.add_view("cam1")["accepted"]
    accepted = 0
    for v in scene["views"]:
        cams.current["cam1"] = v
        r = s.add_view("cam1")
        accepted += r["accepted"]
    assert accepted >= 6
    cams.current["cam1"] = scene["views"][-1]
    dup = s.add_view("cam1")
    assert not dup["accepted"] and "moved" in dup["reason"]
    assert len(list((s.store.root / "views" / "cam1").rglob("*.png"))) == accepted

    # 3) solve + save -> the stored cam1 homography is recomputed with the new lens, not left stale
    res = s.solve_intrinsics("cam1", save=True)
    assert res["saved"] and res["record"]["rms_px"] < 0.5
    assert res["recomputed_profiles"] == ["default"]
    prof = s.store.load_profile("default")
    assert prof is not None
    assert prof.cameras["cam1"].intrinsics_id == res["record"]["id"]
    assert s.homography_problem(prof.cameras["cam1"], prof) is None
    # the coverage map of the saved lens: corners detected once from the saved views, then cached
    with pytest.raises(CalibrationError, match="no lens calibration"):
        s.lens_quality("cam2")
    lq = s.lens_quality("cam1")
    q = lq["quality"]
    assert lq["problem"] is None and lq["error"] is None and len(lq["files"]) == accepted
    assert q is not None and len(q["view_rms_px"]) == accepted
    assert all(e is not None and e < 0.5 for e in q["view_rms_px"])
    assert 0 < q["covered"] <= 1 and q["edge_shift_px"] > 0 and len(q["corner_shift_px"]) == 4
    assert {lv for row in q["level"] for lv in row} <= {"good", "thin", "none", "poor"}
    assert sum(map(sum, q["corners"])) >= len(q["points"]) > 0
    cache = s.store.data_dir / lq["views_dir"] / "corners.json"
    stamp = cache.stat().st_mtime_ns
    assert s.lens_quality("cam1")["quality"] == q and cache.stat().st_mtime_ns == stamp
    # an uncalibrated cam2 would still merge (raw px) but with edge errors -> calibrate it too
    for v in scene["views"]:
        cams.current["cam2"] = v
        s.add_view("cam2")
    assert s.solve_intrinsics("cam2", save=True)["recomputed_profiles"] == ["default"]

    # 4) merge: template corners land where the canvas spec says
    cams.current.update(scene["template"])
    canvas, missing = s.merge("default", 1.0)
    assert missing == []
    det = boards.detect(canvas, LEGACY_TEMPLATE_BOARD)
    assert det.count == LEGACY_TEMPLATE_BOARD.corner_count
    exp = boards.canvas_corner_positions(CANVAS, LEGACY_TEMPLATE_BOARD)[det.ids]
    assert np.abs(exp - det.corners).max() < 1.0
    cap = s.capture_merged("default")
    assert (s.paths.data_dir / cap["path"]).is_file()

    # 5) history keeps the replaced profile
    assert list(s.store.history_dir.glob("homography-default-*.yaml"))

    # 6) both cameras turned 180 deg (Settings → カメラ): lens + homographies are converted, not redone
    lens_before = s.store.load_intrinsics("cam1")
    assert lens_before is not None
    turned = {**STATION, "cameras": [{**c, "rotate_180": True} for c in STATION["cameras"]]}
    moved = s.rebind_cameras(StationConfig.model_validate(turned))
    assert "lens cam1 converted (180°)" in moved and "homography default/cam2 converted (180°)" in moved
    rec = s.store.load_intrinsics("cam1")
    assert rec is not None and rec.rotate_180 and rec.converted_from == lens_before.id
    assert s.intrinsics_problem(rec) is None
    prof = s.store.load_profile("default")
    assert prof is not None and prof.cameras["cam1"].intrinsics_id == rec.id
    assert all(s.homography_problem(e, prof) is None for e in prof.cameras.values())
    assert list(s.store.history_dir.glob("intrinsics-cam1-*.yaml"))
    cams.current = {cam: cv2.rotate(img, cv2.ROTATE_180) for cam, img in scene["template"].items()}
    canvas, missing = s.merge("default", 1.0)
    assert missing == []
    det = boards.detect(canvas, LEGACY_TEMPLATE_BOARD)
    assert det.count == LEGACY_TEMPLATE_BOARD.corner_count
    exp = boards.canvas_corner_positions(CANVAS, LEGACY_TEMPLATE_BOARD)[det.ids]
    assert np.abs(exp - det.corners).max() < 1.0  # the same canvas as before the turn
    lq = s.lens_quality("cam1")  # the saved views were taken the other way round: their corners are turned
    assert lq["views_rotated"] and lq["quality"] is not None
    assert all(e is not None and e < 0.5 for e in lq["quality"]["view_rms_px"])
    # turned back: converted again, and the saved views match the image again
    s.rebind_cameras(StationConfig.model_validate(STATION))
    back = s.store.load_intrinsics("cam1")
    assert back is not None and not back.rotate_180 and back.views_rotate_180 is None
    assert np.allclose(back.camera_matrix, lens_before.camera_matrix)
    assert np.allclose(back.dist_coeffs, lens_before.dist_coeffs)
    assert not s.lens_quality("cam1")["views_rotated"]


def test_stale_homography_is_excluded(svc: tuple[CalibrationService, FakeCameras], scene: dict) -> None:
    s, cams = svc
    cams.current.update(scene["template"])
    s.estimate_homography("default", "cam1", save=True)
    s.estimate_homography("default", "cam2", save=True)
    # simulate a homography whose lens record disappeared/changed and has no raw points
    prof = s.store.load_profile("default")
    assert prof is not None
    prof.cameras["cam2"].intrinsics_id = "some-old-lens"
    prof.cameras["cam2"].image_points = None
    s.store.save_profile(prof)
    s._invalidate()
    st = s.status()["profiles"][0]
    assert not st["ready"]
    assert st["cameras"][1]["problem"] == "lens calibration changed"
    assert s.merger("default", 0.5).camera_ids == ["cam1"]  # stale camera is left out, not merged wrongly


def test_errors(svc: tuple[CalibrationService, FakeCameras]) -> None:
    s, cams = svc
    with pytest.raises(CalibrationError):
        s.estimate_homography("default", "cam1")  # no frame
    with pytest.raises(KeyError):
        s.estimate_homography("nope", "cam1")
    with pytest.raises(KeyError):
        s.detect("cam9", "intrinsic")
    cams.current["cam1"] = np.zeros((SIZE[1], SIZE[0], 3), np.uint8)
    with pytest.raises(CalibrationError):
        s.solve_intrinsics("cam1")  # no views
    with pytest.raises(CalibrationError):
        s.merge("default")  # nothing calibrated


def test_legacy_import(tmp_path: Path, svc: tuple[CalibrationService, FakeCameras]) -> None:
    from aikensa.calibration.legacy import import_legacy

    s, _ = svc
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    k = [[9000.0, 0, 640], [0, 9000.0, -20], [0, 0, 1]]  # cy < 0 like 7GO cam0 -> warning
    (legacy / "Calibration_camera_0.yaml").write_text(
        yaml.safe_dump({"camera_matrix": k, "distortion_coefficients": [[0.1, 0, 0, 0, 0]]}), encoding="utf-8"
    )
    (legacy / "homography_param_cam1.yaml").write_text(yaml.safe_dump(np.eye(3).tolist()), encoding="utf-8")
    (legacy / "homography_param_cam2.yaml").write_text(
        yaml.safe_dump((2 * np.eye(3)).tolist()), encoding="utf-8"
    )
    rep = import_legacy(legacy, s.store, s.station, SIZE)
    assert any("principal point" in w for w in rep.warnings)
    assert any("Calibration_camera_1" in w for w in rep.warnings)
    prof = s.store.load_profile("default")
    assert prof is not None and set(prof.cameras) == {"cam1", "cam2"}
    assert prof.cameras["cam2"].homography[0][0] == pytest.approx(1.0)  # normalized
    assert s.status()["profiles"][0]["ready"]


# -- API -----------------------------------------------------------------------------------------
@pytest.fixture
def api(tmp_path: Path, scene: dict) -> Iterator[TestClient]:
    (tmp_path / "config" / "stations").mkdir(parents=True)
    (tmp_path / "config" / "stations" / "calib.yaml").write_text(yaml.safe_dump(STATION), encoding="utf-8")
    for cam, img in scene["template"].items():
        imwrite(tmp_path / "data" / "samples" / cam / "tmpl.png", img)
    from aikensa.api.app import create_app

    app = create_app(Settings(station="calib", home=tmp_path), configure_logging=False)
    with TestClient(app) as c:
        yield c


def test_api_calibration_and_merge(api: TestClient) -> None:
    st = api.get("/api/calibration").json()
    assert st["template_board"]["squares"] == [30, 20] and st["profiles"][0]["ready"] is False

    d = api.post("/api/calibration/cameras/cam1/detect", params={"board": "template"}).json()
    jpeg = base64.b64decode(d["image_jpeg_b64"])  # the frame the overlay belongs to
    assert jpeg[:2] == bytes([0xFF, 0xD8])
    assert d["corners"] > 100 and min(p[0] for p in d["points"]) >= 0 and max(p[0] for p in d["points"]) <= 1

    assert api.get("/api/merge/default/snapshot.jpg").status_code == 422  # not calibrated yet
    for cam in ("cam1", "cam2"):
        r = api.post(f"/api/calibration/profiles/default/cameras/{cam}/homography", params={"save": True})
        assert r.status_code == 200, r.text
        assert r.json()["record"]["rms_px"] < 1.0
    assert api.get("/api/calibration").json()["profiles"][0]["ready"] is True

    info = api.get("/api/merge/default").json()
    assert info["cameras"] == ["cam1", "cam2"] and info["canvas_width"] == CANVAS.width
    snap = api.get(
        "/api/merge/default/snapshot.jpg", params={"x": 100, "y": 100, "w": 400, "h": 200, "scale": 1}
    )
    assert snap.status_code == 200 and snap.headers["content-type"] == "image/jpeg"
    img = cv2.imdecode(np.frombuffer(snap.content, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[:2] == (200, 400)

    v = api.post("/api/calibration/cameras/cam1/views").json()
    assert v["accepted"] is False and v["count"] == 0

    assert api.post("/api/calibration/profiles/nope/cameras/cam1/homography").status_code == 404
    assert api.post("/api/calibration/cameras/cam9/detect").status_code == 404

    with api.websocket_connect("/ws/merge/default/preview?fps=5") as ws:
        data = ws.receive_bytes()
        assert data[:2] == b"\xff\xd8"


def test_lens_is_bound_to_station_and_camera(
    tmp_path: Path, svc: tuple[CalibrationService, FakeCameras]
) -> None:
    from datetime import datetime

    from aikensa.domain.calibration import IntrinsicsRecord

    s, _ = svc
    assert s.store.root.name == "calib"  # per-station folder: another station on this PC can't see it
    rec = IntrinsicsRecord(
        id="x",
        camera_id="cam1",
        created_at=datetime.now(),
        image_size=SIZE,
        camera_key="ic4:99999999",  # made for a different physical camera
        camera_matrix=np.eye(3).tolist(),
        dist_coeffs=[0, 0, 0, 0, 0],
    )
    s.store.save_intrinsics(rec)
    assert "camera" in (s.intrinsics_problem(rec) or "")
    assert s.lens("cam1")[0] is None
    s.store.save_intrinsics(rec.model_copy(update={"camera_key": "file:samples/cam1"}))
    assert s.lens("cam1")[0] is not None


# -- manual merge adjustment ---------------------------------------------------------------------
def _corners(img: np.ndarray) -> dict[int, np.ndarray]:
    det = boards.detect(img, LEGACY_TEMPLATE_BOARD)
    return {int(i): c for i, c in zip(det.ids, det.corners, strict=True)}


def _shift(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ca, cb = _corners(a), _corners(b)
    common = sorted(set(ca) & set(cb))
    assert len(common) > 100
    return np.array([cb[i] - ca[i] for i in common])


def test_adjusted_homography_math() -> None:
    from aikensa.calibration.service import adjusted_homography, footprint_center
    from aikensa.domain.calibration import MergeAdjust

    h = np.array([[1.1, 0.02, 30.0], [-0.01, 1.05, 12.0], [1e-5, 2e-6, 1.0]])
    size = (1280, 854)
    piv = np.array(footprint_center(h, size))
    out = adjusted_homography(h, size, MergeAdjust(dx=7, dy=-3, scale=1.02, rotate_deg=0.5))

    def warp(m: np.ndarray, x: float, y: float) -> np.ndarray:
        p = m @ np.array([x, y, 1.0])
        return p[:2] / p[2]

    centre = ((size[0] - 1) / 2, (size[1] - 1) / 2)
    assert np.allclose(warp(out, *centre), piv + np.array([7, -3]))  # the pivot only moves by (dx, dy)
    # another point: distance to the pivot grows by the scale, direction turns by the angle
    v0 = warp(h, 0, 0) - piv
    v1 = warp(out, 0, 0) - (piv + np.array([7, -3]))
    assert np.linalg.norm(v1) / np.linalg.norm(v0) == pytest.approx(1.02)
    ang = np.degrees(np.arctan2(v1[1], v1[0]) - np.arctan2(v0[1], v0[0]))
    assert ang == pytest.approx(0.5)  # +y is down: positive = clockwise on screen
    # identity / None layers leave it untouched; layers compose in order
    assert np.array_equal(adjusted_homography(h, size, None, MergeAdjust()), h)
    a, b = MergeAdjust(dx=4), MergeAdjust(dy=6)
    assert np.allclose(warp(adjusted_homography(h, size, a, b), *centre), piv + np.array([4, 6]))


def test_profile_and_part_adjustments(svc: tuple[CalibrationService, FakeCameras], scene: dict) -> None:
    from aikensa.calibration.service import AdjustDraft
    from aikensa.domain.calibration import MergeAdjust

    s, cams = svc
    cams.current.update(scene["template"])
    for cam in ("cam1", "cam2"):
        s.estimate_homography("default", cam, save=True)
    base, _ = s.merge("default")

    # profile adjustment: both cameras shifted -> every template corner moves by the same amount
    for cam in ("cam1", "cam2"):
        s.set_profile_adjust("default", cam, MergeAdjust(dx=12, dy=-7))
    moved, _ = s.merge("default")
    d = _shift(base, moved)
    assert np.abs(d - [12, -7]).max() < 0.6
    assert s.status()["profiles"][0]["adjust"]["cam1"].dx == 12

    # part adjustment layers on top, only when that part is asked for
    for cam in ("cam1", "cam2"):
        pa = s.set_part_adjust("MMC/X/080P", "default", cam, MergeAdjust(dx=5))
    assert set(pa.cameras) == {"cam1", "cam2"}
    part_img, _ = s.merge("default", part="MMC/X/080P")
    assert np.abs(_shift(base, part_img) - [17, -7]).max() < 0.6
    assert np.abs(_shift(base, s.merge("default")[0]) - [12, -7]).max() < 0.6
    info = s.adjust_info("default", "MMC/X/080P")
    assert info["part_adjust"]["cam1"].dx == 5 and set(info["pivots"]) == {"cam1", "cam2"}

    # a part adjustment saved for another profile is ignored on this one
    s.set_part_adjust("OTHER", "high", "cam1", MergeAdjust(dx=50))
    assert np.abs(_shift(base, s.merge("default", part="OTHER")[0]) - [12, -7]).max() < 0.6

    # a draft is previewed but not saved
    draft = AdjustDraft("profile", "cam1", MergeAdjust(dx=12, dy=-7, scale=1.0))
    s.merge("default", draft=draft)
    with pytest.raises(CalibrationError):
        s.merge("default", draft=AdjustDraft("part", "cam1", MergeAdjust(dx=1)))  # part draft needs the part
    with pytest.raises(KeyError):
        s.merge("default", draft=AdjustDraft("profile", "cam9", MergeAdjust(dx=1)))
    assert s.store.load_profile("default").adjust["cam1"].dx == 12  # type: ignore[union-attr]

    # persisted (a fresh service sees it), previous files archived
    s2 = CalibrationService(s.station, s.paths, cams)
    assert s2.adjust_info("default", "MMC/X/080P")["part_adjust"]["cam2"].dx == 5
    assert list(s.store.history_dir.glob("part-MMC__X__080P-*.yaml"))

    # identity removes it; re-estimating a camera's homography resets that camera's profile adjustment
    s.set_part_adjust("MMC/X/080P", "default", "cam1", MergeAdjust())
    assert set(s.part_adjust("MMC/X/080P").cameras) == {"cam2"}  # type: ignore[union-attr]
    s.estimate_homography("default", "cam1", save=True)
    assert set(s.store.load_profile("default").adjust) == {"cam2"}  # type: ignore[union-attr]
    with pytest.raises(CalibrationError):
        s.set_profile_adjust("high", "cam1", MergeAdjust(dx=1))  # nothing to adjust yet


def test_api_merge_adjust(api: TestClient) -> None:
    for cam in ("cam1", "cam2"):
        api.post(f"/api/calibration/profiles/default/cameras/{cam}/homography", params={"save": True})
    r = api.put("/api/merge/default/adjust/cam2", json={"dx": 3.5, "scale": 1.002})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["profile_adjust"]["cam2"]["dx"] == 3.5 and out["part_adjust"] == {}
    assert set(out["pivots"]) == {"cam1", "cam2"}
    assert api.get("/api/merge/default/adjust").json()["profile_adjust"]["cam2"]["scale"] == 1.002
    assert api.get("/api/calibration").json()["profiles"][0]["adjust"]["cam2"]["dx"] == 3.5

    assert api.put("/api/merge/default/adjust/cam2", json={"dx": 900}).status_code == 422  # out of range
    assert api.put("/api/merge/default/adjust/cam9", json={"dx": 1}).status_code == 404
    assert (
        api.put("/api/merge/default/adjust/cam1", json={"dx": 1}, params={"part": "NOPE"}).status_code == 404
    )
    draft = '{"target": "profile", "camera": "cam1", "dx": -4, "rotate_deg": 0.2}'
    snap = api.get("/api/merge/default/snapshot.jpg", params={"draft": draft, "scale": 0.25})
    assert snap.status_code == 200 and snap.content[:2] == b"\xff\xd8"
    assert api.get("/api/merge/default", params={"draft": draft}).status_code == 200
    assert api.get("/api/merge/default/snapshot.jpg", params={"draft": "{bad"}).status_code == 422
    assert (
        api.get("/api/merge/default/adjust").json()["profile_adjust"].get("cam1") is None
    )  # draft not saved
    r = api.put("/api/merge/default/adjust/cam2", json={})  # identity removes it
    assert r.json()["profile_adjust"] == {}


def test_placement_guide_layout(
    svc: tuple[CalibrationService, FakeCameras], scene: dict, tmp_path: Path
) -> None:
    """The template-board placement guide: reference views (station or even split), the board outline in each
    camera image, what part of the board each camera sees, and the overlap between the cameras."""
    import cv2

    s, cams = svc
    lay = s.layout("default")
    sq = CANVAS.square_px
    assert lay["reference_source"] == "default" and [c["camera_id"] for c in lay["cameras"]] == [
        "cam1",
        "cam2",
    ]
    assert all(c["current"] is None and c["reference_visible"] for c in lay["cameras"])
    cols, rows = lay["board"]["squares"]
    for c in lay["cameras"]:
        v = c["reference_visible"]
        assert 1 <= v["col_from"] <= v["col_to"] <= cols and 1 <= v["row_from"] <= v["row_to"] <= rows
    assert len(lay["overlaps"]) == 1 and lay["overlaps"][0]["squares"] == pytest.approx(1.0)
    with pytest.raises(ValueError):
        s.layout("../x")

    # the board outline in the camera, mapped back with the reference view, is the board on the canvas
    bx, by, bw, bh = lay["board"]["rect"]
    for c in lay["cameras"]:
        w, h = c["image_size"]
        hm = cv2.getPerspectiveTransform(
            np.float32([[0, 0], [w, 0], [w, h], [0, h]]), np.float32(c["reference"])
        )
        back = cv2.perspectiveTransform(np.float64(c["reference_board"]).reshape(-1, 1, 2), hm).reshape(-1, 2)
        assert np.allclose(back, [[bx, by], [bx + bw, by], [bx + bw, by + bh], [bx, by + bh]], atol=1e-3)

    # after calibration the current view is shown as well
    cams.current["cam1"] = scene["template"]["cam1"]
    s.estimate_homography("default", "cam1", save=True)
    cur = s.layout("default")["cameras"][0]
    assert cur["current"] is not None and cur["current_visible"]["col_from"] >= 1

    # a station reference (e.g. the legacy 7GO footprints)
    a, b, w = bx + 10.5 * sq, bx + 9.5 * sq, CANVAS.width
    ref = {"cam1": [[0, 0], [a, 0], [a, 900], [0, 900]], "cam2": [[b, 0], [w, 0], [w, 900], [b, 900]]}
    st = StationConfig.model_validate(
        {**STATION, "calibration": {**STATION["calibration"], "reference_views": ref}}
    )
    s2 = CalibrationService(st, AppPaths(tmp_path, tmp_path / "d2"), cams)
    lay2 = s2.layout("default")
    assert lay2["reference_source"] == "station"
    assert lay2["cameras"][0]["reference_visible"]["col_to"] == 11
    assert lay2["cameras"][1]["reference_visible"]["col_from"] == 10
    assert lay2["overlaps"][0]["squares"] == pytest.approx(1.0)
    with pytest.raises(ValueError, match="4 points"):
        StationConfig.model_validate(
            {**STATION, "calibration": {**STATION["calibration"], "reference_views": {"cam1": [[0, 0]]}}}
        )


def test_board_image_endpoint(client: TestClient) -> None:
    r = client.get("/api/calibration/board/template.png?px=10")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_GRAYSCALE)
    assert img.shape == (20 * 10, 30 * 10)
    assert client.get("/api/calibration/board/other.png").status_code == 422


def test_merge_onto_part_plane(svc: tuple[CalibrationService, FakeCameras], scene: dict) -> None:
    """The live part view merges straight onto the part image: same picture as cutting the merged canvas."""
    from aikensa.domain.recipe import ImageSource
    from aikensa.engine.part_image import make_part_image, part_plane

    s, cams = svc
    for cam in ("cam1", "cam2"):
        cams.current[cam] = scene["template"][cam]
        assert s.estimate_homography("default", cam, save=True)["saved"]
    canvas, _ = s.merge("default", 1.0)

    rect = ImageSource(rect=(300, 200, 900, 300))
    part, _ = s.merge("default", 1.0, plane=part_plane(rect))
    ref = make_part_image(canvas, rect)
    assert part.shape == ref.shape == (300, 900, 3)
    assert np.abs(part.astype(int) - ref.astype(int)).mean() < 1.0

    win, _ = s.merge("default", 1.0, plane=part_plane(rect, (100, 50, 200, 120)))  # one window of the part
    assert win.shape == (120, 200, 3)
    assert np.abs(win.astype(int) - ref[50:170, 100:300].astype(int)).mean() < 1.0
    small, _ = s.merge("default", 0.5, plane=part_plane(rect))  # preview scale
    assert small.shape == (150, 450, 3)

    a = np.deg2rad(4.0)  # rotated part (warp): the direct remap matches warping the canvas
    g = np.array([[np.cos(a), np.sin(a), -350], [-np.sin(a), np.cos(a), -150], [0, 0, 1]])
    warp = ImageSource(warp=g.tolist(), size=(800, 260))
    part, _ = s.merge("default", 1.0, plane=part_plane(warp))
    ref = make_part_image(canvas, warp)
    assert part.shape == ref.shape == (260, 800, 3)
    assert np.abs(part.astype(int) - ref.astype(int)).mean() < 6.0

    with pytest.raises(ValueError, match="outside"):
        part_plane(rect, (800, 0, 200, 100))
