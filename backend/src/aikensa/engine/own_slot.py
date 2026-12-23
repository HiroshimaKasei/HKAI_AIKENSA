"""A model slot shared by several part files, and a model that does not fit one of them.

828XXW0X0P and 828XXW0X0P_CLIPSOUNYUUKI use the same detector. Trained again without HOLE it fits the first
one; the second one looks for HOLE. That part then gets a slot of its own (``<part file>/<slot>@current``)
with a model it fits, and the shared slot is free for the new one: neither part changes what it inspects.
Only that slot is split off: the part's other models are updated as before.

The change is no 元に戻す step: nobody made it, and every older step names the shared slot anyway.
A part file that comes back with the shared slot (元に戻す, an earlier version, an import) is looked at
again (`repair`).
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable
from typing import Any

from aikensa.domain.recipe import PartFile
from aikensa.engine import part_edit as pe
from aikensa.engine.class_names import uses_ids
from aikensa.engine.model_assign import check_assignment
from aikensa.inference.registry import ALIAS

log = logging.getLogger(__name__)


class OwnSlotError(ValueError):
    pass


def slots_of(pf: PartFile, alias: str) -> list[tuple[str, str]]:
    """(recipe, model name) pairs of the part file on this alias."""
    out = []
    for rid in pf.recipe_ids():
        try:
            models = pf.resolve(rid.partition("/")[2] or None).models
        except Exception:  # an invalid part is reported on its own page
            continue
        out += [(rid, name) for name, ref in models.items() if ref.alias == alias]
    return out


def lost_classes(insp: Any, pf: PartFile, alias: str, sha256: str) -> list[str] | None:
    """Classes the part file asks for that the checkpoint does not have; None = it cannot be used at all."""
    lost: dict[str, None] = {}
    for rid, name in slots_of(pf, alias):
        try:
            chk = check_assignment(insp.registry, insp.compiled(rid), name, sha256)
        except Exception:
            return None
        if chk.blocking or chk.moved:
            return None
        lost |= dict.fromkeys(str(c.key) for c in chk.classes if c.status == "unknown_class")
    return list(lost)


def parts_on(insp: Any, alias: str) -> list[PartFile]:
    return [pf for pf in insp.library.files().values() if slots_of(pf, alias)]


def misfits(insp: Any, alias: str, sha256: str) -> list[PartFile]:
    """Part files on the slot that ask for a class this checkpoint does not have, when it fits others there.
    Empty when it fits all, or none, or when one of them cannot use it for another reason."""
    files = parts_on(insp, alias)
    lost = {pf.file_id: lost_classes(insp, pf, alias, sha256) for pf in files}
    if any(x is None for x in lost.values()) or not any(x == [] for x in lost.values()):
        return []
    return [pf for pf in files if lost[pf.file_id]]


def keep_apart(insp: Any, alias: str, sha256: str, released: Collection[str] = ()) -> list[PartFile]:
    """``misfits`` of a checkpoint about to be linked, when every one of them can get a slot of its own: with
    a model of this PC, or (nothing linked here yet) with the one ``released`` for that slot."""
    parts = misfits(insp, alias, sha256)
    for pf in parts:
        new = own_alias(insp, pf, alias) if can_split(pf) else None
        if new is None or (model_for(insp, pf, alias, new) is None and new not in released):
            return []
    return parts


def can_split(pf: PartFile) -> bool:
    if pf.builtin or pf.path is None:
        return False
    try:
        return not any(
            uses_ids(pf.resolve(v)) or "models" in ((pf.raw.get("variants") or {}).get(v) or {})
            for v in (pf.variants or [None])
        )
    except Exception:  # a variant that is not valid: the file is not touched
        return False


def model_for(insp: Any, pf: PartFile, alias: str, own: str | None = None) -> str | None:
    """The model for the part's own slot: what that slot has already, else the one linked to the shared slot
    now, else the newest earlier one there, whichever first has every class the part asks for."""
    here = insp.registry.aliases()
    shas = [here.get(own) if own else None, here.get(alias)]
    if alias in here:
        shas += [h["sha256"] for h in insp.registry.alias_detail(alias)["history"]]
    for sha in dict.fromkeys(shas):
        try:
            if sha and insp.registry.path(sha).is_file() and lost_classes(insp, pf, alias, sha) == []:
                return str(sha)
        except KeyError:  # removed from this PC
            continue
    return None


def own_alias(insp: Any, pf: PartFile, alias: str) -> str | None:
    """The name of the part's own slot in place of the shared ``alias`` (None: it cannot have one)."""
    slot = next((n for n, r in (pf.raw.get("models") or {}).items() if (r or {}).get("alias") == alias), None)
    if slot is None:
        return None
    used = {
        ref.get("alias")
        for f in insp.library.files().values()
        for ref in (f.raw.get("models") or {}).values()
        if isinstance(ref, dict)
    }
    names = [f"{pf.file_id}/{slot}@current", *(f"{pf.file_id}/{slot}-{i}@current" for i in range(2, 50))]
    return next((a for a in names if a not in used and ALIAS.match(a)), None)


def own_slot(
    insp: Any, file_id: str, alias: str, note: str, unlinked: bool = False
) -> tuple[str, str | None]:
    """Give the part file its own slot in place of the shared ``alias``, with ``model_for`` it. ``unlinked``:
    also without a model (it comes with the release). Returns the new alias and its checkpoint."""
    pf = insp.library.files().get(file_id)
    if pf is None:
        raise KeyError(f"part '{file_id}' not found")
    new = own_alias(insp, pf, alias)
    if new is None or not can_split(pf):
        raise OwnSlotError(f"{file_id} cannot get a slot of its own for '{alias}'")
    sha = model_for(insp, pf, alias, new)
    if sha is None and not unlinked:
        raise OwnSlotError(f"no model of '{alias}' on this PC has every class {file_id} asks for")
    assert pf.path is not None
    text = pf.path.read_text("utf-8")
    for n, ref in (pf.raw.get("models") or {}).items():
        if (ref or {}).get("alias") == alias:
            text = pe.set_model_alias(text, n, new)
    pe.check_text(pf, text, insp.library.reasons)
    if sha is not None and insp.registry.aliases().get(new) != sha:
        insp.registry.branch_alias(new, alias, sha, note)  # first: the part is never without a model
    pe.write_text(insp.paths, pf, text, keep=pe.history_dir(insp.paths, file_id) / "own-slot")
    if insp.on_classes_named is not None:  # still the version it was; changed on the publishing PC (renamed)
        insp.on_classes_named(pf)
    log.info("%s keeps %s on its own slot %s (%s)", file_id, (sha or "no model yet")[:12], new, note)
    return new, sha


def repair(insp: Any, aliases: Iterable[str] | None = None, files: Iterable[str] | None = None) -> list[str]:
    """Part files that are (again) on a shared slot whose linked model lacks a class they ask for, while it
    fits others there: on their own slot, when this PC has a model for it. ``aliases`` / ``files``: only
    these slots, only the slots of these parts (None = every one). Returns the part files changed."""
    here, all_files = insp.registry.aliases(), insp.library.files()
    look = set(aliases or [])
    for fid in all_files if aliases is None and files is None else files or []:
        if fid in all_files:
            refs = (all_files[fid].raw.get("models") or {}).values()
            look |= {str(r.get("alias")) for r in refs if isinstance(r, dict)}
    done = []
    for alias in sorted(look & set(here)):
        for pf in misfits(insp, alias, here[alias]):
            try:
                own_slot(
                    insp, pf.file_id, alias, f"kept: the model of {alias} does not have every class of it"
                )
            except Exception as exc:  # it stays; its page and the model page say what is missing
                log.warning("%s on %s: %s", pf.file_id, alias, exc)
                continue
            done.append(pf.file_id)
    return done
