"""Edit a part file in place (``config/parts/``): the nominal pitch values.

The nominal value is the drawing value and must be the same on every station, so it lives in the part file
itself (one copy, no per-PC override — decided 2026-12-09). Tolerances stay per-PC overrides
(``engine/part_settings.py``).

Only the edited list changes in the file text (ruamel.yaml just finds where it is): comments, spacing and
every other line stay byte for byte. Before the file is replaced, the edited text is parsed again and every
variant compiled and compared, so a bad edit never reaches the station. The previous file is kept in
``data/parts/<file>/history/`` (read-only backups, never inspected); ``undo_last`` puts the newest one back.
"""

from __future__ import annotations

import math
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from aikensa.core.paths import AppPaths
from aikensa.domain.recipe import PartFile
from aikensa.engine.runner import compile_recipe, main_check

MAX_VALUE = 100000.0


class PartEditError(ValueError):
    pass


def _yaml() -> YAML:
    y = YAML()  # round-trip, only used to find where things are in the text
    y.preserve_quotes = True
    return y


def history_dir(paths: AppPaths, file_id: str) -> Path:
    return paths.data_dir / "parts" / file_id / "history"


def _num(v: float) -> str:
    s = f"{round(float(v), 4):.4f}".rstrip("0").rstrip(".")
    return s or "0"


def _flow_list(values: list[float]) -> str:
    return "[" + ", ".join(_num(v) for v in values) + "]"


class _Text:
    """The file as lines; edits are applied to the text only, so everything else stays byte for byte."""

    def __init__(self, text: str) -> None:
        self.lines = text.split("\n")

    def offset(self, line: int, col: int) -> int:
        return sum(len(x) + 1 for x in self.lines[:line]) + col

    def text(self) -> str:
        return "\n".join(self.lines)

    def replace_seq(self, parent: CommentedMap, key: str, values: list[float]) -> None:
        """Replace the list ``parent[key]`` by ``[values]``: a flow list in place, a block list (one ``- v``
        per line) becomes a flow list on the key's line."""
        seq = parent[key]
        if not isinstance(seq, CommentedSeq):
            raise PartEditError(f"'{key}' is not a list")
        if not seq.fa.flow_style():
            if not seq or any(isinstance(x, (dict, list)) for x in seq):
                raise PartEditError(f"cannot rewrite the list '{key}'")
            kline, kcol = parent.lc.key(key)
            last = seq.lc.data[len(seq) - 1][0]
            row = self.lines[kline]
            colon = row.index(":", kcol)
            rest = row[colon + 1 :]
            comment = rest[rest.index("#") :] if "#" in rest else ""
            tail = "   " + comment if comment else ""
            self.lines[kline] = row[: colon + 1] + " " + _flow_list(values) + tail
            del self.lines[kline + 1 : last + 1]
            return
        full = self.text()
        i = self.offset(seq.lc.line, seq.lc.col)
        if full[i] != "[":
            raise PartEditError("cannot locate the nominal list in the file")
        depth, j = 0, i
        while j < len(full):
            depth += {"[": 1, "]": -1}.get(full[j], 0)
            if depth == 0:
                break
            j += 1
        self.lines = (full[:i] + _flow_list(values) + full[j + 1 :]).split("\n")

    def insert_into_map(self, m: CommentedMap, key: str, value_text: str) -> None:
        """Add ``key: value`` as the first entry of a map node (flow or block)."""
        line, col = m.lc.line, m.lc.col
        if m.fa.flow_style():
            row = self.lines[line]
            if row[col] != "{":
                raise PartEditError("cannot locate a map in the file")
            inner = row[col + 1 :].lstrip()
            sep = " " if inner.startswith("}") else ", "
            self.lines[line] = row[: col + 1] + f" {key}: {value_text}{sep}" + row[col + 1 :].lstrip()
        else:
            self.lines.insert(line, " " * col + f"{key}: {value_text}")

    def set_empty_value(self, parent: CommentedMap, key: str, value_text: str) -> None:
        """``key:`` / ``key: {}`` (no content) -> ``key: <value_text>`` on the same line."""
        line, col = parent.lc.key(key)
        row = self.lines[line]
        colon = row.index(":", col)
        rest = row[colon + 1 :]
        comment = rest[rest.index("#") :] if "#" in rest else ""
        self.lines[line] = row[: colon + 1] + " " + value_text + ("   " + comment if comment else "")


def _patch_has(patch: Any, *keys: str) -> bool:
    cur = patch
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return False
        cur = cur[k]
    return True


def set_nominal(
    pf: PartFile, variant: str | None, values: list[float], reasons: Any, paths: AppPaths
) -> Path:
    """Write the nominal values of the main tolerance check of one variant. Returns the backup file."""
    if pf.path is None:
        raise PartEditError(f"{pf.file_id}: no file to edit")
    compiled = compile_recipe(pf.resolve(variant), reasons)
    step = main_check(compiled)
    if step is None:
        raise PartEditError(f"{compiled.recipe.id} has no pitch check (tolerance_check step)")
    spec_ref: Any = step.params.spec  # type: ignore[attr-defined]
    current = list(compiled.recipe.spec.get(spec_ref, [])) if isinstance(spec_ref, str) else list(spec_ref)
    if len(values) != len(current):
        raise PartEditError(f"expected {len(current)} nominal values, got {len(values)}")
    if any(not math.isfinite(v) or v < 0 or v > MAX_VALUE for v in values):
        raise PartEditError("nominal values must be numbers from 0 to 100000 mm")

    original = pf.path.read_text(encoding="utf-8")
    doc = _yaml().load(original)
    txt = _Text(original)
    variants = doc.get("variants") or {}
    patch = variants.get(variant) if variant is not None else None
    others = [v for v in variants if v != variant]
    lst = _flow_list(values)

    def into_patch(path: list[str]) -> None:
        """Create ``path[0]: {path[1]: ... [values]}`` inside this variant's patch (deepest existing map)."""
        node: Any = patch
        if not isinstance(node, dict) or not node:
            txt.set_empty_value(variants, variant, _nest(path, lst))  # type: ignore[arg-type]
            return
        for i, k in enumerate(path):
            if isinstance(node.get(k), dict) and node.get(k):
                node = node[k]
                continue
            txt.insert_into_map(node, k, _nest(path[i + 1 :], lst))
            return

    if isinstance(spec_ref, str):
        key = spec_ref
        if _patch_has(patch, "spec", key):
            txt.replace_seq(patch["spec"], key, values)
        elif patch is None or all(_patch_has(variants[o], "spec", key) for o in others):
            if not _patch_has(doc, "spec", key):
                raise PartEditError(f"spec '{key}' not found in the part file")
            txt.replace_seq(doc["spec"], key, values)
        else:  # the base value is shared with other variants: change this variant only
            into_patch(["spec", key])
    else:  # an inline list in the step itself
        sid = step.cfg.id
        base_step = next((s for s in doc.get("pipeline") or [] if s.get("id") == sid), None)
        if _patch_has(patch, "steps", sid, "spec"):
            txt.replace_seq(patch["steps"][sid], "spec", values)
        elif (
            base_step is not None
            and "spec" in base_step
            and (patch is None or all(_patch_has(variants[o], "steps", sid, "spec") for o in others))
        ):
            txt.replace_seq(base_step, "spec", values)
        else:
            into_patch(["steps", sid, "spec"])

    text = txt.text()
    _check_text(pf, text, reasons, variant, values)
    return _replace(paths, pf, text)


def _nest(path: list[str], leaf: str) -> str:
    out = leaf
    for k in reversed(path):
        out = "{ " + f"{k}: {out}" + " }"
    return out


def _check_text(
    pf: PartFile, text: str, reasons: Any, variant: str | None = None, values: list[float] | None = None
) -> None:
    """The new text must load, every variant must compile, the edited variant must have exactly the new
    values and every other variant its old ones."""
    import yaml as pyyaml

    raw = pyyaml.safe_load(text)
    new = PartFile(raw=raw, file_id=pf.file_id, path=pf.path)
    if new.variants != pf.variants:
        raise PartEditError("the edit changed the variants")
    for v in new.variants or [None]:
        c = compile_recipe(new.resolve(v), reasons)
        if values is None:
            continue
        got = _nominal(c)
        want = (
            [round(float(x), 4) for x in values]
            if v == variant
            else _nominal(compile_recipe(pf.resolve(v), reasons))
        )
        if got != want:
            raise PartEditError(f"internal check failed for {v}: {got} != {want} (file not changed)")


def _nominal(c: Any) -> list[float]:
    s = main_check(c)
    if s is None:
        return []
    ref: Any = s.params.spec
    vals = c.recipe.spec.get(ref, []) if isinstance(ref, str) else ref
    return [round(float(x), 4) for x in vals]


def _replace(paths: AppPaths, pf: PartFile, text: str) -> Path:
    assert pf.path is not None
    hist = history_dir(paths, pf.file_id)
    hist.mkdir(parents=True, exist_ok=True)
    backup = hist / f"{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.yaml"
    shutil.copy2(pf.path, backup)
    tmp = pf.path.with_suffix(".yaml.tmp")
    tmp.write_bytes(_same_newlines(pf.path, text).encode("utf-8"))
    os.replace(tmp, pf.path)
    return backup


def _same_newlines(path: Path, text: str) -> str:
    """Keep the file's own line endings (a Windows checkout has CRLF; read_text gave LF)."""
    return text.replace("\n", "\r\n") if b"\r\n" in path.read_bytes() else text


def backups(paths: AppPaths, file_id: str) -> list[Path]:
    d = history_dir(paths, file_id)
    return sorted(d.glob("*.yaml"), reverse=True) if d.is_dir() else []


def undo_last(pf: PartFile, reasons: Any, paths: AppPaths) -> Path:
    """Put the newest backup back (the current file becomes a backup itself, then the used backup is removed,
    so repeated undo walks back through the history). Returns the restored backup's path."""
    found = backups(paths, pf.file_id)
    if not found or pf.path is None:
        raise PartEditError(f"{pf.file_id}: no earlier version to go back to")
    last = found[0]
    text = last.read_text(encoding="utf-8")
    _check_text(pf, text, reasons)
    tmp = pf.path.with_suffix(".yaml.tmp")
    tmp.write_bytes(_same_newlines(last, text).encode("utf-8"))
    undone = history_dir(paths, pf.file_id) / "undone"
    undone.mkdir(exist_ok=True)
    shutil.copy2(pf.path, undone / f"{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.yaml")
    os.replace(tmp, pf.path)
    last.unlink()
    return last


# ------------------------------------------------------------------------------------------------
# Single step values (inference settings: confidence, image size)
# ------------------------------------------------------------------------------------------------
_SCALAR = re.compile(r"[^\s,}\]#]+")


def _scalar_text(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    return _num(float(v))


def _replace_scalar(txt: _Text, m: CommentedMap, key: str, value_text: str) -> None:
    if isinstance(m[key], (dict, list)):
        raise PartEditError(f"'{key}' is not a single value")
    line, col = m.lc.value(key)
    row = txt.lines[line]
    if m[key] is None and (col >= len(row) or row[col] in "#,}"):  # `key:` with nothing after it
        txt.lines[line] = row[:col].rstrip() + " " + value_text + (" " + row[col:] if col < len(row) else "")
        return
    hit = _SCALAR.match(row, col)
    if hit is None:
        raise PartEditError(f"cannot locate the value of '{key}' in the file")
    txt.lines[line] = row[: hit.start()] + value_text + row[hit.end() :]


def _insert_scalar(txt: _Text, m: CommentedMap, key: str, value_text: str) -> None:
    """Add ``key: value`` to a map: first entry of a flow map; in a block map after its first key (list item
    ``- id: x``) or before it."""
    if m.fa.flow_style():
        txt.insert_into_map(m, key, value_text)
        return
    first = next(iter(m))
    kline, kcol = m.lc.key(first)
    if txt.lines[kline][:kcol].strip().startswith("-"):
        anchor = "model" if "model" in m and not isinstance(m["model"], (dict, list)) else first
        if isinstance(m[anchor], (dict, list)):
            raise PartEditError("cannot add a value to this step in the file")
        aline, _ = m.lc.key(anchor)
        txt.lines.insert(aline + 1, " " * kcol + f"{key}: {value_text}")
    else:
        txt.lines.insert(kline, " " * kcol + f"{key}: {value_text}")


def set_step_values(
    pf: PartFile, variant: str | None, step_id: str, values: dict[str, Any], reasons: Any, paths: AppPaths
) -> Path | None:
    """Write single values of one step (e.g. ``{"conf": 0.4, "imgsz": 1280}``) into the part file. A value the
    variant overrides is changed in the variant; otherwise in the step itself (every variant that does not
    override it). Only those values change in the text. Returns the backup, None when nothing changed."""
    if pf.path is None:
        raise PartEditError(f"{pf.file_id}: no file to edit")
    current = pf.resolve(variant)
    if not any(s.id == step_id for s in current.pipeline):
        raise PartEditError(f"step '{step_id}' not found")
    before = next(s for s in current.pipeline if s.id == step_id).params
    changes = {k: v for k, v in values.items() if before.get(k, _MISSING) != v}
    if not changes:
        return None
    original = pf.path.read_text(encoding="utf-8")
    doc = _yaml().load(original)
    txt = _Text(original)
    variants = doc.get("variants") or {}
    patch = variants.get(variant) if variant is not None else None
    base_step = next((s for s in doc.get("pipeline") or [] if s.get("id") == step_id), None)
    in_variant: dict[str, bool] = {}
    for k, v in changes.items():
        vt = _scalar_text(v)
        if _patch_has(patch, "steps", step_id, k):
            _replace_scalar(txt, patch["steps"][step_id], k, vt)
            in_variant[k] = True
        elif base_step is not None:
            if k in base_step:
                _replace_scalar(txt, base_step, k, vt)
            else:
                _insert_scalar(txt, base_step, k, vt)
            in_variant[k] = False
        else:
            raise PartEditError(f"step '{step_id}' is not in the part file's pipeline")
        doc = _yaml().load(txt.text())  # positions moved: find them again for the next value
        variants = doc.get("variants") or {}
        patch = variants.get(variant) if variant is not None else None
        base_step = next((s for s in doc.get("pipeline") or [] if s.get("id") == step_id), None)
    text = txt.text()
    _check_text(pf, text, reasons)
    _check_step_values(pf, text, variant, step_id, changes, in_variant)
    return _replace(paths, pf, text)


_MISSING = object()


def _check_step_values(
    pf: PartFile,
    text: str,
    variant: str | None,
    step_id: str,
    changes: dict[str, Any],
    in_variant: dict[str, bool],
) -> None:
    """Every variant has the new value where it should and its old one everywhere else."""
    import yaml as pyyaml

    new = PartFile(raw=pyyaml.safe_load(text), file_id=pf.file_id, path=pf.path)
    raw_variants = pf.raw.get("variants") or {}
    for v in pf.variants or [None]:
        old_p = next(s for s in pf.resolve(v).pipeline if s.id == step_id).params
        new_p = next(s for s in new.resolve(v).pipeline if s.id == step_id).params
        for k, value in changes.items():
            own = v is not None and _patch_has(raw_variants.get(v), "steps", step_id, k)
            hit = v == variant or (not in_variant[k] and not own)
            want = value if hit else old_p.get(k, _MISSING)
            if new_p.get(k, _MISSING) != want:
                raise PartEditError(f"internal check failed for {v} {step_id}.{k} (file not changed)")
