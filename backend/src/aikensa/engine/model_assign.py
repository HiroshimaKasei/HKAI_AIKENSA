"""Linking a checkpoint to a recipe's model slot (detection / segmentation / classification / keypoints).

A recipe names its models (``models: {clip: {alias: 828387YA6A/clip@current, task: detect}}``); the steps
use the name. Linking a new or updated checkpoint therefore never edits the recipe: it points the slot's alias
at the new checkpoint (the registry keeps the previous one in the alias history: a rollback is one click).

Before the alias moves, :func:`check_assignment` compares the checkpoint with what the recipe expects:

* **task** (detect / segment / classify / pose) must match the slot - otherwise the steps cannot use it;
* the checkpoint must load (no missing modules);
* every class id / name the recipe uses with this model must exist in the checkpoint (``keep_classes:
  [1]``, ``clip_class``, crop classifier outcomes, ...). A missing class is a warning that needs ``force``:
  the engineer may be about to change the recipe to the new classes.

``comparison`` puts the classes of the model linked now and of the new one side by side (:func:`compare`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

from aikensa.engine.model_check import ClassCheck, check_classes, class_refs, model_of, spelled
from aikensa.engine.runner import CompiledRecipe


@dataclass(frozen=True)
class ClassCompare:
    """One class of the old and / or the new model."""

    name: str  # as the new model writes it (the old one's when the new one does not have it)
    old_id: int | None
    new_id: int | None
    # same | moved (another id) | spelling (only capitals / spaces / _ - differ) | added | missing
    status: str
    old_name: str | None = None  # spelling: how the old model writes it
    used: bool = False  # a part with this model asks for the class


def compare(old: dict[int, str], new: dict[int, str], used: Iterable[int | str] = ()) -> list[ClassCompare]:
    """The classes of two models by name, in the order of the old model's ids, then what only the new one has.
    ``used``: what the part asks for (names, or ids of the old model)."""
    asked = {old.get(k) if isinstance(k, int) else k for k in used}
    rows: list[ClassCompare] = []
    left = dict(sorted(new.items()))

    def take(name: str, exact: bool) -> int | None:
        for i, n in left.items():
            if n == name if exact else spelled(n) == spelled(name):
                return i
        return None

    pairs: dict[int, int | None] = {}
    for exact in (True, False):  # an exact name first: it never goes to a similar one
        for i, n in sorted(old.items()):
            if pairs.get(i) is None:
                pairs[i] = take(n, exact)
                if pairs[i] is not None:
                    del left[pairs[i]]  # type: ignore[arg-type]
    for i, n in sorted(old.items()):
        j = pairs[i]
        if j is None:
            rows.append(ClassCompare(n, i, None, "missing", used=n in asked))
        elif new[j] != n:
            rows.append(ClassCompare(new[j], i, j, "spelling", old_name=n, used=bool({n, new[j]} & asked)))
        else:
            rows.append(ClassCompare(n, i, j, "same" if i == j else "moved", used=n in asked))
    return rows + [ClassCompare(n, None, j, "added", used=n in asked) for j, n in left.items()]


@dataclass
class AssignCheck:
    recipe_id: str
    model: str  # recipe model name (slot)
    alias: str | None  # None: the recipe refers to a file, the slot cannot be re-linked here
    task_expected: str
    task_found: str | None
    current_sha256: str | None
    new_sha256: str
    classes: list[ClassCheck] = field(default_factory=list)
    moved: list[str] = field(default_factory=list)  # classes the part names by id: another name now
    comparison: list[ClassCompare] | None = None  # None: nothing linked until now, or it cannot be read
    others_lost: list[str] = field(default_factory=list)  # other recipes on the slot that miss a class
    # class of the model linked now that this one does not find -> part files that call it a wrong clip today
    unseen: dict[str, list[str]] = field(default_factory=dict)
    asked: list[str] = field(default_factory=list)  # class names the parts with this model ask for
    by_name: bool = True  # every class is asked for by name: another id order is fine
    blocking: list[str] = field(default_factory=list)  # cannot be linked
    warnings: list[str] = field(default_factory=list)  # can be linked with force

    @property
    def ok(self) -> bool:
        return not self.blocking and not self.warnings

    def to_json(self) -> dict[str, Any]:
        return {
            **{k: v for k, v in vars(self).items() if k not in ("classes", "moved", "comparison")},
            "classes": [c.to_json() for c in self.classes],
            "comparison": None if self.comparison is None else [asdict(r) for r in self.comparison],
            "ok": self.ok,
        }


def _lets_through(c: CompiledRecipe, slots: set[str], cid: int, name: str) -> bool:
    """A filter of the recipe that takes whatever the detector finds (but what it leaves out) gets this class:
    it is one clip too many, or "anything else is a wrong clip"."""
    steps = {s.cfg.id: s for s in c.steps}
    for s in c.steps:
        p = s.params
        if not s.cfg.enabled or s.cfg.step != "filter_sort" or getattr(p, "keep_classes", None):
            continue
        left_out = getattr(p, "drop_classes", None) or []
        if model_of(steps, s.cfg.id) in slots and cid not in left_out and name not in left_out:
            return True
    return False


def check_assignment(
    registry: Any,
    compiled: CompiledRecipe,
    model: str,
    sha256: str,
    for_check: str | None = None,
    others: Iterable[CompiledRecipe] = (),
    classes: dict[int, str | None] | None = None,
) -> AssignCheck:
    """``others``: the other recipes; the ones whose slot has the same alias (LH / RH) get the new model too,
    so their classes count as well. ``for_check``: the model is linked from that check's panel together with
    a new class mapping: its own ``classes`` are not checked (they are replaced, in every variant).
    ``classes``: other names for classes of the checkpoint (id -> name, None = not used), checked as if they
    were in it (``ModelRegistry.with_classes`` makes that checkpoint)."""
    recipe = compiled.recipe
    if model not in recipe.models:
        raise KeyError(f"{compiled.recipe.id} has no model '{model}' (it has: {', '.join(recipe.models)})")
    ref = recipe.models[model]
    current = None
    if ref.alias:
        try:
            current = registry.resolve_alias(ref.alias).sha256
        except KeyError:
            current = None  # a new slot: the alias is created when linked
    others = list(others)
    info = registry.info(sha256)
    if classes:
        new = registry.check_names(sha256, classes)
        info = {**info, "names": {i: n for i, n in new.items() if n is not None}}
    chk = AssignCheck(
        recipe_id=compiled.recipe.id,
        model=model,
        alias=ref.alias,
        task_expected=ref.task,
        task_found=info.get("task"),
        current_sha256=current,
        new_sha256=sha256,
    )
    if ref.alias is None:
        chk.blocking.append(
            f"model '{model}' refers to a file ({ref.file}); give it an alias in the recipe first"
        )
    if info.get("task") != ref.task:
        chk.blocking.append(
            f"the slot needs a '{ref.task}' model, this checkpoint is a '{info.get('task')}' model"
        )
    if info.get("blocking"):
        chk.blocking.append(
            f"the checkpoint needs modules that are not installed: {', '.join(info['blocking'])}"
        )
    shared: list[ClassCheck] = []  # what the other recipes with this alias ask for
    needed: list[int | str] = []  # classes the part(s) ask for; one a part only leaves out is not needed
    for c in others:
        if c.recipe.id == recipe.id or ref.alias is None:
            continue
        slots = {n for n, r in c.recipe.models.items() if r.alias == ref.alias}
        same_file = c.recipe.id.partition("/")[0] == recipe.id.partition("/")[0]
        asks = [
            r
            for r in class_refs(c)
            if r.model in slots and not (same_file and r.step == for_check and r.field == "classes")
        ]
        theirs = check_classes(asks, dict.fromkeys(slots, info["names"]))
        shared += theirs
        needed += [r.key for r in asks if not r.only_left_out]
        lost = list(dict.fromkeys(str(x.key) for x in theirs if x.status == "unknown_class"))
        if lost:
            chk.others_lost.append(str(c.recipe.id))
            chk.warnings.append(f"{c.recipe.id} uses this model too and needs: {', '.join(lost)}")
    off = model not in compiled.model_names  # its check is switched off: it gets its model before it is used
    refs = [
        r
        for r in class_refs(compiled, with_off=off)
        if r.model == model and not (r.step == for_check and r.field == "classes")
    ]
    chk.classes = check_classes(refs, {model: info["names"]})
    bad = [c for c in chk.classes if c.status == "unknown_class"]
    if bad:
        chk.warnings.append(
            f"{len(bad)} class reference(s) of the recipe do not exist in this checkpoint: "
            + "; ".join(c.message or "" for c in bad)
        )
    chk.by_name = not any(isinstance(c.key, int) for c in [*chk.classes, *shared])
    own = [r.key for r in refs if not r.only_left_out]
    chk.asked = list(dict.fromkeys(k for k in [*own, *needed] if isinstance(k, str)))
    if current is not None:
        try:
            before = registry.info(current).get("names") or {}
        except Exception:  # the current checkpoint cannot be read: nothing to compare with
            before = {}
        if before and info.get("names"):
            asked = [
                r.key
                for r in class_refs(compiled, with_off=True)
                if r.model == model
                and not r.only_left_out
                and not (r.step == for_check and r.field == "classes")
            ]
            chk.comparison = compare(before, info["names"], [*asked, *needed])
            for row in chk.comparison:
                if row.status != "missing" or row.used or row.old_id is None or ref.task != "detect":
                    continue
                parts = [
                    str(c.recipe.id).partition("/")[0]
                    for c in [compiled, *others]
                    if _lets_through(
                        c,
                        {n for n, r in c.recipe.models.items() if r.alias == ref.alias},
                        row.old_id,
                        row.name,
                    )
                ]
                if parts:
                    chk.unseen[row.name] = list(dict.fromkeys(parts))
        for c in [*chk.classes, *shared]:
            if (
                isinstance(c.key, int)
                and c.status == "ok"
                and c.label is not None
                and before.get(c.key, c.label) != c.label
            ):
                chk.moved.append(
                    f"{c.step}: class id {c.key} is {c.label} in this checkpoint, {before[c.key]} in the one "
                    "linked now"
                )
        if chk.moved:
            chk.warnings.append(
                "the part names these classes by id and they mean something else here: "
                + "; ".join(chk.moved)
            )
    if off and not any(getattr(s.params, "model", None) == model for s in compiled.steps):
        chk.warnings.append(f"no step of {compiled.recipe.id} uses model '{model}'")
    return chk
