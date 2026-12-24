"""Calibration files under ``data/calibration`` (per machine, never in git).

```
data/calibration/<station_id>/       one folder per station (a PC may run several, e.g. lab + dev)
  intrinsics/<camera_id>.yaml        current lens calibration per camera
  homography/<profile>.yaml          current homographies of all cameras for one profile
  history/<kind>-<name>-<id>.yaml    every replaced version (nothing is ever overwritten silently)
  views/<camera_id>/<session>/       intrinsic-board views captured by the wizard (PNG)
  frames/                            frames the homographies were computed from (PNG)
  parts/<recipe>.yaml                manual per-part merge adjustment ('/' in the recipe id -> '__')
```
"""

from __future__ import annotations

import re
import shutil
import time
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import BaseModel

from aikensa.core.files import replace_file
from aikensa.domain.calibration import HomographyProfile, IntrinsicsRecord, PartAdjust
from aikensa.inference.registry import settled

_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def new_id(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime("%Y%m%d-%H%M%S-%f")[:-3]


def check_name(name: str, what: str = "name") -> str:
    if not _NAME.match(name):
        raise ValueError(f"invalid {what} '{name}' (letters, digits, _ and - only)")
    return name


class CalibrationStore:
    def __init__(self, root: Path, data_dir: Path | None = None) -> None:
        self.root = root
        self.data_dir = data_dir or root.parent
        self._parsed: dict[Path, tuple[tuple[int, int], dict]] = {}  # file -> (mtime, size), its content

    @classmethod
    def for_station(cls, calibration_dir: Path, station_id: str) -> CalibrationStore:
        return cls(calibration_dir / check_name(station_id, "station id"), calibration_dir.parent)

    # -- locations -------------------------------------------------------------------------------
    @property
    def history_dir(self) -> Path:
        return self.root / "history"

    @property
    def frames_dir(self) -> Path:
        return self.root / "frames"

    def intrinsics_path(self, camera_id: str) -> Path:
        return self.root / "intrinsics" / f"{check_name(camera_id, 'camera id')}.yaml"

    def profile_path(self, name: str) -> Path:
        return self.root / "homography" / f"{check_name(name, 'profile name')}.yaml"

    def part_adjust_path(self, recipe_id: str) -> Path:
        return self.root / "parts" / f"{check_name(recipe_id.replace('/', '__'), 'recipe id')}.yaml"

    def views_dir(self, camera_id: str, session: str) -> Path:
        return self.root / "views" / check_name(camera_id, "camera id") / session

    def relative(self, p: Path) -> str:
        """Path relative to the data dir, for records."""
        try:
            return p.relative_to(self.data_dir).as_posix()
        except ValueError:
            return str(p)

    # -- io --------------------------------------------------------------------------------------
    def _write(self, path: Path, model: BaseModel, kind: str, name: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            self.history_dir.mkdir(parents=True, exist_ok=True)
            stamp = new_id(datetime.fromtimestamp(path.stat().st_mtime))
            shutil.copy2(path, self.history_dir / f"{kind}-{name}-{stamp}.yaml")
        tmp = path.with_suffix(".tmp")
        text = yaml.safe_dump(model.model_dump(mode="json"), sort_keys=False, allow_unicode=True)
        tmp.write_text(text, encoding="utf-8")
        replace_file(
            tmp, path
        )  # the live views read it all the time: it is never missing and never half written

    def _read(self, path: Path) -> dict | None:
        """A file's content, parsed once per change: every live picture and every press asks for it, and the
        homographies of 4 cameras with their board corners took 0.37 s to parse. Never change what it returns
        (the models made from it are copies)."""
        now = time.time_ns()
        try:
            st = path.stat()
        except FileNotFoundError:
            self._parsed.pop(path, None)
            return None
        stamp = (st.st_mtime_ns, st.st_size)
        known = self._parsed.get(path)
        if known is not None and known[0] == stamp:
            return known[1]
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if settled(st.st_mtime_ns, now):  # a fresh stamp is read again: a rewrite could keep it
            self._parsed[path] = (stamp, raw)
        else:
            self._parsed.pop(path, None)
        return raw

    def stamp(self, profile: str, cameras: list[str], part: str | None) -> tuple[tuple[int, int] | None, ...]:
        """Changes whenever a file changes that decides where these cameras look on the profile's canvas."""

        def one(path: Path) -> tuple[int, int] | None:
            try:
                st = path.stat()
            except FileNotFoundError:
                return None
            return st.st_mtime_ns, st.st_size

        files = [self.profile_path(profile), *(self.intrinsics_path(c) for c in cameras)]
        if part is not None:
            files.append(self.part_adjust_path(part))
        return tuple(one(f) for f in files)

    def load_intrinsics(self, camera_id: str) -> IntrinsicsRecord | None:
        raw = self._read(self.intrinsics_path(camera_id))
        return None if raw is None else IntrinsicsRecord.model_validate(raw)

    def save_intrinsics(self, rec: IntrinsicsRecord) -> Path:
        path = self.intrinsics_path(rec.camera_id)
        self._write(path, rec, "intrinsics", rec.camera_id)
        return path

    def load_profile(self, name: str) -> HomographyProfile | None:
        raw = self._read(self.profile_path(name))
        return None if raw is None else HomographyProfile.model_validate(raw)

    def save_profile(self, profile: HomographyProfile) -> Path:
        path = self.profile_path(profile.name)
        self._write(path, profile, "homography", profile.name)
        return path

    def archive_intrinsics(self, camera_id: str) -> None:
        """Move a camera's lens record to history (it belongs to a camera no longer at this position)."""
        path = self.intrinsics_path(camera_id)
        if path.exists():
            self.history_dir.mkdir(parents=True, exist_ok=True)
            stamp = new_id(datetime.fromtimestamp(path.stat().st_mtime))
            replace_file(path, self.history_dir / f"intrinsics-{camera_id}-{stamp}.yaml")

    def list_part_adjusts(self) -> list[PartAdjust]:
        d = self.root / "parts"
        return (
            [PartAdjust.model_validate(self._read(f)) for f in sorted(d.glob("*.yaml"))] if d.is_dir() else []
        )

    def load_part_adjust(self, recipe_id: str) -> PartAdjust | None:
        raw = self._read(self.part_adjust_path(recipe_id))
        return None if raw is None else PartAdjust.model_validate(raw)

    def save_part_adjust(self, adj: PartAdjust) -> Path:
        path = self.part_adjust_path(adj.recipe_id)
        self._write(path, adj, "part", adj.recipe_id.replace("/", "__"))
        return path

    def list_profiles(self) -> list[str]:
        d = self.root / "homography"
        return sorted(p.stem for p in d.glob("*.yaml")) if d.is_dir() else []
