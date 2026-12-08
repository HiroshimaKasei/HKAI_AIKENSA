"""API response models. These define the OpenAPI contract the frontend types are generated from."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from aikensa.domain.calibration import BoardSpec, CanvasSpec, HomographyCamera, IntrinsicsRecord, MergeAdjust
from aikensa.domain.station import CameraControls


class CameraStatusOut(BaseModel):
    camera_id: str
    driver: str
    state: str
    frames: int
    fps: float  # measured capture rate
    max_fps: float = 0.0  # configured limit
    last_error: str | None = None
    width: int | None = None
    height: int | None = None
    driver_info: dict[str, Any] = {}


class IoStatusOut(BaseModel):
    driver: str
    connected: bool
    last_error: str | None = None
    inputs: list[bool]
    outputs: list[bool]
    trigger_bit: int
    driver_info: dict[str, Any] = {}


class StationRef(BaseModel):
    id: str
    name: str


class StatusOut(BaseModel):
    station: StationRef
    running: bool
    trigger_count: int
    cameras: list[CameraStatusOut]
    io: IoStatusOut | None


class EventOut(BaseModel):
    type: str
    ts: float
    data: dict[str, Any]


class DiscoveredCamera(BaseModel):
    model: str
    serial: str
    unique_name: str
    supported: bool = True
    reason: str | None = None  # why it cannot be used
    assigned_to: str | None = None  # station camera id using it


class DiscoverOut(BaseModel):
    ic4: list[DiscoveredCamera]
    sdk_problem: str | None = None


class CameraRequirementsOut(BaseModel):
    enforce: bool
    resolution: tuple[int, int]
    models: list[str]
    reason: str


class CameraRoleOut(BaseModel):
    id: str
    name: str | None
    driver: str
    device: str | None  # IC4 serial / OpenCV index in use (None = simulator)
    station_device: str | None  # value in the station file
    state: str
    fps: float
    max_fps: float
    width: int | None
    height: int | None
    last_error: str | None
    model: str | None = None


class CameraSettingsOut(BaseModel):
    station: str
    requirements: CameraRequirementsOut
    cameras: list[CameraRoleOut]
    devices: list[DiscoveredCamera]
    sdk_problem: str | None = None
    local_file: str | None  # machine-local assignment file (None = station file values)
    moved: list[str] = []  # what calibration moved with the cameras (after a change)


class CameraAssignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cameras: dict[str, str] = Field(description="camera id -> IC4 serial / OpenCV index")
    move_calibration: bool = Field(True, description="Calibration follows the physical camera")


# --------------------------------------------------------------------------------------------
# Calibration & merge
# --------------------------------------------------------------------------------------------
class IntrinsicsSummaryOut(BaseModel):
    id: str
    created_at: datetime
    source: str
    image_size: tuple[int, int]
    rms_px: float | None
    n_views: int
    fx: float
    fy: float
    cx: float
    cy: float
    dist_coeffs: list[float]


class CameraCalibrationOut(BaseModel):
    camera_id: str
    intrinsics: IntrinsicsSummaryOut | None
    intrinsics_problem: str | None
    views: int


class ProfileCameraOut(BaseModel):
    camera_id: str
    present: bool
    created_at: datetime | None
    source: str | None
    n_corners: int
    n_inliers: int
    rms_px: float | None
    undistorted: bool
    problem: str | None


class ProfileOut(BaseModel):
    name: str
    updated_at: datetime | None
    cameras: list[ProfileCameraOut]
    adjust: dict[str, MergeAdjust] = {}  # manual per-camera corrections (missing = none)
    ready: bool


class CalibrationStatusOut(BaseModel):
    intrinsic_board: BoardSpec
    template_board: BoardSpec
    canvas: CanvasSpec
    mm_per_canvas_px: float | None
    merge_cameras: list[str]
    preview_scale: float
    cameras: list[CameraCalibrationOut]
    profiles: list[ProfileOut]


class DetectionOut(BaseModel):
    camera_id: str
    board: str
    corners: int
    total_corners: int
    markers: int
    min_corners: int
    image_width: int
    image_height: int
    points: list[tuple[float, float]]  # normalized 0..1 (x / width, y / height)
    image_jpeg_b64: str  # the frame the detection ran on (max 1280 px wide), so the overlay matches


class ViewsOut(BaseModel):
    camera_id: str
    session: str
    count: int
    min_views: int
    corners: list[int]
    image_size: tuple[int, int] | None
    coverage: list[list[int]]


class AddViewOut(ViewsOut):
    accepted: bool
    reason: str | None
    detected: int


class IntrinsicsSolveOut(BaseModel):
    saved: bool
    poor: bool
    recomputed_profiles: list[str]
    record: IntrinsicsRecord


class HomographyOut(BaseModel):
    saved: bool
    poor: bool
    undistorted: bool
    footprint: list[tuple[float, float]]
    record: HomographyCamera


class MergeInfoOut(BaseModel):
    profile: str
    scale: float
    width: int
    height: int
    canvas_width: int
    canvas_height: int
    cameras: list[str]
    footprints: dict[str, list[tuple[float, float]]]  # full-canvas px


class MergeAdjustOut(BaseModel):
    """Manual corrections in effect for a profile, and for one part on top of it."""

    profile: str
    part: str | None = None
    profile_adjust: dict[str, MergeAdjust]
    part_adjust: dict[str, MergeAdjust]
    part_updated_at: datetime | None = None
    pivots: dict[str, tuple[float, float]]  # rotation / scale centre per camera, full-canvas px


class MergeCaptureOut(BaseModel):
    path: str
    width: int
    height: int


# -- parts / recipes ------------------------------------------------------------------------------
class RecipeInfoOut(BaseModel):
    id: str
    file: str
    part_number: str
    name: dict[str, str | None]
    customer: str | None
    vehicle: str | None
    valid: bool
    error: str | None
    models: list[str]
    profile: str | None = None


class RecipeDetailOut(BaseModel):
    info: RecipeInfoOut
    recipe: dict[str, Any]


class StepTypeOut(BaseModel):
    name: str
    category: str
    summary: str
    schema_: dict[str, Any] = Field(alias="schema")

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class ModelAliasOut(BaseModel):
    alias: str
    sha256: str
    file: str | None


class ModelInfoOut(BaseModel):
    """What is inside a checkpoint (read without running it)."""

    task: str
    names: dict[int, str] = Field(description="class id -> class name, as trained")
    kpt_shape: list[int] | None = None
    imgsz: int | list[int] | str | None = Field(None, description="training image size")
    epochs: int | str | None = None
    trained_at: str | None = None
    ultralytics_version: str | None = None
    needs_compat: bool = Field(False, description="pickled training-only objects; loaded via a compat copy")
    missing_modules: list[str] = []
    blocking: list[str] = Field([], description="missing modules that stop the model from loading")


class ModelDetailOut(BaseModel):
    sha256: str
    file: str
    source: str | None
    added_at: str
    aliases: list[str]
    info: ModelInfoOut | None
    error: str | None = None


class ModelReportOut(BaseModel):
    name: str
    alias: str | None
    file: str | None
    task: str
    status: Literal["ok", "not_registered", "error"]
    sha256: str | None = None
    info: ModelInfoOut | None = None
    problem: str | None = None


class ClassCheckOut(BaseModel):
    step: str
    field: str
    model: str | None
    key: int | str
    status: Literal["ok", "unknown_class", "model_unavailable", "no_model"]
    label: str | None
    message: str | None


class PartModelsOut(BaseModel):
    recipe_id: str
    models: list[ModelReportOut]
    classes: list[ClassCheckOut]


class RegionStepOut(BaseModel):
    step: str
    step_type: str
    model: str | None
    enabled: bool
    rect: tuple[int, int, int, int] = Field(
        description="in use on this station: [x, y, w, h] in part-image px"
    )
    recipe_rect: tuple[int, int, int, int] = Field(description="the part file's value")
    local: bool = Field(description="set on this station (Settings page)")


class RegionSiblingOut(BaseModel):
    recipe_id: str
    rects: dict[str, tuple[int, int, int, int]]


class PartRegionsOut(BaseModel):
    recipe_id: str
    image_size: tuple[int, int] | None
    steps: list[RegionStepOut]
    siblings: list[RegionSiblingOut] = Field(description="other variants of the same part file (copy W / H)")
    file: str | None = Field(description="this station's settings file, if any")


class PromptSettingOut(BaseModel):
    every: int | None = Field(description="Effective interval on this station (None = no prompt)")
    reset_count: bool
    recipe_every: int | None = Field(description="Part file value")
    recipe_reset_count: bool
    local: bool = Field(description="This station overrides the part file")


class PartOperatorOut(BaseModel):
    recipe_id: str
    bundle: PromptSettingOut
    pack: PromptSettingOut
    file: str | None


class PartOperatorIn(BaseModel):
    kind: Literal["bundle", "pack"]
    every: int | None = Field(
        None, ge=0, le=100_000, description="0 = no prompt; null = back to the part file"
    )
    reset_count: bool | None = None


class RegionIn(BaseModel):
    rect: tuple[int, int, int, int] | None = Field(
        description="[x, y, w, h]; null = back to the part file value"
    )


class TraceEntryOut(BaseModel):
    id: str
    step: str
    enabled: bool
    ms: float
    error: str | None
    output: dict[str, Any] | None


class InspectionOut(BaseModel):
    recipe_id: str
    part_number: str
    status: Literal["OK", "NG", "RECHECK"]
    reason: str | None
    message: dict[str, str | None]
    measurements: dict[str, Any]
    trace: list[TraceEntryOut]
    models: dict[str, str]
    duration_ms: float
    image_size: list[int]
    image_jpeg_b64: str | None = None


# -- camera image controls (Settings page) ---------------------------------------------------------
class CameraControlOut(BaseModel):
    name: str  # CameraControls field (exposure_auto, gain_db, hue, ...)
    kind: Literal["bool", "number"]
    unit: str = ""
    available: bool
    locked: bool = False  # e.g. the gain while auto gain is on
    value: float | bool | None = None
    min: float | None = None
    max: float | None = None
    integer: bool = False
    step: float | None = None
    error: str | None = None


class CameraControlsOut(BaseModel):
    camera_id: str
    driver: str
    controls: list[CameraControlOut]
    saved: dict[str, float | bool]  # values stored for this station (re-applied at every start)
    error: str | None = None  # camera not running / does not answer
    failed: list[str] = []  # controls the camera refused in the last change


class CameraControlsIn(BaseModel):
    values: CameraControls
    save: bool = False  # False = try it live only; True = also store it for this station


# -- model import / linking (Models page) -----------------------------------------------------------
class AssignIn(BaseModel):
    recipe_id: str
    model: str = Field(description="recipe model name (slot), e.g. clip")
    sha256: str
    note: str | None = Field(None, max_length=200, description="why (kept in the alias history)")
    dry_run: bool = True
    force: bool = Field(False, description="link despite class warnings (never despite a wrong task)")


class AssignOut(BaseModel):
    recipe_id: str
    model: str
    alias: str | None
    task_expected: str
    task_found: str | None
    current_sha256: str | None
    new_sha256: str
    classes: list[ClassCheckOut]
    blocking: list[str]
    warnings: list[str]
    ok: bool
    applied: bool = False


class AliasHistoryEntryOut(BaseModel):
    sha256: str
    since: str | None = None
    until: str | None = None
    note: str | None = None
    file: str | None = None


class AliasDetailOut(BaseModel):
    alias: str
    sha256: str
    since: str | None = None
    note: str | None = None
    file: str | None = None
    history: list[AliasHistoryEntryOut]
    used_by: list[str] = Field([], description="recipes (variants) whose models use this alias")


# -- production (operator screen) ---------------------------------------------------------------
class CountsOut(BaseModel):
    ok: int
    ng: int


class CountersOut(BaseModel):
    today: CountsOut = Field(description="This calendar day (legacy numofPart)")
    lot: CountsOut = Field(
        description="Since the last lot reset (legacy currentnumofPart, the operator's counter)"
    )


class ProductionPartOut(BaseModel):
    id: str
    part_number: str
    name: dict[str, str | None]
    bundle_every: int | None = None
    pack_every: int | None = None
    profile: str | None = Field(
        None, description="Calibration profile whose merged canvas the part is cut from"
    )
    error: str | None = None


class OperatorOut(BaseModel):
    inspector_id: str | None
    ppms: str | None
    input_status: str


class PromptOut(BaseModel):
    kind: Literal["bundle", "pack"]
    every: int
    text: dict[str, str | None] | None
    sound: str | None


class LastResultOut(BaseModel):
    id: int
    ts: str
    recipe_id: str
    part_number: str
    status: Literal["OK", "NG", "RECHECK"]
    reason: str | None
    message: dict[str, str | None]
    measurements: dict[str, Any]
    duration_ms: float
    counters: CountersOut
    prompt: PromptOut | None
    sound: str | None
    input_status: str


class MySqlStatusOut(BaseModel):
    state: Literal["disabled", "not_configured", "driver_missing", "ok", "error"]
    last_error: str | None
    pending: int
    oldest: str | None


class ProductionStatusOut(BaseModel):
    state: Literal["no_part", "ready", "busy"]
    part: ProductionPartOut | None
    operator: OperatorOut
    counters: CountersOut | None
    last: LastResultOut | None
    mysql: MySqlStatusOut


class SelectPartIn(BaseModel):
    recipe_id: str | None = Field(description="Recipe id (file id or file id/variant); null = no part")


class OperatorIn(BaseModel):
    inspector_id: str | None = None
    ppms: str | None = None


class CounterActionIn(BaseModel):
    action: Literal["reset", "adjust"]
    ok_delta: int = Field(0, ge=-1000, le=1000)
    ng_delta: int = Field(0, ge=-1000, le=1000)
    note: str | None = Field(None, max_length=200)


class TriggerOut(BaseModel):
    accepted: bool
    reason: str | None = Field(None, description="Why not: no_part / busy")


class ResultRowOut(BaseModel):
    id: int
    ts: str
    day: str
    station: str
    recipe_id: str
    part_number: str
    status: Literal["OK", "NG", "RECHECK"]
    reason: str | None
    inspector_id: str | None
    ppms: str | None
    input_status: str
    trigger: str | None
    duration_ms: float | None
    measurements: dict[str, Any] | None
    models: dict[str, str] | None
    image_raw: str | None
    image_result: str | None


class ResultDetailOut(ResultRowOut):
    trace: list[dict[str, Any]] | None


# --------------------------------------------------------------------------------------------
# Settings page: PLC input timing, MySQL connection
# --------------------------------------------------------------------------------------------
class IoTimingOut(BaseModel):
    poll_interval_ms: int
    debounce_ms: int
    station_poll_interval_ms: int
    station_debounce_ms: int
    local: bool = Field(description="True when this PC overrides the station file")
    min_press_ms: int = Field(description="Shortest button press that is recognised (poll + debounce)")
    trigger_input: int


class IoTimingIn(BaseModel):
    """None = use the station file's value."""

    poll_interval_ms: int | None = Field(None, ge=5, le=1000)
    debounce_ms: int | None = Field(None, ge=0, le=2000)


class MySqlSettingsOut(BaseModel):
    enabled: bool
    station_enabled: bool
    enabled_override: bool | None
    host: str | None
    port: int
    user: str | None
    password_set: bool
    sources: dict[str, Literal["settings", "env", "none"]]
    database: str
    table: str
    part_name_override: str | None
    status: MySqlStatusOut


class MySqlSettingsIn(BaseModel):
    """Only the fields that are sent change. ``password``: new password; '' clears it; omit to keep."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    host: str | None = Field(None, max_length=255)
    port: int | None = Field(None, ge=1, le=65535)
    user: str | None = Field(None, max_length=255)
    password: str | None = Field(None, max_length=255)


class MySqlCheckIn(BaseModel):
    """Values typed on the page but not saved yet (empty = the saved value)."""

    host: str | None = None
    port: int | None = Field(None, ge=1, le=65535)
    user: str | None = None
    password: str | None = None


class MySqlCheckOut(BaseModel):
    ok: bool
    error: str | None
    server: str | None
    table_exists: bool
    row_count: int | None
    missing_columns: list[str]
    override_rows: int | None = Field(
        description="Rows already in the table with this station's test partName"
    )
