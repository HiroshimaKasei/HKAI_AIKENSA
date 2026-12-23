"""AGC part files name the classes of their models, they do not list class ids.

A class id is only the position of a name in the list a model was trained with, and it differs already: the
legacy J59J tape-right models have (MARKER, WS), all others (WS, MARKER). Δx = x(second) - x(first), so a
retrained model with its classes in another order would turn the sign around. ``name_classes`` writes the
names into the part files that still use ids (first = 0, second = 1, the legacy rule), once: at the start,
before ``aikensa models add`` / ``agc import-legacy`` link a model, and when an older version of a file comes
back. The file with ids goes to ``part_history/<id>/class-ids/``. The same idea as ``engine/class_names.py``
for the part files of the 2-camera line.

Names that cannot be told are never guessed: ``by_id`` lists what still goes by id, and such a part is
refused (every position NG with the reason) until the file names its classes. The tray markers need no names:
the number of a marker is in its class name (``m_2``, agc/tray.py).
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from aikensa.agc.parts import CHECK_PHASES, AgcPart, CenterCheck, SideCheck, load_part, save_part

log = logging.getLogger(__name__)
IMPORT = timedelta(hours=1)  # an older import-legacy wrote the part files first, then linked the models
Names = Callable[[str], dict[int, str]]  # model alias -> class id -> name


def _sides(part: AgcPart) -> list[SideCheck]:
    return [getattr(part.phase(ph), s) for ph in CHECK_PHASES for s in ("left", "right")]


def _centers(part: AgcPart) -> list[CenterCheck]:
    """The centre checks with a classifier (the imported detectors cannot do this check)."""
    found = [part.phase(ph).center for ph in CHECK_PHASES]
    return [c for c in found if c is not None and part.models[c.model].task == "classify"]


def uses_ids(part: AgcPart) -> bool:
    return (
        isinstance(part.absent_class, int)
        or any(c.classes is None for c in _sides(part))
        or any(isinstance(c.ok_class, int) for c in _centers(part))
    )


def by_id(part: AgcPart) -> list[str]:
    """The models whose classes a running check still knows only by id."""
    out = [c.model for c in _sides(part) if c.enabled and c.classes is None]
    out += [c.model for c in _centers(part) if c.enabled and isinstance(c.ok_class, int)]
    if isinstance(part.absent_class, int):
        out.append(part.presence_model)
    return sorted(set(out))


def linked_names(registry: Any, when: datetime) -> Names:
    """The classes of the models that were linked at ``when``."""

    def names(alias: str) -> dict[int, str]:
        first = min((d for d in _since(registry, alias) if d), default=None)
        if first is not None and first > when + IMPORT:
            raise LookupError("no model was linked when the part file was written")
        info = registry.info(registry.linked_at(alias, when, IMPORT))
        return {int(k): str(n) for k, n in info["names"].items()}

    return names


def _since(registry: Any, alias: str) -> list[datetime | None]:
    d = registry.alias_detail(alias)
    dates = [x.get("since") for x in (d, *d["history"])]
    return [datetime.fromisoformat(x) if x else None for x in dates] if all(dates) else [None]


def named(part: AgcPart, names_of: Names) -> AgcPart:
    """The part with class names for its ids. What cannot be told (a model that is not here or cannot be
    read, or without these ids) keeps its ids."""
    known: dict[str, dict[int, str]] = {}

    def names(model: str) -> dict[int, str]:
        if model not in known:
            alias = str(part.models[model].alias or part.models[model].file)
            try:
                known[model] = names_of(alias)
            except Exception as exc:
                log.warning("%s: the classes of %s are not known: %s", part.id, alias, exc)
                known[model] = {}
        return known[model]

    out = part.model_copy(deep=True)
    for c in _sides(out):
        if c.classes is None and {0, 1} <= set(have := names(c.model)) and have[0] != have[1]:
            c.classes = (have[0], have[1])
    for m in _centers(out):
        if isinstance(m.ok_class, int):
            m.ok_class = names(m.model).get(m.ok_class, m.ok_class)
    if isinstance(out.absent_class, int):
        out.absent_class = names(out.presence_model).get(out.absent_class, out.absent_class)
    return out


def name_classes(folder: Path, registry: Any) -> list[str]:
    """Rewrite the part files of ``folder`` that use class ids; returns the parts changed."""
    done = []
    for f in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
        try:
            part = load_part(f)
            if not uses_ids(part):
                continue
            new = named(part, linked_names(registry, datetime.fromtimestamp(f.stat().st_mtime)))
            if new == part:
                continue
            keep = folder.parent / "part_history" / part.id / "class-ids"
            keep.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, keep / f"{datetime.now():%Y%m%d_%H%M%S_%f}.yaml")
            save_part(f, new)
        except Exception as exc:  # a broken part file is reported where it is used
            log.warning("%s: its model classes were not changed to names: %s", f.name, exc)
            continue
        log.info("%s: the model classes are named now, no longer by id", part.id)
        done.append(part.id)
    return done


def unknown_classes(part: AgcPart, model: str, names: dict[int, str]) -> list[str]:
    """The class names a part's checks need from ``model`` and it does not have."""
    want: list[str] = []
    for c in _sides(part):
        if c.enabled and c.model == model and c.classes is not None:
            want += c.classes
    want += [
        m.ok_class for m in _centers(part) if m.enabled and m.model == model and isinstance(m.ok_class, str)
    ]
    if part.presence_model == model and isinstance(part.absent_class, str):
        want.append(part.absent_class)
    return sorted(set(want) - set(names.values()))
