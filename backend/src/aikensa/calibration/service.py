"""Calibration service: intrinsic-view sessions, lens solving, homography profiles, canvas merging.

Safeguards (the legacy app had none of these):

* A lens calibration is only used for frames of the size and orientation it was made with.
* Homographies remember the raw template corners they were computed from and the lens id; when the
  lens is recalibrated (or the canvas spec changes) they are recomputed from those points instead of
  silently becoming wrong.
* A homography whose lens / canvas no longer matches and cannot be recomputed is reported as stale
  and left out of the merge.
* Every replaced file is archived in ``data/calibration/history``.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np

from aikensa.calibration.store import CalibrationStore, check_name, new_id
from aikensa.core.events import EventBus
from aikensa.core.paths import AppPaths
from aikensa.domain.calibration import (
    BoardSpec,
    HomographyCamera,
    HomographyProfile,
    IntrinsicsRecord,
    MergeAdjust,
    PartAdjust,
)
from aikensa.domain.station import StationConfig, camera_key
from aikensa.imageio import imwrite
from aikensa.vision import boards, homography, intrinsics
from aikensa.vision.boards import BoardDetection, BoardError
from aikensa.vision.intrinsics import Lens
from aikensa.vision.merge import CameraWarp, CanvasMerger, MergeError

log = logging.getLogger(__name__)

BoardKind = Literal["intrinsic", "template"]
FrameGetter = Callable[[str, bool], np.ndarray | None]  # (camera_id, fresh) -> BGR frame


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


@dataclass
class _ViewSession:
    id: str
    views: list[BoardDetection] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    result: intrinsics.IntrinsicsResult | None = None


class CalibrationService:
    def __init__(
        self, station: StationConfig, paths: AppPaths, get_frame: FrameGetter, bus: EventBus | None = None
    ) -> None:
        self.station = station
        self.cfg = station.calibration
        self.paths = paths
        self.store = CalibrationStore.for_station(paths.calibration_dir, station.id)
        self._get_frame = get_frame
        self.bus = bus
        self._lock = threading.RLock()
        self._sessions: dict[str, _ViewSession] = {}
        self._mergers: dict[tuple[Any, ...], CanvasMerger] = {}

    # -- helpers ---------------------------------------------------------------------------------
    def board(self, kind: BoardKind) -> BoardSpec:
        return self.cfg.intrinsic_board if kind == "intrinsic" else self.cfg.template_board

    def _check_camera(self, camera_id: str) -> None:
        if camera_id not in {c.id for c in self.station.cameras}:
            raise KeyError(f"unknown camera '{camera_id}'")

    def _check_profile(self, name: str) -> str:
        check_name(name, "profile name")
        if name not in self.cfg.profiles:
            raise KeyError(f"unknown profile '{name}' (configured: {self.cfg.profiles})")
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

    @property
    def mm_per_canvas_px(self) -> float | None:
        mm = self.cfg.template_board.printed_square_mm
        return None if mm is None else mm / self.cfg.canvas.square_px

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

    # -- detection -------------------------------------------------------------------------------
    def detect(self, camera_id: str, kind: BoardKind) -> tuple[BoardDetection, np.ndarray]:
        img = self.frame(camera_id, fresh=True)
        return boards.detect(img, self.board(kind)), img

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
        self, camera_id: str, pts: np.ndarray, ids: np.ndarray, size: tuple[int, int]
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
                self.cfg.canvas,
                self.cfg.template_board,
                size,
                lens,
                self.cfg.homography.ransac_threshold_px,
            )
        except BoardError as exc:
            raise CalibrationError(str(exc)) from exc
        return res, (rec if lens is not None else None)

    def estimate_homography(self, profile: str, camera_id: str, save: bool = False) -> dict[str, Any]:
        self._check_profile(profile)
        det, img = self.detect(camera_id, "template")
        res, lens_rec = self._estimate(camera_id, det.corners, det.ids, det.image_size)
        now = datetime.now()
        entry = HomographyCamera(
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
                    canvas=self.cfg.canvas,
                    template_board=self.cfg.template_board,
                    updated_at=now,
                )
                prof.cameras[camera_id] = entry
                if prof.adjust.pop(camera_id, None) is not None:
                    log.info("manual adjustment of %s/%s reset by the new homography", profile, camera_id)
                prof.canvas, prof.template_board, prof.updated_at = (
                    self.cfg.canvas,
                    self.cfg.template_board,
                    now,
                )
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
        if prof.canvas != self.cfg.canvas:
            return "canvas spec changed"
        if prof.template_board is not None and prof.template_board != self.cfg.template_board:
            return "template board changed"
        lens, rec = self.lens(entry.camera_id)
        current = rec.id if (rec is not None and lens is not None) else None
        if entry.intrinsics_id != current:
            return "lens calibration changed"
        return None

    def _refresh_profiles(self, camera_id: str | None = None) -> list[str]:
        """Recompute stale homographies from their stored raw points. Returns updated profile names."""
        updated = []
        for name in self.store.list_profiles():
            prof = self.store.load_profile(name)
            if prof is None:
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
                prof.canvas, prof.template_board, prof.updated_at = (
                    self.cfg.canvas,
                    self.cfg.template_board,
                    datetime.now(),
                )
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
    MERGER_CACHE = 8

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
        self, profile: str, scale: float = 1.0, part: str | None = None, draft: AdjustDraft | None = None
    ) -> CanvasMerger:
        self._check_profile(profile)
        if draft is not None and draft.target == "part" and part is None:
            raise CalibrationError("a part adjustment draft needs the part")
        prof_adj, part_adj = self.adjustments(profile, part, draft)
        key = (profile, round(scale, 4), self._adjust_key(prof_adj), self._adjust_key(part_adj))
        with self._lock:
            m = self._mergers.get(key)
            if m is not None:
                return m
            prof = self.store.load_profile(profile)
            if prof is None:
                raise CalibrationError(f"profile '{profile}' has no homographies yet")
            warps = []
            for cam in self.station.merge_camera_ids:
                entry = prof.cameras.get(cam)
                if entry is None or self.homography_problem(entry, prof) is not None:
                    continue
                lens, _ = self.lens(cam)
                size = (int(entry.image_size[0]), int(entry.image_size[1]))
                h = np.asarray(entry.homography, np.float64)
                h = adjusted_homography(h, size, prof_adj.get(cam), part_adj.get(cam))
                warps.append(CameraWarp(cam, h, size, lens))
            if not warps:
                raise CalibrationError(f"profile '{profile}' has no valid homography")
            try:
                m = CanvasMerger((self.cfg.canvas.width, self.cfg.canvas.height), warps, scale)
            except MergeError as exc:
                raise CalibrationError(str(exc)) from exc
            if len(self._mergers) >= self.MERGER_CACHE:  # drafts create many variants: keep a few
                self._mergers.pop(next(iter(self._mergers)))
            self._mergers[key] = m
            return m

    def merge(
        self,
        profile: str,
        scale: float = 1.0,
        fresh: bool = False,
        part: str | None = None,
        draft: AdjustDraft | None = None,
    ) -> tuple[np.ndarray, list[str]]:
        m = self.merger(profile, scale, part, draft)
        frames = {cam: self._get_frame(cam, fresh) for cam in m.camera_ids}
        try:
            return m.merge({k: v for k, v in frames.items() if v is not None})
        except MergeError as exc:
            raise CalibrationError(str(exc)) from exc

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

    # -- camera roles ----------------------------------------------------------------------------
    def rebind_cameras(self, new_station: StationConfig, move_calibration: bool = True) -> list[str]:
        """Switch to a station config whose camera ids point at other physical cameras (Settings page).

        Calibration belongs to the physical camera: when a camera that already has a lens / homography /
        manual adjustment simply changes id (cam1 <-> cam2 swap), its records move with it. A camera new to
        the station keeps nothing - its old records belong to another camera and are flagged / archived.
        Returns a log of what moved.
        """
        old_keys = {c.id: camera_key(c) for c in self.station.cameras}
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
            for cid in changed:
                self._sessions.pop(cid, None)  # captured views belong to the old camera
            self.station = new_station
            self._invalidate()
        if changed:
            log.info("camera roles changed %s; calibration: %s", changed, moved or "nothing moved")
            self._publish("calibration.saved", kind="cameras", cameras=changed)
        return moved

    # -- status ----------------------------------------------------------------------------------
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
        for name in self.cfg.profiles:
            prof = self.store.load_profile(name)
            entries = []
            for cam in self.station.merge_camera_ids:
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
                    "updated_at": prof.updated_at if prof else None,
                    "cameras": entries,
                    "adjust": dict(prof.adjust) if prof else {},
                    "ready": all(e["present"] and e["problem"] is None for e in entries),
                }
            )
        return {
            "intrinsic_board": self.cfg.intrinsic_board,
            "template_board": self.cfg.template_board,
            "canvas": self.cfg.canvas,
            "mm_per_canvas_px": self.mm_per_canvas_px,
            "merge_cameras": self.station.merge_camera_ids,
            "preview_scale": self.cfg.preview_scale,
            "cameras": cams,
            "profiles": profiles,
        }
