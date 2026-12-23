"""クリップ構成: a part's clip chain and the part-file edits that change it (WORKFLOW_DESIGN.md §3.2, §5.4).

The chain is read from the recipe: the main pitch check (``tolerance_check``) measures a ``pitch_chain`` over
sorted clip detections (usually a ``filter_sort`` step). From it come the clip count, what each pitch column
measures (end -> C1, C1 -> C2 …, katabu, TOTAL), the expected clip types (``class_sequence_check``) and the
checks per clip (``crop_classify`` steps whose detections are those clips, possibly chained after each other).

An edit is a list of operations (add / remove a clip, change its type, leave a segment out, nominal values,
which clips a check looks at, add / remove a check). They are applied to the part file's **text** in memory
(``Draft``): every list that has one entry per column or per clip changes together, so they never disagree.
The draft can be shown as a diff, tried on an image and then written (backup + undo like every part edit).
"""

from __future__ import annotations

import difflib
import itertools
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from aikensa.domain.recipe import REASON, STEP_ID, PartFile, Recipe
from aikensa.engine import part_edit as pe
from aikensa.engine.runner import (
    _spec_or_list,
    chain_segments,
    compile_recipe,
    main_check,
    pitch_layout,
    pitch_spec,
)
from aikensa.engine.steps import expected_clips, resolve_positions, source_parts

LIST_FIELDS = ("spec", "tol", "tol_minus", "display_tol", "display_tol_minus")
_CLIP = re.compile(r"^(?P<pre>.*@)?C(?P<k>\d+)$")
_CLIP_IN = re.compile(r"(?<![A-Za-z0-9])C\d+(?![A-Za-z0-9])")  # every clip in a column key
_RULE_TERM = r"\b(ng|recheck)\(\s*{}\s*\)"


class ChainError(ValueError):
    """The edit cannot be made (message for the engineer)."""


def col_key(span: tuple[str, str]) -> str:
    """A pitch column by what it measures: ``L-C1``, ``C1-C2``, ``C8-R``, ``kp`` (appended), ``h@C3``,
    ``TOTAL``."""
    a, b = span
    return f"{a}-{b}" if b else a


# ------------------------------------------------------------------------------------------------
# Reading the chain
# ------------------------------------------------------------------------------------------------
@dataclass
class CheckRow:
    id: str
    model: str
    parent: str | None  # the check it runs after (compound) or is the second opinion of (cascade)
    after: str | None  # "ok" / "ng" (compound) / "uncertain" (cascade); None = on the chain itself
    positions: list[int] | None
    which: str
    class_filter: list[Any] | None
    clips: list[int]  # clip numbers (1 = first) this check looks at
    classes: dict[str, str]
    min_confidence: float
    below: str
    crop_size: int | None
    enabled: bool
    note: str | None
    rules: list[tuple[str, str]]  # (reason, status) of the verdict rules that use it

    @property
    def all_clips(self) -> bool:
        return self.positions is None and self.which == "all" and self.class_filter is None


@dataclass
class HeightRow:
    """The clip-height measurement of the chain (a ``clip_keypoint_offset`` step in the pitch table)."""

    id: str
    model: str
    pad: int
    reference: str  # crop_centre (legacy) / box_centre / keypoint
    ref_keypoint: int
    keypoint: int
    conf: float
    imgsz: int | None
    axis: str
    enabled: bool


HEIGHT_KEYS = ("pad", "reference", "ref_keypoint", "keypoint", "conf", "imgsz")


@dataclass
class EndsRow:
    """How the part ends (the end segments of the pitch table) are found."""

    method: (
        str  # keypoint (a pose model on each end window) / mask (where the segmentation mask ends) / other
    )
    keypoint: tuple[str, str] | None  # the left / right keypoint_point steps (in use or switched off)
    edge: tuple[str, str] | None  # the left / right mask_edge_point steps
    mask_steps: list[str]  # segment_presence steps whose masks the edge scan uses
    y_offset: int = 0  # mask: scan row = clip centre y + this


@dataclass
class MarkRow:
    gap: int  # where the marking is expected: 0 = before C1, k = between Ck and Ck+1, clips = after the last
    type: Any  # its class (id or name, as the order check lists it)


@dataclass
class MarkRule:
    reason: str
    when: str


@dataclass
class Markings:
    """Markings (painted marks between clips, e.g. 828387YA1A pink / yellow) checked with the clips: one
    class_sequence_check over a filter that keeps the clip classes and the marking classes. Read only."""

    step: str  # the order check (class_sequence_check)
    source: str  # its filter_sort step (clips + markings, sorted by x)
    clip_types: list[Any]  # expected type per clip
    marks: list[MarkRow]
    classes: list[Any]  # marking classes: kept by the order filter, not by the chain filter
    enabled: bool
    rules: list[MarkRule]  # verdict rules on the order check
    color_steps: list[str]  # filters that keep only marking classes
    color_rules: list[MarkRule]  # verdict rules on those filters (e.g. MARKING_COLOR_MISMATCH)
    by: str = "id"  # the order list names classes by id or name


@dataclass
class MarkItem:
    """A marking checked on its own step (マーキング of クリップ構成): ``gap_marking`` (in one gap of the
    chain, or anywhere in a window detector's detections) or the legacy ``marker_pitch`` (型部: clip <-> mark
    distance in a window)."""

    id: str  # its step
    kind: str  # gap (in a gap of the chain) / window (its own detector on a window)
    step_type: str  # gap_marking / marker_pitch
    source: str  # the detections it is looked for in
    classes: list[Any]  # the expected marking
    wrong: list[Any]  # a wrong colour there (gap_marking wrong_classes)
    gap: int | None  # kind gap: 0 = before C1, k = between Ck and Ck+1
    measure: str  # none / left / right (gap_marking); marker_pitch: none / clip
    ref_classes: list[Any]  # window: measured from these (marker_pitch: its clip class)
    pick: str | None  # marker_pitch: rightmost / leftmost / first_two
    column: str | None  # its pitch column (measured), None = only there or not
    detect: str | None  # window: the detection step (its roi = the window)
    rect: tuple[int, int, int, int] | None  # window: the window
    model: str | None  # window: the detector's model slot
    enabled: bool
    rules: list[MarkRule]  # verdict rules on it


@dataclass
class Chain:
    chain: str  # the sorted clip detections
    raw: str  # the detection step the chain is filtered from
    pitch: str  # pitch_chain step
    check: str  # the main tolerance_check
    clips: int
    spans: list[tuple[str, str]]
    labels: list[str]
    nominal: list[float]
    exclude: list[int]  # clip->clip segments left out (0 = C1-C2)
    has_start: bool
    has_end: bool
    types: list[Any] | None  # expected clip type per clip (class_sequence_check)
    type_by: str
    seq_step: str | None
    keep: list[Any] | None  # classes the chain keeps (filter_sort keep_classes)
    detector: str | None  # model of the detection step
    checks: list[CheckRow] = field(default_factory=list)
    height: HeightRow | None = None  # clip heights measured as a per-clip table of the pitch table
    total_of: str = "all"
    ends: EndsRow | None = None  # both ends measured: how they are found
    markings: Markings | None = None  # clip types + markings checked in one order (types is None then)
    marks: list[MarkItem] = field(default_factory=list)  # markings checked on their own steps
    total_skip: list[str] = field(default_factory=list)  # appended values left out of TOTAL

    @property
    def columns(self) -> list[str]:
        return [col_key(s) for s in self.spans]


def describe(rec: Recipe, names: dict[int, str] | None = None) -> Chain | None:
    """The clip chain of a resolved recipe; None = the part has no pitch table over a clip chain."""
    c = compile_recipe(rec)
    m = main_check(c)
    if m is None:
        return None
    steps = {s.cfg.id: s for s in c.steps}
    mp: Any = m.params
    src = steps.get(mp.source)
    if src is None or src.cfg.step != "pitch_chain":
        return None
    p: Any = src.params
    spec = [float(v) for v in _spec_or_list(rec, mp.spec)]
    lay = pitch_layout(p, len(spec), expected_clips(rec, p.chain))
    if lay is None:
        return None
    clips, spans = lay
    chain_id = p.chain
    cs = steps.get(chain_id)
    keep = None
    raw = chain_id
    if cs is not None and cs.cfg.step == "filter_sort":
        raw = cs.params.source  # type: ignore[attr-defined]
        keep = cs.params.keep_classes  # type: ignore[attr-defined]
    det = steps.get(raw)
    detector = getattr(det.params, "model", None) if det is not None else None
    seq = next(
        (s for s in c.steps
         if s.cfg.step == "class_sequence_check" and s.cfg.enabled and s.params.source == chain_id),  # type: ignore[attr-defined]
        None,
    )  # fmt: skip
    types = None
    type_by = "id"
    if seq is not None:
        sp: Any = seq.params
        type_by = sp.by
        types = [int(t) if sp.by == "id" else t for t in _spec_or_list(rec, sp.expect)]
    n_in = clips - 1
    exclude = sorted({i % n_in for i in p.exclude_inner if n_in and -n_in <= i < n_in})
    ch = Chain(
        chain=chain_id, raw=raw, pitch=src.cfg.id, check=m.cfg.id, clips=clips, spans=spans,
        labels=(pitch_spec(c) or {}).get("labels", []), nominal=spec, exclude=exclude,
        has_start=p.start is not None, has_end=p.end is not None, types=types, type_by=type_by,
        seq_step=seq.cfg.id if seq is not None else None, keep=list(keep) if keep is not None else None,
        detector=detector, total_of=getattr(p, "total_of", "all"), total_skip=list(p.total_skip),
    )  # fmt: skip
    ch.checks = _checks(rec, c, ch, names)
    ch.marks = _mark_items(rec, c, ch, p)
    if seq is None:
        ch.markings = _markings(rec, c, ch, names)
        if ch.markings is not None:
            ch.type_by = ch.markings.by
    if p.start is not None and p.end is not None:
        ch.ends = _ends(rec, p.start, p.end)
    for tid in p.append_tables:
        hs = steps.get(tid)
        if hs is not None and hs.cfg.step == "clip_keypoint_offset" and hs.params.source == chain_id:  # type: ignore[attr-defined]
            hp: Any = hs.params
            ch.height = HeightRow(
                id=tid, model=hp.model, pad=hp.pad, reference=hp.reference, ref_keypoint=hp.ref_keypoint,
                keypoint=hp.keypoint, conf=hp.conf, imgsz=hp.imgsz, axis=hp.axis, enabled=hs.cfg.enabled,
            )  # fmt: skip
            break
    return ch


def _side(rec: Recipe, params: dict[str, Any]) -> str | None:
    """left / right: which end a window step looks at (its strip, or which half its window is in)."""
    roi = params.get("roi")
    if not isinstance(roi, dict):
        return None
    if roi.get("strip") in ("left", "right"):
        return str(roi["strip"])
    rect = roi.get("rect")
    width = rec.image.size[0] if rec.image.size else None
    if rect is None or not width:
        return None
    return "left" if rect[0] + rect[2] / 2 < width / 2 else "right"


def _pair(rec: Recipe, step_type: str, start: str, end: str) -> tuple[str, str] | None:
    """The left / right steps of one type: the pitch ends if they are of that type, else the only two."""
    by_id = {s.id: s for s in rec.pipeline}
    if by_id[start].step == step_type and by_id[end].step == step_type:
        return start, end
    found: dict[str, list[str]] = {"left": [], "right": []}
    for s in rec.pipeline:
        if s.step == step_type:
            side = s.params.get("side") if step_type == "mask_edge_point" else _side(rec, s.params)
            if side in found:
                found[str(side)].append(s.id)
    if len(found["left"]) == 1 and len(found["right"]) == 1:
        return found["left"][0], found["right"][0]
    return None


def _ends(rec: Recipe, start: str, end: str) -> EndsRow:
    by_id = {s.id: s for s in rec.pipeline}
    kinds = {by_id[start].step, by_id[end].step}
    method = (
        {"keypoint_point": "keypoint", "mask_edge_point": "mask"}.get(kinds.pop(), "other")
        if len(kinds) == 1
        else "other"
    )
    edge = _pair(rec, "mask_edge_point", start, end)
    return EndsRow(
        method=method,
        keypoint=_pair(rec, "keypoint_point", start, end),
        edge=edge,
        mask_steps=[s.id for s in rec.pipeline if s.step == "segment_presence"],
        y_offset=int(by_id[edge[0]].params.get("y_offset", 0)) if edge else 0,
    )


def _root(steps: dict[str, Any], sid: str, depth: int = 0) -> str | None:
    s = steps.get(sid)
    if s is None or s.cfg.step != "crop_classify" or depth > 20:
        return None
    base, kind = source_parts(s.params.source)
    return base if kind is None else _root(steps, base, depth + 1)


def _matches(t: Any, keys: list[Any], names: dict[int, str] | None) -> bool:
    return any(t == k or (names and isinstance(t, int) and names.get(t) == k) for k in keys)


def _same_class(a: Any, b: Any, names: dict[int, str] | None) -> bool:
    """One detector class, whether each side names it by id or by name."""
    if a == b:
        return True
    if not names:
        return False
    na = names.get(a) if isinstance(a, int) else a
    nb = names.get(b) if isinstance(b, int) else b
    return na is not None and na == nb


def _rules_on(rec: Recipe, sid: str) -> list[MarkRule]:
    pat = re.compile(r"\b\w+\(\s*" + re.escape(sid) + r"\s*\)")
    return [MarkRule(r.reason, r.when) for r in rec.verdict if pat.search(r.when)]


def _markings(rec: Recipe, c: Any, ch: Chain, names: dict[int, str] | None) -> Markings | None:
    """The order check over the clips and markings between them (None = the part has none). The clip entries
    of its list are the chain's classes; it must list exactly one per clip."""
    if ch.keep is None:
        return None
    steps = {s.cfg.id: s for s in c.steps}
    for s in c.steps:
        if s.cfg.step != "class_sequence_check":
            continue
        sp: Any = s.params
        src = steps.get(sp.source)
        if src is None or src.cfg.step != "filter_sort" or src.params.source != ch.raw:  # type: ignore[attr-defined]
            continue
        kept = src.params.keep_classes  # type: ignore[attr-defined]
        if not kept:
            continue
        order = [int(t) if sp.by == "id" else t for t in _spec_or_list(rec, sp.expect)]
        is_clip = [any(_same_class(t, k, names) for k in ch.keep) for t in order]
        if sum(is_clip) != ch.clips or all(is_clip):
            continue
        marks, clip_types, n = [], [], 0
        for t, clip in zip(order, is_clip, strict=True):
            if clip:
                clip_types.append(t)
                n += 1
            else:
                marks.append(MarkRow(gap=n, type=t))
        classes = [k for k in kept if not any(_same_class(k, x, names) for x in ch.keep)]
        color = [
            x.cfg.id
            for x in c.steps
            if x.cfg.step == "filter_sort"
            and x.cfg.id != src.cfg.id
            and x.params.source == ch.raw  # type: ignore[attr-defined]
            and x.params.keep_classes  # type: ignore[attr-defined]
            and all(any(_same_class(k, m, names) for m in classes) for k in x.params.keep_classes)  # type: ignore[attr-defined]
        ]
        return Markings(
            step=s.cfg.id, source=src.cfg.id, clip_types=clip_types, marks=marks, classes=list(classes),
            enabled=s.cfg.enabled, rules=_rules_on(rec, s.cfg.id), color_steps=color,
            color_rules=list({(r.reason, r.when): r for sid in color for r in _rules_on(rec, sid)}.values()),
            by=sp.by,
        )  # fmt: skip
    return None


def _mark_items(rec: Recipe, c: Any, ch: Chain, pitch: Any) -> list[MarkItem]:
    """Markings on their own steps: gap_marking on this chain or on a window detector, and marker_pitch."""
    steps = {s.cfg.id: s for s in c.steps}
    out: list[MarkItem] = []
    for s in c.steps:
        t = s.cfg.step
        if t not in ("gap_marking", "marker_pitch"):
            continue
        p: Any = s.params
        if t == "gap_marking" and p.chain is not None and p.chain != ch.chain:
            continue
        src = steps.get(p.source)
        roi = getattr(src.params, "roi", None) if src is not None else None
        window = t == "marker_pitch" or p.chain is None
        rect = tuple(roi.rect) if window and roi is not None and roi.rect is not None else None
        col = s.cfg.id if s.cfg.id in pitch.append else None
        if t == "marker_pitch":
            classes, wrong, ref, measure, pick = (
                [p.mark_class],
                [],
                [p.clip_class],
                "clip" if col else "none",
                p.pick,
            )
        else:
            classes, wrong, ref, measure, pick = (
                list(p.classes),
                list(p.wrong_classes),
                list(p.ref_classes),
                p.measure,
                None,
            )
        out.append(
            MarkItem(
                id=s.cfg.id, kind="window" if window else "gap", step_type=t, source=p.source,
                classes=classes,
                wrong=wrong, gap=None if window else min(p.gap, ch.clips), measure=measure, ref_classes=ref,
                pick=pick, column=col, detect=p.source if window and src is not None else None,
                rect=rect,  # type: ignore[arg-type]
                model=getattr(src.params, "model", None) if window and src is not None else None,
                enabled=s.cfg.enabled, rules=_rules_on(rec, s.cfg.id),
            )
        )  # fmt: skip
    return out


def _checks(rec: Recipe, c: Any, ch: Chain, names: dict[int, str] | None) -> list[CheckRow]:
    steps = {s.cfg.id: s for s in c.steps}
    rows: list[CheckRow] = []
    for s in c.steps:
        if s.cfg.step != "crop_classify" or _root(steps, s.cfg.id) != ch.chain:
            continue
        p: Any = s.params
        base, kind = source_parts(p.source)
        sel = p.select
        if kind == "uncertain":
            parent_row = next((r for r in rows if r.id == base), None)
            clips = parent_row.clips if parent_row else []
        else:
            idx = list(range(ch.clips))
            if sel.positions is not None:
                keep = resolve_positions(sel.positions, ch.clips)
                idx = [i for i in idx if i in keep]
            if sel.classes is not None and ch.types is not None:
                idx = [
                    i for i in idx if i < len(ch.types) and _matches(ch.types[i], list(sel.classes), names)
                ]
            idx = {"all": idx, "first": idx[:1], "last": idx[-1:], "all_but_first": idx[1:],
                   "all_but_last": idx[:-1]}[sel.which]  # fmt: skip
            if kind is not None:
                parent_row = next((r for r in rows if r.id == base), None)
                if parent_row is not None:
                    idx = [i for i in idx if i + 1 in parent_row.clips]
            clips = [i + 1 for i in idx]
        pat = re.compile(_RULE_TERM.format(re.escape(s.cfg.id)))
        rules = [(r.reason, r.status) for r in rec.verdict if pat.search(r.when)]
        rows.append(
            CheckRow(
                id=s.cfg.id, model=p.model, parent=base if kind is not None else None, after=kind,
                positions=list(sel.positions) if sel.positions is not None else None, which=sel.which,
                class_filter=list(sel.classes) if sel.classes is not None else None, clips=clips,
                classes=dict(p.classes), min_confidence=p.min_confidence, below=p.below_confidence,
                crop_size=p.crop.size if p.crop.mode == "fixed" else None, enabled=s.cfg.enabled,
                note=s.cfg.note, rules=rules,
            )
        )  # fmt: skip
    return rows


# ------------------------------------------------------------------------------------------------
# Draft: operations applied to the part file text in memory
# ------------------------------------------------------------------------------------------------
@dataclass
class Draft:
    original: PartFile
    pf: PartFile
    text: str
    variant: str | None
    scope: list[str | None]  # variants whose chain the edits change
    names: dict[int, str] | None = None  # detector class id -> name (for clip types)
    # classifier slot -> class names of the model linked to it here (a slot without a usable model is left
    # out); None = not known (no rule about models, e.g. offline tools)
    models: dict[str, list[str]] | None = None
    flagged: set[str] = field(default_factory=set)  # column keys whose values were guessed: check them
    touched: set[str] = field(default_factory=set)  # checks added / removed (every variant)
    added_models: set[str] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)
    # step -> reason codes of its rules: checks an edit switched off, because nothing is left to look for
    switched_off: dict[str, list[str]] = field(default_factory=dict)

    @property
    def chain(self) -> Chain | None:
        return describe(self.pf.resolve(self.variant), self.names)

    def diff(self) -> list[str]:
        old = (self.original.path.read_text(encoding="utf-8") if self.original.path else "").split("\n")
        return list(difflib.unified_diff(old, self.text.split("\n"), "before", "after", lineterm="", n=1))[2:]


def _names_of(v: str | None) -> str:
    return v or ""


def scope_of(pf: PartFile, variant: str | None, variant_only: bool) -> list[str | None]:
    """Variants a chain edit changes: every variant sharing this variant's nominal list (or this one only)."""
    if not pf.variants:
        return [None]
    if variant_only:
        return [variant]
    rec = pf.resolve(variant)
    ch = describe(rec)
    if ch is None:
        raise ChainError(f"{rec.id}: no clip chain (the pitch check does not measure a pitch_chain)")
    path = _list_paths(rec, ch)["spec"]
    assert path is not None
    shared = pe.where_written(pf, variant, path)
    counts = {v: (describe(pf.resolve(v)) or ch).clips for v in shared if v}
    if any(n != ch.clips for n in counts.values()):
        return [variant]
    return [v or None for v in shared]


def start_draft(
    pf: PartFile,
    variant: str | None,
    variant_only: bool = False,
    names: dict[int, str] | None = None,
    models: dict[str, list[str]] | None = None,
) -> Draft:
    """``models``: classifier slot -> class names of its linked model (slots without a usable model left out);
    with it, a check is added switched off until its model is ready, and cannot be switched on before."""
    if pf.path is None:
        raise ChainError(f"{pf.file_id}: no part file to edit")
    if pf.variants and variant is None:
        raise ChainError(f"{pf.file_id}: choose a variant")
    text = pf.path.read_text(encoding="utf-8")
    scope = scope_of(pf, variant, variant_only)
    return Draft(pf, pf_parse(pf, text), text, variant, scope, names, models)


def pf_parse(pf: PartFile, text: str) -> PartFile:
    try:
        return pe.parse_text(pf, text)
    except pe.PartEditError:
        raise
    except Exception as exc:
        raise ChainError(f"the edited part file cannot be read: {exc}") from None


def apply_ops(d: Draft, ops: list[dict[str, Any]]) -> Draft:
    for i, op in enumerate(ops):
        kind = op.get("op")
        fn = _OPS.get(str(kind))
        if fn is None:
            raise ChainError(f"operation {i + 1}: unknown op '{kind}' (known: {', '.join(_OPS)})")
        try:
            fn(d, op)
        except (pe.PartEditError, ChainError, KeyError, ValueError, TypeError) as exc:
            msg = exc.args[0] if exc.args else exc
            raise ChainError(f"operation {i + 1} ({kind}): {msg}") from None
    return d


def verify(d: Draft, reasons: Any) -> PartFile:
    """Every variant compiles; variants outside the scope keep every value (apart from checks added / removed
    for the whole file); every variant in the scope still has a readable chain."""
    try:
        new = pe.check_text(d.original, d.text, reasons)
    except Exception as exc:
        raise ChainError(f"the result would not load: {exc}") from None
    scope = {_names_of(v) for v in d.scope}
    for v in d.original.variants or [None]:
        if _names_of(v) in scope:
            after = describe(new.resolve(v), d.names)
            if after is None:
                raise ChainError(f"{v or new.file_id}: the pitch table no longer matches the clip chain")
            before = describe(d.original.resolve(v), d.names)
            if before is not None and before.markings is not None and after.markings is None:
                raise ChainError(
                    f"{v or new.file_id}: clips and markings are checked in one order "
                    f"({before.markings.step}); this edit would no longer match it - "
                    "change that order in the part file"
                )
            continue
        if _normal(d.original.resolve(v), d) != _normal(new.resolve(v), d):
            raise ChainError(f"internal check failed: variant {v} would change too (nothing saved)")
    return new


def _normal(rec: Recipe, d: Draft) -> dict[str, Any]:
    data = rec.model_dump(mode="json", by_alias=True)
    data["pipeline"] = [s for s in data["pipeline"] if s["id"] not in d.touched]
    pats = [re.compile(rf"\b{re.escape(t)}\b") for t in d.touched]
    data["verdict"] = [r for r in data["verdict"] if not any(p.search(r["when"]) for p in pats)]
    data["models"] = {k: v for k, v in data["models"].items() if k not in d.added_models}
    return data


def save(d: Draft, reasons: Any, paths: Any) -> Any:
    verify(d, reasons)
    if d.text == (d.original.path.read_text(encoding="utf-8") if d.original.path else None):
        return None
    return pe.write_text(paths, d.original, d.text)


# ------------------------------------------------------------------------------------------------
# Chain edits (one entry per column / clip changes together)
# ------------------------------------------------------------------------------------------------
def _list_paths(rec: Recipe, ch: Chain) -> dict[str, tuple[str, ...] | None]:
    raw = next(s for s in rec.pipeline if s.id == ch.check).params
    out: dict[str, tuple[str, ...] | None] = {}
    for f in LIST_FIELDS:
        v = raw.get(f)
        out[f] = ("spec", v) if isinstance(v, str) else (("steps", ch.check, f) if v is not None else None)
    return out


def _types_path(rec: Recipe, ch: Chain) -> tuple[str, ...] | None:
    if ch.seq_step is None:
        return None
    v = next(s for s in rec.pipeline if s.id == ch.seq_step).params.get("expect")
    return ("spec", v) if isinstance(v, str) else ("steps", ch.seq_step, "expect")


def _list_values(rec: Recipe, ch: Chain) -> dict[str, list[float]]:
    raw = next(s for s in rec.pipeline if s.id == ch.check).params
    return {f: [float(x) for x in _spec_or_list(rec, raw[f])] for f in LIST_FIELDS if raw.get(f) is not None}


def _kind(key: str) -> str:
    if "@" in key:
        return "table:" + key.split("@")[0]
    if key == "TOTAL":
        return "total"
    parts = key.split("-")
    if len(parts) == 2 and all(p in ("L", "R") or _CLIP.match(p) for p in parts):
        return "end" if "L" in parts or "R" in parts else "inner"
    return "other:" + key


def _in_total(key: str, total_of: str, skip: list[str] | None = None) -> bool:
    if key == "TOTAL" or key in (skip or []):
        return False
    if total_of == "chain":
        return _kind(key) in ("end", "inner")
    if total_of == "no_tables":
        return not _kind(key).startswith("table:")
    return True


Derive = Callable[[str, dict[str, int]], dict[str, float] | None]


def _remap(
    d: Draft,
    v: str | None,
    new_clips: int,
    fwd: dict[int, int | None],
    new_exclude: list[int],
    derive: Derive,
    new_types: list[Any] | None,
) -> dict[tuple[str, ...], Any]:
    """Writes that turn variant ``v``'s chain into ``new_clips`` clips: old clip k becomes clip ``fwd[k]``
    (None = removed). Columns found again keep their values; a new column gets ``derive(key, old indexes)``
    (its values per list) or the values of a column of the same kind, and is flagged for review."""
    rec = d.pf.resolve(v)
    ch = describe(rec, d.names)
    assert ch is not None
    pstep: Any = next(s for s in compile_recipe(rec).steps if s.cfg.id == ch.pitch).params
    new_spans = chain_segments(pstep, new_clips, new_exclude)
    if new_spans is None or not new_spans:
        raise ChainError("the pitch table would have no columns")

    def fwd_label(lbl: str) -> str | None:
        m = _CLIP.match(lbl)
        if not m:
            return lbl
        k = fwd.get(int(m.group("k")))
        return None if k is None else f"{m.group('pre') or ''}C{k}"

    old_at: dict[str, int] = {}
    for i, (a, b) in enumerate(ch.spans):
        fa, fb = fwd_label(a), (fwd_label(b) if b else "")
        if fa is not None and fb is not None:
            old_at[col_key((fa, fb))] = i
    old_idx = {k: i for i, k in enumerate(ch.columns)}
    values = _list_values(rec, ch)
    new: dict[str, list[float]] = {f: [] for f in values}
    keys = [col_key(s) for s in new_spans]
    for k in keys:
        if k in old_at:
            for f in values:
                new[f].append(values[f][old_at[k]])
            continue
        if k == "TOTAL":
            for f in values:
                new[f].append(values[f][old_idx["TOTAL"]] if "TOTAL" in old_idx else 0.0)
            continue
        got = derive(k, old_idx) or {}
        like = next((i for i, ok in enumerate(ch.columns) if _kind(ok) == _kind(k)), 0)
        for f in values:
            new[f].append(round(float(got[f]), 4) if f in got else values[f][like])
        d.flagged.add(k)
    if "TOTAL" in keys and "TOTAL" in old_idx:
        total_of = getattr(pstep, "total_of", "all")
        skip = list(getattr(pstep, "total_skip", []))
        before = sum(values["spec"][i] for i, k in enumerate(ch.columns) if _in_total(k, total_of, skip))
        after = sum(new["spec"][i] for i, k in enumerate(keys) if _in_total(k, total_of, skip))
        if abs(after - before) > 1e-9:
            t = keys.index("TOTAL")
            new["spec"][t] = round(values["spec"][old_idx["TOTAL"]] + after - before, 4)
            d.flagged.add("TOTAL")
    writes: dict[tuple[str, ...], Any] = {}
    paths = _list_paths(rec, ch)
    for f, path in paths.items():
        if path is not None and f in new and new[f] != values[f]:
            writes[path] = new[f]
    if new_exclude != ch.exclude:
        writes[("steps", ch.pitch, "exclude_inner")] = new_exclude
    tp = _types_path(rec, ch)
    if tp is not None and new_types is not None and new_types != ch.types:
        writes[tp] = new_types

    def new_gap(g: int) -> int:  # the gap after clip g: after the last clip left of it that stays
        return max(
            (k for k in (fwd.get(i) for i in range(1, min(g, ch.clips) + 1)) if k is not None), default=0
        )

    if ch.markings is not None and new_types is not None:  # clips + markings in one order list
        marks = [MarkRow(new_gap(m.gap), m.type) for m in ch.markings.marks]
        order = _order(new_types, marks)
        if order != _order(ch.markings.clip_types, ch.markings.marks):
            writes[_order_path(rec, ch.markings)] = order
    for m in ch.marks:
        if m.kind == "gap" and m.gap is not None and new_gap(m.gap) != m.gap:
            writes[("steps", m.id, "gap")] = new_gap(m.gap)
    for s in rec.pipeline:
        if (
            s.step == "count_check"
            and s.params.get("source") == ch.chain
            and s.params.get("expect") == ch.clips
        ):
            writes[("steps", s.id, "expect")] = new_clips
    for row in ch.checks:
        if row.positions is None or row.after == "uncertain":
            continue
        old_pos = sorted(resolve_positions(row.positions, ch.clips))
        moved = sorted({k for k in (fwd.get(i + 1) for i in old_pos) if k is not None})
        if moved != sorted(p for p in row.positions if p > 0) or any(p < 0 for p in row.positions):
            writes[("steps", row.id, "select", "positions")] = moved
    return writes


def _tidy(value: Any, now: Any = None) -> Any:
    """Whole numbers as integers in the file (``87``, not ``87.0``), like the hand-written lists, unless the
    list being replaced (``now``) writes them as ``3.0``: its style is kept."""
    if isinstance(value, list):
        if isinstance(now, list) and any(isinstance(x, float) and x.is_integer() for x in now):
            return [float(x) if isinstance(x, int) and not isinstance(x, bool) else x for x in value]
        return [_tidy(x) for x in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _current(rec: Recipe, path: tuple[str, ...]) -> Any:
    """The value at ``path`` (``spec``, name / ``steps``, id, key …) of a resolved recipe, None = not set."""
    if path[0] == "spec":
        return rec.spec.get(path[1])
    if path[0] == "steps":
        cur: Any = next((s.params for s in rec.pipeline if s.id == path[1]), None)
        for k in path[2:]:
            cur = cur.get(k) if isinstance(cur, dict) else None
        return cur
    return None


_EMPTY_IS_DEFAULT = {"exclude_inner"}  # step keys whose [] is the default: written as no key


def _write(
    d: Draft,
    per_variant: dict[str | None, dict[tuple[str, ...], Any]],
    scope_of_write: list[str | None] | None = None,
) -> None:
    """Write each variant's values: where the value is shared only by variants in the scope it is written
    once for all of them, otherwise into that variant's own patch. ``scope_of_write``: another scope (every
    variant, for a value that belongs to a model slot shared by all of them)."""
    scope = {_names_of(v) for v in (d.scope if scope_of_write is None else scope_of_write)}
    for v, writes in per_variant.items():
        for path, value in writes.items():
            value = _tidy(value, _current(d.pf.resolve(v), path))
            only = v is not None and not set(pe.where_written(d.pf, v, path)) <= scope
            if value == [] and path[-1] in _EMPTY_IS_DEFAULT:  # nothing left out: remove the key
                text = pe.edit_text(d.pf, d.text, v, {path: None}, variant_only=only)
                if not _current(pf_parse(d.original, text).resolve(v), path):  # no other value shows through
                    d.text, d.pf = text, pf_parse(d.original, text)
                    continue
            d.text = pe.edit_text(d.pf, d.text, v, {path: value}, variant_only=only)
            d.pf = pf_parse(d.original, d.text)


def _per_variant(d: Draft, plan: Callable[[str | None, Chain], dict[tuple[str, ...], Any]]) -> None:
    out: dict[str | None, dict[tuple[str, ...], Any]] = {}
    for v in d.scope:
        ch = describe(d.pf.resolve(v), d.names)
        if ch is None:
            raise ChainError(f"{v}: no clip chain")
        out[v] = plan(v, ch)
    _write(d, out)


def _clip_no(op: dict[str, Any], key: str, lo: int, hi: int) -> int:
    k = op.get(key)
    if not isinstance(k, int) or isinstance(k, bool) or not lo <= k <= hi:
        raise ChainError(f"'{key}' must be a number from {lo} to {hi}")
    return k


def _end(lbl_clip: int, n: int, left: bool) -> str:
    """Label of the chain point left / right of a gap: L / R at the ends, else the clip."""
    if left:
        return "L" if lbl_clip == 0 else f"C{lbl_clip}"
    return "R" if lbl_clip > n else f"C{lbl_clip}"


def _halves(op: dict[str, Any]) -> list[float] | None:
    v = op.get("nominal")
    if v is None:
        return None
    if not isinstance(v, list) or len(v) != 2:
        raise ChainError("nominal: two values (the two new pitches)")
    return [_mm(x) for x in v]


def _mm(x: Any) -> float:
    try:
        f = float(x)
    except (TypeError, ValueError):
        raise ChainError(f"'{x}' is not a number") from None
    if not 0 <= f <= pe.MAX_VALUE:
        raise ChainError("values must be from 0 to 100000 mm")
    return f


def op_add_clip(d: Draft, op: dict[str, Any]) -> None:
    """Add a clip after clip ``after`` (0 = before the first): the segment it falls in is split in two."""
    halves = _halves(op)

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        n = ch.clips
        j = _clip_no(op, "after", 0, n)
        fwd: dict[int, int | None] = {k: (k if k <= j else k + 1) for k in range(1, n + 1)}
        excl = []
        for i in ch.exclude:  # inner segment i = C(i+1) -> C(i+2)
            if i == j - 1:
                excl += [i, i + 1]  # a left-out segment split in two: both halves stay out
            else:
                excl.append(i if i < j - 1 else i + 1)
        old_seg = col_key((_end(j, n, True), _end(j + 1, n, False)))
        left = col_key((_end(j, n + 1, True), f"C{j + 1}"))
        right = col_key((f"C{j + 1}", _end(j + 2, n + 1, False)))

        def derive(k: str, old: dict[str, int]) -> dict[str, float] | None:
            vals = _list_values(d.pf.resolve(v), ch)
            if k in (left, right):
                half = halves[0 if k == left else 1] if halves else None
                if old_seg in old:
                    o = old[old_seg]
                    out = {f: vals[f][o] for f in vals}
                    out["spec"] = half if half is not None else round(vals["spec"][o] / 2, 2)
                    return out
                return {"spec": half if half is not None else 0.0}
            m = _CLIP.match(k)
            if m and m.group("pre"):  # a per-clip table: copy the neighbour clip's values
                nb = f"{m.group('pre')}C{j if j >= 1 else 1}"
                if nb in old:
                    return {f: vals[f][old[nb]] for f in vals}
            return None

        types = None
        cur = _clip_types(ch)
        if cur is not None:
            t = op.get("type", cur[j - 1] if j >= 1 else cur[0] if cur else None)
            if op.get("type") is not None:
                t = _class_key(ch, t, d.names)
            types = [*cur[:j], t, *cur[j:]]
        return _remap(d, v, n + 1, fwd, sorted(set(excl)), derive, types)

    _per_variant(d, plan)


def op_remove_clip(d: Draft, op: dict[str, Any]) -> None:
    """Remove clip ``clip``: its two segments become one (nominal = the sum, tolerances = the larger)."""

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        n = ch.clips
        if n < 2:
            raise ChainError("the last clip cannot be removed")
        k = _clip_no(op, "clip", 1, n)
        fwd: dict[int, int | None] = {i: (i if i < k else None if i == k else i - 1) for i in range(1, n + 1)}
        excl = []
        for i in ch.exclude:
            a, b = i + 1, i + 2  # clips of inner segment i
            if k in (a, b):
                continue
            na, nb = fwd[a], fwd[b]
            if na is not None and nb is not None:
                excl.append(na - 1)
        if 1 < k < n and (k - 2) in ch.exclude and (k - 1) in ch.exclude:
            excl.append(k - 2)  # both halves were left out: the joined segment stays out
        segs = [col_key((_end(k - 1, n, True), f"C{k}")), col_key((f"C{k}", _end(k + 1, n, False)))]

        def derive(key: str, old: dict[str, int]) -> dict[str, float] | None:
            vals = _list_values(d.pf.resolve(v), ch)
            idx = [old[s] for s in segs if s in old]
            if not idx or _kind(key) not in ("end", "inner"):
                return None
            out = {f: max(vals[f][i] for i in idx) for f in vals}
            out["spec"] = round(sum(vals["spec"][i] for i in idx), 4)
            return out

        cur = _clip_types(ch)
        types = None if cur is None else [t for i, t in enumerate(cur) if i != k - 1]
        return _remap(d, v, n - 1, fwd, sorted(set(excl)), derive, types)

    _per_variant(d, plan)


def op_exclude(d: Draft, op: dict[str, Any]) -> None:
    """Leave clip->clip segment ``segment`` (1 = C1-C2) out of the pitch table, or measure it again."""
    on = bool(op.get("on", True))
    value = _mm(op["nominal"]) if op.get("nominal") is not None else None

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        i = _clip_no(op, "segment", 1, max(1, ch.clips - 1)) - 1
        if ch.clips < 2:
            raise ChainError("one clip has no clip-to-clip segment")
        excl = sorted(set(ch.exclude) | {i}) if on else sorted(set(ch.exclude) - {i})
        fwd: dict[int, int | None] = {k: k for k in range(1, ch.clips + 1)}

        saved = describe(d.original.resolve(v), d.names)  # measured again: the value the file had, if any

        def derive(key: str, old: dict[str, int]) -> dict[str, float] | None:
            if value is not None:
                return {"spec": value}
            if saved is not None and saved.clips == ch.clips and key in saved.columns:
                vals = _list_values(d.original.resolve(v), saved)
                return {f: vals[f][saved.columns.index(key)] for f in vals}
            return {"spec": 0.0}

        return _remap(d, v, ch.clips, fwd, excl, derive, None)

    _per_variant(d, plan)
    _unflag_saved(d)


def _unflag_saved(d: Draft) -> None:
    """Columns back at exactly the value the file has (e.g. a segment measured again) need no check."""
    for v in d.scope:
        now, saved = describe(d.pf.resolve(v), d.names), describe(d.original.resolve(v), d.names)
        if now is None or saved is None or now.clips != saved.clips:
            continue
        for k in list(d.flagged):
            if (
                k in now.columns
                and k in saved.columns
                and abs(now.nominal[now.columns.index(k)] - saved.nominal[saved.columns.index(k)]) < 1e-9
            ):
                d.flagged.discard(k)


def op_nominal(d: Draft, op: dict[str, Any]) -> None:
    """Set one column's nominal value (column = ``C1-C2``, ``L-C1``, ``TOTAL`` …)."""
    value = _mm(op.get("value"))

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        rec = d.pf.resolve(v)
        col = str(op.get("column"))
        if col not in ch.columns:
            raise ChainError(f"no column '{col}' (columns: {', '.join(ch.columns)})")
        vals = _list_values(rec, ch)["spec"]
        vals[ch.columns.index(col)] = value
        path = _list_paths(rec, ch)["spec"]
        assert path is not None
        d.flagged.discard(col)
        return {path: vals}

    _per_variant(d, plan)


def _class_key(ch: Chain, t: Any, names: dict[int, str] | None) -> Any:
    if ch.type_by == "id":
        if isinstance(t, str) and names:
            hit = next((i for i, n in names.items() if n == t), None)
            if hit is None:
                raise ChainError(f"the detector has no class '{t}'")
            return hit
        if not isinstance(t, int) or isinstance(t, bool):
            raise ChainError(f"clip type '{t}': a class id of the detector")
        if names is not None and t not in names:
            raise ChainError(f"the detector has no class id {t}")
        return t
    if isinstance(t, int) and not isinstance(t, bool) and names and t in names:
        return names[t]
    if not isinstance(t, str) or (names and t not in names.values()):
        raise ChainError(f"the detector has no class '{t}'")
    return t


def op_set_type(d: Draft, op: dict[str, Any]) -> None:
    """Change the expected type of clip ``clip``. A class the chain filter does not keep is added to it (and
    to the filter that lists everything else as a wrong clip, if there is one)."""

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        cur = _clip_types(ch)
        if cur is None:
            raise ChainError("this part checks no clip types (no class_sequence_check)")
        k = _clip_no(op, "clip", 1, ch.clips)
        t = _class_key(ch, op.get("type"), d.names)
        types = list(cur)
        types[k - 1] = t
        rec = d.pf.resolve(v)
        writes: dict[tuple[str, ...], Any] = {}
        if types != cur:
            if ch.markings is not None:  # the clip entries of the clips + markings order list
                writes[_order_path(rec, ch.markings)] = _order(types, ch.markings.marks)
            else:
                tp = _types_path(rec, ch)
                assert tp is not None
                writes[tp] = types
        if ch.keep is not None:
            keep = [k for k in ch.keep if _known(k, d.names)]  # a class the model does not have: out
            if not _matches(t, keep, d.names):
                keep.append(_entry(t, ch.keep, d.names))
            writes.update(_keep_writes(rec, ch, keep, d.names))
        return writes

    _per_variant(d, plan)


def _known(k: Any, names: dict[int, str] | None) -> bool:
    """The detector has class ``k`` (an id or a name); True while the model is not available (cannot tell)."""
    return names is None or (k in names if isinstance(k, int) else k in names.values())


def _entry(t: Any, like: list[Any], names: dict[int, str] | None) -> Any:
    """Class ``t`` as the list ``like`` writes its classes: by name or by id."""
    if isinstance(t, int) and any(isinstance(x, str) for x in like):  # the filter lists names
        if names is None or t not in names:
            raise ChainError("the detector model is not available: cannot tell the new type's name")
        return names[t]
    return t


def _keep_writes(
    rec: Recipe, ch: Chain, keep: list[Any], names: dict[int, str] | None
) -> dict[tuple[str, ...], Any]:
    """The chain's filter keeps ``keep``; the filters that go with it follow: "anything else is a wrong clip"
    (drops the same classes) and the source of the clips + markings order (keeps them and the markings)."""
    old = ch.keep or []
    if keep == old:
        return {}
    writes: dict[tuple[str, ...], Any] = {("steps", ch.chain, "keep_classes"): keep}
    for s in rec.pipeline:
        if s.step != "filter_sort" or s.id == ch.chain or s.params.get("source") != ch.raw:
            continue
        drop = s.params.get("drop_classes")
        if drop and set(map(str, drop)) == set(map(str, old)):
            writes[("steps", s.id, "drop_classes")] = list(keep)
        elif ch.markings is not None and s.id == ch.markings.source:
            own = s.params.get("keep_classes") or []
            marks = [k for k in own if not any(_same_class(k, x, names) or k == x for x in old)]
            writes[("steps", s.id, "keep_classes")] = [*(_entry(k, own, names) for k in keep), *marks]
    return writes


def _wrong_filter(rec: Recipe, ch: Chain) -> bool:
    """The part has an "anything else is a wrong clip" filter (drops exactly what the chain keeps)."""
    old = set(map(str, ch.keep or []))
    return any(
        s.step == "filter_sort" and s.id != ch.chain and s.params.get("source") == ch.raw
        and s.params.get("drop_classes") and set(map(str, s.params["drop_classes"])) == old
        for s in rec.pipeline
    )  # fmt: skip


def stale_classes(rec: Recipe, ch: Chain, names: dict[int, str] | None) -> list[Any]:
    """Classes the part asks for that the detector does not have (e.g. a copy of a part with other clips):
    expected types, the filters on the detections, the clip types a check is limited to."""
    if names is None:
        return []
    out: list[Any] = [*(_clip_types(ch) or []), *(ch.keep or [])]
    for s in rec.pipeline:
        if s.step == "filter_sort" and s.params.get("source") == ch.raw and s.enabled:
            out += [*(s.params.get("keep_classes") or []), *(s.params.get("drop_classes") or [])]
    for c in ch.checks:
        if c.enabled:
            out += c.class_filter or []
    return [k for k in dict.fromkeys(out) if not _known(k, names)]


def op_set_class(d: Draft, op: dict[str, Any]) -> None:
    """What the detector finds as this part's clips. ``type`` = every clip is of this class (expected types,
    the chain's filter, "anything else is a wrong clip", checks limited to a type the model does not have).
    Without ``type``: only take out the classes the model does not have; the expected types stay."""
    if d.names is None:
        raise ChainError("the detector model is not available: its classes are not known")
    names = d.names
    given = op.get("type")

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        rec = d.pf.resolve(v)
        writes: dict[tuple[str, ...], Any] = {}
        cur = _clip_types(ch)
        if given is not None:
            by_id = isinstance(given, int) and not isinstance(given, bool)
            if not _known(given, names) or not (by_id or isinstance(given, str)):
                raise ChainError(f"the detector has no class '{given}'")
            if cur is None and ch.keep is None:
                raise ChainError("this part takes every detection as a clip: there is no class to choose")
            if cur is not None:
                cur = [_class_key(ch, given, names)] * ch.clips
                if ch.markings is not None:
                    writes[_order_path(rec, ch.markings)] = _order(cur, ch.markings.marks)
                else:
                    tp = _types_path(rec, ch)
                    assert tp is not None
                    writes[tp] = cur
            keep = [_entry(_id_of(given, names), ch.keep or [], names)]
            others = [
                k
                for k in ch.keep or []
                if _known(k, names) and not _matches(_id_of(given, names), [k], names)
            ]
            if cur is not None and not _wrong_filter(rec, ch):
                keep += others  # the type check tells them apart: a clip of another type stays a wrong type
        else:
            if any(not _known(t, names) for t in cur or []):
                raise ChainError("the expected clip types are not in the model: choose the clips' class")
            keep = [k for k in ch.keep or [] if _known(k, names)]
            for t in dict.fromkeys(cur or []):
                if not _matches(t, keep, names):
                    keep.append(_entry(t, ch.keep or [], names))
            if ch.keep and not keep:
                raise ChainError("none of the part's clip classes are in the model: choose the clips' class")
        if ch.keep is not None:
            writes.update(_keep_writes(rec, ch, keep, names))
        for s in rec.pipeline:  # other filters on the same detections (e.g. HOLE = a wrong clip)
            if s.step != "filter_sort" or s.params.get("source") != ch.raw:
                continue
            for f in ("keep_classes", "drop_classes"):
                have = s.params.get(f)
                if have and ("steps", s.id, f) not in writes and any(not _known(k, names) for k in have):
                    writes[("steps", s.id, f)] = left = [k for k in have if _known(k, names)]
                    if f == "keep_classes" and not left:
                        writes.update(_nothing_kept(d, rec, s.id))
        for c in ch.checks:
            flt = c.class_filter
            if flt and any(not _known(k, names) for k in flt):
                left = [k for k in flt if _known(k, names)]
                writes[("steps", c.id, "select", "classes")] = left or list(keep)
        return writes

    _per_variant(d, plan)


def _nothing_kept(d: Draft, rec: Recipe, sid: str) -> dict[tuple[str, ...], Any]:
    """Filter ``sid`` keeps no class any more. A rule that calls the part NG because the filter found nothing
    (``empty(holes)``) would fire on every part: the filter is switched off, and the rule with it (told:
    ``Draft.switched_off``)."""
    needs = re.compile(rf"\b(empty|missing)\(\s*{re.escape(sid)}\s*\)")
    for r in rec.verdict:
        if any(not r.when[: m.start()].rstrip().endswith("not") for m in needs.finditer(r.when)):
            if needs.fullmatch(r.when.strip()) is None:
                raise ChainError(
                    f"verdict rule '{r.when}' uses '{sid}' with other steps: edit it in the file"
                )
            uses = re.compile(rf"\(\s*{re.escape(sid)}\s*\)")
            d.switched_off[sid] = list(dict.fromkeys(x.reason for x in rec.verdict if uses.search(x.when)))
            return {("steps", sid, "enabled"): False}
    return {}


def op_drop_class(d: Draft, op: dict[str, Any]) -> None:
    """The part does not look for class ``type`` any more (e.g. HOLE with a model that does not know it): its
    clips are removed (the pitches around them become one, see :func:`op_remove_clip`), then the class leaves
    the filters and the checks limited to it. While the detector still finds it, that is left out."""
    t = op.get("type")
    if not isinstance(t, (str, int)) or isinstance(t, bool):
        raise ChainError("type: a class of the part")
    known = d.names is not None and _known(t, d.names)

    def same(k: Any) -> bool:
        return _same_class(k, t, d.names)

    def at(v: str | None) -> list[int]:
        ch = describe(d.pf.resolve(v), d.names)
        if ch is None:
            raise ChainError(f"{v}: no clip chain")
        marks = [*(ch.markings.classes if ch.markings else []), *(k for m in ch.marks for k in m.classes)]
        if any(same(k) for k in marks):
            raise ChainError(f"'{t}' is a marking of this part: remove the marking")
        return [i for i, x in enumerate(_clip_types(ch) or [], 1) if same(x)]

    clips = at(d.variant)
    if any(at(v) != clips for v in d.scope):
        raise ChainError(f"the variants have '{t}' at different clips: change only this variant")
    if clips:
        ch = describe(d.pf.resolve(d.variant), d.names)
        assert ch is not None
        left = [i for i in range(1, ch.clips + 1) if i not in clips]
        flagged = set(d.flagged)
        for k in reversed(clips):
            op_remove_clip(d, {"clip": k})
        # to check: the joined pitches under their final numbers (each removal above renumbers the clips)
        at_all = [0, *left, ch.clips + 1]
        joined = {
            col_key((_end(i, len(left), True), _end(i + 1, len(left), False)))
            for i, (a, b) in enumerate(itertools.pairwise(at_all))
            if b - a > 1
        } | ({"TOTAL"} & d.flagged)
        now = describe(d.pf.resolve(d.variant), d.names)
        number = {f"C{k}": f"C{i}" for i, k in enumerate(left, 1)} | {"L": "L", "R": "R"}
        for k in flagged:  # flagged before: under its new number (one that is gone is in a joined pitch)
            clips_in = _CLIP_IN.findall(k)  # C4-C5, height@C5
            if all(c in number for c in clips_in):
                joined.add(_CLIP_IN.sub(lambda m: number[m.group()], k))
        d.flagged = joined & set(now.columns if now else [])

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        rec = d.pf.resolve(v)
        writes: dict[tuple[str, ...], Any] = {}
        if ch.keep is not None and any(same(k) for k in ch.keep):
            keep = [k for k in ch.keep if not same(k)]
            if not keep:
                raise ChainError(f"'{t}' is the only class of the clips")
            writes.update(_keep_writes(rec, ch, keep, d.names))
            if known and _wrong_filter(rec, ch):  # anything else the detector finds is a wrong clip here
                raise ChainError(f"the model still finds '{t}': switch the class off in the model instead")
        for s in rec.pipeline:
            if s.step != "filter_sort" or s.params.get("source") != ch.raw or s.id == ch.chain:
                continue
            have = s.params.get("keep_classes") or []
            if any(same(k) for k in have) and ("steps", s.id, "keep_classes") not in writes:
                left = [k for k in have if not same(k)]
                writes[("steps", s.id, "keep_classes")] = left
                if not left:
                    writes.update(_nothing_kept(d, rec, s.id))
        for s in rec.pipeline:  # left out on purpose: as long as the detector finds it, it stays left out
            if s.step == "filter_sort" and s.params.get("source") == ch.raw and not known:
                have = s.params.get("drop_classes") or []
                if any(same(k) for k in have) and ("steps", s.id, "drop_classes") not in writes:
                    writes[("steps", s.id, "drop_classes")] = [k for k in have if not same(k)]
        for c in ch.checks:
            flt = c.class_filter or []
            if any(same(k) for k in flt):
                left = [k for k in flt if not same(k)]
                if not left:
                    raise ChainError(f"the check '{c.id}' looks only at '{t}': remove it first")
                writes[("steps", c.id, "select", "classes")] = left
        if not writes and not clips:
            raise ChainError(f"the part does not use '{t}'")
        if known and ch.keep is None:  # every detection is a clip, and the detector still finds this class
            own = next(s for s in rec.pipeline if s.id == ch.chain)
            if own.step != "filter_sort":
                raise ChainError(f"the model still finds '{t}': switch the class off in the model instead")
            have = own.params.get("drop_classes") or []
            if not any(same(k) for k in have):
                writes[("steps", ch.chain, "drop_classes")] = [
                    *have,
                    _entry(t, _clip_types(ch) or [t], d.names),
                ]
        return writes

    _per_variant(d, plan)


def _id_of(t: Any, names: dict[int, str]) -> int:
    return t if isinstance(t, int) else next(i for i, n in names.items() if n == t)


def op_teach(d: Draft, op: dict[str, Any]) -> None:
    """Take what a good part measured: clip count, types and nominal values per column (``nominal`` = {column:
    value}). Columns that already exist keep their tolerances; new ones copy a column of the same kind."""
    nominal = {str(k): _mm(x) for k, x in (op.get("nominal") or {}).items()}

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        n2 = op.get("clips", ch.clips)
        if not isinstance(n2, int) or not 1 <= n2 <= 200:
            raise ChainError("clips: 1 to 200")
        types = None
        cur = _clip_types(ch)
        if cur is not None:
            tt = op.get("types")
            types = [_class_key(ch, t, d.names) for t in tt] if tt is not None else None
            if types is not None and len(types) != n2:
                raise ChainError(f"types: {n2} values")
            if types is None:
                types = (cur + [cur[-1]] * n2)[:n2] if cur else None
        fwd: dict[int, int | None] = {k: (k if k <= n2 else None) for k in range(1, ch.clips + 1)}
        excl = [i for i in ch.exclude if i < n2 - 1]

        def derive(key: str, old: dict[str, int]) -> dict[str, float] | None:
            return {"spec": nominal[key]} if key in nominal else None

        writes = _remap(d, v, n2, fwd, excl, derive, types)
        rec = d.pf.resolve(v)
        path = _list_paths(rec, ch)["spec"]
        assert path is not None
        pstep: Any = next(s for s in compile_recipe(rec).steps if s.cfg.id == ch.pitch).params
        keys = [col_key(s) for s in chain_segments(pstep, n2, excl) or []]
        spec = list(writes.get(path, _list_values(rec, ch)["spec"]))
        for i, k in enumerate(keys):
            if k in nominal and i < len(spec):
                spec[i] = nominal[k]
                d.flagged.discard(k)
        if spec != _list_values(rec, ch)["spec"]:
            writes[path] = spec
        return writes

    _per_variant(d, plan)


# ------------------------------------------------------------------------------------------------
# Checks per clip
# ------------------------------------------------------------------------------------------------
def _row(d: Draft, v: str | None, cid: str) -> tuple[Chain, CheckRow]:
    ch = describe(d.pf.resolve(v), d.names)
    if ch is None:
        raise ChainError("no clip chain")
    row = next((r for r in ch.checks if r.id == cid), None)
    if row is None:
        raise ChainError(f"'{cid}' is not a check on the clips")
    return ch, row


def op_positions(d: Draft, op: dict[str, Any]) -> None:
    """Which clips a check looks at: ``clips`` = clip numbers, None = every clip."""
    cid = str(op.get("check"))
    clips = op.get("clips")

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        _, row = _row(d, v, cid)
        if row.after == "uncertain":
            raise ChainError(
                f"'{cid}' is a second opinion: it looks at the clips '{row.parent}' was unsure about"
            )
        writes: dict[tuple[str, ...], Any] = {}
        if clips is not None:
            if not isinstance(clips, list) or any(
                not isinstance(k, int) or not 1 <= k <= ch.clips for k in clips
            ):
                raise ChainError(f"clips: clip numbers from 1 to {ch.clips}")
            want = sorted(set(clips))
        else:
            want = None
        path = ("steps", cid, "select", "positions")
        if want is not None and want == list(range(1, ch.clips + 1)):
            want = None  # every clip: also the ones added later
        scope = {_names_of(x) for x in d.scope}
        if want is None and v is not None and not set(pe.where_written(d.pf, v, path)) <= scope:
            want = list(range(1, ch.clips + 1))  # a variant's own patch cannot remove a shared value
        cur = (
            None
            if row.positions is None
            else [p + 1 for p in sorted(resolve_positions(row.positions, ch.clips))]
        )
        if want != cur or (want is not None and any(p < 0 for p in row.positions or [])):
            writes[path] = want
        if row.which != "all":
            writes[("steps", cid, "select", "which")] = "all"
        return writes

    _per_variant(d, plan)


def op_add_check(d: Draft, op: dict[str, Any]) -> None:
    """Add a check (crop + classifier) on the clips, for every variant of the file. ``after`` = {check,
    outcome: ok | ng} makes it compound: it only sees the clips that check found OK / NG."""
    sid = str(op.get("id") or "")
    if not STEP_ID.match(sid):
        raise ChainError("id: lower-case letters, digits and _ (start with a letter)")
    reason = str(op.get("reason") or "")
    if not REASON.match(reason):
        raise ChainError("reason: a code from the NG reason list")
    model = str(op.get("model") or "")
    if not STEP_ID.match(model):
        raise ChainError("model: lower-case letters, digits and _ (start with a letter)")
    classes = op.get("classes") or {}
    if not isinstance(classes, dict) or not classes or any(x not in ("OK", "NG") for x in classes.values()):
        raise ChainError("classes: each class of the classifier -> OK or NG")
    below = str(op.get("below") or "NG")
    if below not in ("NG", "OK", "recheck"):
        raise ChainError("below: NG, OK or recheck")
    size = op.get("crop_size", 128)
    if not isinstance(size, int) or not 8 <= size <= 2048:
        raise ChainError("crop_size: 8 to 2048 px")
    conf = float(op.get("min_confidence", 0.0))
    if not 0 <= conf <= 1:
        raise ChainError("min_confidence: 0 to 1")
    rec = d.pf.resolve(d.variant)
    ch = describe(rec, d.names)
    if ch is None:
        raise ChainError("no clip chain")
    if any(s.id == sid for s in rec.pipeline):
        raise ChainError(f"a step '{sid}' exists already")
    if any("verdict" in (p or {}) for p in (d.pf.raw.get("variants") or {}).values()):
        raise ChainError("a variant has its own verdict list: add the check in the file")
    after = op.get("after")
    source, parent = ch.chain, None
    if after:
        parent = str(after.get("check"))
        outcome = str(after.get("outcome", "ok")).lower()
        if outcome not in ("ok", "ng"):
            raise ChainError("after.outcome: ok or ng")
        prow = next((r for r in ch.checks if r.id == parent), None)
        if prow is None or prow.after == "uncertain":
            raise ChainError(f"'{parent}' is not a check on the clips")
        source = f"{parent}.{outcome}"
    if model in rec.models:
        if rec.models[model].task != "classify":
            raise ChainError(f"model '{model}' is a {rec.models[model].task} model, not a classifier")
    else:
        d.text = pe.add_model_slot(
            d.text, model, {"alias": f"{d.pf.file_id}/{model}@current", "task": "classify"}
        )
        d.added_models.add(model)
    step: dict[str, Any] = {"id": sid, "step": "crop_classify", "source": source}
    clips = op.get("clips")
    if clips is not None:
        if not isinstance(clips, list) or any(
            not isinstance(k, int) or not 1 <= k <= ch.clips for k in clips
        ):
            raise ChainError(f"clips: clip numbers from 1 to {ch.clips}")
        if sorted(set(clips)) != list(range(1, ch.clips + 1)):
            step["select"] = {"positions": sorted(set(clips))}
    if model_problem(d, model, classes):  # no usable model yet: saved switched off (else every part NG)
        step["enabled"] = False
    step.update(crop={"mode": "fixed", "size": size}, model=model, classes=dict(classes))
    if conf > 0:
        step.update(min_confidence=conf, below_confidence=below)
    if op.get("note"):
        step["note"] = " ".join(str(op["note"]).split())[:500]
    anchor = _anchor_step(rec, ch, parent)
    d.text = pe.insert_step(d.text, anchor, step)
    d.text = pe.insert_rule(d.text, _rule_index(rec, ch, parent), {"when": f"ng({sid})", "reason": reason})
    if conf > 0 and below == "recheck":
        d.text = pe.insert_rule(
            d.text,
            _rule_index(rec, ch, parent) + 1,
            {"when": f"recheck({sid})", "reason": reason, "status": "RECHECK"},
        )
    d.touched.add(sid)
    d.pf = pf_parse(d.original, d.text)


def _anchor_step(rec: Recipe, ch: Chain, parent: str | None) -> str:
    """Insert a check after its parent's last stage, else after the last check on the chain, else after the
    chain step."""
    ids = [s.id for s in rec.pipeline]
    if parent is not None:
        stages = [
            r.id for r in ch.checks if r.id == parent or (r.parent == parent and r.after == "uncertain")
        ]
        return max(stages, key=ids.index)
    if ch.checks:
        return max((r.id for r in ch.checks), key=ids.index)
    return ch.chain


def _rule_index(rec: Recipe, ch: Chain, parent: str | None) -> int:
    """New rule: after the parent's rules (compound), else after the last rule of a check on the chain, else
    before the pitch rule, else last."""
    ids = [parent] if parent is not None else [r.id for r in ch.checks]
    hits = [i for i, r in enumerate(rec.verdict)
            if any(re.search(_RULE_TERM.format(re.escape(x)), r.when) for x in ids)]  # fmt: skip
    if hits:
        return max(hits) + 1
    pitch = re.compile(rf"\bfail\(\s*{re.escape(ch.check)}\s*\)")
    return next((i for i, r in enumerate(rec.verdict) if pitch.search(r.when)), len(rec.verdict))


def op_enable_check(d: Draft, op: dict[str, Any]) -> None:
    """Switch a check on or off (``enabled: false`` in the file; on = the key removed, the default)."""
    cid = str(op.get("check"))
    on = bool(op.get("on", True))
    if on:
        for v in d.scope:
            _, row = _row(d, v, cid)
            problem = model_problem(d, row.model, row.classes)
            if problem:
                raise ChainError(problem)

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        _, row = _row(d, v, cid)
        return {} if row.enabled == on else {("steps", cid, "enabled"): None if on else False}

    _per_variant(d, plan)
    for v in d.scope:  # a value that shows through from elsewhere: write it explicitly
        _, row = _row(d, v, cid)
        if row.enabled != on:
            _write(d, {v: {("steps", cid, "enabled"): on}})


def model_problem(d: Draft, slot: str, classes: dict[str, Any]) -> str | None:
    """Why a check on ``slot`` with this class mapping cannot run yet (None = it can, or not known here)."""
    if d.models is None:
        return None
    names = d.models.get(slot)
    if names is None:
        return f"no model is linked to '{slot}' on this PC yet: link one first (the check's panel, モデル)"
    unmapped = [c for c in names if c not in classes]
    if unmapped:
        return f"the classes {', '.join(unmapped)} of the model '{slot}' have no OK / NG yet"
    return None


def op_set_classes(d: Draft, op: dict[str, Any]) -> None:
    """The class mapping of a check: each class of its model -> OK or NG (an unmapped class counts as NG).
    Written for every variant of the file that has the check: the model slot is shared by all of them."""
    cid = str(op.get("check"))
    classes = op.get("classes")
    if (
        not isinstance(classes, dict)
        or not classes
        or any(not isinstance(k, str) or not k.strip() or v not in ("OK", "NG") for k, v in classes.items())
    ):
        raise ChainError("classes: each class of the classifier -> OK or NG")
    want = {str(k): str(v) for k, v in classes.items()}
    _row(d, d.variant, cid)  # a check on the clips of this variant
    every: list[str | None] = list(d.pf.variants) or [None]
    for v in every:
        rec = d.pf.resolve(v)
        step = next((s for s in rec.pipeline if s.id == cid), None)
        if step is not None and step.params.get("classes") != want:
            _write(d, {v: {("steps", cid, "classes"): want}}, every)
    d.touched.add(cid)  # other variants change too (verify: expected)


def op_remove_check(d: Draft, op: dict[str, Any]) -> None:
    """Remove a check and its verdict rules (refused while another check runs after it)."""
    cid = str(op.get("check"))
    rec = d.pf.resolve(d.variant)
    ch = describe(rec, d.names)
    if ch is None or not any(r.id == cid for r in ch.checks):
        raise ChainError(f"'{cid}' is not a check on the clips")
    users = [r.id for r in ch.checks if r.parent == cid]
    if users:
        raise ChainError(f"'{', '.join(users)}' run(s) after '{cid}': remove those first")
    pat = re.compile(rf"\b{re.escape(cid)}\b")
    for i in reversed(range(len(rec.verdict))):
        r = rec.verdict[i]
        if pat.search(r.when):
            if re.fullmatch(rf"\s*(not\s+)?(ng|recheck)\(\s*{re.escape(cid)}\s*\)\s*", r.when) is None:
                raise ChainError(
                    f"verdict rule '{r.when}' uses '{cid}' with other steps: edit it in the file"
                )
            d.text = pe.remove_rule(d.text, i)
    d.text = pe.remove_step(d.text, cid)
    d.touched.add(cid)
    d.pf = pf_parse(d.original, d.text)


# ------------------------------------------------------------------------------------------------
# Clip heights (a per-clip table of the pitch table, WORKFLOW_DESIGN.md §3.7)
# ------------------------------------------------------------------------------------------------
HEIGHT_DEFAULTS: dict[str, Any] = {"pad": 84, "conf": 0.25, "reference": "box_centre"}


def _height_values(op: dict[str, Any]) -> dict[str, Any]:
    """The height step settings given in ``op``, checked."""
    out: dict[str, Any] = {}
    if "pad" in op:
        if not isinstance(op["pad"], int) or isinstance(op["pad"], bool) or not 0 <= op["pad"] <= 1000:
            raise ChainError("pad: 0 to 1000 px")
        out["pad"] = op["pad"]
    if "reference" in op:
        if op["reference"] not in ("crop_centre", "box_centre", "keypoint"):
            raise ChainError("reference: crop_centre, box_centre or keypoint")
        out["reference"] = op["reference"]
    for k in ("keypoint", "ref_keypoint"):
        if k in op:
            if not isinstance(op[k], int) or isinstance(op[k], bool) or not 0 <= op[k] <= 50:
                raise ChainError(f"{k}: 0 to 50")
            out[k] = op[k]
    if "conf" in op:
        c = float(op["conf"])
        if not 0 <= c <= 1:
            raise ChainError("conf: 0 to 1")
        out["conf"] = round(c, 4)
    if "imgsz" in op:
        s = op["imgsz"]
        if s is not None and (not isinstance(s, int) or isinstance(s, bool) or not 32 <= s <= 4096):
            raise ChainError("imgsz: 32 to 4096 px, or empty = the model's own")
        out["imgsz"] = s
    if out.get("reference") == "keypoint" and out.get("ref_keypoint", 1) == out.get("keypoint", 0):
        raise ChainError("the keypoint measured from must be another keypoint than the one measured")
    return out


def op_height(d: Draft, op: dict[str, Any]) -> None:
    """Clip heights on / off, or their settings. On: a ``clip_keypoint_offset`` step on the chain (a pose
    model on a padded crop around each clip), one column per clip in the pitch table (nominal ``nominal``,
    tolerances ``tol``), left out of TOTAL. Off: the step, its columns and its model slot (if nothing else
    uses it) go. Always for every variant of the file (the pitch step is shared)."""
    on = bool(op.get("on", True))
    every: list[str | None] = list(d.pf.variants) or [None]
    chains = {v: describe(d.pf.resolve(v), d.names) for v in every}
    if any(c is None for c in chains.values()):
        raise ChainError("a variant has no clip chain")
    ch0 = chains[d.variant] if d.variant in chains else chains[every[0]]
    assert ch0 is not None
    settings = _height_values(op)
    d.scope = every  # the whole file changes (verify: every variant must still have its chain)
    if not on:
        if ch0.height is not None:
            _remove_height(d, every, chains)
        return
    if ch0.height is None:
        _add_height(d, every, chains, op, {**HEIGHT_DEFAULTS, **settings})
        return
    hid = ch0.height.id
    h = ch0.height
    kp, ref = settings.get("keypoint", h.keypoint), settings.get("ref_keypoint", h.ref_keypoint)
    if settings.get("reference", h.reference) == "keypoint" and kp == ref:
        raise ChainError("the keypoint measured from must be another keypoint than the one measured")
    for v in every:
        _write(d, {v: {("steps", hid, k): val for k, val in settings.items()}}, every)


def _add_height(
    d: Draft, every: list[str | None], chains: dict[str | None, Chain | None], op: dict[str, Any],
    settings: dict[str, Any],
) -> None:  # fmt: skip
    sid = str(op.get("id") or "height")
    slot = str(op.get("model") or "clip_height")
    if not STEP_ID.match(sid) or not STEP_ID.match(slot):
        raise ChainError("id / model: lower-case letters, digits and _ (start with a letter)")
    nominal = _mm(op.get("nominal", 0.0))
    tol = _mm(op.get("tol", 0.5))
    base = d.pf.resolve(every[0])
    if any(s.id == sid for s in base.pipeline):
        raise ChainError(f"a step '{sid}' exists already")
    if slot in base.models:
        if base.models[slot].task != "pose":
            task = base.models[slot].task
            raise ChainError(f"model '{slot}' is a {task} model, not a keypoint (pose) model")
    else:
        d.text = pe.add_model_slot(d.text, slot, {"alias": f"{d.pf.file_id}/{slot}@current", "task": "pose"})
        d.added_models.add(slot)
    ch = chains[every[0]]
    assert ch is not None
    ids = [s.get("id") for s in d.pf.raw.get("pipeline") or []]
    if ch.pitch not in ids:
        raise ChainError("the pitch step is not in the base pipeline: add the height in the file")
    anchor = ids[ids.index(ch.pitch) - 1]
    step: dict[str, Any] = {"id": sid, "step": "clip_keypoint_offset", "source": ch.chain, "model": slot}
    step.update(settings)
    step.update(axis="y", decimals=1)
    d.text = pe.insert_step(d.text, anchor, step)
    d.pf = pf_parse(d.original, d.text)
    # the columns: one per clip, after the chain / appended values, before TOTAL
    out: dict[str | None, dict[tuple[str, ...], Any]] = {}
    for v in every:
        cv = chains[v]
        assert cv is not None
        rec = d.pf.resolve(v)
        vals = _list_values(rec, cv)
        at = len(cv.columns) - (1 if "TOTAL" in cv.columns else 0)
        writes: dict[tuple[str, ...], Any] = {}
        for f, path in _list_paths(rec, cv).items():
            if path is not None and f in vals:
                add = [nominal if f == "spec" else tol] * cv.clips
                writes[path] = [*vals[f][:at], *add, *vals[f][at:]]
        out[v] = writes  # the nominal / tolerance were given: nothing derived to flag
    _write(d, out, every)
    pw: dict[tuple[str, ...], Any] = {("steps", ch.pitch, "append_tables"): [*_tables(d, ch.pitch), sid]}
    if "TOTAL" in ch.columns and ch.total_of == "all":
        pw[("steps", ch.pitch, "total_of")] = "no_tables"  # heights are not lengths: not in TOTAL
    _write(d, {v: pw for v in every}, every)
    d.touched.add(sid)


def _tables(d: Draft, pitch: str) -> list[str]:
    s = next(s for s in d.pf.resolve(d.pf.variants[0] if d.pf.variants else None).pipeline if s.id == pitch)
    return list(s.params.get("append_tables") or [])


def _remove_height(d: Draft, every: list[str | None], chains: dict[str | None, Chain | None]) -> None:
    ch = chains[every[0]]
    assert ch is not None and ch.height is not None
    hid, slot = ch.height.id, ch.height.model
    out: dict[str | None, dict[tuple[str, ...], Any]] = {}
    for v in every:
        cv = chains[v]
        assert cv is not None
        rec = d.pf.resolve(v)
        vals = _list_values(rec, cv)
        keep = [i for i, k in enumerate(cv.columns) if not k.startswith(f"{hid}@")]
        out[v] = {
            path: [vals[f][i] for i in keep]
            for f, path in _list_paths(rec, cv).items()
            if path is not None and f in vals
        }
    _write(d, out, every)
    rest = [t for t in _tables(d, ch.pitch) if t != hid]
    pw: dict[tuple[str, ...], Any] = {("steps", ch.pitch, "append_tables"): rest or None}
    if ch.total_of == "no_tables" and not rest:
        pw[("steps", ch.pitch, "total_of")] = None
    _write(d, {v: pw for v in every}, every)
    d.text = pe.remove_step(d.text, hid)
    d.pf = pf_parse(d.original, d.text)
    used = any(s.params.get("model") == slot for v in every for s in d.pf.resolve(v).pipeline)
    if not used and slot in (d.pf.raw.get("models") or {}):
        d.text = pe.remove_model_slot(d.text, slot)
        d.pf = pf_parse(d.original, d.text)
        d.added_models.add(slot)
    d.touched.add(hid)


def op_ends(d: Draft, op: dict[str, Any]) -> None:
    """How the part ends are found, for every variant (the pitch step is shared): ``method`` keypoint (the
    end keypoint steps) or mask (where the segmentation mask ends, scanning outward from the outermost clip:
    legacy 658217UA0A / UJ0A; ``y_offset`` = scan row below (+) / above (-) the clip centre, written for the
    variants of the edit's scope only: UA0A 0, UJ0A -80). The steps of the other method stay in the file,
    switched off, so switching back keeps their settings."""
    method = op.get("method")
    if method not in ("keypoint", "mask"):
        raise ChainError("method: keypoint or mask")
    y_off = op.get("y_offset")
    if y_off is not None and (
        not isinstance(y_off, int) or isinstance(y_off, bool) or not -2000 <= y_off <= 2000
    ):
        raise ChainError("y_offset: a whole number of px from -2000 to 2000")
    every: list[str | None] = list(d.pf.variants) or [None]
    scope = list(d.scope)  # the scan row: these variants (sharing the pitch list, or this one only)
    d.scope = every
    rec = d.pf.resolve(scope[0])
    ch = describe(rec, d.names)
    if ch is None or ch.ends is None:
        raise ChainError("the pitch table does not measure both part ends")
    e = ch.ends
    if method == "keypoint":
        if e.keypoint is None:
            raise ChainError("this part has no left / right end keypoint steps")
        use, off = e.keypoint, e.edge
    else:
        if not e.mask_steps:
            raise ChainError("this part has no segmentation step (segment_presence) to find the ends on")
        if e.edge is None:
            e.edge = _add_edges(d, ch, e)
        if y_off is not None:
            _write(
                d, {v: {("steps", sid, "y_offset"): y_off or None for sid in e.edge} for v in scope}, scope
            )
            for v in scope:  # 0 = the default, but another value may show through from the base
                steps = {s.id: s for s in d.pf.resolve(v).pipeline}
                wrong = [sid for sid in e.edge if steps[sid].params.get("y_offset", 0) != y_off]
                if wrong:
                    _write(d, {v: {("steps", sid, "y_offset"): y_off for sid in wrong}}, scope)
        use, off = e.edge, e.keypoint
    pw: dict[tuple[str, ...], Any] = {
        ("steps", ch.pitch, "start"): use[0],
        ("steps", ch.pitch, "end"): use[1],
    }
    for sid in use:
        pw[("steps", sid, "enabled")] = None  # on = the default
    for sid in off or ():
        pw[("steps", sid, "enabled")] = False
    _write(d, {v: pw for v in every}, every)
    for v in every:  # a value that shows through from a variant patch: write it explicitly
        r = d.pf.resolve(v)
        steps = {s.id: s for s in r.pipeline}
        fix: dict[tuple[str, ...], Any] = {}
        for sid in use:
            if not steps[sid].enabled:
                fix[("steps", sid, "enabled")] = True
        for sid in off or ():
            if steps[sid].enabled:
                fix[("steps", sid, "enabled")] = False
        if fix:
            _write(d, {v: fix}, every)


def _add_edges(d: Draft, ch: Chain, e: EndsRow) -> tuple[str, str]:
    ids = [s.get("id") for s in d.pf.raw.get("pipeline") or []]
    if ch.pitch not in ids:
        raise ChainError("the pitch step is not in the base pipeline: change the ends in the file")
    pitch = next(
        s for s in d.pf.resolve(None if not d.pf.variants else d.pf.variants[0]).pipeline if s.id == ch.pitch
    )
    out = []
    anchor = ids[ids.index(ch.pitch) - 1]
    for side, base in (("left", "l_edge"), ("right", "r_edge")):
        sid, n = base, 2
        while sid in ids:
            sid, n = f"{base}{n}", n + 1
        step: dict[str, Any] = {"id": sid, "step": "mask_edge_point", "masks": list(e.mask_steps),
                                "chain": ch.chain, "side": side}  # fmt: skip
        center = pitch.params.get("end_center", "trunc")
        if center != "float":
            step["center"] = center  # the scan starts at the same clip centre the end segment uses
        d.text = pe.insert_step(d.text, anchor, step)
        d.pf = pf_parse(d.original, d.text)
        ids.insert(ids.index(anchor) + 1, sid)
        anchor = sid
        out.append(sid)
        d.touched.add(sid)
    return out[0], out[1]


# ------------------------------------------------------------------------------------------------
# Markings (WORKFLOW_DESIGN.md §3.9): painted marks / 型部, where they are and how they are judged
# ------------------------------------------------------------------------------------------------
def _clip_types(ch: Chain) -> list[Any] | None:
    """Expected type per clip: the chain's type check, or the clip entries of the clips + markings order."""
    if ch.types is not None:
        return list(ch.types)
    return list(ch.markings.clip_types) if ch.markings is not None else None


def _order(clip_types: list[Any], marks: list[MarkRow]) -> list[Any]:
    """The clips + markings order list: each marking before the clip right of its gap."""
    out: list[Any] = []
    for i in range(len(clip_types) + 1):
        out += [m.type for m in marks if m.gap == i]
        if i < len(clip_types):
            out.append(clip_types[i])
    return out


def _order_path(rec: Recipe, mk: Markings) -> tuple[str, ...]:
    v = next(s for s in rec.pipeline if s.id == mk.step).params.get("expect")
    return ("spec", v) if isinstance(v, str) else ("steps", mk.step, "expect")


def _class_list(d: Draft, values: Any, what: str) -> list[Any]:
    """Class names (or ids) of a marking: names stay names; an id the detector names becomes its name."""
    if values is None:
        return []
    if not isinstance(values, list) or any(
        isinstance(x, bool) or not isinstance(x, (int, str)) for x in values
    ):
        raise ChainError(f"{what}: a list of class names")
    out: list[Any] = []
    for x in values:
        if isinstance(x, str):
            x = x.strip()
            if not x:
                raise ChainError(f"{what}: an empty class name")
        elif d.names and x in d.names:
            x = d.names[x]
        if x not in out:
            out.append(x)
    return out


def _reason(op: dict[str, Any], key: str, default: str | None = None) -> str:
    r = str(op.get(key) or default or "")
    if not REASON.match(r):
        raise ChainError(f"{key}: a code from the NG reason list")
    return r


def _measure(op: dict[str, Any], key: str = "measure") -> str:
    m = str(op.get(key, "none"))
    if m not in ("none", "left", "right"):
        raise ChainError(f"{key}: none, left or right")
    return m


_FLIP = {"left": "right", "right": "left", "none": "none"}


def _mark(d: Draft, v: str | None, mid: str) -> tuple[Chain, MarkItem]:
    ch = describe(d.pf.resolve(v), d.names)
    if ch is None:
        raise ChainError("no clip chain")
    m = next((x for x in ch.marks if x.id == mid), None)
    if m is None:
        raise ChainError(f"'{mid}' is not a marking of this part")
    return ch, m


def _no_variant_verdicts(d: Draft) -> None:
    if any("verdict" in (p or {}) for p in (d.pf.raw.get("variants") or {}).values()):
        raise ChainError("a variant has its own verdict list: change the markings in the file")


def _pitch_rule_index(rec: Recipe, ch: Chain) -> int:
    """A new marking rule: before the pitch rule (a missing marking explains a short pitch table)."""
    pitch = re.compile(rf"\bfail\(\s*{re.escape(ch.check)}\s*\)")
    return next((i for i, r in enumerate(rec.verdict) if pitch.search(r.when)), len(rec.verdict))


def _set_rule(d: Draft, func: str, sid: str, reason: str | None, at: int | None = None) -> None:
    """The one rule ``func(sid)`` -> reason (None = no such rule): changed, added (before the pitch rule) or
    removed. A rule that also uses other steps is left alone (refused when it would have to change)."""
    rec = d.pf.resolve(d.variant)
    only = re.compile(rf"\s*{func}\(\s*{re.escape(sid)}\s*\)\s*")
    hit = next((i for i, r in enumerate(rec.verdict) if only.fullmatch(r.when)), None)
    if hit is not None:
        if reason == rec.verdict[hit].reason:
            return
        d.text = pe.remove_rule(d.text, hit)
        if reason is not None:
            d.text = pe.insert_rule(d.text, hit, {"when": f"{func}({sid})", "reason": reason})
    elif reason is not None:
        ch = describe(rec, d.names)
        assert ch is not None
        idx = at if at is not None else _pitch_rule_index(rec, ch)
        d.text = pe.insert_rule(d.text, idx, {"when": f"{func}({sid})", "reason": reason})
    d.pf = pf_parse(d.original, d.text)


def _column_on(d: Draft, mid: str, nominal: float, tol: float) -> None:
    """Add the marking's distance as a pitch column (every variant: the pitch step is shared), after the
    chain's segments and appended values, before the per-clip tables and TOTAL; left out of TOTAL."""
    every: list[str | None] = list(d.pf.variants) or [None]
    chains = {v: describe(d.pf.resolve(v), d.names) for v in every}
    out: dict[str | None, dict[tuple[str, ...], Any]] = {}
    for v in every:
        cv = chains[v]
        if cv is None:
            raise ChainError(f"{v}: no clip chain")
        rec = d.pf.resolve(v)
        pstep: Any = next(s for s in compile_recipe(rec).steps if s.cfg.id == cv.pitch).params
        at = len(cv.columns) - (1 if "TOTAL" in cv.columns else 0) - len(pstep.append_tables) * cv.clips
        vals = _list_values(rec, cv)
        out[v] = {
            path: [*vals[f][:at], nominal if f == "spec" else tol, *vals[f][at:]]
            for f, path in _list_paths(rec, cv).items()
            if path is not None and f in vals
        }
    _write(d, out, every)
    ch = chains[every[0]]
    assert ch is not None
    pstep0: Any = next(s for s in compile_recipe(d.pf.resolve(every[0])).steps if s.cfg.id == ch.pitch).params
    pw: dict[tuple[str, ...], Any] = {("steps", ch.pitch, "append"): [*pstep0.append, mid]}
    if pstep0.total and ch.total_of != "chain":
        pw[("steps", ch.pitch, "total_skip")] = [*pstep0.total_skip, mid]
    _write(d, {v: pw for v in every}, every)


def _column_off(d: Draft, mid: str) -> None:
    every: list[str | None] = list(d.pf.variants) or [None]
    out: dict[str | None, dict[tuple[str, ...], Any]] = {}
    pitch = None
    for v in every:
        cv = describe(d.pf.resolve(v), d.names)
        if cv is None:
            raise ChainError(f"{v}: no clip chain")
        pitch = cv.pitch
        rec = d.pf.resolve(v)
        vals = _list_values(rec, cv)
        keep = [i for i, k in enumerate(cv.columns) if k != mid]
        if "TOTAL" in cv.columns and mid in cv.columns and _in_total(mid, cv.total_of, cv.total_skip):
            t = cv.columns.index("TOTAL")  # it was summed into TOTAL (legacy 型部): TOTAL loses it
            vals["spec"][t] = round(vals["spec"][t] - vals["spec"][cv.columns.index(mid)], 4)
            d.flagged.add("TOTAL")
        out[v] = {
            path: [vals[f][i] for i in keep]
            for f, path in _list_paths(rec, cv).items()
            if path is not None and f in vals
        }
    _write(d, out, every)
    assert pitch is not None
    ps: Any = next(s for s in compile_recipe(d.pf.resolve(every[0])).steps if s.cfg.id == pitch).params
    rest = [x for x in ps.append if x != mid]
    skip = [x for x in ps.total_skip if x != mid]
    _write(
        d,
        {
            v: {("steps", pitch, "append"): rest or None, ("steps", pitch, "total_skip"): skip or None}
            for v in every
        },
        every,
    )


def _check_rect(rec: Recipe, rect: Any) -> list[int]:
    if (
        not isinstance(rect, list)
        or len(rect) != 4
        or any(not isinstance(x, int) or isinstance(x, bool) for x in rect)
    ):
        raise ChainError("rect: [x, y, w, h] in whole px of the part image")
    x, y, w, h = rect
    from aikensa.engine.part_settings import part_image_size

    size = part_image_size(rec)
    if w <= 0 or h <= 0 or x < 0 or y < 0 or (size and (x + w > size[0] or y + h > size[1])):
        raise ChainError(
            f"window {rect} is outside the part image" + (f" ({size[0]}x{size[1]})" if size else "")
        )
    return list(rect)


def op_add_marking(d: Draft, op: dict[str, Any]) -> None:
    """Add a marking (every variant of the file): ``kind`` gap = a class of the clip detector expected in gap
    ``gap`` of the chain; window = its own detector (model slot ``model``, ``rect``) finds it. ``measure``
    none = only there (and right colour); left / right = distance from the clip / end on that side (window:
    the nearest ``ref_classes`` detection) as a pitch column ``nominal`` ± ``tol``. Rules: ``missing`` ->
    ``reason``, ``wrong`` (``wrong_classes`` there) -> ``wrong_reason``. ``mirror`` (default on): the other
    variants get it mirrored (gap from the other end, sides swapped, window flipped)."""
    sid = str(op.get("id") or "")
    if not STEP_ID.match(sid):
        raise ChainError("id: lower-case letters, digits and _ (start with a letter)")
    kind = str(op.get("kind", "gap"))
    if kind not in ("gap", "window"):
        raise ChainError("kind: gap or window")
    classes = _class_list(d, op.get("classes"), "classes")
    if not classes:
        raise ChainError("classes: the class(es) of the marking")
    wrong = _class_list(d, op.get("wrong_classes"), "wrong_classes")
    if set(map(str, wrong)) & set(map(str, classes)):
        raise ChainError("a class cannot be both the marking and a wrong colour")
    measure = _measure(op)
    reason = _reason(op, "reason", "MARKING_NOT_FOUND")
    wrong_reason = _reason(op, "wrong_reason", "MARKING_COLOR_MISMATCH") if wrong else None
    nominal = tol = 0.0
    if measure != "none":
        nominal, tol = _mm(op.get("nominal", 0.0)), _mm(op.get("tol", 1.0))
    _no_variant_verdicts(d)
    every: list[str | None] = list(d.pf.variants) or [None]
    rec = d.pf.resolve(d.variant)
    ch = describe(rec, d.names)
    if ch is None:
        raise ChainError("no clip chain")
    ids = [s.get("id") for s in d.pf.raw.get("pipeline") or []]
    if ch.pitch not in ids:
        raise ChainError("the pitch step is not in the base pipeline: add the marking in the file")
    if any(s.id == sid for s in rec.pipeline):
        raise ChainError(f"a step '{sid}' exists already")
    mirror = bool(op.get("mirror", True))
    anchor = ids[ids.index(ch.pitch) - 1]
    step: dict[str, Any] = {"id": sid, "step": "gap_marking"}
    det_id = None
    if kind == "gap":
        if ch.keep is not None and any(_matches(c, ch.keep, d.names) for c in [*classes, *wrong]):
            raise ChainError("a clip class cannot be a marking: choose the detector's marking classes")
        gap = _clip_no(op, "gap", 0, ch.clips)
        step.update(source=ch.raw, chain=ch.chain, classes=classes)
        if wrong:
            step["wrong_classes"] = wrong
        step["gap"] = gap
    else:
        slot = str(op.get("model") or "")
        if not STEP_ID.match(slot):
            raise ChainError("model: the detector's model slot (lower-case letters, digits and _)")
        rect = _check_rect(rec, op.get("rect"))
        ref = _class_list(d, op.get("ref_classes"), "ref_classes")
        if measure != "none" and not ref:
            raise ChainError(
                "ref_classes: the class the distance is measured from (e.g. the clip in the window)"
            )
        if slot in rec.models:
            if rec.models[slot].task != "detect":
                raise ChainError(f"model '{slot}' is a {rec.models[slot].task} model, not a detector")
        else:
            d.text = pe.add_model_slot(
                d.text, slot, {"alias": f"{d.pf.file_id}/{slot}@current", "task": "detect"}
            )
            d.added_models.add(slot)
        det_id = f"{sid}_det"
        if any(s.id == det_id for s in rec.pipeline):
            raise ChainError(f"a step '{det_id}' exists already")
        conf = float(op.get("conf", 0.3))
        if not 0 < conf <= 1:
            raise ChainError("conf: 0 to 1")
        det = {
            "id": det_id,
            "step": "detect_yolo",
            "model": slot,
            "roi": {"rect": rect},
            "conf": round(conf, 4),
        }
        d.text = pe.insert_step(d.text, anchor, det)
        anchor = det_id
        step.update(source=det_id, classes=classes)
        if wrong:
            step["wrong_classes"] = wrong
        if ref:
            step["ref_classes"] = ref
    if measure != "none":
        step["measure"] = measure
        pstep: Any = next(s for s in compile_recipe(rec).steps if s.cfg.id == ch.pitch).params
        if kind == "gap" and (pstep.start is not None or pstep.end is not None):
            if pstep.start is not None:
                step["start"] = pstep.start
            if pstep.end is not None:
                step["end"] = pstep.end
    d.text = pe.insert_step(d.text, anchor, step)
    d.pf = pf_parse(d.original, d.text)
    d.touched.update({sid} | ({det_id} if det_id else set()))
    # the other variants: mirrored (RH / LH), each in its own patch
    if mirror and len(every) > 1:
        from aikensa.engine.part_settings import part_image_size

        size = part_image_size(rec)
        for v in every:
            if v == d.variant:
                continue
            cv = describe(d.pf.resolve(v), d.names)
            if cv is None:
                continue
            w: dict[tuple[str, ...], Any] = {}
            if kind == "gap":
                w[("steps", sid, "gap")] = cv.clips - int(step["gap"])
            elif size and det_id:
                x, y, ww, hh = step_rect = op["rect"]
                w[("steps", det_id, "roi")] = {"rect": [size[0] - x - ww, y, ww, hh]}
                del step_rect
            if measure != "none":
                w[("steps", sid, "measure")] = _FLIP[measure]
            if w:
                _write(d, {v: w}, [v])
    _set_rule(d, "wrong", sid, wrong_reason)
    _set_rule(d, "missing", sid, reason)
    if measure != "none":
        _column_on(d, sid, nominal, tol)
    d.scope = every


def op_edit_marking(d: Draft, op: dict[str, Any]) -> None:
    """Change a marking: ``gap``, ``classes``, ``wrong_classes``, ``ref_classes``, ``pick`` (marker_pitch), a
    switch of side (``measure`` left <-> right) for this edit's variants; ``measure`` none <-> measured adds /
    removes its pitch column (every variant; the others get the mirrored side unless ``mirror`` is false);
    ``tol`` = its column's tolerance; ``reason`` / ``wrong_reason`` = the NG reasons of its rules."""
    mid = str(op.get("marking"))
    ch, m = _mark(d, d.variant, mid)
    every: list[str | None] = list(d.pf.variants) or [None]

    def plan(v: str | None, cv: Chain) -> dict[tuple[str, ...], Any]:
        _, mv = _mark(d, v, mid)
        w: dict[tuple[str, ...], Any] = {}
        if "gap" in op:
            if mv.kind != "gap":
                raise ChainError(f"'{mid}' is found in its window, not in a gap of the chain")
            g = _clip_no(op, "gap", 0, cv.clips)
            if g != mv.gap:
                w[("steps", mid, "gap")] = g
        for key, attr in (("classes", "classes"), ("wrong_classes", "wrong"), ("ref_classes", "ref_classes")):
            if key not in op:
                continue
            vals = _class_list(d, op[key], key)
            if key == "classes" and not vals:
                raise ChainError("classes: the class(es) of the marking")
            if mv.step_type == "marker_pitch":
                if key == "wrong_classes":
                    raise ChainError(f"'{mid}' (型部) has no wrong colour")
                if len(vals) != 1:
                    raise ChainError(f"{key}: one class ('{mid}' measures one mark from one clip)")
                w[("steps", mid, "mark_class" if key == "classes" else "clip_class")] = vals[0]
            elif vals != getattr(mv, attr):
                w[("steps", mid, key)] = vals or None
        if "classes" in op or "wrong_classes" in op:
            cls = _class_list(d, op.get("classes"), "classes") if "classes" in op else mv.classes
            wr = (
                _class_list(d, op.get("wrong_classes"), "wrong_classes")
                if "wrong_classes" in op
                else mv.wrong
            )
            if set(map(str, cls)) & set(map(str, wr)):
                raise ChainError("a class cannot be both the marking and a wrong colour")
            if (
                mv.kind == "gap"
                and cv.keep is not None
                and any(_matches(c, cv.keep, d.names) for c in [*cls, *wr])
            ):
                raise ChainError("a clip class cannot be a marking")
        if "pick" in op:
            if mv.step_type != "marker_pitch":
                raise ChainError("pick: only for a 型部 (marker_pitch) marking")
            if op["pick"] not in ("rightmost", "leftmost", "first_two"):
                raise ChainError("pick: rightmost, leftmost or first_two")
            if op["pick"] != mv.pick:
                w[("steps", mid, "pick")] = op["pick"]
        if "measure" in op and mv.step_type == "gap_marking":
            new = _measure(op)
            if new != "none" and mv.measure != "none" and new != mv.measure:
                w[("steps", mid, "measure")] = new
        return w

    _per_variant(d, plan)
    switching = "measure" in op and (str(op["measure"]) == "none") != (m.measure == "none")
    if "tol" in op and not switching:  # (switched on: the new column gets it)
        if m.column is None:
            raise ChainError(f"'{mid}' is not measured: it has no tolerance")
        tol = _mm(op["tol"])

        def tplan(v: str | None, cv: Chain) -> dict[tuple[str, ...], Any]:
            rec = d.pf.resolve(v)
            i = cv.columns.index(mid)
            w: dict[tuple[str, ...], Any] = {}
            for f, path in _list_paths(rec, cv).items():
                if path is not None and f != "spec":
                    vals = _list_values(rec, cv)[f]
                    if vals[i] != tol:
                        vals[i] = tol
                        w[path] = vals
            return w

        _per_variant(d, tplan)
    if "measure" in op:
        new = (
            _measure(op) if m.step_type == "gap_marking" else ("none" if op["measure"] == "none" else "clip")
        )
        if (new == "none") != (m.measure == "none"):  # the pitch column comes / goes: every variant
            if (m.kind == "window" and m.step_type == "gap_marking" and new != "none"
                    and not m.ref_classes and not op.get("ref_classes")):  # fmt: skip
                raise ChainError("ref_classes: the class the distance is measured from")
            if new == "none":
                _column_off(d, mid)
                if m.step_type == "gap_marking":
                    _write(d, {v: {("steps", mid, "measure"): None} for v in every}, every)
            else:
                if m.step_type == "gap_marking":
                    mirror = bool(op.get("mirror", True))
                    for v in every:
                        side = new if v == d.variant or not mirror else _FLIP[new]
                        _write(d, {v: {("steps", mid, "measure"): side}}, every)
                    pstep: Any = next(
                        s for s in compile_recipe(d.pf.resolve(d.variant)).steps if s.cfg.id == ch.pitch
                    ).params
                    if m.kind == "gap":
                        ends = {"start": pstep.start, "end": pstep.end}
                        _write(
                            d, {v: {("steps", mid, k): e for k, e in ends.items() if e} for v in every}, every
                        )
                _column_on(d, mid, _mm(op.get("nominal", 0.0)), _mm(op.get("tol", 1.0)))
            d.scope = every
    if "reason" in op or "wrong_reason" in op:
        _no_variant_verdicts(d)
    if "reason" in op:
        _set_rule(d, "missing", mid, _reason(op, "reason"))
    wrong_now = describe(d.pf.resolve(d.variant), d.names)
    assert wrong_now is not None
    mnow = next(x for x in wrong_now.marks if x.id == mid)
    has_wrong = any(r.when.replace(" ", "") == f"wrong({mid})" for r in mnow.rules)
    if mnow.wrong and (not has_wrong or "wrong_reason" in op):
        _no_variant_verdicts(d)
        _set_rule(d, "wrong", mid, _reason(op, "wrong_reason", "MARKING_COLOR_MISMATCH"))
    elif not any(_mark(d, v, mid)[1].wrong for v in every) and has_wrong:
        _set_rule(d, "wrong", mid, None)
    d.touched.add(mid)


def op_remove_marking(d: Draft, op: dict[str, Any]) -> None:
    """Remove a marking: its rules, its pitch column, its step and (window) its detector step and model slot
    when nothing else uses them."""
    mid = str(op.get("marking"))
    _, m = _mark(d, d.variant, mid)
    rec = d.pf.resolve(d.variant)
    pat = re.compile(rf"\b{re.escape(mid)}\b")
    for i in reversed(range(len(rec.verdict))):
        r = rec.verdict[i]
        if pat.search(r.when):
            if re.fullmatch(rf"\s*(not\s+)?\w+\(\s*{re.escape(mid)}\s*\)\s*", r.when) is None:
                raise ChainError(
                    f"verdict rule '{r.when}' uses '{mid}' with other steps: edit it in the file"
                )
            d.text = pe.remove_rule(d.text, i)
    d.pf = pf_parse(d.original, d.text)
    if m.column is not None:
        _column_off(d, mid)
    d.text = pe.remove_step(d.text, mid)
    d.pf = pf_parse(d.original, d.text)
    d.touched.add(mid)
    every: list[str | None] = list(d.pf.variants) or [None]
    if m.detect is not None:
        users = [s.id for v in every for s in d.pf.resolve(v).pipeline
                 if any(s.params.get(k) == m.detect for k in ("source", "chain"))]  # fmt: skip
        if not users and not any(re.search(rf"\b{re.escape(m.detect)}\b", r.when) for r in rec.verdict):
            d.text = pe.remove_step(d.text, m.detect)
            d.pf = pf_parse(d.original, d.text)
            d.touched.add(m.detect)
            slot = m.model
            used = any(s.params.get("model") == slot for v in every for s in d.pf.resolve(v).pipeline)
            if slot and not used and slot in (d.pf.raw.get("models") or {}):
                d.text = pe.remove_model_slot(d.text, slot)
                d.pf = pf_parse(d.original, d.text)
                d.added_models.add(slot)
    d.scope = every


def op_order_mark(d: Draft, op: dict[str, Any]) -> None:
    """A marking of the clips + markings order list (828387YA1A): ``mark`` = its number in the list (0 = the
    first marking); ``gap`` moves it, ``type`` changes its class (a marking-colour filter that keeps only the
    old class follows; one that keeps only the new one gets the old: the "opposite colour" rule), ``remove``
    takes it out of the order. For this edit's variants."""
    k = op.get("mark")

    def plan(v: str | None, ch: Chain) -> dict[tuple[str, ...], Any]:
        mk = ch.markings
        if mk is None:
            raise ChainError("this part checks no markings in the clip order")
        if not isinstance(k, int) or isinstance(k, bool) or not 0 <= k < len(mk.marks):
            raise ChainError(f"mark: 0 to {len(mk.marks) - 1}")
        marks = [MarkRow(x.gap, x.type) for x in mk.marks]
        rec = d.pf.resolve(v)
        w: dict[tuple[str, ...], Any] = {}
        if op.get("remove"):
            if len(marks) == 1:
                raise ChainError("the last marking of the order: remove the order check in the file")
            del marks[k]
        else:
            if "gap" in op:
                marks[k].gap = _clip_no(op, "gap", 0, ch.clips)
            if op.get("type") is not None:
                old = marks[k].type
                new = _class_key(ch, op["type"], d.names)
                if ch.keep is not None and _matches(new, ch.keep, d.names):
                    raise ChainError("a clip class cannot be a marking")
                marks[k].type = new
                name = lambda t: d.names.get(t, t) if isinstance(t, int) and d.names else t  # noqa: E731
                for sid in mk.color_steps:
                    keep = next(s for s in rec.pipeline if s.id == sid).params.get("keep_classes") or []
                    if len(keep) == 1 and _same_class(keep[0], old, d.names):
                        w[("steps", sid, "keep_classes")] = [name(new) if isinstance(keep[0], str) else new]
                    elif len(keep) == 1 and _same_class(keep[0], new, d.names):
                        w[("steps", sid, "keep_classes")] = [name(old) if isinstance(keep[0], str) else old]
                src_keep = next(s for s in rec.pipeline if s.id == mk.source).params.get("keep_classes") or []
                if not any(_same_class(x, new, d.names) for x in src_keep):
                    w[("steps", mk.source, "keep_classes")] = [*src_keep, name(new)]
        marks.sort(key=lambda x: x.gap)
        order = _order(mk.clip_types, marks)
        if order != _order(mk.clip_types, mk.marks):
            w[_order_path(rec, mk)] = order
        return w

    _per_variant(d, plan)


_OPS: dict[str, Callable[[Draft, dict[str, Any]], None]] = {
    "add_clip": op_add_clip,
    "remove_clip": op_remove_clip,
    "set_type": op_set_type,
    "set_class": op_set_class,
    "drop_class": op_drop_class,
    "exclude": op_exclude,
    "nominal": op_nominal,
    "teach": op_teach,
    "positions": op_positions,
    "add_check": op_add_check,
    "remove_check": op_remove_check,
    "enable_check": op_enable_check,
    "ends": op_ends,
    "set_classes": op_set_classes,
    "height": op_height,
    "add_marking": op_add_marking,
    "edit_marking": op_edit_marking,
    "remove_marking": op_remove_marking,
    "order_mark": op_order_mark,
}
