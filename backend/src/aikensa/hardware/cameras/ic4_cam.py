"""The Imaging Source cameras (DFK 33UX178 etc.) through the IC4 SDK (``pip install imagingcontrol4``).

Lessons from the legacy app (cam_init_ic4.py / crash.log):
* ``Library.init`` is process-global. It is initialised once, lazily, and never torn down while
  IC4 objects may still exist - tearing it down early produced "Library.init was not called" crashes.
* Every IC4 object of one camera is used only from that camera's capture thread.
* ``numpy_copy()`` is used (never ``numpy_wrap``) so the frame owns its memory.
* Manual exposure / gain / white balance are applied only when configured, after switching the
  corresponding auto mode off, so colours are reproducible between restarts.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable
from typing import Any

import cv2
import numpy as np

from aikensa.domain.station import CameraControls, CameraRequirements, IC4CameraConfig
from aikensa.hardware.cameras.base import (
    CameraDriver,
    CameraError,
    CameraNotChosenError,
    CameraNotFoundError,
    UnsupportedCameraError,
)
from aikensa.hardware.errors import DriverUnavailableError

log = logging.getLogger(__name__)

# Settings-page controls: CameraControls field, kind, GenICam property (balance: selector value), unit
_CONTROLS: list[tuple[str, str, str, str]] = [
    ("exposure_auto", "auto", "EXPOSURE_AUTO", ""),
    ("exposure_us", "number", "EXPOSURE_TIME", "us"),
    ("gain_auto", "auto", "GAIN_AUTO", ""),
    ("gain_db", "number", "GAIN", "dB"),
    ("wb_auto", "auto", "BALANCE_WHITE_AUTO", ""),
    ("wb_red", "balance", "Red", ""),
    ("wb_green", "balance", "Green", ""),
    ("wb_blue", "balance", "Blue", ""),
    ("hue", "number", "HUE", "deg"),
    ("saturation", "number", "SATURATION", "%"),
    ("gamma", "number", "GAMMA", ""),
    ("black_level", "number", "BLACK_LEVEL", ""),
    ("sharpness", "number", "SHARPNESS", ""),
    ("contrast", "number", "CONTRAST", ""),
    ("denoise", "number", "DENOISE", ""),
]

try:
    import imagingcontrol4 as ic4
except ImportError:  # pragma: no cover - depends on the station PC
    ic4 = None

_lib_lock = threading.Lock()
_lib_ready = False


def _ensure_library() -> None:
    global _lib_ready
    if ic4 is None:
        raise DriverUnavailableError(
            "imagingcontrol4 is not installed: run `uv sync --extra ic4` in backend/"
        )
    with _lib_lock:
        if not _lib_ready:
            ic4.Library.init(api_log_level=ic4.LogLevel.WARNING, log_targets=ic4.LogTarget.STDERR)
            _lib_ready = True


def list_devices() -> list[dict[str, str]]:
    """Connected IC4 devices (model, serial). Empty when the SDK is missing."""
    try:
        _ensure_library()
    except DriverUnavailableError:
        return []
    return [
        {"model": d.model_name, "serial": d.serial, "unique_name": d.unique_name}
        for d in ic4.DeviceEnum.devices()
    ]


DRIVER_MISSING = (
    "The Imaging Source USB3 camera driver is not installed (no 'IC4 GenTL Driver for USB3Vision Devices'): "
    "install 'IC4 GenTL Driver for USB3Vision Devices' from theimagingsource.com, then restart AIKENSA"
)


def sdk_problem() -> str | None:
    """Why IC4 cameras cannot be used on this PC: the Python SDK or The Imaging Source USB3 driver (GenTL
    producer) is missing. None = both are there (cameras may still be unplugged)."""
    try:
        _ensure_library()
    except DriverUnavailableError as exc:
        return str(exc)
    try:
        layers = {i.transport_layer_type for i in ic4.DeviceEnum.interfaces()}
    except Exception as exc:  # pragma: no cover - SDK internals
        return f"IC4: cannot list the camera drivers: {exc}"
    if ic4.TransportLayerType.USB3VISION not in layers:
        return DRIVER_MISSING
    return None


# Fallback only (normally the SDK debayers, see open()). GenICam names a Bayer pattern after its first row,
# OpenCV after the second, so GenICam BayerRG8 is OpenCV's "BayerBG". The legacy 7GO table used
# COLOR_BayerRG2BGR for BayerRG8, which yields RGB - test_camera_settings.py checks this table.
_BAYER_TO_BGR = {
    "BayerRG8": cv2.COLOR_BayerBG2BGR,
    "BayerBG8": cv2.COLOR_BayerRG2BGR,
    "BayerGR8": cv2.COLOR_BayerGB2BGR,
    "BayerGB8": cv2.COLOR_BayerGR2BGR,
}


class IC4Camera(CameraDriver):
    def __init__(
        self, cfg: IC4CameraConfig, req: CameraRequirements | None = None, timeout_ms: int = 2000
    ) -> None:
        super().__init__(cfg.id)
        self.cfg = cfg
        self.req = req or CameraRequirements(enforce=False)
        self.timeout_ms = timeout_ms
        self._grabber: Any = None
        self._sink: Any = None
        self._convert: int | None = None
        self._model: str | None = None
        self.handles_rotation = False

    # -- property helpers (tolerant across camera models) -----------------------------------------
    def _pm(self) -> Any:
        return self._grabber.device_property_map

    def _set(self, names: Iterable[str], value: Any) -> bool:
        pm = self._pm()
        for name in names:
            pid = getattr(ic4.PropId, name, None)
            if pid is None:
                continue
            try:
                pm.set_value(pid, value)
                return True
            except ic4.IC4Exception:
                continue
        return False

    def _get(self, name: str, kind: str = "float") -> Any:
        pid = getattr(ic4.PropId, name, None)
        if pid is None:
            return None
        try:
            return getattr(self._pm(), f"get_value_{kind}")(pid)
        except ic4.IC4Exception:
            return None

    def _set_balance_ratio(self, selectors: Iterable[str], ratio: float) -> bool:
        ok = False
        for sel in selectors:
            if self._set(["BALANCE_RATIO_SELECTOR"], sel):
                ok = self._set(["BALANCE_RATIO"], float(ratio)) or ok
        return ok

    # -- image controls (Settings page) ----------------------------------------------------------
    def _find(self, prop: str) -> Any:
        pid = getattr(ic4.PropId, prop, None)
        if pid is None:
            return None
        try:
            return self._pm().find(pid)
        except ic4.IC4Exception:
            return None

    def controls(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for name, kind, prop, unit in _CONTROLS:
            ui_kind = "bool" if kind == "auto" else "number"
            item: dict[str, Any] = {"name": name, "kind": ui_kind, "unit": unit}
            if kind == "balance":
                p = self._find("BALANCE_RATIO") if self._set(["BALANCE_RATIO_SELECTOR"], prop) else None
            else:
                p = self._find(prop)
            try:
                if p is None or not p.is_available:
                    out.append({**item, "available": False})
                    continue
                item["available"] = True
                item["locked"] = bool(p.is_locked)
                if kind == "auto":
                    item["value"] = str(p.value) != "Off"
                else:
                    is_int = type(p).__name__ == "PropInteger"
                    item["value"] = p.value
                    item["min"], item["max"] = p.minimum, p.maximum
                    item["integer"] = is_int
                    item["step"] = p.increment if is_int else None
            except ic4.IC4Exception as exc:
                item.update(available=False, error=str(exc))
            out.append(item)
        return out

    def apply_controls(self, values: CameraControls) -> list[str]:
        """Auto modes first (switching an auto off unlocks its manual value), then the values."""
        failed: list[str] = []
        v = values.effective().model_dump()
        for name, kind, prop, _unit in sorted(_CONTROLS, key=lambda c: c[1] != "auto"):
            val = v.get(name)
            if val is None:
                continue
            if kind == "auto":
                ok = self._set([prop], "Continuous" if val else "Off")
            elif kind == "balance":
                ok = self._set_balance_ratio([prop], float(val))
            else:
                p = self._find(prop)
                is_int = p is not None and type(p).__name__ == "PropInteger"
                ok = self._set([prop], round(val) if is_int else float(val))
            if not ok:
                failed.append(name)
        if failed:
            log.warning("camera %s: could not set %s", self.camera_id, failed)
        return failed

    # -- driver interface ------------------------------------------------------------------------
    def open(self) -> None:
        _ensure_library()
        devices = ic4.DeviceEnum.devices()
        if not self.cfg.serial:
            if not devices and (problem := sdk_problem()):
                raise DriverUnavailableError(problem)
            found = [f"{d.model_name} s/n {d.serial}" for d in devices] or "none"
            if not devices:
                raise CameraNotFoundError(
                    f"no camera chosen for {self.camera_id} and no camera connected", none_connected=True
                )
            raise CameraNotChosenError(
                f"no camera chosen for {self.camera_id} (connected: {found}): choose it on Settings → カメラ"
            )
        dev = next((d for d in devices if d.serial == self.cfg.serial), None)
        if dev is None:
            if not devices and (problem := sdk_problem()):
                raise DriverUnavailableError(problem)
            found = [f"{d.model_name} s/n {d.serial}" for d in devices] or "none"
            raise CameraNotFoundError(
                f"IC4 camera s/n {self.cfg.serial} not found (connected: {found}); choose the camera on "
                "Settings → カメラ",
                none_connected=not devices,
            )
        self._model = dev.model_name
        problem = self.req.model_problem(dev.model_name)
        if problem:
            raise UnsupportedCameraError(f"s/n {self.cfg.serial}: {problem}")
        try:
            self._grabber = ic4.Grabber(dev)
        except ic4.IC4Exception as exc:
            raise CameraError(f"cannot open {self.cfg.serial}: {exc}") from exc

        pf = getattr(ic4.PixelFormat, self.cfg.pixel_format, None)
        if pf is None or not self._set(["PIXEL_FORMAT"], pf):
            log.warning("camera %s: could not set pixel format %s", self.camera_id, self.cfg.pixel_format)
        w, h = self.cfg.resolution
        self._set(["OFFSET_AUTO_CENTER"], "Off")
        self._set(["OFFSET_X"], 0)
        self._set(["OFFSET_Y"], 0)
        if not (self._set(["WIDTH"], w) and self._set(["HEIGHT"], h)):
            log.warning("camera %s: could not set resolution %dx%d", self.camera_id, w, h)
        got = (self._get("WIDTH", "int"), self._get("HEIGHT", "int"))
        if got[0] is not None and got[1] is not None:
            problem = self.req.size_problem(
                (int(got[0]), int(got[1])), f"{self._model} s/n {self.cfg.serial}"
            )
            if problem:
                wmax, hmax = self._get("WIDTH_MAX", "int"), self._get("HEIGHT_MAX", "int")
                extra = f" (sensor max {wmax}x{hmax})" if wmax and hmax else ""
                raise UnsupportedCameraError(f"camera not supported: {problem}{extra}")

        # 180 deg = sensor reverse X + Y. If the camera refuses either, both are cleared and the capture
        # stream rotates in software instead (never one reversed axis plus a software rotation).
        hw = bool(self.cfg.rotate_180 and self._set(["REVERSE_X"], True) and self._set(["REVERSE_Y"], True))
        if not hw:
            self._set(["REVERSE_X"], False)
            self._set(["REVERSE_Y"], False)
        self.handles_rotation = hw

        if self.cfg.exposure_us is not None:
            self._set(["EXPOSURE_AUTO"], "Off")
            self._set(["EXPOSURE_TIME"], float(self.cfg.exposure_us))
        if self.cfg.gain_db is not None:
            self._set(["GAIN_AUTO"], "Off")
            self._set(["GAIN"], float(self.cfg.gain_db))
        if self.cfg.white_balance is not None:
            wb = self.cfg.white_balance
            self._set(["BALANCE_WHITE_AUTO"], "Off")
            self._set_balance_ratio(["Red"], wb.r)
            self._set_balance_ratio(["Green", "GreenRed", "GreenBlue"], wb.g)
            self._set_balance_ratio(["Blue"], wb.b)

        self.apply_controls(self.cfg.controls)  # this station's saved controls (Settings page)

        self._set(["ACQUISITION_FRAME_RATE_ENABLE"], True)
        self._set(["ACQUISITION_FRAME_RATE", "FRAME_RATE"], float(self.cfg.fps))

        actual_pf = self._get("PIXEL_FORMAT", "str") or ""
        # The SDK converts the camera's raw format to BGR8 itself: it knows the sensor's Bayer phase (which
        # also changes with REVERSE_X / REVERSE_Y), so no guessing with OpenCV codes.
        bgr8 = getattr(ic4.PixelFormat, "BGR8", None)
        self._sink, self._convert = None, None
        if bgr8 is not None:
            try:
                self._sink = ic4.SnapSink(accepted_pixel_formats=[bgr8])
            except (TypeError, ic4.IC4Exception) as exc:
                log.warning("camera %s: SDK BGR8 conversion unavailable (%s)", self.camera_id, exc)
        if self._sink is None:  # fallback: convert raw frames with OpenCV
            self._sink = ic4.SnapSink()
            self._convert = {
                **_BAYER_TO_BGR,
                "RGB8": cv2.COLOR_RGB2BGR,
                "Mono8": cv2.COLOR_GRAY2BGR,
            }.get(actual_pf)
        self._grabber.stream_setup(self._sink)
        log.info(
            "camera %s: IC4 %s s/n %s opened (%s, %s)",
            self.camera_id,
            self._model,
            self.cfg.serial,
            actual_pf,
            self.settings_readback(),
        )

    def read(self) -> np.ndarray:
        if self._sink is None:
            raise CameraError("camera not open")
        try:
            buf = self._sink.snap_single(self.timeout_ms)
        except ic4.IC4Exception as exc:
            raise CameraError(f"snap failed: {exc}") from exc
        try:
            img = buf.numpy_copy()
        finally:
            buf.release()
        if self._convert is not None:
            img = cv2.cvtColor(img, self._convert)
        return img

    def close(self) -> None:
        g, self._grabber = self._grabber, None
        self._sink = None
        if g is None:
            return
        try:
            if g.is_streaming:
                g.stream_stop()
        except ic4.IC4Exception as exc:
            log.warning("camera %s: stream_stop failed: %s", self.camera_id, exc)
        try:
            if g.is_device_open:
                g.device_close()
        except ic4.IC4Exception as exc:
            log.warning("camera %s: device_close failed: %s", self.camera_id, exc)

    def settings_readback(self) -> dict[str, Any]:
        if self._grabber is None:
            return {}
        return {
            "exposure_us": self._get("EXPOSURE_TIME"),
            "exposure_auto": self._get("EXPOSURE_AUTO", "str"),
            "gain_db": self._get("GAIN"),
            "gain_auto": self._get("GAIN_AUTO", "str"),
            "wb_auto": self._get("BALANCE_WHITE_AUTO", "str"),
            "fps": self._get("ACQUISITION_FRAME_RATE"),
        }

    def describe(self) -> dict[str, Any]:
        return {
            "serial": self.cfg.serial,
            "model": self._model,
            "hw_rotation": self.handles_rotation,
            **self.settings_readback(),
        }
