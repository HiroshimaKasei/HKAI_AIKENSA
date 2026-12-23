"""Application state container + FastAPI dependency helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fastapi import Request, WebSocket

from aikensa.core.events import EventBus
from aikensa.core.settings import Settings
from aikensa.domain.station import StationConfig
from aikensa.runtime.engineering_lock import EngineeringLock
from aikensa.runtime.station import StationRuntime

if TYPE_CHECKING:
    from aikensa.assistant.local.service import LocalAi
    from aikensa.assistant.mcp_server import McpEndpoint
    from aikensa.assistant.service import AssistantService


@dataclass
class AppState:
    settings: Settings
    station: StationConfig
    bus: EventBus
    runtime: StationRuntime
    lock: EngineeringLock  # the password in front of engineering
    # commands for agents (off by default); set by create_app, they need this object themselves
    assistant: AssistantService = field(init=False)
    mcp: McpEndpoint = field(init=False)
    local_ai: LocalAi = field(init=False)  # the AI assistant of this PC (off by default)


def get_state(request: Request) -> AppState:
    return request.app.state.aikensa  # type: ignore[no-any-return]


def get_ws_state(websocket: WebSocket) -> AppState:
    return websocket.app.state.aikensa  # type: ignore[no-any-return]


LOCAL_HOSTS = {"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"}


def is_local(request: Request) -> bool:
    """Does the request come from the station PC itself (not from a PC on the LAN)?"""
    return request.client is not None and request.client.host in LOCAL_HOSTS
