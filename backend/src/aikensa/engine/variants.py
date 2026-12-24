"""バリエーション: the variants of a part file, edited on the part page (docs/WORKFLOW_DESIGN.md §3.4.1).

A part file is one family of part numbers that share one inspection; each variant lists only what differs from
the base. Variants are never detected: the engineer adds, edits, removes, reorders and splits them here. Every
operation edits the file's text (comments elsewhere are kept), every variant must still compile, the previous
file goes to the part's history (元に戻す).
"""

from __future__ import annotations

import os
import re
import shutil
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from ruamel.yaml.comments import CommentedMap

from aikensa.core.paths import AppPaths
from aikensa.domain.recipe import PartFile, apply_variant, load_part_file
from aikensa.engine import thumbnails
from aikensa.engine.part_edit import (
    PartEditError,
    _content_end,
    _next_top_key_line,
    _remove_map_entry,
    _replace,
    _yaml,
    check_writable,
    edit_text,
    history_dir,
    key_text,
    value_text,
)
from aikensa.engine.runner import compile_recipe

VARIANT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
FILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
SIDES = ("LH", "RH")
# what makes a variant a part number of its own (edited in the form, not listed as overrides)
IDENTITY = ("part_number", "name", "side")
NOT_OVERRIDES = (*IDENTITY, "thumbnail", "legacy")


# ------------------------------------------------------------------------------------------------
# Reading
# ------------------------------------------------------------------------------------------------
def summary(pf: PartFile) -> list[dict[str, Any]]:
    """Each variant: its identity (as resolved) and the values it overrides (path + value as YAML text)."""
    out = []
    raw_variants = pf.raw.get("variants") or {}
    for vid in pf.variants:
        r = pf.resolve(vid)
        patch = raw_variants.get(vid) or {}
        out.append({
            "id": vid,
            "recipe_id": f"{pf.file_id}/{vid}",
            "part_number": r.part_number,
            "name_ja": r.name.ja,
            "name_en": r.name.en or "",
            "side": r.side,
            "own": [k for k in IDENTITY if k in patch],
            "overrides": overrides(patch),
        })  # fmt: skip
    return out


def overrides(patch: dict[str, Any]) -> list[dict[str, Any]]:
    """Values a variant has of its own: ``spec.pitch``, ``steps.dets``, ``mm_per_px`` … (two levels deep)."""
    out = []
    for k, v in patch.items():
        if k in NOT_OVERRIDES:
            continue
        if isinstance(v, dict) and v:
            out += [{"path": [k, str(k2)], "text": value_text(v2)} for k2, v2 in v.items()]
        else:
            out.append({"path": [k], "text": value_text(v)})
    return out


# ------------------------------------------------------------------------------------------------
# The variants block of the text
# ------------------------------------------------------------------------------------------------
def _block(text: str) -> tuple[CommentedMap, list[str], list[tuple[str, int, int]], int]:
    """The document, its lines, each variant's (id, first line, last line) and the block's end line."""
    doc = _yaml().load(text)
    lines = text.split("\n")
    if not isinstance(doc, CommentedMap) or "variants" not in doc:
        return doc, lines, [], len(lines)
    vm = doc["variants"]
    if not isinstance(vm, CommentedMap) or vm.fa.flow_style():
        raise PartEditError("'variants' is not a block map (one variant per line): edit it in the file")
    stop = _next_top_key_line(doc, "variants", len(lines))
    keys = list(vm.keys())
    starts = [int(vm.lc.key(k)[0]) for k in keys]
    entries = []
    for i, k in enumerate(keys):
        nxt = starts[i + 1] if i + 1 < len(keys) else stop
        entries.append((str(k), starts[i], _content_end(lines, starts[i], nxt)))
    return doc, lines, entries, stop


def _indent(lines: list[str], entries: list[tuple[str, int, int]]) -> int:
    if not entries:
        return 2
    row = lines[entries[0][1]]
    return len(row) - len(row.lstrip())


def _identity_lines(pad: str, part_number: str, name_ja: str, name_en: str, side: str | None) -> list[str]:
    out = [f"{pad}part_number: {key_text(part_number)}"]
    out.append(f"{pad}name: {{ ja: {value_text(name_ja)}, en: {value_text(name_en)} }}")
    if side:
        out.append(f"{pad}side: {side}")
    return out


def _check_identity(vid: str, part_number: str, side: str | None) -> None:
    if not VARIANT_ID.match(vid):
        raise PartEditError(f"variant id '{vid}': letters, digits, _ and - only (at most 32)")
    if not part_number.strip():
        raise PartEditError("a part number is required")
    if side is not None and side not in SIDES:
        raise PartEditError(f"side must be LH, RH or empty, not '{side}'")


# ------------------------------------------------------------------------------------------------
# Operations on the text (nothing is written)
# ------------------------------------------------------------------------------------------------
def add(
    pf: PartFile,
    text: str,
    vid: str,
    part_number: str,
    name_ja: str,
    name_en: str,
    side: str | None,
    copy_from: str | None = None,
    base_id: str | None = None,
) -> str:
    """A new variant at the end. ``copy_from``: a variant whose own values it starts with (None = the base).
    A file without variants first gets one for its current part (``base_id``, e.g. ``LH``)."""
    _check_identity(vid, part_number, side)
    if vid in pf.variants:
        raise PartEditError(f"variant '{vid}' already exists")
    _doc, lines, entries, _stop = _block(text)
    pad = " " * (_indent(lines, entries) + 2)
    body = _identity_lines(pad, part_number, name_ja, name_en, side)
    if copy_from:
        if copy_from not in pf.variants:
            raise KeyError(f"{pf.file_id}: unknown variant '{copy_from}'")
        src = (pf.raw.get("variants") or {}).get(copy_from) or {}
        body += [f"{pad}{key_text(k)}: {value_text(v)}" for k, v in src.items() if k not in NOT_OVERRIDES]
    new = [f"{pad[:-2]}{vid}:", *body]
    if not entries:
        if not base_id or not VARIANT_ID.match(base_id) or base_id == vid:
            raise PartEditError("this part has no variants yet: name its current part number first (e.g. LH)")
        while lines and not lines[-1].strip():
            lines.pop()
        return "\n".join([*lines, "variants:", f"  {base_id}: {{}}", *new, ""])
    end = entries[-1][2]
    return "\n".join(lines[: end + 1] + new + lines[end + 1 :])


def edit(
    pf: PartFile,
    text: str,
    vid: str,
    new_id: str,
    part_number: str,
    name_ja: str,
    name_en: str,
    side: str | None,
) -> str:
    """Rename a variant and set its part number / name / side (always its own values)."""
    _check_identity(new_id, part_number, side)
    if vid not in pf.variants:
        raise KeyError(f"{pf.file_id}: unknown variant '{vid}'")
    if new_id != vid and new_id in pf.variants:
        raise PartEditError(f"variant '{new_id}' already exists")
    values: dict[tuple[str, ...], Any] = {
        ("part_number",): part_number.strip(),
        ("name", "ja"): name_ja,
        ("name", "en"): name_en,
    }
    mine = ((pf.raw.get("variants") or {}).get(vid) or {}).get("legacy") or {}
    if mine.get("result_dir") == pf.resolve(vid).part_number:  # its MySQL name is its number: it follows
        values["legacy", "result_dir"] = part_number.strip()
    text = edit_text(pf, text, vid, values, variant_only=True)
    cur = pf.resolve(vid).side
    own = "side" in ((pf.raw.get("variants") or {}).get(vid) or {})
    if side != cur:
        pf2 = PartFile(raw=yaml.safe_load(text), file_id=pf.file_id, path=pf.path)
        if side is None:  # only the variant's own side can go; the base's side would come back
            text = _remove_override(text, vid, ["side"]) if own else text
        else:
            text = edit_text(pf2, text, vid, {("side",): side}, variant_only=True)
        got = PartFile(raw=yaml.safe_load(text), file_id=pf.file_id, path=pf.path).resolve(vid).side
        if got != side:
            raise PartEditError("the side comes from the base: set LH or RH instead of empty")
    if new_id != vid:
        _, lines, entries, _ = _block(text)
        line = next(s for k, s, _ in entries if k == vid)
        lines[line] = re.sub(rf"^(\s*){re.escape(vid)}(\s*:)", rf"\g<1>{new_id}\g<2>", lines[line], count=1)
        text = "\n".join(lines)
    return text


def remove(pf: PartFile, text: str, vid: str) -> str:
    if vid not in pf.variants:
        raise KeyError(f"{pf.file_id}: unknown variant '{vid}'")
    if len(pf.variants) == 1:
        raise PartEditError("the last variant cannot be removed (a part keeps at least one)")
    _, lines, entries, _ = _block(text)
    _, start, end = next(e for e in entries if e[0] == vid)
    return "\n".join(lines[:start] + lines[end + 1 :])


def reorder(pf: PartFile, text: str, order: list[str]) -> str:
    if sorted(order) != sorted(pf.variants):
        raise PartEditError("the new order must list every variant once")
    _, lines, entries, _ = _block(text)
    first, last = entries[0][1], entries[-1][2]
    chunks = {}
    for i, (k, s, e) in enumerate(entries):
        stop = entries[i + 1][1] - 1 if i + 1 < len(entries) else e
        chunks[k] = lines[s : stop + 1]
    for k in chunks:  # blank lines between entries stay between entries
        while len(chunks[k]) > 1 and not chunks[k][-1].strip():
            chunks[k].pop()
    body = [ln for k in order for ln in chunks[k]]
    return "\n".join(lines[:first] + body + lines[last + 1 :])


def _remove_override(text: str, vid: str, path: list[str]) -> str:
    doc = _yaml().load(text)
    node: Any = doc["variants"][vid]
    for k in path[:-1]:
        node = node[k]
    text = _remove_map_entry(text, node, path[-1], f"variants.{vid}")
    # a map left empty (`steps: {}` / `spec:`) goes too; an empty variant becomes `ID: {}`
    for i in range(len(path) - 1, 0, -1):
        doc = _yaml().load(text)
        parent: Any = doc["variants"][vid]
        for k in path[: i - 1]:
            parent = parent[k]
        k = path[i - 1]
        if parent.get(k):
            break
        text = _remove_map_entry(text, parent, k, f"variants.{vid}")
    doc = _yaml().load(text)
    if not doc["variants"][vid]:
        _, lines, entries, _ = _block(text)
        _, s, e = next(x for x in entries if x[0] == vid)
        row = lines[s]
        lines[s : e + 1] = [f"{row[: len(row) - len(row.lstrip())]}{vid}: {{}}"]
        text = "\n".join(lines)
    return text


def reset(pf: PartFile, text: str, vid: str, path: list[str]) -> str:
    """基本に戻す: drop one value the variant has of its own (it then uses the base's)."""
    patch = (pf.raw.get("variants") or {}).get(vid) or {}
    node: Any = patch
    for k in path:
        if not isinstance(node, dict) or k not in node:
            raise KeyError(f"{vid} has no own value {'.'.join(path)}")
        node = node[k]
    if path[0] in NOT_OVERRIDES:
        raise PartEditError(f"'{path[0]}' is edited in the form")
    return _remove_override(text, vid, path)


def split_raw(pf: PartFile, vid: str) -> dict[str, Any]:
    """The variant as a part file of its own (base + its values; no variants)."""
    base = {k: v for k, v in pf.raw.items() if k != "variants"}
    return apply_variant(base, (pf.raw.get("variants") or {}).get(vid) or {})


# ------------------------------------------------------------------------------------------------
# Checking and writing
# ------------------------------------------------------------------------------------------------
def _numbers(pf: PartFile) -> list[tuple[str, str]]:
    out = []
    for v in pf.variants or [None]:
        try:
            r = pf.resolve(v)
        except Exception:
            continue
        out.append((r.part_number, r.id))
    return out


def check(pf: PartFile, text: str, reasons: Any, others: dict[str, PartFile]) -> PartFile:
    """The new text must load and every variant must compile. A part number new in this file must not be used
    twice (part numbers that were already shared stay allowed: the 日常点検 positions, a part with and without
    型部 check)."""
    raw = yaml.safe_load(text)
    if not isinstance(raw, dict):
        raise PartEditError("the edit broke the part file (file not changed)")
    new = PartFile(raw=raw, file_id=pf.file_id, path=pf.path)
    for v in new.variants or [None]:
        compile_recipe(new.resolve(v), reasons)
    before = Counter(n for n, _ in _numbers(pf))
    seen: dict[str, list[str]] = {}
    for n, rid in _numbers(new):
        seen.setdefault(n, []).append(rid)
    grown = {n for n, rids in seen.items() if len(rids) > before[n]}  # used by more recipes than before
    for n in grown:
        if len(seen[n]) > 1:
            raise PartEditError(f"part number {n} is used by {', '.join(seen[n])}")
    for fid, other in others.items():
        if fid == pf.file_id:
            continue
        for n, rid in _numbers(other):
            if n in grown:
                raise PartEditError(f"part number {n} is already used by {rid}")
    return new


def save(pf: PartFile, text: str, reasons: Any, paths: AppPaths, others: dict[str, PartFile]) -> Path:
    """Check, keep the old file in the history (元に戻す), write. Returns the backup."""
    check(pf, text, reasons, others)
    return _replace(paths, pf, text)


# ------------------------------------------------------------------------------------------------
# A variant's own picture (``<file>.<variant>.jpg``) follows the variant
# ------------------------------------------------------------------------------------------------
def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def pictures_dir(paths: AppPaths, file_id: str) -> Path:
    """Pictures of variants that were removed / renamed (元に戻す puts them back)."""
    return history_dir(paths, file_id) / "pictures"


def _keep(paths: AppPaths, file_id: str, picture: Path, *, copy: bool = False) -> None:
    d = pictures_dir(paths, file_id)
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f"{_stamp()}-{picture.name}"
    if copy:
        shutil.copy2(picture, dest)
    else:
        os.replace(picture, dest)


def _own_pictures(pf: PartFile) -> dict[str, list[Path]]:
    """Pictures named for one variant (``<file>.<variant>.<ext>``) next to the part file, by variant id. A
    picture the part file names itself (``thumbnail:``) is not one of them."""
    if pf.path is None:
        return {}
    named = {thumbnails.declared(pf, None)} | {thumbnails.declared(pf, v) for v in pf.variants}
    out: dict[str, list[Path]] = {}
    head = f"{pf.file_id}."
    for p in pf.path.parent.iterdir():
        if not p.is_file() or p.suffix.lower() not in thumbnails.EXTS or p.name in named:
            continue
        if p.name.startswith(head) and "." not in (vid := p.name[len(head) : -len(p.suffix)]) and vid:
            out.setdefault(vid, []).append(p)
    return out


def rename_picture(pf: PartFile, old: str, new: str, paths: AppPaths) -> None:
    """The variant's own picture follows its new id (a copy stays in the history for 元に戻す; a stale
    picture already under the new id goes to the history)."""
    if pf.path is None or pf.builtin:
        return
    for p in thumbnails.conventional(pf, new):
        _keep(paths, pf.file_id, p)
    for p in thumbnails.conventional(pf, old):
        _keep(paths, pf.file_id, p, copy=True)
        os.replace(p, p.with_name(f"{pf.file_id}.{new}{p.suffix}"))


def tidy_pictures(pf: PartFile, paths: AppPaths, since: str | None = None) -> None:
    """After the variants changed (removed, undone): a picture of a variant that no longer exists goes to the
    history, so a later variant with the same id does not show it. ``since`` (元に戻す: the time stamp of the
    version put back): a variant without a picture gets back the one kept from then on, if any."""
    if pf.path is None or pf.builtin:
        return
    own = _own_pictures(pf)
    for vid, pics in own.items():
        if vid not in pf.variants:
            for p in pics:
                _keep(paths, pf.file_id, p)
    d = pictures_dir(paths, pf.file_id)
    if since is None or not d.is_dir():
        return
    for vid in pf.variants:
        if own.get(vid):
            continue
        stem = f"{pf.file_id}.{vid}"
        kept = sorted(
            (p for p in d.iterdir() if p.name[:22] >= since and p.name[23:].rsplit(".", 1)[0] == stem),
            reverse=True,
        )
        if kept:
            os.replace(kept[0], pf.path.with_name(kept[0].name[23:]))


def split(
    pf: PartFile, vid: str, new_file_id: str, reasons: Any, paths: AppPaths, others: dict[str, PartFile]
) -> Path:
    """分ける: write the variant as a part file of its own next to this one, then remove it here.
    Returns the new file. The new file has no comments (it is written from the merged values)."""
    check_writable(pf)
    if pf.path is None:
        raise PartEditError(f"{pf.file_id}: no file to edit")
    if not FILE_ID.match(new_file_id):
        raise PartEditError(f"file name '{new_file_id}': letters, digits, _ and - only")
    if new_file_id in others:
        raise PartEditError(f"a part file '{new_file_id}' already exists")
    dest = pf.path.parent / f"{new_file_id}.yaml"
    if dest.exists():
        raise PartEditError(f"{dest.name} already exists")
    text = remove(pf, pf.path.read_text(encoding="utf-8"), vid)
    raw = split_raw(pf, vid)
    new = PartFile(raw=raw, file_id=new_file_id, path=dest)
    compile_recipe(new.resolve(None), reasons)
    rest = {k: v for k, v in others.items() if k != pf.file_id}
    check(pf, text, reasons, rest)  # this file without the variant
    head = f"# split from {pf.file_id} (variant {vid}) on the part page\n"
    dest.write_text(head + yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
    try:
        _replace(paths, pf, text)
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    for p in thumbnails.conventional(pf, vid):  # its own picture goes with it
        p.rename(dest.with_name(f"{new_file_id}{p.suffix}"))
    load_part_file(dest, new_file_id)
    return dest


def move_in(
    pf: PartFile,
    text: str,
    vid: str,
    src: PartFile,
    src_vid: str | None,
    reasons: Any,
    paths: AppPaths,
    others: dict[str, PartFile],
) -> str:
    """他の品番から: part ``src`` / ``src_vid`` leaves its own part file and becomes variant ``vid`` here
    (``text`` = this file with the variant already added). Its file keeps its other variants; a file
    that held only this part goes to the part history (``part_history/<file>/moved/``, to put back by
    hand). Its own picture comes along. Returns what happened to the other file (for the log)."""
    if src.path is None or pf.path is None:
        raise PartEditError("no file to edit")
    check_writable(pf)
    check_writable(src)
    if src.file_id == pf.file_id:
        raise PartEditError("the part is already in this part file")
    whole = not src.variants or (len(src.variants) == 1 and src_vid in src.variants)
    rest = {k: v for k, v in others.items() if k not in (pf.file_id, src.file_id)}
    src_text: str | None = None
    if not whole:
        assert src_vid is not None
        src_text = remove(src, src.path.read_text(encoding="utf-8"), src_vid)
        rest[src.file_id] = check(src, src_text, reasons, rest)
    check(pf, text, reasons, rest)  # this file with the new variant, the other one without it
    pictures = thumbnails.conventional(src, src_vid) or (thumbnails.conventional(src, None) if whole else [])
    backup = _replace(paths, pf, text)
    try:
        if src_text is not None:
            _replace(paths, src, src_text)
            what = f"variant {src_vid} removed from {src.file_id}"
        else:
            moved = history_dir(paths, src.file_id) / "moved"
            moved.mkdir(parents=True, exist_ok=True)
            dest = moved / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{src.path.name}"
            os.replace(src.path, dest)
            what = f"{src.path.name} moved to {dest}"
    except Exception:
        os.replace(backup, pf.path)  # this file as it was: the part stays where it is
        raise
    for pic in pictures:
        target = pf.path.with_name(f"{pf.file_id}.{vid}{pic.suffix}")
        if not target.exists():
            os.replace(pic, target)
    return what
