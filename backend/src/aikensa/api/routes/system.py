from __future__ import annotations

import logging
import platform
import sys
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from aikensa import __version__
from aikensa.api.deps import AppState, get_state
from aikensa.api.schemas import EventOut, StatusOut
from aikensa.core import lifecycle

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["system"])


class Health(BaseModel):
    status: str
    version: str
    station: str


class SystemInfo(BaseModel):
    version: str
    station_id: str
    station_name: str
    python: str
    platform: str
    paths: dict[str, str]


@router.get("/health", response_model=Health)
def health(state: AppState = Depends(get_state)) -> Health:
    return Health(status="ok", version=__version__, station=state.station.id)


@router.get("/system/info", response_model=SystemInfo)
def system_info(state: AppState = Depends(get_state)) -> SystemInfo:
    p = state.settings.paths
    return SystemInfo(
        version=__version__,
        station_id=state.station.id,
        station_name=state.station.name,
        python=sys.version.split()[0],
        platform=platform.platform(),
        paths={
            "home": str(p.home),
            "data": str(p.data_dir),
            "config": str(p.config_dir),
            "logs": str(p.logs_dir),
        },
    )


@router.get("/station")
def station_config(state: AppState = Depends(get_state)) -> dict[str, Any]:
    """The active station configuration (contains no secrets: those only come from env vars)."""
    return state.station.model_dump(mode="json")


@router.get("/status", response_model=StatusOut)
def status(state: AppState = Depends(get_state)) -> StatusOut:
    return StatusOut.model_validate(state.runtime.status())


@router.get("/events/recent", response_model=list[EventOut])
def recent_events(limit: int = 50, state: AppState = Depends(get_state)) -> list[EventOut]:
    return [EventOut.model_validate(e.to_dict()) for e in state.bus.recent(min(max(limit, 1), 200))]


_LOCAL_HOSTS = {"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"}


class QuitInfo(BaseModel):
    """Can this screen quit AIKENSA? ``reason``: ok | remote (a PC on the LAN) | dev (serve --reload)."""

    available: bool
    reason: str


def _quit_info(request: Request) -> QuitInfo:
    host = request.client.host if request.client else ""
    if host not in _LOCAL_HOSTS:
        return QuitInfo(available=False, reason="remote")
    if not lifecycle.can_quit():
        return QuitInfo(available=False, reason="dev")
    return QuitInfo(available=True, reason="ok")


@router.get("/system/quit", response_model=QuitInfo)
def quit_info(request: Request) -> QuitInfo:
    return _quit_info(request)


@router.post("/system/quit", response_model=QuitInfo)
def quit_app(request: Request, state: AppState = Depends(get_state)) -> QuitInfo:
    """Stop AIKENSA (the 終了 button): only from the station PC itself, never during an inspection.
    The server shuts down cleanly and the auto-start supervisor does not restart it."""
    info = _quit_info(request)
    if info.reason == "remote":
        raise HTTPException(403, "AIKENSA can only be quit on the station PC itself.")
    if info.reason == "dev":
        raise HTTPException(501, "Quit is not available when the server runs with --reload.")
    if state.runtime.production.state == "busy":
        raise HTTPException(409, "An inspection is running; quit when it has finished.")
    lifecycle.request_quit()
    log.info("quit requested from the UI (%s)", request.client.host if request.client else "?")
    state.runtime.bus.publish("system.quit")
    return info
