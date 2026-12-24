"""Calibration service: intrinsic-view sessions, lens solving, homography profiles, canvas merging.

Safeguards (the legacy app had none of these):

* A lens calibration is only used for frames of the size and orientation it was made with.
* Homographies remember the raw template corners they were computed from and the lens id; when the
  lens is recalibrated (or the canvas spec changes) they are recomputed from those points instead of
  silently becoming wrong.
* A homography whose lens / canvas no longer matches and cannot be recomputed is reported as stale
  and left out of the merge.
* Every camera set has its own template board and canvas. Corners of one board are never read with the
  numbering of another.
* ``crop_problem`` tells when a part's crop reaches where only a camera that is gone or not calibrated could
  see: it is not inspected then (:mod:`aikensa.runtime.production`).
* Every replaced file is archived in ``data/calibration/history``.
"""

from __future__ import annotations

import itertools
import json
import logging
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import cv2
import numpy as np

from aikensa.calibration.board_options import load_board_options, option_of
from aikensa.calibration.store import CalibrationStore, check_name, new_id
from aikensa.core.events import EventBus
from aikensa.core.paths import AppPaths
from aikensa.domain.calibration import (
    DEFAULT_SET,
    BoardOption,
    BoardSpec,
    CanvasSpec,
    HomographyCamera,
    HomographyProfile,
    IntrinsicsRecord,
    MergeAdjust,
    PartAdjust,
)
from aikensa.domain.station import StationConfig, camera_key
from aikensa.imageio import imread, imwrite
from aikensa.vision import boards, homography, intrinsics
from aikensa.vision.boards import BoardDetection, BoardError
from aikensa.vision.intrinsics import Lens
from aikensa.vision.merge import CameraWarp, CanvasMerger, MergeError, footprint, row_coverage

log = logging.getLogger(__name__)

_SAMPLE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.png")

BoardKind = Literal["intrinsic", "template"]
FrameGetter = Callable[[str, bool], np.ndarray | None]  # (camera_id, fresh) -> BGR frame
# (camera_ids, fresh) -> BGR frame of every camera, all from the same moment
FramesGetter = Callable[[Sequence[str], bool], Mapping[str, np.ndarray | None]]


class CalibrationError(RuntimeError):
    """User-facing calibration problem (bad view, missing frame, ...)."""


@dataclass(frozen=True)
class AdjustDraft:
    """An unsaved adjustment shown in the preview while the engineer nudges a camera."""

    target: Literal["profile", "part"]
    camera: str
    adjust: MergeAdjust


def footprint_center(h: np.ndarray, image_size: tuple[int, int]) -> tuple[float, float]:
    """Canvas position of the camera's image centre (pivot for scale / rotation adjustments)."""
    w, hh = image_size
    p = h @ np.array([(w - 1) / 2, (hh - 1) / 2, 1.0])
    return float(p[0] / p[2]), float(p[1] / p[2])


def adjusted_homography(
    h: np.ndarray, image_size: tuple[int, int], *layers: MergeAdjust | None
) -> np.ndarray:
    """Calibrated homography with manual adjustments applied in order (profile, then part)."""
    pivot = footprint_center(h, image_size)
    out = h
    for adj in layers:
        if adj is not None and not adj.is_identity:
            out = np.asarray(adj.matrix(pivot), np.float64) @ out
    return out


@dataclass(frozen=True)
class CropProblem:
    """Why a crop cannot be inspected with the cameras of its set."""

    # camera_set: this PC has no such set; no_calibration: none of its cameras has a homography;
    # camera_gone / not_calibrated: part of the crop could only be seen by ``cameras``
    code: Literal["camera_set", "no_calibration", "camera_gone", "not_calibrated"]
    cameras: tuple[str, ...] = ()

    def __str__(self) -> str:
        who = ", ".join(self.cameras)
        return {
            "camera_set": "its camera set is not on this PC",
            "no_calibration": "no camera of its camera set has a homography",
            "camera_gone": f"it needs {who}, no longer in its camera set",
            "not_calibrated": f"it needs {who}, not calibrated (homography) yet",
        }[self.code]


@dataclass
class _ViewSession:
    id: str
    views: list[BoardDetection] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    result: intrinsics.IntrinsicsResult | None = None


def _corners_of(e: HomographyCamera) -> list[tuple[float, float]]:
    """The corners of what a camera sees of the canvas."""
    size = (int(e.image_size[0]), int(e.image_size[1]))
    pts = footprint(np.asarray(e.homography, np.float64), size, None, n=1)
    return [(round(float(x), 1), round(float(y), 1)) for x, y in pts]


class CalibrationService:
    def __init__(
        self,
        station: StationConfig,
        paths: AppPaths,
        get_frame: FrameGetter,
        bus: EventBus | None = None,
        get_frames: FramesGetter | None = None,
    ) -> None:
        self.station = station
        self.cfg = station.calibration
        self.paths = paths
        self.store = CalibrationStore.for_station(paths.calibration_dir, station.id)
        self._get_frame = get_frame
        self._get_frames = get_frames or (lambda cams, fresh: {cam: get_frame(cam, fresh) for cam in cams})
        self.bus = bus
        self._lock = threading.RLock()
        self._sample_lock = threading.Lock()
        self._sample_cache: tuple[tuple[str, int], np.ndarray] | None = None  # last saved canvas read
        self._sessions: dict[str, _ViewSession] = {}
        self._mergers: dict[tuple[Any, ...], CanvasMerger] = {}
        self._options: list[BoardOption] | None = None
        self._crops: dict[tuple[Any, ...], CropProblem | None] = {}  # crop_problem, by files and crop
        try:  # a rotation changed while the program was not running (e.g. in the station file)
            self._convert_rotation(station)
        except Exception:  # never stop the station for this; the records stay reported out of date
            log.exception("could not convert the calibration for a camera rotation")

    # -- helpers ---------------------------------------------------------------------------------
    def board(self, kind: BoardKind, profile: str = DEFAULT_SET) -> BoardSpec:
        """``profile``: the camera set whose template board is meant."""
        return self.cfg.intrinsic_board if kind == "intrinsic" else self.cfg.board_of(profile)

    def _check_camera(self, camera_id: str) -> None:
        if camera_id not in {c.id for c in self.station.cameras}:
            raise KeyError(f"unknown camera '{camera_id}'")

    def _check_profile(self, name: str) -> str:
        check_name(name, "profile name")
        if name not in self.cfg.profile_names:
            raise KeyError(f"unknown camera set '{name}' (this station has: {self.cfg.profile_names})")
        return name

    def frame(self, camera_id: str, fresh: bool = True) -> np.ndarray:
        self._check_camera(camera_id)
        img = self._get_frame(camera_id, fresh)
        if img is None:
            raise CalibrationError(f"camera '{camera_id}' has no frame")
        return img

    def _publish(self, type_: str, **data: Any) -> None:
        if self.bus:
            self.bus.publish(type_, **data)

    def _invalidate(self) -> None:
        self._mergers.clear()
        self._crops.clear()

    def mm_per_canvas_px(self, profile: str = DEFAULT_SET) -> float | None:
        mm = self.cfg.board_of(profile).printed_square_mm
        return None if mm is None else mm / self.cfg.canvas_of(profile).square_px

    # -- lens ------------------------------------------------------------------------------------
    def intrinsics_problem(self, rec: IntrinsicsRecord) -> str | None:
        cam = self.station.camera(rec.camera_id)
        if rec.camera_key is not None and rec.camera_key != camera_key(cam):
            return f"made for camera {rec.camera_key}, station now has {camera_key(cam)}"
        if rec.rotate_180 != cam.rotate_180:
            return "camera rotation changed since calibration"
        size = getattr(cam, "resolution", None)
        if size is not None and tuple(size) != tuple(rec.image_size):
            return f"calibrated for {rec.image_size[0]}x{rec.image_size[1]}, camera is {size[0]}x{size[1]}"
        return None

    def lens(self, camera_id: str) -> tuple[Lens | None, IntrinsicsRecord | None]:
        """The usable lens of a camera (None when not calibrated or invalid) and its record."""
        rec = self.store.load_intrinsics(camera_id)
        if rec is None or self.intrinsics_problem(rec) is not None:
            return None, rec
        return Lens(
            np.asarray(rec.camera_matrix, np.float64),
            np.asarray(rec.dist_coeffs, np.float64),
            (int(rec.image_size[0]), int(rec.image_size[1])),
        ), rec

    # -- quality of the saved lens calibration ----------------------------------------------------
    def lens_quality(self, camera_id: str) -> dict[str, Any]:
        """Where the saved lens calibration of a camera is backed by board corners and how well it fits
        there (calibration page). The corners are detected once from the saved views and cached in the
        views folder (``corners.json``)."""
        self._check_camera(camera_id)
        rec = self.store.load_intrinsics(camera_id)
        if rec is None:
            raise CalibrationError(f"{camera_id} has no lens calibration")
        out: dict[str, Any] = {
            "camera_id": camera_id,
            "record_id": rec.id,
            "image_size": rec.image_size,
            "problem": self.intrinsics_problem(rec),
            "rms_px": rec.rms_px,
            "max_rms_px": self.cfg.intrinsics.max_rms_px,
            "camera_matrix": rec.camera_matrix,
            "dist_coeffs": rec.dist_coeffs,
            "std_fx_fy_cx_cy": rec.std_fx_fy_cx_cy,
            "views_dir": rec.views_dir,
            "views_rotated": self.views_rotated(rec),
            "converted_from": rec.converted_from,
            "files": [],
            "quality": None,
            "error": None,
        }
        lens = Lens(
            np.asarray(rec.camera_matrix, np.float64),
            np.asarray(rec.dist_coeffs, np.float64),
            (int(rec.image_size[0]), int(rec.image_size[1])),
        )
        spec = rec.board or self.cfg.intrinsic_board
        try:
            files, views = self._saved_views(rec.views_dir, spec)
        except CalibrationError as exc:
            out["error"] = str(exc)
            files, views = [], []
        out["files"] = files
        if views and out["views_rotated"]:  # views saved before the image was turned: turn their corners
            size = (int(rec.image_size[0]), int(rec.image_size[1]))
            views = [
                BoardDetection(
                    intrinsics.rotate_points_180(v.corners, size).astype(np.float32).reshape(v.corners.shape),
                    v.ids,
                    v.marker_count,
                    v.image_size,
                )
                for v in views
            ]
        if views:
            q = intrinsics.lens_quality(views, spec, lens, poor_px=self.cfg.intrinsics.max_rms_px)
            out["quality"] = {
                "grid": q.grid,
                "views": q.views,
                "corners": q.corners,
                "error_px": q.error_px,
                "level": q.level,
                "points": q.points,
                "view_rms_px": q.view_rms_px,
                "covered": q.covered,
                "edge_shift_px": q.edge_shift_px,
                "corner_shift_px": q.corner_shift_px,
                "good_views": intrinsics.GOOD_VIEWS,
            }
        return out

    @staticmethod
    def views_rotated(rec: IntrinsicsRecord) -> bool:
        """The saved views of a lens record were taken with the image the other way round (converted)."""
        return rec.views_rotate_180 is not None and rec.views_rotate_180 != rec.rotate_180

    def _saved_views(self, views_dir: str | None, spec: BoardSpec) -> tuple[list[str], list[BoardDetection]]:
        if not views_dir:
            raise CalibrationError("no views were kept with this calibration (imported or older record)")
        folder = self.store.data_dir / views_dir
        files = sorted(folder.glob("view_*.png")) if folder.is_dir() else []
        if not files:
            raise CalibrationError(f"the saved views are missing ({views_dir})")
        cache = folder / "corners.json"
        key = spec.model_dump(mode="json")
        names = [f.name for f in files]
        if cache.is_file():
            try:
                data = json.loads(cache.read_text(encoding="utf-8"))
                if data.get("board") == key and [v["file"] for v in data["views"]] == names:
                    return names, [
                        BoardDetection(
                            np.asarray(v["corners"], np.float32).reshape(-1, 2),
                            np.asarray(v["ids"], np.int32),
                            int(v["markers"]),
                            (int(v["size"][0]), int(v["size"][1])),
                        )
                        for v in data["views"]
                    ]
            except (OSError, ValueError, KeyError, TypeError):
                log.warning("ignoring unreadable %s", cache)
        views: list[BoardDetection] = []
        for f in files:
            img = imread(f)
            if img is None:
                raise CalibrationError(f"cannot read {f.name}")
            views.append(boards.detect(img, spec))
        data = {
            "board": key,
            "views": [
                {
                    "file": n,
                    "corners": v.corners.reshape(-1, 2).tolist(),  # exact float32 values
                    "ids": v.ids.tolist(),
                    "markers": v.marker_count,
                    "size": list(v.image_size),
                }
                for n, v in zip(names, views, strict=True)
            ],
        }
        try:
            cache.write_text(json.dumps(data), encoding="utf-8")
        except OSError as exc:
            log.warning("cannot write %s: %s", cache, exc)
        return names, views

    # -- detection -------------------------------------------------------------------------------
    def detect(
        self, camera_id: str, kind: BoardKind, profile: str = DEFAULT_SET
    ) -> tuple[BoardDetection, np.ndarray]:
        if kind == "template":
            self._check_profile(profile)
        img = self.frame(camera_id, fresh=True)
        return boards.detect(img, self.board(kind, profile)), img

    def _board_options(self) -> list[BoardOption]:
        """The catalogue, read once (it comes with the program)."""
        if self._options is None:
            try:
                self._options = load_board_options(self.paths)
            except (ValueError, OSError):
                log.exception("calibration_boards.yaml cannot be read")
                self._options = []
        return self._options

    def _printed(self, profile: str) -> tuple[BoardOption | None, int]:
        """(the set's board in the catalogue, how many of its columns are printed for the set's cameras)."""
        board = self.cfg.board_of(profile)
        o = option_of(self._board_options(), board, self.cfg.canvas_of(profile))
        n = len(self.station.set_camera_ids(profile))
        return o, o.columns_for(n) if o is not None else board.squares[0]

    def _other_board(self, img: np.ndarray, profile: str) -> str:
        """Which known board lies under the camera instead of the set's (" - ..." to add to a message, or "").
        Only looked for when the calibration failed: it detects every board of the catalogue."""
        mine = self.cfg.board_of(profile)
        for o in self._board_options():
            if o.board.same_layout(mine):
                continue
            det = boards.detect(img, o.board)
            try:
                homography.estimate(det.corners, det.ids, o.canvas, o.board, det.image_size)
            except BoardError:
                continue
            cols, rows = o.board.squares
            return (
                f" - this looks like another board: {o.label.ja} / {o.label.get('en')} ({cols}x{rows}), "
                f"the camera set uses {mine.squares[0]}x{mine.squares[1]}"
            )
        return ""

    # -- intrinsic views session -----------------------------------------------------------------
    def _session(self, camera_id: str) -> _ViewSession:
        self._check_camera(camera_id)
        s = self._sessions.get(camera_id)
        if s is None:
            s = self._sessions[camera_id] = _ViewSession(id=new_id())
        return s

    def views_status(self, camera_id: str) -> dict[str, Any]:
        with self._lock:
            s = self._session(camera_id)
            size = s.views[0].image_size if s.views else None
            return {
                "camera_id": camera_id,
                "session": s.id,
                "count": len(s.views),
                "min_views": self.cfg.intrinsics.min_views,
                "corners": [v.count for v in s.views],
                "image_size": size,
                "coverage": intrinsics.coverage_grid(s.views, size) if size else [],
            }

    def add_view(self, camera_id: str) -> dict[str, Any]:
        spec = self.cfg.intrinsic_board
        det, img = self.detect(camera_id, "intrinsic")
        with self._lock:
            s = self._session(camera_id)
            reason = intrinsics.check_view(det, spec)
            if reason is None and s.views and s.views[0].image_size != det.image_size:
                reason = "frame size changed during the session - clear the views"
            if reason is None and s.views and not intrinsics.view_moved(s.views[-1], det):
                reason = "board has not moved since the last view"
            if reason is None:
                folder = self.store.views_dir(camera_id, s.id)
                path = folder / f"view_{len(s.views) + 1:03d}.png"
                imwrite(path, img)
                s.views.append(det)
                s.files.append(self.store.relative(path))
                s.result = None
            status = self.views_status(camera_id)
        self._publish("calibration.view", camera_id=camera_id, accepted=reason is None, count=status["count"])
        return {**status, "accepted": reason is None, "reason": reason, "detected": det.count}

    def remove_view(self, camera_id: str, index: int) -> dict[str, Any]:
        with self._lock:
            s = self._session(camera_id)
            if not 0 <= index < len(s.views):
                raise CalibrationError(f"no view {index}")
            del s.views[index]
            del s.files[index]
            s.result = None
            return self.views_status(camera_id)

    def clear_views(self, camera_id: str) -> dict[str, Any]:
        with self._lock:
            self._check_camera(camera_id)
            self._sessions.pop(camera_id, None)
            return self.views_status(camera_id)

    def solve_intrinsics(self, camera_id: str, save: bool = False) -> dict[str, Any]:
        opts = self.cfg.intrinsics
        with self._lock:
            s = self._session(camera_id)
            views = list(s.views)
            session_id = s.id
        if len(views) < opts.min_views:
            raise CalibrationError(f"{len(views)} views captured, need at least {opts.min_views}")
        try:
            res = intrinsics.calibrate(
                views, self.cfg.intrinsic_board, fix_k3=opts.fix_k3, fix_tangential=opts.fix_tangential
            )
        except BoardError as exc:
            raise CalibrationError(str(exc)) from exc
        cam = self.station.camera(camera_id)
        now = datetime.now()
        rec = IntrinsicsRecord(
            id=new_id(now),
            camera_id=camera_id,
            created_at=now,
            image_size=res.lens.image_size,
            rotate_180=cam.rotate_180,
            camera_key=camera_key(cam),
            camera_matrix=res.lens.camera_matrix.tolist(),
            dist_coeffs=res.lens.dist_coeffs.tolist(),
            rms_px=res.rms_px,
            per_view_rms_px=res.per_view_rms_px,
            std_fx_fy_cx_cy=res.std_fx_fy_cx_cy,
            n_views=res.n_views,
            flags=res.flags,
            board=self.cfg.intrinsic_board,
            views_dir=self.store.relative(self.store.views_dir(camera_id, session_id)),
        )
        recomputed: list[str] = []
        if save:
            with self._lock:
                self.store.save_intrinsics(rec)
                recomputed = self._refresh_profiles(camera_id)
                self._invalidate()
            log.info("intrinsics saved for %s: rms=%.3f px, %d views", camera_id, res.rms_px, res.n_views)
            self._publish("calibration.saved", kind="intrinsics", camera_id=camera_id)
        return {
            "saved": save,
            "poor": res.rms_px > opts.max_rms_px,
            "recomputed_profiles": recomputed,
            "record": rec.model_dump(mode="json"),
        }

    # -- homography ------------------------------------------------------------------------------
    def _estimate(
        self,
        canvas: CanvasSpec,
        board: BoardSpec,
        camera_id: str,
        pts: np.ndarray,
        ids: np.ndarray,
        size: tuple[int, int],
    ) -> tuple[homography.HomographyResult, IntrinsicsRecord | None]:
        lens, rec = self.lens(camera_id)
        if lens is not None and lens.image_size != size:
            raise CalibrationError(
                f"{camera_id}: frame {size[0]}x{size[1]} but the lens was calibrated at "
                f"{lens.image_size[0]}x{lens.image_size[1]}"
            )
        try:
            res = homography.estimate(
                pts,
                ids,
                canvas,
                board,
                size,
                lens,
                self.cfg.homography.ransac_threshold_px,
            )
        except BoardError as exc:
            raise CalibrationError(str(exc)) from exc
        return res, (rec if lens is not None else None)

    def estimate_homography(self, profile: str, camera_id: str, save: bool = False) -> dict[str, Any]:
        self._check_profile(profile)
        self._check_camera(camera_id)
        if camera_id not in self.station.set_camera_ids(profile):
            raise CalibrationError(f"camera '{camera_id}' is not in the camera set '{profile}'")
        canvas, board = self.cfg.canvas_of(profile), self.cfg.board_of(profile)
        det, img = self.detect(camera_id, "template", profile)
        try:
            res, lens_rec = self._estimate(canvas, board, camera_id, det.corners, det.ids, det.image_size)
        except CalibrationError as exc:
            if hint := self._other_board(img, profile):
                raise CalibrationError(f"{exc}{hint}") from exc
            raise
        now = datetime.now()
        entry = HomographyCamera(
            rotate_180=self.station.camera(camera_id).rotate_180,
            camera_id=camera_id,
            created_at=now,
            camera_key=camera_key(self.station.camera(camera_id)),
            image_size=det.image_size,
            homography=res.matrix.tolist(),
            intrinsics_id=lens_rec.id if lens_rec else None,
            image_points=[(float(x), float(y)) for x, y in det.corners],
            corner_ids=[int(i) for i in det.ids],
            n_corners=res.n_corners,
            n_inliers=res.n_inliers,
            rms_px=res.rms_px,
            max_px=res.max_px,
        )
        if save:
            path = self.store.frames_dir / f"{profile}-{camera_id}-{new_id(now)}.png"
            imwrite(path, img)
            entry.frame_file = self.store.relative(path)
            with self._lock:
                prof = self.store.load_profile(profile) or HomographyProfile(
                    name=profile,
                    canvas=canvas,
                    template_board=board,
                    updated_at=now,
                )
                # another board: what the cameras saw of the one before says nothing about this one. A camera
                # taken out of the set: it saw the board where it lay before, not where it lies now.
                members = set(self.station.set_camera_ids(profile))
                same = prof.canvas.same_place(canvas) and (
                    prof.template_board is None or prof.template_board.same_layout(board)
                )
                if not prof.canvas.same_place(canvas):
                    prof.taken_out = {}
                for c in [c for c in prof.cameras if not same or c not in members]:
                    e = prof.cameras.pop(c)
                    if c not in members and prof.canvas.same_place(canvas):
                        prof.taken_out[c] = _corners_of(e)
                    log.info("homography %s/%s dropped (kept in the history)", profile, c)
                prof.cameras[camera_id] = entry
                prof.taken_out.pop(camera_id, None)
                if prof.adjust.pop(camera_id, None) is not None:
                    log.info("manual adjustment of %s/%s reset by the new homography", profile, camera_id)
                prof.canvas, prof.template_board, prof.updated_at = canvas, board, now
                self.store.save_profile(prof)
                self._invalidate()
            log.info("homography saved: profile=%s %s rms=%.3f px", profile, camera_id, res.rms_px)
            self._publish("calibration.saved", kind="homography", profile=profile, camera_id=camera_id)
        return {
            "saved": save,
            "poor": res.rms_px > self.cfg.homography.max_rms_px,
            "undistorted": lens_rec is not None,
            "footprint": [(float(x), float(y)) for x, y in res.footprint],
            "record": entry.model_dump(mode="json", exclude={"image_points", "corner_ids"}),
        }

    def homography_problem(self, entry: HomographyCamera, prof: HomographyProfile) -> str | None:
        if entry.camera_id not in {c.id for c in self.station.cameras}:
            return "camera no longer in the station config"
        key = camera_key(self.station.camera(entry.camera_id))
        if entry.camera_key is not None and entry.camera_key != key:
            return f"made for camera {entry.camera_key}, station now has {key}"
        canvas, board = self._place_of(prof)
        if not prof.canvas.same_place(canvas):
            return "canvas spec changed"
        if prof.template_board is not None and not prof.template_board.same_layout(board):
            return "template board changed"
        if (
            entry.rotate_180 is not None
            and entry.rotate_180 != self.station.camera(entry.camera_id).rotate_180
        ):
            return "camera rotation changed since calibration"
        lens, rec = self.lens(entry.camera_id)
        current = rec.id if (rec is not None and lens is not None) else None
        if entry.intrinsics_id != current:
            return "lens calibration changed"
        return None

    def _place_of(self, prof: HomographyProfile) -> tuple[CanvasSpec, BoardSpec]:
        """Canvas and board of a stored profile: the camera set's. A set that is not on this PC now keeps its
        own ones, so it is still right when it comes back."""
        if prof.name in self.cfg.profile_names:
            return self.cfg.canvas_of(prof.name), self.cfg.board_of(prof.name)
        return prof.canvas, prof.template_board or self.cfg.template_board

    def _refresh_profiles(self, camera_id: str | None = None) -> list[str]:
        """Recompute stale homographies from their stored raw points. Returns updated profile names. With
        another template board nothing is recomputed: the stored corner numbers belong to the old one."""
        updated = []
        for name in self.store.list_profiles():
            prof = self.store.load_profile(name)
            if prof is None:
                continue
            canvas, board = self._place_of(prof)
            if not (prof.template_board or self.cfg.template_board).same_layout(board):
                continue
            changed = False
            for cam, entry in list(prof.cameras.items()):
                if camera_id is not None and cam != camera_id:
                    continue
                if self.homography_problem(entry, prof) is None or entry.image_points is None:
                    continue
                if entry.corner_ids is None or cam not in {c.id for c in self.station.cameras}:
                    continue
                try:
                    res, lens_rec = self._estimate(
                        canvas,
                        board,
                        cam,
                        np.asarray(entry.image_points),
                        np.asarray(entry.corner_ids),
                        (int(entry.image_size[0]), int(entry.image_size[1])),
                    )
                except CalibrationError as exc:
                    log.warning("profile %s/%s could not be recomputed: %s", name, cam, exc)
                    continue
                entry.homography = res.matrix.tolist()
                entry.intrinsics_id = lens_rec.id if lens_rec else None
                entry.n_inliers, entry.rms_px, entry.max_px = res.n_inliers, res.rms_px, res.max_px
                changed = True
            if changed:
                prof.canvas, prof.template_board, prof.updated_at = canvas, board, datetime.now()
                self.store.save_profile(prof)
                updated.append(name)
                log.info("homography profile %s recomputed after a calibration change", name)
        return updated

    def refresh(self) -> list[str]:
        """Recompute every stale homography that can be recomputed (e.g. after a canvas change)."""
        with self._lock:
            names = self._refresh_profiles()
            self._invalidate()
            return names

    # -- merging ---------------------------------------------------------------------------------
    MERGER_CACHE = 16  # whole canvases (large maps)
    PLANE_CACHE = 48  # live views: one per part image, per window and per position of an inspection layout

    @staticmethod
    def _adjust_key(adj: dict[str, MergeAdjust]) -> tuple[Any, ...]:
        return tuple(
            sorted((k, v.dx, v.dy, v.scale, v.rotate_deg) for k, v in adj.items() if not v.is_identity)
        )

    def adjustments(
        self, profile: str, part: str | None = None, draft: AdjustDraft | None = None
    ) -> tuple[dict[str, MergeAdjust], dict[str, MergeAdjust]]:
        """(profile-level, part-level) per-camera adjustments, with an unsaved draft applied on top."""
        prof = self.store.load_profile(profile)
        prof_adj = dict(prof.adjust) if prof else {}
        part_adj: dict[str, MergeAdjust] = {}
        if part is not None:
            pa = self.store.load_part_adjust(part)
            if pa is not None and pa.profile == profile:
                part_adj = dict(pa.cameras)
        if draft is not None:
            self._check_camera(draft.camera)
            target = prof_adj if draft.target == "profile" else part_adj
            target[draft.camera] = draft.adjust
        return prof_adj, part_adj

    def merger(
        self,
        profile: str,
        scale: float = 1.0,
        part: str | None = None,
        draft: AdjustDraft | None = None,
        plane: tuple[np.ndarray, tuple[int, int]] | None = None,
    ) -> CanvasMerger:
        """Merger of a profile at ``scale``. ``plane`` = (G, (w, h)): merge straight onto another plane
        instead of the canvas, G mapping canvas px to that plane's px (e.g. a part image or one window of
        it). The camera frames are then remapped once, only where that plane is, at its own resolution."""
        self._check_profile(profile)
        if draft is not None and draft.target == "part" and part is None:
            raise CalibrationError("a part adjustment draft needs the part")
        prof_adj, part_adj = self.adjustments(profile, part, draft)
        pkey = None if plane is None else (np.round(plane[0], 6).tobytes(), tuple(plane[1]))
        key = (profile, round(scale, 4), self._adjust_key(prof_adj), self._adjust_key(part_adj), pkey)
        with self._lock:
            m = self._mergers.pop(key, None)
            if m is not None:
                self._mergers[key] = m  # used last
                return m
            prof = self.store.load_profile(profile)
            if prof is None:
                raise CalibrationError(f"profile '{profile}' has no homographies yet")
            warps = []
            for cam in self.station.set_camera_ids(profile):
                entry = prof.cameras.get(cam)
                if entry is None or self.homography_problem(entry, prof) is not None:
                    continue
                lens, _ = self.lens(cam)
                size = (int(entry.image_size[0]), int(entry.image_size[1]))
                h = np.asarray(entry.homography, np.float64)
                h = adjusted_homography(h, size, prof_adj.get(cam), part_adj.get(cam))
                if plane is not None:
                    h = np.asarray(plane[0], np.float64) @ h
                warps.append(CameraWarp(cam, h, size, lens))
            if not warps:
                raise CalibrationError(f"profile '{profile}' has no valid homography")
            try:
                canvas = self.cfg.canvas_of(profile)
                out = (canvas.width, canvas.height) if plane is None else plane[1]
                m = CanvasMerger((int(out[0]), int(out[1])), warps, scale)
            except MergeError as exc:
                raise CalibrationError(str(exc)) from exc
            same = [k for k in self._mergers if (k[-1] is None) == (pkey is None)]
            if len(same) >= (self.MERGER_CACHE if pkey is None else self.PLANE_CACHE):
                self._mergers.pop(same[0])  # drafts create many variants: the one not used for longest goes
            self._mergers[key] = m
            return m

    def merge(
        self,
        profile: str,
        scale: float = 1.0,
        fresh: bool = False,
        part: str | None = None,
        draft: AdjustDraft | None = None,
        plane: tuple[np.ndarray, tuple[int, int]] | None = None,
        frames: Mapping[str, np.ndarray | None] | None = None,
    ) -> tuple[np.ndarray, list[str]]:
        """``frames``: merge these instead of asking the cameras (several merges of the same moment)."""
        m = self.merger(profile, scale, part, draft, plane)
        if frames is None:
            frames = self._get_frames(m.camera_ids, fresh)
        try:
            return m.merge({k: v for k, v in frames.items() if v is not None and k in m.camera_ids})
        except MergeError as exc:
            raise CalibrationError(str(exc)) from exc

    # -- is a crop seen at all? ------------------------------------------------------------------
    CROP_CACHE = 256
    CROP_RASTER = 400  # px of the longer side of the crop in which its area is counted

    def crop_problem(
        self,
        profile: str,
        corners: Sequence[tuple[float, float]],
        part: str | None = None,
        cameras: list[str] | None = None,
    ) -> CropProblem | None:
        """Can the crop with these canvas corners be inspected? A camera without a (valid) homography is left
        out of the merge and its area stays black: a part that needs it must not be judged. A part the other
        cameras see is not held up by it, and a border no camera ever saw is no problem. Cheap to ask for
        every press: worked out once per crop and state of the calibration files. ``cameras``: with these
        cameras in the set instead of the present ones (before a change)."""
        if profile not in self.cfg.profile_names:
            return CropProblem("camera_set")
        cams = self.station.set_camera_ids(profile) if cameras is None else cameras
        quad = np.asarray(corners, np.float64).reshape(-1, 2)
        key = (profile, part, tuple(cams), np.round(quad, 1).tobytes(), self.store.stamp(profile, cams, part))
        with self._lock:
            if key in self._crops:
                return self._crops[key]
            out = self._crop_problem(profile, cams, quad, part, planned=cameras is not None)
            if len(self._crops) >= self.CROP_CACHE:
                self._crops.clear()
            self._crops[key] = out
            return out

    def _views(
        self, prof: HomographyProfile | None, profile: str, cams: list[str], part: str | None
    ) -> tuple[dict[str, np.ndarray], list[str]]:
        """What each camera sees of the canvas, and the cameras without a (valid) homography."""
        prof_adj, part_adj = self.adjustments(profile, part)
        seen: dict[str, np.ndarray] = {}
        blind: list[str] = []
        for cam in cams:
            entry = prof.cameras.get(cam) if prof is not None else None
            if prof is None or entry is None or self.homography_problem(entry, prof) is not None:
                blind.append(cam)
                continue
            size = (int(entry.image_size[0]), int(entry.image_size[1]))
            h = adjusted_homography(
                np.asarray(entry.homography, np.float64), size, prof_adj.get(cam), part_adj.get(cam)
            )
            seen[cam] = footprint(h, size, self.lens(cam)[0])
        return seen, blind

    def coverage(self, prof: HomographyProfile | None, profile: str) -> dict[str, Any] | None:
        """How wide the calibrated cameras of a set see together, and how far neighbours overlap (px < 0: a
        gap no camera sees). None until every camera is calibrated, or when they do not stand in a row."""
        views, blind = self._views(prof, profile, self.station.set_camera_ids(profile), None)
        row = [] if blind else row_coverage(views)
        if not row:
            return None
        cv, mm = self.cfg.canvas_of(profile), self.mm_per_canvas_px(profile)
        x0, x1 = max(row[0][1], 0.0), min(max(r[2] for r in row), float(cv.width))
        return {
            "width_px": x1 - x0,
            "width_mm": None if mm is None else (x1 - x0) * mm,
            "neighbours": [
                {
                    "cameras": [a[0], b[0]],
                    "px": a[2] - b[1],
                    "squares": (a[2] - b[1]) / cv.square_px,
                    "mm": None if mm is None else (a[2] - b[1]) * mm,
                }
                for a, b in itertools.pairwise(row)
            ],
        }

    def _crop_problem(
        self, profile: str, cams: list[str], quad: np.ndarray, part: str | None, *, planned: bool
    ) -> CropProblem | None:
        prof = self.store.load_profile(profile)
        views, blind = self._views(prof, profile, cams, part)
        seen = list(views.values())
        if prof is None or not seen:
            return CropProblem("no_calibration", tuple(blind))
        lo, hi = quad.min(axis=0), quad.max(axis=0)
        f = self.CROP_RASTER / max(float((hi - lo).max()), 1.0)
        shape = tuple(int(v) + 1 for v in np.ceil((hi - lo) * f)[::-1])

        def area(polygons: list[np.ndarray]) -> np.ndarray:
            mask = np.zeros(shape, np.uint8)
            for p in polygons:
                pts = np.clip((p - lo) * f, -1e6, 1e6)
                cv2.fillPoly(mask, [np.round(pts).astype(np.int32)], 1)
            return mask > 0

        crop = area([quad])
        total = max(int(crop.sum()), 1)
        unseen = crop & ~area(seen)
        if unseen.sum() / total <= self.cfg.homography.max_unseen:
            return None
        if blind and not planned:
            return CropProblem("not_calibrated", tuple(blind))
        # cameras taken out of this set that saw there (their homographies stay until it is calibrated anew)
        gone = []
        if prof.canvas.same_place(self.cfg.canvas_of(profile)):
            views = {**prof.taken_out, **{c: _corners_of(e) for c, e in prof.cameras.items()}}
            for cam, corners in sorted(views.items()):
                if cam not in cams:
                    old = area([np.asarray(corners, np.float64)])
                    if (unseen & old).sum() / total > self.cfg.homography.max_unseen:
                        gone.append(cam)
        if gone:
            return CropProblem("camera_gone", tuple(gone))
        return CropProblem("not_calibrated", tuple(blind)) if blind else None

    # -- manual adjustment -----------------------------------------------------------------------
    def set_profile_adjust(self, profile: str, camera_id: str, adj: MergeAdjust) -> dict[str, MergeAdjust]:
        """Save the manual correction of one camera for a profile (identity = remove it)."""
        self._check_profile(profile)
        self._check_camera(camera_id)
        with self._lock:
            prof = self.store.load_profile(profile)
            if prof is None or camera_id not in prof.cameras:
                raise CalibrationError(f"profile '{profile}' has no homography for '{camera_id}' to adjust")
            if adj.is_identity:
                prof.adjust.pop(camera_id, None)
            else:
                prof.adjust[camera_id] = adj
            prof.updated_at = datetime.now()
            self.store.save_profile(prof)
            self._invalidate()
        log.info("merge adjustment saved: profile=%s %s %s", profile, camera_id, adj.model_dump())
        self._publish("calibration.saved", kind="adjust", profile=profile, camera_id=camera_id)
        return dict(prof.adjust)

    def part_adjust(self, recipe_id: str) -> PartAdjust | None:
        return self.store.load_part_adjust(recipe_id)

    def set_part_adjust(
        self, recipe_id: str, profile: str, camera_id: str, adj: MergeAdjust, note: str | None = None
    ) -> PartAdjust:
        self._check_profile(profile)
        self._check_camera(camera_id)
        with self._lock:
            cur = self.store.load_part_adjust(recipe_id)
            cams = dict(cur.cameras) if cur is not None and cur.profile == profile else {}
            if adj.is_identity:
                cams.pop(camera_id, None)
            else:
                cams[camera_id] = adj
            pa = PartAdjust(
                recipe_id=recipe_id, profile=profile, cameras=cams, updated_at=datetime.now(), note=note
            )
            self.store.save_part_adjust(pa)
            self._invalidate()
        log.info(
            "part merge adjustment saved: %s profile=%s %s %s",
            recipe_id,
            profile,
            camera_id,
            adj.model_dump(),
        )
        self._publish("calibration.saved", kind="part_adjust", recipe_id=recipe_id, camera_id=camera_id)
        return pa

    def adjust_info(self, profile: str, part: str | None = None) -> dict[str, Any]:
        """Saved corrections for a profile (and a part) plus each camera's pivot, for the adjustment UI."""
        self._check_profile(profile)
        prof_adj, part_adj = self.adjustments(profile, part)
        pa = self.store.load_part_adjust(part) if part else None
        prof = self.store.load_profile(profile)
        pivots = {}
        for cam, entry in (prof.cameras if prof else {}).items():
            size = (int(entry.image_size[0]), int(entry.image_size[1]))
            pivots[cam] = footprint_center(np.asarray(entry.homography, np.float64), size)
        return {
            "profile": profile,
            "part": part,
            "profile_adjust": prof_adj,
            "part_adjust": part_adj,
            "part_updated_at": pa.updated_at if pa is not None and pa.profile == profile else None,
            "pivots": pivots,
        }

    def capture_merged(self, profile: str) -> dict[str, Any]:
        """Full-resolution merged canvas saved under data/samples/merged/<profile>/ (for ROI / datasets)."""
        canvas, missing = self.merge(profile, 1.0, fresh=True)
        if missing:
            raise CalibrationError(f"no frame from {missing}")
        path: Path = self.paths.samples_dir / "merged" / profile / f"{new_id()}.png"
        imwrite(path, canvas)
        return {"path": self.store.relative(path), "width": canvas.shape[1], "height": canvas.shape[0]}

    # -- saved merged canvases (設定 → 領域: set crops without parts / cameras) ----------------------
    def merged_samples(self, profile: str) -> list[dict[str, Any]]:
        """Saved merged canvases of a profile (``capture_merged``), newest first."""
        self._check_profile(profile)
        folder = self.paths.samples_dir / "merged" / profile
        files = (
            sorted(folder.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
            if folder.is_dir()
            else []
        )
        return [{"name": p.name, "saved_at": datetime.fromtimestamp(p.stat().st_mtime)} for p in files]

    def merged_sample(self, profile: str, name: str, scale: float = 1.0) -> np.ndarray:
        """One saved merged canvas, scaled like ``merge``. It must have this station's canvas size. It shows
        the canvas as merged when it was saved: a part's own merge adjustment is not applied to it."""
        self._check_profile(profile)
        if not _SAMPLE_NAME.fullmatch(name):
            raise CalibrationError(f"invalid image name '{name}'")
        path = self.paths.samples_dir / "merged" / profile / name
        if not path.is_file():
            raise KeyError(f"saved merged image '{name}' not found")
        key = (str(path), path.stat().st_mtime_ns)
        with self._sample_lock:
            if self._sample_cache is None or self._sample_cache[0] != key:
                img = imread(path)
                if img is None:
                    raise CalibrationError(f"cannot read {name}")
                self._sample_cache = (key, img)
            img = self._sample_cache[1]
        canvas = self.cfg.canvas_of(profile)
        want = (canvas.width, canvas.height)
        if (img.shape[1], img.shape[0]) != want:
            raise CalibrationError(
                f"{name} is {img.shape[1]}x{img.shape[0]} px, this station's canvas is {want[0]}x{want[1]}"
            )
        if scale == 1.0:
            return img
        size = (max(1, round(want[0] * scale)), max(1, round(want[1] * scale)))
        return cv2.resize(img, size, interpolation=cv2.INTER_AREA)

    # -- 180 deg rotation ------------------------------------------------------------------------
    def _convert_rotation(self, station: StationConfig) -> list[str]:
        """Bring the lens and homography records of every camera whose image is now turned the other way
        (Settings → カメラ) to the new orientation. Exact: turning the image is a pixel mapping, so nothing
        has to be calibrated again. The previous records go to history. Records of another physical camera,
        or of another frame size, are left alone (they stay reported). Caller holds the lock."""
        done: list[str] = []
        new_lens: dict[str, tuple[str, str]] = {}  # camera id -> (old record id, new record id)
        for cam in station.cameras:
            rec = self.store.load_intrinsics(cam.id)
            if rec is None or rec.rotate_180 == cam.rotate_180:
                continue
            if rec.camera_key is not None and rec.camera_key != camera_key(cam):
                continue
            size = (int(rec.image_size[0]), int(rec.image_size[1]))
            k, d = intrinsics.rotate_lens_180(
                np.asarray(rec.camera_matrix), np.asarray(rec.dist_coeffs), size
            )
            now = datetime.now()
            conv = rec.model_copy(
                update={
                    "id": new_id(now),
                    "created_at": now,
                    "rotate_180": cam.rotate_180,
                    "views_rotate_180": rec.views_rotate_180
                    if rec.views_rotate_180 is not None
                    else rec.rotate_180,
                    "converted_from": rec.id,
                    "camera_matrix": k.tolist(),
                    "dist_coeffs": d.tolist(),
                    "note": f"converted from {rec.id}: camera image turned 180 deg",
                }
            )
            if conv.views_rotate_180 == conv.rotate_180:
                conv.views_rotate_180 = None  # turned back: the saved views match again
            self.store.save_intrinsics(conv)
            new_lens[cam.id] = (rec.id, conv.id)
            done.append(f"lens {cam.id} converted (180°)")
        for name in self.store.list_profiles():
            prof = self.store.load_profile(name)
            if prof is None:
                continue
            cams = dict(prof.cameras)
            for cid, e in prof.cameras.items():
                if cid not in {c.id for c in station.cameras}:
                    continue
                cam = station.camera(cid)
                if e.camera_key is not None and e.camera_key != camera_key(cam):
                    continue
                was = e.rotate_180
                if was is None:  # older record: only a lens conversion tells it was made the other way round
                    was = (
                        not cam.rotate_180
                        if cid in new_lens and e.intrinsics_id == new_lens[cid][0]
                        else None
                    )
                if was is None or was == cam.rotate_180:
                    continue
                size = (int(e.image_size[0]), int(e.image_size[1]))
                r = intrinsics.rotation_180(size)
                upd: dict[str, Any] = {
                    "homography": (np.asarray(e.homography, np.float64) @ r).tolist(),
                    "rotate_180": cam.rotate_180,
                }
                if e.image_points is not None:
                    upd["image_points"] = [
                        tuple(p)
                        for p in intrinsics.rotate_points_180(np.asarray(e.image_points), size).tolist()
                    ]
                if cid in new_lens and e.intrinsics_id == new_lens[cid][0]:
                    upd["intrinsics_id"] = new_lens[cid][1]
                cams[cid] = e.model_copy(update=upd)
                done.append(f"homography {name}/{cid} converted (180°)")
            if cams != prof.cameras:
                self.store.save_profile(
                    prof.model_copy(update={"cameras": cams, "updated_at": datetime.now()})
                )
        if done:
            log.info("calibration converted for the 180 deg rotation: %s", done)
        return done

    # -- camera roles ----------------------------------------------------------------------------
    def rebind_cameras(
        self,
        new_station: StationConfig,
        move_calibration: bool = True,
        earlier: dict[str, str] | None = None,
    ) -> list[str]:
        """Switch to a station config whose camera ids point at other physical cameras (Settings page).

        Calibration belongs to the physical camera: when a camera that already has a lens / homography /
        manual adjustment simply changes id (cam1 <-> cam2 swap), its records move with it. A camera new to
        the station keeps nothing - its old records belong to another camera and are flagged / archived.
        ``earlier``: cameras of ids taken away before (id -> camera key) that are used again now.
        Returns a log of what moved.
        """
        old_keys = {c.id: camera_key(c) for c in self.station.cameras} | (earlier or {})
        new_keys = {c.id: camera_key(c) for c in new_station.cameras}
        changed = [cid for cid, k in new_keys.items() if old_keys.get(cid) != k]
        # new id -> old id that held the same physical camera (None = camera new here)
        src = {cid: next((o for o, k in old_keys.items() if k == new_keys[cid]), None) for cid in changed}
        moved: list[str] = []
        with self._lock:
            if move_calibration and changed:
                lenses = {cid: self.store.load_intrinsics(cid) for cid in old_keys}
                for cid in changed:
                    rec = lenses.get(src[cid]) if src[cid] else None
                    if rec is not None:
                        self.store.save_intrinsics(rec.model_copy(update={"camera_id": cid}))
                        moved.append(f"lens {src[cid]} -> {cid}")
                    elif lenses.get(cid) is not None:
                        self.store.archive_intrinsics(cid)
                        moved.append(f"lens {cid} archived (other camera)")
                for name in self.store.list_profiles():
                    prof = self.store.load_profile(name)
                    if prof is None:
                        continue
                    cams, adj = dict(prof.cameras), dict(prof.adjust)
                    for cid in changed:
                        o = src[cid]
                        e = prof.cameras.get(o) if o else None
                        if e is not None:
                            cams[cid] = e.model_copy(update={"camera_id": cid})
                            moved.append(f"homography {name}/{o} -> {cid}")
                        else:
                            cams.pop(cid, None)
                        a = prof.adjust.get(o) if o else None
                        if a is not None:
                            adj[cid] = a
                        else:
                            adj.pop(cid, None)
                    if cams != prof.cameras or adj != prof.adjust:
                        self.store.save_profile(prof.model_copy(update={"cameras": cams, "adjust": adj}))
                for pa in self.store.list_part_adjusts():
                    pc = dict(pa.cameras)
                    for cid in changed:
                        o = src[cid]
                        if o and o in pa.cameras:
                            pc[cid] = pa.cameras[o]
                        else:
                            pc.pop(cid, None)
                    if pc != pa.cameras:
                        self.store.save_part_adjust(pa.model_copy(update={"cameras": pc}))
                        moved.append(f"part adjustment {pa.recipe_id}")
            moved += self._convert_rotation(new_station)
            for cid in changed:
                self._sessions.pop(cid, None)  # captured views belong to the old camera
            for c in new_station.cameras:
                if c.id in old_keys and c.rotate_180 != self.station.camera(c.id).rotate_180:
                    self._sessions.pop(c.id, None)  # views captured the other way round
            self.station = new_station
            self._invalidate()
        if changed:
            log.info("camera roles changed %s; calibration: %s", changed, moved or "nothing moved")
            self._publish("calibration.saved", kind="cameras", cameras=changed)
        return moved

    # -- status ----------------------------------------------------------------------------------
    # -- placement guide -------------------------------------------------------------------------
    def _frame_size(self, camera_id: str, entry: Any) -> tuple[int, int]:
        if entry is not None:
            return tuple(entry.image_size)  # type: ignore[return-value]
        rec = self.store.load_intrinsics(camera_id)
        if rec is not None:
            return tuple(rec.image_size)  # type: ignore[return-value]
        res = getattr(self.station.camera(camera_id), "resolution", None)
        return tuple(res) if res else (3072, 2048)  # type: ignore[return-value]

    def _default_reference(
        self, cams: list[str], size: tuple[int, int], cv: CanvasSpec, board: BoardSpec
    ) -> dict[str, list[tuple[float, float]]]:
        """Even split: each camera sees its share of the canvas width plus one square of overlap, centred on
        the board vertically, with the camera's aspect ratio. A canvas for cameras in a row
        (``camera_step_px``): from one camera to the next one step, two squares of overlap."""
        bh = board.squares[1] * cv.square_px
        cy = cv.board_origin_px[1] + bh / 2
        n = max(1, len(cams))
        step = cv.camera_step_px
        view = (step or 0.0) + 2 * cv.square_px
        if step is not None and (n - 1) * step + view > cv.width + 1:
            step = None  # more cameras than this canvas is made for
        out = {}
        for i, cam in enumerate(cams):
            if step is not None:
                x0 = (cv.width - (n - 1) * step - view) / 2 + i * step
                x1 = x0 + view
            else:
                # its share of the canvas width, half a square more on each inner side (1 square of overlap)
                x0 = max(cv.width * i / n - cv.square_px / 2, 0.0)
                x1 = min(cv.width * (i + 1) / n + cv.square_px / 2, float(cv.width))
            h = (x1 - x0) * size[1] / size[0]
            out[cam] = [(x0, cy - h / 2), (x1, cy - h / 2), (x1, cy + h / 2), (x0, cy + h / 2)]
        return out

    def layout(self, profile: str) -> dict[str, Any]:
        """Placement guide for the template board: the board on the canvas, where each camera should see
        it (reference) and where it sees it now (saved homography), and the board outline in each camera
        image."""
        import cv2

        self._check_profile(profile)
        cv, tb = self.cfg.canvas_of(profile), self.cfg.board_of(profile)
        sq = cv.square_px
        bx, by = cv.board_origin_px
        columns = self._printed(profile)[1]  # a longer print is no problem: more of it is seen, or nothing
        bw, bh = columns * sq, tb.squares[1] * sq
        board = [(bx, by), (bx + bw, by), (bx + bw, by + bh), (bx, by + bh)]
        prof = self.store.load_profile(profile)
        cams = self.station.set_camera_ids(profile)
        sizes = {c: self._frame_size(c, prof.cameras.get(c) if prof else None) for c in cams}
        # the legacy layout is drawn on the station's own canvas: not for a set with another board
        own = self.cfg.reference_views if profile in self.cfg.profiles and cv == self.cfg.canvas else {}
        ref = dict(own) or self._default_reference(cams, sizes[cams[0]] if cams else (3072, 2048), cv, tb)

        def frame(size: tuple[int, int]) -> np.ndarray:
            w, h = size
            return np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float64)

        def project(hm: np.ndarray, pts: Any) -> list[tuple[float, float]]:
            a = np.asarray(pts, np.float64).reshape(-1, 1, 2)
            return [(float(x), float(y)) for x, y in cv2.perspectiveTransform(a, hm).reshape(-1, 2)]

        def visible(poly: list[tuple[float, float]]) -> dict[str, int] | None:
            xs, ys = [p[0] for p in poly], [p[1] for p in poly]
            x0, x1 = max(min(xs), bx), min(max(xs), bx + bw)
            y0, y1 = max(min(ys), by), min(max(ys), by + bh)
            if x1 <= x0 or y1 <= y0:
                return None
            cols, rows = columns, tb.squares[1]
            eps = 1e-6  # x1 == board edge must not round up to one column more
            c0, c1 = int((x0 - bx) // sq) + 1, min(int(-(-(x1 - bx - eps) // sq)), cols)
            r0, r1 = int((y0 - by) // sq) + 1, min(int(-(-(y1 - by - eps) // sq)), rows)
            return {"col_from": c0, "col_to": c1, "row_from": r0, "row_to": r1}

        out = []
        for cam in cams:
            size = sizes[cam]
            entry = prof.cameras.get(cam) if prof else None
            r_poly = ref.get(cam)
            r_h = (
                cv2.getPerspectiveTransform(frame(size).astype(np.float32), np.asarray(r_poly, np.float32))
                if r_poly
                else None
            )
            c_h = np.asarray(entry.homography, np.float64) if entry is not None else None
            out.append(
                {
                    "camera_id": cam,
                    "image_size": size,
                    "reference": r_poly,
                    "reference_board": project(np.linalg.inv(r_h), board) if r_h is not None else None,
                    "reference_visible": visible(r_poly) if r_poly else None,
                    "current": project(c_h, frame(size)) if c_h is not None else None,
                    "current_board": project(np.linalg.inv(c_h), board) if c_h is not None else None,
                    "current_visible": visible(project(c_h, frame(size))) if c_h is not None else None,
                }
            )
        overlaps = []
        for a, b in itertools.pairwise(out):
            pa, pb = a["reference"], b["reference"]
            if pa and pb:
                px = min(p[0] for p in pa[1:3]) - max(p[0] for p in (pb[0], pb[3]))
                overlaps.append({"cameras": [a["camera_id"], b["camera_id"]], "px": px, "squares": px / sq})
        mm = self.mm_per_canvas_px(profile)
        return {
            "profile": profile,
            "canvas": {"width": cv.width, "height": cv.height},
            "board": {
                "rect": (bx, by, bw, bh),
                "squares": tb.squares,
                "columns": columns,
                "square_px": sq,
                "dictionary": tb.dictionary,
            },
            "reference_source": "station" if own else "default",
            "cameras": out,
            "overlaps": [{**o, "mm": None if mm is None else o["px"] * mm} for o in overlaps],
        }

    def status(self) -> dict[str, Any]:
        cams = []
        for c in self.station.cameras:
            rec = self.store.load_intrinsics(c.id)
            with self._lock:
                n_views = len(self._sessions[c.id].views) if c.id in self._sessions else 0
            cams.append(
                {
                    "camera_id": c.id,
                    "intrinsics": None
                    if rec is None
                    else {
                        "id": rec.id,
                        "created_at": rec.created_at,
                        "source": rec.source,
                        "image_size": rec.image_size,
                        "rms_px": rec.rms_px,
                        "n_views": rec.n_views,
                        "fx": rec.camera_matrix[0][0],
                        "fy": rec.camera_matrix[1][1],
                        "cx": rec.camera_matrix[0][2],
                        "cy": rec.camera_matrix[1][2],
                        "dist_coeffs": rec.dist_coeffs,
                    },
                    "intrinsics_problem": None if rec is None else self.intrinsics_problem(rec),
                    "views": n_views,
                }
            )
        profiles = []
        for name in self.cfg.profile_names:
            prof = self.store.load_profile(name)
            option, columns = self._printed(name)
            entries = []
            for cam in self.station.set_camera_ids(name):
                e = prof.cameras.get(cam) if prof else None
                entries.append(
                    {
                        "camera_id": cam,
                        "present": e is not None,
                        "created_at": e.created_at if e else None,
                        "source": e.source if e else None,
                        "n_corners": e.n_corners if e else 0,
                        "n_inliers": e.n_inliers if e else 0,
                        "rms_px": e.rms_px if e else None,
                        "undistorted": bool(e and e.intrinsics_id),
                        "problem": (self.homography_problem(e, prof) if (e and prof) else None),
                    }
                )
            profiles.append(
                {
                    "name": name,
                    "label": s.label if (s := self.cfg.camera_set(name)) else None,
                    "canvas": self.cfg.canvas_of(name),
                    "template_board": self.cfg.board_of(name),
                    "board": option.key if option else None,
                    "board_columns": columns,
                    "mm_per_canvas_px": self.mm_per_canvas_px(name),
                    "updated_at": prof.updated_at if prof else None,
                    "cameras": entries,
                    "adjust": dict(prof.adjust) if prof else {},
                    "ready": all(e["present"] and e["problem"] is None for e in entries),
                    "coverage": self.coverage(prof, name),
                }
            )
        return {
            "intrinsic_board": self.cfg.intrinsic_board,
            "template_board": self.cfg.board_of(DEFAULT_SET),
            "canvas": self.cfg.canvas_of(DEFAULT_SET),
            "mm_per_canvas_px": self.mm_per_canvas_px(),
            "merge_cameras": self.station.merge_camera_ids,
            "preview_scale": self.cfg.preview_scale,
            "cameras": cams,
            "profiles": profiles,
        }
