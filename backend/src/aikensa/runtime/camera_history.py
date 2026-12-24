"""Earlier camera configurations of this PC: the cameras and camera sets as they were before a change, so
that 設定 → カメラ can put them back exactly (names of the sets, boards, canvases). Parts and calibrations are
kept by set name and camera, so they work again as before.

``data/settings/<station>/camera_layouts.yaml``, the newest first; written when a change is saved."""

from __future__ import annotations

import io
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError
from ruamel.yaml import YAML

from aikensa.core.files import replace_file
from aikensa.core.paths import AppPaths
from aikensa.domain.station import StationConfig
from aikensa.runtime import pc_station as pcs

log = logging.getLogger(__name__)
KEEP = 5


class Earlier(BaseModel):
    saved_at: datetime  # when it was replaced; names it
    template: str | None = None  # the kind of machine it belongs to
    cameras: list[dict[str, Any]]
    calibration: dict[str, Any] | None = None

    @property
    def id(self) -> str:
        return self.saved_at.strftime("%Y%m%d-%H%M%S-%f")


def _file(paths: AppPaths, station_id: str) -> Path:
    return paths.settings_dir / station_id / "camera_layouts.yaml"


def _read(paths: AppPaths, station_id: str) -> list[Earlier]:
    f = _file(paths, station_id)
    if not f.is_file():
        return []
    try:
        return [Earlier.model_validate(x) for x in yaml.safe_load(f.read_text(encoding="utf-8")) or []]
    except (ValidationError, yaml.YAMLError, TypeError, OSError):
        log.exception("%s cannot be read: the earlier camera configurations are not offered", f)
        return []


def _raw(paths: AppPaths) -> dict[str, Any]:
    return dict(yaml.safe_load(paths.pc_station_file.read_text(encoding="utf-8")))


def _with(raw: dict[str, Any], e: Earlier) -> StationConfig:
    body = {k: v for k, v in raw.items() if k not in ("cameras", "calibration", "cameras_decided")}
    if e.calibration:
        body["calibration"] = e.calibration
    return StationConfig.model_validate({**body, "cameras": e.cameras})


def _key(cfg: StationConfig) -> tuple[object, ...]:
    """What counts as another configuration: names shown on the screens do not."""
    cal = cfg.calibration
    sets = [(n, cfg.set_camera_ids(n), cal.canvas_of(n), cal.board_of(n)) for n in cal.profile_names]
    return [(c.id, c.driver) for c in cfg.cameras], sets


def earlier(paths: AppPaths) -> list[tuple[Earlier, StationConfig]]:
    """The configurations that can be put back, the newest first (never the one the PC has now)."""
    now = pcs.read_pc_station(paths)
    if now is None:
        return []
    raw, out = _raw(paths), []
    for e in _read(paths, now.id):
        if e.template != now.template:
            continue
        try:
            cfg = _with(raw, e)
        except ValidationError:  # written by another version of the program
            log.warning("earlier camera configuration %s does not fit this program", e.id)
            continue
        if _key(cfg) != _key(now):
            out.append((e, cfg))
    return out


def remember(paths: AppPaths, new: StationConfig) -> None:
    """Keeps the configuration in the station file before ``new`` is written over it. One nobody chose (a new
    PC) and one that differs in names only are not kept."""
    now = pcs.read_pc_station(paths)
    if now is None or not now.cameras_decided or _key(now) == _key(new):
        return
    raw = _raw(paths)
    entry = Earlier(
        saved_at=datetime.now(),
        template=now.template,
        cameras=raw["cameras"],
        calibration=raw.get("calibration"),
    )
    keep = [entry]
    for e in _read(paths, now.id):
        try:
            if _key(_with(raw, e)) != _key(now):
                keep.append(e)
        except ValidationError:
            continue
    f = _file(paths, now.id)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    rows = [e.model_dump(mode="json") for e in keep[:KEEP]]
    tmp.write_text(yaml.safe_dump(rows, allow_unicode=True, sort_keys=False), encoding="utf-8")
    replace_file(tmp, f)


def plan(paths: AppPaths, entry_id: str) -> tuple[str, StationConfig]:
    """The station file with an earlier configuration put back. Nothing is written."""
    e = next((e for e, _ in earlier(paths) if e.id == entry_id), None)
    if e is None:
        raise ValueError("this earlier camera configuration is not kept any more")
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096
    doc = y.load(paths.pc_station_file.read_text(encoding="utf-8"))
    doc.pop("cameras_decided", None)
    doc["cameras"] = e.cameras
    if e.calibration:
        doc["calibration"] = e.calibration
    else:
        doc.pop("calibration", None)
    out = io.StringIO()
    y.dump(doc, out)
    text = out.getvalue()
    return text, StationConfig.model_validate(yaml.safe_load(text))
