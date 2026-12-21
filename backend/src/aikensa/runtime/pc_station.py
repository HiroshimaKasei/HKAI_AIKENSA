"""This PC's own station (docs/WORKFLOW_DESIGN.md §6.3).

Every PC has one station of its own in ``data/station/station.yaml`` (not in git). It is made the first time
AIKENSA starts, from a kind of machine in ``config/station_templates/`` (or adopted from an old hand-written
``config/stations/<id>.yaml`` named by ``--station`` / ``.env``), and named by the user on セットアップ /
設定.
Its ``id`` is made once and never changes (it names ``data/settings/<id>``, ``data/calibration/<id>`` and the
results' station column); the ``name`` is free text and can change at any time.

``config/stations/`` keeps the development stations: a station there whose hardware is all simulated (``dev``,
``devcalib``) runs as it is with ``--station <id>`` and never becomes the PC's station.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import socket
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel

from aikensa.core.paths import AppPaths
from aikensa.domain.station import StationConfig, list_station_ids, load_station

log = logging.getLogger(__name__)

DEFAULT_TEMPLATE = "ic4x2-sio"  # unless a template says ``default: true`` (branch agc: agc.yaml)
NAME_MAX = 40
_SIM_CAMERAS = {"file", "synthetic"}
_TEMPLATE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


class StationNotSet(RuntimeError):
    """No station on this PC yet and none given (command-line tools before the first start)."""


class StationTemplate(BaseModel):
    key: str
    label_ja: str
    label_en: str
    description: str | None = None
    simulated: bool
    default: bool = False


# -- templates ---------------------------------------------------------------------------------------------


def _template_raw(paths: AppPaths, key: str) -> dict[str, Any]:
    if not _TEMPLATE_KEY.match(key):
        raise ValueError(f"bad machine kind '{key}'")
    f = paths.station_templates_dir / f"{key}.yaml"
    if not f.is_file():
        raise KeyError(f"machine kind '{key}' not found (config/station_templates)")
    raw = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{f.name}: not a mapping")
    return raw


def template_station(paths: AppPaths, key: str, station_id: str, name: str) -> StationConfig:
    """The station a template makes (validated), without writing anything."""
    skip = ("label", "default", "id", "name", "template")
    raw = {k: v for k, v in _template_raw(paths, key).items() if k not in skip}
    return StationConfig.model_validate({"id": station_id, "name": name, "template": key, **raw})


def templates(paths: AppPaths) -> list[StationTemplate]:
    out = []
    d = paths.station_templates_dir
    for f in sorted(d.glob("*.yaml")) if d.is_dir() else []:
        try:
            raw = _template_raw(paths, f.stem)
            cfg = template_station(paths, f.stem, "template", "")
        except Exception as exc:
            log.error("station template %s is not valid: %s", f.name, exc)
            continue
        label = raw.get("label") or {}
        out.append(
            StationTemplate(
                key=f.stem,
                label_ja=str(label.get("ja") or f.stem),
                label_en=str(label.get("en") or label.get("ja") or f.stem),
                description=raw.get("description"),
                simulated=is_simulated(cfg),
                default=raw.get("default") is True,
            )
        )
    return out


def default_template(paths: AppPaths) -> str:
    """The kind of machine a new PC's station is made from: the valid template with ``default: true`` (one
    per branch: the agc branch makes AGC machines), else :data:`DEFAULT_TEMPLATE`."""
    marked = [t.key for t in templates(paths) if t.default]
    if len(marked) > 1:
        log.warning("several station templates say default: true (%s): using %s", marked, marked[0])
    return marked[0] if marked else DEFAULT_TEMPLATE


def is_simulated(cfg: StationConfig) -> bool:
    """No real hardware at all: a development station (it never becomes a PC's station)."""
    return all(c.driver in _SIM_CAMERAS for c in cfg.cameras) and cfg.io.driver == "sim"


# -- this PC's station -------------------------------------------------------------------------------------


def read_pc_station(paths: AppPaths) -> StationConfig | None:
    """This PC's station, or None before the first start. A broken file raises (never replaced silently)."""
    f = paths.pc_station_file
    if not f.is_file():
        return None
    raw = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    try:
        return StationConfig.model_validate(raw)
    except ValueError as exc:
        raise ValueError(f"{f}: {exc}") from None


def base_station(paths: AppPaths, station_id: str) -> StationConfig:
    """The station file of ``station_id`` (before this PC's local settings): this PC's own, else
    ``config/stations/<id>.yaml``."""
    pc = read_pc_station(paths)
    if pc is not None and pc.id == station_id:
        return pc
    return load_station(paths.stations_dir, station_id)


def is_pc_station(paths: AppPaths, station_id: str) -> bool:
    try:
        pc = read_pc_station(paths)
    except ValueError:
        return False
    return pc is not None and pc.id == station_id


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", text.lower()).strip("-_")[:32]


def new_station_id(paths: AppPaths, computer_name: str | None = None) -> str:
    """From the Windows computer name (``AIKENSA-02`` -> ``aikensa-02``), else ``pc-<6 hex>``; never the id
    of a station in config/stations (development ones)."""
    taken = (
        {i.lower() for i in list_station_ids(paths.stations_dir)} if paths.stations_dir.is_dir() else set()
    )
    name = (
        computer_name if computer_name is not None else os.environ.get("COMPUTERNAME") or socket.gethostname()
    )
    sid = _slug(name or "")
    if not sid or sid in taken:
        sid = f"pc-{secrets.token_hex(3)}"
    return sid


def _write(paths: AppPaths, text: str) -> Path:
    f = paths.pc_station_file
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, f)
    return f


def _header(what: str) -> str:
    return (
        f"# This PC's station (docs/WORKFLOW_DESIGN.md §6.3): {what} on {datetime.now():%Y-%m-%d %H:%M}.\n"
        "# id never changes (it names data/settings/<id>, data/calibration/<id>). Name and kind of machine:\n"
        "# セットアップ / 設定 → この PC. Camera serials, PLC timing, …: 設定 (data/settings/<id>).\n"
    )


def create_pc_station(paths: AppPaths, template: str | None = None, name: str = "") -> StationConfig:
    if paths.pc_station_file.exists():
        raise FileExistsError(f"{paths.pc_station_file} already exists")
    template = template or default_template(paths)
    cfg = template_station(paths, template, new_station_id(paths), name.strip()[:NAME_MAX])
    body = cfg.model_dump(mode="json", exclude_defaults=True)
    for k in ("id", "name", "template"):  # always written, first
        body.pop(k, None)
    head = {"id": cfg.id, "name": cfg.name, "template": template}
    text = _header(f"made from config/station_templates/{template}.yaml")
    text += yaml.safe_dump(head, allow_unicode=True, sort_keys=False)
    text += "\n" + yaml.safe_dump(body, allow_unicode=True, sort_keys=False)
    _write(paths, text)
    log.info("this PC's station '%s' made from %s (name %r)", cfg.id, template, cfg.name)
    return cfg


def adopt_station(paths: AppPaths, station_id: str) -> StationConfig:
    """Copy an old hand-written ``config/stations/<id>.yaml`` as this PC's station (same id: its calibration,
    settings and results continue). Comments are kept."""
    if paths.pc_station_file.exists():
        raise FileExistsError(f"{paths.pc_station_file} already exists")
    src = paths.stations_dir / f"{station_id}.yaml"
    cfg = load_station(paths.stations_dir, station_id)
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")
    _write(paths, _header(f"adopted from config/stations/{station_id}.yaml") + text)
    log.info("this PC's station: adopted config/stations/%s.yaml", station_id)
    return cfg


def resolve_station_id(paths: AppPaths, requested: str | None, *, create: bool) -> str:
    """Which station this process runs.

    * this PC has its station: it, unless ``requested`` is a development station (simulated hardware);
      another requested id is ignored with a warning (an old ``-Station`` in a shortcut never stops the start)
    * no station yet: a development station runs as it is; an old hand-written one is adopted; otherwise one
      is made from the default kind of machine (only with ``create``: the server; tools raise StationNotSet).
    """
    req = (requested or "").strip() or None
    dev_ids = list_station_ids(paths.stations_dir) if paths.stations_dir.is_dir() else []
    known = {i.lower(): i for i in dev_ids}
    match = known.get(req.lower()) if req else None
    pc = read_pc_station(paths)
    if pc is not None:
        if req and req.lower() == pc.id.lower():
            return pc.id
        if match and is_simulated(load_station(paths.stations_dir, match)):
            return match
        if req:
            log.warning(
                "station '%s' asked for, but this PC's station is '%s' (%s): using it", req, pc.id, pc.name
            )
        return pc.id
    if match:
        cfg = load_station(paths.stations_dir, match)
        if is_simulated(cfg) or not create:
            return match
        return adopt_station(paths, match).id
    if not create:
        raise StationNotSet(
            "this PC has no station yet: start AIKENSA once (it makes one), or give --station "
            f"{' / '.join(dev_ids) or '<id>'}"
        )
    if req:
        log.warning("station '%s' not found in config/stations: making this PC's own station", req)
    return create_pc_station(paths).id


# -- edits from セットアップ / 設定 --------------------------------------------------------------------------


def _replace_top(text: str, key: str, value: str) -> str:
    """Set a top-level ``key: value`` line (added after ``id:`` when missing); comments elsewhere stay."""
    line = f"{key}: {json.dumps(value, ensure_ascii=False)}"  # a JSON string is a YAML string
    pat = re.compile(rf"^{key}:.*$", re.M)
    if pat.search(text):
        return pat.sub(lambda _m: line, text, count=1)
    m = re.search(r"^id:.*$", text, re.M)
    if not m:
        raise ValueError("station file has no id line")
    return text[: m.end()] + "\n" + line + text[m.end() :]


def set_name(paths: AppPaths, name: str) -> StationConfig:
    name = name.strip()
    if not name:
        raise ValueError("the name is empty")
    if len(name) > NAME_MAX:
        raise ValueError(f"the name is longer than {NAME_MAX} characters")
    f = paths.pc_station_file
    old = read_pc_station(paths)
    if old is None:
        raise KeyError("this PC has no station of its own (a development station is not renamed here)")
    text = _replace_top(f.read_text(encoding="utf-8"), "name", name)
    cfg = StationConfig.model_validate(yaml.safe_load(text))
    _write(paths, text)
    log.info("this PC's station '%s' renamed: %r -> %r", cfg.id, old.name, cfg.name)
    return cfg


def set_template(paths: AppPaths, template: str) -> StationConfig:
    """Make the station again from another kind of machine; id and name stay (the hardware sections change).
    Takes effect when AIKENSA starts again."""
    old = read_pc_station(paths)
    if old is None:
        raise KeyError("this PC has no station of its own")
    cfg = template_station(paths, template, old.id, old.name)
    body = cfg.model_dump(mode="json", exclude_defaults=True)
    for k in ("id", "name", "template"):
        body.pop(k, None)
    head = {"id": cfg.id, "name": cfg.name, "template": template}
    if old.description and "description" not in body:
        body["description"] = old.description
    text = _header(
        f"made again from config/station_templates/{template}.yaml (was {old.template or 'hand-written'})"
    )
    text += yaml.safe_dump(head, allow_unicode=True, sort_keys=False)
    text += "\n" + yaml.safe_dump(body, allow_unicode=True, sort_keys=False)
    _write(paths, text)
    log.info("this PC's station '%s': kind of machine %s -> %s", cfg.id, old.template, template)
    return cfg


def source(paths: AppPaths, station_id: str) -> Literal["pc", "dev"]:
    return "pc" if is_pc_station(paths, station_id) else "dev"
