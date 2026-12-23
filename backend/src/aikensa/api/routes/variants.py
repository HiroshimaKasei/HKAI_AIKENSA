"""バリエーション of a part file: list, add, edit (id, part number, name, side), remove, reorder,
基本に戻す, 分ける (docs/WORKFLOW_DESIGN.md §3.4.1). Every change is written into the part file with a backup;
元に戻す: ``POST /api/part-files/<file>/undo`` (the same history as the part's other edits)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Literal, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from aikensa.api.deps import AppState, get_state
from aikensa.domain.recipe import PartFile, load_part_file
from aikensa.engine import variants as V
from aikensa.engine.part_edit import PartEditError, undo_last
from aikensa.engine.part_edit import backups as part_backups
from aikensa.engine.runner import RecipeError

log = logging.getLogger(__name__)
router = APIRouter(tags=["parts"])
T = TypeVar("T")


class VariantOverrideOut(BaseModel):
    path: list[str] = Field(description="e.g. ['spec', 'pitch'] or ['mm_per_px']")
    text: str = Field(description="The variant's own value as YAML text")


class VariantOut(BaseModel):
    id: str
    recipe_id: str
    part_number: str
    name_ja: str
    name_en: str
    side: Literal["LH", "RH"] | None
    own: list[str] = Field(description="Identity fields the variant sets itself (part_number / name / side)")
    overrides: list[VariantOverrideOut]


class VariantsOut(BaseModel):
    file_id: str
    part_file: str | None = Field(None, description="Path of the part file, relative to the install folder")
    variants: list[VariantOut] = Field(description="Empty: the part file has no variants (one part number)")
    part_number: str = Field(description="Part number of the base (the file without variants)")
    selected: str | None = Field(
        None, description="Recipe id being inspected now (it cannot be renamed / removed)"
    )
    backups: int = Field(description="Earlier versions of the part file (元に戻す)")


class VariantIdentityIn(BaseModel):
    id: str
    part_number: str
    name_ja: str
    name_en: str = ""
    side: Literal["LH", "RH"] | None = None


class VariantAddIn(VariantIdentityIn):
    copy_from: str | None = Field(
        None, description="Variant whose own values the new one starts with (None = base)"
    )
    base_id: str | None = Field(
        None, description="A file without variants: the id for its current part number"
    )
    move_from: str | None = Field(
        None,
        description="Recipe id of a part of another part file that moves here as this variant"
        " (same part number; it leaves its own file)",
    )


class VariantOrderIn(BaseModel):
    order: list[str]


class VariantSplitIn(BaseModel):
    file_id: str = Field(description="Name of the new part file (without .yaml)")


async def _call(fn: Callable[[], T]) -> T:
    try:
        return await run_in_threadpool(fn)
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0]) if exc.args else "not found") from None
    except (PartEditError, RecipeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from None


def _files(state: AppState) -> dict[str, PartFile]:
    return state.runtime.inspector.library.files()


def _file(state: AppState, file_id: str) -> PartFile:
    pf = _files(state).get(file_id)
    if pf is None or pf.path is None:
        raise KeyError(f"part '{file_id}' not found")
    return pf


def _out(state: AppState, file_id: str) -> VariantsOut:
    insp = state.runtime.inspector
    pf = _file(state, file_id)
    assert pf.path is not None
    try:
        rel: str | None = pf.path.relative_to(insp.paths.home).as_posix()
    except ValueError:
        rel = str(pf.path)
    return VariantsOut(
        file_id=file_id,
        part_file=rel,
        variants=[VariantOut.model_validate(v) for v in V.summary(pf)],
        part_number=str(pf.raw.get("part_number", "")),
        selected=state.runtime.production.part,
        backups=len(part_backups(insp.paths, file_id)),
    )


def _guard(state: AppState, pf: PartFile, vid: str | None) -> None:
    """The part being inspected keeps its recipe id while it is selected; nothing changes while busy."""
    prod = state.runtime.production
    if prod.state == "busy" and any(p.split("/")[0] == pf.file_id for p in prod.parts()):
        raise HTTPException(409, "an inspection of this part is running: try again in a moment")
    if vid is not None and f"{pf.file_id}/{vid}" in prod.parts():
        raise HTTPException(409, f"{pf.file_id}/{vid} is the part being inspected: select another part first")


def _renamed(state: AppState, old: str, new: str) -> None:
    """The layouts and the PLC functions of this PC name the part by its new recipe id."""
    state.runtime.part_renamed(old, new)
    state.station = state.runtime.config


def _follow(state: AppState, old: str, new: str) -> None:
    """The part being inspected got another recipe id (first variant added, variant renamed): select it under
    the new id, so the 検査 page goes on with the same part. Its counters are per recipe id: they start again
    from 0 under the new id (the inspections stay stored under the old one)."""
    prod = state.runtime.production
    _renamed(state, old, new)
    if prod.selected == old:
        prod.select_part(new)
        log.info("part being inspected %s is now %s", old, new)


def selection(state: AppState, file_id: str) -> tuple[str, str] | None:
    """The part being inspected, if it is one of this part file: (recipe id, part number)."""
    prod = state.runtime.production
    part = prod.part
    if prod.layout is not None or not part or part.split("/")[0] != file_id:  # a layout checks its parts
        return None
    try:
        return part, state.runtime.inspector.recipe(part).part_number
    except Exception:
        return None


def keep_selection(state: AppState, file_id: str, before: tuple[str, str] | None) -> None:
    """After 元に戻す (or a change the recipe ids did not follow): the part being inspected must still exist.
    Gone → the recipe of this file with the same part number is selected (a variant renamed back, the first
    variant undone: ``TP1/RH`` ↔ ``TP1``); none → no part is selected (the operator chooses again), never a
    recipe id that does not exist."""
    prod = state.runtime.production
    if before is None or prod.part != before[0]:
        return
    pf = _files(state).get(file_id)
    ids = ([f"{file_id}/{v}" for v in pf.variants] or [file_id]) if pf else []
    if before[0] in ids:
        return
    same = []
    for rid in ids:
        try:
            if state.runtime.inspector.recipe(rid).part_number == before[1]:
                same.append(rid)
        except Exception:
            continue
    new = same[0] if len(same) == 1 else None
    try:
        prod.select_part(new)
    except Exception as exc:  # e.g. the recipe no longer compiles
        log.warning("part being inspected %s is gone, %s not selectable (%s)", before[0], new, exc)
        prod.select_part(None)
        new = None
    log.info("part being inspected %s is gone: now %s", before[0], new or "no part")


def _numbers(state: AppState, file_id: str) -> dict[str, str]:
    """Recipe id -> part number of a part file as it is now."""
    pf = _files(state).get(file_id)
    out = {}
    for rid in pf.recipe_ids() if pf else []:
        try:
            out[rid] = state.runtime.inspector.recipe(rid).part_number
        except Exception:  # does not resolve: nothing can follow it
            continue
    return out


def undo_file(state: AppState, pf: PartFile) -> None:
    """元に戻す: the previous version of the part file comes back (whatever the last change was). The part
    being inspected and the variants' pictures follow."""
    _guard(state, pf, None)
    insp = state.runtime.inspector
    before = selection(state, pf.file_id)
    was = _numbers(state, pf.file_id)
    with state.runtime.part_files:
        restored = undo_last(pf, insp.library.reasons, insp.paths)
        log.info("part file %s: last change undone", pf.path)
        insp.part_came_back(pf.file_id)
    now = _numbers(state, pf.file_id)
    for old, number in was.items():  # layouts and PLC follow a variant that has its earlier id again
        same = [rid for rid, n in now.items() if n == number]
        if old not in now and len(same) == 1:
            _renamed(state, old, same[0])
    assert pf.path is not None
    V.tidy_pictures(load_part_file(pf.path, pf.file_id), insp.paths, since=restored.stem)
    keep_selection(state, pf.file_id, before)
    state.runtime.bus.publish("production.settings", part=pf.file_id)


def _write(state: AppState, pf: PartFile, text: str, what: str) -> None:
    insp = state.runtime.inspector
    V.save(pf, text, insp.library.reasons, insp.paths, _files(state))
    log.info("part file %s: variants %s", pf.path, what)
    state.runtime.bus.publish("production.settings", part=pf.file_id)


@router.get("/api/part-files/{file_id}/variants", response_model=VariantsOut)
async def list_variants(file_id: str, state: AppState = Depends(get_state)) -> VariantsOut:
    """The variants of a part file: identity and the values each one has of its own."""
    return await _call(lambda: _out(state, file_id))


@router.post("/api/part-files/{file_id}/variants", response_model=VariantsOut)
async def add_variant(file_id: str, body: VariantAddIn, state: AppState = Depends(get_state)) -> VariantsOut:
    """追加: a new part number of this family (a copy of the base or of another variant's own values)."""

    def work() -> VariantsOut:
        pf = _file(state, file_id)
        assert pf.path is not None
        first = not pf.variants
        if first:
            _guard(state, pf, None)
        text = V.add(
            pf, pf.path.read_text(encoding="utf-8"), body.id, body.part_number, body.name_ja, body.name_en,
            body.side, body.copy_from, body.base_id,
        )  # fmt: skip
        if body.move_from:
            src_id, _, src_vid = body.move_from.partition("/")
            src = _file(state, src_id)
            _guard(state, src, src_vid or None)
            if body.move_from in state.runtime.production.parts():
                raise HTTPException(
                    409, f"{body.move_from} is the part being inspected: select another part first"
                )
            if src.resolve(src_vid or None).part_number != body.part_number:
                raise PartEditError(f"{body.move_from} has another part number than {body.part_number}")
            insp = state.runtime.inspector
            what = V.move_in(
                pf, text, body.id, src, src_vid or None, insp.library.reasons, insp.paths, _files(state)
            )
            log.info("part file %s: +%s from %s (%s)", pf.path, body.id, body.move_from, what)
            _renamed(state, body.move_from, f"{pf.file_id}/{body.id}")
            state.runtime.bus.publish("production.settings", part=src.file_id)
            state.runtime.bus.publish("production.settings", part=pf.file_id)
        else:
            _write(state, pf, text, f"+{body.id}")
        if first and body.base_id:  # the current part number is now <file>/<base id>
            _follow(state, pf.file_id, f"{pf.file_id}/{body.base_id}")
        return _out(state, file_id)

    return await _call(work)


@router.put("/api/part-files/{file_id}/variants/{vid}", response_model=VariantsOut)
async def edit_variant(
    file_id: str, vid: str, body: VariantIdentityIn, state: AppState = Depends(get_state)
) -> VariantsOut:
    """編集: id, part number, name and side of a variant (written as the variant's own values)."""

    def work() -> VariantsOut:
        pf = _file(state, file_id)
        assert pf.path is not None
        _guard(state, pf, None)
        text = V.edit(
            pf, pf.path.read_text(encoding="utf-8"), vid, body.id, body.part_number, body.name_ja,
            body.name_en, body.side,
        )  # fmt: skip
        if text == pf.path.read_text(encoding="utf-8"):
            return _out(state, file_id)
        _write(state, pf, text, f"{vid} edited" + (f" (now {body.id})" if body.id != vid else ""))
        if body.id != vid:
            V.rename_picture(pf, vid, body.id, state.runtime.inspector.paths)
            _follow(state, f"{pf.file_id}/{vid}", f"{pf.file_id}/{body.id}")
        return _out(state, file_id)

    return await _call(work)


@router.delete("/api/part-files/{file_id}/variants/{vid}", response_model=VariantsOut)
async def remove_variant(file_id: str, vid: str, state: AppState = Depends(get_state)) -> VariantsOut:
    """削除 (元に戻す brings it back)."""

    def work() -> VariantsOut:
        pf = _file(state, file_id)
        assert pf.path is not None
        _guard(state, pf, vid)
        _write(state, pf, V.remove(pf, pf.path.read_text(encoding="utf-8"), vid), f"-{vid}")
        # its own picture goes to the history (a later variant with the same id must not show it)
        V.tidy_pictures(load_part_file(pf.path, pf.file_id), state.runtime.inspector.paths)
        return _out(state, file_id)

    return await _call(work)


@router.post("/api/part-files/{file_id}/undo", response_model=VariantsOut)
async def undo_part_file(file_id: str, state: AppState = Depends(get_state)) -> VariantsOut:
    """元に戻す: the previous version of the part file (its last change, whichever it was). The part being
    inspected follows (same part number) or is unselected; removed variants get their picture back."""

    def work() -> VariantsOut:
        undo_file(state, _file(state, file_id))
        return _out(state, file_id)

    return await _call(work)


@router.put("/api/part-files/{file_id}/variants-order", response_model=VariantsOut)
async def reorder_variants(
    file_id: str, body: VariantOrderIn, state: AppState = Depends(get_state)
) -> VariantsOut:
    """並べ替え: the order on 品番選択 and in the variant switch."""

    def work() -> VariantsOut:
        pf = _file(state, file_id)
        assert pf.path is not None
        _guard(state, pf, None)
        _write(state, pf, V.reorder(pf, pf.path.read_text(encoding="utf-8"), body.order), "reordered")
        return _out(state, file_id)

    return await _call(work)


@router.delete("/api/part-files/{file_id}/variants/{vid}/override", response_model=VariantsOut)
async def reset_variant_value(
    file_id: str,
    vid: str,
    state: AppState = Depends(get_state),
    path: str = Query(..., description="e.g. spec.pitch or mm_per_px"),
) -> VariantsOut:
    """基本に戻す: the variant drops one value of its own and uses the base's."""

    def work() -> VariantsOut:
        pf = _file(state, file_id)
        assert pf.path is not None
        _guard(state, pf, None)
        text = V.reset(pf, pf.path.read_text(encoding="utf-8"), vid, path.split("."))
        _write(state, pf, text, f"{vid}: {path} back to the base")
        return _out(state, file_id)

    return await _call(work)


@router.post("/api/part-files/{file_id}/variants/{vid}/split", response_model=VariantsOut)
async def split_variant(
    file_id: str, vid: str, body: VariantSplitIn, state: AppState = Depends(get_state)
) -> VariantsOut:
    """分ける: the variant becomes a part file of its own (then it can get other steps / checks)."""

    def work() -> VariantsOut:
        pf = _file(state, file_id)
        insp = state.runtime.inspector
        _guard(state, pf, vid)
        dest = V.split(pf, vid, body.file_id, insp.library.reasons, insp.paths, _files(state))
        log.info("part file %s: variant %s split into %s", pf.path, vid, dest)
        _renamed(state, f"{pf.file_id}/{vid}", body.file_id)
        state.runtime.bus.publish("production.settings", part=pf.file_id)
        return _out(state, file_id)

    return await _call(work)
