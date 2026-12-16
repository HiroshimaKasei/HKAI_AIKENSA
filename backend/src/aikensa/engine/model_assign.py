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
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aikensa.engine.model_check import ClassCheck, check_classes, class_refs
from aikensa.engine.runner import CompiledRecipe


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
    blocking: list[str] = field(default_factory=list)  # cannot be linked
    warnings: list[str] = field(default_factory=list)  # can be linked with force

    @property
    def ok(self) -> bool:
        return not self.blocking and not self.warnings

    def to_json(self) -> dict[str, Any]:
        return {
            **{k: v for k, v in vars(self).items() if k != "classes"},
            "classes": [c.to_json() for c in self.classes],
            "ok": self.ok,
        }


def check_assignment(
    registry: Any, compiled: CompiledRecipe, model: str, sha256: str, for_check: str | None = None
) -> AssignCheck:
    """``for_check``: the model is linked from that check's panel together with a new class mapping: its own
    ``classes`` are not checked (they are replaced)."""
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
    info = registry.info(sha256)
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
    if off and not any(getattr(s.params, "model", None) == model for s in compiled.steps):
        chk.warnings.append(f"no step of {compiled.recipe.id} uses model '{model}'")
    return chk
