"""Inspection image retention: delete the nama / kekka images of days older than N days (default 30).

N is ``storage.keep_images_days`` of the station file, overridden per PC on the Settings page
(``data/settings/<station>/storage.yaml``); 0 = keep forever. A background thread runs the cleanup shortly
after the station starts, then every few hours, and right after the value is saved. Only image files inside
the ``YYYYMMDD`` folders of the images dir are deleted (:func:`aikensa.results.images.delete_old_images`):
the results DB keeps every row and the MySQL outbox is never touched.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from aikensa.core.events import EventBus
from aikensa.core.paths import AppPaths
from aikensa.domain.station import StorageFile
from aikensa.results.images import delete_old_images, image_usage
from aikensa.runtime.local_settings import load_storage, save_storage

log = logging.getLogger(__name__)

FIRST_RUN_DELAY_S = 30.0  # after start: let the cameras and the first inspection go first
RUN_EVERY_S = 6 * 3600.0  # a day folder becomes old at midnight; a few hours late is fine


class ImageRetention:
    def __init__(
        self, paths: AppPaths, station_id: str, station_days: int, images_root: Path, bus: EventBus
    ) -> None:
        self.paths = paths
        self.station_id = station_id
        self.station_days = station_days
        self.images_root = images_root
        self.bus = bus
        self.last_run: dict[str, Any] | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._run_lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # -- settings ----------------------------------------------------------------------------------
    def keep_days(self) -> tuple[int, bool]:
        """(days, set on this PC)."""
        local = load_storage(self.paths, self.station_id)
        mine = local.keep_images_days if local else None
        return (self.station_days if mine is None else mine), mine is not None

    def settings(self, with_usage: bool = True) -> dict[str, Any]:
        days, local = self.keep_days()
        out: dict[str, Any] = {
            "keep_images_days": days,
            "station_keep_images_days": self.station_days,
            "local": local,
            "images_dir": str(self.images_root),
            "last_cleanup": self.last_run,
        }
        if with_usage:
            out["usage"] = asdict(image_usage(self.images_root))
        return out

    def set_keep_days(self, days: int | None) -> dict[str, Any]:
        """Save on this PC (None = the station file's value); the cleanup runs at once in the background."""
        save_storage(self.paths, self.station_id, StorageFile(keep_images_days=days))
        self._wake.set()
        return self.settings()

    # -- cleanup -----------------------------------------------------------------------------------
    def run_once(self) -> dict[str, Any]:
        """Delete the images older than the retention now (one run at a time)."""
        days, _ = self.keep_days()
        with self._run_lock:
            res = delete_old_images(self.images_root, days)
        self.last_run = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "keep_images_days": days,
            "deleted_files": res.deleted_files,
            "freed_bytes": res.freed_bytes,
            "days": res.days,
            "failed": res.failed,
        }
        if res.deleted_files or res.failed:
            self.bus.publish("images.cleanup", **self.last_run)
        return self.last_run

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="image_retention", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._thread = None

    def _loop(self) -> None:
        delay = FIRST_RUN_DELAY_S
        while not self._stop.is_set():
            self._wake.wait(delay)
            self._wake.clear()
            if self._stop.is_set():
                return
            try:
                self.run_once()
            except Exception:  # never let the thread die: try again at the next run
                log.exception("image cleanup failed")
            delay = RUN_EVERY_S
