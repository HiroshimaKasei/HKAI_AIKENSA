"""Station configuration schema (``config/stations/<id>.yaml``).

A *station* is one physical inspection machine (e.g. 7号機 / 23号機). Everything that differs
between machines lives in its station file, never in code.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aikensa.domain.calibration import DEFAULT_SET, MAX_CAMERAS, CalibrationConfig
from aikensa.domain.dio import DioFunctions, DioInput, DioOutput


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --------------------------------------------------------------------------------------------
# Cameras
# --------------------------------------------------------------------------------------------
class _CameraBase(_Strict):
    id: str = Field(pattern=r"^[a-z0-9_]+$", description="Logical camera id used by recipes, e.g. cam1")
    name: str | None = None
    fps: float = Field(10.0, gt=0, le=120, description="Max capture rate of the live stream")
    rotate_180: bool = Field(
        False,
        description="Turn the image 180 deg (camera mounted upside down). IC4 flips on the sensor, other "
        "drivers in software. Calibration records remember it: after a change they are reported out of date "
        "(they describe the image the other way round) until the camera is calibrated again or turned back.",
    )


class FileCameraConfig(_CameraBase):
    """Replays image files from a folder (development, tests, replaying production images)."""

    driver: Literal["file"]
    path: Path = Field(description="Folder of images; relative paths are under the data dir")
    pattern: str = "*.png"
    loop: bool = True


class SyntheticCameraConfig(_CameraBase):
    """Generates a moving test pattern. Needs no files and no hardware."""

    driver: Literal["synthetic"]
    resolution: tuple[int, int] = (1920, 1080)


class OpenCVCameraConfig(_CameraBase):
    """UVC / DirectShow camera through OpenCV (legacy 23GO setup)."""

    driver: Literal["opencv"]
    index: int = Field(ge=0)
    backend: Literal["dshow", "msmf", "any"] = "dshow"
    fourcc: str | None = Field("MJPG", min_length=4, max_length=4)
    resolution: tuple[int, int] | None = None


class WhiteBalance(_Strict):
    r: float = 1.0
    g: float = 1.0
    b: float = 1.0


class CameraControls(_Strict):
    """Image controls of a camera; None = leave the camera's own value. Set on the Settings page and saved
    per station in data/settings/<station>/camera_controls.yaml (applied at every start)."""

    exposure_auto: bool | None = None
    exposure_us: float | None = Field(None, gt=0)
    gain_auto: bool | None = None
    gain_db: float | None = None
    wb_auto: bool | None = None
    wb_red: float | None = Field(None, ge=0)
    wb_green: float | None = Field(None, ge=0)
    wb_blue: float | None = Field(None, ge=0)
    hue: float | None = None
    saturation: float | None = None
    gamma: float | None = None
    black_level: float | None = None
    sharpness: float | None = None
    contrast: float | None = None
    denoise: float | None = None

    def merged(self, other: CameraControls | None) -> CameraControls:
        """These values, overridden by the ones ``other`` sets."""
        if other is None:
            return self
        return self.model_copy(update=other.model_dump(exclude_none=True))

    def effective(self) -> CameraControls:
        """Without the manual values that an enabled auto mode controls (the camera locks them)."""
        drop = {f: None for auto, fields in AUTO_CONTROLS.items() if getattr(self, auto) for f in fields}
        return self.model_copy(update=drop) if drop else self


# auto mode -> the manual values it controls
AUTO_CONTROLS: dict[str, tuple[str, ...]] = {
    "exposure_auto": ("exposure_us",),
    "gain_auto": ("gain_db",),
    "wb_auto": ("wb_red", "wb_green", "wb_blue"),
}


class IC4CameraConfig(_CameraBase):
    """The Imaging Source camera through the IC4 SDK (legacy 7GO setup)."""

    driver: Literal["ic4"]
    serial: str = Field("", description='Camera serial number; "" = not chosen yet (Settings → カメラ)')
    resolution: tuple[int, int] = (3072, 2048)
    pixel_format: str = "BayerRG8"
    exposure_us: float | None = None
    gain_db: float | None = None
    white_balance: WhiteBalance | None = None
    controls: CameraControls = CameraControls()


class CameraControlsFile(_Strict):
    """data/settings/<station>/camera_controls.yaml: camera id -> controls."""

    cameras: dict[str, CameraControls] = {}
    updated_at: datetime | None = None


class BrightnessFile(_Strict):
    """What the white area gets with 設定 → 画質 (① white balance, ② brightness): the same for every camera of
    the PC (data/settings/<station>/brightness.yaml). The same defaults on every PC, so machines match too."""

    target: int = Field(200, ge=50, le=240, description="Brightness, 0-255")
    by: Literal["gain", "exposure"] = Field("gain", description="What is changed to reach the brightness")
    exposure_max_us: float = Field(
        100_000, ge=1000, le=1_000_000, description="Longest exposure time the matching may choose"
    )
    white_rg: float = Field(1.0, ge=0.5, le=1.5, description="Red / green of white (1 = neutral)")
    white_bg: float = Field(1.0, ge=0.5, le=1.5, description="Blue / green of white (1 = neutral)")
    updated_at: datetime | None = None


class EngineeringLockFile(_Strict):
    """Password in front of engineering (設定 → ロック; data/settings/engineering.yaml, this PC). No file = no
    password = open."""

    password_hash: str = Field(repr=False, description="scrypt$n$r$p$salt$hash, never the password")
    lock_after_min: int = Field(15, ge=0, le=480, description="Locks after this idle time; 0 = never")
    updated_at: datetime | None = None


CameraConfig = Annotated[
    FileCameraConfig | SyntheticCameraConfig | OpenCVCameraConfig | IC4CameraConfig,
    Field(discriminator="driver"),
]


# --------------------------------------------------------------------------------------------
# I/O (PLC / button box)
# --------------------------------------------------------------------------------------------
IO_HOST = r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$"  # IPv4 address or host name


class TriggerConfig(_Strict):
    input: int = Field(0, ge=0, le=31, description="Input bit that starts an inspection")
    debounce_ms: int = Field(40, ge=0, le=2000)


class OutputMap(_Strict):
    """Output bits driven by the program. None = not used. (Legacy never drove outputs.)"""

    ok: int | None = Field(None, ge=0, le=31)
    ng: int | None = Field(None, ge=0, le=31)
    busy: int | None = Field(None, ge=0, le=31)
    error: int | None = Field(None, ge=0, le=31, description="The last inspection failed: no result")

    @property
    def used(self) -> list[int]:
        return [b for b in (self.ok, self.ng, self.busy, self.error) if b is not None]

    @model_validator(mode="after")
    def _one_meaning_per_bit(self) -> OutputMap:
        if len(set(self.used)) != len(self.used):
            raise ValueError("two results are on the same output bit")
        return self


class _IoBase(_Strict):
    poll_interval_ms: int = Field(50, ge=5, le=1000)
    trigger: TriggerConfig = TriggerConfig()
    outputs: OutputMap = OutputMap()
    functions: DioFunctions | None = Field(
        None, description="What every input and output does; None = `trigger.input` inspects + `outputs`"
    )


class SimIoConfig(_IoBase):
    driver: Literal["sim"]
    input_count: int = Field(16, ge=1, le=32)
    output_count: int = Field(16, ge=1, le=32)


class SioIoConfig(_IoBase):
    """Ethernet I/O unit speaking the ASCII '@R01' / '@W04...' protocol (hardware/io/sio.py)."""

    driver: Literal["sio"]
    host: str
    port: int = Field(40001, ge=1, le=65535)
    timeout_s: float = Field(3.0, gt=0)


class ModbusRange(_Strict):
    """Bits in a row: coils / discrete inputs, or packed into registers (bit 0 = lowest bit)."""

    area: Literal["coil", "discrete_input", "holding_register", "input_register"]
    address: int = Field(0, ge=0, le=65535, description="First address, counted from 0")
    count: int = Field(16, ge=1, le=32, description="Number of bits")


class ModbusIoConfig(_IoBase):
    """Modbus TCP: AIKENSA connects to the PLC / remote I/O (hardware/io/modbus.py)."""

    driver: Literal["modbus"]
    host: str = Field(pattern=IO_HOST)
    port: int = Field(502, ge=1, le=65535)
    unit_id: int = Field(1, ge=0, le=255)
    timeout_s: float = Field(2.0, gt=0, le=10)
    input_range: ModbusRange = ModbusRange(area="discrete_input")
    output_range: ModbusRange | None = Field(None, description="None = nothing is ever written")

    @model_validator(mode="after")
    def _writable(self) -> ModbusIoConfig:
        o, i = self.output_range, self.input_range
        if o is None:
            return self
        if o.area not in ("coil", "holding_register"):
            raise ValueError("outputs go to coils or holding registers")
        if o.area == i.area and _overlap(o.address, _size(o), i.address, _size(i)):
            raise ValueError("inputs and outputs use the same addresses")
        return self


class SlmpRange(_Strict):
    """Bits in a row from a device: M / L / B are bits, D / W are words (bit 0 = lowest bit)."""

    start: str = Field(
        pattern=r"^([MLD][0-9]{1,6}|[BW][0-9A-F]{1,5})$",
        description="First device, e.g. M100, D200, B1F (B and W hexadecimal). X / Y are not allowed",
    )
    count: int = Field(16, ge=1, le=32, description="Number of bits")

    @property
    def device(self) -> str:
        return self.start[0]

    @property
    def number(self) -> int:
        return int(self.start[1:], 16 if self.device in "BW" else 10)

    @property
    def is_word(self) -> bool:
        return self.device in "DW"


class SlmpIoConfig(_IoBase):
    """Mitsubishi SLMP / MC protocol 3E, binary, TCP (hardware/io/slmp.py)."""

    driver: Literal["slmp"]
    host: str = Field(pattern=IO_HOST)
    port: int = Field(ge=1, le=65535, description="The port opened in the PLC's Ethernet settings")
    network_no: int = Field(0, ge=0, le=255)
    station_no: int = Field(255, ge=0, le=255, description="255 = the PLC that is connected")
    timeout_s: float = Field(2.0, gt=0, le=10)
    input_range: SlmpRange
    output_range: SlmpRange | None = Field(None, description="None = nothing is ever written")

    @model_validator(mode="after")
    def _apart(self) -> SlmpIoConfig:
        o, i = self.output_range, self.input_range
        if o is not None and o.device == i.device and _overlap(o.number, _size(o), i.number, _size(i)):
            raise ValueError("inputs and outputs use the same devices")
        return self


def _size(r: ModbusRange | SlmpRange) -> int:
    """Addresses a range takes: one per bit, or one per 16 bits."""
    word = r.is_word if isinstance(r, SlmpRange) else r.area.endswith("register")
    return (r.count + 15) // 16 if word else r.count


def _overlap(a: int, na: int, b: int, nb: int) -> bool:
    return a < b + nb and b < a + na


IoConfig = Annotated[SimIoConfig | SioIoConfig | ModbusIoConfig | SlmpIoConfig, Field(discriminator="driver")]


def io_counts(io: IoConfig) -> tuple[int, int]:
    """(inputs, outputs) of an I/O section."""
    if isinstance(io, SimIoConfig):
        return io.input_count, io.output_count
    if isinstance(io, SioIoConfig):
        return 16, 16
    return io.input_range.count, io.output_range.count if io.output_range else 0


def io_functions(io: IoConfig) -> DioFunctions:
    """What every input and output does: ``functions``, else the inspect button and ``outputs``."""
    if io.functions is not None:
        return io.functions
    o = io.outputs
    return DioFunctions(
        inputs=[DioInput(bit=io.trigger.input, function="inspect")],
        outputs=[
            DioOutput(bit=bit, function=f)
            for bit, f in ((o.ok, "ok"), (o.ng, "ng"), (o.busy, "busy"), (o.error, "error"))
            if bit is not None
        ],
    )


def check_io_bits(io: IoConfig) -> None:
    n_in, n_out = io_counts(io)
    fn = io_functions(io)
    for r in fn.inputs:
        if r.bit >= n_in:
            what = "trigger input bit" if io.functions is None else f"{r.function}: input bit"
            raise ValueError(f"{what} {r.bit} >= number of inputs {n_in}")
    for w in fn.outputs:
        if w.bit >= n_out:
            raise ValueError(f"{w.function}: output bit {w.bit} >= number of outputs {n_out}")


class DioFile(_Strict):
    """This PC's PLC connection (設定 → PLC入力; data/settings/<station>/dio.yaml): replaces the station
    file's ``io`` section. The button timing stays in io.yaml."""

    io: IoConfig
    updated_at: datetime | None = None


# --------------------------------------------------------------------------------------------
# Other sections
# --------------------------------------------------------------------------------------------
class PartsSelection(_Strict):
    enabled: list[str] | Literal["all"] = Field("all", description="Part ids shown on this station")


class StorageConfig(_Strict):
    db_file: Path = Path("db/aikensa.sqlite3")
    images_dir: Path = Path("images")
    keep_images_days: int = Field(
        30,
        ge=0,
        le=3650,
        description="Inspection images (nama / kekka) older than this many days are deleted; the results DB "
        "keeps every row. 0 = keep forever. Settings page overrides it per PC (storage.yaml).",
    )


class MySqlConfig(_Strict):
    """Central DB mirror. Host / user / password are machine-local (Settings page, or AIKENSA_MYSQL_* env
    vars), never in YAML."""

    enabled: bool = False
    database: str = "AIKENSAresults"
    table: str = "inspection_results"
    part_name_override: str | None = Field(
        None,
        min_length=1,
        description="Test / development stations: every row sent to MySQL uses this partName instead of "
        "the part's, so test rows never count as production on the monitoring dashboard",
    )


class InferenceConfig(_Strict):
    device: str = Field("cuda:0", description="'cuda:0', 'cpu', ...")
    half: bool = False


class CameraRequirements(_Strict):
    """What a real inspection camera must be. Recipes, calibration and mm/px assume this sensor, so a
    different camera is refused (with the reason shown) instead of silently producing other images."""

    enforce: bool = True
    resolution: tuple[int, int] = Field((3072, 2048), description="Required frame size (width, height)")
    models: list[str] = Field(
        ["DFK 33UX178"], description='Accepted IC4 model names (The Imaging Source 1/1.8" 6.3 MP USB3)'
    )
    drivers: list[Literal["ic4", "opencv"]] = Field(
        ["ic4"],
        description="Drivers allowed for real cameras (simulators are always allowed). Every station uses "
        "The Imaging Source IC4 driver (decided 2026-12-09); add opencv only for a test PC with a webcam.",
    )
    reason: str = Field(
        "inspection recipes, calibration boards and mm/px are made for this camera "
        "(3072×2048 sensor, same lens / field of view)",
        description="Why other cameras are not supported (shown to the operator)",
    )

    def model_problem(self, model: str | None) -> str | None:
        if not self.enforce or model is None or model in self.models:
            return None
        return f"camera {model} is not supported: needs {' / '.join(self.models)} — {self.reason}"

    def size_problem(self, size: tuple[int, int] | None, what: str = "camera") -> str | None:
        if not self.enforce or size is None or tuple(size) == tuple(self.resolution):
            return None
        w, h = self.resolution
        return f"{what} delivers {size[0]}×{size[1]}, needs {w}×{h} — {self.reason}"


class UiConfig(_Strict):
    language: Literal["ja", "en", "id"] = "ja"
    preview_max_width: int = Field(1280, ge=320, le=4096)
    preview_jpeg_quality: int = Field(80, ge=30, le=95)
    result_hold_s: float = Field(
        3.0,
        ge=0,
        le=600,
        description="検査 page: seconds a result stays on screen before the live view comes back "
        "(0 = until switched; legacy: 1.5 s)",
    )
    result_line_width: float = Field(
        0.6,
        ge=0.2,
        le=3.0,
        description="Result image (kekka): width of lines and boxes, 1 = the original width",
    )


class MetricsConfig(_Strict):
    """Production metrics (dashboard, 出来高 on the 検査 page)."""

    idle_gap_min: float = Field(
        10.0,
        ge=1,
        le=240,
        description="稼働時間: a gap between two inspections longer than this counts as stopped (minutes)",
    )


class MetricsFile(_Strict):
    """Machine-local override of ``metrics`` (Settings page; data/settings/<station>/metrics.yaml)."""

    idle_gap_min: float | None = Field(None, ge=1, le=240)
    updated_at: datetime | None = None


class DisplayFile(_Strict):
    """Machine-local override of ``ui.result_hold_s`` (Settings;data/settings/<station>/display.yaml)."""

    result_hold_s: float | None = Field(None, ge=0, le=600)
    result_line_width: float | None = Field(None, ge=0.2, le=3.0)
    updated_at: datetime | None = None


DAILY_HOURS_DEFAULT = 24


class DailyRuleFile(_Strict):
    """日常点検 before inspecting (Settings page; data/settings/<station>/daily_check.yaml): when
    ``required``, every 日常点検 position needs an OK result within ``hours``, else 検査 is refused."""

    required: bool = False
    hours: int = Field(DAILY_HOURS_DEFAULT, ge=1, le=168)
    updated_at: datetime | None = None


class StorageFile(_Strict):
    """Machine-local ``storage.keep_images_days`` (Settings page; data/settings/<station>/storage.yaml)."""

    keep_images_days: int | None = Field(None, ge=0, le=3650)
    updated_at: datetime | None = None


class StationConfig(_Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(description="Shown in the header; this PC's own station: set on セットアップ / 設定")
    description: str | None = None
    template: str | None = Field(
        None, description="config/station_templates/<template>.yaml it was made from"
    )
    cameras: list[CameraConfig] = Field(min_length=1, max_length=MAX_CAMERAS)
    cameras_decided: bool = Field(
        True,
        description="The number of cameras was chosen: it is locked (runtime/camera_lock.py). false: a new "
        "PC, still with the number of its kind of machine",
    )
    io: IoConfig
    parts: PartsSelection = PartsSelection()
    storage: StorageConfig = StorageConfig()
    mysql: MySqlConfig = MySqlConfig()
    inference: InferenceConfig = InferenceConfig()
    ui: UiConfig = UiConfig()
    metrics: MetricsConfig = MetricsConfig()
    calibration: CalibrationConfig = CalibrationConfig()
    camera_requirements: CameraRequirements = CameraRequirements()

    @field_validator("cameras")
    @classmethod
    def _unique_camera_ids(cls, cams: list[CameraConfig]) -> list[CameraConfig]:
        ids = [c.id for c in cams]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate camera ids: {dupes}")
        return cams

    @model_validator(mode="after")
    def _io_bits_in_range(self) -> StationConfig:
        check_io_bits(self.io)
        return self

    @model_validator(mode="after")
    def _merge_cameras_exist(self) -> StationConfig:
        known = {c.id for c in self.cameras}
        unknown = [c for c in self.calibration.merge_cameras or [] if c not in known]
        if unknown:
            raise ValueError(f"calibration.merge_cameras: unknown camera ids {unknown}")
        for s in self.calibration.camera_sets:
            unknown = [c for c in s.cameras if c not in known]
            if unknown:
                raise ValueError(f"camera set '{s.name}': unknown camera ids {unknown}")
        return self

    @model_validator(mode="after")
    def _real_camera_resolution(self) -> StationConfig:
        req = self.camera_requirements
        if not req.enforce:
            return self
        for c in self.cameras:
            if not isinstance(c, IC4CameraConfig | OpenCVCameraConfig):
                continue  # simulators are exempt
            if c.driver not in req.drivers:
                raise ValueError(
                    f"camera {c.id}: driver '{c.driver}' is not allowed (camera_requirements.drivers: "
                    f"{req.drivers}); use driver: ic4 (The Imaging Source)"
                )
            if c.resolution is None or tuple(c.resolution) != tuple(req.resolution):
                raise ValueError(
                    f"camera {c.id}: resolution must be {req.resolution[0]}x{req.resolution[1]} "
                    f"(camera_requirements), got {c.resolution}"
                )
        return self

    @property
    def merge_camera_ids(self) -> list[str]:
        """The cameras of the 'default' set."""
        return self.set_camera_ids(DEFAULT_SET)

    def set_camera_ids(self, name: str) -> list[str]:
        """The cameras merged by a profile / camera set, in drawing order."""
        return self.calibration.set_cameras(name, [c.id for c in self.cameras])

    def camera(self, camera_id: str) -> CameraConfig:
        for c in self.cameras:
            if c.id == camera_id:
                return c
        raise KeyError(camera_id)


def camera_key(cam: CameraConfig) -> str:
    """Identity of the physical camera behind a config entry (a calibration belongs to one camera)."""
    if isinstance(cam, IC4CameraConfig):
        return f"ic4:{cam.serial}"
    if isinstance(cam, OpenCVCameraConfig):
        return f"opencv:{cam.backend}:{cam.index}"
    if isinstance(cam, FileCameraConfig):
        return f"file:{cam.path.as_posix()}"
    return f"{cam.driver}:{cam.id}"


def device_id(cam: CameraConfig) -> str | None:
    """The value that picks the physical device: IC4 serial or OpenCV index (None for simulators)."""
    if isinstance(cam, IC4CameraConfig):
        return cam.serial
    if isinstance(cam, OpenCVCameraConfig):
        return str(cam.index)
    return None


class CameraAssignment(_Strict):
    """Machine-local choice of which physical camera is cam1 / cam2 / ... (Settings page).
    Overrides the station file's ``serial`` (IC4) or ``index`` (OpenCV).
    Stored in data/settings/<station>/."""

    cameras: dict[str, str] = Field({}, description="camera id -> IC4 serial or OpenCV index")
    rotate_180: dict[str, bool] = Field(
        {}, description="camera id -> image turned 180 deg (station file if absent)"
    )
    fps: dict[str, Annotated[float, Field(gt=0, le=120)]] = Field(
        {}, description="camera id -> requested capture rate (station file if absent)"
    )
    updated_at: datetime | None = None


def apply_camera_assignment(cfg: StationConfig, assign: CameraAssignment | None) -> StationConfig:
    if assign is None or not (assign.cameras or assign.rotate_180 or assign.fps):
        return cfg
    cams: list[CameraConfig] = []
    for c in cfg.cameras:
        if c.id in assign.rotate_180:
            c = c.model_copy(update={"rotate_180": assign.rotate_180[c.id]})
        if c.id in assign.fps:
            c = c.model_copy(update={"fps": float(assign.fps[c.id])})
        dev = assign.cameras.get(c.id)
        if dev is None or dev == device_id(c):
            cams.append(c)
        elif isinstance(c, IC4CameraConfig):
            cams.append(c.model_copy(update={"serial": dev}))
        elif isinstance(c, OpenCVCameraConfig):
            if not dev.isdigit():
                raise ValueError(f"camera {c.id}: OpenCV index must be a number, got '{dev}'")
            cams.append(c.model_copy(update={"index": int(dev)}))
        else:
            raise ValueError(f"camera {c.id} ({c.driver}) has no physical device to assign")
    unknown = sorted(
        (set(assign.cameras) | set(assign.rotate_180) | set(assign.fps)) - {c.id for c in cfg.cameras}
    )
    if unknown:
        raise ValueError(f"unknown camera ids {unknown}")
    used = [(c.driver, device_id(c)) for c in cams if device_id(c)]  # "" = not chosen yet: no duplicate
    dupes = sorted({f"{d}:{v}" for d, v in used if used.count((d, v)) > 1})
    if dupes:
        raise ValueError(f"the same camera is assigned twice: {dupes}")
    return cfg.model_copy(update={"cameras": cams})


def known_cameras(assign: CameraAssignment | None, cfg: StationConfig) -> CameraAssignment | None:
    """Without the values of cameras this station does not have (a camera taken away on 設定 → カメラ keeps
    its values in the file, so they apply again when it comes back)."""
    if assign is None:
        return None
    ids = {c.id for c in cfg.cameras}
    return assign.model_copy(
        update={
            f: {k: v for k, v in getattr(assign, f).items() if k in ids}
            for f in ("cameras", "rotate_180", "fps")
        }
    )


def apply_camera_controls(cfg: StationConfig, local: CameraControlsFile | None) -> StationConfig:
    if local is None or not local.cameras:
        return cfg
    unknown = sorted(set(local.cameras) - {c.id for c in cfg.cameras})
    if unknown:
        raise ValueError(f"camera controls for unknown camera ids {unknown}")
    cams: list[CameraConfig] = []
    for c in cfg.cameras:
        ctl = local.cameras.get(c.id)
        if ctl is not None and isinstance(c, IC4CameraConfig):
            c = c.model_copy(update={"controls": c.controls.merged(ctl)})
        cams.append(c)
    return cfg.model_copy(update={"cameras": cams})


def load_station(stations_dir: Path, station_id: str) -> StationConfig:
    path = stations_dir / f"{station_id}.yaml"
    if not path.is_file():
        available = sorted(p.stem for p in stations_dir.glob("*.yaml"))
        raise FileNotFoundError(f"station config {path} not found; available: {available}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cfg = StationConfig.model_validate(raw)
    if cfg.id != station_id:
        raise ValueError(f"{path.name}: id '{cfg.id}' must match the file name '{station_id}'")
    return cfg


def list_station_ids(stations_dir: Path) -> list[str]:
    return sorted(p.stem for p in stations_dir.glob("*.yaml"))


class IoTimingFile(_Strict):
    """Machine-local PLC settings (Settings → PLC入力; data/settings/<station>/io.yaml), applied over the
    station file's ``io`` section. A button press is recognised when it lasts at least
    ``poll_interval_ms + debounce_ms``. ``host`` / ``port``: the SiO unit's address (sio driver only).
    None = the station file's value."""

    poll_interval_ms: int | None = Field(None, ge=5, le=1000)
    debounce_ms: int | None = Field(None, ge=0, le=2000)
    host: str | None = Field(None, pattern=IO_HOST)
    port: int | None = Field(None, ge=1, le=65535)
    updated_at: datetime | None = None


def apply_io_timing(cfg: StationConfig, timing: IoTimingFile | None) -> StationConfig:
    if timing is None:
        return cfg
    io = cfg.io
    upd: dict[str, object] = {}
    if timing.poll_interval_ms is not None:
        upd["poll_interval_ms"] = timing.poll_interval_ms
    if timing.debounce_ms is not None:
        upd["trigger"] = io.trigger.model_copy(update={"debounce_ms": timing.debounce_ms})
    if isinstance(io, SioIoConfig):
        if timing.host is not None:
            upd["host"] = timing.host
        if timing.port is not None:
            upd["port"] = timing.port
    if not upd:
        return cfg
    return cfg.model_copy(update={"io": io.model_copy(update=upd)})


class MySqlConnectionFile(_Strict):
    """Machine-local MySQL connection (Settings page; data/settings/mysql.yaml). The password is stored
    encrypted for this Windows user (``core.secrets``). Empty fields fall back to AIKENSA_MYSQL_* env vars."""

    enabled: bool | None = Field(None, description="None = the station file's mysql.enabled")
    host: str | None = None
    port: int | None = Field(None, ge=1, le=65535)
    user: str | None = None
    password: str | None = Field(None, description="core.secrets.protect() token, never plain text")
    machine_no: int | None = Field(
        None, ge=0, le=9999, description="号機 number of this PC, sent as machineNo (None = NULL)"
    )
    updated_at: datetime | None = None
