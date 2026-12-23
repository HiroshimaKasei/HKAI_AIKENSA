"""Detector classes in part files by name instead of by id.

A class id is only the position of a name in the list a model was trained with: a retrained model can have
the same names in another order. The clip order checks (``class_sequence_check``) of the older part files list
ids, so such a model would take one clip colour for another without a word. ``name_classes`` rewrites them
with the names, and from then on only the names have to be right. It runs at the start, before a model is
linked and after a part is imported; a file without ids is left alone. The earlier file goes to
``part_history/<file>/class-ids/``, not into the 元に戻す steps: nothing a person changed is undone there.

**Which model's names?** Of the one that was linked **when the list was written** (:func:`_written`), not of
the one linked now: an older program may have linked a detector with another order already (2026-12-22,
828XXW0X0P: id 0 was WHITECLIP, then BROWNCLIP). A part file from outside (:func:`came_from`: a package, a
version from the server) means the model that came with it, else the one linked here at its time.
"""

from __future__ import annotations

import copy
import json
import logging
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

from aikensa.core.paths import AppPaths
from aikensa.domain.recipe import PartFile, Recipe, load_part_file
from aikensa.engine import part_edit as pe
from aikensa.engine.model_check import CLASS_LISTS, CLASS_SINGLES, class_refs, model_of, spelled
from aikensa.engine.runner import compile_recipe

log = logging.getLogger(__name__)
_lock = threading.Lock()
IMPORT = timedelta(hours=1)  # a package is unpacked, looked at and then imported within this time

Path_ = tuple[str, ...]


class _Skip(Exception):
    """This file keeps its ids (and why)."""


class OtherModel(_Skip):
    """The ids belong to an older model that this PC does not know."""


@dataclass(frozen=True)
class Origin:
    """Where a part file from outside came from: what its class ids mean."""

    when: datetime  # it was made then
    models: dict[str, str] = field(default_factory=dict)  # alias -> the checkpoint that came with it

    @classmethod
    def of_package(cls, created_at: str, models: dict[str, str]) -> Origin:
        try:
            when = datetime.fromisoformat(created_at).replace(tzinfo=None)
        except ValueError:
            when = datetime.now()
        return cls(when, dict(models))


def _origin_file(paths: AppPaths, file_id: str) -> Path:
    return pe.history_dir(paths, file_id) / "class-ids" / "from.json"


def came_from(paths: AppPaths, part_file: Path, origin: Origin) -> None:
    """Note where the part file just put in its place came from, until its ids are names."""
    f = _origin_file(paths, part_file.stem)
    f.parent.mkdir(parents=True, exist_ok=True)
    body = {"when": origin.when.isoformat(), "models": origin.models, "file": part_file.stat().st_mtime}
    f.write_text(json.dumps(body, indent=1), encoding="utf-8")


def origin_of(paths: AppPaths, pf: PartFile) -> Origin | None:
    """Where the part file came from (None: from this PC, also when 元に戻す went back to before it came)."""
    f = _origin_file(paths, pf.file_id)
    if pf.path is None or not f.is_file():
        return None
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if pf.path.stat().st_mtime < d["file"]:
            return None
        return Origin(datetime.fromisoformat(d["when"]), dict(d["models"]))
    except (ValueError, KeyError, TypeError) as exc:
        log.error("ignoring %s: %s", f, exc)
        return None


def _trained_after(info: dict[str, Any], when: datetime) -> bool:
    """The checkpoint was trained after ``when`` (False when it does not say)."""
    try:
        made = datetime.fromisoformat(str(info.get("trained_at")))
    except ValueError:
        return False
    return made.replace(tzinfo=None) > when


def _names(registry: Any, sha: str) -> dict[int, str]:
    return {int(k): str(n) for k, n in registry.info(sha)["names"].items()}


def _as_now(names: dict[int, str], linked: dict[int, str]) -> dict[int, str]:
    """A class that only has another spelling in the model linked now (CLIP_WHITE / CLIPWHITE): its name
    there. Programs that read ids took such a model without a word."""
    have = set(linked.values())
    return {
        i: next((x for x in linked.values() if n not in have and spelled(x) == spelled(n)), n)
        for i, n in names.items()
    }


def _outside_table(registry: Any, origin: Origin, alias: str) -> dict[int, str]:
    """The classes the ids of a part file from outside mean."""
    try:
        sha = origin.models.get(alias) or registry.linked_at(alias, origin.when)
        names, late = _names(registry, sha), _trained_after(registry.info(sha), origin.when)
        if alias in registry.aliases():
            names = _as_now(names, _names(registry, registry.resolve_alias(alias).sha256))
    except Exception as exc:
        raise _Skip(f"model {alias or '(a file)'} is not available: {exc}") from None
    if late and alias not in origin.models:
        raise OtherModel(
            f"it lists its clips by class id of an older model of {alias}, which is not on this PC "
            f"(the part is from {origin.when:%Y-%m-%d}, the model was trained later)"
        )
    return names


def _here_table(registry: Any, file_id: str, written: datetime, alias: str) -> dict[int, str]:
    """The classes the ids of a part file of this PC mean: of the model linked when they were written. An
    import links the models just after it unpacked the part file."""
    try:
        sha = registry.linked_at(alias, written, IMPORT)
        names, now = _names(registry, sha), registry.resolve_alias(alias).sha256
        names = _as_now(names, _names(registry, now))
        if sha != now and names != _names(registry, now):
            log.warning(
                "%s: its class ids are from %s (%s), not from the model linked to %s now",
                file_id, written.strftime("%Y-%m-%d %H:%M"), registry.entry(sha).file, alias,
            )  # fmt: skip
        return names
    except Exception as exc:
        raise _Skip(f"model {alias or '(a file)'} is not available: {exc}") from None


def other_model(pf: PartFile, registry: Any, origin: Origin) -> str | None:
    """Why the class ids of a part file about to come in cannot be understood here (None = they can, or its
    model is not here yet)."""
    if pf.raw.get("status") == "draft":
        return None
    try:
        named_text(pf, lambda alias, _: _outside_table(registry, origin, alias))
    except OtherModel as exc:
        return str(exc)
    except Exception:  # anything else is found (and told) where the part is used
        return None
    return None


def uses_ids(rec: Recipe) -> bool:
    return any(_is_id(r.key) for r in class_refs(compile_recipe(rec), with_off=True))


def _is_id(k: Any) -> bool:
    return isinstance(k, int) and not isinstance(k, bool)


def _writes(rec: Recipe, table: Callable[[str], dict[int, str]] | None) -> dict[Path_, Any]:
    """The values of one resolved recipe that name a class by id, with the names instead (``table`` None: with
    the ids themselves, to compare two files)."""
    c = compile_recipe(rec)
    steps = {s.cfg.id: s for s in c.steps}
    out: dict[Path_, Any] = {}

    def name(sid: str, k: Any) -> Any:
        if not _is_id(k) or table is None:
            return k
        model = model_of(steps, sid)
        if model is None:
            raise _Skip(f"{sid}: cannot tell which model class {k} belongs to")
        names = table(model)
        if k not in names:
            raise _Skip(f"{sid}: model '{model}' has no class id {k}")
        if list(names.values()).count(names[k]) > 1:
            raise _Skip(f"{sid}: model '{model}' has two classes named {names[k]}")
        return names[k]

    for s in c.steps:
        p: Any = s.params
        sid = s.cfg.id
        for f in CLASS_LISTS:
            v = getattr(p, f, None)
            if isinstance(v, list) and any(_is_id(k) for k in v):
                out[("steps", sid, f)] = [name(sid, k) for k in v]
        for f in CLASS_SINGLES:
            v = getattr(p, f, None)
            if _is_id(v):
                out[("steps", sid, f)] = name(sid, v)
        v = getattr(getattr(p, "select", None), "classes", None)
        if v and any(_is_id(k) for k in v):
            out[("steps", sid, "select", "classes")] = [name(sid, k) for k in v]
        if s.cfg.step == "class_sequence_check" and p.by == "id":
            named = isinstance(p.expect, str)
            order = [name(sid, int(k)) for k in (rec.spec.get(p.expect, []) if named else p.expect)]
            src = steps.get(p.source)
            keep = getattr(src.params, "keep_classes", None) if src is not None else None
            by_name = table is not None and keep and all(isinstance(k, str) for k in keep)
            if by_name and (odd := set(order) - set(keep)):
                # the filter goes by name: the ids do not fit the linked model any more
                raise _Skip(f"{sid}: its ids are {', '.join(sorted(odd))} in the linked model, not in {keep}")
            path: Path_ = ("spec", p.expect) if named else ("steps", sid, "expect")
            if out.setdefault(path, order) != order:
                raise _Skip(f"{sid}: its list is used for two models")
            out[("steps", sid, "by")] = "name"
    return out


def _with(dump: dict[str, Any], writes: dict[Path_, Any]) -> dict[str, Any]:
    out = copy.deepcopy(dump)
    for path, value in writes.items():
        cur: Any = out
        rest = path
        if path[0] == "steps":
            cur, rest = next(s for s in out["pipeline"] if s["id"] == path[1]), path[2:]
        for k in rest[:-1]:
            cur = cur[k]
        cur[rest[-1]] = value
    return out


def _written(paths: AppPaths, pf: PartFile, variant: str | None) -> datetime:
    """When the class ids of a variant were written: the time of the oldest of the file and its 元に戻す steps
    that has the same ones (a step keeps the time of the file it is a copy of). A draft does not count: its
    model was still being chosen, 公開 says which one its ids mean."""
    assert pf.path is not None
    ids = _writes(pf.resolve(variant), None)
    first = pf.path.stat().st_mtime
    for f in pe.backups(paths, pf.file_id):  # newest first
        try:
            old = load_part_file(f, pf.file_id)
            theirs = _writes(old.resolve(variant), None)
            if not theirs:  # names already: someone saved over them at the same moment
                continue
            if theirs != ids or old.raw.get("status") == "draft":
                break
        except Exception:  # the variant came later, or the file is from a much older program
            break
        first = min(first, f.stat().st_mtime)
    return datetime.fromtimestamp(first)


def named_text(pf: PartFile, table: Callable[[str, str | None], dict[int, str]]) -> str | None:
    """The part file's text with names for ids (None = it has none). ``table``: model alias / file and variant
    -> its classes. Every variant is compared: nothing but those values may differ."""
    assert pf.path is not None
    variants: list[str | None] = list(pf.variants) or [None]
    recs = {v: pf.resolve(v) for v in variants}

    def tables(rec: Recipe, v: str | None) -> Callable[[str], dict[int, str]]:
        def of(model: str) -> dict[int, str]:
            ref = rec.models[model]
            return table(ref.alias or "", v)

        return of

    writes = {v: _writes(r, tables(r, v)) for v, r in recs.items() if uses_ids(r)}
    if not writes:
        return None
    text, now = pf.path.read_text(encoding="utf-8"), pf
    for v, w in writes.items():
        text = pe.edit_text(now, text, v, w)
        now = pe.parse_text(pf, text)
    for v, r in recs.items():
        want = _with(r.model_dump(mode="json"), writes.get(v, {}))
        if now.resolve(v).model_dump(mode="json") != want:
            raise _Skip(f"{v or pf.file_id}: its variants share a list but not the model")
    return text


def _write(paths: AppPaths, pf: PartFile, text: str) -> None:
    """Replace the file; the one with ids is kept beside the undo steps, not as one of them."""
    if pf.path is None or load_part_file(pf.path).raw != pf.raw:  # never over what someone saved just now
        raise _Skip("it was changed at the same moment (names from the next start or link on)")
    keep = _origin_file(paths, pf.file_id).parent
    pe.write_text(paths, pf, text, keep)
    _origin_file(paths, pf.file_id).unlink(missing_ok=True)


def too_old_for(paths: AppPaths, pf: PartFile, registry: Any, sha256: str) -> bool:
    """The part file came from outside with ids, and this checkpoint was trained after it was made: nobody
    can tell what the ids mean in it."""
    origin = origin_of(paths, pf)
    return origin is not None and _trained_after(registry.info(sha256), origin.when)


def _table_of(
    paths: AppPaths, pf: PartFile, registry: Any, origin: Origin | None
) -> Callable[[str, str | None], dict[int, str]]:
    written = cache(lambda variant: _written(paths, pf, variant))
    here = cache(lambda alias, when: _here_table(registry, pf.file_id, when, alias))

    def table(alias: str, variant: str | None) -> dict[int, str]:
        if origin is not None:
            return _outside_table(registry, origin, alias)
        return here(alias, written(variant))

    return table


def name_classes(
    paths: AppPaths,
    library: Any,
    registry: Any,
    files: Iterable[str] | None = None,
    saved: Callable[[PartFile], None] | None = None,
    as_linked: bool = False,
) -> list[str]:
    """Rewrite the part files (``files``; None = all of this PC) that name classes by id. Drafts wait for
    公開 (their model is still being chosen), built-in parts are the program's. A file whose model is not
    here, or whose ids do not fit it, stays as it is (logged). ``saved`` gets the part as it was. Returns the
    names of the files written. ``as_linked``: the ids mean the models linked now."""
    only = None if files is None else set(files)
    done: list[str] = []
    with _lock:
        for fid, pf in library.files().items():
            if (only is not None and fid not in only) or pf.builtin or pf.path is None:
                continue
            if pf.raw.get("status") == "draft":
                _origin_file(paths, fid).unlink(missing_ok=True)  # its ids are set for the model linked now
                continue
            origin = Origin(datetime.now(), registry.aliases()) if as_linked else origin_of(paths, pf)
            try:
                text = named_text(pf, _table_of(paths, pf, registry, origin))
                if text is None:
                    _origin_file(paths, fid).unlink(missing_ok=True)
                    continue
                pe.check_text(pf, text, library.reasons)
                _write(paths, pf, text)
            except _Skip as exc:
                log.warning("%s still names clip classes by id: %s", fid, exc)
                continue
            except Exception as exc:  # an invalid part file is reported on its own page
                log.warning("%s: its clip classes were not changed to names: %s", fid, exc)
                continue
            log.info("%s: clip classes are named by name now, no longer by id", fid)
            done.append(fid)
            if saved is not None:
                try:
                    saved(pf)
                except Exception:  # the other parts must still get their names
                    log.exception("%s: the change to names was not noted", fid)
    return done
