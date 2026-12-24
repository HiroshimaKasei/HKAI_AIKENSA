"""API response models. These define the OpenAPI contract the frontend types are generated from."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from aikensa.assistant.local.catalog import VOLUME_MAX, VOLUME_MIN
from aikensa.assistant.local.models import ModelInfo
from aikensa.domain.acquisition import AcquisitionSettings
from aikensa.domain.assistant import Area
from aikensa.domain.calibration import BoardSpec, CanvasSpec, HomographyCamera, IntrinsicsRecord, MergeAdjust
from aikensa.domain.dio import DioFunctions
from aikensa.domain.layout import InspectionLayout, LayoutPosition
from aikensa.domain.station import IO_HOST, CameraControls, IoConfig


class CameraProblemOut(BaseModel):
    camera_id: str | None = Field(description="None = every IC4 camera (driver / SDK missing)")
    kind: Literal["driver", "none_connected", "not_found", "not_chosen", "unsupported", "lost", "error"]
    detail: str


class CameraStatusOut(BaseModel):
    camera_id: str
    driver: str
    state: str
    frames: int
    fps: float  # measured capture rate
    max_fps: float = 0.0  # configured limit
    last_error: str | None = None
    error_kind: str | None = None
    width: int | None = None
    height: int | None = None
    driver_info: dict[str, Any] = {}


class IoStatusOut(BaseModel):
    driver: str
    connected: bool
    last_error: str | None = None
    inputs: list[bool]
    outputs: list[bool]
    trigger_bit: int | None = Field(
        None, description="Input that starts an inspection (None = no such input)"
    )
    functions: DioFunctions = Field(DioFunctions(), description="What every input and output does")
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
    camera_warnings: list[str] = Field(
        [], description="Camera problems to show on every screen (driver missing, wrong / missing camera)"
    )
    camera_problems: list[CameraProblemOut] = Field(
        [], description="The same problems, typed: the screen shows what to check and do for each kind"
    )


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
    rotate_180: bool = Field(False, description="Image turned 180 deg (in use)")
    station_rotate_180: bool = Field(False, description="Value in the station file")
    hw_rotation: bool | None = Field(None, description="The camera turns the image itself (IC4 sensor flip)")
    station_fps: float = Field(0.0, description="Requested frame rate in the station file (max_fps = in use)")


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
    rotate_180: dict[str, bool] | None = Field(
        None, description="camera id -> turn the image 180 deg (omitted = keep the current setting)"
    )
    fps: dict[str, float] | None = Field(
        None, description="camera id -> requested frame rate, 0 < fps <= 120 (omitted = keep)"
    )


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


class LayoutOverlapOut(BaseModel):
    cameras: list[str]
    px: float
    squares: float
    mm: float | None = None


class RowCoverageOut(BaseModel):
    """What the calibrated cameras of a row see together."""

    width_px: float
    width_mm: float | None
    neighbours: list[LayoutOverlapOut] = Field(description="Left to right; px < 0 = a gap no camera sees")


class ProfileOut(BaseModel):
    """A camera set (カメラ構成) with its own canvas and homographies."""

    name: str
    label: str | None = None
    canvas: CanvasSpec
    template_board: BoardSpec
    board: str | None = Field(None, description="Key of the board in config/calibration_boards.yaml")
    board_columns: int = Field(description="Columns of the board that have to be printed for its cameras")
    mm_per_canvas_px: float | None
    updated_at: datetime | None
    cameras: list[ProfileCameraOut]
    adjust: dict[str, MergeAdjust] = {}  # manual per-camera corrections (missing = none)
    ready: bool
    coverage: RowCoverageOut | None = Field(
        None, description="None until every camera is calibrated, or when they do not stand in a row"
    )


class CalibrationStatusOut(BaseModel):
    intrinsic_board: BoardSpec
    template_board: BoardSpec
    canvas: CanvasSpec
    mm_per_canvas_px: float | None
    merge_cameras: list[str]
    preview_scale: float
    cameras: list[CameraCalibrationOut]
    profiles: list[ProfileOut]


Pt = tuple[float, float]


class BoardRange(BaseModel):
    """Board squares inside a camera's view (1-based, inclusive)."""

    col_from: int
    col_to: int
    row_from: int
    row_to: int


class LayoutCameraOut(BaseModel):
    camera_id: str
    image_size: tuple[int, int]
    reference: list[Pt] | None = Field(
        None, description="Where the frame should land on the canvas (TL TR BR BL)"
    )
    reference_board: list[Pt] | None = Field(
        None, description="Board outline in the camera image (px), reference"
    )
    reference_visible: BoardRange | None = None
    current: list[Pt] | None = Field(None, description="Where the frame lands now (saved homography)")
    current_board: list[Pt] | None = Field(
        None, description="Board outline in the camera image, saved homography"
    )
    current_visible: BoardRange | None = None


class LayoutBoardOut(BaseModel):
    rect: tuple[float, float, float, float] = Field(description="x, y, w, h on the canvas (as printed)")
    squares: tuple[int, int] = Field(description="Of the whole board: the corner numbers follow it")
    columns: int = Field(description="Columns printed for this number of cameras")
    square_px: float
    dictionary: str


class CalibrationLayoutOut(BaseModel):
    """Placement guide for the template board across the merge cameras."""

    profile: str
    canvas: dict[str, int]
    board: LayoutBoardOut
    reference_source: Literal["station", "default"]
    cameras: list[LayoutCameraOut]
    overlaps: list[LayoutOverlapOut]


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
    ids: list[int] = Field([], description="ChArUco corner id of each point (board position)")
    board_squares: tuple[int, int] = Field((0, 0), description="Board size in squares (columns, rows)")
    board_to_image: list[list[float]] | None = Field(
        None,
        description="3x3 homography: board (column, row) in squares, (0, 0) = outer corner before column 1 / "
        "row 1 -> image pixels; draws the board and its orientation. None below 6 corners",
    )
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


class LensQualityGrid(BaseModel):
    grid: tuple[int, int] = Field(description="(cols, rows) of the image cells")
    views: list[list[int]] = Field(description="rows x cols: views with board corners in the cell")
    corners: list[list[int]]
    error_px: list[list[float | None]] = Field(
        description="Mean reprojection error per cell (None = no corners)"
    )
    level: list[list[Literal["good", "thin", "none", "poor"]]]
    points: list[tuple[float, float, float]] = Field(
        description="(x, y, error px) of the corners, thinned out"
    )
    view_rms_px: list[float | None]
    covered: float = Field(description="Share of the image at level good")
    edge_shift_px: float = Field(description="Largest distortion correction along the image border")
    corner_shift_px: list[float] = Field(description="Correction at the image corners TL, TR, BR, BL")
    good_views: int


class LensQualityOut(BaseModel):
    views_rotated: bool = Field(
        False, description="Saved views were taken before the image was turned 180 deg (shown turned)"
    )
    converted_from: str | None = Field(None, description="Lens record this one was converted from (rotation)")
    camera_id: str
    record_id: str
    image_size: tuple[int, int]
    problem: str | None = Field(description="Why the calibration is not used (None = in use)")
    rms_px: float | None
    max_rms_px: float
    camera_matrix: list[list[float]]
    dist_coeffs: list[float]
    std_fx_fy_cx_cy: list[float] | None
    views_dir: str | None
    files: list[str]
    quality: LensQualityGrid | None
    error: str | None = Field(description="Why there is no coverage map (e.g. no views kept)")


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


class MergedSampleOut(BaseModel):
    """A saved full-resolution merged canvas (data/samples/merged/<profile>/<name>)."""

    name: str
    saved_at: datetime


class MergeCaptureOut(BaseModel):
    path: str
    width: int
    height: int


# -- parts / recipes ------------------------------------------------------------------------------
class RecipeInfoOut(BaseModel):
    id: str
    file: str
    part_number: str
    display_number: str = Field(
        "", description="Part number to show (without a file tag such as CLIPSOUNYUUKI repeated in it)"
    )
    vehicle_code: str | None = Field(None, description="Short vehicle code for labels: 5A45, JC2D, J42U ...")
    name: dict[str, str | None]
    customer: str | None
    vehicle: str | None
    valid: bool
    error: str | None
    models: list[str]
    profile: str | None = None
    thumbnail: str | None = Field(
        None, description="Version of the part picture (GET /api/parts/{id}/thumbnail?v=...); None = none"
    )
    thumbnail_source: Literal["recipe", "variant", "file"] | None = Field(
        None,
        description="recipe = thumbnail: in the part file; variant / file = an uploaded "
        "<file>[.<variant>].jpg",
    )
    side: Literal["LH", "RH"] | None = Field(None, description="Recipe side: (LH / RH), None = not set")
    kind: Literal["part", "daily_check"] = Field("part", description="part = product; daily_check = 日常点検")
    image_size: tuple[int, int] | None = Field(None, description="Part image [w, h] in the part file")
    status: Literal["draft", "released"] = Field(
        "released", description="draft = a new part being set up: not on 品番選択, cannot be inspected"
    )
    builtin: bool = Field(False, description="Comes with the program (日常点検 gauge): cannot be deleted")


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
    names: dict[int, str] = Field(description="class id -> class name (without the classes not used)")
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
    off: bool = Field(
        False, description="Only checks that are switched off use it (a new check has no model yet)"
    )


class ClassCheckOut(BaseModel):
    step: str
    field: str
    model: str | None
    key: int | str
    status: Literal["ok", "unknown_class", "model_unavailable", "no_model"]
    label: str | None
    message: str | None


class PartModelStatusOut(BaseModel):
    name: str
    alias: str | None
    task: str
    status: Literal["ok", "not_registered", "error"]
    problem: str | None


class PartCameraProblemOut(BaseModel):
    """A camera set that does not see a part's whole crop: the part is not inspected."""

    code: Literal["camera_set", "camera_gone", "not_calibrated"] = Field(
        description="camera_set: this PC has no such set; camera_gone: ``cameras`` were taken out of it; "
        "not_calibrated: ``cameras`` have no homography yet"
    )
    cameras: list[str]
    text: str


class PartStatusOut(BaseModel):
    """Is a part ready to inspect on this PC? (セットアップ / モデル pages, 品番選択 badge)"""

    recipe_id: str
    part_number: str
    name: dict[str, str | None]
    kind: str
    draft: bool = Field(False, description="A new part being set up (not on 品番選択, not inspected yet)")
    enabled: bool = Field(description="Inspected on this station (station file parts.enabled)")
    valid: bool
    error: str | None
    profile: str | None
    models: list[PartModelStatusOut]
    class_problems: int = Field(description="Class ids / names the recipe uses that its models do not have")
    ready: bool = Field(description="Valid, every model loads with the right task and classes")
    camera_problem: PartCameraProblemOut | None = None
    local_crop: bool = Field(
        description="A part with crop / window values still on this PC (from before they moved into the part "
        "file): move them into the part file or drop them (設定 → 検査領域)"
    )


class SetupItemOut(BaseModel):
    label: str
    status: Literal["ok", "warn", "todo"]
    detail: str | None
    code: Literal["models", "leftover", "cameras", "count"] | None = Field(
        None,
        description="models: AI models not ready (missing / broken / classes); leftover: crop / window "
        "values still on this PC (move them into the part file); cameras: the cameras do not see the whole "
        "crop (detail = code of PartCameraProblemOut, missing = the cameras); count: the number of cameras "
        "is not chosen yet (detail = the number now)",
    )
    missing: list[str] = Field(
        [], description="code=models: model names not registered; code=cameras: camera ids"
    )
    broken: list[str] = Field([], description="code=models: model names that do not load / wrong task")
    classes: int = Field(0, description="code=models: class ids / names the models do not have")


class SetupStepOut(BaseModel):
    key: Literal["pc", "install", "cameras", "lens", "homography", "parts", "lock"]
    status: Literal["ok", "warn", "todo"]
    items: list[SetupItemOut]
    counts: dict[str, int] | None = None


class SetupOut(BaseModel):
    station: str
    steps: list[SetupStepOut]
    done: bool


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
    local: bool = Field(
        description="set on this station: 日常点検, or a value left from before 2026-12-10 for a part"
    )
    applies_to: list[str] = Field(
        [], description="Variants a save changes ('' = a part without variants); the part file is shared"
    )


class RegionSiblingOut(BaseModel):
    recipe_id: str
    rects: dict[str, tuple[int, int, int, int]]


class WindowStepOut(BaseModel):
    """A step that looks at the part image with a model or a window (切り出しツール)."""

    step: str
    step_type: str
    model: str | None
    enabled: bool
    kind: Literal["rect", "strip", "around", "full"] = Field(
        description="rect: window [x, y, w, h]; strip: left / right strip `px` wide; around: a crop around "
        "each detection of `source` (`around` says which value sizes it); full: whole image"
    )
    shapes: list[Literal["rect", "strip", "around", "full"]] = Field(
        [], description="what the window can be set to (PUT …/regions/{step}/shape); [] = not adjustable"
    )
    around: Literal["size", "expand", "pad"] | None = Field(
        None,
        description="around: size = square crop of `px` (crop_classify fixed), expand = box + `expand` x its "
        "size (crop_classify bbox_expand), pad = box + `px` on each side (clip_keypoint_offset)",
    )
    expand: float | None = None
    applies_to: list[str] = Field(
        [], description="Variants a change of this window applies to ('' = a part without variants)"
    )
    rect: tuple[int, int, int, int] | None = Field(None, description="in use on this station")
    strip: Literal["left", "right"] | None = None
    px: int | None = None
    source: str | None = Field(None, description="around: the step whose detections are cropped")
    pad: int = Field(0, description="px of constant border added around the window before the model sees it")
    pad_value: int = Field(255, description="border colour (255 = white, legacy segmentation strips)")


class PartRegionsOut(BaseModel):
    recipe_id: str
    image_size: tuple[int, int] | None
    steps: list[RegionStepOut]
    windows: list[WindowStepOut] = Field([], description="every step with a model or a window, in order")
    siblings: list[RegionSiblingOut] = Field(description="other variants of the same part file (copy W / H)")
    file: str | None = Field(description="this station's settings file, if any")
    storage: Literal["part_file", "pc"] = Field(
        "part_file", description="Where a save goes: the part file (parts) or this PC (日常点検)"
    )
    part_file: str | None = Field(None, description="The part file (relative to the install)")


class PromptSettingOut(BaseModel):
    every: int | None = Field(description="Effective interval on this station (None = no prompt)")
    reset_count: bool
    recipe_every: int | None = Field(description="Part file value")
    recipe_reset_count: bool
    local: bool = Field(description="This PC still has its own value from before (a leftover: it applies)")


class ResultHoldOut(BaseModel):
    seconds: float = Field(description="Effective value for this part on this PC (0 = until switched)")
    recipe_seconds: float | None = Field(description="Part file's value; None = the PC default")
    pc_seconds: float = Field(description="This PC's default (Settings)")
    local: bool = Field(description="This PC still has its own value from before (a leftover: it applies)")


class ResultHoldIn(BaseModel):
    seconds: float | None = Field(
        None, ge=0, le=600, description="Saved in the part file; null = only drop this PC's old value"
    )
    pc_default: bool | None = Field(None, description="Remove it from the part file (PC default applies)")


class PartTimerSettings(BaseModel):
    """Timer per part on the 検査 page (part file, ``operator.timer``)."""

    enabled: bool
    seconds: float = Field(ge=1, le=3600, description="Time for one part; kept in the part file when off")


class PartOperatorOut(BaseModel):
    recipe_id: str
    bundle: PromptSettingOut
    pack: PromptSettingOut
    result_hold: ResultHoldOut
    timer: PartTimerSettings | None = Field(None, description="None = a 日常点検 gauge (has no timer)")
    file: str | None
    part_file: str | None = Field(None, description="The part file the values are saved in")
    backups: int = Field(0, description="Earlier versions of the part file kept for undo")


class PartOperatorIn(BaseModel):
    kind: Literal["bundle", "pack"]
    every: int | None = Field(
        None,
        ge=0,
        le=100_000,
        description="Saved in the part file (0 = no prompt); null = only drop this PC's old value",
    )
    reset_count: bool | None = None


class PitchSpecOut(BaseModel):
    """The operator's pitch table of a part before any inspection."""

    step: str = Field(description="The tolerance_check step the table comes from")
    labels: list[str]
    spec: list[float] = Field(description="Nominal values (mm)")
    tol: list[float] = Field(
        description="Tolerance shown to the operator (display_tol, else judge_tol), + side"
    )
    tol_minus: list[float] = Field([], description="Shown - side (equal to tol when symmetric)")
    judge_tol: list[float] = Field(description="Tolerance that decides OK / NG, + side")
    judge_tol_minus: list[float] = Field(
        [], description="- side that decides OK / NG (= judge_tol: symmetric)"
    )
    spans: list[tuple[str, str]] = Field(
        [],
        description="What each column measures: (from, to); L / R = left / right rubber end, C<k> = clip k, "
        "an appended step id with '', or ('TOTAL', ''). Empty = unknown",
    )


class PartPitchOut(BaseModel):
    recipe_id: str
    table: PitchSpecOut | None = Field(None, description="Effective on this station; None = no pitch check")
    file_judge_tol: list[float] = Field([], description="tol in the part file")
    file_judge_tol_minus: list[float] = Field([], description="- side in the part file (= tol: symmetric)")
    file_display_tol: list[float] | None = Field(
        None, description="display_tol in the part file (None = unset)"
    )
    file_display_tol_minus: list[float] | None = None
    local_judge_tol: bool = Field(False, description="This PC still has its own judging tolerance (old)")
    local_display_tol: bool = Field(False, description="This PC still has its own displayed tolerance (old)")
    applies_to: list[str] = Field([], description="Variants a tolerance save changes ('' = no variants)")
    file: str | None = Field(None, description="The station's settings file, if any")
    part_file: str | None = Field(None, description="The part file the nominal values are saved in")
    nominal_backups: int = Field(0, description="Earlier versions of the part file kept for undo")
    builtin: bool = Field(
        False, description="Comes with the program (日常点検 gauge): tolerances are this PC's, nominal fixed"
    )


class ClipColumnOut(BaseModel):
    """One pitch column of the clip chain: what it measures and its nominal value."""

    key: str = Field(description="L-C1, C1-C2, C8-R (ends), katabu (appended), height@C3 (per clip), TOTAL")
    label: str = Field(description="P1, P2 … / TOTAL, as on the 検査 screen")
    a: str = Field(description="from: L / C<k> / an appended step / TOTAL")
    b: str = Field("", description="to: C<k> / R ('' = not a segment)")
    kind: Literal["end", "inner", "total", "table", "other"]
    nominal: float
    tol: float | None = Field(None, description="Its (+) tolerance used for OK / NG")


class WindowCheckOut(BaseModel):
    """A check on one window of the part image (detector + count, or window classifier)."""

    id: str
    kind: Literal["detect", "classify"]
    rect: tuple[int, int, int, int]
    model: str
    enabled: bool
    steps: list[str] = Field(description="Its steps in the part file (the window is on window_step)")
    window_step: str
    reasons: list[str]
    keep_classes: list[int | str] | None = None
    expect: int | None = None
    mode: Literal["exact", "at_least", "at_most"] | None = None
    conf: float | None = None
    classes: dict[str, Literal["OK", "NG"]] | None = None
    min_confidence: float | None = None
    below: str | None = None
    note: str | None = None
    model_state: Literal["ok", "missing", "error"] = Field(
        description="ok = a usable model of the right task is linked to the slot on this PC"
    )


class WindowChecksOut(BaseModel):
    recipe_id: str
    part_image_size: tuple[int, int] | None
    checks: list[WindowCheckOut]
    models: list[ClipModelOut] = Field(description="Every model slot of the part (new checks can reuse one)")
    applies_to: list[str] = Field(description="Variants of the file (a check is added to all of them)")


class WindowCheckIn(BaseModel):
    """A new window check. ``model``: a slot of the right task, or a new slot name (link it later)."""

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")
    kind: Literal["detect", "classify"]
    rect: tuple[int, int, int, int] = Field(description="[x, y, w, h] in part-image pixels")
    model: str = Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")
    reason: str = Field(description="NG reason code (config/reasons.yaml)")
    note: str | None = Field(None, max_length=500)
    # detect
    classes: list[int | str] | dict[str, Literal["OK", "NG"]] | None = Field(
        None, description="detect: class ids / names to count (empty = all); classify: class -> OK / NG"
    )
    expect: int = Field(1, ge=0, le=1000)
    mode: Literal["exact", "at_least", "at_most"] = "at_least"
    conf: float = Field(0.5, gt=0, le=1)
    # classify
    min_confidence: float = Field(0.0, ge=0, le=1)
    below: Literal["NG", "OK", "recheck"] = "NG"


class WindowCheckEnableIn(BaseModel):
    on: bool


class ClipModelOut(BaseModel):
    """A model slot of the part (detector of the chain, or a classifier for checks)."""

    name: str
    task: str
    alias: str | None = None
    status: str = Field(description="ok | not_registered | error")
    classes: dict[int, str] | None = Field(None, description="class id -> name (None = model not available)")
    sha256: str | None = Field(None, description="The checkpoint the alias points at on this PC")
    file: str | None = None
    since: str | None = Field(None, description="When it was linked")
    note: str | None = Field(None, description="Why (the note given when linking)")
    imgsz: int | list[int] | str | None = Field(None, description="Training image size")
    keypoints: int | None = Field(None, description="Pose model: keypoints per instance (kpt_shape)")


class ClipHeightOut(BaseModel):
    """クリップ高さ: a keypoint (pose) model on a padded crop around each clip; one column per clip."""

    id: str
    model: ClipModelOut
    pad: int
    reference: Literal["crop_centre", "box_centre", "keypoint"] = Field(
        description="Measured from the middle of the crop (legacy), the middle of the clip box, or a keypoint"
    )
    keypoint: int
    ref_keypoint: int
    conf: float
    imgsz: int | None
    enabled: bool


class ClipEndsOut(BaseModel):
    """How the part ends of the pitch table are found (端の検出)."""

    method: Literal["keypoint", "mask", "other"] = Field(
        description="keypoint: an end keypoint model on each end window; mask: where the segmentation mask "
        "ends, scanning outward from the outermost clip (legacy 658217UA0A / UJ0A)"
    )
    keypoint: tuple[str, str] | None = Field(description="left / right keypoint steps (null = none)")
    edge: tuple[str, str] | None = Field(description="left / right mask-edge steps (null = not added yet)")
    mask_steps: list[str] = Field(description="segmentation steps whose masks the scan uses")
    y_offset: int = Field(description="mask: scan row below (+) / above (-) the clip centre, px")
    keypoint_model: ClipModelOut | None = None
    mask_model: ClipModelOut | None = None


class ClipCheckOut(BaseModel):
    """A check on the clips (crop_classify): which clips it looks at and what it runs after."""

    id: str
    model: str
    parent: str | None = Field(None, description="The check it runs after (compound) or second-opinions")
    after: Literal["ok", "ng", "uncertain"] | None = Field(
        None, description="ok / ng: only the clips parent found OK / NG; uncertain: parent's unsure clips"
    )
    clips: list[int] = Field(description="Clip numbers (1 = first) it looks at")
    all_clips: bool = Field(description="Every clip, also ones added later")
    which: str
    class_filter: list[int | str] | None = None
    classes: dict[str, str]
    min_confidence: float
    below: str
    crop_size: int | None = None
    enabled: bool = True
    note: str | None = None
    reasons: list[str] = Field([], description="Reason codes of the verdict rules that use it")
    model_state: Literal["ok", "missing", "error", "classes"] = Field(
        "ok",
        description="Its model on this PC: ok | missing (nothing linked to the slot) | error (unreadable / "
        "wrong task) | classes (classes of the model without OK / NG)",
    )
    unmapped: list[str] = Field([], description="Classes of the model that have no OK / NG in this check")


class ClipMarkOut(BaseModel):
    gap: int = Field(description="0 = before C1, k = between Ck and Ck+1, clips = after the last clip")
    type: int | str = Field(description="Expected class (id or name, as the order check lists it)")


class ClipRuleOut(BaseModel):
    reason: str
    when: str


class ClipMarkingsOut(BaseModel):
    """Markings between the clips, checked in one order with the clip types (read only on the page)."""

    step: str = Field(description="The order check (class_sequence_check)")
    source: str = Field(description="Its filter (clip + marking classes, sorted by x)")
    clip_types: list[int | str] = Field(description="Expected type per clip")
    marks: list[ClipMarkOut]
    classes: list[int | str] = Field(description="Marking classes")
    enabled: bool
    rules: list[ClipRuleOut] = Field(description="Verdict rules on the order check")
    color_steps: list[str] = Field(description="Filters that keep only marking classes")
    color_rules: list[ClipRuleOut] = Field(description="Verdict rules on those filters (marking colour)")


class ClipMarkItemOut(BaseModel):
    """A marking on its own step (マーキング): where it is looked for and how it is judged."""

    id: str = Field(description="Its step")
    kind: Literal["gap", "window"] = Field(description="gap = in a gap of the chain; window = own detector")
    step_type: Literal["gap_marking", "marker_pitch"]
    source: str = Field(description="The detections it is looked for in")
    classes: list[int | str] = Field(description="The marking expected")
    wrong: list[int | str] = Field(description="A wrong colour there (verdict wrong(id))")
    gap: int | None = Field(description="kind gap: 0 = before C1, k = between Ck and Ck+1")
    measure: Literal["none", "left", "right", "clip"] = Field(
        description="none = only there or not; left / right = distance from the clip / end on that side "
        "(window: the nearest ref_classes detection); clip = 型部 (marker_pitch) distance to its clip"
    )
    ref_classes: list[int | str]
    pick: str | None = Field(description="marker_pitch: rightmost / leftmost / first_two")
    column: str | None = Field(description="Its pitch column (measured), None = not measured")
    detect: str | None = Field(description="window: the detection step whose roi is the window")
    rect: tuple[int, int, int, int] | None = None
    model: ClipModelOut | None = Field(None, description="window: the detector's model slot")
    enabled: bool
    rules: list[ClipRuleOut] = Field(description="Verdict rules on it")


class ClipMarkResultOut(BaseModel):
    """試す: one marking's result."""

    id: str
    found: bool
    wrong: bool
    gap: int | None
    names: list[str] = Field(description="Classes found in its place (expected and wrong)")
    value: float | None = Field(description="Its distance (mm) when measured")


class ClipMarkFoundOut(BaseModel):
    """試す: a marking found (a detection of a marking class), and between which clips it lies."""

    cls: int
    name: str
    conf: float
    x: float
    gap: int = Field(description="Clips found left of it (0 = before C1)")


class ClipChainOut(BaseModel):
    """クリップ構成 of one variant: clips, their expected types, pitch columns and checks per clip."""

    recipe_id: str
    available: bool = Field(description="False = this part has no pitch table over a clip chain")
    problem: str | None = None
    clips: int = 0
    columns: list[ClipColumnOut] = []
    exclude: list[int] = Field([], description="Clip-to-clip segments left out (1 = C1-C2)")
    has_start: bool = False
    has_end: bool = False
    types: list[int | str] | None = Field(
        None, description="Expected type per clip (None = types not checked)"
    )
    type_by: Literal["id", "name"] = "id"
    keep: list[int | str] | None = None
    stale_classes: list[int | str] = Field(
        [], description="Clip classes the part asks for that the detector model does not have"
    )
    detector: ClipModelOut | None = None
    checks: list[ClipCheckOut] = []
    classifiers: list[ClipModelOut] = Field([], description="Classifier model slots of the part")
    height: ClipHeightOut | None = Field(None, description="Clip heights (None = not measured)")
    ends: ClipEndsOut | None = Field(None, description="How both part ends are found (None = no ends)")
    total_of: str = Field("all", description="What TOTAL sums: all / chain / no_tables (heights left out)")
    markings: ClipMarkingsOut | None = Field(
        None, description="Clip types + markings checked in one order (None = none; types is None then)"
    )
    marks: list[ClipMarkItemOut] = Field([], description="Markings on their own steps (gap / window)")
    image_size: tuple[int, int] | None = Field(None, description="The part image [w, h] (px)")
    marking_classes: list[str] = Field(
        [], description="Detector classes that are not clip classes (candidates for a marking in a gap)"
    )
    applies_to: list[str] = Field([], description="Variants a chain edit changes ('' = no variants)")
    variants: list[str] = []
    part_file: str | None = None
    backups: int = 0


class ClipChainEditIn(BaseModel):
    """Operations applied in order, as one change of the part file (see engine/clip_chain.py):
    add_clip {after}, remove_clip {clip}, set_type {clip, type}, set_class {type?} (every clip is this class;
    without type: take out classes the model does not have), drop_class {type} (the clips of this class are
    removed and nothing looks for it any more), exclude {segment, on, nominal?},
    nominal {column, value}, teach {clips?, types?, nominal{column: value}}, positions {check, clips|null},
    add_check {id, model, classes, crop_size, min_confidence, below, reason, after{check, outcome}?, clips?},
    remove_check {check}, enable_check {check, on}, set_classes {check, classes},
    height {on, nominal?, tol?, pad?, reference?, keypoint?, ref_keypoint?, conf?, imgsz?} (every variant),
    add_marking {id, kind gap|window, classes, wrong_classes?, gap | model + rect + ref_classes?, measure
    none|left|right, nominal?, tol?, reason?, wrong_reason?, conf?, mirror?}, edit_marking {marking, gap?,
    classes?, wrong_classes?, ref_classes?, pick?, measure?, nominal?, tol?, reason?, wrong_reason?, mirror?},
    remove_marking {marking}, order_mark {mark, gap?, type?, remove?} (markings of the clip order)."""

    ops: list[dict[str, Any]] = Field(max_length=200)
    variant_only: bool = Field(False, description="Change only this variant (its own copy of the lists)")


class ClipChainPreviewOut(BaseModel):
    chain: ClipChainOut = Field(description="The chain after the edits (not saved)")
    diff: list[str] = Field(description="Changed lines of the part file (unified diff, ' '/+/- prefix)")
    flagged: list[str] = Field(
        description="Column keys whose values were derived (split / joined): check them"
    )
    touched: list[str] = Field([], description="Checks added / removed for every variant")
    switched_off: dict[str, list[str]] = Field(
        {}, description="Steps the edits switched off (nothing left to look for) -> reasons no longer given"
    )
    applies_to: list[str] = []


class ClipStageOut(BaseModel):
    check: str
    outcome: str = Field(description="OK / NG / uncertain / recheck (this stage)")
    final: str = Field(description="after the second-opinion stages")
    label: str | None = None
    conf: float | None = None


class ClipResultOut(BaseModel):
    clip: int
    cls: int
    name: str
    conf: float
    x: float
    y: float
    checks: list[ClipStageOut] = []


class ClipHeightTestOut(BaseModel):
    """試す, clip heights: one clip's crop as the keypoint model saw it, with the reference line (yellow), the
    keypoint and the measured distance."""

    clip: int = Field(description="1 = leftmost")
    value: float | None = Field(description="mm (rounded as judged); None = no keypoint found (NG)")
    ok: bool | None = Field(None, description="Within tolerance (None = not judged)")
    box: list[float] = Field(description="The crop in part-image px [x1, y1, x2, y2]")
    kp: list[float] | None = None
    ref: list[float] | None = None
    image_jpeg_b64: str | None = None


class ClipChainTestOut(BaseModel):
    """試す: the (edited) recipe run on one image. Nothing is stored or signalled."""

    inspection: InspectionOut
    detected: int = Field(description="Clips found in the chain")
    clips: list[ClipResultOut]
    measured: dict[str, float | None] = Field(
        description="Measured value per column key (columns for the detected clip count)"
    )
    skipped: list[str] = Field([], description="Checks skipped: the chain has the wrong clip count")
    heights: list[ClipHeightTestOut] = Field([], description="Clip heights: one crop per detected clip")
    marks: list[ClipMarkFoundOut] = Field([], description="Markings found (parts with markings)")
    order_ok: bool | None = Field(None, description="The clip + marking order check passed (None = none)")
    mark_results: list[ClipMarkResultOut] = Field([], description="Each marking on its own step")


class WindowFitOut(BaseModel):
    """A window moved / shrunk to fit a changed shared crop (日常点検)."""

    recipe_id: str
    step: str
    before: tuple[int, int, int, int]
    after: tuple[int, int, int, int]


class PartGeometryOut(BaseModel):
    """Scale (mm per pixel) and canvas crop of a part: the part file's value and this station's."""

    recipe_id: str
    kind: Literal["part", "daily_check"] = "part"
    file_mm_per_px: float
    mm_per_px: float = Field(description="Used on this station")
    local_mm_per_px: bool = Field(description="This station overrides the part file's value")
    rect_mode: bool = Field(description="The part image is a rectangle of the canvas (else a warp)")
    file_image_rect: tuple[int, int, int, int] | None = None
    image_rect: tuple[int, int, int, int] | None = None
    local_image_rect: bool = False
    file_warp_quad: list[tuple[float, float]] | None = Field(
        None, description="Warp-cut part: canvas corners TL, TR, BR, BL in the part file"
    )
    warp_quad: list[tuple[float, float]] | None = Field(None, description="Corners used on this station")
    local_warp_quad: bool = False
    rotation_deg: float = Field(0.0, description="Crop frame turned around its centre (+ = clockwise)")
    outline: list[tuple[float, float]] | None = Field(
        None, description="Canvas corners TL, TR, BR, BL actually cut on this station (rotation applied)"
    )
    part_image_size: tuple[int, int] | None = None
    camera_set: str = Field("default", description="Camera set (カメラ構成) the part is cut from")
    camera_set_known: bool = Field(True, description="False: this station has no such camera set")
    canvas_size: tuple[int, int]
    gauge_mm_per_px: float | None = Field(
        None, description="Scale of this station's 日常点検 gauge (reference the part value is compared to)"
    )
    file: str | None = Field(None, description="Settings file of this PC, if any")
    storage: Literal["part_file", "pc"] = Field(
        "part_file", description="Where a save goes: the part file (parts) or this PC (日常点検)"
    )
    part_file: str | None = Field(None, description="The part file (relative to the install)")
    file_rotation_deg: float = Field(0.0, description="Rotation in the part file")
    applies_to: list[str] = Field(
        [], description="Variants a crop save changes ('' = no variants): the crop may be shared in the file"
    )
    scale_applies_to: list[str] = Field([], description="Variants a mm/px save changes ('' = no variants)")
    backups: int = Field(0, description="Earlier versions of the part file kept for undo")
    leftover: bool = Field(
        False,
        description="A part with crop / scale / window values still set on this PC (from before they moved "
        "into the part file): they apply until moved into the part file or discarded",
    )
    windows_fitted: list[WindowFitOut] = Field(
        [], description="After a change: windows moved / shrunk to fit the new shared crop (日常点検)"
    )


class PartGeometryIn(BaseModel):
    """Leave a field out to keep it. A part: a value is saved into the part file; null removes this PC's
    leftover value. 日常点検: saved on this PC; null = back to the part file's value."""

    model_config = ConfigDict(extra="forbid")

    mm_per_px: float | None = Field(None, gt=0, le=10)
    image_rect: tuple[int, int, int, int] | None = None
    warp_quad: list[tuple[float, float]] | None = Field(
        None, min_length=4, max_length=4, description="Warp-cut part: canvas corners TL, TR, BR, BL"
    )
    rotation_deg: float | None = Field(
        None, ge=-45, le=45, description="Turn the crop frame (degrees, + = clockwise); null / 0 = none"
    )
    camera_set: str | None = Field(
        None, description="A part: camera set (カメラ構成) it is cut from; the crop must fit its canvas"
    )
    variant_only: bool | None = Field(
        None, description="A part: write the crop into this variant only (not the value shared by variants)"
    )


class LocalSettingsIn(BaseModel):
    """A part's values left on this PC: move them into the part file, or drop them."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["adopt", "discard"]


class GeometryCopyIn(BaseModel):
    """Copy the source part's values to ``targets`` (recipe ids) on this station."""

    model_config = ConfigDict(extra="forbid")

    targets: list[str] = Field(min_length=1, max_length=500)
    area: bool = Field(
        True,
        description="Copy the crop area (rectangle or 4 corners); a part of another image size takes the "
        "size of the frame at its own mm/px (日常点検: same size only)",
    )
    mm_per_px: bool = Field(False, description="Copy mm per pixel")


class GeometryCopyOut(BaseModel):
    recipe_id: str
    ok: bool
    error: str | None = None


class DailyLastOut(BaseModel):
    id: int
    ts: str
    status: str
    value_mm: float | None = None


class DailyGatePositionOut(BaseModel):
    recipe_id: str
    name: dict[str, str | None]
    last_ts: str | None = Field(description="Newest measurement here (a measurement with an old model: None)")
    last_status: str | None
    ok_until: str | None = Field(description="Its OK counts until then")
    ok: bool


class DailyGateOut(BaseModel):
    required: bool = Field(description="日常点検 before inspecting is switched on (this PC)")
    hours: int = Field(description="How long an OK 日常点検 counts")
    state: Literal["ok", "never", "expired", "ng", "no_gauge"]
    blocking: bool = Field(description="The 検査 button is refused now (production parts)")
    valid_until: str | None
    last_ok_at: str | None
    positions: list[DailyGatePositionOut]


class DailyRuleIn(BaseModel):
    required: bool
    hours: int = Field(24, ge=1, le=168)


class DailyPositionOut(BaseModel):
    recipe_id: str
    name: dict[str, str | None]
    rect: tuple[int, int, int, int] | None = Field(
        description="Canvas box around this position's zone (where the gauge must lie)"
    )
    crop: tuple[int, int, int, int] | None = Field(
        None, description="The crop of the canvas shared by every position (this PC's), before rotation"
    )
    crop_outline: list[tuple[float, float]] | None = Field(
        None, description="Shared crop on the canvas, turned"
    )
    zone: tuple[int, int, int, int] | None = Field(
        None, description="This position's window [x, y, w, h] inside the shared crop (part-image px)"
    )
    zone_step: str | None = Field(None, description="Step whose window (roi) is the zone")
    outline: list[tuple[float, float]] | None = Field(None, description="The zone's 4 corners on the canvas")
    mm_per_px: float
    spec_mm: float | None = None
    tol_mm: float | None = Field(None, description="Judging tolerance")
    display_tol_mm: float | None = None
    valid: bool = True
    error: str | None = None
    today: DailyLastOut | None = Field(None, description="Latest measurement today")


class DailyCheckOut(BaseModel):
    file: str | None = Field(None, description="Part file of the 日常点検 (kind: daily_check)")
    profile: str | None = None
    canvas_size: tuple[int, int]
    positions: list[DailyPositionOut] = []
    problem: str | None = None


class PartNominalIn(BaseModel):
    """Nominal values of the pitch table (mm), saved into the part file (every station)."""

    model_config = ConfigDict(extra="forbid")

    spec: list[float] = Field(description="One value per column, TOTAL included")


class PartPitchIn(BaseModel):
    """Saved in the part file. Leave a field out to keep it. ``tol`` / ``display_tol`` null = only drop this
    PC's old value; ``tol_minus`` / ``display_tol_minus`` null (with the + side) = symmetric."""

    model_config = ConfigDict(extra="forbid")

    variant_only: bool | None = Field(None, description="Write into this variant only")
    tol: list[float] | None = Field(None, description="Judging tolerance per pitch (mm), + side (and - side)")
    tol_minus: list[float] | None = Field(None, description="Judging - side when different (asymmetric)")
    display_tol: list[float] | None = Field(None, description="Displayed tolerance per pitch (mm)")
    display_tol_minus: list[float] | None = Field(None, description="Displayed - side when different")


class WindowShapeIn(BaseModel):
    kind: Literal["rect", "strip", "around", "full"]
    strip: Literal["left", "right"] | None = None
    px: int | None = Field(None, description="strip: width; around: crop size (size) or margin (pad)")
    rect: tuple[int, int, int, int] | None = None
    expand: float | None = Field(None, description="around (expand): margin as a fraction of the box")


class RegionTestIn(BaseModel):
    rect: tuple[int, int, int, int] | None = Field(
        None, description="Try this window [x, y, w, h] (not saved); null = the one in use"
    )
    shape: WindowShapeIn | None = Field(
        None, description="Try another window shape (not saved): whole image, strip, rectangle, around"
    )
    pad: int | None = Field(None, ge=0, le=2048, description="Try this padding (not saved); null = in use")
    pad_value: int | None = Field(None, ge=0, le=255)


class RegionPadIn(BaseModel):
    pad: int = Field(ge=0, le=2048, description="px of border added around the window (0 = none)")
    pad_value: int = Field(255, ge=0, le=255, description="border colour: 255 white, 0 black")


class RegionDetectionOut(BaseModel):
    name: str
    conf: float | None
    box: tuple[float, float, float, float] | None = Field(None, description="x1, y1, x2, y2 in the window")
    point: tuple[float, float] | None = Field(None, description="keypoint in the window")
    label: str | None = Field(None, description="classifier result (crop_classify)")
    below: bool = Field(False, description="found, but under the step's confidence: not used")
    polygon: list[tuple[float, float]] | None = Field(None, description="segmentation outline in the window")


class RegionTestOut(BaseModel):
    step: str
    step_type: str
    region: tuple[int, int, int, int] = Field(description="the window in part-image px [x, y, w, h]")
    image_size: tuple[int, int] = Field(description="the part image [w, h]")
    model_size: tuple[int, int] = Field(
        description="the image the model was given [w, h]: the window plus its padding (= the picture)"
    )
    detections: list[RegionDetectionOut]
    error: str | None = Field(description="first step error up to this step (model missing, …)")
    ms: float
    image_jpeg_b64: str = Field(description="the window with what the step found drawn on it")


class RegionIn(BaseModel):
    rect: tuple[int, int, int, int] | None = Field(
        description="[x, y, w, h]: a part saves it into the part file, 日常点検 on this PC; null = drop this "
        "PC's value (back to the part file's)"
    )


class TraceEntryOut(BaseModel):
    id: str
    step: str
    enabled: bool
    ms: float
    error: str | None
    output: dict[str, Any] | None


class InferenceStepOut(BaseModel):
    """One AI step of a part: its model and the values it runs with (part file)."""

    step: str
    type: str
    note: str | None = Field(None, description="備考: the engineer's note on this step (part file)")
    label: dict[str, str | None] | None = None
    enabled: bool
    model: str | None = Field(None, description="Model slot of the recipe")
    alias: str | None = None
    model_status: Literal["ok", "not_registered", "error"] = "ok"
    trained_imgsz: int | None = Field(None, description="Image size the checkpoint was trained with")
    conf_key: str | None = Field(None, description="conf (detection) or min_confidence (classifier)")
    conf: float | None = None
    conf_default: float | None = None
    size_key: str | None = Field(None, description="imgsz, or image_size for SAHI")
    imgsz: int | None = Field(None, description="Model input size; empty = the trained size")
    slice: list[int] | None = Field(None, description="SAHI tile [height, width] px")
    expand_keys: list[str] = Field(
        [], description="sam_refine: margin_px / margin = how much larger the box is before it goes to SAM"
    )
    margin_px: int | None = Field(None, description="Box expansion in pixels on every side (sam_refine)")
    margin: float | None = Field(
        None, description="Box expansion, part of the box size on every side (sam_refine)"
    )
    scope: Literal["all", "variant"] = Field(
        "all", description="all: the step's value (every variant listed); variant: this variant overrides it"
    )
    variants: list[str] = Field([], description="Variants the value applies to (scope all)")
    local_keys: list[str] = Field(
        [], description="Built-in part: values this PC sets itself (the others are the program's)"
    )
    program: dict[str, float | int | None] = Field(
        {}, description="Built-in part: the program's values of this step (for 'back to the program value')"
    )


class InferenceSettingsOut(BaseModel):
    recipe_id: str
    part_file: str | None
    steps: list[InferenceStepOut]
    backups: int = Field(0, description="Earlier versions of the part file (undo)")
    builtin: bool = Field(
        False, description="The part comes with the program: values are saved on this PC (its settings)"
    )


class InferenceStepIn(BaseModel):
    values: dict[str, float | int | None] = Field(
        {},
        description="conf (0-1), imgsz (multiple of 32, null = the trained size); sam_refine: "
        "margin_px (0-500) and margin (0-2, part of the box size)",
    )
    note: str | None = Field(
        None,
        max_length=500,
        description="備考 of the step (one line); empty / null removes it. Leave out to keep",
    )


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
    decided_by: str | None = Field(None, description="The verdict rule that decided (technical)")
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


class WbRatiosOut(BaseModel):
    r_g: float = Field(description="Red / green (1 = neutral)")
    b_g: float = Field(description="Blue / green (1 = neutral)")


class CameraControlsOut(BaseModel):
    camera_id: str
    driver: str
    controls: list[CameraControlOut]
    saved: dict[str, float | bool]  # values stored for this camera (re-applied at every start)
    target: int = Field(description="Brightness (0-255) white gets on this PC, all cameras")
    match_by: Literal["gain", "exposure"] = Field(description="What is changed to reach the brightness")
    white: WbRatiosOut = Field(description="Colour white gets on this PC, all cameras")
    error: str | None = None  # camera not running / does not answer
    failed: list[str] = []  # controls the camera refused in the last change


class CameraControlsIn(BaseModel):
    values: CameraControls
    save: bool = False  # False = try it live only; True = also store it for this station


class WhiteTargetIn(BaseModel):
    r_g: float = Field(1.0, ge=0.5, le=1.5, description="Red / green white gets (1 = neutral)")
    b_g: float = Field(1.0, ge=0.5, le=1.5, description="Blue / green white gets (1 = neutral)")


class WhiteBalanceIn(BaseModel):
    rect: tuple[float, float, float, float] = Field(
        description="x, y, width, height of the area as parts of the frame (0..1)"
    )
    save: bool = Field(True, description="Keep the values for this station (auto white balance off)")
    white: WhiteTargetIn | None = Field(None, description="Colour the area gets; null = the kept one")


class WhiteBalanceOut(BaseModel):
    before: WbRatiosOut
    after: WbRatiosOut
    target: WbRatiosOut
    values: dict[str, float] = Field(description="wb_red / wb_green / wb_blue set on the camera")
    rounds: int
    reached: bool = Field(description="The area has the wanted colour (within 3 %)")
    pixels: int = Field(description="Pixels of the area that were measured")
    saved: bool
    controls: CameraControlsOut


class AreaLevelOut(BaseModel):
    r: float
    g: float
    b: float
    level: float = Field(description="Brightness of the area, 0-255")
    clipped: float = Field(description="Part of the pixels at the limit of a channel (0..1)")
    pixels: int


class BrightnessMatchIn(BaseModel):
    rect: tuple[float, float, float, float] = Field(
        description="x, y, width, height of the area as parts of the frame (0..1)"
    )
    target: int = Field(ge=50, le=240, description="Brightness the area gets (0-255); kept for this PC")
    by: Literal["gain", "exposure"] = Field("gain", description="What is changed; kept for this PC")


class BrightnessMatchOut(BaseModel):
    before: AreaLevelOut
    after: AreaLevelOut
    target: int
    by: Literal["gain", "exposure"]
    value_before: float = Field(description="Gain (dB) or exposure time (µs), see `by`")
    value: float
    rounds: int
    reached: bool = Field(description="False: the camera went back to its values, nothing saved")
    limit: Literal["min", "max"] | None = Field(description="End of the range where it stopped")
    saved: bool
    controls: CameraControlsOut


# -- the password in front of engineering (設定 → ロック) ---------------------------------------------
class EngineeringOut(BaseModel):
    password_set: bool = Field(description="False: engineering is open for everybody")
    unlocked: bool = Field(description="This browser may use engineering now")
    lock_after_min: int = Field(description="Locks after this idle time; 0 = never")
    min_length: int
    damaged: bool = Field(description="The password file cannot be read: locked until it is deleted")
    here: bool = Field(description="This browser runs on the station PC itself")


class EngineeringUnlockIn(BaseModel):
    password: str = Field(max_length=200)


class EngineeringPasswordIn(BaseModel):
    new: str = Field(max_length=200)
    current: str | None = Field(None, max_length=200, description="Needed to change a password")


class EngineeringRemoveIn(BaseModel):
    current: str = Field(max_length=200)


class EngineeringTimeIn(BaseModel):
    lock_after_min: int = Field(ge=0, le=480)


# -- model import / linking (Models page) -----------------------------------------------------------
class AssignIn(BaseModel):
    recipe_id: str
    model: str = Field(description="recipe model name (slot), e.g. clip")
    sha256: str
    note: str | None = Field(None, max_length=200, description="why (kept in the alias history)")
    dry_run: bool = True
    force: bool = Field(False, description="link despite class warnings (never despite a wrong task)")
    classes: dict[int, str | None] | None = Field(
        None,
        description="Other names for classes of the model (id -> name; null = not used: its detections are "
        "left out). A copy of the model with these names is linked; the weights are the same",
    )
    keep_others: bool = Field(
        False,
        description="Other parts that need a class the model lacks keep the model linked now (own slot)",
    )


class OwnSlotIn(BaseModel):
    file_id: str = Field(description="Part file")
    alias: str = Field(description="The shared model slot it leaves")


class OwnSlotOut(BaseModel):
    file_id: str
    alias: str = Field(description="Its own slot")
    sha256: str


class ModelClassOut(BaseModel):
    id: int
    trained: str = Field(description="The name the model was trained with")
    name: str | None = Field(description="The name it has (null = not used)")


class ClassCompareOut(BaseModel):
    """One class of the model linked now and / or of the new one."""

    name: str
    old_id: int | None = Field(description="Its id in the model linked now (None = not in it)")
    new_id: int | None = Field(description="Its id in the new model (None = not in it)")
    status: Literal["same", "moved", "spelling", "added", "missing"] = Field(
        description="moved = same name, another id; spelling = only capitals / spaces / _ - differ"
    )
    old_name: str | None = Field(None, description="spelling: how the model linked now writes it")
    used: bool = Field(description="A part that uses this model slot asks for the class")


class AssignOut(BaseModel):
    recipe_id: str
    model: str
    alias: str | None
    task_expected: str
    task_found: str | None
    current_sha256: str | None
    new_sha256: str
    classes: list[ClassCheckOut]
    comparison: list[ClassCompareOut] | None = Field(
        None, description="Classes of the old and the new model side by side (None = no old model)"
    )
    model_classes: list[ModelClassOut] = Field([], description="Every class of the new model")
    apart: list[str] = Field(
        [], description="Other part files that need a missing class and can keep the model linked now"
    )
    unseen: dict[str, list[str]] = Field(
        {},
        description="Classes of the model linked now that this one does not find -> the part files where "
        "such a detection is an extra (wrong) clip today",
    )
    asked: list[str] = Field([], description="Class names the parts with this model slot ask for")
    by_name: bool = Field(True, description="Classes are asked for by name: another id order is fine")
    blocking: list[str]
    warnings: list[str]
    ok: bool
    applied: bool = False


class LinkCheckModelIn(BaseModel):
    """Link a checkpoint to the model slot of a check on the clips, with its class mapping."""

    check: str
    sha256: str
    classes: dict[str, Literal["OK", "NG"]] | None = Field(
        None, description="Each class of the model -> OK / NG (None = keep the check's, guess new classes)"
    )
    note: str | None = Field(None, max_length=200, description="why (kept in the alias history)")
    dry_run: bool = True
    force: bool = Field(False, description="link despite class warnings of other steps")


class LinkCheckModelOut(BaseModel):
    check: AssignOut = Field(description="The checks of the link (task, loadable, other steps' classes)")
    model_classes: list[str] = Field(description="Class names of the checkpoint, in class id order")
    classes: dict[str, str] = Field(description="The mapping that is saved: each class -> OK / NG")
    mapping_changes: bool = Field(description="The check's mapping in the part file changes")
    unmapped: list[str] = Field([], description="Classes without OK / NG (linking is refused)")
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
    recheck: int = Field(description="RECHECK verdicts: not NG, counted on their own")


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
    result_hold_s: float | None = Field(
        None, description="Seconds the result stays on screen before the live view (0 = until switched)"
    )
    profile: str | None = Field(
        None, description="Calibration profile whose merged canvas the part is cut from"
    )
    pitch: PitchSpecOut | None = Field(None, description="Pitch table spec, shown before the first result")
    side: Literal["LH", "RH"] | None = None
    size: tuple[int, int] | None = Field(None, description="Part image width, height")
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


# -- inspection layouts (検査ビルダー): several parts with one press --------------------------------------
PositionState = Literal["OK", "NG", "RECHECK", "EMPTY", "OFF"]


class LayoutProblemOut(BaseModel):
    no: int = Field(description="Position number")
    code: Literal["no_part", "invalid", "draft", "gauge", "not_enabled", "camera_set", "outside", "overlap"]
    detail: str | None = None
    level: Literal["error", "warning"]


class LayoutOut(BaseModel):
    layout: InspectionLayout
    problems: list[LayoutProblemOut]
    usable: bool
    selected: bool = Field(description="Selected for inspection now")


class LayoutsOut(BaseModel):
    layouts: list[LayoutOut]
    broken: list[str] = Field(description="Files that cannot be read")


class LayoutPartOut(BaseModel):
    recipe_id: str
    camera_set: str
    corners: list[tuple[float, float]] = Field(
        description="Own crop frame on the canvas before its rotation: TL, TR, BR, BL"
    )
    rotation: float
    size: tuple[int, int] | None = Field(description="Part image width, height")


class LayoutTestIn(BaseModel):
    layout: InspectionLayout
    samples: dict[str, str] = Field({}, description="Camera set -> saved merged canvas; others: live")


class LayoutTestPositionOut(BaseModel):
    no: int
    part: str
    state: Literal["OK", "NG", "RECHECK", "EMPTY"]
    reason: str | None
    message: dict[str, str | None]
    measurements: dict[str, Any]
    duration_ms: float
    image_jpeg_b64: str


class LayoutTestOut(BaseModel):
    status: Literal["OK", "NG", "RECHECK", "EMPTY"]
    positions: list[LayoutTestPositionOut]


class ProductionPositionOut(LayoutPosition):
    no: int
    present: bool | None = Field(description="Part sensor of the PLC; null = no sensor")


class ProductionLayoutPartOut(ProductionPartOut):
    counters: CountersOut
    ppms: str | None = Field(description="With several parts each one has its own PPMS")


class PositionResultOut(BaseModel):
    no: int
    part: str
    state: PositionState = Field(description="EMPTY = no part there; OFF = switched off in the layout")
    by: Literal["sensor", "vision"] | None = Field(description="EMPTY: who said so")
    result: LastResultOut | None


class LayoutResultOut(BaseModel):
    """One press on a layout."""

    press: str
    ts: str
    status: Literal["OK", "NG", "RECHECK", "EMPTY"]
    duration_ms: float
    positions: list[PositionResultOut]


class ProductionLayoutOut(BaseModel):
    id: str
    name: dict[str, str | None]
    columns: int = Field(description="Positions side by side on the 検査 screen")
    result_hold_s: float
    positions: list[ProductionPositionOut]
    parts: list[ProductionLayoutPartOut] = Field(description="Every different part, with its counters")
    last: LayoutResultOut | None


class OpenPromptOut(BaseModel):
    """The 拘束 / 梱包 prompt on the screen; with a layout the next one follows after 確認."""

    result_id: int
    recipe_id: str
    part_number: str
    position: int | None
    prompt: PromptOut


class MySqlStatusOut(BaseModel):
    state: Literal["disabled", "not_configured", "driver_missing", "ok", "offline", "error"]
    last_error: str | None
    pending: int
    oldest: str | None


class PartTimerOut(BaseModel):
    """The running timer of the selected part, at the moment of the answer."""

    seconds: float = Field(description="Time for one part (part file)")
    remaining_s: float = Field(description="Seconds left; negative = over")
    state: Literal["waiting", "running", "paused"] = Field(
        description="waiting = full until the first result after a program start"
    )
    pause: Literal["inspect", "bundle", "pack"] | None = Field(description="Why it is paused")


class PromptDoneIn(BaseModel):
    result_id: int = Field(description="The result whose 拘束 / 梱包 prompt was confirmed")


class ProductionStatusOut(BaseModel):
    state: Literal["no_part", "ready", "busy"]
    selected: str | None = Field(description="Recipe id, or layout:<id>")
    part: ProductionPartOut | None = Field(description="With a layout: its first part")
    layout: ProductionLayoutOut | None = Field(None, description="The selected inspection layout")
    operator: OperatorOut
    counters: CountersOut | None = Field(
        description="Of the inspected part; null for a layout with several parts (layout.parts has them)"
    )
    last: LastResultOut | None
    timer: PartTimerOut | None = Field(None, description="Timer per part; None = off for this part")
    prompt_open: int | None = Field(
        None, description="Result id whose 拘束 / 梱包 prompt waits for a confirmation"
    )
    prompt: OpenPromptOut | None = Field(None, description="That prompt")
    mysql: MySqlStatusOut


class SelectPartIn(BaseModel):
    recipe_id: str | None = Field(
        description="Recipe id (file id or file id/variant), or layout:<id>; null = no part"
    )


class PartPpmsIn(BaseModel):
    part: str = Field(description="Recipe id, one of the selected layout")
    ppms: str | None = None


class OperatorIn(BaseModel):
    inspector_id: str | None = None
    ppms: str | None = None


class CounterActionIn(BaseModel):
    action: Literal["reset", "adjust"]
    ok_delta: int = Field(0, ge=-1000, le=1000)
    ng_delta: int = Field(0, ge=-1000, le=1000)
    note: str | None = Field(None, max_length=200)
    part: str | None = Field(None, description="Needed when the layout inspects several parts")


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
    decided_by: str | None = Field(
        None, description="The verdict rule that decided; null: OK, step error, or stored before 2026-12-15"
    )
    layout: str | None = Field(None, description="Inspection layout (L1 ...); null = inspected alone")
    position: int | None = Field(None, description="Position in the layout (1 = P1)")
    press: str | None = Field(None, description="The same for all parts of one press")


class ResultDetailOut(ResultRowOut):
    trace: list[dict[str, Any]] | None
    image_raw_exists: bool = Field(
        False, description="False when the file was deleted (retention) or never saved"
    )
    image_result_exists: bool = False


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
    trigger_input: int | None = Field(description="None = no input starts an inspection")
    driver: str = Field(description="I/O driver of this station (sio = SiO Ethernet unit, sim = simulated)")
    host: str | None = Field(description="SiO unit address in use (sio only)")
    port: int | None
    station_host: str | None = Field(description="Address in the station file")
    station_port: int | None
    address_local: bool = Field(description="True when this PC sets its own SiO address")
    connected: bool
    last_error: str | None


class MetricsSettingsOut(BaseModel):
    idle_gap_min: float = Field(description="A gap between inspections longer than this = stopped (minutes)")
    station_idle_gap_min: float
    local: bool = Field(description="True when this PC overrides the station file")


class DisplaySettingsOut(BaseModel):
    result_hold_s: float = Field(description="This PC's default: seconds a result stays on the 検査 page")
    station_result_hold_s: float
    result_line_width: float = Field(description="Result image lines and boxes: width factor (1 = original)")
    station_result_line_width: float
    local: bool = Field(description="True when this PC overrides the station file")


class DisplaySettingsIn(BaseModel):
    result_hold_s: float | None = Field(None, ge=0, le=600, description="None = the station file's value")
    result_line_width: float | None = Field(
        None, ge=0.2, le=3.0, description="None = the station file's value"
    )


class ImageUsageOut(BaseModel):
    bytes: int
    files: int
    oldest_day: str | None
    newest_day: str | None


class ImageCleanupOut(BaseModel):
    ts: str
    keep_images_days: int
    deleted_files: int
    freed_bytes: int
    days: list[str] = Field(description="YYYYMMDD folders that were emptied")
    failed: int


class ImageSettingsOut(BaseModel):
    keep_images_days: int = Field(
        description="Images older than this many days are deleted; 0 = keep forever"
    )
    station_keep_images_days: int
    local: bool = Field(description="True when this PC overrides the station file")
    images_dir: str
    usage: ImageUsageOut
    last_cleanup: ImageCleanupOut | None = Field(
        None, description="The last cleanup since the server started"
    )


class SamModelOut(BaseModel):
    id: str
    label: dict[str, str]
    file: str = Field(description="sam2_t.pt …")
    size_mb: float
    sources: list[str] = Field(description="Tried in this order")
    downloaded: bool = Field(description="In this PC's model registry")


class SamSlotOut(BaseModel):
    """A SAM model slot of this PC's parts (one per alias)."""

    alias: str
    slot: str
    recipes: list[str]
    sha256: str | None = Field(None, description="The model linked now; None = no model yet")
    file: str | None = None
    model: str | None = Field(None, description="Catalogue id when it is a model this program downloaded")


class SamJobOut(BaseModel):
    state: Literal["idle", "running", "done", "error", "cancelled"]
    model: str | None = None
    bytes: int = 0
    total: int | None = None
    url: str | None = Field(None, description="The source being downloaded")
    error: str | None = None
    linked: list[str] = Field([], description="Aliases linked to the model")
    started_at: str | None = None
    finished_at: str | None = None


class SamPartStepOut(BaseModel):
    """A sam_refine step of a part: how much larger the detection box is before it goes to SAM."""

    recipe_id: str
    file_id: str
    variant: str | None = Field(None, description="Set when this variant has its own values")
    name: dict[str, str | None]
    step: str
    enabled: bool
    margin_px: int | None
    margin: float | None
    builtin: bool = Field(
        False, description="The part comes with the program (日常点検): a change is saved on this PC only"
    )
    local: bool = Field(False, description="Built-in part: this PC uses its own values, not the program's")
    program_margin_px: int | None = Field(None, description="Built-in part: the program's value")
    program_margin: float | None = Field(None, description="Built-in part: the program's value")


class SamSettingsOut(BaseModel):
    model: str = Field(description="The chosen SAM 2 model (catalogue id)")
    default: str
    auto_download: bool = Field(description="At the start, give SAM slots without a model the chosen model")
    models: list[SamModelOut]
    slots: list[SamSlotOut]
    job: SamJobOut
    parts: list[SamPartStepOut]


class SamSettingsIn(BaseModel):
    model: str | None = Field(None, description="Catalogue id; None = the catalogue's default")
    auto_download: bool = True


class SamApplyIn(BaseModel):
    model: str | None = Field(None, description="None = the chosen model")


class ImageSettingsIn(BaseModel):
    keep_images_days: int | None = Field(None, ge=0, le=3650, description="None = the station file's value")


class MetricsSettingsIn(BaseModel):
    idle_gap_min: float | None = Field(None, ge=1, le=240, description="None = the station file's value")


class RateOut(BaseModel):
    ok: int
    ng: int = Field(description="NG only (RECHECK is counted apart)")
    recheck: int = Field(description="RECHECK verdicts")
    total: int = Field(description="OK + NG + RECHECK")
    yield_pct: float | None
    active_s: float = Field(description="稼働時間: running time derived from the inspection times (s)")
    per_hour: float | None = Field(description="出来高: inspections per hour of 稼働時間 (None below 1 min)")
    last_hour: int = Field(description="Inspections in the 60 minutes before now")
    cycle_s: float | None = Field(
        description="サイクルタイム: 稼働時間 / inspections, s per part (3600 / per_hour; None below 1 min)"
    )
    avg_ai_ms: float | None = Field(
        description="Mean AI time of one inspection (recipe run: models + measuring)"
    )
    first_ts: str | None
    last_ts: str | None


class PartRateOut(RateOut):
    recipe_id: str
    part_number: str
    name: dict[str, str | None]


class HourCountOut(BaseModel):
    hour: int
    ok: int
    ng: int
    recheck: int


class ReasonCountOut(BaseModel):
    code: str
    text: dict[str, str | None]
    count: int


class DailyCheckDoneOut(BaseModel):
    done: bool
    ok: int
    ng: int
    recheck: int
    last_ts: str | None


class ProductionSummaryOut(RateOut):
    """Production metrics of one day (daily-check measurements excluded, reported apart)."""

    day: str
    idle_gap_min: float
    stopped_s: float = Field(
        description="Gaps longer than idle_gap_min (today: also since the last inspection)"
    )
    running: bool = Field(description="Today, and the last inspection is less than idle_gap_min ago")
    since_last_s: float | None
    hours: list[HourCountOut]
    reasons: list[ReasonCountOut]
    parts: list[PartRateOut]
    daily_check: DailyCheckDoneOut
    previous: RateOut | None = Field(None, description="The day before (same rules)")


class IoTimingIn(BaseModel):
    """None = use the station file's value."""

    poll_interval_ms: int | None = Field(None, ge=5, le=1000)
    debounce_ms: int | None = Field(None, ge=0, le=2000)


class IoAddressIn(BaseModel):
    """The SiO unit's address on this PC; None = the station file's value."""

    host: str | None = Field(None, pattern=IO_HOST, description="IPv4 address or host name")
    port: int | None = Field(None, ge=1, le=65535)


class IoTestIn(BaseModel):
    host: str = Field(pattern=IO_HOST)
    port: int = Field(40001, ge=1, le=65535)


class IoTestOut(BaseModel):
    ok: bool
    in_use: bool = Field(description="Address in use: the live connection's state (no second connection)")
    error: str | None
    inputs: list[int] | None = Field(description="Input bits read once (0 / 1), when a new address answered")


class DioSettingsOut(BaseModel):
    """設定 → PLC入力: how this PC talks to the PLC and what every input / output does."""

    io: IoConfig = Field(description="In use (timing included: it is set separately)")
    functions: DioFunctions = Field(description="In use; send them back in `io.functions`")
    local: bool = Field(description="True = set on this PC, False = the station file's")
    station_driver: str
    connected: bool
    last_error: str | None
    unknown_parts: list[str] = Field(description="Parts in the functions that this PC does not have")
    min_press_ms: int = Field(description="Shortest input signal that is recognised (poll + debounce)")


class DioSettingsIn(BaseModel):
    io: IoConfig | None = Field(description="null = back to the station file")


class DioTestIn(BaseModel):
    io: IoConfig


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
    machine_no: int | None = Field(None, description="号機 number of this PC (MySQL machineNo)")
    status: MySqlStatusOut


class MySqlSettingsIn(BaseModel):
    """Only the fields that are sent change. ``password``: new password; '' clears it; omit to keep."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    host: str | None = Field(None, max_length=255)
    port: int | None = Field(None, ge=1, le=65535)
    user: str | None = Field(None, max_length=255)
    password: str | None = Field(None, max_length=255)
    machine_no: int | None = Field(None, ge=0, le=9999, description="号機 number of this PC; null clears it")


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
    missing_added_columns: list[str] = Field(
        [], description="AIKENSA columns (machineNo) the table lacks: aikensa mysql add-columns --apply"
    )


# -- データ収集 (data acquisition) -------------------------------------------------------------------
class AcquisitionOut(BaseModel):
    settings: AcquisitionSettings
    root: str = Field(description="Effective base folder")
    default_root: str = Field(description="Base folder when none is set (data/datasets)")
    target: str = Field(description="Folder the next capture goes to")
    target_images: int = Field(description="Images already in that folder")
    armed: bool = Field(description="The PLC inspect button captures instead of inspecting")
    armed_left_s: float
    count: int = Field(description="Captures since the server started")
    cameras: list[str]
    profiles: list[str] = Field(description="Calibration profiles (for the merged image)")


class AcquisitionCaptureOut(BaseModel):
    folder: str
    files: list[str]
    size: tuple[int, int] = Field(description="Width, height of the (first) image")
    total: int = Field(description="Images in the folder after this capture")
    source: str


class AcquisitionArmIn(BaseModel):
    on: bool


class AcquisitionArmOut(BaseModel):
    armed: bool
    left_s: float


class AcquisitionFileOut(BaseModel):
    name: str
    bytes: int
    time: datetime


class AcquisitionBrowseOut(BaseModel):
    path: str | None = Field(description="The folder listed (full path); None = the list of drives")
    parent: str | None = Field(description="Its parent folder; '' = the drives; None = at the drives")
    dirs: list[str] = Field(description="Sub-folder names (or the drive roots when path is None)")


class AcquisitionFolderOut(BaseModel):
    folder: str
    images: int


# -- commands for agents (MCP server) --------------------------------------------------------------
class AssistantCommandOut(BaseModel):
    name: str
    kind: Literal["R", "T", "O"] = Field(description="R = read, T = test, O = operate")
    confirm: bool = Field(description="A person answers はい / いいえ on the screen first")
    description: str


class AssistantAreaOut(BaseModel):
    id: Area
    on: bool
    commands: list[AssistantCommandOut]


class AssistantSettingsOut(BaseModel):
    enabled: bool = Field(description="The MCP server answers at /mcp, for programs on this PC")
    test: bool
    operate: bool
    confirm_s: float = Field(description="Seconds a question stays open")
    here: bool = Field(description="This screen is on the station PC: it may switch and answer")
    url: str = Field(description="For agents that speak Streamable HTTP")
    connect: str = Field(description="Command for agents that start a program (stdio)")
    areas: list[AssistantAreaOut]


class AssistantSettingsIn(BaseModel):
    enabled: bool
    test: bool = True
    operate: bool = False
    areas_off: list[Area] = []


class AssistantCardOut(BaseModel):
    id: str
    command: str
    agent: str = Field(description="Name the agent gave itself")
    own: bool = Field(description="Asked by the assistant of AIKENSA itself (the chat)")
    text: dict[str, str | None]
    left_s: float
    total_s: float


class AssistantAnswerIn(BaseModel):
    id: str
    yes: bool


class AssistantLogOut(BaseModel):
    ts: str
    agent: str
    command: str
    kind: str
    args: dict[str, str] = {}
    result: str = Field(description="done, or why not: off, busy, declined, expired, bad_value ...")
    message: str | None = None
    old: str | None = None
    new: str | None = None


class AssistantScreenIn(BaseModel):
    path: str = Field(max_length=200)
    query: str = Field("", max_length=500)
    language: Literal["ja", "en", "id"]


# -- the local AI assistant (設定 → アシスタント) -------------------------------------------------------
class LocalAiErrorOut(BaseModel):
    code: str = Field(description="memory, no_gpu, no_runtime, no_model, not_tested, ended, failed")
    message: str


class LocalAiStatusOut(BaseModel):
    enabled: bool
    state: Literal["off", "starting", "ready", "error"]
    error: LocalAiErrorOut | None
    model: str | None
    live_data: bool = Field(description="It can look up today's numbers (the model can use commands)")
    operate: bool = Field(description="It can propose operations (はい / いいえ) on the station PC itself")
    voice: Literal["off", "starting", "ready", "error"] = Field(description="Talking mode")


class LocalAiSettings(BaseModel):
    enabled: bool
    model: str | None
    previous: str | None
    context: Literal["auto"] | int
    think_why: bool
    operate: bool
    voice: bool
    speaker: str | None
    voice_volume: int = Field(description="How loud she speaks, %")
    ears: str | None


class LocalAiRunningOut(BaseModel):
    model: str
    name: str
    context: int
    memory_gb: float | None
    tools: bool


class LocalAiGpuOut(BaseModel):
    name: str | None
    driver: str | None
    total_gb: float | None
    free_gb: float | None
    usable: bool


class LocalAiRuntimeOut(BaseModel):
    version: str
    license: str
    installed: bool
    size: int | None


Fits = Literal["yes", "tight", "no"]


class LocalAiRecommendedOut(BaseModel):
    id: str
    label: dict[str, str]
    note: dict[str, str]
    tested: bool
    license: str
    size: int
    fits: Fits | None
    installed: bool


class LocalAiJobOut(BaseModel):
    state: Literal["idle", "running", "done", "cancelled", "error"]
    kind: Literal["install", "test", "voice", "ears"] | None = None
    label: str | None = None
    step: Literal["download", "check", "test"] | None = None
    bytes: int = 0
    total: int | None = None
    error: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


class LocalAiSpeakerOut(BaseModel):
    id: str
    label: dict[str, str]
    credit: str = Field(description="Has to be shown where this voice is used")


class LocalAiEarsOut(BaseModel):
    id: str
    label: dict[str, str]
    note: dict[str, str]
    gpu_gb: float
    size: int
    installed: bool


class LocalAiVoiceOut(BaseModel):
    installed: bool
    size: int
    on_cpu: bool = Field(description="The card is full: speech is recognised by the processor, slower")
    error: str | None
    speaker: str
    speakers: list[LocalAiSpeakerOut]
    volume_range: tuple[int, int] = Field(
        (VOLUME_MIN, VOLUME_MAX), description="Lowest and highest voice_volume, %"
    )
    ears: str = Field(description="Speech recognition (Whisper model) in use")
    ears_models: list[LocalAiEarsOut]


class HeardOut(BaseModel):
    called: bool = Field(description="Her name was said")
    text: str | None = Field(description="What was said to her; null when it was not for her")
    yes: bool | None = Field(description="A clear はい (true) or いいえ (false)")


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=600)
    language: Literal["ja", "en", "id"] = "ja"


class LocalAiOut(BaseModel):
    voice: LocalAiVoiceOut
    here: bool = Field(description="This screen is on the station PC: it may change the settings")
    status: LocalAiStatusOut
    settings: LocalAiSettings
    running: LocalAiRunningOut | None
    gpu: LocalAiGpuOut
    runtime: LocalAiRuntimeOut
    recommended: list[LocalAiRecommendedOut]
    installed: list[ModelInfo]
    contexts: list[int]
    disk_free: int
    job: LocalAiJobOut


class LocalAiIn(BaseModel):
    enabled: bool
    context: Literal["auto"] | int = "auto"
    think_why: bool = True
    operate: bool = Field(False, description="It may propose operations; nothing happens without a はい")
    voice: bool = Field(False, description="Talking mode (needs the voice pack)")
    speaker: str | None = None
    voice_volume: int = Field(
        100,
        ge=VOLUME_MIN,
        le=VOLUME_MAX,
        description="How loud she speaks, % (100 = about as loud as the OK / NG sounds)",
    )
    ears: str | None = Field(None, description="Whisper model; it has to be installed")


class LocalAiInstallIn(BaseModel):
    """One of: a recommended model, a file of a Hugging Face repository, a file that was sent here."""

    recommended: str | None = None
    repo: str | None = None
    path: str | None = None
    with_pictures: bool = True
    upload: str | None = None
    filename: str | None = Field(None, max_length=200)
    mmproj_upload: str | None = None


class HfModelOut(BaseModel):
    repo: str
    license: str | None
    downloads: int
    login: bool = Field(description="Needs a Hugging Face login: not supported")


class HfFileOut(BaseModel):
    path: str
    size: int
    fits: Fits | None


class HfFilesOut(BaseModel):
    repo: str
    license: str | None
    free_license: bool = Field(description="Commercial use without conditions that concern us")
    login: bool
    files: list[HfFileOut]
    mmproj: HfFileOut | None = Field(description="The picture module that fits")
    split_files: int = Field(description="Models split into several files: not supported")


class LocalAiAskIn(BaseModel):
    conversation: str = Field(pattern=r"^[\w-]{8,64}$")
    question: str = Field(min_length=1, max_length=1000)
    language: Literal["ja", "en", "id"] = "ja"
    page: str | None = Field(None, max_length=40, pattern=r"^[\w-]*$")
    think: bool | None = Field(None, description="True = think first; null = only for a question why")
    spoken: bool = Field(False, description="Asked aloud: the answer is read aloud, so it has to be short")


# -- 画像を書き出す (saved pictures of a part as a .zip) ------------------------------------------
class ImageExportOut(BaseModel):
    recipes: list[str] = Field(description="The part, and its variants when asked")
    inspections: int = Field(description="Inspections with at least one picture in the .zip")
    pictures: int
    bytes: int
    missing: int = Field(description="Pictures that were saved but no longer exist (deleted after N days)")
    by_verdict: dict[str, int] = Field(
        description="Every inspection of the part in the period, also the verdicts not chosen"
    )
    file_name: str
