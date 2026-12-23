"""削除した品番: a part file deleted on this PC (made by mistake, or no longer made) is moved, with its
pictures, to ``data/part_history/<file>/deleted/<time>/`` and can be put back from the part page (元に戻す).

Nothing else is touched: the results of the part stay in the results database, its models stay in the model
store, its camera offsets and per-PC values stay in place (a restored part finds them again), and a version on
the server (アセット管理) stays there. A part that comes with the program (``config/builtin_parts``) cannot be
deleted.
"""

from __future__ import annotations

import contextlib
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from aikensa.core.files import replace_file
from aikensa.core.paths import AppPaths
from aikensa.domain.recipe import PartFile
from aikensa.engine import thumbnails
from aikensa.engine.part_edit import PartEditError, history_dir

NOTE = "deleted.yaml"


class DeletedPart(BaseModel):
    file_id: str
    stamp: str = ""  # folder name under deleted/: the time it was deleted
    path: str  # where the part file was, relative to the parts folder
    deleted_at: str
    files: list[str]  # names of the files moved (part file first)
    draft: bool = False
    part_numbers: list[str] = []
    name: dict[str, str] = {}


def _identity(pf: PartFile) -> tuple[list[str], dict[str, str]]:
    numbers, name = [], {}
    for rid in pf.recipe_ids():
        try:
            r = pf.resolve(rid.partition("/")[2] or None)
        except Exception:
            continue
        if r.part_number not in numbers:
            numbers.append(r.part_number)
        name = name or {k: v for k, v in r.name.model_dump().items() if v}
    return numbers, name


def delete(paths: AppPaths, pf: PartFile, parts_dir: Path) -> DeletedPart:
    """Move the part file and its pictures into the part history (deleted/<time>/)."""
    if pf.builtin:
        raise PartEditError(f"{pf.file_id} comes with the program and cannot be deleted")
    if pf.path is None or not pf.path.is_file():
        raise PartEditError(f"{pf.file_id}: no file to delete")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    d = history_dir(paths, pf.file_id) / "deleted" / stamp
    d.mkdir(parents=True, exist_ok=False)
    numbers, name = _identity(pf)
    files = [pf.path, *[p for p in thumbnails.all_pictures(pf) if p != pf.path]]
    entry = DeletedPart(
        file_id=pf.file_id,
        stamp=stamp,
        path=pf.path.relative_to(parts_dir).as_posix(),
        deleted_at=datetime.now().isoformat(timespec="seconds"),
        files=[p.name for p in files],
        draft=pf.raw.get("status") == "draft",
        part_numbers=numbers,
        name=name,
    )
    (d / NOTE).write_text(yaml.safe_dump(entry.model_dump(), allow_unicode=True, sort_keys=False), "utf-8")
    for p in files[1:]:
        shutil.move(str(p), d / p.name)
    replace_file(pf.path, d / pf.path.name)  # last: until here the part is still complete where it was
    return entry


def deleted(paths: AppPaths) -> list[DeletedPart]:
    """Every part deleted on this PC that can be put back, newest first."""
    out = []
    root = paths.part_history_dir
    if not root.is_dir():
        return []
    for note in root.glob(f"*/deleted/*/{NOTE}"):
        try:
            raw: Any = yaml.safe_load(note.read_text("utf-8")) or {}
            e = DeletedPart.model_validate(raw)
        except (OSError, ValueError, yaml.YAMLError):
            continue
        if (note.parent / e.files[0]).is_file():
            out.append(e.model_copy(update={"stamp": note.parent.name}))
    return sorted(out, key=lambda e: e.deleted_at, reverse=True)


def restore(paths: AppPaths, file_id: str, stamp: str, existing: set[str], parts_dir: Path) -> Path:
    """Put a deleted part back where it was (refused while a part with the same file id exists)."""
    entry = next((e for e in deleted(paths) if e.file_id == file_id and e.stamp == stamp), None)
    if entry is None:
        raise KeyError(f"no deleted part {file_id} ({stamp})")
    if file_id in existing:
        raise PartEditError(f"a part {file_id} exists on this PC: delete or rename it first")
    src = history_dir(paths, file_id) / "deleted" / stamp
    dest = parts_dir / entry.path
    if not dest.resolve().is_relative_to(parts_dir.resolve()):
        raise PartEditError(f"{file_id}: the place it came from is outside the parts folder")
    dest.parent.mkdir(parents=True, exist_ok=True)
    taken = [n for n in entry.files if (dest.parent / n).exists()]
    if taken:
        raise PartEditError(f"{file_id}: {', '.join(taken)} exists in {dest.parent} again")
    for n in entry.files[1:]:
        if (src / n).is_file():
            shutil.move(str(src / n), dest.parent / n)
    os.replace(src / entry.files[0], dest)  # last: the part appears complete
    (src / NOTE).unlink(missing_ok=True)
    with contextlib.suppress(OSError):  # something else was left in it
        src.rmdir()
    return dest
