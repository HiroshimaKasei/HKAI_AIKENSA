"""品番・レシピ管理 → アセット管理: part settings on the model repository (``model_updates.part_releases``).

A station takes a part in two steps, like a part package: ``take`` downloads and checks it and answers with
the plan (nothing changed yet), ``take/{token}/apply`` imports it. ``DELETE /api/transfer/import/{token}``
throws a downloaded one away."""

from __future__ import annotations

import contextlib
import shutil
import uuid
from collections.abc import Callable
from typing import Literal

import yaml
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from aikensa.api.deps import AppState, get_state
from aikensa.api.routes.model_updates import ProblemOut, ReleaseOut
from aikensa.api.routes.transfer import ImportUploadOut, _cleanup, _dir, _package, _staging
from aikensa.model_updates.release import UpdateError
from aikensa.transfer.package import (
    ImportChoice,
    ImportPlan,
    ImportResult,
    PackageError,
    apply_import,
    open_package,
    plan_import,
)

router = APIRouter(prefix="/api/part-updates", tags=["part-updates"])


class PartVersionOut(BaseModel):
    number: int
    created_at: str
    publisher: str
    note: str
    size: int


class PartRowOut(BaseModel):
    file_id: str
    vehicle: str | None
    numbers: list[str]
    name: dict[str, str]
    state: Literal["only_here", "new", "same", "update", "changed", "archived"] = Field(
        description="only_here = not on the server; new = only on the server; update = the server has a "
        "newer version; changed = differs from every version on the server (edited on this PC)"
    )
    draft: bool
    builtin: bool = Field(
        description="Comes with the program (日常点検 gauge): only this PC's crop values (crop, rotation, "
        "mm/px, windows) and camera offsets are published and taken, never its file"
    )
    here_number: int | None = Field(description="Version on the server that this PC holds")
    taken: int | None = Field(description="Version this PC took last")
    versions: list[PartVersionOut] = Field(description="Newest first")
    models_unpublished: list[str] = Field(
        description="Model slots of the part that are not in the model release"
    )
    crop_same: bool | None = Field(
        description="This PC's crop is the newest version's (None = not both there)"
    )
    offsets_same: bool | None = Field(
        description="This PC's camera offsets of the part are the newest version's"
    )
    server_offsets: bool = Field(description="The newest version carries camera offsets")
    archived: str | None = Field(description="When the publishing PC archived it")
    publishable: bool = Field(description="Differs from the server (or is not there); see problem")
    problem: ProblemOut | None = Field(description="Why it cannot be published (publishing page only)")


class PartUpdatesOut(BaseModel):
    configured: bool
    source: str | None
    publisher: str | None = Field(description="Name of this PC when it may publish")
    release: ReleaseOut | None
    checked_at: str | None
    problem: ProblemOut | None
    rows: list[PartRowOut]


class TakeIn(BaseModel):
    file_id: str = Field(max_length=200)
    number: int | None = Field(None, description="Version to take; none = the newest")


class TakeOut(ImportUploadOut):
    number: int = Field(description="Version downloaded")
    models_unreleased: list[str] = Field(
        description="Model slots the part needs that are neither on this PC nor in the model release"
    )


class TakeChoiceIn(BaseModel):
    crop: bool = Field(
        True,
        description="Take the server's crop (false = keep this PC's); the gauge: its crop, rotation, mm/px "
        "and windows",
    )
    offsets: bool = Field(False, description="Take the camera offsets of the part (手動補正 品番毎)")


class FilesIn(BaseModel):
    file_ids: list[str] = Field(max_length=500)


class TakenOut(BaseModel):
    result: ImportResult
    state: PartUpdatesOut


class PublishIn(BaseModel):
    file_ids: list[str] = Field(max_length=500)
    note: str = Field("", max_length=500)


class PublishedOut(BaseModel):
    done: list[str] = Field(description="Parts that got a new version")
    state: PartUpdatesOut


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, UpdateError):
        return HTTPException(409, {"code": exc.code, "message": str(exc)})
    return HTTPException(422, str(exc))


async def _state(state: AppState, publishing: bool = False) -> PartUpdatesOut:
    return PartUpdatesOut.model_validate(
        await run_in_threadpool(state.runtime.part_updates.state, publishing)
    )


@router.get("", response_model=PartUpdatesOut)
async def get_part_updates(
    state: AppState = Depends(get_state),
    check: bool = Query(False, description="Read the newest list from the repository first"),
    publishing: bool = Query(False, description="Also say why a part cannot be published"),
) -> PartUpdatesOut:
    """Every part of this PC and of the server, compared (from the list seen last, or read now)."""
    if check:
        with contextlib.suppress(UpdateError):  # the answer carries ``problem``
            await run_in_threadpool(state.runtime.part_updates.check)
    return await _state(state, publishing)


@router.post("/take", response_model=TakeOut)
async def take(body: TakeIn, state: AppState = Depends(get_state)) -> TakeOut:
    """Download a version of a part and check it; nothing is changed yet (the plan says what would)."""
    rt = state.runtime
    root = _dir(state) / "incoming"
    _cleanup(root)
    token = uuid.uuid4().hex
    d = root / token
    d.mkdir(parents=True)

    def work() -> tuple[int, ImportPlan]:
        zp = d / "upload.zip"
        v = rt.part_updates.fetch(body.file_id, body.number, zp)
        pkg = open_package(zp, d / "package")
        if [p.file_id for p in pkg.manifest.parts] != [body.file_id]:
            raise PackageError("the package on the server holds another part")
        (d / "manifest.yaml").write_text(
            yaml.safe_dump(pkg.manifest.model_dump(mode="json", by_alias=True), allow_unicode=True),
            encoding="utf-8",
        )
        (d / "take.yaml").write_text(yaml.safe_dump({"file_id": body.file_id, "number": v.number}), "utf-8")
        zp.unlink()
        return v.number, plan_import(rt.paths, rt.config.id, pkg, rt.production.enabled)

    try:
        number, plan = await run_in_threadpool(work)
        rel = await run_in_threadpool(rt.model_updates.release)
    except (UpdateError, PackageError, ValueError) as exc:
        shutil.rmtree(d, ignore_errors=True)
        raise _err(exc) from None
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    # the gauge's models come with the model releases / SAM 2 of this PC, not with its position
    missing = plan.parts[0].models_missing if plan.parts and not plan.parts[0].builtin else []
    return TakeOut(
        token=token,
        file_name=f"{body.file_id} ({number})",
        plan=plan,
        number=number,
        models_unreleased=[a for a in missing if rel is None or a not in rel.models],
    )


@router.post("/take/{token}/apply", response_model=TakenOut)
async def apply_take(
    token: str, body: TakeChoiceIn | None = None, state: AppState = Depends(get_state)
) -> TakenOut:
    """Import the downloaded part (it replaces this PC's version; the old files go to data/backups)."""
    d = _staging(state, token)
    rt = state.runtime
    meta = yaml.safe_load((d / "take.yaml").read_text("utf-8")) if (d / "take.yaml").is_file() else None
    if not meta:
        raise HTTPException(404, "not a part from the server")

    def work() -> ImportResult:
        b = body or TakeChoiceIn()
        choice = ImportChoice(
            parts=[meta["file_id"]], overwrite=True, crop=b.crop, offsets=b.offsets, settings=b.crop
        )
        res = apply_import(
            rt.paths, rt.config.id, _package(d), choice, rt.production.enabled,
            note=f"server {meta['file_id']} version {meta['number']}",
            named=rt.inspector.on_classes_named, hold=rt.part_files,
        )  # fmt: skip
        rt.models_changed(set(res.aliases_set))
        if meta["file_id"] in res.imported:
            rt.part_updates.taken(meta["file_id"], int(meta["number"]))
        shutil.rmtree(d, ignore_errors=True)
        return res

    try:
        res = await run_in_threadpool(work)
    except (UpdateError, PackageError, ValueError, KeyError) as exc:
        raise _err(exc) from None
    if res.imported:  # the models of a new check come with the model updates
        with contextlib.suppress(UpdateError):
            rt.model_updates.check()
    for rid in res.offsets_written:
        rt.bus.publish("calibration.saved", kind="part_adjust", recipe_id=rid)
    rt.bus.publish("parts.changed", imported=res.imported)
    rt.bus.publish("production.settings", part=None)
    return TakenOut(result=res, state=await _state(state))


@router.post("/publish", response_model=PublishedOut)
async def publish(body: PublishIn, state: AppState = Depends(get_state)) -> PublishedOut:
    """Send part files of this (publishing) PC to the repository as a new list (no station takes them by
    itself)."""
    try:
        done = await run_in_threadpool(state.runtime.part_updates.publish, body.file_ids, body.note)
    except UpdateError as exc:
        raise _err(exc) from None
    return PublishedOut(done=done, state=await _state(state, publishing=True))


async def _change(state: AppState, fn: Callable[[], list[str]]) -> PublishedOut:
    try:
        done = await run_in_threadpool(fn)
    except UpdateError as exc:
        raise _err(exc) from None
    return PublishedOut(done=done, state=await _state(state, publishing=True))


@router.post("/archive", response_model=PublishedOut)
async def archive(body: FilesIn, state: AppState = Depends(get_state)) -> PublishedOut:
    """Withdraw parts from the other PCs (publishing PC); every version stays, ``restore`` offers them."""
    return await _change(state, lambda: state.runtime.part_updates.archive(body.file_ids, True))


@router.post("/restore", response_model=PublishedOut)
async def restore(body: FilesIn, state: AppState = Depends(get_state)) -> PublishedOut:
    """Offer archived parts to the other PCs again (publishing PC)."""
    return await _change(state, lambda: state.runtime.part_updates.archive(body.file_ids, False))


@router.post("/delete", response_model=PublishedOut)
async def delete(body: FilesIn, state: AppState = Depends(get_state)) -> PublishedOut:
    """Remove parts and all their versions from the server (publishing PC). No PC loses its part file; this
    PC can publish it again."""
    return await _change(state, lambda: state.runtime.part_updates.delete(body.file_ids))
