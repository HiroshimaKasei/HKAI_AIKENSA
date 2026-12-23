"""Which class ids / names a recipe uses, per model, checked against what the model was trained with.

Makes editing a recipe safe: ``keep_classes: [1]`` is shown as ``1 = CLIPWHITE`` (or flagged when the model
has no class 1), crop classifier outcomes are matched against the classifier's class names.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from aikensa.engine.runner import CompiledRecipe, CompiledStep

# step parameters that name classes of the detections a step works on: lists, and single ones
CLASS_LISTS = ("keep_classes", "drop_classes", "classes", "wrong_classes", "ref_classes")
CLASS_SINGLES = ("clip_class", "mark_class")


@dataclass(frozen=True)
class ClassRef:
    step: str
    field: str
    model: str | None  # recipe model name whose classes the key refers to
    key: int | str
    only_left_out: bool = False  # a filter leaves it out: a model that does not find it is fine


@dataclass(frozen=True)
class ClassCheck:
    step: str
    field: str
    model: str | None
    key: int | str
    status: str  # ok | unknown_class | model_unavailable | no_model
    label: str | None  # the model's name for an id (or the id for a name)
    message: str | None

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def model_of(steps: dict[str, CompiledStep], step_id: str, depth: int = 0) -> str | None:
    """The model whose detections a step works on (follows ``source`` back to the detector)."""
    st = steps.get(step_id.split(".", 1)[0])
    if st is None or depth > 32:
        return None
    p = st.params
    src = getattr(p, "source", None)
    if isinstance(src, str):
        return model_of(steps, src, depth + 1)
    model = getattr(p, "model", None)
    return model if isinstance(model, str) else None


def class_refs(c: CompiledRecipe, with_off: bool = False) -> list[ClassRef]:
    """``with_off``: also the steps that are switched off."""
    steps = {s.cfg.id: s for s in c.steps}
    refs: list[ClassRef] = []

    def rest_is_wrong(sid: str) -> bool:  # "anything else is a wrong clip": it leaves out the right classes
        rule = re.compile(rf"\bnot\s+empty\(\s*{re.escape(sid)}\s*\)")
        return any(rule.search(r.when) for r in c.recipe.verdict)

    for s in c.steps:
        if not s.cfg.enabled and not with_off:
            continue
        p, sid = s.params, s.cfg.id
        on = model_of(steps, sid)
        for name in CLASS_LISTS:
            v = getattr(p, name, None)
            left_out = bool(v) and name == "drop_classes" and not rest_is_wrong(sid)
            for k in v if isinstance(v, list) else []:
                refs.append(ClassRef(sid, name, on, k, left_out))
        for name in CLASS_SINGLES:
            k = getattr(p, name, None)
            if k is not None:
                refs.append(ClassRef(sid, name, on, k))
        select = getattr(p, "select", None)
        for k in getattr(select, "classes", None) or []:
            refs.append(ClassRef(sid, "select.classes", on, k))
        outcome = getattr(p, "classes", None)
        if isinstance(outcome, dict):  # crop classifier: its own class names -> OK / NG
            for k in outcome:
                refs.append(ClassRef(sid, "classes", getattr(p, "model", None), k))
        expect = getattr(p, "expect", None)
        if s.type.name == "class_sequence_check" and expect is not None:
            values = c.recipe.spec.get(expect, []) if isinstance(expect, str) else expect
            field = f"expect ({expect})" if isinstance(expect, str) else "expect"
            by_name = getattr(p, "by", "id") == "name"
            for k in dict.fromkeys(values):  # unique, in order
                key = str(k) if by_name else int(k)
                refs.append(ClassRef(sid, field, on, key))
    return refs


def spelled(name: str) -> str:
    """The letters and digits of a class name: ``ClipWhite`` and ``CLIP_WHITE`` are the same word."""
    return "".join(c for c in name.casefold() if c.isalnum())


def check_classes(refs: list[ClassRef], names: dict[str, dict[int, str] | None]) -> list[ClassCheck]:
    """names: recipe model name -> {id: class name}, or None when the model is not available."""
    out: list[ClassCheck] = []
    for r in refs:
        if r.model is None:
            out.append(
                ClassCheck(*_base(r), "no_model", None, "cannot tell which model this class belongs to")
            )
            continue
        table = names.get(r.model)
        if table is None:
            out.append(
                ClassCheck(*_base(r), "model_unavailable", None, f"model '{r.model}' is not available")
            )
            continue
        known = ", ".join(f"{i} {n}" for i, n in sorted(table.items()))
        if isinstance(r.key, int):
            if r.key in table or r.only_left_out:  # nothing to leave out: fine
                out.append(ClassCheck(*_base(r), "ok", table.get(r.key), None))
            else:
                msg = f"model '{r.model}' has no class id {r.key} (it has: {known})"
                out.append(ClassCheck(*_base(r), "unknown_class", None, msg))
        else:
            ids = [i for i, n in table.items() if n == r.key]
            similar = any(spelled(n) == spelled(r.key) for n in table.values())
            if ids:
                out.append(ClassCheck(*_base(r), "ok", str(ids[0]), None))
            elif r.only_left_out and not similar:  # the model does not find it: nothing to leave out
                out.append(ClassCheck(*_base(r), "ok", None, None))
            else:
                msg = f"model '{r.model}' has no class named '{r.key}' (it has: {known})"
                out.append(ClassCheck(*_base(r), "unknown_class", None, msg))
    return out


def _base(r: ClassRef) -> tuple[str, str, str | None, int | str]:
    return r.step, r.field, r.model, r.key


@dataclass
class ModelReport:
    name: str  # recipe model name
    alias: str | None
    file: str | None
    task: str  # what the recipe declares
    status: str  # ok | not_registered | error
    sha256: str | None = None
    info: dict[str, Any] | None = None
    problem: str | None = None
    off: bool = False  # no step that is switched on uses it


def keypoints_used(compiled: CompiledRecipe) -> dict[str, int]:
    """Pose model -> the highest keypoint index (0 = first) a step of the recipe reads from it."""
    out: dict[str, int] = {}
    for st in compiled.steps:
        p: Any = st.params
        model, kp = getattr(p, "model", None), getattr(p, "keypoint", None)
        if not isinstance(model, str) or not isinstance(kp, int):
            continue
        if getattr(p, "reference", None) == "keypoint":
            kp = max(kp, int(p.ref_keypoint))
        out[model] = max(out.get(model, -1), kp)
    return out


def part_model_report(
    registry: Any,
    compiled: CompiledRecipe,
    info_cache: dict[str, Any] | None = None,
    with_off: bool = False,
) -> tuple[list[ModelReport], list[ClassCheck]]:
    """Every model of a recipe (registered? task? classes?) and every class id / name the recipe uses.
    ``info_cache`` (SHA-256 -> checkpoint info) avoids reading a checkpoint again for each part using it.
    ``with_off``: also the slots of checks that are switched off (a new check stays off until it has a model:
    without this nobody could link one on the Models page); they never make the part "not ready"."""
    used = set(compiled.model_names)
    need = keypoints_used(compiled)
    reports: list[ModelReport] = []
    names: dict[str, dict[int, str] | None] = {}
    for name, ref in compiled.recipe.models.items():
        if name not in used and not with_off:
            continue
        rep = ModelReport(name, ref.alias, ref.file, ref.task, "ok", off=name not in used)
        try:
            handle = registry.handle(name, ref)
            rep.sha256 = handle.sha256
            info = info_cache.get(handle.sha256) if info_cache is not None else None
            if info is None:
                info = registry.info(handle.sha256) if ref.alias else None
            if info is None:
                from aikensa.inference.checkpoint import checkpoint_info

                info = checkpoint_info(handle.path)
            if info_cache is not None:
                info_cache[handle.sha256] = info
            rep.info = info
            kpt = info.get("kpt_shape")
            want = need.get(name, -1)
            if info["task"] != ref.task:
                rep.problem = f"the recipe says task '{ref.task}', the checkpoint is a '{info['task']}' model"
            elif isinstance(kpt, list) and kpt and want >= int(kpt[0]):
                rep.problem = (
                    f"the model has {int(kpt[0])} keypoint(s) per object, the part uses keypoint {want} "
                    "(0 = the first)"
                )
            elif info.get("blocking"):
                rep.problem = f"needs modules that are not installed: {', '.join(info['blocking'])}"
            if rep.problem:
                rep.status = "error"
            names[name] = info["names"]
        except (KeyError, FileNotFoundError) as exc:
            rep.status, rep.problem = "not_registered", str(exc.args[0] if exc.args else exc)
            names[name] = None
        except Exception as exc:  # unreadable checkpoint: report, never crash the page
            rep.status, rep.problem = "error", f"{type(exc).__name__}: {exc}"
            names[name] = None
        reports.append(rep)
    return reports, check_classes(class_refs(compiled), names)
