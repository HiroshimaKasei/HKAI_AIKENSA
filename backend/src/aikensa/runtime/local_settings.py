"""Machine-local station settings (``data/settings/<station>/``), edited from the Settings page.

The station file in ``config/stations`` is shared (git); what differs per physical machine and is chosen
on site - e.g. which camera serial is cam1 / cam2 - is stored here and applied on top of it.
"""

from __future__ import annotations

import logging
import shutil
from datetime import datetime
from pathlib import Path

import yaml

from aikensa.core.files import replace_file
from aikensa.core.paths import AppPaths
from aikensa.domain.assistant import AssistantFile
from aikensa.domain.station import (
    BrightnessFile,
    CameraAssignment,
    CameraControlsFile,
    DailyRuleFile,
    DioFile,
    DisplayFile,
    EngineeringLockFile,
    IoConfig,
    IoTimingFile,
    MetricsFile,
    MySqlConnectionFile,
    StationConfig,
    StorageFile,
    apply_camera_assignment,
    apply_camera_controls,
    apply_io_timing,
    camera_key,
    check_io_bits,
    device_id,
    known_cameras,
)
from aikensa.runtime.pc_station import base_station

log = logging.getLogger(__name__)


def settings_dir(paths: AppPaths, station_id: str) -> Path:
    return paths.settings_dir / station_id


def _cameras_file(paths: AppPaths, station_id: str) -> Path:
    return settings_dir(paths, station_id) / "cameras.yaml"


def load_camera_assignment(paths: AppPaths, station_id: str) -> CameraAssignment | None:
    f = _cameras_file(paths, station_id)
    if not f.is_file():
        return None
    return CameraAssignment.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})


def save_camera_assignment(paths: AppPaths, station_id: str, assign: CameraAssignment) -> Path:
    """Write atomically; the previous file is kept in ``history/``."""
    f = _cameras_file(paths, station_id)
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.exists():
        hist = f.parent / "history"
        hist.mkdir(exist_ok=True)
        stamp = datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y%m%d-%H%M%S-%f")
        shutil.copy2(f, hist / f"cameras-{stamp}.yaml")
    tmp = f.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(assign.model_dump(mode="json"), sort_keys=False), encoding="utf-8")
    replace_file(tmp, f)
    return f


def _controls_file(paths: AppPaths, station_id: str) -> Path:
    return settings_dir(paths, station_id) / "camera_controls.yaml"


def load_camera_controls(paths: AppPaths, station_id: str) -> CameraControlsFile | None:
    f = _controls_file(paths, station_id)
    if not f.is_file():
        return None
    return CameraControlsFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})


def save_camera_controls(paths: AppPaths, station_id: str, data: CameraControlsFile) -> Path:
    """Write atomically; the previous file is kept in ``history/``."""
    f = _controls_file(paths, station_id)
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.exists():
        hist = f.parent / "history"
        hist.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        shutil.copy2(f, hist / f"camera_controls-{stamp}.yaml")
    body = {"updated_at": datetime.now().isoformat(timespec="seconds"), "cameras": {
        cid: c.model_dump(mode="json", exclude_none=True) for cid, c in data.cameras.items()
    }}  # fmt: skip
    tmp = f.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(body, sort_keys=False), encoding="utf-8")
    replace_file(tmp, f)
    return f


def cameras_away(paths: AppPaths, cfg: StationConfig) -> CameraAssignment:
    """The saved values of cameras this station does not have now (the number of cameras went down)."""
    try:
        saved = load_camera_assignment(paths, cfg.id) or CameraAssignment()
    except (ValueError, yaml.YAMLError):  # a broken file: reported at the start
        saved = CameraAssignment()
    ids = {c.id for c in cfg.cameras}
    return CameraAssignment(
        cameras={k: v for k, v in saved.cameras.items() if k not in ids},
        rotate_180={k: v for k, v in saved.rotate_180.items() if k not in ids},
        fps={k: v for k, v in saved.fps.items() if k not in ids},
    )


def move_camera_controls(paths: AppPaths, old: StationConfig, new: StationConfig) -> bool:
    """The saved controls follow the physical camera: a camera that changes its role (cam1 <-> cam2) takes its
    values along (gain and white balance were matched for that camera), also from a role that was taken away
    (fewer cameras). A camera without a role before starts with the values of the role it gets. True = the
    file changed."""
    stored = load_camera_controls(paths, old.id)
    if stored is None:
        return False
    was = {camera_key(c): c.id for c in old.cameras if device_id(c)}
    away = {dev: cid for cid, dev in cameras_away(paths, old).cameras.items() if dev}
    cameras = dict(stored.cameras)
    for c in new.cameras:
        dev = device_id(c)
        role = (was.get(camera_key(c)) or away.get(dev)) if dev else None
        if role is None or role == c.id:
            continue
        if role in stored.cameras:
            cameras[c.id] = stored.cameras[role]
        else:
            cameras.pop(c.id, None)
    if cameras == stored.cameras:
        return False
    save_camera_controls(paths, old.id, CameraControlsFile(cameras=cameras))
    return True


def load_effective_station(paths: AppPaths, station_id: str) -> StationConfig:
    """The station file (this PC's own, or a development one in config/stations) with this machine's local
    settings applied (an invalid local file is ignored
    with an error in the log, so the station still starts)."""
    cfg = base_station(paths, station_id)
    try:
        cfg = apply_camera_assignment(cfg, known_cameras(load_camera_assignment(paths, station_id), cfg))
    except ValueError as exc:  # pydantic ValidationError is a ValueError too
        log.error("ignoring local camera assignment of station %s: %s", station_id, exc)
    try:
        dio = load_dio(paths, station_id)
        if dio is not None:
            check_io_bits(dio.io)
            cfg = cfg.model_copy(update={"io": dio.io})
    except ValueError as exc:
        log.error("ignoring the local PLC connection of station %s: %s", station_id, exc)
    try:
        cfg = apply_io_timing(cfg, load_io_timing(paths, station_id))
    except ValueError as exc:
        log.error("ignoring local I/O timing of station %s: %s", station_id, exc)
    return with_local_controls(paths, cfg)


def with_local_controls(paths: AppPaths, cfg: StationConfig) -> StationConfig:
    """``cfg`` with this machine's saved camera controls (an invalid file is logged and ignored)."""
    try:
        local = load_camera_controls(paths, cfg.id)
        if local is not None:  # a camera taken away keeps its values in the file
            ids = {c.id for c in cfg.cameras}
            mine = {k: v for k, v in local.cameras.items() if k in ids}
            local = local.model_copy(update={"cameras": mine})
        return apply_camera_controls(cfg, local)
    except ValueError as exc:
        log.error("ignoring local camera controls of station %s: %s", cfg.id, exc)
        return cfg


def _write_yaml(f: Path, body: dict[str, object], keep_history: bool = True) -> Path:
    """Write atomically; the previous file goes to ``history/`` unless ``keep_history`` is False."""
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.exists() and keep_history:
        hist = f.parent / "history"
        hist.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        shutil.copy2(f, hist / f"{f.stem}-{stamp}.yaml")
    tmp = f.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(body, sort_keys=False, allow_unicode=True), encoding="utf-8")
    replace_file(tmp, f)
    return f


def _io_file(paths: AppPaths, station_id: str) -> Path:
    return settings_dir(paths, station_id) / "io.yaml"


def load_io_timing(paths: AppPaths, station_id: str) -> IoTimingFile | None:
    f = _io_file(paths, station_id)
    if not f.is_file():
        return None
    return IoTimingFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})


def save_io_timing(paths: AppPaths, station_id: str, timing: IoTimingFile) -> Path:
    body = timing.model_copy(update={"updated_at": datetime.now().replace(microsecond=0)})
    return _write_yaml(_io_file(paths, station_id), body.model_dump(mode="json"))


def _dio_file(paths: AppPaths, station_id: str) -> Path:
    return settings_dir(paths, station_id) / "dio.yaml"


def load_dio(paths: AppPaths, station_id: str) -> DioFile | None:
    """This PC's PLC connection (設定 → PLC入力), None = the station file's."""
    f = _dio_file(paths, station_id)
    if not f.is_file():
        return None
    return DioFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})


def save_dio(paths: AppPaths, station_id: str, io: IoConfig | None) -> None:
    """None = back to the station file (the file goes to history/)."""
    f = _dio_file(paths, station_id)
    if io is not None:
        _write_yaml(f, {"io": io.model_dump(mode="json", exclude_none=True)})
    elif f.is_file():
        hist = f.parent / "history"
        hist.mkdir(exist_ok=True)
        replace_file(f, hist / f"dio-{datetime.now():%Y%m%d-%H%M%S-%f}.yaml")


def load_dio_safe(paths: AppPaths, station_id: str) -> DioFile | None:
    """None too for a broken file (reported at the start: load_effective_station)."""
    try:
        dio = load_dio(paths, station_id)
        if dio is not None:
            check_io_bits(dio.io)
        return dio
    except ValueError:
        return None


def station_io(paths: AppPaths, station_id: str) -> IoConfig:
    """The I/O section before the button timing: this PC's, else the station file's."""
    dio = load_dio_safe(paths, station_id)
    return dio.io if dio is not None else base_station(paths, station_id).io


def _metrics_file(paths: AppPaths, station_id: str) -> Path:
    return settings_dir(paths, station_id) / "metrics.yaml"


def load_metrics(paths: AppPaths, station_id: str) -> MetricsFile | None:
    f = _metrics_file(paths, station_id)
    if not f.is_file():
        return None
    try:
        return MetricsFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except ValueError as exc:
        log.error("ignoring %s: %s", f, exc)
        return None


def save_metrics(paths: AppPaths, station_id: str, metrics: MetricsFile) -> Path:
    body = metrics.model_copy(update={"updated_at": datetime.now().replace(microsecond=0)})
    return _write_yaml(_metrics_file(paths, station_id), body.model_dump(mode="json"))


def _display_file(paths: AppPaths, station_id: str) -> Path:
    return settings_dir(paths, station_id) / "display.yaml"


def _brightness_file(paths: AppPaths, station_id: str) -> Path:
    return settings_dir(paths, station_id) / "brightness.yaml"


def load_brightness(paths: AppPaths, station_id: str) -> BrightnessFile:
    f = _brightness_file(paths, station_id)
    if not f.is_file():
        return BrightnessFile()
    try:
        return BrightnessFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except ValueError as exc:
        log.error("ignoring %s: %s", f, exc)
        return BrightnessFile()


def save_brightness(paths: AppPaths, station_id: str, brightness: BrightnessFile) -> Path:
    body = brightness.model_copy(update={"updated_at": datetime.now().replace(microsecond=0)})
    return _write_yaml(_brightness_file(paths, station_id), body.model_dump(mode="json"))


def load_display(paths: AppPaths, station_id: str) -> DisplayFile | None:
    f = _display_file(paths, station_id)
    if not f.is_file():
        return None
    try:
        return DisplayFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except ValueError as exc:
        log.error("ignoring %s: %s", f, exc)
        return None


def save_display(paths: AppPaths, station_id: str, display: DisplayFile) -> Path:
    body = display.model_copy(update={"updated_at": datetime.now().replace(microsecond=0)})
    return _write_yaml(_display_file(paths, station_id), body.model_dump(mode="json"))


def _assistant_file(paths: AppPaths, station_id: str) -> Path:
    return settings_dir(paths, station_id) / "assistant.yaml"


def load_assistant(paths: AppPaths, station_id: str) -> AssistantFile:
    """Commands for agents (MCP server). A missing or damaged file = everything off."""
    f = _assistant_file(paths, station_id)
    if not f.is_file():
        return AssistantFile()
    try:
        return AssistantFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except (ValueError, yaml.YAMLError) as exc:
        log.error("ignoring %s (commands for agents stay off): %s", f, exc)
        return AssistantFile()


def save_assistant(paths: AppPaths, station_id: str, data: AssistantFile) -> Path:
    body = data.model_copy(update={"updated_at": datetime.now().replace(microsecond=0)})
    return _write_yaml(_assistant_file(paths, station_id), body.model_dump(mode="json"))


def _daily_file(paths: AppPaths, station_id: str) -> Path:
    return settings_dir(paths, station_id) / "daily_check.yaml"


def load_daily_rule(paths: AppPaths, station_id: str) -> DailyRuleFile:
    """Off when there is no file (or it cannot be read)."""
    f = _daily_file(paths, station_id)
    if not f.is_file():
        return DailyRuleFile()
    try:
        return DailyRuleFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except ValueError as exc:
        log.error("ignoring %s: %s", f, exc)
        return DailyRuleFile()


def save_daily_rule(paths: AppPaths, station_id: str, rule: DailyRuleFile) -> Path:
    body = rule.model_copy(update={"updated_at": datetime.now().replace(microsecond=0)})
    return _write_yaml(_daily_file(paths, station_id), body.model_dump(mode="json"))


def _storage_file(paths: AppPaths, station_id: str) -> Path:
    return settings_dir(paths, station_id) / "storage.yaml"


def load_storage(paths: AppPaths, station_id: str) -> StorageFile | None:
    f = _storage_file(paths, station_id)
    if not f.is_file():
        return None
    try:
        return StorageFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except ValueError as exc:
        log.error("ignoring %s: %s", f, exc)
        return None


def save_storage(paths: AppPaths, station_id: str, storage: StorageFile) -> Path:
    body = storage.model_copy(update={"updated_at": datetime.now().replace(microsecond=0)})
    return _write_yaml(_storage_file(paths, station_id), body.model_dump(mode="json"))


def engineering_file(paths: AppPaths) -> Path:
    """Machine-wide (not per station), like the MySQL connection."""
    return paths.settings_dir / "engineering.yaml"


def load_engineering_lock(paths: AppPaths) -> EngineeringLockFile | None:
    """None = no password. A file that cannot be read raises: the caller must not take it for "open"."""
    f = engineering_file(paths)
    if not f.exists():
        return None
    return EngineeringLockFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")))


def save_engineering_lock(paths: AppPaths, data: EngineeringLockFile | None) -> None:
    """None removes the password. No history copies: they would keep the hashes of old passwords."""
    if data is None:
        engineering_file(paths).unlink(missing_ok=True)
        return
    body = data.model_copy(update={"updated_at": datetime.now().replace(microsecond=0)})
    _write_yaml(engineering_file(paths), body.model_dump(mode="json"), keep_history=False)


def mysql_file(paths: AppPaths) -> Path:
    """Machine-wide (not per station): the connection belongs to this PC."""
    return paths.settings_dir / "mysql.yaml"


def load_mysql_connection(paths: AppPaths) -> MySqlConnectionFile | None:
    f = mysql_file(paths)
    if not f.is_file():
        return None
    try:
        return MySqlConnectionFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except ValueError as exc:
        log.error("ignoring %s: %s", f, exc)
        return None


def save_mysql_connection(paths: AppPaths, conn: MySqlConnectionFile) -> Path:
    """No history copies: old files would keep old (encrypted) passwords around."""
    body = conn.model_copy(update={"updated_at": datetime.now().replace(microsecond=0)})
    return _write_yaml(mysql_file(paths), body.model_dump(mode="json"), keep_history=False)
