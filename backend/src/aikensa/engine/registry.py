"""Step registry: every recipe step is a function with a typed parameter model.

The parameter models double as the editor's form schema (``GET /api/steps``). Fields that point at other
things carry an ``x-ref`` hint (``step`` / ``model`` / ``spec``) so the compiler can check references and the
UI can offer drop-downs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from aikensa.domain.recipe import Recipe
from aikensa.inference.backend import InferenceBackend, ModelHandle

StepRef = Annotated[str, Field(json_schema_extra={"x-ref": "step"})]
ModelName = Annotated[str, Field(json_schema_extra={"x-ref": "model"})]
SpecName = Annotated[str, Field(json_schema_extra={"x-ref": "spec"})]
# a list of numbers / class keys, or the name of a spec table
SpecValues = Annotated[list[float] | str, Field(json_schema_extra={"x-ref": "spec"})]
ClassKey = int | str
SpecClasses = Annotated[list[ClassKey] | str, Field(json_schema_extra={"x-ref": "spec"})]


class StepParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    def _refs(self, kind: str) -> list[str]:
        out: list[str] = []
        for name, f in type(self).model_fields.items():
            kinds = [f.json_schema_extra] + [getattr(m, "json_schema_extra", None) for m in f.metadata]
            if not any(isinstance(k, dict) and k.get("x-ref") == kind for k in kinds):
                continue
            v = getattr(self, name)
            if isinstance(v, str):
                out.append(v)
            elif isinstance(v, list) and kind == "step":
                out.extend(x for x in v if isinstance(x, str))
        return out

    def step_refs(self) -> list[str]:
        return self._refs("step")

    def model_refs(self) -> list[str]:
        return self._refs("model")

    def spec_refs(self) -> list[str]:
        return self._refs("spec")


class StepError(RuntimeError):
    """A step could not run (bad input, model failure). The inspection result is NG (STEP_ERROR)."""


@dataclass
class RunContext:
    image: np.ndarray  # part image, BGR, read-only
    recipe: Recipe
    backend: InferenceBackend | None
    models: dict[str, ModelHandle]
    outputs: dict[str, Any] = field(default_factory=dict)
    current_step: str = ""

    def model(self, name: str) -> ModelHandle:
        try:
            return self.models[name]
        except KeyError:
            raise StepError(f"model '{name}' is not loaded") from None

    def need_backend(self) -> InferenceBackend:
        if self.backend is None:
            raise StepError("no inference backend (ML stack not installed)")
        return self.backend

    def output(self, step_id: str) -> Any:
        if step_id not in self.outputs:
            raise StepError(f"step '{step_id}' has no output (disabled or failed)")
        return self.outputs[step_id]

    def spec_values(self, v: list[Any] | str) -> list[Any]:
        if isinstance(v, str):
            if v not in self.recipe.spec:
                raise StepError(f"spec '{v}' is not defined")
            return list(self.recipe.spec[v])
        return list(v)

    def mm_per_px(self, override: float | None) -> float:
        return override if override is not None else self.recipe.mm_per_px


StepFn = Callable[[RunContext, Any], Any]


@dataclass(frozen=True)
class StepType:
    name: str
    params: type[StepParams]
    fn: StepFn
    category: str
    summary: str


STEPS: dict[str, StepType] = {}


def register(name: str, params: type[StepParams], category: str, summary: str) -> Callable[[StepFn], StepFn]:
    def deco(fn: StepFn) -> StepFn:
        if name in STEPS:
            raise ValueError(f"step '{name}' registered twice")
        STEPS[name] = StepType(name, params, fn, category, summary)
        return fn

    return deco


def catalogue() -> list[dict[str, Any]]:
    from aikensa.engine import steps  # noqa: F401  (registers the core steps)

    return [
        {"name": s.name, "category": s.category, "summary": s.summary, "schema": s.params.model_json_schema()}
        for s in STEPS.values()
    ]
