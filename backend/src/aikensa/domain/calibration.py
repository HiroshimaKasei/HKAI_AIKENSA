"""Calibration configuration (station file) and stored calibration records (data/calibration).

Two different ChArUco boards are involved — do not mix them up:

* **intrinsic board** — small board (legacy: A3, 24x16 squares, DICT_4X4_250) moved around in front of
  each camera to measure its lens (camera matrix + distortion). One result per camera.
* **template board** — large board (legacy: A1, 30x20 squares, DICT_APRILTAG_36H10) lying on the
  inspection jig, seen by *every* camera of a camera set. Its corners have fixed positions on the **canvas**
  (the legacy ``homography_template_border.png``, 6751x3638 px), so each camera gets a homography
  camera-px -> canvas-px and the images of the set merge into one.

``square_length`` / ``marker_length`` define the board *layout* (only their ratio and the grid matter
for detection). ``printed_square_mm`` is the physical size of a printed square, measured with a ruler;
it is only used to report mm/px.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BoardSpec(_Strict):
    dictionary: str = Field(pattern=r"^DICT_[A-Z0-9_]+$", description="cv2.aruco predefined dictionary")
    squares: tuple[int, int] = Field(description="Squares (columns, rows)")
    square_length: float = Field(gt=0, description="Layout unit of a square (legacy: metres)")
    marker_length: float = Field(gt=0, description="Layout unit of a marker; must be < square_length")
    legacy_pattern: bool = Field(
        False,
        description="OpenCV<4.6 layout for boards with an even number of rows. The legacy AIKENSA boards "
        "were generated with OpenCV>=4.7, so False (verified on the legacy template image).",
    )
    printed_square_mm: float | None = Field(None, gt=0, description="Measured size of a printed square")
    min_corners: int = Field(12, ge=6, description="Fewer detected corners = view rejected")

    @model_validator(mode="after")
    def _check(self) -> BoardSpec:
        if self.squares[0] < 3 or self.squares[1] < 3:
            raise ValueError("a ChArUco board needs at least 3x3 squares")
        if self.marker_length >= self.square_length:
            raise ValueError("marker_length must be smaller than square_length")
        return self

    @property
    def corner_count(self) -> int:
        return (self.squares[0] - 1) * (self.squares[1] - 1)

    @property
    def marker_count(self) -> int:
        return self.squares[0] * self.squares[1] // 2


class CanvasSpec(_Strict):
    """Where the template board's corners sit on the merged canvas (pixel-centre coordinates).

    ChArUco corner id ``k`` (row ``k // (cols-1)``, column ``k % (cols-1)``) is at
    ``origin + ((col+1)*square_px, (row+1)*square_px)``. Fit from an image with
    ``aikensa calib fit-canvas``.
    """

    width: int = Field(gt=0)
    height: int = Field(gt=0)
    board_origin_px: tuple[float, float] = Field(description="Outer top-left corner of the board")
    square_px: float = Field(gt=0)


# Legacy values (AIKENSA7GO cameracalibrate.py / arucoBoard_Calibration.ipynb / generateHomography.ipynb).
LEGACY_INTRINSIC_BOARD = BoardSpec(
    dictionary="DICT_4X4_250",
    squares=(24, 16),
    square_length=0.025,
    marker_length=0.020,
    # A3 sheet, 45 mm margins: board fits 207 mm / 16 rows -> 12.9 mm squares. Measure your print.
    printed_square_mm=None,
)
LEGACY_TEMPLATE_BOARD = BoardSpec(
    dictionary="DICT_APRILTAG_36H10",
    squares=(30, 20),
    square_length=0.030,
    marker_length=0.025,
    printed_square_mm=None,  # A1 print of the template is ~841 mm / 30 = 28.0 mm. Measure your print.
    min_corners=20,
)
# Fitted from homography_template_border.png (both legacy repos ship the identical file):
# max residual 0.24 px over all 551 corners, so homographies match the legacy ones.
LEGACY_CANVAS = CanvasSpec(width=6751, height=3638, board_origin_px=(799.3, 101.296), square_px=171.6976)


class IntrinsicsOptions(_Strict):
    min_views: int = Field(8, ge=3, description="Views needed before calibrating")
    fix_k3: bool = Field(True, description="Long lenses: k3 is not observable and overfits (legacy k3=-51)")
    fix_tangential: bool = False
    max_rms_px: float = Field(1.0, gt=0, description="Above this the result is flagged as poor")


class HomographyOptions(_Strict):
    ransac_threshold_px: float = Field(5.0, gt=0, description="Legacy: cv2.RANSAC, 5.0")
    max_rms_px: float = Field(1.5, gt=0, description="Canvas px; above this the result is flagged as poor")


DEFAULT_SET = "default"
MAX_CAMERAS = 8  # of one station (docs/UNIVERSAL_PLAN.md)


class CameraSet(_Strict):
    """カメラ構成: cameras merged into one picture, with their own canvas and their own homography per camera
    (stored as the calibration profile of the same name). A camera may be in several sets; its lens
    calibration is shared. docs/UNIVERSAL_PLAN.md §3."""

    name: str = Field(
        pattern=r"^[A-Za-z0-9_-]{1,32}$", description="Profile name; a part names it (calibration_profile)"
    )
    label: str | None = Field(None, max_length=40, description="Shown on the screens (default: the name)")
    cameras: list[str] = Field(
        min_length=1, max_length=MAX_CAMERAS, description="Drawn in this order (later over earlier)"
    )
    canvas: CanvasSpec | None = Field(None, description="Own canvas (None = calibration.canvas)")

    @field_validator("name")
    @classmethod
    def _free_name(cls, v: str) -> str:
        if v == "high":  # part files from before 2026-12-14 name it and are read as 'default'
            raise ValueError("the name 'high' is reserved (old part files), choose another one")
        return v

    @field_validator("cameras")
    @classmethod
    def _once(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("a camera is in the set twice")
        return v


class CalibrationConfig(_Strict):
    intrinsic_board: BoardSpec = LEGACY_INTRINSIC_BOARD
    template_board: BoardSpec = LEGACY_TEMPLATE_BOARD
    canvas: CanvasSpec = LEGACY_CANVAS
    intrinsics: IntrinsicsOptions = IntrinsicsOptions()
    homography: HomographyOptions = HomographyOptions()
    merge_cameras: list[str] | None = Field(
        None,
        description="Cameras on the canvas, drawn in this order (later overwrites the overlap). "
        "None = all cameras in station order (legacy: cam1 then cam2).",
    )
    profiles: list[str] = Field(
        default_factory=lambda: ["default"],
        description="Homography profiles, e.g. 'default' and 'high' (legacy: second mounting height)",
    )
    camera_sets: list[CameraSet] = Field(
        [],
        max_length=16,
        description="カメラ構成: named camera groups, each with its own canvas and homographies. "
        "'default' always exists (merge_cameras) unless it is listed here with its own cameras.",
    )
    preview_scale: float = Field(0.2, gt=0, le=1, description="Canvas scale of the live merged preview")
    reference_views: dict[str, list[tuple[float, float]]] = Field(
        {},
        description="Placement guide: where each camera's frame should land on the canvas (4 canvas points "
        "for the frame corners top-left, top-right, bottom-right, bottom-left), e.g. taken from the legacy "
        "homographies. Empty = an even split of the board between the merge cameras.",
    )

    @field_validator("reference_views")
    @classmethod
    def _four_points(cls, v: dict[str, list[tuple[float, float]]]) -> dict[str, list[tuple[float, float]]]:
        bad = [k for k, pts in v.items() if len(pts) != 4]
        if bad:
            raise ValueError(f"reference_views needs 4 points per camera: {', '.join(bad)}")
        return v

    @field_validator("camera_sets")
    @classmethod
    def _unique_sets(cls, v: list[CameraSet]) -> list[CameraSet]:
        names = [s.name.lower() for s in v]  # file names: Windows does not tell upper from lower case
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            raise ValueError(f"two camera sets have the same name: {dupes}")
        return v

    def camera_set(self, name: str) -> CameraSet | None:
        return next((s for s in self.camera_sets if s.name == name), None)

    @property
    def profile_names(self) -> list[str]:
        """Every homography profile: the listed ones, then the camera sets'."""
        return [*self.profiles, *(s.name for s in self.camera_sets if s.name not in self.profiles)]

    def canvas_of(self, name: str) -> CanvasSpec:
        """The canvas a profile / camera set is merged on."""
        s = self.camera_set(name)
        return s.canvas if s is not None and s.canvas is not None else self.canvas


# --------------------------------------------------------------------------------------------
# Stored records (data/calibration/...). Mutable plain models, written as YAML.
# --------------------------------------------------------------------------------------------
class _Record(BaseModel):
    model_config = ConfigDict(extra="ignore")


Source = Literal["calibrated", "legacy-import"]


class IntrinsicsRecord(_Record):
    id: str = Field(description="Unique id (timestamp); homographies refer to it")
    camera_id: str
    created_at: datetime
    source: Source = "calibrated"
    image_size: tuple[int, int] = Field(description="(width, height) of the frames it applies to")
    rotate_180: bool = False
    views_rotate_180: bool | None = Field(
        None,
        description="Orientation of the saved views when it differs from rotate_180 (a record "
        "converted after the camera image was turned 180 deg); None = same as rotate_180",
    )
    converted_from: str | None = Field(None, description="Record id this one was converted from (rotation)")
    camera_key: str | None = Field(None, description="Physical camera it belongs to, e.g. ic4:20520323")
    camera_matrix: list[list[float]]
    dist_coeffs: list[float]
    rms_px: float | None = None
    per_view_rms_px: list[float] = []
    std_fx_fy_cx_cy: list[float] | None = None
    n_views: int = 0
    flags: dict[str, bool] = {}
    board: BoardSpec | None = None
    views_dir: str | None = Field(None, description="Folder with the captured views (data-relative)")
    note: str | None = None


class HomographyCamera(_Record):
    camera_id: str
    created_at: datetime
    source: Source = "calibrated"
    camera_key: str | None = Field(None, description="Physical camera it was computed for, e.g. ic4:20520323")
    rotate_180: bool | None = Field(None, description="Camera image turned 180 deg (None = older record)")
    image_size: tuple[int, int]
    homography: list[list[float]] = Field(description="Undistorted camera px -> canvas px")
    intrinsics_id: str | None = Field(None, description="Intrinsics used to undistort (None = raw px)")
    # Raw detections, so the homography can be recomputed when the intrinsics change.
    image_points: list[tuple[float, float]] | None = None
    corner_ids: list[int] | None = None
    n_corners: int = 0
    n_inliers: int = 0
    rms_px: float | None = None
    max_px: float | None = None
    frame_file: str | None = Field(None, description="Frame used (data-relative)")


class HomographyProfile(_Record):
    name: str
    canvas: CanvasSpec
    template_board: BoardSpec | None = None
    updated_at: datetime
    cameras: dict[str, HomographyCamera] = {}
    adjust: dict[str, MergeAdjust] = Field(
        {},
        description="Manual per-camera correction on top of the calibrated homography (camera moved)",
    )


# --------------------------------------------------------------------------------------------
# Manual merge adjustment
# --------------------------------------------------------------------------------------------
class MergeAdjust(BaseModel):
    """Small manual correction of one camera's mapping onto the canvas, in full-canvas px.

    Applied after the calibrated homography: the warped image is rotated and scaled about the centre of
    the camera's footprint (its image centre mapped to the canvas), then shifted by (dx, dy).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    dx: float = Field(0.0, ge=-500, le=500, description="Shift right (canvas px)")
    dy: float = Field(0.0, ge=-500, le=500, description="Shift down (canvas px)")
    scale: float = Field(1.0, ge=0.8, le=1.25, description=">1 = larger (part closer to the camera)")
    rotate_deg: float = Field(0.0, ge=-5, le=5, description="Clockwise on screen")

    @property
    def is_identity(self) -> bool:
        return self.dx == 0 and self.dy == 0 and self.scale == 1 and self.rotate_deg == 0

    def matrix(self, pivot: tuple[float, float]) -> list[list[float]]:
        """3x3 canvas -> canvas: T(pivot + d) . R . S . T(-pivot)."""
        import math

        a = math.radians(self.rotate_deg)
        c, s = math.cos(a) * self.scale, math.sin(a) * self.scale
        px, py = pivot
        return [
            [c, -s, px + self.dx - c * px + s * py],
            [s, c, py + self.dy - s * px - c * py],
            [0.0, 0.0, 1.0],
        ]


class PartAdjust(_Record):
    """Per-part correction on top of the profile (the part sits a little closer to / further from the
    cameras). Machine-specific: it lives in the station's calibration folder, not in the part file."""

    recipe_id: str
    profile: str
    cameras: dict[str, MergeAdjust] = {}
    updated_at: datetime
    note: str | None = None


HomographyProfile.model_rebuild()
