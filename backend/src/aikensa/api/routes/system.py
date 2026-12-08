from __future__ import annotations

import platform
import sys
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from aikensa import __version__
from aikensa.api.deps import AppState, get_state
from aikensa.api.schemas import EventOut, StatusOut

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
