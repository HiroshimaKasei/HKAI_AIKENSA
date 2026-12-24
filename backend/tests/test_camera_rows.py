"""Boards for 1 to 8 cameras (config/calibration_boards.yaml), a row of cameras that grows, the lock on the
number of cameras, and parts whose cameras are gone (never judged with a part of the picture missing)."""

from __future__ import annotations

import copy
import re
import shutil
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.calibration.board_options import load_board_options, option_of, suggested
from aikensa.calibration.service import CalibrationError, CalibrationService
from aikensa.core.paths import AppPaths
from aikensa.core.settings import Settings
from aikensa.domain.calibration import (
    LEGACY_CANVAS,
    LEGACY_TEMPLATE_BOARD,
    BoardOption,
    HomographyCamera,
    HomographyProfile,
)
from aikensa.domain.results import OperatorEntry
from aikensa.domain.station import StationConfig, camera_key
from aikensa.inference.registry import ModelRegistry
from aikensa.runtime import camera_lock
from aikensa.runtime import pc_station as pcs
from aikensa.vision import boards, synthetic
from aikensa.vision.board_pdf import MM, black_boxes, board_pdf
from aikensa.vision.merge import row_coverage
from tests.conftest import REPO_ROOT
from tests.test_part_transfer import PART
from tests.test_pc_station import make

SIZE = (1536, 1024)
OPTIONS = load_board_options(AppPaths(home=REPO_ROOT, data_dir=REPO_ROOT / "data"))
BY_KEY = {o.key: o for o in OPTIONS}


# -- the catalogue -------------------------------------------------------------------------------
def test_a_board_for_every_number_of_cameras() -> None:
    keys = [o.key if (o := suggested(OPTIONS, n)) else None for n in range(1, 9)]
    assert keys == ["a3", "a1", "row5", "row5", "row5", "row8", "row8", "row8"]
    # two cameras: exactly what the machines in use are calibrated with
    assert BY_KEY["a1"].board.same_layout(LEGACY_TEMPLATE_BOARD)
    assert BY_KEY["a1"].canvas_for(2) == BY_KEY["a1"].canvas_for(1) == LEGACY_CANVAS
    # a row: fewer cameras = a shorter canvas and a shorter print, every px means the same place
    row5, row8 = BY_KEY["row5"], BY_KEY["row8"]
    assert [row5.canvas_for(n).width for n in (3, 4, 5)] == [9662, 12532, 15402]
    assert [row5.columns_for(n) for n in (3, 4, 5)] == [44, 64, 83] and row8.columns_for(8) == 141
    for n in range(3, 9):
        assert row8.canvas_for(n).same_place(row5.canvas_for(3))
        assert row8.canvas_for(n).width == 15402 + (n - 5) * 2870
    assert not row5.canvas.same_place(LEGACY_CANVAS) and not row5.board.same_layout(row8.board)
    for o in OPTIONS:
        assert option_of(OPTIONS, o.board_for_set(), o.canvas_for(o.cameras[0])) is o
        assert o.board_for_set().printed_square_mm == o.square_mm and set(o.label.model_dump()) == {
            "ja",
            "en",
            "id",
        }


@pytest.mark.parametrize("key", ["a3", "a1", "row5", "row8"])
def test_the_pdf_is_the_board_in_its_true_size(key: str) -> None:
    o = BY_KEY[key]
    for n in {o.cameras[0], o.cameras[1]}:
        cols, rows = o.columns_for(n), o.board.squares[1]
        pdf = board_pdf(o.board, o.square_mm, columns=cols, page_mm=o.page_mm, title="AIKENSA (test)")
        box = re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", pdf)
        assert box is not None
        pw, ph = float(box[1]), float(box[2])
        assert pw < 14400 and pw > cols * o.square_mm * MM  # the largest page a PDF can have
        if o.page_mm:
            assert (round(pw / MM), round(ph / MM)) == tuple(o.page_mm)
        ops = zlib.decompress(pdf.split(b"stream\n")[1].split(b"\nendstream")[0]).decode()
        assert "Print at 100 %" in ops
        # paint the rectangles as a printer does and look for the board, piece by piece
        k = 48 / (o.square_mm * MM)  # 48 px per square: 5 px per marker cell
        page = np.full((round(ph * k), round(pw * k)), 255, np.uint8)
        for x, y, w, h in re.findall(
            r"^([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) re$", ops.split("\nf\n")[0], re.M
        ):
            x0, y1 = float(x), ph - float(y)
            page[round((y1 - float(h)) * k) : round(y1 * k), round(x0 * k) : round((x0 + float(w)) * k)] = 0
        found: dict[int, np.ndarray] = {}
        for left in range(0, page.shape[1], 960):
            det = boards.detect(page[:, left : left + 1120], o.board)
            found |= dict(zip(det.ids.tolist(), det.corners + np.array([left, 0]), strict=True))
        assert len(found) == (cols - 1) * (rows - 1)
        mm = float(np.linalg.norm(found[cols - 2] - found[0])) / k / MM
        assert mm == pytest.approx((cols - 2) * o.square_mm, abs=0.05 * o.square_mm)


def test_black_boxes_cover_exactly_the_black() -> None:
    img = boards.render_board(BY_KEY["a3"].board, 30)
    back = np.full_like(img, 255)
    for x, y, w, h in black_boxes(img):
        assert (back[y : y + h, x : x + w] == 255).all()  # none twice
        back[y : y + h, x : x + w] = 0
    assert ((img < 128) == (back < 128)).all()


# -- homography and merge for 3 to 8 cameras -------------------------------------------------------
def row_station(o: BoardOption, n: int, name: str = "default") -> StationConfig:
    cams = [f"cam{i}" for i in range(1, n + 1)]
    s = {
        "name": name,
        "cameras": cams,
        "canvas": o.canvas_for(n).model_dump(mode="json"),
        "template_board": o.board_for_set().model_dump(mode="json"),
    }
    return StationConfig.model_validate(
        {
            "id": "row",
            "name": "row",
            "cameras": [{"id": c, "driver": "file", "path": f"samples/{c}", "fps": 5} for c in cams],
            "io": {"driver": "sim"},
            "calibration": {"camera_sets": [s]},
        }
    )


def printed(o: BoardOption, n: int) -> np.ndarray:
    """The canvas with only the columns that are printed for ``n`` cameras."""
    canvas = o.canvas_for(n)
    img = boards.render_canvas(canvas, o.board, px_per_square=96)
    img[:, round(canvas.board_origin_px[0] + o.columns_for(n) * canvas.square_px) :] = 255
    return img


def row_homographies(o: BoardOption, n: int) -> dict[str, np.ndarray]:
    """Cameras one step apart as on the 5-camera machine, each a little askew."""
    w, h = SIZE
    src = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], np.float32)
    out = {}
    for i in range(n):
        x0, x1, k = 60 + i * 2870, 60 + i * 2870 + 3290, 25 * (-1) ** i
        dst = np.array([[x0, 80 + k], [x1, 80], [x1 - 20, 2270], [x0 + 20, 2270 - k]], np.float32)
        out[f"cam{i + 1}"] = cv2.getPerspectiveTransform(src, dst).astype(np.float64)
    return out


@pytest.mark.parametrize(("key", "n"), [("row5", 3), ("row5", 4), ("row5", 5), ("row8", 8)])
def test_homography_of_a_row(tmp_path: Path, key: str, n: int) -> None:
    o = BY_KEY[key]
    cfg = row_station(o, n)
    canvas_img = printed(o, n)
    truth = row_homographies(o, n)
    frames = {
        c: cv2.cvtColor(
            synthetic.template_view(o.canvas_for(n), o.board, h, None, SIZE, canvas_img), cv2.COLOR_GRAY2BGR
        )
        for c, h in truth.items()
    }
    s = CalibrationService(cfg, AppPaths(REPO_ROOT, tmp_path / "data"), lambda cam, fresh: frames.get(cam))
    for cam in truth:
        r = s.estimate_homography("default", cam, save=True)
        assert not r["poor"] and r["record"]["n_inliers"] > 100
    assert s.status()["profiles"][0]["ready"]
    merged, missing = s.merge("default", 1.0)
    assert missing == [] and merged.shape[:2] == (2362, 15402 + (n - 5) * 2870)
    # every corner that is printed lies on the canvas where the board says
    seen: set[int] = set()
    where = boards.canvas_corner_positions(o.canvas, o.board)
    for x in range(
        0, merged.shape[1], 2500
    ):  # piece by piece: the markers are too small for the whole length
        det = boards.detect(merged[:, x : x + 3000], o.board)
        if det.count:
            assert np.linalg.norm(where[det.ids] - det.corners - [x, 0], axis=1).max() < 1.5
            seen |= {int(i) for i in det.ids}
    # the cameras see 13 of the 15 rows of corners (as on the machine: 80 to 2270 of 2362 px)
    assert len(seen) > 0.97 * (o.columns_for(n) - 1) * 13
    # outside the board, at the far corner of the last camera, the homography still holds
    far = np.array([[[SIZE[0] - 1, SIZE[1] - 1]]], np.float64)
    prof = s.store.load_profile("default")
    assert prof is not None
    got = cv2.perspectiveTransform(far, np.asarray(prof.cameras[f"cam{n}"].homography))
    assert np.linalg.norm(got - cv2.perspectiveTransform(far, truth[f"cam{n}"])) < 4

    # the placement guide: the same place for the same camera, however many there are; neighbours overlap
    guide = s.layout("default")
    assert guide["board"]["squares"] == o.board.squares
    first = guide["cameras"][0]["reference"][0]
    assert first == pytest.approx(
        (guide["canvas"]["width"] - (n - 1) * 2870 - 2870 - 2 * 147.6208) / 2 and first
    )
    assert all(x["squares"] == pytest.approx(2.0, abs=0.01) for x in guide["overlaps"])
    assert all(c["reference_visible"] is not None for c in guide["cameras"])


def test_a_row_that_grows_keeps_its_homographies(tmp_path: Path) -> None:
    paths = AppPaths(REPO_ROOT, tmp_path / "data")
    o = BY_KEY["row5"]
    img, truth = printed(o, 5), row_homographies(o, 5)
    frames = {
        c: cv2.cvtColor(synthetic.template_view(o.canvas, o.board, h, None, SIZE, img), cv2.COLOR_GRAY2BGR)
        for c, h in truth.items()
    }

    def service(opt: BoardOption, n: int) -> CalibrationService:
        return CalibrationService(row_station(opt, n), paths, lambda cam, fresh: frames.get(cam))

    s = service(o, 3)
    for cam in ("cam1", "cam2", "cam3"):
        s.estimate_homography("default", cam, save=True)
    before = s.store.load_profile("default")
    s = service(o, 5)  # two more cameras
    prof = s.status()["profiles"][0]
    assert [c["present"] and c["problem"] is None for c in prof["cameras"]] == [True] * 3 + [False] * 2
    # a crop the first three see goes on; one that reaches under camera 5 waits for its calibration
    left = [(400, 900), (8000, 900), (8000, 1400), (400, 1400)]
    right = [(9000, 900), (14000, 900), (14000, 1400), (9000, 1400)]
    assert s.crop_problem("default", left) is None
    p = s.crop_problem("default", right)
    assert p is not None and p.code == "not_calibrated" and p.cameras == ("cam4", "cam5")
    for cam in ("cam4", "cam5"):
        s.estimate_homography("default", cam, save=True)
    after = s.store.load_profile("default")
    assert before is not None and after is not None
    assert {c: after.cameras[c] for c in before.cameras} == before.cameras  # the first three: untouched
    assert s.crop_problem("default", right) is None

    # back to three: the crop that needs the others is not inspected, and it says which cameras
    s = service(o, 3)
    p = s.crop_problem("default", right)
    assert p is not None and p.code == "camera_gone" and p.cameras == ("cam4", "cam5") and "cam4" in str(p)
    assert s.crop_problem("default", left) is None
    assert service(o, 5).crop_problem("default", right) is None  # and all five again: as before
    # calibrated anew with three: what cameras 4 and 5 saw of the board before says nothing now
    s.estimate_homography("default", "cam1", save=True)
    now = s.store.load_profile("default")
    assert now is not None and set(now.cameras) == {"cam1", "cam2", "cam3"}
    p = s.crop_problem("default", right)  # but that they saw this crop is not forgotten: still refused
    assert p is not None and p.code == "camera_gone" and p.cameras == ("cam4", "cam5")
    assert s.crop_problem("default", left) is None
    p = service(o, 5).crop_problem("default", right)
    assert p is not None and p.code == "not_calibrated"  # and back with five: these two need the board again

    # the longer board on the same canvas: nothing is worked out from the numbers of the other board
    s = service(BY_KEY["row8"], 5)
    stale = s.status()["profiles"][0]["cameras"]
    assert stale[0]["problem"] == "template board changed" and s.refresh() == []
    assert s.store.load_profile("default") == now
    with pytest.raises(
        CalibrationError, match=r"another board.*83x16.*uses 141x16"
    ):  # the old board is there
        s.estimate_homography("default", "cam2", save=True)


def test_a_border_nobody_saw_is_no_problem(tmp_path: Path) -> None:
    """A crop wider than what the cameras see was always inspected: only a camera that is missing stops it."""
    s = CalibrationService(row_station(BY_KEY["row5"], 3), AppPaths(REPO_ROOT, tmp_path), lambda c, f: None)
    quad = [(0, 0), (9662, 0), (9662, 2362), (0, 2362)]
    p = s.crop_problem("default", quad)
    assert p is not None and p.code == "no_calibration"
    _calibrate(s, ["cam1", "cam2", "cam3"])
    assert s.crop_problem("default", quad) is None
    p = s.crop_problem("nope", quad)
    assert p is not None and p.code == "camera_set"


def _calibrate(s: CalibrationService, cams: list[str], profile: str = "default") -> None:
    """Homographies of cameras one step apart, straight into the store."""
    truth = row_homographies(BY_KEY["row8"], 8)
    now = datetime.now()
    size = {c.id: tuple(getattr(c, "resolution", None) or SIZE) for c in s.station.cameras}

    def entry(cam: str) -> HomographyCamera:
        scale = np.diag([SIZE[0] / size[cam][0], SIZE[1] / size[cam][1], 1.0])
        return HomographyCamera(
            camera_id=cam,
            created_at=now,
            camera_key=camera_key(s.station.camera(cam)),
            rotate_180=s.station.camera(cam).rotate_180,
            image_size=size[cam],
            homography=(truth[cam] @ scale).tolist(),
        )

    s.store.save_profile(
        HomographyProfile(
            name=profile,
            canvas=s.cfg.canvas_of(profile),
            template_board=s.cfg.board_of(profile),
            updated_at=now,
            cameras={c: entry(c) for c in cams},
        )
    )


def shop_floor(img: np.ndarray, seed: int) -> np.ndarray:
    """What a camera on the line makes of a clean picture: out of focus, dim, one side darker, a lamp mirrored
    in the board, noise."""
    h, w = img.shape
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    f = cv2.GaussianBlur(15 + img.astype(np.float32) * 0.35, (0, 0), 1.5) * (0.4 + 0.6 * x / w)
    f += 400 * np.exp(-((y - 0.5 * h) ** 2) / (2 * (0.05 * h) ** 2))
    return np.clip(f + np.random.default_rng(seed).normal(0, 4, f.shape), 0, 255).astype(np.uint8)


def test_five_cameras_measure_two_and_a_half_metres(tmp_path: Path) -> None:
    """The board is found in poor pictures, and a length of 2.5 m over all five cameras comes out right."""
    o = BY_KEY["row5"]
    img, truth = printed(o, 5), row_homographies(o, 5)
    frames = {
        c: cv2.cvtColor(
            shop_floor(synthetic.template_view(o.canvas, o.board, h, None, SIZE, img), i), cv2.COLOR_GRAY2BGR
        )
        for i, (c, h) in enumerate(truth.items())
    }
    s = CalibrationService(row_station(o, 5), AppPaths(REPO_ROOT, tmp_path), lambda c, f: frames.get(c))
    assert s.status()["profiles"][0]["coverage"] is None  # nothing is said before all are calibrated
    for cam in truth:
        r = s.estimate_homography("default", cam, save=True)
        assert not r["poor"] and r["record"]["n_inliers"] > 60, cam
    prof = s.store.load_profile("default")
    assert prof is not None
    mm = s.mm_per_canvas_px()
    assert mm is not None

    def seen_at(cam: str, x_mm: float) -> float:
        """Where the merged picture shows a point of the table (mm along the row)."""
        x0, y0 = o.canvas.board_origin_px
        p = np.array([[[x0 + x_mm / mm, y0 + 240 / mm]]])
        frame = cv2.perspectiveTransform(p, np.linalg.inv(truth[cam]))
        q = cv2.perspectiveTransform(frame, np.asarray(prof.cameras[cam].homography))
        return float((q[0, 0, 0] - x0) * mm)

    assert seen_at("cam5", 2495) - seen_at("cam1", -5) == pytest.approx(2500, abs=0.2)
    for i in range(1, 5):  # a pitch across the seam of two cameras
        x = (60 + i * 2870 + 210 - o.canvas.board_origin_px[0]) * mm
        assert seen_at(f"cam{i + 1}", x + 25) - seen_at(f"cam{i}", x - 25) == pytest.approx(50, abs=0.1)

    cov = s.status()["profiles"][0]["coverage"]
    assert cov["width_mm"] == pytest.approx(cov["width_px"] * mm) and 2900 < cov["width_mm"] < 3010
    assert [n["cameras"] for n in cov["neighbours"]] == [[f"cam{i}", f"cam{i + 1}"] for i in range(1, 5)]
    assert all(70 < n["mm"] < 90 for n in cov["neighbours"])


def test_a_gap_between_two_cameras_is_told(tmp_path: Path) -> None:
    s = CalibrationService(row_station(BY_KEY["row8"], 8), AppPaths(REPO_ROOT, tmp_path), lambda c, f: None)
    cams = [f"cam{i}" for i in range(1, 9)]
    _calibrate(s, cams)
    prof = s.store.load_profile("default")
    assert prof is not None
    for cam in cams[4:]:  # cameras 5 to 8 stand 600 px (12 cm) too far to the right
        e = prof.cameras[cam]
        h = np.array([[1, 0, 600], [0, 1, 0], [0, 0, 1.0]]) @ np.asarray(e.homography)
        prof.cameras[cam] = e.model_copy(update={"homography": h.tolist()})
    s.store.save_profile(prof)
    n = s.status()["profiles"][0]["coverage"]["neighbours"]
    gaps = [(x["cameras"], round(x["mm"])) for x in n if x["px"] < 0]
    assert len(gaps) == 1 and gaps[0][0] == ["cam4", "cam5"] and -50 < gaps[0][1] < -25

    # turned round, the picture lies the same way; cameras in a grid are no row: nothing is said
    box = np.array([[0, 0], [100, 0], [100, 60], [0, 60]], np.float64)

    def at(dx: float, dy: float) -> np.ndarray:
        return box + np.array([dx, dy])

    assert row_coverage({"b": np.roll(at(90, 5), 2, axis=0), "a": box}) == [("a", 0, 100), ("b", 90, 190)]
    assert row_coverage({"a": box, "b": at(90, 0), "c": at(0, 50), "d": at(90, 50)}) == []
    assert row_coverage({}) == []


# -- the lock and the parts ------------------------------------------------------------------------
def new_pc(root: Path, crops: dict[str, tuple[int, int, int, int]]) -> AppPaths:
    """A new PC (simulated cameras) with one part per crop."""
    paths = make(root)
    with (root / "config" / "reasons.yaml").open("a", encoding="utf-8") as f:
        f.write("  ZZ_TEST_ONLY: { ja: テスト専用, en: Test only }\n")
    d = root / "data" / "parts" / "TEST" / "M_T1"
    d.mkdir(parents=True)
    for name, rect in crops.items():
        part = copy.deepcopy(PART)
        del part["variants"]
        part["image"]["rect"] = list(rect)
        (d / f"{name}.yaml").write_text(yaml.safe_dump(part, allow_unicode=True), encoding="utf-8")
    src = root / "tmp.pt"
    src.write_bytes(b"fake")
    ModelRegistry(root / "data" / "models").add(src, alias="TP1/clip@current", name="tp1_clip.pt")
    pcs.create_pc_station(paths, "simulated")
    return paths


def client(root: Path) -> TestClient:
    from aikensa.api.app import create_app

    return TestClient(create_app(Settings(home=root), configure_logging=False))


def wish(n: int, **main: Any) -> dict[str, Any]:
    cams = [f"cam{i}" for i in range(1, n + 1)]
    return {"count": n, "sets": [{"name": "default", "cameras": cams, **main}], "restart": False}


URL = "/api/this-pc/cameras"


def test_the_number_of_cameras_is_locked_once_chosen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = new_pc(tmp_path, {})
    with client(tmp_path) as c:
        s = c.get(URL).json()
        assert not s["decided"] and not s["locked"]  # a new PC: free, and the checklist asks for it
        cams = next(x for x in c.get("/api/setup").json()["steps"] if x["key"] == "cameras")
        assert cams["items"][0]["code"] == "count" and cams["status"] == "todo"
        assert s["suggested"][4] == "row5" and s["suggested"][7] == "row8"
        s = c.put(URL, json=wish(5, board="row5")).json()
        assert s["decided"] and s["locked"] and s["sets"][0]["board"] == "row5"
        assert s["sets"][0]["square_mm"] == 30.0
        assert "cameras_decided" not in paths.pc_station_file.read_text(encoding="utf-8")

        saved = paths.pc_station_file.read_bytes()
        r = c.put(URL, json=wish(4, board="row5"))
        assert r.status_code == 409 and "locked" in r.json()["detail"]
        # another kind of machine would bring other cameras: the same lock
        assert (
            c.put("/api/this-pc/template", json={"template": "ic4x2-sio", "restart": False}).status_code
            == 409
        )
        assert c.put("/api/this-pc", json={"name": "名前"}).status_code == 200  # the name is free
        assert b"cam5" in paths.pc_station_file.read_bytes() and len(saved) > 0

        s = c.put(f"{URL}/lock", json={"locked": False}).json()
        assert not s["locked"] and 890 < s["unlocked_s"] <= 900
        assert c.put(f"{URL}/lock", json={"locked": True}).json()["locked"]
        c.put(f"{URL}/lock", json={"locked": False})
        assert c.put(URL, json=wish(6, board="row5")).status_code == 422  # too many for this board
        s = c.put(URL, json=wish(8, board="row8")).json()
        assert s["locked"] and len(s["cameras"]) == 8  # saved: locked again

        monkeypatch.setattr(camera_lock, "UNLOCKED_S", 0)
        assert c.put(f"{URL}/lock", json={"locked": False}).json()["locked"]  # the time is over
        cal = c.get("/api/calibration").json()
        assert cal["profiles"][0]["canvas"]["width"] != 24012  # still the cameras of the start
    with client(tmp_path) as c:  # after the restart
        assert c.get(URL).json()["locked"]
        p = c.get("/api/calibration").json()["profiles"][0]
        assert p["canvas"]["width"] == 24012 and len(p["cameras"]) == 8
        assert p["mm_per_canvas_px"] == pytest.approx(30 / 147.6208)
        d = c.post("/api/calibration/cameras/cam1/detect?board=template&profile=default").json()
        assert d["board_squares"] == [141, 16]


def test_present_number_can_be_chosen_without_a_change(tmp_path: Path) -> None:
    paths = new_pc(tmp_path, {})
    with client(tmp_path) as c:
        s = c.put(f"{URL}/lock", json={"locked": True}).json()
        assert s["decided"] and s["locked"] and not s["pending"]
    cfg = pcs.read_pc_station(paths)
    assert cfg is not None and cfg.cameras_decided
    # a PC from before the lock (or a hand-written file): in use, so it is locked
    assert StationConfig.model_validate(
        yaml.safe_load(paths.pc_station_file.read_text("utf-8"))
    ).cameras_decided


def test_what_a_change_does_to_the_parts(tmp_path: Path) -> None:
    """5 cameras with parts: a smaller number is told per part, and those parts are refused, not misjudged."""
    new_pc(tmp_path, {"LEFT": (600, 900, 5000, 400), "RIGHT": (10000, 900, 4000, 400)})
    with client(tmp_path) as c:
        assert c.put(URL, json=wish(5, board="row5")).status_code == 422  # drawn on another canvas: refused
    # the parts were made on the 5-camera canvas: put it into the file as the machine would have it
    paths = AppPaths(tmp_path, tmp_path / "data")
    o = BY_KEY["row5"]
    cal = {
        "canvas": o.canvas.model_dump(mode="json"),
        "template_board": o.board_for_set().model_dump(mode="json"),
    }
    raw = yaml.safe_load(paths.pc_station_file.read_text(encoding="utf-8"))
    first = raw["cameras"][0]
    raw["cameras"] = [{**first, "id": f"cam{i}"} for i in range(1, 6)]
    raw["calibration"] = {
        "camera_sets": [{"name": "default", "cameras": [x["id"] for x in raw["cameras"]], **cal}]
    }
    paths.pc_station_file.write_text(yaml.safe_dump(raw), encoding="utf-8")

    with client(tmp_path) as c:
        rt = c.app.state.aikensa.runtime  # type: ignore[attr-defined]
        r = c.post(f"{URL}/check", json=wish(3)).json()  # nothing calibrated: cannot be told
        assert {(e["id"], e["code"]) for e in r["effects"]} == {("LEFT", "unknown"), ("RIGHT", "unknown")}
        _calibrate(rt.calibration, [f"cam{i}" for i in range(1, 6)])
        r = c.post(f"{URL}/check", json=wish(3)).json()
        assert r["kept"] == 1 and r["calibrate"] == []
        assert r["effects"] == [
            {"kind": "part", "id": "RIGHT", "code": "camera_gone", "cameras": ["cam4", "cam5"]}
        ]
        r = c.post(f"{URL}/check", json=wish(8, board="row8")).json()  # longer, same canvas: crops stay
        assert r["kept"] == 2 and r["effects"] == []
        assert r["calibrate"] == [{"set": "default", "cameras": [f"cam{i}" for i in range(1, 9)]}]
        r = c.post(f"{URL}/check", json=wish(5, board="a1"))
        assert r.status_code == 422
        s = c.get(URL).json()["sets"][0]
        assert s["parts"] == 2 and s["boards"] == ["row5", "row8"]  # not the ones with another canvas
        # a set beside it takes any board; the parts on the main one do not notice
        more = wish(5)
        more["sets"].append({"name": "set2", "cameras": ["cam1", "cam2"], "board": "a1"})
        r = c.post(f"{URL}/check", json=more).json()
        assert r["kept"] == 2 and r["effects"] == []
        gone = {"count": 5, "sets": [{"name": "default", "cameras": ["cam1"]}], "restart": False}
        assert {e["id"] for e in c.post(f"{URL}/check", json=gone).json()["effects"]} == {"LEFT", "RIGHT"}

        rt.production.select_part("RIGHT")
        rt.production.set_operator(OperatorEntry(inspector_id="1", ppms=None))
        assert rt.production.why_not() is None and rt.production.camera_problem("RIGHT") is None
        c.put(f"{URL}/lock", json={"locked": False})
        assert c.put(URL, json=wish(3)).status_code == 200

    with client(tmp_path) as c:  # three cameras now
        rt = c.app.state.aikensa.runtime  # type: ignore[attr-defined]
        assert rt.calibration.cfg.canvas_of("default").width == 15402  # never shorter under a crop
        rt.production.set_operator(OperatorEntry(inspector_id="1", ppms=None))
        assert rt.production.part == "RIGHT" and rt.production.why_not() == "cameras"
        r = c.post("/api/production/trigger")
        assert r.json()["accepted"] is False and rt.production.state == "ready"
        assert c.get("/api/results").json() == []  # refused: no result, no picture
        rows = {x["recipe_id"]: x["camera_problem"] for x in c.get("/api/part-status").json()}
        assert rows["LEFT"] is None and rows["RIGHT"]["cameras"] == ["cam4", "cam5"]
        parts = next(x for x in c.get("/api/setup").json()["steps"] if x["key"] == "parts")
        assert all(i["code"] == "models" for i in parts["items"])  # the models of this test are fake
        rt.production.select_part("LEFT")
        assert rt.production.why_not() is None
        c.put(f"{URL}/lock", json={"locked": False})
        assert c.put(URL, json=wish(5)).status_code == 200
    with client(tmp_path) as c:  # all five again: everything as before, without a new calibration
        rt = c.app.state.aikensa.runtime  # type: ignore[attr-defined]
        rt.production.select_part("RIGHT")
        assert rt.production.camera_problem("RIGHT") is None and rt.production.why_not() is None


def test_more_cameras_beside_the_old_set(tmp_path: Path) -> None:
    """A 2-camera machine with parts gets five: the old set stays as it is, a new one takes all five."""
    new_pc(tmp_path, {"OLD": (600, 900, 4000, 400)})
    with client(tmp_path) as c:
        c.put(f"{URL}/lock", json={"locked": True})
        c.put(f"{URL}/lock", json={"locked": False})
        r = c.post(f"{URL}/check", json=wish(5, board="row5"))
        assert r.status_code == 422 and "OLD" in r.json()["detail"]
        body = {
            "count": 5,
            "sets": [
                {"name": "default", "cameras": ["cam1", "cam2"], "board": "a1"},
                {
                    "name": "set2",
                    "cameras": [f"cam{i}" for i in range(1, 6)],
                    "board": "row5",
                    "square_mm": 29.9,
                },
            ],
            "restart": False,
        }
        r = c.post(f"{URL}/check", json=body).json()
        assert r["effects"] == [] and r["kept"] == 1
        s = c.put(URL, json=body).json()
        assert [x["board"] for x in s["sets"]] == ["a1", "row5"] and s["sets"][1]["square_mm"] == 29.9
        assert s["used_names"] == ["default", "set2"]
    with client(tmp_path) as c:
        p = {x["name"]: x for x in c.get("/api/calibration").json()["profiles"]}
        assert p["default"]["canvas"]["width"] == 6751 and p["set2"]["canvas"]["width"] == 15402
        # the measured size of a square is no other board: the calibration stays
        g = c.get("/api/parts/OLD/geometry").json()
        assert g["camera_set"] == "default" and g["canvas_size"] == [6751, 3638]


def test_board_files_to_print(tmp_path: Path) -> None:
    new_pc(tmp_path, {})
    with client(tmp_path) as c:
        r = c.get("/api/calibration/boards/row5.pdf?cameras=3")
        assert r.status_code == 200 and r.content.startswith(b"%PDF")
        assert "44x16" in r.headers["content-disposition"]
        assert c.get("/api/calibration/boards/nope.pdf").status_code == 404


def test_an_earlier_configuration_is_put_back(tmp_path: Path) -> None:
    """Fewer cameras take a set away; putting the earlier configuration back restores sets, boards and names,
    so that parts and calibrations (kept by set name) work again."""
    paths = new_pc(tmp_path, {"OLD": (600, 900, 4000, 400)})
    first = {
        "count": 5,
        "names": {"cam3": "Rear left"},
        "sets": [
            {"name": "default", "label": "Front", "cameras": ["cam1", "cam2"], "square_mm": 28.1},
            {"name": "rear", "label": "Rear", "cameras": ["cam3", "cam4", "cam5"], "board": "row5"},
        ],
        "restart": False,
    }
    with client(tmp_path) as c:
        s = c.put(URL, json=first).json()
        assert s["decided"] and s["earlier"] == []  # what nobody chose is not kept
        before = {k: s[k] for k in ("cameras", "sets")}
        text = paths.pc_station_file.read_text(encoding="utf-8")
        c.put(f"{URL}/lock", json={"locked": False})
        s = c.put(URL, json=wish(1)).json()
        assert [x["name"] for x in s["sets"]] == ["default"] and "rear" not in s["used_names"]
        (e,) = s["earlier"]
        assert {k: e[k] for k in ("cameras", "sets")} == before

        back = {"count": 1, "earlier": e["id"], "restart": False}
        r = c.post(f"{URL}/check", json=back).json()
        assert r["kept"] == 1 and r["effects"] == []
        assert c.put(URL, json=back).status_code == 409  # locked like every change
        c.put(f"{URL}/lock", json={"locked": False})
        assert c.put(URL, json={**back, "earlier": "20200101-000000-000000"}).status_code == 422
        s = c.put(URL, json=back).json()
        assert {k: s[k] for k in ("cameras", "sets")} == before and s["locked"]
        assert yaml.safe_load(paths.pc_station_file.read_text(encoding="utf-8")) == yaml.safe_load(text)
        assert [len(x["cameras"]) for x in s["earlier"]] == [1]  # the other way round, once

        c.put(f"{URL}/lock", json={"locked": False})  # another name on the screen is no other configuration
        names = {**first, "names": {"cam3": "Back"}}
        assert len(c.put(URL, json=names).json()["earlier"]) == 1


def test_the_gauge_is_told_too(tmp_path: Path) -> None:
    """日常点検 lies on the main set: it loses a camera like a part, or its place on another canvas."""
    new_pc(tmp_path, {})
    shutil.copytree(REPO_ROOT / "config" / "builtin_parts", tmp_path / "config" / "builtin_parts")
    with client(tmp_path) as c:
        rt = c.app.state.aikensa.runtime  # type: ignore[attr-defined]
        r = c.post(f"{URL}/check", json=wish(1, board="a1")).json()
        assert [(e["kind"], e["code"]) for e in r["effects"]] == [("gauge", "unknown")]
        _calibrate(rt.calibration, ["cam1", "cam2"])
        r = c.post(f"{URL}/check", json=wish(1, board="a1")).json()
        assert [(e["kind"], e["code"], e["cameras"]) for e in r["effects"]] == [
            ("gauge", "camera_gone", ["cam2"])
        ]
        r = c.post(f"{URL}/check", json=wish(5, board="row5")).json()
        assert [(e["kind"], e["code"]) for e in r["effects"]] == [("gauge", "moved")]
