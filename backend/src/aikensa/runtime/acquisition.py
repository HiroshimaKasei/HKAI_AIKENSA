"""データ収集 (data acquisition): save camera images only, no inspection, for training new models.

A capture saves one shot into ``<root>/<folder>/``:

* ``cameras`` - the raw frame of every camera (``<time>_cam1.png``, ``<time>_cam2.png``), as captured (BGR,
  turned 180° when the camera is set so), before lens correction;
* ``merged``  - the two cameras merged on the calibrated canvas (needs a calibration profile);
* ``part``    - the image a part's models see: the merged canvas cut to the part's region (local crop
  included).

``root`` defaults to ``data/datasets`` and can be any folder of this PC (e.g. a USB drive or a network share);
it is saved per PC in ``data/settings/<station>/acquisition.yaml``. Nothing is written to the results DB, the
counters or MySQL.

While the page is open it can **arm** the PLC button: the inspect button then captures instead of inspecting.
The arming is a lease that the page renews; when the page closes (or the network drops) it runs out within
``ARM_LEASE_S`` and the button inspects again, so a forgotten page can never stop production.
"""

from __future__ import annotations

import logging
import os
import re
import string
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import yaml

from aikensa.domain.acquisition import AcquisitionSettings
from aikensa.engine.part_image import make_part_image
from aikensa.imageio import imwrite
from aikensa.runtime.local_settings import settings_dir

if TYPE_CHECKING:
    from aikensa.runtime.station import StationRuntime

log = logging.getLogger(__name__)

ARM_LEASE_S = 20.0
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp")
_BAD = re.compile(r'[<>:"|?*\x00-\x1f]')


class AcquisitionError(RuntimeError):
    pass


def check_folder(folder: str) -> str:
    """A relative sub-folder: no drive, no '..', no characters Windows refuses."""
    f = folder.strip().replace("\\", "/").strip("/")
    parts = [p.strip() for p in f.split("/")]
    if not f or any(p in ("", ".", "..") for p in parts) or _BAD.search(f):
        raise AcquisitionError(f"invalid folder name: {folder!r}")
    return "/".join(parts)


def check_prefix(prefix: str) -> str:
    if _BAD.search(prefix) or "/" in prefix or "\\" in prefix:
        raise AcquisitionError(f"invalid file name prefix: {prefix!r}")
    return prefix.strip()


def drives() -> list[str]:
    """The drive roots of this PC (C:\\, D:\\ ...; '/' elsewhere), without touching the drives themselves."""
    if sys.platform != "win32":
        return ["/"]
    import ctypes

    mask = ctypes.windll.kernel32.GetLogicalDrives()  # type: ignore[attr-defined]
    return [f"{d}:\\" for i, d in enumerate(string.ascii_uppercase) if mask >> i & 1]


def browse(path: str | None, limit: int = 1000) -> dict[str, Any]:
    """The 参照 (browse) dialog for the base folder: the sub-folders of one folder of this PC (the station
    saves the images, so it is the station's disks the operator picks from, also from a LAN PC). Folder
    names only, never files. No path = the drives; a folder not made yet (the default data/datasets before
    the first capture) opens its nearest existing parent."""
    if not path or not path.strip():
        return {"path": None, "parent": None, "dirs": drives()}
    p = Path(path.strip())
    if not p.is_absolute():
        raise AcquisitionError(f"not a full path: {path}")
    while not p.is_dir() and p.parent != p:
        p = p.parent
    if not p.is_dir():
        raise AcquisitionError(f"no such folder: {path}")
    try:
        names = sorted(
            (e.name for e in os.scandir(p) if e.is_dir(follow_symlinks=False) and e.name[0] not in ".$"),
            key=str.lower,
        )
    except OSError as exc:
        raise AcquisitionError(f"cannot open {p}: {exc.strerror or exc}") from None
    parent = p.parent if p.parent != p else None
    return {"path": str(p), "parent": str(parent) if parent else "", "dirs": names[:limit]}


class AcquisitionService:
    def __init__(self, rt: StationRuntime) -> None:
        self.rt = rt
        self._lock = threading.Lock()
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="acquire")
        self._armed_until = 0.0
        self._busy = False
        self.count = 0  # captures since start (shown on the page)

    # -- settings --------------------------------------------------------------------------------
    @property
    def default_root(self) -> Path:
        return self.rt.paths.data_dir / "datasets"

    def _file(self) -> Path:
        return settings_dir(self.rt.paths, self.rt.config.id) / "acquisition.yaml"

    def settings(self) -> AcquisitionSettings:
        s = AcquisitionSettings()
        f = self._file()
        if f.is_file():
            try:
                s = AcquisitionSettings.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
            except ValueError as exc:
                log.error("ignoring %s: %s", f, exc)
        if s.part is None:  # no part chosen here yet: the part selected for inspection on this PC
            production = getattr(self.rt, "production", None)
            if production is not None and production.part:
                s = s.model_copy(update={"part": production.part})
        return s

    def save_settings(self, s: AcquisitionSettings) -> AcquisitionSettings:
        s = s.model_copy(update={"folder": check_folder(s.folder), "prefix": check_prefix(s.prefix)})
        raw = (s.root or "").strip()
        if not raw:
            s = s.model_copy(update={"root": None})
        elif not Path(raw).is_absolute():
            raise AcquisitionError(f"the base folder must be a full path (e.g. D:\\datasets): {raw}")
        else:
            s = s.model_copy(update={"root": str(Path(raw))})
        unknown = [c for c in s.cameras if c not in self._camera_ids()]
        if unknown:
            raise AcquisitionError(f"unknown camera(s): {', '.join(unknown)}")
        f = self._file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        body = yaml.safe_dump(s.model_dump(mode="json"), sort_keys=False, allow_unicode=True)
        tmp.write_text(body, encoding="utf-8")
        tmp.replace(f)
        return s

    def _camera_ids(self) -> list[str]:
        return [c.id for c in self.rt.config.cameras]

    def root(self, s: AcquisitionSettings | None = None) -> Path:
        s = s or self.settings()
        return Path(s.root) if s.root else self.default_root

    def target(self, s: AcquisitionSettings | None = None) -> Path:
        s = s or self.settings()
        return self.root(s) / check_folder(s.folder)

    # -- arming the PLC button -------------------------------------------------------------------
    def arm(self, on: bool) -> float:
        """Arm (renew the lease) or disarm the PLC button. Returns the seconds left."""
        with self._lock:
            self._armed_until = time.monotonic() + ARM_LEASE_S if on else 0.0
        self.rt.bus.publish("acquisition.armed", armed=on)
        return self.armed_left()

    def armed_left(self) -> float:
        return max(0.0, self._armed_until - time.monotonic())

    def armed(self) -> bool:
        return self.armed_left() > 0

    # -- capture ---------------------------------------------------------------------------------
    def trigger(self, source: str) -> tuple[bool, str | None]:
        """A capture from the PLC button (runs in the background)."""
        with self._lock:
            if self._busy:
                return False, "busy"
            self._busy = True
        self._worker.submit(self._run, source)
        return True, None

    def _run(self, source: str) -> None:
        try:
            self.capture(source, locked=True)
        except Exception as exc:
            log.warning("capture failed: %s", exc)
            self.rt.bus.publish("acquisition.error", source=source, message=f"{exc}")

    def capture(self, source: str = "ui", locked: bool = False) -> dict[str, Any]:
        """Take one shot now and save it. Returns the saved files (relative to the target folder)."""
        if not locked:
            with self._lock:
                if self._busy:
                    raise AcquisitionError("a capture is already running")
                self._busy = True
        try:
            s = self.settings()
            images = self._images(s)
            folder = self.target(s)
            folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
            ext = "jpg" if s.format == "jpg" else "png"
            saved: list[str] = []
            for suffix, img in images:
                name = f"{s.prefix}{stamp}_{suffix}.{ext}"
                params = [1, int(s.jpeg_quality)] if ext == "jpg" else None  # cv2.IMWRITE_JPEG_QUALITY = 1
                imwrite(folder / name, img, params)
                saved.append(name)
            self.count += 1
            out = {
                "folder": str(folder),
                "files": saved,
                "size": [int(images[0][1].shape[1]), int(images[0][1].shape[0])],
                "total": count_images(folder),
                "source": source,
            }
            self.rt.bus.publish("acquisition.captured", **out)
            log.info("captured %s into %s", saved, folder)
            return out
        finally:
            with self._lock:
                self._busy = False

    def _images(self, s: AcquisitionSettings) -> list[tuple[str, np.ndarray]]:
        if s.source == "cameras":
            ids = s.cameras or self._camera_ids()
            frames = self.rt.frames(ids)
            out = [(cam, img) for cam, img in frames.items() if img is not None]
            if missing := [cam for cam, img in frames.items() if img is None]:
                raise AcquisitionError(f"no frame from {', '.join(missing)}")
            return out
        if s.source == "merged":
            canvas, missing = self.rt.calibration.merge(s.profile, 1.0, fresh=True)
            if missing:
                raise AcquisitionError(f"no frame from {', '.join(missing)}")
            return [("merged", canvas)]
        if s.source == "layout":
            return self._layout_images()
        if not s.part:
            raise AcquisitionError("choose the part whose image region is saved")
        recipe = self.rt.inspector.recipe(s.part)
        profile = recipe.image.calibration_profile
        canvas, missing = self.rt.calibration.merge(profile, 1.0, fresh=True, part=s.part)
        if missing:
            raise AcquisitionError(f"no frame from {', '.join(missing)}")
        return [(_file_part(s.part), make_part_image(canvas, recipe.image))]

    def _layout_images(self) -> list[tuple[str, np.ndarray]]:
        """One picture per position, cut as the inspection cuts it. A position whose sensor sees no part is
        left out."""
        prod = self.rt.production
        if prod.layout is None:
            raise AcquisitionError("select an inspection layout first")
        seen = self.rt.dio.positions_present()
        todo = [(no, p) for no, p in prod.layout.numbered() if seen.get(no) is not False]
        if not todo:
            raise AcquisitionError("no part is at any position (sensors)")
        recipes = {p.part: self.rt.inspector.recipe(p.part) for _, p in todo}
        images = prod.capture_layout(todo, recipes)
        return [(f"P{no}_{_file_part(p.part)}", images[no]) for no, p in todo]

    # -- the folder ------------------------------------------------------------------------------
    def recent(self, limit: int = 24) -> list[dict[str, Any]]:
        folder = self.target()
        if not folder.is_dir():
            return []
        files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXT]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return [
            {"name": p.name, "bytes": p.stat().st_size, "time": datetime.fromtimestamp(p.stat().st_mtime)}
            for p in files[:limit]
        ]

    def image_path(self, name: str) -> Path:
        """A file of the current folder (the name only: nothing outside the folder can be read)."""
        bad = not name or "/" in name or "\\" in name or ":" in name or name in (".", "..")
        if bad or Path(name).suffix.lower() not in IMAGE_EXT:
            raise AcquisitionError(f"invalid image name: {name!r}")
        p = self.target() / name
        if not p.is_file():
            raise KeyError(name)
        return p

    def subfolders(self) -> list[dict[str, Any]]:
        """Folders under the base folder that hold images (two levels), with their image counts."""
        root = self.root()
        if not root.is_dir():
            return []
        out = []
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            for sub in [d, *sorted(p for p in d.iterdir() if p.is_dir())]:
                n = count_images(sub)
                if n or sub == d:
                    out.append({"folder": sub.relative_to(root).as_posix(), "images": n})
        return out

    def close(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)


def _file_part(recipe_id: str) -> str:
    return re.sub(r"[^0-9A-Za-z_.-]+", "-", recipe_id).strip("-")


def count_images(folder: Path) -> int:
    if not folder.is_dir():
        return 0
    return sum(1 for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXT)
