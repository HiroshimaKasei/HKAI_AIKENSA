"""Up to 8 cameras in camera sets (カメラ構成): each set has its own canvas and its own homographies."""

from __future__ import annotations

import copy
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from aikensa.calibration.service import CalibrationError, CalibrationService
from aikensa.core.events import EventBus
from aikensa.core.paths import AppPaths
from aikensa.core.settings import Settings
from aikensa.domain.calibration import LEGACY_TEMPLATE_BOARD, CameraSet, CanvasSpec, IntrinsicsRecord
from aikensa.domain.dio import DioFunctions, DioInput, DioOutput
from aikensa.domain.station import (
    CameraControls,
    CameraControlsFile,
    ModbusIoConfig,
    ModbusRange,
    StationConfig,
)
from aikensa.runtime import pc_station as pcs
from aikensa.runtime.local_settings import load_effective_station, save_camera_controls
from aikensa.runtime.station import StationRuntime
from aikensa.vision import boards, synthetic
from tests.test_part_transfer import PART, app_client, make_home
from tests.test_pc_station import make

SIZE = (1280, 854)
CANVAS = CanvasSpec(width=1688, height=910, board_origin_px=(200.0, 25.3), square_px=42.9)
WIDE = CanvasSpec(width=3400, height=1000, board_origin_px=(1000.0, 60.0), square_px=42.9)
EIGHT = [f"cam{n}" for n in range(1, 9)]


def station(**calibration: Any) -> dict[str, Any]:
    return {
        "id": "eight",
        "name": "8",
        "cameras": [{"id": c, "driver": "file", "path": f"samples/{c}", "fps": 5} for c in EIGHT],
        "io": {"driver": "sim"},
        "calibration": {"canvas": CANVAS.model_dump(mode="json"), **calibration},
    }


SETS = [
    {"name": "default", "label": "前", "cameras": EIGHT[:2]},
    {"name": "rear", "label": "後", "cameras": EIGHT[2:], "canvas": WIDE.model_dump(mode="json")},
]


def test_sets_of_a_station() -> None:
    cfg = StationConfig.model_validate(station())
    assert cfg.calibration.profile_names == ["default"] and cfg.set_camera_ids("default") == EIGHT
    cfg = StationConfig.model_validate(station(camera_sets=SETS))
    assert cfg.calibration.profile_names == ["default", "rear"]
    assert cfg.set_camera_ids("default") == EIGHT[:2] and cfg.set_camera_ids("rear") == EIGHT[2:]
    assert cfg.calibration.canvas_of("rear").width == 3400 and cfg.calibration.canvas_of("default") == CANVAS
    # a set without its own 'default': every camera is still in the main one
    cfg = StationConfig.model_validate(station(camera_sets=SETS[1:]))
    assert cfg.calibration.profile_names == ["default", "rear"] and cfg.set_camera_ids("default") == EIGHT

    with pytest.raises(ValidationError):
        StationConfig.model_validate(station(camera_sets=[{"name": "a", "cameras": ["cam9"]}]))
    with pytest.raises(ValidationError):
        StationConfig.model_validate(station(camera_sets=[SETS[1], SETS[1]]))
    with pytest.raises(ValidationError):  # old part files name 'high': it is read as 'default'
        StationConfig.model_validate(station(camera_sets=[{"name": "high", "cameras": ["cam1"]}]))
    nine = station()
    nine["cameras"].append({"id": "cam9", "driver": "file", "path": "x", "fps": 5})
    with pytest.raises(ValidationError):
        StationConfig.model_validate(nine)


def test_each_set_has_its_own_homographies_and_canvas(tmp_path: Path) -> None:
    """8 rendered cameras: every camera is calibrated in its set only, and each set merges onto its canvas."""
    cfg = StationConfig.model_validate(station(camera_sets=SETS))
    lens = synthetic.demo_lens(SIZE)
    frames: dict[str, np.ndarray] = {}
    for name in cfg.calibration.profile_names:
        canvas = cfg.calibration.canvas_of(name)
        img = boards.render_canvas(canvas, LEGACY_TEMPLATE_BOARD, px_per_square=43)
        # up to three cameras side by side, six = two rows; together they look at the whole board
        x0, y0 = canvas.board_origin_px
        ids = cfg.set_camera_ids(name)
        rows = [ids[i : i + 3] for i in range(0, len(ids), 3)]
        bw, bh = round(30 * canvas.square_px), round(20 * canvas.square_px / len(rows))
        area = canvas.model_copy(update={"width": bw, "height": bh})
        homographies = {
            cam: np.array([[1, 0, x0], [0, 1, y0 + r * bh], [0, 0, 1]], np.float64) @ h
            for r, cams in enumerate(rows)
            for cam, h in synthetic.demo_homographies(area, SIZE, cams).items()
        }
        for cam, h in homographies.items():
            view = synthetic.template_view(canvas, LEGACY_TEMPLATE_BOARD, h, lens, SIZE, img)
            frames[cam] = cv2.cvtColor(view, cv2.COLOR_GRAY2BGR)

    s = CalibrationService(cfg, AppPaths(tmp_path, tmp_path / "data"), lambda cam, fresh: frames.get(cam))
    for name in cfg.calibration.profile_names:
        for cam in cfg.set_camera_ids(name):
            assert s.estimate_homography(name, cam, save=True)["saved"]
    with pytest.raises(CalibrationError):
        s.estimate_homography("rear", "cam1")  # not in this set

    st = {p["name"]: p for p in s.status()["profiles"]}
    assert st["default"]["ready"] and st["rear"]["ready"] and st["rear"]["label"] == "後"
    assert [c["camera_id"] for c in st["rear"]["cameras"]] == EIGHT[2:]
    assert st["rear"]["canvas"].width == 3400
    a, b = s.store.load_profile("default"), s.store.load_profile("rear")
    assert (
        a is not None
        and b is not None
        and set(a.cameras) == set(EIGHT[:2])
        and set(b.cameras) == set(EIGHT[2:])
    )

    for name, size in (("default", (910, 1688)), ("rear", (1000, 3400))):
        merged, missing = s.merge(name, 1.0)
        assert missing == [] and merged.shape[:2] == size
        det = boards.detect(merged, LEGACY_TEMPLATE_BOARD)
        assert det.count > 200  # what the cameras of the set see of the board
        want = boards.canvas_corner_positions(cfg.calibration.canvas_of(name), LEGACY_TEMPLATE_BOARD)[det.ids]
        # uncalibrated lens (raw px): a few px at the edges, never the other set's position
        assert np.median(np.abs(want - det.corners)) < 2.0

    # a new calibration of one set leaves the other alone
    before = a.model_dump()
    s.estimate_homography("rear", "cam3", save=True)
    after = s.store.load_profile("default")
    assert after is not None and after.model_dump() == before
    del frames["cam5"]
    assert s.merge("rear", 0.25)[1] == ["cam5"] and s.merge("default", 0.25)[1] == []


# -- this PC's station file --------------------------------------------------------------------
def test_change_the_number_of_cameras(tmp_path: Path) -> None:
    paths = make(tmp_path)
    pcs.resolve_station_id(paths, "23go", create=True)
    cfg = pcs.set_cameras(paths, 8, {"cam3": " 右奥 "}, [CameraSet(name="rear", cameras=["cam3", "cam4"])])
    assert [c.id for c in cfg.cameras] == EIGHT and cfg.camera("cam3").name == "右奥"
    assert all(c.driver == "ic4" and c.serial == "" for c in cfg.cameras)  # chosen on 設定 → カメラ
    text = paths.pc_station_file.read_text(encoding="utf-8")
    assert "# 2・3号機 (hand-written" in text and pcs.read_pc_station(paths) == cfg
    with pytest.raises(ValueError):
        pcs.set_cameras(paths, 9)
    with pytest.raises(ValueError):  # the set 'rear' needs cam3 and cam4
        pcs.set_cameras(paths, 2)
    assert pcs.read_pc_station(paths) == cfg  # nothing half written
    cfg = pcs.set_cameras(paths, 2, None, [])
    assert [c.id for c in cfg.cameras] == ["cam1", "cam2"] and cfg.calibration.camera_sets == []


def _runtime(paths: AppPaths, n: int) -> StationRuntime:
    """AIKENSA started again with ``n`` cameras (nothing runs)."""
    sid = pcs.set_cameras(paths, n).id
    return StationRuntime(load_effective_station(paths, sid), paths, EventBus())


def _now(rt: StationRuntime) -> list[tuple[str, float | None]]:
    return [(c.serial, c.controls.gain_db) for c in rt.config.cameras]  # type: ignore[union-attr]


def test_more_cameras_keep_the_ones_chosen(tmp_path: Path) -> None:
    """Several added cameras are all "not chosen yet": no duplicate that throws the choice away."""
    paths = make(tmp_path)
    pcs.create_pc_station(paths, "ic4x2-sio")
    _runtime(paths, 2).assign_cameras({"cam1": "111", "cam2": "222"})
    rt = _runtime(paths, 8)
    assert [s for s, _ in _now(rt)] == ["111", "222"] + [""] * 6
    rt.assign_cameras({"cam1": "111", "cam2": "222", "cam3": "333"} | {f"cam{n}": "" for n in range(4, 9)})
    assert [s for s, _ in _now(rt)] == ["111", "222", "333"] + [""] * 5
    with pytest.raises(ValueError, match="assigned twice"):
        rt.assign_cameras({"cam1": "111", "cam2": "111"})


def test_a_camera_that_comes_back_has_its_own_values(tmp_path: Path) -> None:
    paths = make(tmp_path)
    sid = pcs.create_pc_station(paths, "ic4x2-sio").id
    _runtime(paths, 4).assign_cameras({f"cam{i}": str(i) * 3 for i in range(1, 5)})
    gains = {f"cam{i}": CameraControls(gain_auto=False, gain_db=float(i)) for i in range(1, 5)}
    save_camera_controls(paths, sid, CameraControlsFile(cameras=gains))
    _runtime(paths, 2).assign_cameras({"cam1": "111", "cam2": "222"}, fps={"cam1": 5.0, "cam2": 15.0})
    assert _now(_runtime(paths, 4)) == [("111", 1.0), ("222", 2.0), ("333", 3.0), ("444", 4.0)]
    rt = _runtime(paths, 2)
    rt.assign_cameras({"cam1": "333", "cam2": "222"})  # the camera that was cam3 brings its own gain
    assert _now(rt) == [("333", 3.0), ("222", 2.0)]
    assert [s for s, _ in _now(_runtime(paths, 4))] == ["333", "222", "", "444"]


def test_camera_roles_leave_the_plc_and_mysql_settings_alone(tmp_path: Path) -> None:
    paths = make(tmp_path)
    pcs.create_pc_station(paths, "ic4x2-sio")
    rt = _runtime(paths, 2)
    fn = DioFunctions(
        inputs=[DioInput(bit=3, function="inspect"), DioInput(bit=4, function="inspect_enable")],
        outputs=[DioOutput(bit=1, function="ok")],
    )
    out = ModbusRange(area="coil")
    rt.set_dio(ModbusIoConfig(driver="modbus", host="10.0.0.5", output_range=out, functions=fn))
    rt.set_mysql({"enabled": False})
    io = rt.config.io
    rt.assign_cameras({"cam1": "111", "cam2": "222"})
    assert rt.config.io == io and rt.dio.functions == fn and not rt.config.mysql.enabled
    assert rt.dio.interlocked()  # no 検査許可 from the PLC: a press is still refused


def test_a_camera_from_a_role_taken_away_brings_its_calibration(tmp_path: Path) -> None:
    paths = make(tmp_path)
    pcs.create_pc_station(paths, "ic4x2-sio")
    rt = _runtime(paths, 3)
    rt.assign_cameras({f"cam{i}": str(i) * 3 for i in range(1, 4)})
    for i in (1, 3):
        rec = IntrinsicsRecord(
            id=f"lens{i}", camera_id=f"cam{i}", camera_key=f"ic4:{i}{i}{i}", created_at=datetime.now(),
            image_size=SIZE, rotate_180=True, camera_matrix=[[900, 0, 640], [0, 900, 427], [0, 0, 1]],
            dist_coeffs=[0.0] * 5,
        )  # fmt: skip
        rt.calibration.store.save_intrinsics(rec)
    rt = _runtime(paths, 2)
    moved = rt.assign_cameras({"cam1": "333", "cam2": "222"})
    lens = rt.calibration.store.load_intrinsics("cam1")
    assert moved == ["lens cam3 -> cam1"] and lens is not None and lens.id == "lens3"


def test_api_cameras_of_this_pc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from aikensa.api.app import create_app

    paths = make(tmp_path)
    monkeypatch.setenv("COMPUTERNAME", "LINE9")
    pcs.create_pc_station(paths, "simulated")
    with TestClient(create_app(Settings(home=tmp_path), configure_logging=False)) as c:
        s = c.get("/api/this-pc/cameras").json()
        n = len(s["cameras"])
        assert s["editable"] and s["max_cameras"] == 8 and not s["pending"]
        body = {
            "count": 4,
            "names": {},
            "sets": [{"name": "rear", "label": "後", "cameras": ["cam3", "cam4"]}],
            "restart": False,
        }
        s = c.put("/api/this-pc/cameras", json=body).json()
        assert s["pending"] and len(s["cameras"]) == 4
        assert [x["cameras"] for x in s["sets"]] == [["cam1", "cam2", "cam3", "cam4"], ["cam3", "cam4"]]
        assert s["locked"] and c.put("/api/this-pc/cameras", json=body).status_code == 409  # chosen: locked
        assert not c.put("/api/this-pc/cameras/lock", json={"locked": False}).json()["locked"]
        assert len(c.get("/api/cameras").json()) == n  # running ones: unchanged until the restart
        assert c.get("/api/settings/cameras").status_code == 200
        assert c.put("/api/this-pc/cameras", json={**body, "count": 3}).status_code == 422
        assert c.put("/api/this-pc/cameras", json={**body, "count": 9}).status_code == 422
    with TestClient(create_app(Settings(home=tmp_path), configure_logging=False)) as c:
        assert len(c.get("/api/cameras").json()) == 4 and not c.get("/api/this-pc/cameras").json()["pending"]
        assert [p["name"] for p in c.get("/api/calibration").json()["profiles"]] == ["default", "rear"]


# -- parts -------------------------------------------------------------------------------------
def two_sets(home: Path) -> None:
    """The test station of the part tests gets a second set."""
    f = next((home / "config" / "stations").glob("*.yaml"))
    raw = yaml.safe_load(f.read_text(encoding="utf-8"))
    cam = raw["cameras"][0]["id"]
    small = {**CANVAS.model_dump(mode="json"), "width": 900, "height": 500}
    raw.setdefault("calibration", {})["camera_sets"] = [{"name": "rear", "cameras": [cam], "canvas": small}]
    f.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")


def test_part_on_another_camera_set(tmp_path: Path) -> None:
    home = make_home(tmp_path, part=PART)
    two_sets(home)
    d = home / "data" / "parts" / "TEST" / "M_T1"
    (d / "TP2.yaml").write_text(yaml.safe_dump(copy.deepcopy(PART), allow_unicode=True), encoding="utf-8")
    with app_client(home) as c:
        g = c.get("/api/parts/TP1/RH/geometry").json()
        assert g["camera_set"] == "default" and g["camera_set_known"]
        # the crop must fit on the canvas of the set it is cut from
        big = {"camera_set": "rear", "image_rect": [800, 30, 200, 60]}
        assert c.put("/api/parts/TP1/RH/geometry", json=big).status_code == 422
        assert c.put("/api/parts/TP1/RH/geometry", json={"camera_set": "nope"}).status_code == 422
        ok = {"camera_set": "rear", "image_rect": [40, 30, 200, 60]}
        r = c.put("/api/parts/TP1/RH/geometry", json=ok)
        assert r.status_code == 200, r.text
        assert r.json()["camera_set"] == "rear"
        saved = yaml.safe_load((d / "TP1.yaml").read_text(encoding="utf-8"))
        assert saved["image"]["calibration_profile"] == "rear"
        # a crop copied to other parts takes its camera set along: the numbers mean nothing on another canvas
        r = c.post("/api/parts/TP1/RH/geometry/copy", json={"targets": ["TP2/RH"]})
        assert r.json()[0]["ok"], r.text
        g = c.get("/api/parts/TP2/RH/geometry").json()
        assert g["camera_set"] == "rear" and g["image_rect"] == [40, 30, 200, 60]


def test_old_part_files_use_the_main_set() -> None:
    from aikensa.domain.recipe import ImageSource

    for v in ("high", "", None):
        img = ImageSource.model_validate({"rect": [0, 0, 10, 10], "calibration_profile": v})
        assert img.calibration_profile == "default"
    img = ImageSource.model_validate({"rect": [0, 0, 10, 10], "calibration_profile": "rear"})
    assert img.calibration_profile == "rear"
