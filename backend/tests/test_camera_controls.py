"""Camera image controls (Settings page): IC4 driver with a fake SDK, capture-thread calls, saving."""

from __future__ import annotations

import copy
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import yaml

from aikensa.core.events import EventBus
from aikensa.core.paths import AppPaths
from aikensa.domain.station import CameraControls, StationConfig
from aikensa.hardware.cameras.base import CameraDriver, CameraError
from aikensa.hardware.cameras.stream import CameraStream

STATION: dict[str, Any] = {
    "id": "two",
    "name": "two IC4 cameras",
    "cameras": [
        {"id": "cam1", "driver": "ic4", "serial": "111", "fps": 20},
        {"id": "cam2", "driver": "ic4", "serial": "222", "fps": 20},
    ],
    "io": {"driver": "sim"},
}


class _Err(Exception):
    pass


class _Prop:
    def __init__(self, kind: str, value: Any, lo: Any = None, hi: Any = None, inc: Any = None) -> None:
        self.kind, self.value, self.minimum, self.maximum, self.increment = kind, value, lo, hi, inc
        self.is_available, self.is_locked = True, False


class PropFloat(_Prop):
    pass


class PropInteger(_Prop):
    pass


class PropEnumeration(_Prop):
    pass


def fake_ic4() -> Any:
    """IC4 SDK stand-in with the DFK 33UX178 properties the Settings page uses (ranges as probed)."""
    shared: dict[str, Any] = {"thread": None}

    def device_props() -> dict[str, _Prop]:
        p: dict[str, _Prop] = {
            "EXPOSURE_AUTO": PropEnumeration("enum", "Continuous"),
            "EXPOSURE_TIME": PropFloat("float", 10000.0, 20.0, 60e6),
            "GAIN_AUTO": PropEnumeration("enum", "Continuous"),
            "GAIN": PropFloat("float", 0.0, 0.0, 48.0),
            "BALANCE_WHITE_AUTO": PropEnumeration("enum", "Continuous"),
            "HUE": PropFloat("float", 0.0, -180.0, 180.0),
            "SHARPNESS": PropInteger("int", 0, 0, 14, 1),
        }
        for k in ("EXPOSURE_TIME", "GAIN"):
            p[k].is_locked = True  # auto is on
        return p

    class PropertyMap:
        def __init__(self) -> None:
            self.props = device_props()
            self.ratio = {"Red": 1.0, "Green": 1.0, "Blue": 1.0}
            self.selector = "Red"
            self.plain: dict[str, Any] = {"WIDTH": 3072, "HEIGHT": 2048, "PIXEL_FORMAT": "BayerRG8"}

        def _check_thread(self) -> None:
            if shared["thread"] is not None:
                assert threading.current_thread() is shared["thread"], "IC4 used outside its capture thread"

        def find(self, pid: str) -> _Prop:
            self._check_thread()
            if pid == "BALANCE_RATIO":
                return PropFloat("float", self.ratio[self.selector], 0.0, 3.984)
            if pid not in self.props:
                raise _Err(pid)
            return self.props[pid]

        def set_value(self, pid: str, value: Any) -> None:
            self._check_thread()
            if pid == "BALANCE_RATIO_SELECTOR":
                self.selector = value
                return
            if pid == "BALANCE_RATIO":
                if self.props["BALANCE_WHITE_AUTO"].value != "Off":
                    raise _Err("locked")
                self.ratio[self.selector] = value
                return
            if pid in self.props:
                prop = self.props[pid]
                if prop.is_locked:
                    raise _Err(f"{pid} is locked")
                prop.value = value
                if pid.endswith("_AUTO"):  # auto off unlocks the manual value
                    target = {"EXPOSURE_AUTO": "EXPOSURE_TIME", "GAIN_AUTO": "GAIN"}.get(pid)
                    if target:
                        self.props[target].is_locked = value != "Off"
                return
            self.plain[pid] = value

        def _get(self, pid: str) -> Any:
            if pid in self.props:
                return self.props[pid].value
            if pid not in self.plain:
                raise _Err(pid)
            return self.plain[pid]

        get_value_int = get_value_float = get_value_str = get_value_bool = _get

    maps: dict[str, PropertyMap] = {}

    class Buffer:
        def __init__(self, serial: str | None = None) -> None:
            self.serial = serial

        def numpy_copy(self) -> np.ndarray:
            light = shared.get("light", {}).get(self.serial)  # serial -> grey level at 0 dB, 10 ms
            if light is None:
                return np.zeros((2048, 3072, 3), np.uint8)
            pm = maps[self.serial]  # type: ignore[index]
            v = light * 10 ** (pm.props["GAIN"].value / 20) * pm.props["EXPOSURE_TIME"].value / 10000
            bgr = [min(v * pm.ratio[c], 255) for c in ("Blue", "Green", "Red")]
            return np.full((2048, 3072, 3), bgr, np.uint8)

        def release(self) -> None:
            pass

    class SnapSink:
        def __init__(self, strategy: Any = None, accepted_pixel_formats: list[str] | None = None) -> None:
            self.serial: str | None = None

        def snap_single(self, timeout_ms: int) -> Buffer:
            return Buffer(self.serial)

    class Grabber:
        def __init__(self, dev: Any) -> None:
            self.device_property_map = maps.setdefault(dev.serial, PropertyMap())
            self.is_streaming = self.is_device_open = False
            self.serial = dev.serial

        def stream_setup(self, sink: Any) -> None:
            sink.serial = self.serial

    names = [
        "WIDTH", "HEIGHT", "PIXEL_FORMAT", "EXPOSURE_AUTO", "EXPOSURE_TIME", "GAIN_AUTO", "GAIN",
        "BALANCE_WHITE_AUTO", "BALANCE_RATIO_SELECTOR", "BALANCE_RATIO", "HUE", "SHARPNESS",
    ]  # fmt: skip
    devs = [SimpleNamespace(model_name="DFK 33UX178", serial=s, unique_name=s) for s in ("111", "222")]
    return SimpleNamespace(
        DeviceEnum=SimpleNamespace(devices=lambda: devs),
        Grabber=Grabber,
        PropId=SimpleNamespace(**{n: n for n in names}),
        PixelFormat=SimpleNamespace(BayerRG8="BayerRG8", BGR8="BGR8"),
        IC4Exception=_Err,
        SnapSink=SnapSink,
        maps=maps,
        shared=shared,
    )


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Any:
    from aikensa.hardware.cameras import ic4_cam

    sdk = fake_ic4()
    monkeypatch.setattr(ic4_cam, "_lib_ready", True)
    monkeypatch.setattr(ic4_cam, "ic4", sdk)
    return sdk


def _camera(fake: Any, **controls: Any) -> Any:
    from aikensa.hardware.cameras.ic4_cam import IC4Camera

    cfg = StationConfig.model_validate(STATION).camera("cam1")
    cfg = cfg.model_copy(update={"controls": CameraControls(**controls)})
    cam = IC4Camera(cfg)  # type: ignore[arg-type]
    cam.open()
    return cam


def test_controls_lists_values_and_ranges(fake: Any) -> None:
    cam = _camera(fake)
    ctl = {c["name"]: c for c in cam.controls()}
    assert ctl["gain_auto"] == {**ctl["gain_auto"], "kind": "bool", "value": True, "available": True}
    assert ctl["gain_db"]["min"] == 0.0 and ctl["gain_db"]["max"] == 48.0 and ctl["gain_db"]["locked"]
    assert ctl["sharpness"]["integer"] and ctl["sharpness"]["step"] == 1
    assert ctl["wb_red"]["max"] == pytest.approx(3.984)
    assert ctl["saturation"]["available"] is False  # not offered by this (fake) camera


def test_apply_switches_auto_off_first_and_reports_refusals(fake: Any) -> None:
    cam = _camera(fake)
    pm = fake.maps["111"]
    failed = cam.apply_controls(
        CameraControls(gain_auto=False, gain_db=12.5, wb_auto=False, wb_red=1.6, hue=-20, sharpness=3.6)
    )
    assert failed == []
    assert pm.props["GAIN_AUTO"].value == "Off" and pm.props["GAIN"].value == 12.5
    assert pm.ratio["Red"] == 1.6 and pm.props["HUE"].value == -20.0
    assert pm.props["SHARPNESS"].value == 4  # integer property: rounded
    # a value under an enabled auto mode is not sent (the camera locks it)
    assert cam.apply_controls(CameraControls(exposure_auto=True, exposure_us=500)) == []
    assert pm.props["EXPOSURE_TIME"].value == 10000.0
    assert cam.apply_controls(CameraControls(saturation=120)) == ["saturation"]


def test_open_applies_the_saved_controls(fake: Any) -> None:
    _camera(fake, exposure_auto=False, exposure_us=8000, gain_auto=False, gain_db=3)
    pm = fake.maps["111"]
    assert pm.props["EXPOSURE_AUTO"].value == "Off" and pm.props["EXPOSURE_TIME"].value == 8000.0
    assert pm.props["GAIN"].value == 3.0


def test_effective_drops_values_under_auto() -> None:
    c = CameraControls(wb_auto=True, wb_red=1.2, gain_auto=False, gain_db=2)
    assert c.effective().model_dump(exclude_none=True) == {"wb_auto": True, "gain_auto": False, "gain_db": 2}


class _CountingDriver(CameraDriver):
    def __init__(self) -> None:
        super().__init__("cam1")
        self.thread: threading.Thread | None = None

    def open(self) -> None:
        self.thread = threading.current_thread()

    def read(self) -> np.ndarray:
        return np.zeros((4, 4, 3), np.uint8)

    def close(self) -> None:
        pass


def test_stream_call_runs_on_the_capture_thread() -> None:
    drv = _CountingDriver()
    s = CameraStream(drv, "test", max_fps=1.0)  # 1 fps: the call must not wait for the next frame
    with pytest.raises(CameraError, match="not running"):
        s.call(lambda d: 1)
    s.start()
    try:
        deadline = time.monotonic() + 3
        while s.status.state != "running" and time.monotonic() < deadline:
            time.sleep(0.01)
        t0 = time.monotonic()
        assert s.call(lambda d: threading.current_thread()) is drv.thread
        assert time.monotonic() - t0 < 0.5
        with pytest.raises(ZeroDivisionError):
            s.call(lambda d: 1 / 0)  # the error reaches the caller; the stream keeps running
        assert s.call(lambda d: "still") == "still"
    finally:
        s.stop()


def test_runtime_saves_and_reapplies_controls(fake: Any, tmp_path: Path) -> None:
    from aikensa.runtime.local_settings import load_effective_station
    from aikensa.runtime.station import StationRuntime

    stations = tmp_path / "config" / "stations"
    stations.mkdir(parents=True)
    (stations / "two.yaml").write_text(yaml.safe_dump(STATION), encoding="utf-8")
    paths = AppPaths(tmp_path, tmp_path / "data")
    rt = StationRuntime(load_effective_station(paths, "two"), paths, EventBus())
    rt.start()
    try:
        deadline = time.monotonic() + 5
        while any(s.status.state != "running" for s in rt.cameras.values()) and time.monotonic() < deadline:
            time.sleep(0.02)
        fake.shared["thread"] = None
        # live only: nothing stored
        assert rt.set_camera_controls("cam1", CameraControls(hue=10), save=False) == []
        assert not (paths.settings_dir / "two" / "camera_controls.yaml").exists()
        # save: stored, merged with earlier saves, values under auto dropped
        rt.set_camera_controls(
            "cam1", CameraControls(gain_auto=False, gain_db=6, wb_auto=True, wb_red=2), save=True
        )
        rt.set_camera_controls("cam1", CameraControls(hue=-5), save=True)
        info = rt.camera_controls("cam1")
        assert info["saved"] == {"gain_auto": False, "gain_db": 6.0, "wb_auto": True, "hue": -5.0}
        assert {c["name"]: c.get("value") for c in info["controls"]}["gain_db"] == 6.0
        assert rt.config.camera("cam1").controls.gain_db == 6.0  # type: ignore[union-attr]
        hist = list((paths.settings_dir / "two" / "history").glob("camera_controls-*.yaml"))
        assert len(hist) == 1
    finally:
        rt.stop()
    again = load_effective_station(paths, "two")
    assert again.camera("cam1").controls.hue == -5.0  # type: ignore[union-attr]
    assert again.camera("cam2").controls == CameraControls()  # type: ignore[union-attr]


def test_gain_matched_and_saved_per_camera(fake: Any, tmp_path: Path) -> None:
    from aikensa.runtime.local_settings import load_brightness, load_camera_controls, load_effective_station
    from aikensa.runtime.station import StationRuntime

    stations = tmp_path / "config" / "stations"
    stations.mkdir(parents=True)
    (stations / "two.yaml").write_text(yaml.safe_dump(STATION), encoding="utf-8")
    paths = AppPaths(tmp_path, tmp_path / "data")
    fake.shared["light"] = {"111": 60.0, "222": 100.0}  # the same white, one camera sees it darker
    rt = StationRuntime(load_effective_station(paths, "two"), paths, EventBus())
    rt.start()

    def running() -> None:
        deadline = time.monotonic() + 5
        while any(s.latest() is None for s in rt.cameras.values()) and time.monotonic() < deadline:
            time.sleep(0.02)

    rect = (0.2, 0.2, 0.3, 0.3)
    try:
        running()
        # both cameras saved at the same moment (they share one file): neither fails nor gets lost
        with ThreadPoolExecutor(8) as pool:
            list(
                pool.map(
                    lambda i: rt.set_camera_controls(
                        f"cam{i % 2 + 1}", CameraControls(hue=float(i)), save=True
                    ),
                    range(40),
                )
            )
        both = load_camera_controls(paths, "two")
        assert both is not None and set(both.cameras) == {"cam1", "cam2"}

        for cam in ("cam1", "cam2"):
            out = rt.match_brightness_area(cam, rect, 180)
            assert out["reached"] and out["saved"]
            assert rt.area_level(cam, rect)["level"] == pytest.approx(180, abs=3)
        saved = {c: rt.camera_controls(c)["saved"] for c in ("cam1", "cam2")}
        assert saved["cam1"]["gain_db"] == pytest.approx(9.5, abs=0.2)
        assert saved["cam2"]["gain_db"] == pytest.approx(5.1, abs=0.2)
        assert saved["cam1"]["gain_auto"] is False and saved["cam1"]["exposure_auto"] is False
        assert saved["cam1"]["exposure_us"] == 10000.0  # auto exposure off, at the value it had
        assert load_brightness(paths, "two").target == 180 and rt.camera_controls("cam2")["target"] == 180

        # out of the camera's reach: the camera keeps its values and nothing is saved
        fake.shared["light"]["222"] = 0.1
        out = rt.match_brightness_area("cam2", rect, 180)
        assert not out["reached"] and out["limit"] == "max" and not out["saved"]
        assert fake.maps["222"].props["GAIN"].value == saved["cam2"]["gain_db"]
        assert rt.camera_controls("cam2")["saved"] == saved["cam2"]

        # cam1 <-> cam2: the values go with the physical camera
        rt.assign_cameras({"cam1": "222", "cam2": "111"})
        running()
        assert rt.camera_controls("cam1")["saved"] == saved["cam2"]
        assert rt.camera_controls("cam2")["saved"] == saved["cam1"]
        assert fake.maps["111"].props["GAIN"].value == saved["cam1"]["gain_db"]
        file = load_camera_controls(paths, "two")
        assert file is not None and file.cameras["cam2"].gain_db == saved["cam1"]["gain_db"]
    finally:
        rt.stop()


def test_brightness_matched_by_exposure_and_white_to_a_colour(fake: Any, tmp_path: Path) -> None:
    from aikensa.runtime.local_settings import load_brightness, load_effective_station
    from aikensa.runtime.station import StationRuntime

    stations = tmp_path / "config" / "stations"
    stations.mkdir(parents=True)
    (stations / "two.yaml").write_text(yaml.safe_dump(STATION), encoding="utf-8")
    paths = AppPaths(tmp_path, tmp_path / "data")
    fake.shared["light"] = {"111": 60.0, "222": 100.0}
    rt = StationRuntime(load_effective_station(paths, "two"), paths, EventBus())
    rt.start()
    rect = (0.2, 0.2, 0.3, 0.3)
    try:
        deadline = time.monotonic() + 5
        while any(s.latest() is None for s in rt.cameras.values()) and time.monotonic() < deadline:
            time.sleep(0.02)
        # the exposure time changes, the gain keeps its value
        out = rt.match_brightness_area("cam1", rect, 180, "exposure")
        assert out["reached"] and out["saved"] and out["by"] == "exposure"
        assert out["value_before"] == 10000.0 and out["value"] == pytest.approx(30000, rel=0.03)
        saved = rt.camera_controls("cam1")["saved"]
        assert saved["exposure_us"] == pytest.approx(30000, rel=0.03) and saved["gain_db"] == 0.0
        assert saved["exposure_auto"] is False and saved["gain_auto"] is False
        assert rt.camera_controls("cam2")["match_by"] == "exposure"  # the choice is the PC's

        # never longer than the limit of this PC, though the camera could
        fake.shared["light"]["222"] = 1.0
        rt.set_camera_controls("cam2", CameraControls(exposure_auto=False, exposure_us=10000), save=False)
        out = rt.match_brightness_area("cam2", rect, 180, "exposure")
        assert not out["reached"] and out["limit"] == "max" and not out["saved"]
        assert out["value"] == pytest.approx(load_brightness(paths, "two").exposure_max_us)
        assert fake.maps["222"].props["EXPOSURE_TIME"].value == 10000.0

        # white with a set tint; kept, and used when none is given
        out = rt.white_balance_area("cam1", rect, white=(1.1, 0.9))
        assert out["reached"] and out["after"]["r_g"] == pytest.approx(1.1, abs=0.03)
        kept = load_brightness(paths, "two")
        assert (kept.white_rg, kept.white_bg, kept.target, kept.by) == (1.1, 0.9, 180, "exposure")
        assert rt.white_balance_area("cam1", rect)["target"] == {"r_g": 1.1, "b_g": 0.9}
    finally:
        rt.stop()


def test_api_file_camera_has_no_controls(client: Any) -> None:
    r = client.get("/api/settings/cameras/cam1/controls")
    assert r.status_code == 200
    assert r.json()["controls"] == [] and r.json()["driver"] == "file"
    r = client.put("/api/settings/cameras/cam1/controls", json={"values": {"gain_db": 1}, "save": True})
    assert r.status_code == 422 and "no adjustable" in r.json()["detail"]
    assert client.get("/api/settings/cameras/nope/controls").status_code == 404


def test_eight_cameras_matched_at_once_and_swapped_across_sets(fake: Any, tmp_path: Path) -> None:
    from aikensa.runtime.local_settings import load_camera_controls, load_effective_station
    from aikensa.runtime.station import StationRuntime

    ids, serials = [f"cam{i}" for i in range(1, 9)], [str(i) * 3 for i in range(1, 9)]
    raw = copy.deepcopy(STATION)
    raw["cameras"] = [
        {"id": c, "driver": "ic4", "serial": s, "fps": 5} for c, s in zip(ids, serials, strict=True)
    ]
    sets = [{"name": "default", "cameras": ids[:4]}, {"name": "rear", "cameras": ids[4:]}]
    raw["calibration"] = {"camera_sets": sets}
    stations = tmp_path / "config" / "stations"
    stations.mkdir(parents=True)
    (stations / "two.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    paths = AppPaths(tmp_path, tmp_path / "data")
    devs = [SimpleNamespace(model_name="DFK 33UX178", serial=s, unique_name=s) for s in serials]
    fake.DeviceEnum = SimpleNamespace(devices=lambda: devs)
    fake.shared["light"] = {s: 60.0 + 10 * i for i, s in enumerate(serials)}
    rt = StationRuntime(load_effective_station(paths, "two"), paths, EventBus())
    rt.start()

    def running() -> None:
        end = time.monotonic() + 20
        while any(s.latest() is None for s in rt.cameras.values()) and time.monotonic() < end:
            time.sleep(0.02)

    try:
        running()
        with ThreadPoolExecutor(8) as pool:
            outs = list(pool.map(lambda c: rt.match_brightness_area(c, (0.2, 0.2, 0.1, 0.1), 180), ids))
        assert all(o["reached"] and o["saved"] for o in outs)
        file = load_camera_controls(paths, "two")
        assert file is not None and set(file.cameras) == set(ids)
        gain = {s: file.cameras[c].gain_db for c, s in zip(ids, serials, strict=True)}
        assert len(set(gain.values())) == 8
        order = [serials[i] for i in (4, 1, 0, 3, 2, 5, 6, 7)]  # a ring over both sets
        rt.assign_cameras(dict(zip(ids, order, strict=True)))
        running()
        for c, s in zip(ids, order, strict=True):
            assert rt.config.camera(c).controls.gain_db == gain[s]  # type: ignore[union-attr]
            assert fake.maps[s].props["GAIN"].value == gain[s]
    finally:
        rt.stop()
