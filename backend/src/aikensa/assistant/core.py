"""Command registry: name, area, kind, inputs and the function behind it.

* An R or T command returns its data (or a :class:`Result` with a picture).
* An O command only *prepares*: it checks everything, then returns a :class:`Plan` with the sentence for the
  confirmation card and the function that does it. The service runs that function after a はい
  (:mod:`aikensa.assistant.service`), so no command can act without it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, get_type_hints

from pydantic import BaseModel, ConfigDict

from aikensa.domain.assistant import Area, Kind

if TYPE_CHECKING:
    from aikensa.api.deps import AppState
    from aikensa.assistant.service import AssistantService

Text = dict[str, str]  # {ja, en, id}


class CommandError(Exception):
    """Not done. ``code`` is stable (off, busy, declined, expired, bad_value ...), ``message`` is English."""

    def __init__(self, code: str, message: str, **data: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


class Inputs(BaseModel):
    """Base of every command's inputs: an unknown input is an error, never ignored."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NoInputs(Inputs):
    pass


@dataclass(frozen=True)
class Caller:
    """Who asks. ``kinds`` limits this caller below the PC's switches (a read-only caller: ``{"R"}``).
    ``only`` = AIKENSA's own assistant: exactly these commands, whatever is switched on for outside agents."""

    name: str
    kinds: frozenset[Kind] = frozenset({"R", "T", "O"})
    only: frozenset[str] | None = None


@dataclass(frozen=True)
class Ctx:
    state: AppState
    caller: Caller
    service: AssistantService


@dataclass
class Result:
    data: dict[str, Any]
    image: bytes | None = None  # JPEG


@dataclass
class Plan:
    """``about``: what the question is about beyond its words, looked at again and again while it is open
    (quick, no database). "Inspect TP1?" reads the same for the next part: another value withdraws it."""

    text: Text
    run: Callable[[], Result | dict[str, Any]]
    old: str | None = None
    new: str | None = None
    about: Callable[[], Any] = lambda: None

    def __post_init__(self) -> None:
        self.was = self.about()

    @property
    def outdated(self) -> bool:
        return bool(self.about() != self.was)


@dataclass(frozen=True)
class Command:
    name: str
    area: Area
    kind: Kind
    confirm: bool
    description: str
    inputs: type[Inputs]
    fn: Callable[[Ctx, Any], Any] = field(repr=False)

    def schema(self) -> dict[str, Any]:
        s = self.inputs.model_json_schema()
        s.pop("description", None)
        s.pop("title", None)
        s.setdefault("properties", {})
        return s


COMMANDS: dict[str, Command] = {}


def command(area: Area, kind: Kind, *, confirm: bool | None = None) -> Callable[[Any], Any]:
    """Register ``fn(ctx, inputs)``; its docstring is the description the agent reads. O commands are
    confirmed unless ``confirm=False``."""

    def deco(fn: Any) -> Any:
        hints = get_type_hints(fn, localns={"AppState": Any, "AssistantService": Any})
        inputs = next(t for n, t in hints.items() if n not in ("ctx", "return"))
        name = fn.__name__
        if name in COMMANDS:
            raise ValueError(f"command {name} registered twice")
        COMMANDS[name] = Command(
            name=name,
            area=area,
            kind=kind,
            confirm=(kind == "O") if confirm is None else confirm,
            description=" ".join((fn.__doc__ or "").split()),
            inputs=inputs,
            fn=fn,
        )
        return fn

    return deco
