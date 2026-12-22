"""Compile a recipe (validate every step, reference and rule) and run it on a part image."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from aikensa.domain.reasons import ReasonCatalog
from aikensa.domain.recipe import Recipe, StepConfig, VerdictRule
from aikensa.domain.sounds import SoundLibrary
from aikensa.engine import steps as _steps  # noqa: F401  (registers the core steps)
from aikensa.engine.registry import STEPS, RunContext, StepParams, StepType
from aikensa.engine.steps import expected_clips, source_parts
from aikensa.engine.types import Check, Classified, Measurements, final_outcome
from aikensa.inference.backend import InferenceBackend, ModelHandle

log = logging.getLogger(__name__)

Status = Literal["OK", "NG", "RECHECK"]
_TERM = re.compile(r"^(not\s+)?([a-z_]+)\(\s*([a-z][a-z0-9_]*)\s*\)$")
FUNCS = ("missing", "empty", "fail", "count_mismatch", "ng", "recheck", "wrong")
CASCADE_ENDS = ("NG", "OK", "recheck")
STEP_ERROR = "STEP_ERROR"
PART_NOT_FOUND = "PART_NOT_FOUND"
FIRST_CHECK = "first check: "  # start of ``decided_by`` when the part check decided, not a rule of the part
# steps that look for something in the picture with a model of their own (not on what another step found)
FINDERS = ("detect_sahi", "detect_yolo", "segment_presence", "keypoint_point")


class RecipeError(ValueError):
    """The recipe is invalid (message lists every problem)."""


@dataclass(frozen=True)
class CompiledStep:
    cfg: StepConfig
    type: StepType
    params: StepParams


@dataclass(frozen=True)
class CompiledRule:
    rule: VerdictRule
    terms: list[list[tuple[bool, str, str]]]  # OR of AND-groups of (negate, func, step id)
    message: dict[str, str | None]  # operator text (from config/reasons.yaml)


@dataclass(frozen=True)
class PartCheck:
    """Is the part there at all? Asked before the part's own verdict rules, the same way for every part, so a
    missing part always has the same reason (user, 2026-12-15). It only changes the reason of a result that
    is already not OK; it never decides the status."""

    ends: list[CompiledStep]  # the end points of the main pitch chain
    finders: list[CompiledStep]
    message: dict[str, str | None]


@dataclass(frozen=True)
class CompiledRecipe:
    recipe: Recipe
    steps: list[CompiledStep]
    rules: list[CompiledRule]
    part_check: PartCheck | None = None  # None: not a part (日常点検 gauge), or nothing to look for

    @property
    def model_names(self) -> list[str]:
        names: list[str] = []
        for s in self.steps:
            if s.cfg.enabled:
                names += [m for m in s.params.model_refs() if m not in names]
        return names


def parse_when(expr: str) -> list[list[tuple[bool, str, str]]]:
    groups = []
    for part in re.split(r"\s+or\s+", expr.strip()):
        group = []
        for t in re.split(r"\s+and\s+", part.strip()):
            m = _TERM.match(t.strip())
            if not m or m.group(2) not in FUNCS:
                raise ValueError(
                    f"cannot read '{t}' (use {', '.join(f + '(step)' for f in FUNCS)}, and/or/not)"
                )
            group.append((bool(m.group(1)), m.group(2), m.group(3)))
        groups.append(group)
    return groups


def compile_recipe(
    recipe: Recipe, reasons: ReasonCatalog | None = None, sounds: SoundLibrary | None = None
) -> CompiledRecipe:
    """Validate a recipe. With the reason catalogue every verdict reason must be a catalogue code, and
    its text comes from the catalogue (one name and one text per kind of failure on every part).
    With the sound library every sound the part would play must be a file in it."""
    problems: list[str] = sounds.problems(recipe.operator) if sounds is not None else []
    compiled: list[CompiledStep] = []
    seen: list[str] = []
    for cfg in recipe.pipeline:
        st = STEPS.get(cfg.step)
        if st is None:
            problems.append(f"{cfg.id}: unknown step type '{cfg.step}' (known: {', '.join(sorted(STEPS))})")
            seen.append(cfg.id)
            continue
        try:
            params = st.params.model_validate(cfg.params)
        except Exception as exc:
            problems.append(f"{cfg.id} ({cfg.step}): {exc}")
            seen.append(cfg.id)
            continue
        for ref in params.step_refs():
            if ref not in seen:
                problems.append(f"{cfg.id}: refers to '{ref}', which is not an earlier step")
        for m in params.model_refs():
            if m not in recipe.models:
                problems.append(f"{cfg.id}: model '{m}' is not listed under models:")
        for s in params.spec_refs():
            if s not in recipe.spec:
                problems.append(f"{cfg.id}: spec '{s}' is not defined under spec:")
        if cfg.step == "tolerance_check":
            problems += _tolerance_lengths(recipe, cfg.id, params)
        compiled.append(CompiledStep(cfg, st, params))
        seen.append(cfg.id)
    problems += _check_cascades(compiled)

    by_id = {s.cfg.id for s in compiled}
    rules = []
    for i, r in enumerate(recipe.verdict):
        try:
            terms = parse_when(r.when)
        except ValueError as exc:
            problems.append(f"verdict[{i}] {r.reason}: {exc}")
            continue
        for _, _, sid in (t for g in terms for t in g):
            if sid not in by_id:
                problems.append(f"verdict[{i}] {r.reason}: unknown step '{sid}'")
        if reasons is not None:
            problem = reasons.problem(r.reason)
            if problem:
                problems.append(f"verdict[{i}]: {problem}")
            elif r.msg is not None:
                problems.append(
                    f"verdict[{i}] {r.reason}: remove msg (the text comes from config/reasons.yaml)"
                )
            message = reasons.text(r.reason)
        elif r.msg is not None:
            message = {"ja": r.msg.ja, "en": r.msg.en, "id": r.msg.id}
        else:
            message = {"ja": r.reason, "en": r.reason}
        rules.append(CompiledRule(r, terms, message))
    if reasons is not None and recipe.legacy is not None:
        for text, code in recipe.legacy.reasons.items():
            if code not in reasons.reasons:
                problems.append(f"legacy.reasons '{text}': {reasons.problem(code)}")
    if problems:
        raise RecipeError(f"recipe {recipe.id or recipe.part_number}:\n  " + "\n  ".join(problems))
    return CompiledRecipe(recipe, compiled, rules, _part_check(recipe, compiled, reasons))


def _part_check(recipe: Recipe, steps: list[CompiledStep], reasons: ReasonCatalog | None) -> PartCheck | None:
    on = {s.cfg.id: s for s in steps if s.cfg.enabled}
    finders = [s for s in on.values() if s.cfg.step in FINDERS]
    if recipe.kind != "part" or not finders:
        return None
    main: Any = next((s.params for s in on.values() if s.cfg.step == "tolerance_check"), None)
    chain = on.get(main.source) if main is not None else None
    ends = []
    if chain is not None and chain.cfg.step == "pitch_chain":
        p: Any = chain.params
        ends = [on[e] for e in (p.start, p.end) if e in on]
    known = reasons is not None and PART_NOT_FOUND in reasons.reasons
    text = reasons.text(PART_NOT_FOUND) if reasons is not None and known else None
    return PartCheck(ends, finders, dict(text or {"ja": PART_NOT_FOUND, "en": PART_NOT_FOUND}))


def part_not_found(c: CompiledRecipe, outputs: dict[str, Any]) -> str | None:
    """Why the part is not there (like a ``when`` text), or None. Not there = an end of the main pitch chain
    was not found, or no detection / keypoint / segmentation step found anything."""
    chk = c.part_check
    if chk is None:
        return None

    def none(sid: str) -> bool:
        return _term("missing", sid, outputs, {sid: True})

    gone = [f"missing({s.cfg.id})" for s in chk.ends if none(s.cfg.id)]
    if gone:
        return " or ".join(gone)
    if all(none(s.cfg.id) for s in chk.finders):
        return " and ".join(f"missing({s.cfg.id})" for s in chk.finders)
    return None


def nothing_found(c: CompiledRecipe, outputs: dict[str, Any]) -> bool:
    """Not one detection / keypoint / segmentation step found anything: an empty place. Stricter than
    :func:`part_not_found`: a part that only misses an end is a part, and never counts as an empty place."""
    chk = c.part_check
    return chk is not None and all(_term("missing", s.cfg.id, outputs, {s.cfg.id: True}) for s in chk.finders)


def _check_cascades(steps: list[CompiledStep]) -> list[str]:
    """``below_confidence: <step>`` must point to a later crop_classify whose source is '<this>.uncertain'.
    A compound check (``source: <check>.ok`` / ``.ng``) must come after that check and its whole cascade,
    so the outcome it waits for is final."""
    problems = []
    order = {s.cfg.id: i for i, s in enumerate(steps)}
    cc = {s.cfg.id: s for s in steps if s.cfg.step == "crop_classify"}
    for sid, s in cc.items():
        p: Any = s.params
        src = p.source
        parent, kind = source_parts(src)
        if kind is not None and (parent not in cc or order[parent] >= order[sid]):
            problems.append(f"{sid}: source '{src}' must name an earlier crop_classify step")
        elif kind == "uncertain":
            if cc[parent].params.below_confidence != sid:  # type: ignore[attr-defined]
                problems.append(
                    f"{sid}: '{parent}' does not send its uncertain results here (below_confidence)"
                )
        elif kind is not None:
            seen, nxt = {parent}, cc[parent].params.below_confidence  # type: ignore[attr-defined]
            while nxt in cc and nxt not in seen:
                if order[nxt] >= order[sid]:
                    problems.append(f"{sid}: must come after '{nxt}' (second opinion of '{parent}')")
                seen.add(nxt)
                nxt = cc[nxt].params.below_confidence  # type: ignore[attr-defined]
        elif src not in order or order[src] >= order[sid]:
            problems.append(f"{sid}: refers to '{src}', which is not an earlier step")
        nxt = p.below_confidence
        if nxt not in CASCADE_ENDS:
            if nxt not in cc:
                problems.append(
                    f"{sid}: below_confidence '{nxt}' is not NG / OK / recheck or a crop_classify step"
                )
            elif order[nxt] <= order[sid]:
                problems.append(f"{sid}: cascade step '{nxt}' must come later (no loops)")
            elif cc[nxt].params.source != f"{sid}.uncertain":  # type: ignore[attr-defined]
                problems.append(f"{sid}: cascade step '{nxt}' must have source '{sid}.uncertain'")
    return problems


# ------------------------------------------------------------------------------------------------
# Running
# ------------------------------------------------------------------------------------------------
@dataclass
class TraceEntry:
    id: str
    step: str
    enabled: bool
    ms: float = 0.0
    error: str | None = None
    output: dict[str, Any] | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "step": self.step,
            "enabled": self.enabled,
            "ms": round(self.ms, 1),
            "error": self.error,
            "output": self.output,
        }


@dataclass
class InspectionResult:
    recipe_id: str
    part_number: str
    status: Status
    reason: str | None
    message: dict[str, str | None]
    measurements: dict[str, Any]  # main pitch table: labels / values / results / spec / tol
    trace: list[TraceEntry]
    models: dict[str, str]  # recipe model name -> sha256
    duration_ms: float
    image_size: tuple[int, int]
    decided_by: str | None = None  # the ``when`` of the rule that decided (None: OK or a step error)
    nothing_found: bool = False  # no detection / keypoint / segmentation step found anything at all
    outputs: dict[str, Any] = field(default_factory=dict, repr=False)

    def to_json(self) -> dict[str, Any]:
        return {
            "recipe_id": self.recipe_id,
            "part_number": self.part_number,
            "status": self.status,
            "reason": self.reason,
            "message": self.message,
            "measurements": self.measurements,
            "trace": [t.to_json() for t in self.trace],
            "models": self.models,
            "duration_ms": round(self.duration_ms, 1),
            "image_size": list(self.image_size),
            "decided_by": self.decided_by,
        }


def final_outcomes(outputs: dict[str, Any], step_id: str) -> list[str]:
    """Outcome of every object a crop_classify step judged, following uncertain items down the cascade.
    An uncertain item whose next stage did not run counts as NG (safe default)."""
    out = outputs.get(step_id)
    if not isinstance(out, Classified):
        return []
    return [final_outcome(outputs, item) for item in out.items]


def _term(func: str, sid: str, outputs: dict[str, Any], enabled: dict[str, bool]) -> bool:
    if not enabled.get(sid, False):
        return False  # rules about disabled steps never fire
    out = outputs.get(sid)
    if func in ("missing", "empty"):
        return out is None or bool(getattr(out, "missing", False))
    if func == "fail":
        return not isinstance(out, Check) or not out.ok
    if func == "count_mismatch":
        return isinstance(out, Check) and not out.count_ok
    if func == "ng":
        return "NG" in final_outcomes(outputs, sid)
    if func == "recheck":
        return "recheck" in final_outcomes(outputs, sid)
    if func == "wrong":  # a wrong one found (gap_marking: a marking of a wrong colour in its place)
        return bool(getattr(out, "wrong", False))
    raise AssertionError(func)


def main_check(c: CompiledRecipe) -> CompiledStep | None:
    """The tolerance check whose table the operator sees: the first enabled ``tolerance_check``."""
    return next((s for s in c.steps if s.cfg.step == "tolerance_check" and s.cfg.enabled), None)


def pitch_spec(c: CompiledRecipe) -> dict[str, Any] | None:
    """The operator's pitch table before any inspection: labels, nominal values, the tolerance used for
    OK / NG (``judge_tol``) and the tolerance shown (``tol``: ``display_tol`` of the step, else the same)."""
    s = main_check(c)
    if s is None:
        return None
    p: Any = s.params
    spec = [float(v) for v in _spec_or_list(c.recipe, p.spec)]
    judge = [float(v) for v in _spec_or_list(c.recipe, p.tol)]
    judge_m = [float(v) for v in _spec_or_list(c.recipe, p.tol_minus)] if p.tol_minus is not None else judge
    if p.display_tol is not None:
        shown = [float(v) for v in _spec_or_list(c.recipe, p.display_tol)]
        shown_m = shown
    else:
        shown, shown_m = judge, judge_m
    if p.display_tol_minus is not None:
        shown_m = [float(v) for v in _spec_or_list(c.recipe, p.display_tol_minus)]
    src = next((x for x in c.steps if x.cfg.id == p.source), None)
    total = bool(src is not None and src.cfg.step == "pitch_chain" and getattr(src.params, "total", False))
    n = len(spec)
    labels = [f"P{i + 1}" for i in range(n - 1 if total and n else n)] + (["TOTAL"] if total and n else [])
    return {
        "step": s.cfg.id,
        "labels": labels,
        "spec": spec,
        "tol": shown,
        "tol_minus": shown_m,
        "judge_tol": judge,
        "judge_tol_minus": judge_m,
        "spans": pitch_spans(src.params, n, expected_clips(c.recipe, src.params.chain))  # type: ignore[attr-defined]
        if src is not None and src.cfg.step == "pitch_chain"
        else [],
    }


def pitch_spans(p: Any, n: int, prefer: list[int] | None = None) -> list[tuple[str, str]]:
    """What each pitch column measures, from the pitch_chain settings: ``(from, to)`` per column with
    ``L`` / ``R`` = the left / right rubber end (end point step), ``C<k>`` = clip k (1 = leftmost),
    an appended step id with ``""`` (e.g. the katabu mark), ``("<table>@C<k>", "")`` for a per-clip table
    (e.g. clip heights) and ``("TOTAL", "")``.

    Without end points P1 is clip 1 -> clip 2; with them P1 is left end -> clip 1 and the last pitch is the
    last clip -> right end. The clip count follows from the number of nominal values. [] = cannot tell."""
    found = pitch_layout(p, n, prefer)
    return found[1] if found else []


def chain_segments(p: Any, clips: int, exclude: list[int] | None = None) -> list[tuple[str, str]] | None:
    """The pitch columns of a pitch_chain step with ``clips`` clips (``exclude``: other clip->clip segments
    left out than the step's own ``exclude_inner``). None = the trim drops more segments than there are."""
    has_s, has_e = p.start is not None, p.end is not None
    a, b = p.trim
    tables = list(getattr(p, "append_tables", []))  # one value per clip each (e.g. clip heights)
    m = clips - 1
    dropped = {i % m for i in (p.exclude_inner if exclude is None else exclude) if m and -m <= i < m}
    segs: list[tuple[str, str]] = [("L", "C1")] if has_s else []
    segs += [(f"C{i + 1}", f"C{i + 2}") for i in range(m) if i not in dropped]
    segs += [(f"C{clips}", "R")] if has_e else []
    if len(segs) < a + b:
        return None
    segs = segs[a : len(segs) - b] if b else segs[a:]
    segs += [(str(r), "") for r in p.append]
    segs += [(f"{tb}@C{k + 1}", "") for tb in tables for k in range(clips)]
    segs += [("TOTAL", "")] if p.total else []
    return segs


def pitch_layout(p: Any, n: int, prefer: list[int] | None = None) -> tuple[int, list[tuple[str, str]]] | None:
    """(clip count, columns) of a pitch_chain step whose table has ``n`` values; None = cannot tell. With
    left-out segments two counts can fit (9 clips, or 10 with one segment left out): a count in ``prefer``
    (what the count / type checks expect) wins, else the smallest."""
    if p is None:
        return None
    for clips in prefer or []:
        segs = chain_segments(p, clips) if clips >= 1 else None
        if segs is not None and len(segs) == n:
            return clips, segs
    for clips in range(1, n + 2 + sum(p.trim) + len(p.exclude_inner)):
        segs = chain_segments(p, clips)
        if segs is None:
            continue
        if len(segs) == n:
            return clips, segs
        if len(segs) > n:
            return None
    return None


def _tolerance_lengths(recipe: Recipe, sid: str, params: Any) -> list[str]:
    """spec, tol and display_tol of a tolerance check must have one value per measurement."""
    lists = {
        k: _spec_or_list(recipe, getattr(params, k))
        for k in ("spec", "tol", "tol_minus", "display_tol", "display_tol_minus")
        if getattr(params, k) is not None
    }
    n = len(lists["spec"])
    return [f"{sid}: {k} has {len(v)} values but spec has {n}" for k, v in lists.items() if len(v) != n]


def _main_table(c: CompiledRecipe, outputs: dict[str, Any]) -> dict[str, Any]:
    """The pitch table shown to the operator: the main tolerance check and its measurements. ``tol`` is the
    displayed tolerance; ``judge_tol`` the one the verdict used."""
    s = main_check(c)
    if s is None or not isinstance(outputs.get(s.cfg.id), Check):
        return {}
    chk: Check = outputs[s.cfg.id]
    m = outputs.get(chk.source or "")
    sp = pitch_spec(c) or {}
    return {
        "step": s.cfg.id,
        "labels": m.labels if isinstance(m, Measurements) and m.labels else sp.get("labels", []),
        "values": chk.actual,
        "results": chk.results,
        "spec": chk.expected,
        "tol": sp.get("tol", []),
        "tol_minus": sp.get("tol_minus", []),
        "judge_tol": sp.get("judge_tol", []),
        "judge_tol_minus": sp.get("judge_tol_minus", []),
        "count_ok": chk.count_ok,
    }


def _spec_or_list(recipe: Recipe, v: Any) -> list[Any]:
    return list(recipe.spec.get(v, [])) if isinstance(v, str) else list(v)


def run(
    c: CompiledRecipe,
    image: np.ndarray,
    backend: InferenceBackend | None,
    models: dict[str, ModelHandle],
    until: str | None = None,
) -> InspectionResult:
    """Run the pipeline and the verdict. ``until``: stop after that step (a trial run for the 切り出しツール:
    no verdict, status OK unless a step failed, no measurement table)."""
    if until is not None and until not in {s.cfg.id for s in c.steps}:
        raise KeyError(f"step '{until}' is not in {c.recipe.id}")
    t0 = time.perf_counter()
    img = image.view()
    img.flags.writeable = False  # steps must not draw on the input
    ctx = RunContext(img, c.recipe, backend, models)
    trace: list[TraceEntry] = []
    enabled = {s.cfg.id: s.cfg.enabled for s in c.steps}
    error_step: str | None = None
    for s in c.steps:
        entry = TraceEntry(s.cfg.id, s.cfg.step, s.cfg.enabled)
        trace.append(entry)
        if not s.cfg.enabled:
            continue
        ctx.current_step = s.cfg.id
        ts = time.perf_counter()
        try:
            out = s.type.fn(ctx, s.params)
            ctx.outputs[s.cfg.id] = out
            entry.output = out.to_json() if hasattr(out, "to_json") else None
        except Exception as exc:
            log.exception("step %s (%s) failed", s.cfg.id, s.cfg.step)
            entry.error = f"{type(exc).__name__}: {exc}"
            error_step = error_step or s.cfg.id
        entry.ms = (time.perf_counter() - ts) * 1000
        if s.cfg.id == until:
            break

    status: Status = "OK"
    reason: str | None = None
    decided_by: str | None = None
    message: dict[str, str | None] = {"ja": None, "en": None}
    if error_step is not None:
        status, reason = "NG", STEP_ERROR
        message = {
            "ja": f"検査処理エラー ({error_step})",
            "en": f"Inspection step failed ({error_step})",
            "id": f"Langkah inspeksi gagal ({error_step})",
        }
    elif until is None:
        for r in c.rules:
            hit = any(all(neg != _term(f, sid, ctx.outputs, enabled) for neg, f, sid in g) for g in r.terms)
            if hit:
                status, reason = r.rule.status, r.rule.reason
                message, decided_by = dict(r.message), r.rule.when
                break
        # before the part's own rules, but only for a result they do not call OK: it changes the reason alone
        if status != "OK" and c.part_check and (why := part_not_found(c, ctx.outputs)):
            reason, message, decided_by = PART_NOT_FOUND, dict(c.part_check.message), FIRST_CHECK + why
    h, w = image.shape[:2]
    return InspectionResult(
        recipe_id=c.recipe.id,
        part_number=c.recipe.part_number,
        status=status,
        reason=reason,
        message=message,
        measurements=_main_table(c, ctx.outputs) if until is None else {},
        trace=trace,
        models={n: m.sha256 for n, m in models.items()},
        duration_ms=(time.perf_counter() - t0) * 1000,
        image_size=(w, h),
        decided_by=decided_by,
        nothing_found=error_step is None and until is None and nothing_found(c, ctx.outputs),
        outputs=ctx.outputs,
    )
