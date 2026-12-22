"""この PC: this PC's station name, 号機 number and kind of machine (セットアップ step 1, 設定 → この PC).
Design: docs/WORKFLOW_DESIGN.md §6.3; the station file logic is in ``aikensa.runtime.pc_station``."""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError

from aikensa.api.deps import AppState, get_state
from aikensa.core import lifecycle
from aikensa.domain.calibration import MAX_CAMERAS, CameraSet
from aikensa.domain.station import StationConfig
from aikensa.runtime import pc_station as pcs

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


class CameraSetOut(BaseModel):
    name: str
    label: str | None = None
    cameras: list[str]


class StationCameraOut(BaseModel):
    id: str
    name: str | None = None
    driver: str


class StationCamerasOut(BaseModel):
    """The cameras and camera sets (カメラ構成) of this PC as saved in its station file."""

    editable: bool = Field(description="False: a development station (config/stations) is running")
    max_cameras: int
    cameras: list[StationCameraOut]
    sets: list[CameraSetOut] = Field(description="Own sets; without a 'default' every camera is in it")
    default_cameras: list[str] = Field(description="The cameras of the 'default' set")
    pending: bool = Field(description="Saved but not running yet (restart needed)")
    can_restart: bool
    restarting: bool = False


class CameraSetIn(BaseModel):
    name: str
    label: str | None = None
    cameras: list[str]


class StationCamerasIn(BaseModel):
    count: int = Field(ge=1, le=MAX_CAMERAS)
    names: dict[str, str] = Field({}, description="camera id -> name shown on the screens ('' = none)")
    sets: list[CameraSetIn] = []
    restart: bool = Field(True, description="Restart AIKENSA now (cameras are opened at the start)")


def _cameras_out(state: AppState, restarting: bool = False) -> StationCamerasOut:
    rt = state.runtime
    own = pcs.source(rt.paths, rt.config.id) == "pc"
    cfg = pcs.base_station(rt.paths, rt.config.id)

    def layout(c: StationConfig) -> tuple[object, ...]:
        return [(x.id, x.name, x.driver) for x in c.cameras], c.calibration

    return StationCamerasOut(
        editable=own,
        max_cameras=MAX_CAMERAS,
        cameras=[StationCameraOut(id=c.id, name=c.name, driver=c.driver) for c in cfg.cameras],
        sets=[
            CameraSetOut(name=s.name, label=s.label, cameras=s.cameras) for s in cfg.calibration.camera_sets
        ],
        default_cameras=cfg.merge_camera_ids,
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


@router.put("/api/this-pc/cameras", response_model=StationCamerasOut)
def set_station_cameras(body: StationCamerasIn, state: AppState = Depends(get_state)) -> StationCamerasOut:
    """1 to 8 cameras and the camera sets, each with its own canvas and homographies. Applied at the next
    start: with ``restart`` AIKENSA restarts at once (refused while an inspection runs)."""
    rt = state.runtime
    if pcs.source(rt.paths, rt.config.id) != "pc":
        raise HTTPException(409, "a development station (config/stations) is not changed here")
    if rt.production.state == "busy":
        raise HTTPException(409, "an inspection is running: try again in a moment")
    try:
        old = pcs.base_station(rt.paths, rt.config.id).calibration
        sets = []
        for s in body.sets:
            was = old.camera_set(s.name)
            sets.append(
                CameraSet(
                    name=s.name,
                    label=(s.label or "").strip() or None,
                    cameras=s.cameras,
                    canvas=was.canvas if was else None,  # set by hand in the file: kept
                )
            )
        pcs.set_cameras(rt.paths, body.count, body.names, sets)
    except KeyError as exc:
        raise HTTPException(409, str(exc.args[0])) from None
    except ValidationError as exc:
        raise HTTPException(422, "; ".join(e["msg"] for e in exc.errors())) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    restarting = bool(body.restart) and lifecycle.request_restart()
    if restarting:
        log.info("restarting with %d camera(s)", body.count)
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
        pcs.set_template(rt.paths, body.template)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    restarting = bool(body.restart) and lifecycle.request_restart()
    if restarting:
        log.info("restarting for the new kind of machine %s", body.template)
    return _out(state, restarting)
