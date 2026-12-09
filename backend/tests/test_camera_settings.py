"""Camera requirements (model / 3072x2048), machine-local camera roles, colour order of the IC4 driver."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest
import yaml
from pydantic import ValidationError

from aikensa.domain.station import (
    CameraAssignment,
    CameraRequirements,
    StationConfig,
    apply_camera_assignment,
)
from aikensa.hardware.cameras.base import CameraDriver, CameraError, UnsupportedCameraError
from aikensa.hardware.cameras.stream import CameraStream

IC4_STATION: dict[str, Any] = {
    "id": "two",
    "name": "two IC4 cameras",
    "cameras": [
        {"id": "cam1", "driver": "ic4", "serial": "111"},
        {"id": "cam2", "driver": "ic4", "serial": "222"},
    ],
    "io": {"driver": "sim"},
}


def test_requirements_messages() -> None:
    req = CameraRequirements()
    assert req.model_problem("DFK 33UX178") is None
    msg = req.model_problem("DFK 37BUX287")
    assert msg and "not supported" in msg and "DFK 33UX178" in msg and req.reason in msg
    assert req.size_problem((3072, 2048)) is None
    assert "1920×1080" in (req.size_problem((1920, 1080)) or "")
    assert CameraRequirements(enforce=False).model_problem("anything") is None


def test_station_requires_3072x2048() -> None:
    StationConfig.model_validate(IC4_STATION)  # default resolution is the required one
    one = {"id": "cam1", "driver": "ic4", "serial": "1", "resolution": [1920, 1080]}
    bad = {**IC4_STATION, "cameras": [one]}
    with pytest.raises(ValidationError, match="3072x2048"):
        StationConfig.model_validate(bad)
    webcam = {**IC4_STATION, "cameras": [{"id": "cam1", "driver": "opencv", "index": 0}]}
    with pytest.raises(ValidationError, match=r"driver 'opencv' is not allowed.*use driver: ic4"):
        StationConfig.model_validate(webcam)  # every station uses The Imaging Source IC4 driver
    no_res = {**webcam, "camera_requirements": {"drivers": ["ic4", "opencv"]}}
    with pytest.raises(ValidationError, match="resolution"):
        StationConfig.model_validate(no_res)
    StationConfig.model_validate({**bad, "camera_requirements": {"enforce": False}})
    sim = {**IC4_STATION, "cameras": [{"id": "cam1", "driver": "synthetic", "resolution": [640, 480]}]}
    StationConfig.model_validate(sim)  # simulators are exempt


def test_apply_camera_assignment() -> None:
    cfg = StationConfig.model_validate(IC4_STATION)
    swapped = apply_camera_assignment(cfg, CameraAssignment(cameras={"cam1": "222", "cam2": "111"}))
    assert [c.serial for c in swapped.cameras] == ["222", "111"]  # type: ignore[union-attr]
    assert apply_camera_assignment(cfg, None) is cfg
    with pytest.raises(ValueError, match="twice"):
        apply_camera_assignment(cfg, CameraAssignment(cameras={"cam1": "222"}))
    with pytest.raises(ValueError, match="unknown"):
        apply_camera_assignment(cfg, CameraAssignment(cameras={"cam7": "9"}))


# -- IC4 driver with a fake SDK ------------------------------------------------------------------
class _FakeIc4Error(Exception):
    pass


def _fake_ic4(
    model: str,
    width: int = 3072,
    height: int = 2048,
    image: np.ndarray | None = None,
    driver: bool = True,
    devices: list[Any] | None = None,  # [] = driver installed, no camera plugged in
) -> Any:
    props: dict[str, Any] = {"WIDTH_MAX": width, "HEIGHT_MAX": height, "PIXEL_FORMAT": "BayerRG8"}
    sinks: list[Any] = []

    class PropertyMap:
        def set_value(self, pid: str, value: Any) -> None:
            if pid in ("WIDTH", "HEIGHT"):  # the sensor cannot go above its size
                value = min(value, props[f"{pid}_MAX"])
            props[pid] = value

        def _get(self, pid: str) -> Any:
            if pid not in props:
                raise _FakeIc4Error(pid)
            return props[pid]

        get_value_int = get_value_float = get_value_str = get_value_bool = _get

    class Buffer:
        def __init__(self, img: np.ndarray) -> None:
            self.img = img

        def numpy_copy(self) -> np.ndarray:
            return self.img.copy()

        def release(self) -> None:
            pass

    class SnapSink:
        def __init__(self, strategy: Any = None, accepted_pixel_formats: list[str] | None = None) -> None:
            self.formats = accepted_pixel_formats or []
            sinks.append(self)

        def snap_single(self, timeout_ms: int) -> Buffer:
            assert image is not None
            return Buffer(image)

    class Grabber:
        def __init__(self, dev: Any) -> None:
            self.device_property_map = PropertyMap()
            self.is_streaming = self.is_device_open = False

        def stream_setup(self, sink: Any) -> None:
            pass

    names = ["WIDTH", "HEIGHT", "WIDTH_MAX", "HEIGHT_MAX", "PIXEL_FORMAT", "OFFSET_X", "OFFSET_Y"]
    dev = SimpleNamespace(model_name=model, serial="111", unique_name="x")
    usb3 = [SimpleNamespace(transport_layer_type="USB3VISION")] if driver else []
    return SimpleNamespace(
        DeviceEnum=SimpleNamespace(
            devices=lambda: (devices if devices is not None else [dev]) if driver else [],
            interfaces=lambda: usb3,
        ),
        TransportLayerType=SimpleNamespace(USB3VISION="USB3VISION"),
        Grabber=Grabber,
        PropId=SimpleNamespace(**{n: n for n in names}),
        PixelFormat=SimpleNamespace(BayerRG8="BayerRG8", BGR8="BGR8"),
        IC4Exception=_FakeIc4Error,
        SnapSink=SnapSink,
        sinks=sinks,
    )


@pytest.fixture
def ic4_mod(monkeypatch: pytest.MonkeyPatch) -> Any:
    from aikensa.hardware.cameras import ic4_cam

    monkeypatch.setattr(ic4_cam, "_lib_ready", True)
    return ic4_cam


def test_ic4_refuses_other_models_and_sizes(ic4_mod: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = StationConfig.model_validate(IC4_STATION)
    cam = cfg.camera("cam1")
    req = cfg.camera_requirements

    monkeypatch.setattr(ic4_mod, "ic4", _fake_ic4("DFK 37BUX287"))
    with pytest.raises(UnsupportedCameraError, match="DFK 37BUX287 is not supported"):
        ic4_mod.IC4Camera(cam, req).open()

    monkeypatch.setattr(ic4_mod, "ic4", _fake_ic4("DFK 33UX178", 2048, 1536))  # a smaller sensor
    with pytest.raises(UnsupportedCameraError, match=r"2048×1536, needs 3072×2048.*sensor max 2048x1536"):
        ic4_mod.IC4Camera(cam, req).open()

    fake = _fake_ic4("DFK 33UX178")
    monkeypatch.setattr(ic4_mod, "ic4", fake)
    ic4_mod.IC4Camera(cam, req).open()  # supported: opens
    assert fake.sinks[-1].formats == ["BGR8"]  # the SDK debayers (it knows the sensor's Bayer phase)
    assert ic4_mod.list_devices()[0]["model"] == "DFK 33UX178"


def _mosaic_rg(bgr: np.ndarray) -> np.ndarray:
    """GenICam BayerRG8 raw data of a BGR image: row 0 = R G R G..., row 1 = G B G B..."""
    raw = np.empty(bgr.shape[:2], np.uint8)
    raw[0::2, 0::2] = bgr[0::2, 0::2, 2]
    raw[0::2, 1::2] = bgr[0::2, 1::2, 1]
    raw[1::2, 0::2] = bgr[1::2, 0::2, 1]
    raw[1::2, 1::2] = bgr[1::2, 1::2, 0]
    return raw


@pytest.mark.parametrize("name", ["BayerRG8", "BayerBG8", "BayerGR8", "BayerGB8"])
def test_bayer_fallback_gives_bgr(name: str) -> None:
    """GenICam names the pattern from the first row, OpenCV from the second: BayerRG8 is OpenCV's BayerBG.
    The legacy table (BayerRG8 -> COLOR_BayerRG2BGR) therefore produced RGB."""
    from aikensa.hardware.cameras.ic4_cam import _BAYER_TO_BGR

    bgr = np.zeros((64, 64, 3), np.uint8)
    bgr[:, :] = (40, 120, 230)  # orange-ish: B < G < R
    raw = _mosaic_rg(bgr)
    # shift the phase to produce the other GenICam patterns from the same scene
    shifted = {
        "BayerRG8": raw,
        "BayerGR8": raw[:, 1:-1],
        "BayerGB8": raw[1:-1, :],
        "BayerBG8": raw[1:-1, 1:-1],
    }
    out = cv2.cvtColor(np.ascontiguousarray(shifted[name]), _BAYER_TO_BGR[name])
    b, g, r = out[8:-8, 8:-8].reshape(-1, 3).mean(0)
    assert b < g < r and abs(r - 230) < 3 and abs(b - 40) < 3


def test_ic4_read_is_bgr(ic4_mod: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = StationConfig.model_validate(IC4_STATION)
    bgr = np.full((2048, 3072, 3), (40, 120, 230), np.uint8)
    fake = _fake_ic4("DFK 33UX178", image=bgr)
    monkeypatch.setattr(ic4_mod, "ic4", fake)
    cam = ic4_mod.IC4Camera(cfg.camera("cam1"), cfg.camera_requirements)
    cam.open()
    out = cam.read()
    assert out.shape == (2048, 3072, 3) and tuple(out[0, 0]) == (40, 120, 230)  # BGR8 passes through


class _UnsupportedDriver(CameraDriver):
    def open(self) -> None:
        raise UnsupportedCameraError("camera not supported: test reason")

    def read(self) -> np.ndarray:
        raise AssertionError

    def close(self) -> None:
        pass


def test_stream_reports_unsupported() -> None:
    s = CameraStream(_UnsupportedDriver("cam1"), "ic4", 5.0)
    s.start()
    try:
        deadline = time.monotonic() + 3
        while s.status.state != "unsupported" and time.monotonic() < deadline:
            time.sleep(0.02)
        assert s.status.state == "unsupported" and "test reason" in (s.status.last_error or "")
        assert s.status.error_kind == "unsupported"
        assert s.describe()["max_fps"] == 5.0
    finally:
        s.stop()


# -- runtime -------------------------------------------------------------------------------------
def test_assign_cameras_persists(tmp_path: Path) -> None:
    from aikensa.core.events import EventBus
    from aikensa.core.paths import AppPaths
    from aikensa.runtime.local_settings import load_camera_assignment, load_effective_station
    from aikensa.runtime.station import StationRuntime

    paths = AppPaths(tmp_path, tmp_path / "data")
    paths.stations_dir.mkdir(parents=True)
    (paths.stations_dir / "two.yaml").write_text(yaml.safe_dump(IC4_STATION), encoding="utf-8")
    rt = StationRuntime(load_effective_station(paths, "two"), paths, EventBus())  # not started: no SDK
    rt.assign_cameras({"cam1": "222", "cam2": "111"})
    saved = load_camera_assignment(paths, "two")
    assert saved is not None and saved.cameras == {"cam1": "222", "cam2": "111"}
    assert load_effective_station(paths, "two").camera("cam1").serial == "222"  # type: ignore[union-attr]
    assert rt.config.camera("cam1").serial == "222"  # type: ignore[union-attr]
    assert rt.calibration.station is rt.config
    with pytest.raises(ValueError, match="twice"):
        rt.assign_cameras({"cam1": "111", "cam2": "111"})
    rt.assign_cameras({"cam1": "111", "cam2": "222"})  # back; the previous file is kept in history
    assert len(list((paths.settings_dir / "two" / "history").glob("cameras-*.yaml"))) == 1
    # a broken local file never stops the station from starting
    (paths.settings_dir / "two" / "cameras.yaml").write_text("cameras: {cam9: '1'}", encoding="utf-8")
    assert load_effective_station(paths, "two").camera("cam1").serial == "111"  # type: ignore[union-attr]


def test_rotate_camera_setting(tmp_path: Path) -> None:
    """The 180 deg rotation is set per camera on this PC; the camera's lens calibration is converted to the
    turned image (principal point mirrored, tangential terms negated), the previous record goes to history."""
    from datetime import datetime

    from aikensa.core.events import EventBus
    from aikensa.core.paths import AppPaths
    from aikensa.domain.calibration import IntrinsicsRecord
    from aikensa.runtime.local_settings import load_camera_assignment, load_effective_station
    from aikensa.runtime.station import StationRuntime

    paths = AppPaths(tmp_path, tmp_path / "data")
    paths.stations_dir.mkdir(parents=True)
    (paths.stations_dir / "two.yaml").write_text(yaml.safe_dump(IC4_STATION), encoding="utf-8")
    rt = StationRuntime(load_effective_station(paths, "two"), paths, EventBus())  # not started: no SDK
    rec = IntrinsicsRecord(
        id="r1", camera_id="cam1", created_at=datetime.now(), image_size=(3072, 2048), camera_key="ic4:111",
        camera_matrix=[[2000, 0, 1500], [0, 2000, 1000], [0, 0, 1]],
        dist_coeffs=[-0.1, 0.02, 0.001, -0.002, 0],
    )  # fmt: skip
    rt.calibration.store.save_intrinsics(rec)
    assert rt.calibration.intrinsics_problem(rec) is None

    rt.assign_cameras({"cam1": "111", "cam2": "222"}, rotate={"cam1": True, "cam2": False})
    saved = load_camera_assignment(paths, "two")
    assert saved is not None and saved.rotate_180 == {"cam1": True}  # only what differs from the file
    assert load_effective_station(paths, "two").camera("cam1").rotate_180
    assert rt.config.camera("cam1").rotate_180 and not rt.config.camera("cam2").rotate_180
    assert "rotation" in (rt.calibration.intrinsics_problem(rec) or "")  # the old record would not fit
    conv = rt.calibration.store.load_intrinsics("cam1")
    assert conv is not None and conv.rotate_180 and conv.converted_from == "r1"
    assert rt.calibration.intrinsics_problem(conv) is None
    assert conv.camera_matrix[0][2] == 3071 - 1500 and conv.camera_matrix[1][2] == 2047 - 1000
    assert conv.dist_coeffs == [-0.1, 0.02, -0.001, 0.002, 0]

    rt.assign_cameras({"cam1": "111", "cam2": "222"})  # rotate=None keeps the current rotation
    assert rt.config.camera("cam1").rotate_180
    rt.assign_cameras({"cam1": "111", "cam2": "222"}, rotate={"cam1": False})
    back = rt.calibration.store.load_intrinsics("cam1")
    assert back is not None and not back.rotate_180 and back.camera_matrix == rec.camera_matrix
    assert back.dist_coeffs == rec.dist_coeffs
    with pytest.raises(ValueError, match="unknown camera ids"):
        rt.assign_cameras({"cam1": "111", "cam2": "222"}, rotate={"cam9": True})


def test_fps_camera_setting(tmp_path: Path) -> None:
    """The requested frame rate is set per camera on this PC (only values that differ from the station file
    are saved); out-of-range values and unknown cameras are refused."""
    from aikensa.core.events import EventBus
    from aikensa.core.paths import AppPaths
    from aikensa.runtime.local_settings import load_camera_assignment, load_effective_station
    from aikensa.runtime.station import StationRuntime

    paths = AppPaths(tmp_path, tmp_path / "data")
    paths.stations_dir.mkdir(parents=True)
    (paths.stations_dir / "two.yaml").write_text(yaml.safe_dump(IC4_STATION), encoding="utf-8")
    rt = StationRuntime(load_effective_station(paths, "two"), paths, EventBus())
    base = rt.config.camera("cam2").fps
    devs = {"cam1": "111", "cam2": "222"}

    rt.assign_cameras(devs, fps={"cam1": 3.0, "cam2": base})
    saved = load_camera_assignment(paths, "two")
    assert saved is not None and saved.fps == {"cam1": 3.0}
    assert load_effective_station(paths, "two").camera("cam1").fps == 3.0
    rt.assign_cameras(devs, rotate={"cam1": True})  # fps=None keeps the rate
    assert rt.config.camera("cam1").fps == 3.0
    for bad in ({"cam1": 0.0}, {"cam1": 500.0}, {"cam9": 5.0}):
        with pytest.raises(ValueError):
            rt.assign_cameras(devs, fps=bad)
    assert rt.config.camera("cam1").fps == 3.0  # a refused change leaves the settings as they were


def test_ic4_driver_and_camera_problems_are_reported(ic4_mod: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing USB3 driver, a camera not chosen yet and a camera not connected each give a clear message."""
    cfg = StationConfig.model_validate(IC4_STATION)
    req = cfg.camera_requirements
    monkeypatch.setattr(ic4_mod, "ic4", _fake_ic4("DFK 33UX178", driver=False))
    assert ic4_mod.sdk_problem() == ic4_mod.DRIVER_MISSING
    with pytest.raises(ic4_mod.DriverUnavailableError, match="USB3 camera driver is not installed"):
        ic4_mod.IC4Camera(cfg.camera("cam1"), req).open()

    monkeypatch.setattr(ic4_mod, "ic4", _fake_ic4("DFK 33UX178"))
    assert ic4_mod.sdk_problem() is None
    unset = cfg.camera("cam1").model_copy(update={"serial": ""})
    with pytest.raises(
        CameraError, match=r"no camera chosen for cam1 \(connected: \['DFK 33UX178 s/n 111'\]\)"
    ):
        ic4_mod.IC4Camera(unset, req).open()
    with pytest.raises(CameraError, match=r"s/n 222 not found.*Settings") as e:
        ic4_mod.IC4Camera(cfg.camera("cam2"), req).open()
    assert e.value.kind == "not_found"  # the operator advice: check the cable / choose the camera
    with pytest.raises(CameraError) as e:
        ic4_mod.IC4Camera(unset, req).open()
    assert e.value.kind == "not_chosen"

    monkeypatch.setattr(ic4_mod, "ic4", _fake_ic4("DFK 33UX178", devices=[]))
    with pytest.raises(CameraError) as e:
        ic4_mod.IC4Camera(cfg.camera("cam2"), req).open()
    assert e.value.kind == "none_connected"


def test_camera_warnings_in_status(tmp_path: Path, ic4_mod: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from aikensa.core.events import EventBus
    from aikensa.core.paths import AppPaths
    from aikensa.runtime.local_settings import load_effective_station
    from aikensa.runtime.station import StationRuntime

    paths = AppPaths(tmp_path, tmp_path / "data")
    paths.stations_dir.mkdir(parents=True)
    (paths.stations_dir / "two.yaml").write_text(yaml.safe_dump(IC4_STATION), encoding="utf-8")
    rt = StationRuntime(load_effective_station(paths, "two"), paths, EventBus())
    monkeypatch.setattr(ic4_mod, "ic4", _fake_ic4("DFK 33UX178", driver=False))
    assert rt.status()["camera_warnings"] == [ic4_mod.DRIVER_MISSING]
    assert rt.status()["camera_problems"] == [
        {"camera_id": None, "kind": "driver", "detail": ic4_mod.DRIVER_MISSING}
    ]
    monkeypatch.setattr(ic4_mod, "ic4", _fake_ic4("DFK 33UX178"))
    assert rt.status()["camera_warnings"] == [ic4_mod.DRIVER_MISSING]  # checked at most every 15 s
    rt._sdk_check = None
    assert rt.status()["camera_warnings"] == [] and rt.status()["camera_problems"] == []
