"""Window checks (ウィンドウ検査): extra checks on one window of the part image, added from the part page.

Two kinds, each written into the part file as ordinary steps + one verdict rule, so the engine needs nothing
special to run them:

``detect``    a detector looks only inside the window and the number of objects it finds is checked
              (exactly / at least / at most N, optionally only some classes), e.g. "the 型部 mark is there",
              "no foreign object":  ``<id>_find`` (detect_yolo with ``roi``) [-> ``<id>_keep`` (filter_sort)]
              -> ``<id>`` (count_check, ``mode``)   rule ``fail(<id>)``.
``classify``  the window itself is cut out and classified, each class meaning OK or NG, e.g. "the label is the
              right one":  ``<id>`` (region_classify)   rules ``ng(<id>)`` [+ ``recheck(<id>)``].

A check is added for the whole file (every variant), like a check on the clips. A check whose model is not
usable on this PC yet is saved switched off (``enabled: false`` on its steps) so the part does not turn NG; it
is switched on once its model is linked. Removing a check removes its steps, its rules and nothing else, and
is refused while another step or a mixed verdict rule uses it.

Every change goes through :mod:`aikensa.engine.part_edit` (line edits, backup, undo).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from aikensa.domain.recipe import PartFile, Recipe
from aikensa.engine import part_edit as pe
from aikensa.engine.part_settings import part_image_size

STEP_ID = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
REASON = re.compile(r"^[A-Z][A-Z0-9_]{0,60}$")
MODES = ("exact", "at_least", "at_most")


class WindowCheckError(ValueError):
    pass


@dataclass
class WindowCheck:
    id: str
    kind: str  # detect | classify
    rect: tuple[int, int, int, int]
    model: str
    enabled: bool
    steps: list[str]  # every step of the check, in pipeline order
    window_step: str  # the step that holds the window (roi.rect)
    reasons: list[str] = field(default_factory=list)
    # detect
    keep_classes: list[Any] | None = None
    expect: int | None = None
    mode: str | None = None
    conf: float | None = None
    # classify
    classes: dict[str, str] | None = None
    min_confidence: float | None = None
    below: str | None = None
    note: str | None = None


def _rect_of(params: dict[str, Any]) -> tuple[int, int, int, int] | None:
    roi = params.get("roi")
    if isinstance(roi, dict) and roi.get("rect") is not None:
        return tuple(int(v) for v in roi["rect"])  # type: ignore[return-value]
    return None


def _rule_reasons(rec: Recipe, sid: str) -> list[str]:
    pat = re.compile(rf"\b{re.escape(sid)}\b")
    return list(dict.fromkeys(r.reason for r in rec.verdict if pat.search(r.when) and r.reason))


def list_checks(rec: Recipe) -> list[WindowCheck]:
    """Every window check of a recipe: count checks on a detector that looks at a window (optionally through
    one class filter), and window classifiers. Checks written by hand in the same shape are listed too."""
    by_id = {s.id: s for s in rec.pipeline}
    out: list[WindowCheck] = []
    for s in rec.pipeline:
        p = s.params
        if s.step == "region_classify" and _rect_of(p):
            out.append(
                WindowCheck(
                    id=s.id, kind="classify", rect=_rect_of(p), model=str(p.get("model")),  # type: ignore[arg-type]
                    enabled=s.enabled, steps=[s.id], window_step=s.id, reasons=_rule_reasons(rec, s.id),
                    classes={str(k): str(v) for k, v in (p.get("classes") or {}).items()},
                    min_confidence=float(p.get("min_confidence") or 0.0),
                    below=str(p.get("below_confidence") or "NG"), note=s.note,
                )
            )  # fmt: skip
        elif s.step == "count_check" and p.get("expect") is not None:
            src = by_id.get(str(p.get("source")))
            keep = None
            steps = [s.id]
            if src is not None and src.step == "filter_sort" and not src.params.get("roi"):
                keep = src.params.get("keep_classes")
                steps.insert(0, src.id)
                src = by_id.get(str(src.params.get("source")))
            if src is None or src.step != "detect_yolo" or _rect_of(src.params) is None:
                continue
            steps.insert(0, src.id)
            out.append(
                WindowCheck(
                    id=s.id, kind="detect", rect=_rect_of(src.params), model=str(src.params.get("model")),  # type: ignore[arg-type]
                    enabled=all(by_id[x].enabled for x in steps), steps=steps, window_step=src.id,
                    reasons=_rule_reasons(rec, s.id), keep_classes=keep, expect=int(p["expect"]),
                    mode=str(p.get("mode") or "exact"), conf=float(src.params.get("conf") or 0.25),
                    note=s.note,
                )
            )  # fmt: skip
    return out


def _users(rec: Recipe, steps: set[str]) -> list[str]:
    """Steps outside ``steps`` whose parameters name one of them (``source``, ``ref`` …)."""
    out = []
    for s in rec.pipeline:
        if s.id in steps:
            continue
        text = json.dumps(s.params, ensure_ascii=False)
        if any(re.search(rf'"{re.escape(x)}(\.[a-z]+)?"', text) for x in steps):
            out.append(s.id)
    return out


@dataclass
class Edit:
    """A part-file text being edited (several operations, checked and written once)."""

    pf: PartFile
    text: str
    added: list[str] = field(default_factory=list)


def start(pf: PartFile) -> Edit:
    if pf.path is None:
        raise WindowCheckError(f"{pf.file_id}: no part file to edit")
    return Edit(pf, pf.path.read_text(encoding="utf-8"))


def _parsed(e: Edit) -> PartFile:
    try:
        return pe.parse_text(e.pf, e.text)
    except Exception as exc:
        raise WindowCheckError(f"the edited part file cannot be read: {exc}") from None


def _recipes(pf: PartFile) -> list[Recipe]:
    return [pf.resolve(v) for v in (pf.variants or [None])]


def _check_rect(pf: PartFile, rect: Any) -> tuple[int, int, int, int]:
    if not isinstance(rect, list | tuple) or len(rect) != 4:
        raise WindowCheckError("rect: [x, y, w, h] in part-image pixels")
    x, y, w, h = (round(float(v)) for v in rect)
    if w < 8 or h < 8 or x < 0 or y < 0:
        raise WindowCheckError(f"window {[x, y, w, h]}: x, y >= 0 and at least 8 × 8 px")
    for rec in _recipes(pf):
        size = part_image_size(rec)
        if size and (x + w > size[0] or y + h > size[1]):
            raise WindowCheckError(
                f"window {[x, y, w, h]} goes outside the {size[0]} × {size[1]} px part image of {rec.id}"
            )
    return x, y, w, h


def add(e: Edit, op: dict[str, Any], ready: dict[str, str]) -> None:
    """Add a window check. ``ready``: model slot -> task, for slots whose model is usable on this PC (a check
    on any other slot is saved switched off)."""
    sid = str(op.get("id") or "")
    if not STEP_ID.match(sid):
        raise WindowCheckError("id: lower-case letters, digits and _ (start with a letter)")
    kind = str(op.get("kind") or "")
    if kind not in ("detect", "classify"):
        raise WindowCheckError("kind: detect or classify")
    reason = str(op.get("reason") or "")
    if not REASON.match(reason):
        raise WindowCheckError("reason: a code from the NG reason list")
    model = str(op.get("model") or "")
    if not STEP_ID.match(model):
        raise WindowCheckError("model: lower-case letters, digits and _ (start with a letter)")
    pf = _parsed(e)
    if any("verdict" in (p or {}) for p in (pf.raw.get("variants") or {}).values()):
        raise WindowCheckError("a variant has its own verdict list: add the check in the file")
    rect = _check_rect(pf, op.get("rect"))
    task = "detect" if kind == "detect" else "classify"
    ids = {s.id for rec in _recipes(pf) for s in rec.pipeline}
    new_ids = [f"{sid}_find", f"{sid}_keep", sid] if kind == "detect" else [sid]
    taken = [x for x in new_ids if x in ids]
    if taken:
        raise WindowCheckError(f"a step '{taken[0]}' exists already: choose another id")
    base = pf.resolve(pf.variants[0] if pf.variants else None)
    for rec in _recipes(pf):
        if model in rec.models and rec.models[model].task != task:
            raise WindowCheckError(f"model '{model}' is a {rec.models[model].task} model, not {task}")
    if model not in base.models:
        e.text = pe.add_model_slot(e.text, model, {"alias": f"{pf.file_id}/{model}@current", "task": task})
    on = ready.get(model) == task
    last = base.pipeline[-1].id if base.pipeline else None
    if last is None:
        raise WindowCheckError("the part has no steps to add a check after")
    steps: list[dict[str, Any]] = []
    rules: list[dict[str, Any]] = []
    note = " ".join(str(op.get("note") or "").split())[:500] or None
    if kind == "detect":
        expect = op.get("expect", 1)
        if not isinstance(expect, int) or not 0 <= expect <= 1000:
            raise WindowCheckError("expect: a number of objects, 0 to 1000")
        mode = str(op.get("mode") or "at_least")
        if mode not in MODES:
            raise WindowCheckError("mode: exact, at_least or at_most")
        conf = float(op.get("conf", 0.5))
        if not 0 < conf <= 1:
            raise WindowCheckError("conf: 0 to 1")
        classes = op.get("classes") or None
        if classes is not None and (
            not isinstance(classes, list) or not all(isinstance(c, int | str) for c in classes)
        ):
            raise WindowCheckError("classes: class ids or names to count (empty = every class)")
        find: dict[str, Any] = {"id": f"{sid}_find", "step": "detect_yolo", "model": model,
                                "roi": {"rect": list(rect)}, "conf": conf}  # fmt: skip
        steps.append(find)
        source = find["id"]
        if classes:
            keep = {"id": f"{sid}_keep", "step": "filter_sort", "source": source, "keep_classes": classes}
            steps.append(keep)
            source = f"{sid}_keep"
        count: dict[str, Any] = {"id": sid, "step": "count_check", "source": source, "expect": expect}
        if mode != "exact":
            count["mode"] = mode
        steps.append(count)
        rules.append({"when": f"fail({sid})", "reason": reason})
    else:
        classes = op.get("classes") or {}
        meanings = classes.values() if isinstance(classes, dict) else []
        if not classes or not isinstance(classes, dict) or any(v not in ("OK", "NG") for v in meanings):
            raise WindowCheckError("classes: each class of the classifier -> OK or NG")
        below = str(op.get("below") or "NG")
        if below not in ("NG", "OK", "recheck"):
            raise WindowCheckError("below: NG, OK or recheck")
        mc = float(op.get("min_confidence", 0.0))
        if not 0 <= mc <= 1:
            raise WindowCheckError("min_confidence: 0 to 1")
        meaning = {str(k): str(v) for k, v in classes.items()}
        st: dict[str, Any] = {"id": sid, "step": "region_classify", "roi": {"rect": list(rect)},
                              "model": model, "classes": meaning}  # fmt: skip
        if mc > 0:
            st.update(min_confidence=mc, below_confidence=below)
        steps.append(st)
        rules.append({"when": f"ng({sid})", "reason": reason})
        if mc > 0 and below == "recheck":
            rules.append({"when": f"recheck({sid})", "reason": reason, "status": "RECHECK"})
    if note:
        steps[-1]["note"] = note
    if not on:
        for st in steps:
            st["enabled"] = False
    for st in steps:
        e.text = pe.insert_step(e.text, last, st)
        last = st["id"]
    n_rules = len(base.verdict)
    for i, r in enumerate(rules):
        e.text = pe.insert_rule(e.text, n_rules + i, r)
    e.added.append(sid)


def _find(e: Edit, cid: str) -> tuple[PartFile, WindowCheck]:
    pf = _parsed(e)
    for rec in _recipes(pf):
        c = next((c for c in list_checks(rec) if c.id == cid), None)
        if c is not None:
            return pf, c
    raise WindowCheckError(f"'{cid}' is not a window check")


def remove(e: Edit, cid: str) -> None:
    pf, c = _find(e, cid)
    steps = set(c.steps)
    for rec in _recipes(pf):
        users = _users(rec, steps)
        if users:
            raise WindowCheckError(f"step(s) {', '.join(users)} use '{cid}': it cannot be removed here")
    rec = pf.resolve(pf.variants[0] if pf.variants else None)
    single = re.compile(r"\s*(not\s+)?(fail|ng|recheck|missing|empty|count_mismatch)\(\s*(\w+)\s*\)\s*")
    for i in reversed(range(len(rec.verdict))):
        r = rec.verdict[i]
        if not any(re.search(rf"\b{re.escape(x)}\b", r.when) for x in steps):
            continue
        m = single.fullmatch(r.when)
        if m is None or m.group(3) not in steps:
            raise WindowCheckError(
                f"verdict rule '{r.when}' uses '{cid}' with other steps: edit it in the file"
            )
        e.text = pe.remove_rule(e.text, i)
    for x in reversed(c.steps):
        e.text = pe.remove_step(e.text, x)


def set_enabled(e: Edit, cid: str, on: bool, ready: dict[str, str]) -> None:
    pf, c = _find(e, cid)
    task = "detect" if c.kind == "detect" else "classify"
    if on and ready.get(c.model) != task:
        raise WindowCheckError(
            f"model '{c.model}' is not usable on this PC yet: link a {task} model to the slot first"
        )
    for v in pf.variants or [None]:
        cur = pe.parse_text(e.pf, e.text)
        for x in c.steps:
            e.text = pe.edit_text(cur, e.text, v, {("steps", x, "enabled"): None if on else False})
            cur = pe.parse_text(e.pf, e.text)


def save(e: Edit, reasons: Any, paths: Any) -> Any:
    try:
        pe.check_text(e.pf, e.text, reasons)
    except Exception as exc:
        raise WindowCheckError(f"the result would not load: {exc}") from None
    if e.pf.path is not None and e.text == e.pf.path.read_text(encoding="utf-8"):
        return None
    return pe.write_text(paths, e.pf, e.text)
