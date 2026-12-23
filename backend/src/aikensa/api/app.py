"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from aikensa import __version__
from aikensa.api.deps import AppState
from aikensa.api.lock_gate import LockGate
from aikensa.api.routes import (
    acquisition,
    assistant,
    calibration,
    cameras,
    daily_check,
    engineering,
    image_export,
    image_share,
    io,
    layouts,
    local_ai,
    model_updates,
    new_part,
    part_updates,
    parts,
    production,
    setup,
    sounds,
    system,
    this_pc,
    transfer,
    uploads,
    variants,
)
from aikensa.api.routes import settings as settings_routes
from aikensa.assistant.local.service import LocalAi
from aikensa.assistant.mcp_server import McpEndpoint
from aikensa.assistant.service import AssistantService
from aikensa.core import startup_status
from aikensa.core.events import EventBus
from aikensa.core.log_setup import setup_logging
from aikensa.core.settings import Settings, load_settings
from aikensa.results.mysql_writer import MySqlCredentials
from aikensa.runtime.engineering_lock import EngineeringLock
from aikensa.runtime.local_settings import load_effective_station
from aikensa.runtime.pc_station import resolve_station_id
from aikensa.runtime.station import StationRuntime

log = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None, *, start_runtime: bool = True, configure_logging: bool = True
) -> FastAPI:
    settings = settings or load_settings()
    paths = settings.paths
    if configure_logging:
        setup_logging(paths.logs_dir, settings.log_level)
    paths.ensure_runtime_dirs()
    # this PC's station (made / adopted on the first real start; never by a schema export)
    station = load_effective_station(paths, resolve_station_id(paths, settings.station, create=start_runtime))
    bus = EventBus()
    pw = settings.mysql_password
    creds = MySqlCredentials(
        settings.mysql_host, settings.mysql_user, pw.get_secret_value() if pw else None, settings.mysql_port
    )
    runtime = StationRuntime(station, paths, bus, creds)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log.info(
            "AIKENSA %s starting - station '%s' (%s), data=%s",
            __version__,
            station.id,
            station.name,
            paths.data_dir,
        )
        if start_runtime:
            status = startup_status.status_file(paths.logs_dir)
            startup_status.write(status, "server", "running", "runtime")
            runtime.start()
            state.local_ai.start()
            startup_status.write(status, "server", "done", "ready")
        try:
            yield
        finally:
            await state.mcp.stop()
            state.local_ai.close()
            runtime.stop()

    app = FastAPI(title="AIKENSA", version=__version__, lifespan=lifespan)
    lock = EngineeringLock(paths)
    app.add_middleware(LockGate, lock=lock)
    state = AppState(settings=settings, station=station, bus=bus, runtime=runtime, lock=lock)
    state.assistant = AssistantService(state)
    state.mcp = McpEndpoint(state.assistant)
    state.local_ai = LocalAi(state)
    app.state.aikensa = state
    app.include_router(system.router)
    app.include_router(engineering.router)
    app.include_router(cameras.router)
    app.include_router(io.router)
    app.include_router(calibration.router)
    app.include_router(parts.router)
    app.include_router(settings_routes.router)
    app.include_router(sounds.router)
    app.include_router(transfer.router)
    app.include_router(variants.router)
    app.include_router(new_part.router)
    app.include_router(production.router)
    app.include_router(layouts.router)
    app.include_router(image_export.router)
    app.include_router(image_share.router)
    app.include_router(daily_check.router)
    app.include_router(acquisition.router)
    app.include_router(setup.router)
    app.include_router(this_pc.router)
    app.include_router(uploads.router)
    app.include_router(model_updates.router)
    app.include_router(part_updates.router)
    app.include_router(assistant.router)
    app.include_router(local_ai.router)
    app.router.routes.append(Route("/mcp", endpoint=state.mcp, include_in_schema=False))
    _mount_frontend(app, paths.frontend_dist)
    return app


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built web UI (``npm run build``) with SPA fallback to index.html."""
    index = dist / "index.html"
    if not index.is_file():
        log.info("web UI not built (%s missing) - API only; use the Vite dev server in development", index)
        return
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> FileResponse:
        if full_path.startswith(("api/", "ws/")):
            raise HTTPException(404)
        candidate = (dist / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(dist.resolve()):
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
