"""Station runtime: owns the hardware of one station and turns triggers into work.

Starts/stops the camera streams and the I/O monitor; a trigger (PLC button / UI / API) goes to the
production controller (:mod:`aikensa.runtime.production`), which runs the inspection cycle and writes the
results
DB. The MySQL outbox writer runs while the station runs.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Any, Literal

import numpy as np

from aikensa.calibration.service import CalibrationService
from aikensa.core import secrets
from aikensa.core.events import EventBus
from aikensa.core.paths import AppPaths
from aikensa.domain.station import (
    CameraAssignment,
    CameraConfig,
    CameraControls,
    CameraControlsFile,
    IC4CameraConfig,
    IoTimingFile,
    MySqlConnectionFile,
    StationConfig,
    apply_camera_assignment,
    camera_key,
    load_station,
)
from aikensa.engine.library import Inspector
from aikensa.hardware.cameras.factory import create_camera
from aikensa.hardware.cameras.stream import CameraStream
from aikensa.hardware.io.factory import create_io
from aikensa.hardware.io.monitor import IoMonitor
from aikensa.hardware.io.sim import SimIo
from aikensa.results.mysql_writer import MySqlCredentials, MySqlWriter, resolve_credentials
from aikensa.results.store import ResultStore
from aikensa.runtime.local_settings import (
    load_camera_controls,
    load_io_timing,
    load_mysql_connection,
    save_camera_assignment,
    save_camera_controls,
    save_io_timing,
    save_mysql_connection,
    with_local_controls,
)
from aikensa.runtime.production import ProductionController

log = logging.getLogger(__name__)

TriggerSource = Literal["io", "ui", "api"]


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
        self.cameras: dict[str, CameraStream] = {}
        self.io: IoMonitor | None = None
        self._lock = threading.Lock()
        self._trigger_count = 0
        self._started = False
        self.calibration = CalibrationService(config, paths, self._frame, bus)
        self.inspector = Inspector(paths, config.inference.device, config.inference.half, station=config.id)
        self.results = ResultStore(paths.resolve_data(config.storage.db_file))
        self.images_root = paths.resolve_data(config.storage.images_dir)
        self._env_mysql = mysql or MySqlCredentials(None, None, None)
        creds = self._apply_mysql_local()
        self.mysql = MySqlWriter(self.results, self.config.mysql, creds)
        self.production = ProductionController(self, self.results, self.images_root)

    # -- lifecycle -------------------------------------------------------------------------------
    def start(self) -> None:
        """Create all drivers first (fail fast on config errors), then start the threads."""
        with self._lock:
            if self._started:
                return
            cams = {c.id: self._stream(c) for c in self.config.cameras}
            io_cfg = self.config.io
            io = IoMonitor(
                create_io(io_cfg),
                io_cfg.driver,
                io_cfg.poll_interval_ms,
                io_cfg.trigger.input,
                io_cfg.trigger.debounce_ms,
                on_trigger=lambda: self.trigger("io"),
                bus=self.bus,
            )
            for s in cams.values():
                s.start()
            io.start()
            self.cameras, self.io, self._started = cams, io, True
        self.mysql.start()
        log.info("station '%s' started: %d camera(s), I/O=%s", self.config.id, len(cams), io_cfg.driver)
        self.bus.publish("station.started", station=self.config.id)

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            if self.io:
                self.io.stop()
            for s in self.cameras.values():
                s.stop()
            self._started = False
        self.mysql.stop()
        log.info("station '%s' stopped", self.config.id)
        self.bus.publish("station.stopped", station=self.config.id)

    def _stream(self, c: CameraConfig) -> CameraStream:
        drv = create_camera(c, self.paths, self.config.camera_requirements)
        return CameraStream(drv, c.driver, c.fps, c.rotate_180, self.bus)

    # -- camera roles (Settings page) ------------------------------------------------------------
    def assign_cameras(self, devices: dict[str, str], move_calibration: bool = True) -> list[str]:
        """Choose which physical camera (IC4 serial / OpenCV index) is each camera id, save it on this
        machine and restart the cameras that changed. Returns what calibration moved along."""
        base = load_station(self.paths.stations_dir, self.config.id)
        assign = CameraAssignment(cameras=devices, updated_at=datetime.now())
        new_cfg = apply_camera_assignment(base, assign)  # validates (unknown ids, duplicates)
        new_cfg = with_local_controls(self.paths, new_cfg)  # controls belong to the role (cam1 / cam2)
        changed = [c.id for c in new_cfg.cameras if camera_key(c) != camera_key(self.config.camera(c.id))]
        save_camera_assignment(self.paths, self.config.id, assign)
        with self._lock:
            old = {cid: self.cameras[cid] for cid in changed if cid in self.cameras}
        for s in old.values():
            s.stop()  # release the devices before another stream opens them
        moved = self.calibration.rebind_cameras(new_cfg, move_calibration)
        with self._lock:
            self.config = new_cfg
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
        try:
            live = stream.call(lambda d: d.controls())
        except Exception as exc:  # not running / camera error: the page shows why
            error = str(exc)
        return {
            "camera_id": camera_id,
            "driver": cfg.driver,
            "controls": live,
            "saved": saved.model_dump(exclude_none=True),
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

    # -- actions ---------------------------------------------------------------------------------
    def trigger(self, source: TriggerSource) -> tuple[int, bool, str | None]:
        """An inspection request: counted, published, then handed to the production controller.
        Returns (trigger count, accepted, why not)."""
        with self._lock:
            self._trigger_count += 1
            n = self._trigger_count
        self.bus.publish("inspection.trigger", source=source, count=n)
        accepted, why = self.production.trigger(source)
        return n, accepted, why

    def mysql_status(self) -> dict[str, Any]:
        return self.mysql.status()

    # -- MySQL connection (Settings page) --------------------------------------------------------
    def _apply_mysql_local(self) -> MySqlCredentials:
        """Machine-local connection over env values; its ``enabled`` (if set) over the station file."""
        local = load_mysql_connection(self.paths)
        base = load_station(self.paths.stations_dir, self.config.id).mysql.enabled
        enabled = local.enabled if local and local.enabled is not None else base
        self.config = self.config.model_copy(
            update={"mysql": self.config.mysql.model_copy(update={"enabled": enabled})}
        )
        creds, self._mysql_sources = resolve_credentials(self._env_mysql, local)
        return creds

    def mysql_settings(self) -> dict[str, Any]:
        """What the Settings page shows. Never the password itself, only whether one is set."""
        local = load_mysql_connection(self.paths)
        creds = self.mysql.creds
        cfg = self.config.mysql
        return {
            "enabled": cfg.enabled,
            "station_enabled": load_station(self.paths.stations_dir, self.config.id).mysql.enabled,
            "enabled_override": local.enabled if local else None,
            "host": creds.host,
            "port": creds.port,
            "user": creds.user,
            "password_set": bool(creds.password),
            "sources": dict(self._mysql_sources),
            "database": cfg.database,
            "table": cfg.table,
            "part_name_override": cfg.part_name_override,
            "status": self.mysql.status(),
        }

    def set_mysql(self, values: dict[str, Any]) -> dict[str, Any]:
        """Save the connection on this PC and restart the sender. Keys present in ``values`` change:
        enabled (None = station file), host, port, user, password ('' / None clears it)."""
        cur = load_mysql_connection(self.paths) or MySqlConnectionFile()
        upd: dict[str, Any] = {}
        for k in ("enabled", "host", "port", "user"):
            if k in values:
                v = values[k]
                upd[k] = v.strip() or None if isinstance(v, str) else v
        if "password" in values:
            pw = values["password"]
            upd["password"] = secrets.protect(pw) if pw else None
        save_mysql_connection(self.paths, cur.model_copy(update=upd))
        creds = self._apply_mysql_local()
        self.mysql.reconfigure(self.config.mysql, creds)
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
    def io_timing(self) -> dict[str, Any]:
        base = load_station(self.paths.stations_dir, self.config.id).io
        local = load_io_timing(self.paths, self.config.id)
        io = self.config.io
        return {
            "poll_interval_ms": io.poll_interval_ms,
            "debounce_ms": io.trigger.debounce_ms,
            "station_poll_interval_ms": base.poll_interval_ms,
            "station_debounce_ms": base.trigger.debounce_ms,
            "local": local is not None
            and (local.poll_interval_ms is not None or local.debounce_ms is not None),
            "min_press_ms": io.poll_interval_ms + io.trigger.debounce_ms,
            "trigger_input": io.trigger.input,
        }

    def set_io_timing(self, poll_interval_ms: int | None, debounce_ms: int | None) -> dict[str, Any]:
        """Save on this PC (None = back to the station file) and apply live to the I/O monitor."""
        timing = IoTimingFile(poll_interval_ms=poll_interval_ms, debounce_ms=debounce_ms)
        save_io_timing(self.paths, self.config.id, timing)
        base = load_station(self.paths.stations_dir, self.config.id).io
        io = base.model_copy(
            update={
                "poll_interval_ms": poll_interval_ms or base.poll_interval_ms,
                "trigger": base.trigger.model_copy(
                    update={"debounce_ms": base.trigger.debounce_ms if debounce_ms is None else debounce_ms}
                ),
                "outputs": self.config.io.outputs,
            }
        )
        self.config = self.config.model_copy(update={"io": io})
        if self.io:
            self.io.set_timing(io.poll_interval_ms, io.trigger.debounce_ms)
        log.info("I/O timing: poll %d ms, debounce %d ms", io.poll_interval_ms, io.trigger.debounce_ms)
        return self.io_timing()

    @property
    def sim_io(self) -> SimIo | None:
        drv = self.io.driver if self.io else None
        return drv if isinstance(drv, SimIo) else None

    def _frame(self, camera_id: str, fresh: bool) -> np.ndarray | None:
        """Latest frame of a camera; ``fresh`` waits for one captured after this call."""
        stream = self.cameras.get(camera_id)
        if stream is None:
            return None
        cur = stream.latest()
        if fresh:
            timeout = 2.0 / max(stream.max_fps, 0.5) + 1.0
            cur = stream.wait_next(cur.seq if cur else -1, timeout)
        return None if cur is None else cur.image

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
            "io": self.io.describe() if self.io else None,
            "production": self.production.state,
        }
