"""新規品番 (docs/WORKFLOW_DESIGN.md §3.4): templates, a new part file (a draft: copy or template), its
checklist, a test on the images データ収集 saved, 公開 and removing a draft. Code: ``engine/new_part.py``."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from aikensa.api.deps import AppState, get_state
from aikensa.api.routes.variants import _call, _file
from aikensa.engine import new_part as N
from aikensa.engine import part_trash
from aikensa.engine.part_edit import history_dir

log = logging.getLogger(__name__)
router = APIRouter(tags=["parts"])


class PartTemplateOut(BaseModel):
    id: str
    label: dict[str, str | None]
    help: dict[str, str | None] | None = None


class NewPartIn(BaseModel):
    file_id: str = Field(description="Name of the new part file (without .yaml); usually the part number")
    part_number: str
    name_ja: str
    name_en: str = ""
    side: Literal["LH", "RH"] | None = None
    customer: str = Field(description="Folder under data/parts (e.g. NISSAN)")
    vehicle: str = Field(description="Folder under the customer (e.g. M_J42U)")
    source: str | None = Field(None, description="Recipe id of the part to copy (or give template)")
    template: str | None = Field(None, description="Template id (config/part_templates/templates.yaml)")
    models: Literal["own", "share"] = Field(
        "own",
        description="Copy only: own = new aliases <file>/<role>@current starting at the same models; "
        "share = the source's aliases (one model update changes both parts)",
    )


class NewPartOut(BaseModel):
    file_id: str
    recipe_id: str
    part_file: str
    linked: list[str] = Field(description="Model aliases linked for the new part (own copies)")


class DraftItemOut(BaseModel):
    key: Literal["identity", "images", "crop", "scale", "clips", "models", "test"]
    status: Literal["ok", "warn", "todo", "info"] = Field(
        description="ok = done; warn = still as created / not done (publish allowed); todo = blocks 公開; "
        "info = nothing to compare with (draft not made with 新規)"
    )
    detail: str | None = None


class DraftImagesOut(BaseModel):
    folder: str = Field(description="データ収集 base folder searched (every sub-folder)")
    ok: int
    ng: int
    other: int = Field(description="Images of the part without OK_ / NG_ at the start of the name")


class DraftTestRowOut(BaseModel):
    file: str
    recipe_id: str
    expected: Literal["OK", "NG"]
    status: str | None
    reason: str | None
    error: str | None
    passed: bool


class DraftTestOut(BaseModel):
    at: str
    total: int
    passed: int
    seconds: float
    stale: bool = Field(False, description="The part file changed after this test")
    rows: list[DraftTestRowOut]


class DraftOut(BaseModel):
    file_id: str
    draft: bool
    created: dict[str, str | None] | None = Field(
        None, description="How 新規 made it (source / template, when)"
    )
    items: list[DraftItemOut]
    images: DraftImagesOut
    test: DraftTestOut | None
    publishable: bool
    blockers: list[str]


def _root(state: AppState) -> Path:
    return state.runtime.acquisition.root()


def _draft_out(state: AppState, file_id: str) -> DraftOut:
    return DraftOut.model_validate(N.checklist(state.runtime.inspector, file_id, _root(state)))


@router.get("/api/part-templates", response_model=list[PartTemplateOut])
async def part_templates(state: AppState = Depends(get_state)) -> list[PartTemplateOut]:
    """Templates a new part can start from (config/part_templates/templates.yaml), in their order."""

    def work() -> list[PartTemplateOut]:
        out = []
        for tid, e in N.load_templates(state.runtime.inspector.paths).items():
            hlp = e.help.model_dump() if e.help else None
            out.append(PartTemplateOut(id=tid, label=e.label.model_dump(), help=hlp))
        return out

    return await _call(work)


@router.post("/api/part-files", response_model=NewPartOut)
async def create_part(body: NewPartIn, state: AppState = Depends(get_state)) -> NewPartOut:
    """新規: a new part file as a draft (not on 品番選択, not inspected until 公開)."""

    def work() -> NewPartOut:
        insp = state.runtime.inspector
        req = N.NewPart(**body.model_dump())
        dest, linked = N.create(insp.paths, insp.library, insp.registry, req, insp.library.reasons)
        state.runtime.bus.publish("production.settings", part=body.file_id)
        try:
            rel = dest.relative_to(insp.paths.home).as_posix()
        except ValueError:
            rel = str(dest)
        return NewPartOut(file_id=body.file_id, recipe_id=body.file_id, part_file=rel, linked=linked)

    return await _call(work)


@router.get("/api/part-files/{file_id}/draft", response_model=DraftOut)
async def draft_checklist(file_id: str, state: AppState = Depends(get_state)) -> DraftOut:
    """The checklist of a part file (meant for a draft; a released part gets the same list)."""
    return await _call(lambda: _draft_out(state, file_id))


@router.post("/api/part-files/{file_id}/draft/test", response_model=DraftOut)
async def draft_test(file_id: str, state: AppState = Depends(get_state)) -> DraftOut:
    """テスト: run the part on its images from データ収集 (OK_ must give OK, NG_ must give NG). No results
    stored, no PLC output. Can take a minute (up to 40 images)."""

    def work() -> DraftOut:
        N.run_test(state.runtime.inspector, file_id, _root(state))
        return _draft_out(state, file_id)

    return await _call(work)


@router.post("/api/part-files/{file_id}/publish", response_model=DraftOut)
async def publish_part(file_id: str, state: AppState = Depends(get_state)) -> DraftOut:
    """公開: the draft appears on 品番選択 and can be inspected (元に戻す on the part page makes it a draft
    again). Refused while its models are not ready."""

    def work() -> DraftOut:
        N.publish(state.runtime.inspector, _file(state, file_id), _root(state))
        log.info("part file %s published", file_id)
        state.runtime.bus.publish("production.settings", part=file_id)
        return _draft_out(state, file_id)

    return await _call(work)


@router.delete("/api/part-files/{file_id}", response_model=dict[str, str])
async def remove_part(file_id: str, state: AppState = Depends(get_state)) -> dict[str, str]:
    """品番を削除 (a draft or a released part of this PC): the part file and its pictures go to
    part_history/<file>/deleted/<time>/ and can be put back (/api/deleted-parts/.../restore). Results, models,
    camera offsets and versions on the server stay. Refused for a part that comes with the program and for the
    part selected for inspection."""

    def work() -> dict[str, str]:
        pf = _file(state, file_id)
        if any(p.split("/")[0] == file_id for p in state.runtime.production.parts()):
            raise HTTPException(409, f"{file_id} is selected for inspection: select another part first")
        paths = state.runtime.inspector.paths
        e = part_trash.delete(paths, pf, paths.parts_dir)
        dest = history_dir(paths, file_id) / "deleted" / e.stamp / e.files[0]
        log.info("part %s deleted: moved to %s", file_id, dest)
        state.runtime.bus.publish("parts.changed", deleted=[file_id])
        state.runtime.bus.publish("production.settings", part=file_id)
        return {"moved_to": str(dest)}

    return await _call(work)


class DeletedPartOut(BaseModel):
    file_id: str
    stamp: str = Field(description="Pass to restore")
    path: str = Field(description="Where it was, relative to the parts folder")
    deleted_at: str
    draft: bool
    part_numbers: list[str]
    name: dict[str, str]
    exists: bool = Field(description="A part with this file id is on this PC again (restore refused)")


@router.get("/api/deleted-parts", response_model=list[DeletedPartOut])
async def deleted_parts(state: AppState = Depends(get_state)) -> list[DeletedPartOut]:
    """Parts deleted on this PC that can be put back, newest first."""

    def work() -> list[DeletedPartOut]:
        here = set(state.runtime.inspector.library.files())
        return [
            DeletedPartOut(**e.model_dump(exclude={"files"}), exists=e.file_id in here)
            for e in part_trash.deleted(state.runtime.inspector.paths)
        ]

    return await _call(work)


@router.post("/api/deleted-parts/{file_id}/{stamp}/restore", response_model=dict[str, str])
async def restore_part(file_id: str, stamp: str, state: AppState = Depends(get_state)) -> dict[str, str]:
    """Put a deleted part back where it was."""

    def work() -> dict[str, str]:
        paths = state.runtime.inspector.paths
        here = set(state.runtime.inspector.library.files())
        with state.runtime.part_files:
            dest = part_trash.restore(paths, file_id, stamp, here, paths.parts_dir)
            log.info("part %s restored: %s", file_id, dest)
            state.runtime.inspector.part_came_back(file_id)
        state.runtime.bus.publish("parts.changed", restored=[file_id])
        state.runtime.bus.publish("production.settings", part=file_id)
        return {"restored_to": str(dest)}

    return await _call(work)
