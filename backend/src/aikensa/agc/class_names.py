"""AGC part files name the classes of their models, they do not list class ids.

A class id is only the position of a name in the list a model was trained with, and it differs already: the
legacy J59J tape-right models have (MARKER, WS), all others (WS, MARKER). Δx = x(second) - x(first), so a
retrained model with its classes in another order would turn the sign around. ``name_classes`` writes the
names into the part files that still use ids (first = 0, second = 1, the legacy rule), once: at the start,
after ``aikensa agc import-legacy``, before ``aikensa models add`` links a model, and when an older version
of a file comes back. The file with ids goes to ``part_history/<id>/class-ids/``. The same idea as
``engine/class_names.py`` for the part files of the 2-camera line.
"""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from aikensa.agc.parts import CHECK_PHASES, AgcPart, SideCheck, load_part, save_part

log = logging.getLogger(__name__)
IMPORT = timedelta(hours=1)  # import-legacy writes the part files first, then links the models


def _sides(part: AgcPart) -> list[tuple[str, SideCheck]]:
    return [(f"{ph}.{s}", getattr(part.phase(ph), s)) for ph in CHECK_PHASES for s in ("left", "right")]


def uses_ids(part: AgcPart) -> bool:
    return isinstance(part.absent_class, int) or any(c.classes is None for _, c in _sides(part))


def named(part: AgcPart, registry: Any, when: datetime) -> AgcPart:
    """The part with class names for its ids: of the models that were linked at ``when``. What cannot be told
    (a model that is not here, or without these ids) keeps its ids."""

    def names(model: str) -> dict[int, str]:
        ref = part.models[model]
        try:
            info = registry.info(registry.linked_at(ref.alias, when, IMPORT))
            return {int(k): str(n) for k, n in info["names"].items()}
        except Exception as exc:
            log.warning("%s: the classes of %s are not known: %s", part.id, ref.alias or ref.file, exc)
            return {}

    out = part.model_copy(deep=True)
    for _, c in _sides(out):
        if c.classes is None and {0, 1} <= set(have := names(c.model)) and have[0] != have[1]:
            c.classes = (have[0], have[1])
    if isinstance(out.absent_class, int) and out.absent_class in (have := names(out.presence_model)):
        out.absent_class = have[out.absent_class]
    return out


def name_classes(folder: Path, registry: Any) -> list[str]:
    """Rewrite the part files of ``folder`` that use class ids; returns the parts changed."""
    done = []
    for f in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
        try:
            part = load_part(f)
            if not uses_ids(part):
                continue
            new = named(part, registry, datetime.fromtimestamp(f.stat().st_mtime))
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
    for _, c in _sides(part):
        if c.enabled and c.model == model and c.classes is not None:
            want += c.classes
    if part.presence_model == model and isinstance(part.absent_class, str):
        want.append(part.absent_class)
    return sorted(set(want) - set(names.values()))
