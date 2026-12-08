"""Application state container + FastAPI dependency helpers."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request, WebSocket

from aikensa.core.events import EventBus
from aikensa.core.settings import Settings
from aikensa.domain.station import StationConfig
from aikensa.runtime.station import StationRuntime


@dataclass
class AppState:
    settings: Settings
    station: StationConfig
    bus: EventBus
    runtime: StationRuntime


def get_state(request: Request) -> AppState:
    return request.app.state.aikensa  # type: ignore[no-any-return]


def get_ws_state(websocket: WebSocket) -> AppState:
    return websocket.app.state.aikensa  # type: ignore[no-any-return]
