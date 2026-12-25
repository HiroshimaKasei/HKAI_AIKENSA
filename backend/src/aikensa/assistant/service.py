"""Runs the commands: switches, confirmation, log.

The rules are enforced here, whatever the agent says or believes:

* a command that is switched off (server, kind or area) or not allowed for this caller is not listed, and
  refused;
* an O command waits for a はい on the screen for :data:`CONFIRM_S` seconds. One card at a time. After it
  everything is checked again; if the situation changed meanwhile (another part, other counts, a part was
  inspected) nothing is done, and the card goes away as soon as that is seen (:attr:`Plan.about`);
* every request is logged, done or not. An O command is refused when the log cannot be written;
* MySQL logins and server addresses are removed from every answer, also from error messages.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from aikensa.assistant import commands  # noqa: F401  (registers every command)
from aikensa.assistant.core import COMMANDS, Caller, Command, CommandError, Ctx, Plan, Result, Text
from aikensa.assistant.log import CommandLog
from aikensa.assistant.manual import Manual
from aikensa.domain.assistant import AssistantFile
from aikensa.domain.station import SioIoConfig
from aikensa.runtime.local_settings import load_assistant, save_assistant

if TYPE_CHECKING:
    from aikensa.api.deps import AppState

log = logging.getLogger(__name__)

CONFIRM_S = 20.0
LOOK_S = 0.2  # so often an open question is compared with what it is about
CHANGED = "not done: the situation changed while the question was open (e.g. the button was pressed)"
HIDDEN = "[hidden]"
WHERE = "a person can switch them on in 設定 → エージェント (MCP)"
ENGINEERING = frozenset({"test_part", "run_detection", "capture_image", "get_settings"})
"""Commands that do or show what the password (設定 → ロック) protects: they run inside the server, past the
check in front of the API, so they are refused here while nobody unlocked engineering on this PC's screen."""
_SECRET_KEYS = re.compile(r"(^|_)(host|user|password|passwd|token|database|table|address)($|_)", re.I)


@dataclass
class Card:
    id: str
    command: str
    agent: str
    own: bool  # AIKENSA's own assistant asks, not an outside agent
    text: Text
    deadline: float  # time.monotonic()
    answer: asyncio.Future[str]  # yes / no / off / stopped

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "command": self.command,
            "agent": self.agent,
            "own": self.own,
            "text": self.text,
            "left_s": round(max(0.0, self.deadline - time.monotonic()), 1),
            "total_s": CONFIRM_S,
        }


class AssistantService:
    def __init__(self, state: AppState) -> None:
        self.state = state
        paths = state.runtime.paths
        self.settings: AssistantFile = load_assistant(paths, state.station.id)
        self.log = CommandLog(paths.logs_dir / "assistant")
        self.manual = Manual(paths.manual_dir)
        self.screen: dict[str, Any] | None = None  # what the open screen last reported
        self._card: Card | None = None

    # -- switches --------------------------------------------------------------------------------
    def save(self, new: AssistantFile) -> None:
        """Called on the event loop. An open card is withdrawn: what it asks may be off now."""
        save_assistant(self.state.runtime.paths, self.state.station.id, new)
        old, self.settings = self.settings, new
        if new.model_dump(exclude={"updated_at"}) != old.model_dump(exclude={"updated_at"}):
            fields = ("enabled", "test", "operate", "areas_off")
            self.log.add(
                agent="screen", command="settings", kind="-", result="done", args={},
                old=str({k: getattr(old, k) for k in fields}), new=str({k: getattr(new, k) for k in fields}),
            )  # fmt: skip
        if self._card and not self._card.own and not self._card.answer.done():
            self._card.answer.set_result("off")
        self.state.bus.publish("assistant.settings", enabled=new.enabled)

    def why_locked(self, cmd: Command) -> str | None:
        if cmd.name not in ENGINEERING or self.state.lock.unlocked_here():
            return None
        return f"'{cmd.name}' needs engineering mode: a person has to enter the password on this PC first"

    def why_off(self, cmd: Command, caller: Caller) -> str | None:
        s = self.settings
        if caller.only is not None:  # the local AI; its own switch is 設定 → アシスタント
            ok = cmd.name in caller.only and cmd.kind in caller.kinds
            return None if ok else f"'{cmd.name}' is not available for the assistant"
        if not s.enabled:
            return "commands for agents are switched off on this PC"
        if cmd.kind not in caller.kinds:
            return (
                f"'{cmd.name}' exists, but this connection may only use {'/'.join(sorted(caller.kinds))} "
                "commands (its address says access=read)"
            )
        if cmd.kind == "T" and not s.test:
            return f"'{cmd.name}' exists, but test commands are switched off on this PC; {WHERE}"
        if cmd.kind == "O" and not s.operate:
            return f"'{cmd.name}' exists, but operating commands are switched off on this PC; {WHERE}"
        if cmd.area in s.areas_off:
            return f"'{cmd.name}' exists, but its area '{cmd.area}' is switched off on this PC; {WHERE}"
        return None

    def off_note(self, caller: Caller) -> str | None:
        """What exists but is not listed for this caller, and where a person switches it on."""
        off = [c for c in COMMANDS.values() if self.why_off(c, caller)]
        if not off:
            return None
        what = {"R": "reading", "T": "testing", "O": "operating"}
        parts = [f"{n} {w}" for k, w in what.items() if (n := sum(c.kind == k for c in off))]
        where = WHERE if caller.kinds >= {c.kind for c in off} else "this connection may only read"
        return f"not listed because they are switched off: {', '.join(parts)} command(s); {where}"

    def available(self, caller: Caller) -> list[Command]:
        return [c for c in COMMANDS.values() if self.why_off(c, caller) is None]

    # -- running a command -----------------------------------------------------------------------
    async def run(self, name: str, args: dict[str, Any] | None, caller: Caller) -> Result:
        """Run one command for a caller; raises :class:`CommandError` when it was not done."""
        t0 = time.monotonic()
        cmd = COMMANDS.get(name)
        done = Plan({}, dict)  # old / new of an O command, for the log
        result, error = "cancelled", None  # e.g. the agent closed its connection while it waited
        try:
            if cmd is None:
                raise CommandError("unknown", f"there is no command '{name}'")
            why = self.why_off(cmd, caller)
            if why:
                raise CommandError("off", why)
            locked = self.why_locked(cmd)
            if locked:
                raise CommandError("locked", locked)
            try:
                inputs = cmd.inputs.model_validate(args or {})
            except ValidationError as exc:
                msg = "; ".join(
                    f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors()
                )
                raise CommandError("bad_value", msg) from None
            ctx = Ctx(self.state, caller, self)
            if cmd.kind == "O":
                out = await self._operate(cmd, ctx, inputs, done)
            else:
                out = await _thread(cmd.fn, ctx, inputs)
            res = out if isinstance(out, Result) else Result(out)
            clean = Result(self.redact(res.data), res.image)
            result = "done"
            return clean
        except CommandError as exc:
            result, error = exc.code, self.redact(exc.message)
            raise CommandError(exc.code, error, **self.redact(exc.data)) from None
        finally:
            if isinstance(args, dict):
                shown = {str(k)[:40]: str(v)[:200] for k, v in list(args.items())[:12]}
            else:
                shown = {}
            try:
                self.log.add(
                    agent=caller.name, command=name[:60], kind=cmd.kind if cmd else "-", args=shown,
                    result=result, message=error, old=done.old, new=done.new,
                    ms=round((time.monotonic() - t0) * 1000),
                )  # fmt: skip
            except OSError as exc:  # an O command was refused before, see _operate
                log.error("command log not written: %s", exc)
            if cmd is not None and cmd.kind == "O":
                self.state.bus.publish("assistant.command", command=name, agent=caller.name, result=result)

    async def _operate(self, cmd: Command, ctx: Ctx, inputs: Any, done: Plan) -> Result | dict[str, Any]:
        try:
            await run_in_threadpool(self.log.check)
        except OSError as exc:
            raise CommandError("log_failed", f"not done: the command log cannot be written ({exc})") from None
        plan: Plan = await _thread(cmd.fn, ctx, inputs)
        if cmd.confirm:
            await self._confirm(cmd, ctx.caller, plan)
            why = self.why_off(cmd, ctx.caller)
            if why:
                raise CommandError("off", why)
            locked = self.why_locked(cmd)
            if locked:
                raise CommandError("locked", locked)
            again: Plan = await _thread(cmd.fn, ctx, inputs)
            if (again.text, again.was) != (plan.text, plan.was):
                raise CommandError("changed", CHANGED)
            plan = again
        done.old, done.new = plan.old, plan.new
        out: Result | dict[str, Any] = await _thread(plan.run)
        return out

    async def _confirm(self, cmd: Command, caller: Caller, plan: Plan) -> None:
        """Show the card and wait for はい. Everything else raises; a question whose subject is gone (the
        button was pressed meanwhile) goes away by itself."""
        if self._card is not None:
            raise CommandError("pending", "another question is open on the screen; ask again after it")
        card = Card(
            id=uuid.uuid4().hex,
            command=cmd.name,
            agent=caller.name,
            own=caller.only is not None,
            text=plan.text,
            deadline=time.monotonic() + CONFIRM_S,
            answer=asyncio.get_running_loop().create_future(),
        )
        self._card = card
        self.state.bus.publish("assistant.confirm", id=card.id)
        try:
            while not card.answer.done():
                left = card.deadline - time.monotonic()
                if left <= 0:
                    raise CommandError("expired", f"not done: nobody answered within {CONFIRM_S:g} s")
                if plan.outdated:
                    raise CommandError("changed", CHANGED)
                await asyncio.wait({card.answer}, timeout=min(left, LOOK_S))
            answer = card.answer.result()
        finally:
            self._card = None
            self.state.bus.publish("assistant.confirm_closed", id=card.id)
        if answer == "off":
            raise CommandError("off", "not done: the commands were switched off")
        if answer == "stopped":
            raise CommandError("stopped", "not done: the question was withdrawn")
        if answer != "yes":
            raise CommandError("declined", "not done: the person at the screen answered いいえ (no)")

    def pending(self) -> dict[str, Any] | None:
        c = self._card
        return c.to_json() if c and not c.answer.done() else None

    def answer(self, card_id: str, yes: bool) -> bool:
        """はい / いいえ on the screen (called on the event loop). False = that question is no longer open."""
        c = self._card
        if c is None or c.id != card_id or c.answer.done() or time.monotonic() >= c.deadline:
            return False
        c.answer.set_result("yes" if yes else "no")
        return True

    def withdraw_own(self) -> None:
        """The chat was stopped or switched off: its open question goes away (called on the event loop)."""
        c = self._card
        if c is not None and c.own and not c.answer.done():
            c.answer.set_result("stopped")

    # -- nothing secret leaves --------------------------------------------------------------------
    def _secrets(self) -> list[str]:
        rt = self.state.runtime
        creds = rt.mysql.creds
        io = rt.config.io
        vals = [creds.host, creds.user, creds.password, io.host if isinstance(io, SioIoConfig) else None]
        return sorted({v for v in vals if v}, key=len, reverse=True)

    def redact(self, data: Any) -> Any:
        pats = [re.compile(rf"(?<![\w.]){re.escape(s)}(?![\w])") for s in self._secrets()]

        def walk(v: Any) -> Any:
            if isinstance(v, str):
                for p in pats:
                    v = p.sub(HIDDEN, v)
                return v
            if isinstance(v, dict):
                return {k: HIDDEN if _secret_key(k, x) else walk(x) for k, x in v.items()}
            if isinstance(v, (list, tuple)):
                return [walk(x) for x in v]
            return v

        return walk(data)


def _secret_key(key: Any, value: Any) -> bool:
    return isinstance(key, str) and isinstance(value, str) and bool(_SECRET_KEYS.search(key))


async def _thread(fn: Any, *args: Any) -> Any:
    """Run blocking work off the event loop; every refusal of the services becomes a CommandError."""
    try:
        return await run_in_threadpool(fn, *args)
    except CommandError:
        raise
    except HTTPException as exc:
        code = {404: "not_found", 409: "refused", 422: "bad_value"}.get(exc.status_code, "failed")
        raise CommandError(code, str(exc.detail)) from None
    except KeyError as exc:
        raise CommandError("not_found", str(exc.args[0]) if exc.args else "not found") from None
    except Exception as exc:
        log.warning("command failed: %s: %s", type(exc).__name__, exc)
        raise CommandError("refused", str(exc) or type(exc).__name__) from None
