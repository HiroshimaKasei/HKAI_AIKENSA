"""画像の共有: one background thread per PC that sends this station's images and, on the collecting PC, takes
every station's images and deletes the old ones in the shared place.

Sending never holds up an inspection: it reads the results DB (its own read-only connection), picks the
inspections to send (every NG / RECHECK, and ``percent`` % of the others, picked the same way after every
restart), and sends a few files at a time, only while no inspection runs. It starts with the inspections made
after it was first switched on (no backlog), skips images older than ``keep_days`` and images the PC has
deleted already. Nothing is sent twice: the last inspection handled is kept in data/image_share/state.yaml.

The collecting PC (the publishing PC unless chosen otherwise) reads the list of files every 30 minutes,
deletes the days older than ``keep_days`` there (only it deletes: a deleted file cannot be brought back) and
downloads the new files into data/collected_images/<station>/<YYYYMMDD>/<part>/.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import threading
import time
import zlib
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from aikensa.core import secrets
from aikensa.core.events import EventBus
from aikensa.core.paths import AppPaths
from aikensa.image_share import settings as cfg
from aikensa.image_share.settings import ShareError, ShareSettings
from aikensa.image_share.targets import RemoteFile, Target, open_target
from aikensa.model_updates import settings as model_cfg
from aikensa.model_updates.release import UpdateError
from aikensa.model_updates.sources import is_repo, normalise
from aikensa.results.store import ResultStore

log = logging.getLogger(__name__)

FIRST_SEND_S = 60.0  # after the start: the cameras and the first inspection go first
SEND_EVERY_S = 60.0
FIRST_COLLECT_S = 120.0
COLLECT_EVERY_S = 30 * 60.0
RETRY_S = (300.0, 900.0, 1800.0)  # after an error: 5, 15, then every 30 minutes
FILES_PER_SEND = 10  # a few files at a time, each time only while no inspection runs
FILES_PER_DOWNLOAD = 50
MIN_FREE_BYTES = 5 * 1024**3  # the collecting PC stops downloading below 5 GB free
BUCKET_NAME = "aikensa-images"  # next to the model repository: <owner>/aikensa-images
_DAY = re.compile(r"^\d{8}$")
_SAFE = re.compile(r"[^\w.-]+", re.ASCII)


def picked(station: str, row_id: int, ts: str, status: str, s: ShareSettings) -> bool:
    """Is this inspection sent? The same answer after every restart (no random draw)."""
    if s.always_ng and status in ("NG", "RECHECK"):
        return True
    return zlib.crc32(f"{station}:{row_id}:{ts}".encode()) % 100 < s.percent


def day_of(f: RemoteFile) -> date | None:
    """The day folder of a shared file (``<station>/<YYYYMMDD>/…``), else the day it changed."""
    parts = f.path.split("/")
    if len(parts) > 2 and _DAY.match(parts[1]):
        return datetime.strptime(parts[1], "%Y%m%d").date()
    return f.when.date() if f.when else None


class ImageShare:
    def __init__(
        self,
        paths: AppPaths,
        station_id: str,
        store: ResultStore,
        images_root: Path,
        busy: Callable[[], bool],
        bus: EventBus | None = None,
        api: Callable[[str], Any] | None = None,
    ) -> None:
        self.paths = paths
        self.station = _SAFE.sub("_", station_id) or "station"
        self.store = store
        self.images_root = images_root
        self.busy = busy
        self.bus = bus
        self._api = api  # tests: a fake Hugging Face client
        self._state_file = paths.image_share_dir / "state.yaml"
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next_send = 0.0
        self._next_collect = 0.0
        self._send_errors = 0
        self._collect_now = False
        self.send_state: dict[str, Any] = {"state": "idle", "error": None}
        self.collect_state: dict[str, Any] = {"state": "idle", "error": None}
        self.listing: dict[str, Any] | None = None  # the shared place as last read (collecting PC)

    # -- settings ----------------------------------------------------------------------------------
    def settings(self) -> ShareSettings:
        return cfg.load(self.paths)

    def save_settings(self, new: dict[str, Any], token: str | None) -> None:
        """``token``: None = keep, "" = remove (then the key of モデル更新 is used)."""
        s = self.settings()
        target = new.pop("target", s.target)
        s = s.model_copy(update=new)
        if target is not None and target.strip():
            try:
                s.target = normalise(target)
            except UpdateError as exc:
                raise ShareError(exc.code, str(exc)) from None
        else:
            s.target = None
        if token is not None:
            token = token.strip()
            if any(c.isspace() or not c.isprintable() for c in token):
                raise ShareError("bad_token", "the access key contains a space or a line break")
            s.token = secrets.protect(token) if token else None
        s = ShareSettings.model_validate(s.model_dump())  # the limits of every field again
        cfg.save(self.paths, s)
        self._next_send = self._next_collect = 0.0  # a new place or key: try at once
        self._send_errors = 0
        self._wake.set()

    def _models(self) -> model_cfg.UpdateSettings:
        return model_cfg.load(self.paths)

    def place(self, s: ShareSettings | None = None) -> tuple[str | None, str]:
        """(target, where it comes from: own / models / none)."""
        s = s or self.settings()
        if s.target:
            return s.target, "own"
        src = self._models().source
        if not src:
            return None, "none"
        if is_repo(src):
            return f"{src.split('/')[0]}/{BUCKET_NAME}", "models"
        return str(Path(src) / BUCKET_NAME), "models"

    def collector(self, s: ShareSettings | None = None) -> bool:
        s = s or self.settings()
        return s.collect if s.collect is not None else bool(self._models().signing_key)

    def _target(self, s: ShareSettings) -> Target:
        where, _ = self.place(s)
        if where is None:
            raise ShareError("not_set", "no place set: set it here or on 設定 → モデル更新")
        token = s.key()
        if token is None and is_repo(where):
            try:
                token = self._models().secret("token")
            except UpdateError as exc:
                raise ShareError(exc.code, str(exc)) from None
        return open_target(where, token, self._api)

    # -- state file --------------------------------------------------------------------------------
    def _read_state(self) -> dict[str, Any]:
        try:
            return yaml.safe_load(self._state_file.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return {}

    def _write_state(self, st: dict[str, Any]) -> None:
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._state_file.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(st, sort_keys=False, allow_unicode=True), encoding="utf-8")
        os.replace(tmp, self._state_file)

    # -- sending (every station) -------------------------------------------------------------------
    def _wait_idle(self) -> bool:
        """Until no inspection runs; False = stopping."""
        while self.busy():
            if self._stop.wait(0.5):
                return False
        return not self._stop.is_set()

    def _files_of(self, row: Any, s: ShareSettings) -> list[tuple[Path, str]]:
        out = []
        for col, on in (("image_raw", s.raw), ("image_result", s.result)):
            rel = row[col]
            if on and rel:
                p = self.images_root / rel
                if p.is_file():  # deleted on this PC already: nothing to send
                    out.append((p, f"{self.station}/{Path(rel).as_posix()}"))
        return out

    def send_once(self) -> dict[str, Any]:
        """Send what is waiting (a few files at a time, between inspections)."""
        with self._lock:
            s = self.settings()
            if not s.upload or not (s.raw or s.result):
                self.send_state = {"state": "off", "error": None}
                return self.send_state
            st = self._read_state()
            newest = self.store.last_id()
            last = st.get("last_id")
            if last is None or last > newest:  # first time (no backlog) or another results DB
                last = st["last_id"] = newest
                self._write_state(st)
            target = self._target(s)
            oldest = date.today() - timedelta(days=s.keep_days)
            self.send_state = {"state": "sending", "error": None}
            while not self._stop.is_set():
                rows = self.store.images_after(last, 100)
                if not rows:
                    break
                chunk: list[tuple[Path, str]] = []
                upto = last
                for row in rows:
                    if date.fromisoformat(row["day"]) >= oldest and picked(
                        self.station, row["id"], row["ts"], row["status"], s
                    ):
                        chunk += self._files_of(row, s)
                    upto = row["id"]
                    if len(chunk) >= FILES_PER_SEND:
                        break
                if chunk:
                    if not self._wait_idle():
                        break
                    target.upload(chunk)
                    day = date.today().isoformat()
                    sent = st.setdefault("sent", {})
                    today = sent.setdefault(day, {"files": 0, "bytes": 0})
                    today["files"] += len(chunk)
                    today["bytes"] += sum(p.stat().st_size for p, _ in chunk if p.is_file())
                    for old in [d for d in sent if d < (date.today() - timedelta(days=7)).isoformat()]:
                        del sent[old]
                    st["last_sent_at"] = datetime.now().isoformat(timespec="seconds")
                last = st["last_id"] = upto
                self._write_state(st)
            self.send_state = {"state": "idle", "error": None}
            return self.send_state

    # -- collecting (one PC) -----------------------------------------------------------------------
    def collected_dir(self) -> Path:
        return self.paths.collected_images_dir

    def collect_once(self, *, download: bool | None = None, cleanup: bool | None = None) -> dict[str, Any]:
        """Read the shared place, delete its old days, download what is new here."""
        with self._lock:
            s = self.settings()
            download = s.auto_download if download is None else download
            cleanup = s.cleanup if cleanup is None else cleanup
            target = self._target(s)
            self.collect_state = {"state": "reading", "error": None}
            files = target.files()
            st = self._read_state()
            if cleanup:
                oldest = date.today() - timedelta(days=s.keep_days)
                old = [f for f in files if (d := day_of(f)) is not None and d < oldest]
                if old:
                    self.collect_state = {"state": "deleting", "error": None}
                    target.delete([f.path for f in old])
                    log.info("image share: deleted %d files older than %d days", len(old), s.keep_days)
                gone = {f.path for f in old}
                files = [f for f in files if f.path not in gone]
                st["last_cleanup"] = {
                    "ts": datetime.now().isoformat(timespec="seconds"),
                    "deleted_files": len(old),
                    "freed_bytes": sum(f.size for f in old),
                    "keep_days": s.keep_days,
                }
            root = self.collected_dir()
            new = [
                f
                for f in files
                if not ((root / f.path).is_file() and (root / f.path).stat().st_size == f.size)
            ]
            if download and new:
                self.collect_state = {"state": "downloading", "error": None}
                got = 0
                got_bytes = 0
                for i in range(0, len(new), FILES_PER_DOWNLOAD):
                    part = new[i : i + FILES_PER_DOWNLOAD]
                    root.mkdir(parents=True, exist_ok=True)
                    if shutil.disk_usage(root).free - sum(f.size for f in part) < MIN_FREE_BYTES:
                        self._listed(files, root)
                        st["last_download"] = _download_note(got, got_bytes)
                        self._write_state(st)
                        raise ShareError("disk_full", f"less than 5 GB free on the disk of {root}")
                    if not self._wait_idle():
                        break
                    target.download([(f.path, root / f.path) for f in part])
                    got += len(part)
                    got_bytes += sum(f.size for f in part)
                st["last_download"] = _download_note(got, got_bytes)
            self._write_state(st)
            self._listed(files, root)
            self.collect_state = {"state": "idle", "error": None}
            return self.collect_state

    def _listed(self, files: list[RemoteFile], root: Path) -> None:
        stations: dict[str, dict[str, Any]] = {}
        for f in files:
            name = f.path.split("/")[0]
            x = stations.setdefault(name, {"station": name, "files": 0, "bytes": 0, "here": 0, "days": set()})
            x["files"] += 1
            x["bytes"] += f.size
            x["here"] += (root / f.path).is_file()
            d = day_of(f)
            if d:
                x["days"].add(d.isoformat())
        rows = []
        for x in sorted(stations.values(), key=lambda v: v["station"]):
            days = sorted(x.pop("days"))
            rows.append(
                {**x, "oldest_day": days[0] if days else None, "newest_day": days[-1] if days else None}
            )
        self.listing = {
            "listed_at": datetime.now().isoformat(timespec="seconds"),
            "files": len(files),
            "bytes": sum(f.size for f in files),
            "stations": rows,
        }

    def test(self) -> dict[str, Any]:
        """Can this PC write there? (Writes nothing but what the place needs: a missing bucket is made.)"""
        s = self.settings()
        target = self._target(s)
        target.ensure()
        files = target.files(prefix=f"{self.station}/")
        return {
            "target": target.name,
            "kind": target.kind,
            "files": len(files),
            "bytes": sum(f.size for f in files),
        }

    # -- state for the page ------------------------------------------------------------------------
    def state(self) -> dict[str, Any]:
        s = self.settings()
        where, source = self.place(s)
        st = self._read_state()
        today = st.get("sent", {}).get(date.today().isoformat(), {"files": 0, "bytes": 0})
        last = st.get("last_id")
        waiting = 0 if last is None else self.store.count_after(last)
        models = self._models()
        return {
            "settings": s.model_dump(exclude={"token"}),
            "has_token": bool(s.token),
            "models_has_token": bool(models.token),
            "target": where,
            "target_from": source,
            "kind": None if where is None else ("hf" if is_repo(where) else "folder"),
            "station": self.station,
            "collector": self.collector(s),
            "publisher": bool(models.signing_key),
            "send": {
                **self.send_state,
                "last_sent_at": st.get("last_sent_at"),
                "today_files": today["files"],
                "today_bytes": today["bytes"],
                "waiting": waiting,
            },
            "collect": {
                **self.collect_state,
                "folder": str(self.collected_dir()),
                "last_cleanup": st.get("last_cleanup"),
                "last_download": st.get("last_download"),
                "listing": self.listing,
            },
        }

    # -- thread ------------------------------------------------------------------------------------
    def start(self, first_send_s: float = FIRST_SEND_S, first_collect_s: float = FIRST_COLLECT_S) -> None:
        if self._thread is not None:
            return
        now = time.monotonic()
        self._next_send, self._next_collect = now + first_send_s, now + first_collect_s
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="image-share", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            self._thread = None

    def now(self, collect: bool = False) -> None:
        """Send (and on the collecting PC take / delete) at once, in the background."""
        self._next_send = 0.0
        if collect:
            self._next_collect = 0.0
            self._collect_now = True
        self._wake.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= self._next_send:
                self._send_step()
            if now >= self._next_collect:
                self._collect_step()
            wait = max(0.5, min(self._next_send, self._next_collect) - time.monotonic())
            self._wake.wait(wait)
            self._wake.clear()

    def _send_step(self) -> None:
        try:
            self.send_once()
            self._send_errors = 0
            self._next_send = time.monotonic() + SEND_EVERY_S
        except ShareError as exc:
            self.send_state = {"state": "error", "error": {"code": exc.code, "message": str(exc)}}
            self._next_send = time.monotonic() + RETRY_S[min(self._send_errors, len(RETRY_S) - 1)]
            self._send_errors += 1
            log.warning("image share: sending failed (%s): %s", exc.code, exc)
        except Exception as exc:  # never the end of the thread
            log.exception("image share: sending failed")
            self.send_state = {"state": "error", "error": {"code": "failed", "message": str(exc)}}
            self._next_send = time.monotonic() + RETRY_S[-1]

    def _collect_step(self) -> None:
        self._next_collect = time.monotonic() + COLLECT_EVERY_S
        asked, self._collect_now = self._collect_now, False
        s = self.settings()
        if not self.collector(s) or not (asked or s.auto_download or s.cleanup):
            self.collect_state = {"state": "off", "error": None}
            return
        try:
            self.collect_once(download=True if asked else None)
        except ShareError as exc:
            self.collect_state = {"state": "error", "error": {"code": exc.code, "message": str(exc)}}
            log.warning("image share: collecting failed (%s): %s", exc.code, exc)
        except Exception as exc:
            log.exception("image share: collecting failed")
            self.collect_state = {"state": "error", "error": {"code": "failed", "message": str(exc)}}


def _download_note(files: int, size: int) -> dict[str, Any]:
    return {"ts": datetime.now().isoformat(timespec="seconds"), "files": files, "bytes": size}
