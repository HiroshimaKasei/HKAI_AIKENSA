"""Station runtime: owns the hardware of one station and turns triggers into work.

Starts/stops the camera streams and the I/O monitor; a trigger (PLC button / UI / API) goes to the
production controller (:mod:`aikensa.runtime.production`), which runs the inspection cycle and writes the
results
DB. The MySQL outbox writer runs while the station runs.
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable, Iterable
from datetime import date, datetime
from typing import Any, Literal

import numpy as np

from aikensa.calibration.service import CalibrationService, CropProblem
from aikensa.core import secrets
from aikensa.core.events import EventBus
from aikensa.core.paths import AppPaths
from aikensa.domain.station import (
    BrightnessFile,
    CameraAssignment,
    CameraConfig,
    CameraControls,
    CameraControlsFile,
    DisplayFile,
    IC4CameraConfig,
    IoConfig,
    IoTimingFile,
    MetricsFile,
    ModbusIoConfig,
    MySqlConnectionFile,
    OutputMap,
    SioIoConfig,
    SlmpIoConfig,
    StationConfig,
    TriggerConfig,
    apply_camera_assignment,
    apply_io_timing,
    camera_key,
    check_io_bits,
    device_id,
    io_functions,
)
from aikensa.engine.library import Inspector
from aikensa.hardware.cameras.factory import create_camera
from aikensa.hardware.cameras.stream import CameraStream
from aikensa.hardware.io.factory import create_io
from aikensa.hardware.io.monitor import IoMonitor
from aikensa.hardware.io.sim import SimIo
from aikensa.hardware.io.sio import SioIo
from aikensa.image_share.service import ImageShare
from aikensa.model_updates.part_releases import PartUpdates
from aikensa.model_updates.release import UpdateError
from aikensa.model_updates.service import ModelUpdates
from aikensa.results.mysql_writer import MySqlCredentials, MySqlWriter, resolve_credentials
from aikensa.results.store import ResultStore
from aikensa.results.summary import summarize
from aikensa.runtime.acquisition import AcquisitionService
from aikensa.runtime.camera_lock import CameraLock
from aikensa.runtime.daily_gate import DailyGate
from aikensa.runtime.dio import DioController
from aikensa.runtime.gpu_priority import GpuPriority
from aikensa.runtime.image_retention import ImageRetention
from aikensa.runtime.layouts import LayoutStore, canvas_quad
from aikensa.runtime.local_settings import (
    cameras_away,
    load_brightness,
    load_camera_controls,
    load_dio_safe,
    load_display,
    load_io_timing,
    load_metrics,
    load_mysql_connection,
    move_camera_controls,
    save_brightness,
    save_camera_assignment,
    save_camera_controls,
    save_dio,
    save_display,
    save_io_timing,
    save_metrics,
    save_mysql_connection,
    station_io,
    with_local_controls,
)
from aikensa.runtime.pc_station import base_station
from aikensa.runtime.production import ProductionController
from aikensa.runtime.sam_models import SamModels
from aikensa.vision.gain_match import area_level, exposure_db, exposure_us, match_brightness
from aikensa.vision.white_balance import AreaError, Rect, balance

log = logging.getLogger(__name__)

TriggerSource = Literal["io", "ui", "api", "assistant"]  # assistant = an agent, confirmed by a person


class StationRuntime:
    def __init__(
        self,
        config: StationConfig,
        paths: AppPaths,
        bus: EventBus,
        mysql: MySqlCredentials | None = None,
    ) -> None:
        self.config = config
        self.paths = paths
        self.bus = bus
        self._display: dict[str, Any] | None = None  # 検査 page result time (display.yaml), read once
        self.cameras: dict[str, CameraStream] = {}
        self.io: IoMonitor | None = None
        self._lock = threading.Lock()
        # the cameras share camera_controls.yaml: read, change and write it one at a time
        self._controls_lock = threading.Lock()
        # held by an inspection, and while part files change together with their models (class ids become
        # names, an import, 元に戻す, a model linked by hand): a press waits, it never judges with half of it
        self.part_files = threading.Lock()
        self._trigger_count = 0
        self._sdk_check: tuple[float, str | None] | None = None  # (when, IC4 SDK / driver problem)
        self._started = False
        self.calibration = CalibrationService(config, paths, self._frame, bus, self.frames)
        self.inspector = Inspector(paths, config.inference.device, config.inference.half, station=config.id)
        self.results = ResultStore(paths.resolve_data(config.storage.db_file))
        self.images_root = paths.resolve_data(config.storage.images_dir)
        # deletes nama / kekka images older than N days (Settings page); the results DB keeps its rows
        self.image_retention = ImageRetention(
            paths, config.id, config.storage.keep_images_days, self.images_root, bus
        )
        # SAM 2 for parts that outline with SAM: chosen on 設定 → SAM 2, downloaded by the program
        self.sam = SamModels(paths, self.inspector.library, self.inspector.registry, bus)
        self._env_mysql = mysql or MySqlCredentials(None, None, None)
        creds = self._apply_mysql_local()
        self.mysql = MySqlWriter(self.results, self.config.mysql, creds, machine_no=self._machine_no)
        self.dio = DioController(self)  # what the PLC inputs do and what the outputs tell
        self.layouts = LayoutStore(self)  # 検査レイアウト: several parts with one press
        self.camera_lock = CameraLock(self._cameras_decided)  # the number of cameras, once it is chosen
        self.gpu = GpuPriority()  # inspections first; the local AI assistant steps aside
        self.production = ProductionController(self, self.results, self.images_root)
        # 日常点検 before inspecting (Settings page, off by default): 検査 is refused when it is too old
        self.daily_gate = DailyGate(self)
        self.acquisition = AcquisitionService(self)
        # released AI models (設定 → モデル更新): looked for at the start, linked between two inspections
        self.model_updates = ModelUpdates(
            paths, self.inspector, self.production.when_idle, self.models_changed, bus
        )
        # part settings on the same repository (アセット管理): looked for with the models, taken by hand
        self.part_updates = PartUpdates(paths, self.inspector.library, self.model_updates, config.id)
        self.model_updates.after_check = self._look_for_parts
        self.inspector.on_classes_named = self.part_updates.renamed
        # 画像の共有: a share of the images to one place, in the background; the collecting PC takes them
        self.image_share = ImageShare(
            paths, config.id, self.results, self.images_root, lambda: self.production.state == "busy", bus
        )

    # -- lifecycle -------------------------------------------------------------------------------
    def start(self) -> None:
        """Create all drivers first (fail fast on config errors), then start the threads."""
        self.display_settings()  # also hands this PC's result-image line width to the inspector
        with self._lock:
            if self._started:
                return
            cams = {c.id: self._stream(c) for c in self.config.cameras}
            io_cfg = self.config.io
            io = self._io_monitor(io_cfg)
            self.start_naming()  # before a press can come
            for s in cams.values():
                s.start()
            io.start()
            self.cameras, self.io, self._started = cams, io, True
        self.mysql.start()
        self.image_retention.start()
        self.sam.start()
        self.model_updates.start()
        self.image_share.start()
        self.daily_gate.start()
        for part in self.production.parts():  # what was selected in the last run
            self.production.warm_up(part)
        log.info("station '%s' started: %d camera(s), I/O=%s", self.config.id, len(cams), io_cfg.driver)
        self.bus.publish("station.started", station=self.config.id)

    def _cameras_decided(self) -> bool:
        """From the file: the choice counts at once, not only after the restart."""
        try:
            return base_station(self.paths, self.config.id).cameras_decided
        except (ValueError, OSError, KeyError):
            return True

    def crop_problem(self, part: str) -> CropProblem | None:
        """Why the cameras of this PC do not see the whole crop of a part (None = they do, or nothing is
        known to be missing). Such a part is not inspected."""
        image = self.inspector.recipe(part).image
        return self.calibration.crop_problem(image.calibration_profile, canvas_quad(image), part)

    def start_naming(self) -> None:
        """Older part files name their clips by class id: names from now on (reads checkpoints the first
        time). No inspection until it is done: the slot may have a model with other ids by now."""
        self.part_files.acquire()
        threading.Thread(target=self._name_classes, name="class-names", daemon=True).start()

    def _name_classes(self) -> None:
        try:
            if self.inspector.name_classes():
                self.bus.publish("production.settings", part=None)
        except Exception:
            log.exception("the clip classes of the parts were not changed to names")
        finally:
            self.part_files.release()

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            if self.io:
                self.io.stop()
            for s in self.cameras.values():
                s.stop()
            self._started = False
        self.dio.close()
        self.acquisition.close()
        self.daily_gate.stop()
        self.mysql.stop()
        self.image_retention.stop()
        self.sam.stop()
        self.model_updates.stop()
        self.image_share.stop()
        log.info("station '%s' stopped", self.config.id)
        self.bus.publish("station.stopped", station=self.config.id)

    def _look_for_parts(self) -> None:
        """Read the newest part list; tell the screens when what waits here changed."""
        before = self.part_updates.waiting()
        try:
            self.part_updates.check()
        except UpdateError:
            return  # shown on the page (``problem``)
        now = self.part_updates.waiting()
        if now != before:
            self.bus.publish("parts.updates", waiting=now)

    def models_changed(self, aliases: set[str]) -> None:
        """Other checkpoints are linked: load the selected part's now, not at the operator's next press."""
        for part in self.production.parts():
            try:
                mine = {m.alias for m in self.inspector.recipe(part).models.values()}
            except Exception:  # a broken part fails on its own in the cycle
                continue
            if mine & aliases:
                self.production.warm_up(part)

    def part_enabled(self, recipe_id: str) -> bool:
        """Is the part inspected on this station (station file ``parts.enabled``: file ids or recipe ids)?"""
        enabled = self.config.parts.enabled
        return enabled == "all" or recipe_id in enabled or recipe_id.partition("/")[0] in enabled

    def _stream(self, c: CameraConfig) -> CameraStream:
        drv = create_camera(c, self.paths, self.config.camera_requirements)
        return CameraStream(drv, c.driver, c.fps, c.rotate_180, self.bus)

    # -- camera roles (Settings page) ------------------------------------------------------------
    def assign_cameras(
        self,
        devices: dict[str, str],
        move_calibration: bool = True,
        rotate: dict[str, bool] | None = None,
        fps: dict[str, float] | None = None,
    ) -> list[str]:
        """Choose which physical camera (IC4 serial / OpenCV index) is each camera id, whether its image
        is turned 180 deg (``rotate`` None = keep) and its requested frame rate (``fps`` None = keep), save it
        on this machine and restart the cameras that changed. Returns what calibration moved along.

        A rotation change converts that camera's lens and homography records to the turned image (exact, no
        recalibration; the previous records go to history)."""
        base = base_station(self.paths, self.config.id)
        if [c.id for c in base.cameras] != [c.id for c in self.config.cameras]:
            raise ValueError("the number of cameras was changed: restart AIKENSA first")
        if rotate is None:
            rotate = {c.id: c.rotate_180 for c in self.config.cameras}
        ids = {c.id for c in base.cameras}  # unknown ids pass on: apply_camera_assignment names them
        rot = {cid: v for cid, v in rotate.items() if cid not in ids or v != base.camera(cid).rotate_180}
        if fps is None:
            fps = {c.id: c.fps for c in self.config.cameras}
        rate = {cid: v for cid, v in fps.items() if cid not in ids or abs(v - base.camera(cid).fps) > 1e-9}
        assign = CameraAssignment(cameras=devices, rotate_180=rot, fps=rate, updated_at=datetime.now())
        new_cfg = apply_camera_assignment(base, assign)  # validates (unknown ids, duplicates)
        # only the cameras change: the PLC connection, MySQL and camera sets that run now stay
        new_cfg = self.config.model_copy(update={"cameras": new_cfg.cameras})
        away = cameras_away(self.paths, self.config)  # cameras taken away keep theirs, unless used here now
        gone = {cid for cid, dev in away.cameras.items() if dev in devices.values()}
        assign = assign.model_copy(
            update={
                f: {**{k: v for k, v in getattr(away, f).items() if k not in gone}, **getattr(assign, f)}
                for f in ("cameras", "rotate_180", "fps")
            }
        )
        with self._controls_lock:
            move_camera_controls(self.paths, self.config, new_cfg)  # they follow the physical camera
            new_cfg = with_local_controls(self.paths, new_cfg)
        changed = [
            c.id
            for c in new_cfg.cameras
            if camera_key(c) != camera_key(self.config.camera(c.id))
            or c.rotate_180 != self.config.camera(c.id).rotate_180  # restart with the new rotation
            or c.fps != self.config.camera(c.id).fps  # and the new frame rate
        ]
        save_camera_assignment(self.paths, self.config.id, assign)
        with self._lock:
            old = {cid: self.cameras[cid] for cid in changed if cid in self.cameras}
        for s in old.values():
            s.stop()  # release the devices before another stream opens them
        earlier = {  # a camera that comes from a role taken away brings its calibration too
            cid: camera_key(c) for c in new_cfg.cameras for cid in gone if away.cameras[cid] == device_id(c)
        }
        moved = self.calibration.rebind_cameras(new_cfg, move_calibration, earlier)
        with self._lock:  # stopping the cameras took a while: keep a PLC / MySQL setting saved meanwhile
            self.config = new_cfg = self.config.model_copy(update={"cameras": new_cfg.cameras})
            self.calibration.station = new_cfg
            if self._started:
                for cid in changed:
                    stream = self._stream(new_cfg.camera(cid))
                    self.cameras[cid] = stream
                    stream.start()
        log.info("camera assignment saved: %s (restarted %s)", devices, changed)
        self.bus.publish("station.cameras", changed=changed, moved=moved)
        return moved

    # -- camera image controls (Settings page) ---------------------------------------------------
    def camera_controls(self, camera_id: str) -> dict[str, Any]:
        """The camera's adjustable controls (live values and ranges, read on its capture thread) and the
        values saved for this station."""
        stream = self.camera(camera_id)
        cfg = self.config.camera(camera_id)
        saved = cfg.controls if isinstance(cfg, IC4CameraConfig) else CameraControls()
        live: list[dict[str, Any]] = []
        error = None
        with self._controls_lock:  # not while the match of another camera replaces the file
            targets = load_brightness(self.paths, self.config.id)
        try:
            live = stream.call(lambda d: d.controls())
        except Exception as exc:  # not running / camera error: the page shows why
            error = str(exc)
        return {
            "camera_id": camera_id,
            "driver": cfg.driver,
            "controls": live,
            "saved": saved.model_dump(exclude_none=True),
            "target": targets.target,
            "match_by": targets.by,
            "white": {"r_g": targets.white_rg, "b_g": targets.white_bg},
            "error": error,
        }

    def set_camera_controls(self, camera_id: str, values: CameraControls, save: bool) -> list[str]:
        """Apply controls live on the camera's capture thread; with ``save`` also store them for this
        station (re-applied at every start). Returns the controls the camera refused."""
        stream = self.camera(camera_id)
        cfg = self.config.camera(camera_id)
        if not isinstance(cfg, IC4CameraConfig):
            raise ValueError(f"camera '{camera_id}' ({cfg.driver}) has no adjustable image controls")
        failed: list[str] = stream.call(lambda d: d.apply_controls(values))
        if save:
            with self._controls_lock:
                stored = load_camera_controls(self.paths, self.config.id) or CameraControlsFile()
                merged = stored.cameras.get(camera_id, CameraControls()).merged(values).effective()
                stored.cameras[camera_id] = merged
                save_camera_controls(self.paths, self.config.id, stored)
            with self._lock:
                cams = [
                    c.model_copy(update={"controls": merged}) if c.id == camera_id else c
                    for c in self.config.cameras
                ]
                self.config = self.config.model_copy(update={"cameras": cams})
            log.info("camera %s controls saved: %s", camera_id, merged.model_dump(exclude_none=True))
        return failed

    @staticmethod
    def _try_controls(
        stream: CameraStream,
    ) -> tuple[Callable[[CameraControls], None], Callable[[], np.ndarray]]:
        """(set controls live, a picture taken with them)."""
        last = stream.latest()
        seq = [last.seq if last else -1]

        def send(ctl: CameraControls) -> None:
            failed = stream.call(lambda d: d.apply_controls(ctl))
            if failed:
                raise AreaError("refused", f"the camera refused {', '.join(failed)}")
            now = stream.latest()
            seq[0] = now.seq if now else -1

        def frame() -> np.ndarray:
            # a few frames after the change: the ones in the pipeline were taken with the old values
            want = seq[0] + 3
            f = None
            while f is None or f.seq < want:
                f = stream.wait_next(f.seq if f else seq[0], timeout=3.0)
                if f is None:
                    raise AreaError("no_frame", f"camera {stream.camera_id} gives no picture")
            return f.image

        return send, frame

    def area_level(self, camera_id: str, rect: Rect) -> dict[str, Any]:
        """Mean colour and brightness of an area of the newest picture (any camera driver)."""
        f = self.camera(camera_id).latest()
        if f is None:
            raise AreaError("no_frame", f"camera {camera_id} gives no picture")
        return dict(area_level(f.image, rect).as_dict())

    def _keep_targets(self, **changes: Any) -> BrightnessFile:
        """Targets of the matching used now: kept for this PC, all cameras."""
        with self._controls_lock:
            old = load_brightness(self.paths, self.config.id)
            new = BrightnessFile.model_validate({**old.model_dump(), **changes})
            if new != old:
                save_brightness(self.paths, self.config.id, new)
            return new

    def match_brightness_area(
        self, camera_id: str, rect: Rect, target: int, by: Literal["gain", "exposure"] = "gain"
    ) -> dict[str, Any]:
        """Change the gain or the exposure time (``by``) until the area ``rect`` has the brightness ``target``
        (0-255), auto exposure and auto gain off, and save it for this camera. When the camera cannot get
        there, it goes back to the values it had and nothing is saved but the target."""
        stream = self.camera(camera_id)
        cfg = self.config.camera(camera_id)
        name = "gain_db" if by == "gain" else "exposure_us"
        if not isinstance(cfg, IC4CameraConfig):
            raise AreaError(f"no_{by}", f"camera '{camera_id}' ({cfg.driver}) has no {by}")
        live = {c["name"]: c for c in stream.call(lambda d: d.controls()) if c.get("available")}
        if name not in live:
            raise AreaError(f"no_{by}", f"camera '{camera_id}' has no adjustable {by}")
        had = CameraControls(
            **{
                n: live[n]["value"]
                for n in ("exposure_auto", "exposure_us", "gain_auto", "gain_db")
                if n in live
            }
        )
        manual = had.model_copy(update={n: False for n in ("exposure_auto", "gain_auto") if n in live})
        targets = self._keep_targets(target=target, by=by)
        send, frame = self._try_controls(stream)
        value, lo, hi = (float(live[name][k]) for k in ("value", "min", "max"))
        to_db: Callable[[float], float] = float
        from_db: Callable[[float], float] = float
        if by == "exposure":
            to_db, from_db = exposure_db, exposure_us
            hi = max(min(hi, targets.exposure_max_us), value)  # the camera itself allows a minute

        def back() -> None:
            stream.call(lambda d: d.apply_controls(had))

        try:
            out = match_brightness(
                frame,
                lambda db: send(manual.model_copy(update={name: from_db(db)})),
                to_db(value),
                (to_db(lo), to_db(hi)),
                rect,
                target,
            )
        except Exception:
            with contextlib.suppress(Exception):  # the first error is the one to show
                back()
            raise
        found = from_db(float(out.pop("db")))  # type: ignore[arg-type]
        if out["reached"]:
            self.set_camera_controls(camera_id, manual.model_copy(update={name: found}), save=True)
        else:
            back()
        log.info("camera %s: %d by %s (%g -> %g): %s", camera_id, target, by, value, found, out)
        return {**out, "by": by, "value_before": value, "value": found, "saved": bool(out["reached"])}

    def white_balance_area(
        self, camera_id: str, rect: Rect, save: bool = True, white: tuple[float, float] | None = None
    ) -> dict[str, Any]:
        """Give the area ``rect`` (parts of the frame) the colour ``white`` (R / G, B / G; 1, 1 = neutral;
        None = the one kept for this PC) with the camera's balance ratios, auto white balance off; ``save``
        keeps the values for this station (locked: applied at every start)."""
        stream = self.camera(camera_id)
        cfg = self.config.camera(camera_id)
        if not isinstance(cfg, IC4CameraConfig):
            raise AreaError("no_wb", f"camera '{camera_id}' ({cfg.driver}) has no white balance")
        live = {c["name"]: c for c in stream.call(lambda d: d.controls())}
        if not all(live.get(n, {}).get("available") for n in ("wb_red", "wb_blue")):
            raise AreaError("no_wb", f"camera '{camera_id}' has no adjustable white balance")
        green = live.get("wb_green", {})
        current = (
            float(live["wb_red"]["value"]),
            float(green["value"]) if green.get("available") else 1.0,
            float(live["wb_blue"]["value"]),
        )
        limits = {n: (float(live[n]["min"]), float(live[n]["max"])) for n in ("wb_red", "wb_blue")}
        send, frame = self._try_controls(stream)

        def apply(v: tuple[float, float, float]) -> None:
            ctl = CameraControls(wb_auto=False, wb_red=v[0], wb_blue=v[2])
            if green.get("available"):
                ctl = ctl.model_copy(update={"wb_green": v[1]})
            send(ctl)

        if white is None:
            with self._controls_lock:
                kept = load_brightness(self.paths, self.config.id)
            white = (kept.white_rg, kept.white_bg)
        elif save:
            self._keep_targets(white_rg=white[0], white_bg=white[1])
        out = balance(frame, apply, current, limits, rect, white)
        values: dict[str, float] = out["values"]  # type: ignore[assignment]
        if save:
            keep = CameraControls(wb_auto=False, wb_red=values["wb_red"], wb_blue=values["wb_blue"])
            if green.get("available"):
                keep = keep.model_copy(update={"wb_green": values["wb_green"]})
            self.set_camera_controls(camera_id, keep, save=True)
        log.info("camera %s white balance from an area: %s", camera_id, out)
        return {**out, "saved": save}

    # -- actions ---------------------------------------------------------------------------------
    def trigger(self, source: TriggerSource) -> tuple[int, bool, str | None]:
        """An inspection request: counted, published, then handed to the production controller.
        Returns (trigger count, accepted, why not)."""
        with self._lock:
            self._trigger_count += 1
            n = self._trigger_count
        if source == "io" and self.acquisition.armed():  # データ収集 page open: the button captures
            self.bus.publish("acquisition.trigger", source=source, count=n)
            accepted, why = self.acquisition.trigger(source)
            return n, accepted, why
        self.bus.publish("inspection.trigger", source=source, count=n)
        accepted, why = self.production.trigger(source)
        return n, accepted, why

    def mysql_status(self) -> dict[str, Any]:
        return self.mysql.status()

    # -- MySQL connection (Settings page) --------------------------------------------------------
    def _apply_mysql_local(self) -> MySqlCredentials:
        """Machine-local connection over env values; its ``enabled`` (if set) over the station file."""
        local = load_mysql_connection(self.paths)
        base = base_station(self.paths, self.config.id).mysql.enabled
        enabled = local.enabled if local and local.enabled is not None else base
        self.config = self.config.model_copy(
            update={"mysql": self.config.mysql.model_copy(update={"enabled": enabled})}
        )
        creds, self._mysql_sources = resolve_credentials(self._env_mysql, local)
        self._machine_no = local.machine_no if local else None
        return creds

    # -- production metrics ----------------------------------------------------------------------
    def metrics_settings(self) -> dict[str, Any]:
        local = load_metrics(self.paths, self.config.id)
        station = self.config.metrics.idle_gap_min
        mine = local.idle_gap_min if local else None
        return {"idle_gap_min": mine or station, "station_idle_gap_min": station, "local": mine is not None}

    def set_metrics(self, idle_gap_min: float | None) -> dict[str, Any]:
        """Save on this PC (None = back to the station file)."""
        save_metrics(self.paths, self.config.id, MetricsFile(idle_gap_min=idle_gap_min))
        return self.metrics_settings()

    # -- 検査 page display ------------------------------------------------------------------------
    def display_settings(self) -> dict[str, Any]:
        """How long the 検査 page keeps a result on screen (this PC's default; a part may override it)."""
        cached = self._display
        if cached is None:
            local = load_display(self.paths, self.config.id)
            station, station_lw = self.config.ui.result_hold_s, self.config.ui.result_line_width
            mine = local.result_hold_s if local else None
            mine_lw = local.result_line_width if local else None
            cached = {
                "result_hold_s": station if mine is None else mine,
                "station_result_hold_s": station,
                "result_line_width": station_lw if mine_lw is None else mine_lw,
                "station_result_line_width": station_lw,
                "local": mine is not None or mine_lw is not None,
            }
            self._display = cached
            self.inspector.line_width = float(cached["result_line_width"])  # the next result image uses it
        return dict(cached)

    def set_display(
        self, result_hold_s: float | None, result_line_width: float | None = None
    ) -> dict[str, Any]:
        """Save on this PC (None = back to the station file)."""
        save_display(
            self.paths,
            self.config.id,
            DisplayFile(result_hold_s=result_hold_s, result_line_width=result_line_width),
        )
        self._display = None
        self.bus.publish("production.settings")
        return self.display_settings()

    def production_summary(self, day: date | None = None, now: datetime | None = None) -> dict[str, Any]:
        """Dashboard / 出来高 metrics of one day (default today), see ``results.summary``."""
        now = now or datetime.now()
        d = (day or now.date()).isoformat()
        lib = self.inspector.library
        infos = {i.id: i for i in lib.infos()}
        reasons = lib.reasons
        return summarize(
            self.results.day_inspections(d),
            day=d,
            now=now,
            idle_gap_s=float(self.metrics_settings()["idle_gap_min"]) * 60.0,
            is_daily_check=lambda rid: rid in infos and infos[rid].kind == "daily_check",
            reason_text=reasons.text,
            part_name=lambda rid: infos[rid].name if rid in infos else {"ja": None, "en": None},
        )

    def mysql_settings(self) -> dict[str, Any]:
        """What the Settings page shows. Never the password itself, only whether one is set."""
        local = load_mysql_connection(self.paths)
        creds = self.mysql.creds
        cfg = self.config.mysql
        return {
            "enabled": cfg.enabled,
            "station_enabled": base_station(self.paths, self.config.id).mysql.enabled,
            "enabled_override": local.enabled if local else None,
            "host": creds.host,
            "port": creds.port,
            "user": creds.user,
            "password_set": bool(creds.password),
            "sources": dict(self._mysql_sources),
            "database": cfg.database,
            "table": cfg.table,
            "part_name_override": cfg.part_name_override,
            "machine_no": self._machine_no,
            "status": self.mysql.status(),
        }

    def set_mysql(self, values: dict[str, Any]) -> dict[str, Any]:
        """Save the connection on this PC and restart the sender. Keys present in ``values`` change:
        enabled (None = station file), host, port, user, password ('' / None clears it), machine_no."""
        cur = load_mysql_connection(self.paths) or MySqlConnectionFile()
        upd: dict[str, Any] = {}
        for k in ("enabled", "host", "port", "user", "machine_no"):
            if k in values:
                v = values[k]
                upd[k] = v.strip() or None if isinstance(v, str) else v
        if "password" in values:
            pw = values["password"]
            upd["password"] = secrets.protect(pw) if pw else None
        save_mysql_connection(self.paths, cur.model_copy(update=upd))
        creds = self._apply_mysql_local()
        self.mysql.reconfigure(self.config.mysql, creds, self._machine_no)
        log.info("MySQL settings saved (host=%s user=%s enabled=%s)", creds.host, creds.user,
                 self.config.mysql.enabled)  # fmt: skip
        return self.mysql_settings()

    def check_mysql(self, values: dict[str, Any] | None = None) -> dict[str, Any]:
        """Read-only test with the saved values, or with ``values`` typed on the page but not yet saved
        (an empty password there means: use the saved one)."""
        creds = self.mysql.creds
        if values:
            pw = values.get("password") or creds.password
            creds = MySqlCredentials(
                (values.get("host") or creds.host or "").strip() or None,
                (values.get("user") or creds.user or "").strip() or None,
                pw,
                int(values.get("port") or creds.port),
            )
        return self.mysql.check(self.config.mysql, creds)

    # -- PLC input timing (Settings page) --------------------------------------------------------
    def _io_monitor(self, io_cfg: IoConfig) -> IoMonitor:
        fn = io_functions(io_cfg)
        return IoMonitor(
            create_io(io_cfg),
            io_cfg.driver,
            io_cfg.poll_interval_ms,
            fn.input_bit("inspect"),
            io_cfg.trigger.debounce_ms,
            bus=self.bus,
            owns_outputs=bool(fn.outputs),
            # memory of a PLC can be on for hours; the old single button on a unit keeps its behaviour
            prime_inputs=io_cfg.functions is not None or isinstance(io_cfg, ModbusIoConfig | SlmpIoConfig),
            on_connect=self.dio.on_connect,
            on_input=self.dio.on_input,
            on_poll=self.dio.tick,
            quiet_outputs=frozenset(o.bit for o in fn.outputs if o.function == "heartbeat"),
        )

    def io_timing(self) -> dict[str, Any]:
        base = station_io(self.paths, self.config.id)
        local = load_io_timing(self.paths, self.config.id) or IoTimingFile()
        io = self.config.io
        sio = isinstance(io, SioIoConfig)
        return {
            "poll_interval_ms": io.poll_interval_ms,
            "debounce_ms": io.trigger.debounce_ms,
            "station_poll_interval_ms": base.poll_interval_ms,
            "station_debounce_ms": base.trigger.debounce_ms,
            "local": local.poll_interval_ms is not None or local.debounce_ms is not None,
            "min_press_ms": io.poll_interval_ms + io.trigger.debounce_ms,
            "trigger_input": io_functions(io).input_bit("inspect"),
            "driver": io.driver,
            "host": io.host if sio else None,
            "port": io.port if sio else None,
            "station_host": base.host if isinstance(base, SioIoConfig) else None,
            "station_port": base.port if isinstance(base, SioIoConfig) else None,
            "address_local": sio and (local.host is not None or local.port is not None),
            "connected": bool(self.io and self.io.status.connected),
            "last_error": self.io.status.last_error if self.io else None,
        }

    def _apply_io_local(self, local: IoTimingFile, reconnect: bool, keep_outputs: bool = True) -> None:
        """Rebuild the ``io`` section from this PC's connection (else the station file) + ``local`` and apply
        it to the running monitor: timing live; a new address replaces the monitor (it connects again)."""
        base = station_io(self.paths, self.config.id)
        if keep_outputs:
            base = base.model_copy(update={"outputs": self.config.io.outputs})
        io = apply_io_timing(self.config.model_copy(update={"io": base}), local).io
        with self._lock:
            self.config = self.config.model_copy(update={"io": io})
            if not self.io:
                return
            if reconnect:
                old = self.io
                old.stop()
                self.io = self._io_monitor(io)
                self.io.start()
            else:
                self.io.set_timing(io.poll_interval_ms, io.trigger.debounce_ms)

    def set_io_timing(self, poll_interval_ms: int | None, debounce_ms: int | None) -> dict[str, Any]:
        """Save on this PC (None = back to the station file) and apply live to the I/O monitor."""
        local = load_io_timing(self.paths, self.config.id) or IoTimingFile()
        local = local.model_copy(update={"poll_interval_ms": poll_interval_ms, "debounce_ms": debounce_ms})
        save_io_timing(self.paths, self.config.id, IoTimingFile.model_validate(local.model_dump()))
        self._apply_io_local(local, reconnect=False)
        io = self.config.io
        log.info("I/O timing: poll %d ms, debounce %d ms", io.poll_interval_ms, io.trigger.debounce_ms)
        return self.io_timing()

    def set_io_address(self, host: str | None, port: int | None) -> dict[str, Any]:
        """The SiO unit's address on this PC (None = the station file's value); reconnects at once.
        Refused while an inspection is running (its result would lose the PLC)."""
        if not isinstance(self.config.io, SioIoConfig):
            raise ValueError(f"this station has no SiO unit (I/O driver: {self.config.io.driver})")
        if self.production.state == "busy":
            raise RuntimeError("an inspection is running; try again when it has finished")
        local = load_io_timing(self.paths, self.config.id) or IoTimingFile()
        local = IoTimingFile.model_validate({**local.model_dump(), "host": host, "port": port})
        save_io_timing(self.paths, self.config.id, local)
        self._apply_io_local(local, reconnect=True)
        io = self.config.io
        assert isinstance(io, SioIoConfig)
        log.info("I/O address: SiO %s:%d", io.host, io.port)
        return self.io_timing()

    def test_io_address(self, host: str, port: int) -> dict[str, Any]:
        """Try a SiO unit: connect and read the inputs once (read only: never writes an output). The address
        in use is not opened a second time (a unit may take one client): its live state is returned."""
        io = self.config.io
        if isinstance(io, SioIoConfig) and (io.host, io.port) == (host, port) and self.io:
            st = self.io.status
            return {"ok": st.connected, "in_use": True, "error": st.last_error, "inputs": None}
        drv = SioIo(host, port, timeout_s=2.0)
        try:
            drv.connect()
            inputs = drv.read_inputs()
        except Exception as exc:
            return {"ok": False, "in_use": False, "error": str(exc) or type(exc).__name__, "inputs": None}
        finally:
            try:
                drv.close()
            except Exception:
                log.debug("SiO test close failed", exc_info=True)
        return {"ok": True, "in_use": False, "error": None, "inputs": [int(b) for b in inputs]}

    # -- PLC connection and functions (Settings page) --------------------------------------------
    def dio_settings(self) -> dict[str, Any]:
        io = self.config.io
        fn = io_functions(io)
        timing = load_io_timing(self.paths, self.config.id) or IoTimingFile()
        own = load_dio_safe(self.paths, self.config.id) is not None or timing.host is not None
        known = {i.id for i in self.inspector.library.infos()} | {x.key for x in self.layouts.all()[0]}
        asked = [r.part for r in fn.inputs if r.part] + [c.part for c in fn.part_codes]
        return {
            "io": io,
            "functions": fn,
            "local": own or timing.port is not None,
            "station_driver": base_station(self.paths, self.config.id).io.driver,
            "connected": bool(self.io and self.io.status.connected),
            "last_error": self.io.status.last_error if self.io else None,
            "unknown_parts": sorted({p for p in asked if p not in known}),
            "min_press_ms": io.poll_interval_ms + io.trigger.debounce_ms,
        }

    def set_dio(self, io: IoConfig | None) -> dict[str, Any]:
        """Save the PLC connection and what its inputs / outputs do on this PC (None = back to the station
        file) and connect again. The button timing is kept. Refused while an inspection is running."""
        if self.production.state == "busy":
            raise RuntimeError("an inspection is running; try again when it has finished")
        base = station_io(self.paths, self.config.id)
        if io is not None:
            # timing belongs to io.yaml; the old short form is replaced by the functions
            io = io.model_copy(
                update={
                    "poll_interval_ms": base.poll_interval_ms,
                    "trigger": TriggerConfig(debounce_ms=base.trigger.debounce_ms),
                    "outputs": OutputMap(),
                    "functions": io_functions(io),
                }
            )
            check_io_bits(io)
        save_dio(self.paths, self.config.id, io)
        local = load_io_timing(self.paths, self.config.id) or IoTimingFile()
        if local.host is not None or local.port is not None:  # the address is in dio.yaml now
            local = local.model_copy(update={"host": None, "port": None})
            save_io_timing(self.paths, self.config.id, local)
        self._apply_io_local(local, reconnect=True, keep_outputs=False)
        log.info("PLC connection saved: %s, %s", self.config.io.driver, "own" if io else "station file")
        self.bus.publish("station.dio", driver=self.config.io.driver)
        return self.dio_settings()

    def part_renamed(self, old: str, new: str) -> None:
        """A part has another recipe id now (variant renamed, split off, moved): the layouts and the PLC's
        inputs and part codes that name it follow. The connection to the PLC stays as it is."""
        self.layouts.rename_part(old, new)
        fn = io_functions(self.config.io)
        if old not in {r.part for r in [*fn.inputs, *fn.part_codes]}:
            return
        rows = {
            k: [r.model_copy(update={"part": new}) if r.part == old else r for r in getattr(fn, k)]
            for k in ("inputs", "part_codes")
        }
        io = self.config.io.model_copy(update={"functions": fn.model_copy(update=rows)})
        save_dio(self.paths, self.config.id, io)
        with self._lock:
            self.config = self.config.model_copy(update={"io": io})
        log.info("PLC functions: part %s is now %s", old, new)

    def test_dio(self, io: IoConfig) -> dict[str, Any]:
        """Connect and read the inputs once (never writes). The address in use is not opened a second time:
        a PLC port may take one client; its live state is returned."""
        now = self.config.io
        same = (getattr(io, "host", None), getattr(io, "port", None)) == (
            getattr(now, "host", None),
            getattr(now, "port", None),
        )
        if same and self.io and self.io.status.connected:
            st = self.io.status
            return {"ok": True, "in_use": True, "error": None, "inputs": [int(b) for b in st.inputs]}
        drv = create_io(io)
        try:
            drv.connect()
            inputs = drv.read_inputs()
        except Exception as exc:
            return {"ok": False, "in_use": False, "error": str(exc) or type(exc).__name__, "inputs": None}
        finally:
            try:
                drv.close()
            except Exception:
                log.debug("I/O test close failed", exc_info=True)
        return {"ok": True, "in_use": False, "error": None, "inputs": [int(b) for b in inputs]}

    def io_state(self) -> dict[str, Any] | None:
        """The live state with what every input and output does."""
        if self.io is None:
            return None
        return {**self.io.describe(), "functions": io_functions(self.config.io).model_dump()}

    @property
    def sim_io(self) -> SimIo | None:
        drv = self.io.driver if self.io else None
        return drv if isinstance(drv, SimIo) else None

    def frame(self, camera_id: str, fresh: bool = True) -> np.ndarray | None:
        """Latest frame of a camera (read-only array); ``fresh`` waits for a new one."""
        return self._frame(camera_id, fresh)

    def _frame(self, camera_id: str, fresh: bool) -> np.ndarray | None:
        """Latest frame of a camera; ``fresh`` waits for one captured after this call."""
        return self.frames([camera_id], fresh)[camera_id]

    def frames(self, camera_ids: Iterable[str], fresh: bool = True) -> dict[str, np.ndarray | None]:
        """Frames of several cameras from the same moment. ``fresh`` waits for one new frame of every camera
        after this call: all are asked at once, so the wait is one frame time, not one per camera (with 8
        cameras the pictures would otherwise lie 8 frame times apart)."""
        streams = {cam: self.cameras.get(cam) for cam in camera_ids}
        cur = {cam: s.latest() if s else None for cam, s in streams.items()}
        if fresh:
            t0 = time.monotonic()
            seen = {cam: f.seq if f else -1 for cam, f in cur.items()}
            for cam, s in streams.items():
                if s is not None:
                    timeout = 2.0 / max(s.max_fps, 0.5) + 1.0
                    cur[cam] = s.wait_next(seen[cam], max(t0 + timeout - time.monotonic(), 0.0))
        return {cam: None if f is None else f.image for cam, f in cur.items()}

    def camera(self, camera_id: str) -> CameraStream:
        try:
            return self.cameras[camera_id]
        except KeyError:
            raise KeyError(f"unknown camera '{camera_id}'") from None

    def status(self) -> dict[str, Any]:
        return {
            "station": {"id": self.config.id, "name": self.config.name},
            "running": self._started,
            "trigger_count": self._trigger_count,
            "cameras": [s.describe() for s in self.cameras.values()],
            "io": self.io_state(),
            "production": self.production.state,
            "camera_warnings": self.camera_warnings(),
            "camera_problems": self.camera_problems(),
        }

    def camera_problems(self) -> list[dict[str, str | None]]:
        """The same problems, typed for the operator screen: ``kind`` picks the advice shown (what to check
        and do), ``detail`` is the technical message. ``camera_id`` None = affects every IC4 camera."""
        out: list[dict[str, str | None]] = []
        if any(c.driver == "ic4" for c in self.config.cameras):
            self.camera_warnings()  # refreshes the (rate-limited) SDK / driver check
            if self._sdk_check is not None and self._sdk_check[1] is not None:
                out.append({"camera_id": None, "kind": "driver", "detail": self._sdk_check[1]})
        if self._started and not out:  # without the driver every camera fails the same way: one message
            for cid, s in self.cameras.items():
                st = s.status
                if st.state in ("error", "unsupported") and st.last_error:
                    out.append({"camera_id": cid, "kind": st.error_kind or "error", "detail": st.last_error})
        return out

    def camera_warnings(self) -> list[str]:
        """Problems the operator must see: IC4 SDK / USB3 driver missing, cameras that do not run (not
        connected, a different camera model, wrong resolution). Shown as a banner on every screen."""
        out: list[str] = []
        if any(c.driver == "ic4" for c in self.config.cameras):
            now = time.monotonic()
            if self._sdk_check is None or now - self._sdk_check[0] > 15.0:  # status is polled: check rarely
                from aikensa.hardware.cameras.ic4_cam import sdk_problem

                self._sdk_check = (now, sdk_problem())
            if self._sdk_check[1] is not None:
                out.append(self._sdk_check[1])
        if self._started:
            for cid, s in self.cameras.items():
                st = s.status
                if st.state in ("error", "unsupported") and st.last_error and st.last_error not in out:
                    out.append(f"{cid}: {st.last_error}")
        return out
