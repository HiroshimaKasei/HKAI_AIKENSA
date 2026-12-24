"""この PC: this PC's station name, 号機 number and kind of machine (セットアップ step 1, 設定 → この PC).
Design: docs/WORKFLOW_DESIGN.md §6.3; the station file logic is in ``aikensa.runtime.pc_station``."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError

from aikensa.api.deps import AppState, get_state
from aikensa.calibration.board_options import load_board_options, option_of, suggested
from aikensa.core import lifecycle
from aikensa.domain.calibration import DEFAULT_SET, MAX_CAMERAS, BoardOption
from aikensa.domain.recipe import LocalizedText
from aikensa.domain.station import StationConfig
from aikensa.runtime import camera_change as change
from aikensa.runtime import camera_history
from aikensa.runtime import pc_station as pcs
from aikensa.runtime.camera_lock import CameraLockedError

log = logging.getLogger(__name__)
router = APIRouter(tags=["system"])


class StationTemplateOut(BaseModel):
    key: str
    label_ja: str
    label_en: str
    description: str | None = None
    simulated: bool


class ThisPcOut(BaseModel):
    id: str = Field(description="Station id: made once, never changes (names data/settings/<id> …)")
    name: str
    name_set: bool = Field(description="False = this PC still needs a name (banner on every screen)")
    source: Literal["pc", "dev"] = Field(
        description="pc = this PC's own station (data/station); dev = a station of config/stations"
    )
    file: str | None = Field(None, description="The station file, relative to the install folder")
    template: str | None = Field(None, description="Kind of machine the running station was made from")
    file_template: str | None = Field(
        None, description="Kind of machine in the file (differs = restart needed)"
    )
    templates: list[StationTemplateOut]
    machine_no: int | None = Field(None, description="号機 number sent to MySQL (machineNo)")
    can_restart: bool = Field(description="AIKENSA can restart itself (not with serve --reload)")
    restarting: bool = False


class ThisPcIn(BaseModel):
    name: str | None = Field(None, description="New name (None = keep)")
    machine_no: int | None = Field(None, ge=0, le=9999, description="号機 number (null = none)")
    set_machine_no: bool = Field(False, description="Change machine_no (it may be set to null)")


class ThisPcTemplateIn(BaseModel):
    template: str
    restart: bool = Field(
        True, description="Restart AIKENSA now (the new hardware applies at the next start)"
    )


class BoardPrintOut(BaseModel):
    """What has to be printed of a board for a number of cameras."""

    cameras: int
    columns: int
    width_mm: float
    height_mm: float


class BoardOptionOut(BaseModel):
    """A template board that can be chosen for a camera set (config/calibration_boards.yaml)."""

    key: str
    label: LocalizedText
    cameras: tuple[int, int] = Field(description="For sets of this many cameras (from, to)")
    squares: tuple[int, int]
    square_mm: float
    prints: list[BoardPrintOut]


class CameraSetOut(BaseModel):
    name: str
    label: str | None = None
    cameras: list[str]
    board: str | None = Field(None, description="Key of its board (None: set by hand in the station file)")
    squares: tuple[int, int]
    square_mm: float | None = Field(None, description="Measured size of a printed square")
    parts: int = Field(0, description="Parts and layouts cut from this set")
    boards: list[str] = Field(
        [], description="Boards it can take: every one, or (with parts) those whose canvas is the same"
    )


class StationCameraOut(BaseModel):
    id: str
    name: str | None = None
    driver: str


class EarlierCamerasOut(BaseModel):
    id: str
    saved_at: datetime = Field(description="When it was replaced")
    cameras: list[StationCameraOut]
    sets: list[CameraSetOut]


class StationCamerasOut(BaseModel):
    """The cameras and camera sets (カメラ構成) of this PC as saved in its station file."""

    editable: bool = Field(description="False: a development station (config/stations) is running")
    max_cameras: int
    cameras: list[StationCameraOut]
    sets: list[CameraSetOut] = Field(description="Every camera set, the main one ('default') first")
    default_cameras: list[str] = Field(description="The cameras of the 'default' set")
    boards: list[BoardOptionOut]
    suggested: list[str | None] = Field(
        description="The board for a set of 1, 2, 3 … cameras (None = no board is long enough)"
    )
    used_names: list[str] = Field(
        description="Set names parts, layouts or calibrations use: not for new sets"
    )
    earlier: list[EarlierCamerasOut] = Field(
        [], description="Configurations this PC had before, the newest first: each can be put back exactly"
    )
    decided: bool = Field(description="False: a new PC whose number of cameras was not chosen yet")
    locked: bool = Field(description="Nothing can be changed until it is unlocked (PUT …/cameras/lock)")
    unlocked_s: int | None = Field(None, description="Seconds until it locks itself again")
    pending: bool = Field(description="Saved but not running yet (restart needed)")
    can_restart: bool
    restarting: bool = False


class CameraSetIn(BaseModel):
    name: str
    label: str | None = None
    cameras: list[str]
    board: str | None = Field(None, description="Key of the board (None = the one it has)")
    square_mm: float | None = Field(None, gt=0, le=200, description="Measured square (None = as it is)")


class StationCamerasIn(BaseModel):
    count: int = Field(ge=1, le=MAX_CAMERAS)
    names: dict[str, str] = Field({}, description="camera id -> name shown on the screens ('' = none)")
    sets: list[CameraSetIn] = []
    earlier: str | None = Field(
        None, description="Put this earlier configuration back (its id); count, names and sets are not read"
    )
    restart: bool = Field(True, description="Restart AIKENSA now (cameras are opened at the start)")


class CameraEffectOut(BaseModel):
    kind: Literal["part", "layout", "gauge"]
    id: str
    code: Literal["camera_set", "camera_gone", "unknown", "moved"] = Field(
        description="camera_set: its camera set is gone; camera_gone: it needs ``cameras``; unknown: a "
        "camera leaves its set and nothing is calibrated to tell from; moved: set its place again"
    )
    cameras: list[str]


class CameraWorkOut(BaseModel):
    set: str
    cameras: list[str]


class CameraChangeOut(BaseModel):
    """What a change would do. Nothing is saved."""

    kept: int = Field(description="Parts that stay exactly as they are")
    effects: list[CameraEffectOut] = Field(description="What does not work as before")
    calibrate: list[CameraWorkOut] = Field(description="Homographies to make afterwards")


class CameraLockIn(BaseModel):
    locked: bool


def _camera_set_out(
    cfg: StationConfig, name: str, options: list[BoardOption], users: dict[str, change.SetUsers]
) -> CameraSetOut:
    cal = cfg.calibration
    s, board = cal.camera_set(name), cal.board_of(name)
    o = option_of(options, board, cal.canvas_of(name))
    u = users.get(name)
    return CameraSetOut(
        name=name,
        label=s.label if s else None,
        cameras=cfg.set_camera_ids(name),
        board=o.key if o else None,
        squares=board.squares,
        square_mm=board.printed_square_mm,
        parts=0 if u is None else len(u.parts) + len(u.layouts),
        boards=[x.key for x in change.boards_for(cal, name, options, u is not None)],
    )


def _board_out(o: BoardOption) -> BoardOptionOut:
    rows = o.board.squares[1]
    return BoardOptionOut(
        key=o.key,
        label=o.label,
        cameras=o.cameras,
        squares=o.board.squares,
        square_mm=o.square_mm,
        prints=[
            BoardPrintOut(
                cameras=n,
                columns=(c := o.columns_for(n)),
                width_mm=round(c * o.square_mm, 1),
                height_mm=round(rows * o.square_mm, 1),
            )
            for n in range(o.cameras[0], o.cameras[1] + 1)
        ],
    )


def _set_names(cfg: StationConfig) -> list[str]:
    return [DEFAULT_SET, *(s.name for s in cfg.calibration.camera_sets if s.name != DEFAULT_SET)]


def _cameras_out(state: AppState, restarting: bool = False) -> StationCamerasOut:
    rt = state.runtime
    own = pcs.source(rt.paths, rt.config.id) == "pc"
    cfg = pcs.base_station(rt.paths, rt.config.id)
    options = load_board_options(rt.paths)
    users = change.set_users(rt)

    def cams(c: StationConfig) -> list[StationCameraOut]:
        return [StationCameraOut(id=x.id, name=x.name, driver=x.driver) for x in c.cameras]

    def sets(c: StationConfig) -> list[CameraSetOut]:
        return [_camera_set_out(c, n, options, users) for n in _set_names(c)]

    def layout(c: StationConfig) -> tuple[object, ...]:
        return [(x.id, x.name, x.driver) for x in c.cameras], c.calibration

    return StationCamerasOut(
        editable=own,
        max_cameras=MAX_CAMERAS,
        cameras=cams(cfg),
        sets=sets(cfg),
        default_cameras=cfg.merge_camera_ids,
        boards=[_board_out(o) for o in options],
        suggested=[o.key if (o := suggested(options, n)) else None for n in range(1, MAX_CAMERAS + 1)],
        used_names=sorted({*_set_names(cfg), *users, *rt.calibration.store.list_profiles()}),
        earlier=[
            EarlierCamerasOut(id=e.id, saved_at=e.saved_at, cameras=cams(c), sets=sets(c))
            for e, c in (camera_history.earlier(rt.paths) if own else [])
        ],
        decided=cfg.cameras_decided,
        locked=rt.camera_lock.locked,
        unlocked_s=rt.camera_lock.seconds_left,
        pending=layout(cfg) != layout(rt.config),
        can_restart=lifecycle.can_quit(),
        restarting=restarting,
    )


def _out(state: AppState, restarting: bool = False) -> ThisPcOut:
    rt = state.runtime
    paths = rt.paths
    src = pcs.source(paths, rt.config.id)
    file_template = None
    rel = None
    if src == "pc":
        f = paths.pc_station_file
        try:
            file_template = (pcs.read_pc_station(paths) or rt.config).template
        except ValueError:
            file_template = None
        rel = f.relative_to(paths.home).as_posix() if f.is_relative_to(paths.home) else str(f)
    else:
        rel = f"config/stations/{rt.config.id}.yaml"
    return ThisPcOut(
        id=rt.config.id,
        name=rt.config.name,
        name_set=src == "dev" or bool(rt.config.name.strip()),
        source=src,
        file=rel,
        template=rt.config.template,
        file_template=file_template,
        templates=[StationTemplateOut.model_validate(t.model_dump()) for t in pcs.templates(paths)],
        machine_no=rt.mysql_settings().get("machine_no"),
        can_restart=lifecycle.can_quit(),
        restarting=restarting,
    )


@router.get("/api/this-pc", response_model=ThisPcOut)
def this_pc(state: AppState = Depends(get_state)) -> ThisPcOut:
    return _out(state)


@router.put("/api/this-pc", response_model=ThisPcOut)
def set_this_pc(body: ThisPcIn, state: AppState = Depends(get_state)) -> ThisPcOut:
    """Name (live: header, window title) and 号機 number (MySQL machineNo, live)."""
    rt = state.runtime
    if body.name is not None and body.name.strip() != rt.config.name:
        if pcs.source(rt.paths, rt.config.id) != "pc":
            raise HTTPException(409, "a development station (config/stations) is not renamed here")
        try:
            cfg = pcs.set_name(rt.paths, body.name)
        except (KeyError, ValueError) as exc:
            raise HTTPException(422, str(exc.args[0]) if exc.args else str(exc)) from None
        rt.config = rt.config.model_copy(update={"name": cfg.name})
        state.station = rt.config
        rt.bus.publish("station.renamed", name=cfg.name)
    if body.set_machine_no:
        rt.set_mysql({"machine_no": body.machine_no})
    return _out(state)


@router.get("/api/this-pc/cameras", response_model=StationCamerasOut)
def station_cameras(state: AppState = Depends(get_state)) -> StationCamerasOut:
    """How many cameras this PC has and which are merged together (カメラ構成)."""
    return _cameras_out(state)


def _planned(state: AppState, body: StationCamerasIn) -> tuple[StationConfig, StationConfig, str]:
    """(the station now, the station after the change, its file); 4xx when it cannot be done."""
    rt = state.runtime
    try:
        old = pcs.base_station(rt.paths, rt.config.id)
        users = change.set_users(rt)
        if body.earlier is not None:
            text, new = camera_history.plan(rt.paths, body.earlier)
            change.check_places(rt, old.calibration, new.calibration, users)
            return old, new, text
        wishes = [
            change.SetWish(s.name, (s.label or "").strip() or None, s.cameras, s.board, s.square_mm)
            for s in body.sets
        ]
        # which ids the cameras will have, before the sets that name them are checked
        ids = [c.id for c in pcs.plan_cameras(rt.paths, body.count, body.names, [])[1].cameras]
        before = [c.id for c in old.cameras]
        sets = change.wanted_sets(old.calibration, wishes, before, ids, load_board_options(rt.paths), users)
        text, new = pcs.plan_cameras(rt.paths, body.count, body.names, sets)
        change.check_places(rt, old.calibration, new.calibration, users)
    except KeyError as exc:
        raise HTTPException(409, str(exc.args[0])) from None
    except ValidationError as exc:
        raise HTTPException(422, "; ".join(e["msg"] for e in exc.errors())) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return old, new, text


@router.post("/api/this-pc/cameras/check", response_model=CameraChangeOut)
def check_station_cameras(body: StationCamerasIn, state: AppState = Depends(get_state)) -> CameraChangeOut:
    """What a change would do to the parts, layouts and calibrations of this PC. Nothing is saved."""
    rt = state.runtime
    if pcs.source(rt.paths, rt.config.id) != "pc":
        raise HTTPException(409, "a development station (config/stations) is not changed here")
    old, new, _ = _planned(state, body)
    found, kept = change.effects(rt, old, new, change.set_users(rt))
    return CameraChangeOut(
        kept=kept,
        effects=[CameraEffectOut(kind=e.kind, id=e.id, code=e.code, cameras=list(e.cameras)) for e in found],
        calibrate=[CameraWorkOut(set=n, cameras=c) for n, c in change.to_calibrate(rt, old, new)],
    )


@router.put("/api/this-pc/cameras/lock", response_model=StationCamerasOut)
def lock_station_cameras(body: CameraLockIn, state: AppState = Depends(get_state)) -> StationCamerasOut:
    """Unlock the number of cameras and the camera sets for a change (15 minutes, or until it is saved), or
    lock them again. ``locked`` on a new PC: the present number is the chosen one."""
    rt = state.runtime
    if pcs.source(rt.paths, rt.config.id) != "pc":
        raise HTTPException(409, "a development station (config/stations) is not changed here")
    if body.locked:
        pcs.decide_cameras(rt.paths)
        rt.camera_lock.close()
    else:
        rt.camera_lock.open()
    return _cameras_out(state)


@router.put("/api/this-pc/cameras", response_model=StationCamerasOut)
def set_station_cameras(body: StationCamerasIn, state: AppState = Depends(get_state)) -> StationCamerasOut:
    """1 to 8 cameras and the camera sets, each with its own board, canvas and homographies. Refused while the
    number of cameras is locked; it is locked again afterwards. Applied at the next start: with ``restart``
    AIKENSA restarts at once (refused while an inspection runs)."""
    rt = state.runtime
    if pcs.source(rt.paths, rt.config.id) != "pc":
        raise HTTPException(409, "a development station (config/stations) is not changed here")
    if rt.production.state == "busy":
        raise HTTPException(409, "an inspection is running: try again in a moment")
    try:
        rt.camera_lock.check()
    except CameraLockedError as exc:
        raise HTTPException(409, str(exc)) from None
    _, new, text = _planned(state, body)
    camera_history.remember(rt.paths, new)
    pcs.write_cameras(rt.paths, text, new)
    rt.camera_lock.close()
    log.info("camera sets now: %s", {n: new.set_camera_ids(n) for n in new.calibration.profile_names})
    restarting = bool(body.restart) and lifecycle.request_restart()
    if restarting:
        log.info("restarting with %d camera(s)", len(new.cameras))
    return _cameras_out(state, restarting)


@router.put("/api/this-pc/template", response_model=ThisPcOut)
def set_this_pc_template(body: ThisPcTemplateIn, state: AppState = Depends(get_state)) -> ThisPcOut:
    """Make this PC's station again from another kind of machine (id and name stay). The hardware changes
    when AIKENSA starts again: with ``restart`` it restarts at once (refused while an inspection runs)."""
    rt = state.runtime
    if pcs.source(rt.paths, rt.config.id) != "pc":
        raise HTTPException(409, "a development station (config/stations) is not changed here")
    if rt.production.state == "busy":
        raise HTTPException(409, "an inspection is running: try again in a moment")
    try:
        rt.camera_lock.check()  # another kind of machine brings its own cameras
        pcs.set_template(rt.paths, body.template)
        rt.camera_lock.close()
    except CameraLockedError as exc:
        raise HTTPException(409, str(exc)) from None
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    restarting = bool(body.restart) and lifecycle.request_restart()
    if restarting:
        log.info("restarting for the new kind of machine %s", body.template)
    return _out(state, restarting)
