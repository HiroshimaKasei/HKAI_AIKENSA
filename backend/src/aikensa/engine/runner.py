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
from aikensa.engine.types import Check, Classified, Measurements
from aikensa.inference.backend import InferenceBackend, ModelHandle

log = logging.getLogger(__name__)

Status = Literal["OK", "NG", "RECHECK"]
_TERM = re.compile(r"^(not\s+)?([a-z_]+)\(\s*([a-z][a-z0-9_]*)\s*\)$")
FUNCS = ("missing", "empty", "fail", "count_mismatch", "ng", "recheck")
CASCADE_ENDS = ("NG", "OK", "recheck")
STEP_ERROR = "STEP_ERROR"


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
class CompiledRecipe:
    recipe: Recipe
    steps: list[CompiledStep]
    rules: list[CompiledRule]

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
            message = {"ja": r.msg.ja, "en": r.msg.en}
        else:
            message = {"ja": r.reason, "en": r.reason}
        rules.append(CompiledRule(r, terms, message))
    if reasons is not None and recipe.legacy is not None:
        for text, code in recipe.legacy.reasons.items():
            if code not in reasons.reasons:
                problems.append(f"legacy.reasons '{text}': {reasons.problem(code)}")
    if problems:
        raise RecipeError(f"recipe {recipe.id or recipe.part_number}:\n  " + "\n  ".join(problems))
    return CompiledRecipe(recipe, compiled, rules)


def _check_cascades(steps: list[CompiledStep]) -> list[str]:
    """``below_confidence: <step>`` must point to a later crop_classify whose source is '<this>.uncertain'."""
    problems = []
    order = {s.cfg.id: i for i, s in enumerate(steps)}
    cc = {s.cfg.id: s for s in steps if s.cfg.step == "crop_classify"}
    for sid, s in cc.items():
        p: Any = s.params
        src = p.source
        if src.endswith(".uncertain"):
            parent = src.removesuffix(".uncertain")
            if parent not in cc or order[parent] >= order[sid]:
                problems.append(f"{sid}: source '{src}' must name an earlier crop_classify step")
            elif cc[parent].params.below_confidence != sid:  # type: ignore[attr-defined]
                problems.append(
                    f"{sid}: '{parent}' does not send its uncertain results here (below_confidence)"
                )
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
        }


def final_outcomes(outputs: dict[str, Any], step_id: str) -> list[str]:
    """Outcome of every object a crop_classify step judged, following uncertain items down the cascade.
    An uncertain item whose next stage did not run counts as NG (safe default)."""
    out = outputs.get(step_id)
    if not isinstance(out, Classified):
        return []
    res = []
    for item in out.items:
        oc: str = item.outcome
        nxt = item.next_step
        while oc == "uncertain":
            nout = outputs.get(nxt or "")
            match = (
                next((i for i in nout.items if i.index == item.index), None)
                if isinstance(nout, Classified)
                else None
            )
            if match is None:
                oc = "NG"
                break
            oc, nxt = match.outcome, match.next_step
        res.append(oc)
    return res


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
    raise AssertionError(func)


def _main_table(c: CompiledRecipe, outputs: dict[str, Any]) -> dict[str, Any]:
    """The pitch table shown to the operator: the first tolerance_check and its measurements."""
    for s in c.steps:
        if s.cfg.step == "tolerance_check" and isinstance(outputs.get(s.cfg.id), Check):
            chk: Check = outputs[s.cfg.id]
            m = outputs.get(chk.source or "")
            labels = m.labels if isinstance(m, Measurements) else []
            return {
                "step": s.cfg.id,
                "labels": labels,
                "values": chk.actual,
                "results": chk.results,
                "spec": chk.expected,
                "tol": [float(v) for v in _spec_or_list(c.recipe, s.params.tol)],  # type: ignore[attr-defined]
                "count_ok": chk.count_ok,
            }
    return {}


def _spec_or_list(recipe: Recipe, v: Any) -> list[Any]:
    return list(recipe.spec.get(v, [])) if isinstance(v, str) else list(v)


def run(
    c: CompiledRecipe, image: np.ndarray, backend: InferenceBackend | None, models: dict[str, ModelHandle]
) -> InspectionResult:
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

    status: Status = "OK"
    reason: str | None = None
    message: dict[str, str | None] = {"ja": None, "en": None}
    if error_step is not None:
        status, reason = "NG", STEP_ERROR
        message = {"ja": f"検査処理エラー ({error_step})", "en": f"Inspection step failed ({error_step})"}
    else:
        for r in c.rules:
            hit = any(all(neg != _term(f, sid, ctx.outputs, enabled) for neg, f, sid in g) for g in r.terms)
            if hit:
                status, reason = r.rule.status, r.rule.reason
                message = dict(r.message)
                break
    h, w = image.shape[:2]
    return InspectionResult(
        recipe_id=c.recipe.id,
        part_number=c.recipe.part_number,
        status=status,
        reason=reason,
        message=message,
        measurements=_main_table(c, ctx.outputs),
        trace=trace,
        models={n: m.sha256 for n, m in models.items()},
        duration_ms=(time.perf_counter() - t0) * 1000,
        image_size=(w, h),
        outputs=ctx.outputs,
    )
