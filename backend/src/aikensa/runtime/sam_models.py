"""SAM 2 on this PC (設定 → SAM 2): which SAM 2 model the parts use, downloaded by the program itself.

A part that outlines with SAM (step ``sam_refine``) has a model slot of task ``sam`` (e.g. the 日常点検 gauge:
``sam: {alias: DAILY_CHECK/sam@current, task: sam}``). The chosen model (``data/settings/sam.yaml``, the
whole PC: models are machine-wide) is downloaded from the sources of ``config/models/sam2.yaml``
(:mod:`aikensa.inference.sam_download`), stored in the model registry like any checkpoint and linked to
those slots' aliases (the earlier target stays in the alias history: Models page → rollback).

* 適用 on the Settings page links the chosen model to EVERY sam slot (downloaded first when missing).
* At the start (``auto_download``, default on) the program does the same for slots that have no model
  yet - a slot linked by hand is never changed by the automatic run.
* A failed download is an error on the Settings page and in the log; nothing is linked then and the part
  stays NG / not ready (its model is missing) - never inspected without SAM.

The box expansion before SAM (``margin_px`` / ``margin`` of each sam_refine step) belongs to the part and
lives in the part file (engine/inference_settings.py); the Settings page lists it for every part.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from aikensa.core.events import EventBus
from aikensa.core.paths import AppPaths
from aikensa.inference.sam_download import (
    SamCancelled,
    SamCatalog,
    SamDownloadError,
    download,
    load_catalog,
    verify_weights,
)

log = logging.getLogger(__name__)

SOURCE_PREFIX = "SAM 2 download"  # registry source of a downloaded model: "SAM 2 download <id>: <url>"
FIRST_RUN_DELAY_S = 20.0  # after the start: cameras and the first inspection go first


class SamSettingsFile(BaseModel):
    model: str | None = None  # catalogue id; None = the catalogue's default
    auto_download: bool = True
    updated_at: datetime | None = None


def settings_file(paths: AppPaths) -> Path:
    return paths.settings_dir / "sam.yaml"


def sam_catalog_file(paths: AppPaths) -> Path:
    return paths.models_config_dir / "sam2.yaml"


class SamModels:
    def __init__(
        self,
        paths: AppPaths,
        library: Any,
        registry: Any,
        bus: EventBus | None = None,
        verify: Callable[[Path, str], None] | None = None,
    ) -> None:
        self.paths = paths
        self.verify = verify or verify_weights  # tests: weights that are not a real SAM 2
        self.library = library
        self.registry = registry
        self.bus = bus
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._stop = threading.Event()
        self.job: dict[str, Any] = {"state": "idle"}

    # -- settings -------------------------------------------------------------------------------------
    def catalog(self) -> SamCatalog:
        return load_catalog(sam_catalog_file(self.paths))

    def load_settings(self) -> SamSettingsFile:
        f = settings_file(self.paths)
        if not f.is_file():
            return SamSettingsFile()
        try:
            return SamSettingsFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
        except ValueError as exc:
            log.error("ignoring %s: %s", f, exc)
            return SamSettingsFile()

    def chosen(self) -> str:
        cat = self.catalog()
        mine = self.load_settings().model
        return mine if mine in cat.models else cat.default

    def save_settings(self, model: str | None, auto_download: bool) -> None:
        if model is not None and model not in self.catalog().models:
            raise ValueError(f"unknown SAM 2 model '{model}'")
        f = settings_file(self.paths)
        f.parent.mkdir(parents=True, exist_ok=True)
        body = SamSettingsFile(
            model=model, auto_download=auto_download, updated_at=datetime.now().replace(microsecond=0)
        )
        tmp = f.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(body.model_dump(mode="json"), sort_keys=False), encoding="utf-8")
        os.replace(tmp, f)

    # -- what the parts need --------------------------------------------------------------------------
    def slots(self) -> list[dict[str, Any]]:
        """Every SAM model slot of this PC's parts, one entry per alias: the recipes using it and the
        model it points at now (None = no model yet)."""
        by_alias: dict[str, dict[str, Any]] = {}
        for pf in self.library.files().values():
            for rid in pf.recipe_ids():
                try:
                    r = pf.resolve(rid.partition("/")[2] or None)
                except Exception:  # an invalid part is reported on its own page
                    continue
                for name, ref in r.models.items():
                    if ref.task != "sam" or not ref.alias:
                        continue
                    s = by_alias.setdefault(ref.alias, {"alias": ref.alias, "slot": name, "recipes": []})
                    s["recipes"].append(rid)
        downloaded = {sha: mid for mid, sha in self.downloaded().items()}
        for s in by_alias.values():
            try:
                e = self.registry.resolve_alias(s["alias"])
                s.update(sha256=e.sha256, file=e.file, model=downloaded.get(e.sha256))
            except KeyError:
                s.update(sha256=None, file=None, model=None)
        return sorted(by_alias.values(), key=lambda s: s["alias"])

    def downloaded(self) -> dict[str, str]:
        """Catalogue id -> SHA-256 of the models this program downloaded (still in the registry)."""
        out: dict[str, str] = {}
        for e in self.registry.entries():
            src = e.source or ""
            if src.startswith(SOURCE_PREFIX + " ") and ":" in src:
                mid = src[len(SOURCE_PREFIX) + 1 :].partition(":")[0]
                if (self.paths.models_dir / e.file).is_file():
                    out[mid] = e.sha256
        return out

    def state(self) -> dict[str, Any]:
        cat = self.catalog()
        s = self.load_settings()
        have = self.downloaded()
        return {
            "model": self.chosen(),
            "default": cat.default,
            "auto_download": s.auto_download,
            "models": [
                {
                    "id": mid,
                    "label": o.label,
                    "file": o.file,
                    "size_mb": o.size_mb,
                    "sources": o.sources,
                    "downloaded": mid in have,
                }
                for mid, o in cat.models.items()
            ],
            "slots": self.slots(),
            "job": dict(self.job),
        }

    # -- download + link ------------------------------------------------------------------------------
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def apply(
        self, model: str | None = None, only_missing: bool = False, wait: bool = False
    ) -> dict[str, Any]:
        """Download ``model`` (default: the chosen one) unless it is there, then link it to the SAM slots
        (``only_missing``: only slots without a model). Runs in the background; ``wait`` = until done."""
        mid = model or self.chosen()
        if mid not in self.catalog().models:
            raise ValueError(f"unknown SAM 2 model '{mid}'")
        with self._lock:
            if self.busy():
                raise RuntimeError("a SAM 2 download is already running")
            self._cancel.clear()
            self.job = {"state": "running", "model": mid, "bytes": 0, "total": None, "url": None,
                        "error": None, "linked": [], "started_at": _now(), "finished_at": None}  # fmt: skip
            self._thread = threading.Thread(
                target=self._run, args=(mid, only_missing), name="sam_download", daemon=True
            )
            self._thread.start()
        if wait:
            self._thread.join()
        return self.state()

    def cancel(self) -> None:
        self._cancel.set()

    def _progress(self, got: int, total: int | None, url: str) -> None:
        self.job.update(bytes=got, total=total, url=url)

    def _run(self, mid: str, only_missing: bool) -> None:
        try:
            sha = self.downloaded().get(mid) or self._download(mid)
            linked = []
            for s in self.slots():
                if only_missing and s["sha256"]:
                    continue
                if s["sha256"] != sha:
                    self.registry.set_alias(s["alias"], sha, f"SAM 2: {mid} (設定 → SAM 2)")
                    log.info("SAM 2 model %s linked to %s", mid, s["alias"])
                linked.append(s["alias"])
            self.job.update(state="done", linked=linked, finished_at=_now())
        except SamCancelled:
            self.job.update(state="cancelled", finished_at=_now())
        except Exception as exc:
            log.error("SAM 2 model %s: %s", mid, exc)
            self.job.update(state="error", error=str(exc), finished_at=_now())
        if self.bus is not None:
            self.bus.publish("models.sam", **self.job)

    def _download(self, mid: str) -> str:
        opt = self.catalog().models[mid]
        work = self.paths.models_dir / "downloads"
        path, url = download(opt, work, self._progress, self._cancel, verify=self.verify)
        try:
            e = self.registry.add(path, source=f"{SOURCE_PREFIX} {mid}: {url}", name=opt.file)
        finally:
            path.unlink(missing_ok=True)
        return str(e.sha256)

    # -- at the start ---------------------------------------------------------------------------------
    def missing(self) -> list[str]:
        return [s["alias"] for s in self.slots() if not s["sha256"]]

    def start(self, delay_s: float = FIRST_RUN_DELAY_S) -> None:
        """With ``auto_download``: after ``delay_s``, give the SAM slots without a model the chosen model."""
        if not self.load_settings().auto_download:
            return
        self._stop.clear()

        def later() -> None:
            if self._stop.wait(delay_s):
                return
            try:
                if self.missing() and not self.busy():
                    log.info("SAM 2: parts need a SAM model (%s): downloading", ", ".join(self.missing()))
                    self.apply(only_missing=True)
            except (SamDownloadError, ValueError, RuntimeError, FileNotFoundError) as exc:
                log.error("SAM 2 automatic download: %s", exc)

        threading.Thread(target=later, name="sam_auto", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        self._cancel.set()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")
