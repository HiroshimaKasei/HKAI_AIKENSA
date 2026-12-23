"""Part packages: export parts with their models / pictures / settings, import them on another machine.

The format and the import rules are in ``aikensa.transfer.package``. An import is two steps: upload the
package (it is checked and extracted, and the plan says what would change), then apply the chosen parts.
"""

from __future__ import annotations

import contextlib
import re
import shutil
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from aikensa.api.deps import AppState, get_state
from aikensa.api.routes.uploads import take_upload
from aikensa.model_updates.release import UpdateError
from aikensa.transfer.package import (
    ImportChoice,
    ImportPlan,
    ImportResult,
    Manifest,
    Package,
    PackageError,
    apply_import,
    default_name,
    open_package,
    plan_export,
    plan_import,
    write_package,
)

router = APIRouter(tags=["transfer"])
T = TypeVar("T")
MAX_PACKAGE = 16 * 1024**3
TOKEN = re.compile(r"^[0-9a-f]{32}$")
STALE_S = 24 * 3600


class ExportPartOut(BaseModel):
    file_id: str
    recipes: list[str]
    pictures: int
    aliases: list[str]
    settings: bool = Field(description="This station's settings for the part are included")
    offsets: int = Field(0, description="Camera offsets (手動補正, 品番毎) included")


class ExportModelOut(BaseModel):
    name: str
    sha256: str
    size: int


class ExportContentsOut(BaseModel):
    parts: list[ExportPartOut]
    models: list[ExportModelOut]
    reasons: list[str]
    sounds: list[str]
    warnings: list[str]
    total_bytes: int
    file_name: str
    model_repo: str | None = Field(None, description="Model repository that goes with the package")


class ImportUploadOut(BaseModel):
    token: str = Field(description="Pass to /api/transfer/import/{token}/apply")
    file_name: str
    plan: ImportPlan


def _dir(state: AppState) -> Path:
    return state.runtime.paths.data_dir / "transfer"


def _parts_query(parts: list[str] | None) -> list[str] | None:
    return [p for p in parts if p] if parts else None


def _cleanup(root: Path) -> None:
    """Remove packages left over from earlier sessions (older than a day)."""
    if not root.is_dir():
        return
    now = time.time()
    for p in root.iterdir():
        if now - p.stat().st_mtime > STALE_S:
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)


async def _run(fn: Callable[[], T]) -> T:
    try:
        return await run_in_threadpool(fn)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0]) if exc.args else "not found") from None
    except (PackageError, UpdateError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from None


PartsQuery = Query(None, description="Part files (file ids) to export; none = every part")
ModelsQuery = Query(True, description="Include the model checkpoints")
SettingsQuery = Query(True, description="Include this station's settings (crops, tolerances, prompts)")


@router.get("/api/transfer/contents", response_model=ExportContentsOut)
async def export_contents(
    state: AppState = Depends(get_state),
    parts: list[str] | None = PartsQuery,
    models: bool = ModelsQuery,
    settings: bool = SettingsQuery,
) -> ExportContentsOut:
    """What an export would contain (nothing is written)."""
    station = state.runtime.config.id

    def work() -> ExportContentsOut:
        plan = plan_export(
            state.runtime.paths, station, _parts_query(parts), models=models, settings=settings
        )
        m = plan.manifest
        return ExportContentsOut(
            parts=[
                ExportPartOut(
                    file_id=p.file_id,
                    recipes=p.recipes,
                    pictures=len(p.pictures),
                    aliases=p.aliases,
                    settings=p.settings is not None,
                    offsets=len(p.offsets),
                )
                for p in m.parts
            ],
            models=[ExportModelOut(name=x.name, sha256=x.sha256, size=x.size) for x in m.models],
            reasons=list(m.reasons),
            sounds=list(m.sounds),
            warnings=m.warnings,
            total_bytes=plan.total_bytes,
            file_name=default_name(station),
            model_repo=m.model_repo.source if m.model_repo else None,
        )

    return await _run(work)


@router.get("/api/transfer/export", response_class=FileResponse)
async def export_package(
    state: AppState = Depends(get_state),
    parts: list[str] | None = PartsQuery,
    models: bool = ModelsQuery,
    settings: bool = SettingsQuery,
) -> FileResponse:
    """Download a part package (.zip): built on the server, sent, then the server copy is removed."""
    station = state.runtime.config.id
    root = _dir(state) / "exports"
    _cleanup(root)
    name = default_name(station)
    dest = root / f"{uuid.uuid4().hex}.zip"

    def work() -> None:
        plan = plan_export(
            state.runtime.paths, station, _parts_query(parts), models=models, settings=settings
        )
        write_package(plan, dest)

    await _run(work)
    return FileResponse(
        dest,
        media_type="application/zip",
        filename=name,
        background=BackgroundTask(lambda: dest.unlink(missing_ok=True)),
    )


def _staging(state: AppState, token: str) -> Path:
    if not TOKEN.match(token):
        raise HTTPException(404, "unknown import")
    d = _dir(state) / "incoming" / token
    if not (d / "package").is_dir():
        raise HTTPException(404, "unknown or expired import: upload the package again")
    return d


def _package(d: Path) -> Package:
    raw = yaml.safe_load((d / "manifest.yaml").read_text(encoding="utf-8"))
    return Package(d / "package", Manifest.model_validate(raw))


@router.post("/api/transfer/import", response_model=ImportUploadOut)
async def upload_package(
    request: Request,
    state: AppState = Depends(get_state),
    filename: str = Query("package.zip", description="Original file name (shown back)"),
    upload: str | None = Query(None, description="A finished /api/uploads id instead of a body (big files)"),
) -> ImportUploadOut:
    """Upload a part package (raw .zip body, or ``upload`` = a file sent in pieces to /api/uploads).
    It is checked (every file's SHA-256) and extracted; nothing is changed yet. The plan lists what
    applying it would add or replace."""
    root = _dir(state) / "incoming"
    _cleanup(root)
    token = uuid.uuid4().hex
    d = root / token
    d.mkdir(parents=True)
    zip_path = d / "upload.zip"
    try:
        size = 0
        if upload:
            size = take_upload(state.runtime.paths, upload, zip_path)
        else:
            with zip_path.open("wb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_PACKAGE:
                        raise HTTPException(413, "package larger than 16 GB")
                    await run_in_threadpool(f.write, chunk)
        if size == 0:
            raise HTTPException(422, "empty upload")
        rt = state.runtime

        def work() -> ImportPlan:
            pkg = open_package(zip_path, d / "package")
            (d / "manifest.yaml").write_text(
                yaml.safe_dump(pkg.manifest.model_dump(mode="json", by_alias=True), allow_unicode=True),
                encoding="utf-8",
            )
            zip_path.unlink()
            return plan_import(rt.paths, rt.config.id, pkg, rt.production.enabled)

        plan = await _run(work)
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    name = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1][:200]
    return ImportUploadOut(token=token, file_name=name, plan=plan)


@router.get("/api/transfer/import/{token}", response_model=ImportPlan)
async def import_plan(token: str, state: AppState = Depends(get_state)) -> ImportPlan:
    """The plan of an uploaded package again (e.g. after changing something on this machine)."""
    d = _staging(state, token)
    rt = state.runtime
    return await _run(lambda: plan_import(rt.paths, rt.config.id, _package(d), rt.production.enabled))


@router.post("/api/transfer/import/{token}/apply", response_model=ImportResult)
async def apply_package(token: str, body: ImportChoice, state: AppState = Depends(get_state)) -> ImportResult:
    """Import the chosen parts. Replaced files are backed up first (``backup`` in the answer)."""
    d = _staging(state, token)
    rt = state.runtime

    def work() -> ImportResult:
        res = apply_import(
            rt.paths,
            rt.config.id,
            _package(d),
            body,
            rt.production.enabled,
            named=rt.inspector.on_classes_named,
            hold=rt.part_files,
        )
        rt.models_changed(set(res.aliases_set))  # loaded now, not at the next press
        shutil.rmtree(d, ignore_errors=True)
        return res

    res = await _run(work)
    if res.model_repo or res.models_online:  # get the models now (自動更新 off: only look)
        with contextlib.suppress(UpdateError):  # an update runs already
            rt.model_updates.check()
    for rid in res.offsets_written:
        rt.bus.publish("calibration.saved", kind="part_adjust", recipe_id=rid)
    rt.bus.publish("parts.changed", imported=res.imported)
    rt.bus.publish("production.settings", part=None)
    return res


@router.delete("/api/transfer/import/{token}", status_code=204)
async def discard_package(token: str, state: AppState = Depends(get_state)) -> Response:
    """Throw away an uploaded package without importing it."""
    shutil.rmtree(_staging(state, token), ignore_errors=True)
    return Response(status_code=204)
