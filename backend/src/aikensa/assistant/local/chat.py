"""Conversations with the local AI: what it is given, the look-ups it asks for, and what may be shown.

The whole worker manual and the NG reasons stand in its instructions (``config/assistant/<lang>.md``), so they
stay in its memory and a question is read in a moment. The state of the station comes with each question;
totals and causes do not: it has to look them up. Every sentence goes through the number check
(:mod:`.numbers`) and the check of NG reasons before anybody sees it.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from aikensa.assistant.local import tools
from aikensa.assistant.local.llama import Answer, LlamaError, LlamaServer
from aikensa.assistant.local.numbers import Known, Sentences

if TYPE_CHECKING:
    from aikensa.api.deps import AppState

log = logging.getLogger(__name__)

LANGS = ("ja", "en", "id")
MAX_ROUNDS = 3  # times it may look something up; then it has to answer
# a small model sometimes goes on after its answer by copying what it was given: the answer ends there
ENDS = ("<worker_manual", "<ng_reasons", "<state", "<question")
ANSWER_NOW = "(Answer the question now, in words, from what was looked up and the manual. No more look-ups.)"
MAX_QUESTION = 1000
MAX_CONVERSATIONS = 20
TOOL_RESERVE = 2500  # word-pieces kept free for the answers of commands

Emit = Callable[[dict[str, Any]], None]
Run = Callable[[str, dict[str, Any]], Any]  # runs one command; raises CommandError

_WHY = {
    "ja": re.compile(r"なぜ|なんで|どうして|原因|理由|傾向|わけ"),
    "en": re.compile(r"\bwhy\b|\bcause|\breason|\btrend", re.I),
    "id": re.compile(r"\bkenapa\b|\bmengapa\b|penyebab|alasan", re.I),
}


# "inspection 39", 検査39番, 39番の検査: the program looks it up, a small model sometimes takes another one
_RESULT_NO = {
    "ja": re.compile(
        r"(?:検査|結果)\s*(?:番号|No\.?|ID)?\s*(\d+)(?![\d月日件本時個つか])|(\d+)\s*番の(?:検査|結果|NG)",
        re.I,
    ),
    "en": re.compile(r"\b(?:inspection|result)\s*(?:no\.?|number|id|#)?\s*(\d+)\b", re.I),
    "id": re.compile(r"\b(?:inspeksi|hasil)\s*(?:no\.?|nomor|id|#)?\s*(\d+)\b", re.I),
}
# a period or a trend: not (only) about the last inspection
_PERIOD = re.compile(
    r"\d|今日|本日|昨日|先週|今週|朝|午前|午後|傾向|多い|続|よく|today|yesterday|week|often|trend|most|keep|many"
    r"|hari ini|kemarin|minggu|sering|banyak|terus|tren",
    re.I,
)
_NG = re.compile(r"NG|不良", re.I)
# today, yesterday
_DAYS = (
    re.compile(r"今日|本日|\btoday\b|\bhari ini\b", re.I),
    re.compile(r"昨日|\byesterday\b|\bkemarin\b", re.I),
)
# a look-up the model wrote as text instead of asking for it
_MARKUP = re.compile(r"</?(?:tool_call|tool_response|function|parameter|think)\b[^>\n]*>?", re.I)


@dataclass
class Prompt:
    system: str
    reminder: str
    known: Known
    names: dict[str, str]  # NG reason code -> its text

    @property
    def reasons(self) -> list[str]:
        """Texts of the NG reasons, longest first."""
        return sorted(self.names.values(), key=len, reverse=True)


@dataclass
class Conversation:
    lang: str
    turns: list[list[dict[str, Any]]] = field(default_factory=list)  # one list of messages per question
    known: list[str] = field(default_factory=list)  # what was given so far, per turn (for the number check)
    tokens: int = 0  # of the last prompt + answer
    used: float = field(default_factory=time.monotonic)


class Chat:
    def __init__(self, state: AppState, answer_tokens: int, thinking_tokens: int) -> None:
        self.state = state
        self.answer_tokens, self.thinking_tokens = answer_tokens, thinking_tokens
        self._prompts: dict[str, tuple[tuple[float, ...], Prompt]] = {}
        self._talks: dict[str, Conversation] = {}

    # -- what it is given --------------------------------------------------------------------------
    def prompt(self, lang: str) -> Prompt:
        paths = self.state.runtime.paths
        files = (
            paths.assistant_dir / f"{lang}.md",
            paths.manual_dir / f"worker.{lang}.md",
            paths.reasons_file,
        )
        stamp = tuple(f.stat().st_mtime for f in files)
        hit = self._prompts.get(lang)
        if hit and hit[0] == stamp:
            return hit[1]
        rules, reminder, engineer = re.split(r"(?m)^---\s*$", files[0].read_text(encoding="utf-8"))
        manual = plain_manual(files[1].read_text(encoding="utf-8"))
        cat = self.state.runtime.inspector.library.reasons
        texts = {code: cat.text(code) for code in cat.reasons} if cat else {}
        names = {code: t for code, x in texts.items() if (t := x.get(lang) or x.get("en"))}
        reasons = "\n".join(f"- {t}" for t in names.values())
        engineer = engineer.strip()
        out = Prompt(
            system=_fill(rules.strip(), manual=manual, reasons=reasons, engineer=engineer),
            reminder=_fill(reminder.strip(), engineer=engineer),
            known=Known(f"{manual}\n{reasons}"),
            names=names,
        )
        self._prompts[lang] = (stamp, out)
        return out

    def station_state(self, page: str | None, lang: str) -> dict[str, Any]:
        """What the person sees on the screen now. Causes and other days must be looked up."""
        now = datetime.now()
        s = self.state.runtime.production.status()
        part, last = s["part"], self.last_result()
        c = s["counters"]
        name = part["name"] if part else None
        return {
            "now": now.strftime("%Y-%m-%d %H:%M"),
            "yesterday": (now - timedelta(days=1)).strftime("%Y-%m-%d"),
            "open_page": page,
            "inspection": {"no_part": "no part selected", "busy": "inspecting"}.get(s["state"], s["state"]),
            "part": part
            and {"number": part["part_number"], "side": part.get("side"), "name": tools._brief(name, lang)},
            "employee_number": s["operator"]["inspector_id"] or "not entered",
            "ppms": s["operator"]["ppms"] or "not entered",
            # both, with their names: with one of them the model takes it for the other
            "inspected_today": c and _today(c["today"]),
            "current_count_since_reset": c and _counts(c["lot"]),
            "last_result": last and {**last, "reason": tools._brief(last["reason"], lang)},
        }

    def last_result(self) -> dict[str, Any] | None:
        """The last inspection of the part: the one on the screen, after a restart the stored one."""
        production = self.state.runtime.production
        if last := production.last:
            return {
                "id": last["id"],
                "verdict": last["status"],
                "reason": last["message"] if last["reason"] else None,
            }
        rows = production.store.recent(1, recipe_id=production.part) if production.part else []
        if not rows:
            return None
        r, cat = rows[0], self.state.runtime.inspector.library.reasons
        reason = cat.text(r["reason"]) if cat and r["reason"] else None
        return {"id": r["id"], "verdict": r["status"], "reason": reason, "time": r["ts"][:16]}

    # -- conversations -----------------------------------------------------------------------------
    def talk(self, cid: str, lang: str) -> Conversation:
        t = self._talks.get(cid)
        if t is None or t.lang != lang:  # another language = other instructions: starts again
            t = self._talks[cid] = Conversation(lang)
        t.used = time.monotonic()
        while len(self._talks) > MAX_CONVERSATIONS:
            del self._talks[min(self._talks, key=lambda k: self._talks[k].used)]
        return t

    def forget(self, cid: str) -> None:
        self._talks.pop(cid, None)

    def forget_all(self) -> None:
        self._talks.clear()

    # -- one question ------------------------------------------------------------------------------
    def read_instructions(
        self, server: LlamaServer, lang: str, stop: threading.Event, use_tools: bool
    ) -> None:
        """Read the manual once, so the first question is as quick as the others."""
        body = [{"role": "system", "content": self.prompt(lang).system}, {"role": "user", "content": "."}]
        for _ in server.ask(body, Answer(), stop, tools.definitions() if use_tools else None, max_tokens=1):
            pass

    def ask(
        self,
        server: LlamaServer,
        cid: str,
        question: str,
        lang: str,
        page: str | None,
        think: bool | None,
        use_tools: bool,
        run: Run,
        emit: Emit,
        stop: threading.Event,
    ) -> dict[str, Any]:
        """Answers one question; everything to show goes through ``emit``. ``think``: True = think first,
        None = only when the question asks for a reason."""
        t0 = time.monotonic()
        prompt, talk = self.prompt(lang), self.talk(cid, lang)
        state = json.dumps(self.station_state(page, lang), ensure_ascii=False)
        user = f"<state>{state}</state>\n<question>{question}</question>\n{prompt.reminder}"
        turn: list[dict[str, Any]] = [{"role": "user", "content": user}]
        given = f"{state}\n{question}"
        self._make_room(talk, server.context, len(user), think is not False)
        known = prompt.known.copy()
        for text in talk.known:
            known.add(text)
        known.add(given)
        show = _Screen(known, prompt.reasons, emit, t0)
        show.given = "\n".join([*talk.known, given])
        # a reason: look up first without thinking, then think about what was found
        why = think is None and bool(_WHY[lang].search(question))
        looked, out = 0, Answer()

        def look_up(call: dict[str, Any]) -> None:
            nonlocal looked, given
            emit({"type": "state", "state": "looking"})
            text = _look_up(call, lang, run, emit, question, prompt.names)
            looked += 1
            known.add(text)
            given += "\n" + text
            show.given += "\n" + text
            show.looked_up = True
            turn.append({"role": "tool", "tool_call_id": call["id"], "content": text})

        try:
            named = None
            if use_tools:
                named = which_result(question, lang, why or bool(think), self.last_result())
            if named is not None:
                call = {"id": "call_0", "name": "analyze_ng", "arguments": json.dumps({"result_id": named})}
                turn.append(_calls("", [call]))
                look_up(call)
            n, last = 0 if named is None else 1, False
            while True:
                if last := last or n >= MAX_ROUNDS:  # or nothing came out: now it has to say something
                    show.clear()
                    turn.append({"role": "user", "content": ANSWER_NOW})
                now_think = not last and (bool(think) or (why and n > 0))
                emit({"type": "state", "state": "thinking" if now_think else "reading"})
                out = Answer()
                messages = [{"role": "system", "content": prompt.system}]
                for old in talk.turns:
                    messages += old
                for kind, piece in server.ask(
                    messages + turn,
                    out,
                    stop,
                    tools.definitions() if use_tools else None,
                    think=now_think,
                    max_tokens=self.answer_tokens,
                    may_call=not last,
                    ends=ENDS,
                ):
                    if kind == "text":
                        show.feed(piece)
                show.flush()
                if last or (not out.calls and show.text()):
                    break
                if not out.calls:
                    last = True
                    continue
                n += 1
                show.clear()  # "let me look that up": the answer comes after it
                turn.append(_calls(out.text, out.calls))
                for c in out.calls:
                    look_up(c)
        finally:
            shown = show.text()
            if shown:  # also a stopped answer stays part of the conversation
                turn.append({"role": "assistant", "content": shown})
                talk.turns.append(turn)
                talk.known.append(given)
                talk.tokens = out.prompt_tokens + out.answer_tokens
        ms = round((time.monotonic() - t0) * 1000)
        log.info(
            "answer (%s): first words %s ms, all %d ms, %d look-up(s), read %d + wrote %d word-pieces, "
            "%d sentence(s) held back",
            lang, show.first_ms, ms, looked, out.read_tokens, out.answer_tokens, show.held_back,
        )  # fmt: skip
        return {
            "empty": not shown,
            "held_back": show.held_back,
            "first_ms": show.first_ms,
            "ms": ms,
            "looked_up": looked,
        }

    def _make_room(self, talk: Conversation, context: int, chars: int, think: bool) -> None:
        """Forget the oldest questions before the reading memory is full: half of them at once, because
        everything after the gap has to be read again."""
        need = chars + self.answer_tokens + TOOL_RESERVE + (self.thinking_tokens if think else 0)
        if talk.turns and talk.tokens + need > context:
            n = (len(talk.turns) + 1) // 2
            log.info("conversation too long: %d of %d questions forgotten", n, len(talk.turns))
            del talk.turns[:n], talk.known[:n]
            talk.tokens = 0  # known again after the next answer


def which_result(question: str, lang: str, why: bool, last: dict[str, Any] | None) -> int | None:
    """The stored inspection a question "why is it NG" is about: the number it names, else the last one."""
    if not why:
        return None
    if m := _RESULT_NO[lang].search(question):
        return int(next(g for g in m.groups() if g))
    if last and last["verdict"] != "OK" and _NG.search(question) and not _PERIOD.search(question):
        return int(last["id"])
    return None


def _calls(text: str, calls: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": text,
        "tool_calls": [
            {
                "id": c["id"],
                "type": "function",
                "function": {"name": c["name"], "arguments": c["arguments"] or "{}"},
            }
            for c in calls
        ],
    }


def _counts(c: dict[str, int]) -> str:
    return f"{c['ok']} OK, {c['ng']} NG, {c['recheck']} RECHECK"


def _today(c: dict[str, int]) -> str:
    """With both rates, or the model works them out itself, and wrongly."""
    n = sum(c.values())
    if not n:
        return "nothing yet"
    ok, ng = 100 * c["ok"] / n, 100 * c["ng"] / n
    return f"{n} in all: {_counts(c)}; OK rate (良品率) {ok:.1f} %, defect rate (不良率) {ng:.1f} %"


def asked_day(question: str) -> str | None:
    """The day a question names with a word, when it names exactly one."""
    today = datetime.now().date()
    days = {d for n, words in enumerate(_DAYS) if words.search(question) for d in [today - timedelta(days=n)]}
    return days.pop().isoformat() if len(days) == 1 else None


def _look_up(
    call: dict[str, Any], lang: str, run: Run, emit: Emit, question: str, names: dict[str, str]
) -> str:
    """Run one command the model asked for; also an error is an answer it can explain."""
    from aikensa.assistant.core import CommandError

    name = call["name"]
    try:
        args = json.loads(call["arguments"] or "{}")
        if not isinstance(args, dict):
            raise ValueError("not an object")
    except ValueError as exc:
        return f"error: the inputs are not valid JSON ({exc})"
    if name == tools.OFFER_PAGE:
        path = tools.PAGES.get(str(args.get("page")))
        if path is None:
            return f"error: pages are {', '.join(tools.PAGES)}"
        emit({"type": "page", "page": args["page"], "path": path})
        return "the person sees a button for this page now, it is not open yet. Answer the question in words"
    if name in ("count_results", "search_results") and not {"day_from", "day_to"} & set(args):
        day = asked_day(question)  # left out, it would count every day
        args |= {"day_from": day, "day_to": day} if day else {}
    try:
        data = run(name, {k: v for k, v in args.items() if v is not None and v != ""})
    except CommandError as exc:
        return f"error ({exc.code}): {exc.message}" + (
            f" {tools.to_text(exc.data, lang, names)}" if exc.data else ""
        )
    emit({"type": "looked_up", "command": name})
    return tools.to_text(data, lang, names)


class _Screen:
    """Passes on whole sentences whose numbers are known; drops the others and repeated ones."""

    def __init__(self, known: Known, reasons: list[str], emit: Emit, t0: float) -> None:
        self.known, self.reasons, self.emit, self.t0 = known, reasons, emit, t0
        self.given = ""  # state, question and the answers of commands
        self.looked_up = False
        self.cut = Sentences()
        self.parts: list[str] = []
        self.held_back = 0
        self.first_ms: int | None = None

    def feed(self, piece: str) -> None:
        for s in self.cut.feed(piece):
            self._sentence(s)

    def flush(self) -> None:
        self._sentence(self.cut.flush())

    def _sentence(self, s: str) -> None:
        s = re.sub(r"\*\*|`|^#+ ", "", s, flags=re.M)
        if _MARKUP.search(s):
            log.info("sentence held back: a look-up written as text")
            self.held_back += 1
            return
        if not self.parts:
            s = s.lstrip()
        if not s.strip():
            if self.parts and s:
                self._show(s)
            return
        if bad := self.known.unknown(s) or self._wrong_reasons(s):
            log.info("sentence held back: not in the data: %s", ", ".join(bad))
            self.held_back += 1
            return
        if len(s) > 15 and sum(p.strip() == s.strip() for p in self.parts) >= 1:
            return  # it repeats itself
        self._show(s)

    def _wrong_reasons(self, s: str) -> list[str]:
        """After a look-up: NG reasons it names although nothing it was given contains them."""
        if not self.looked_up:
            return []  # it explains the manual
        bad = []
        for r in self.reasons:
            if r in s:
                s = s.replace(r, " ")  # a shorter reason inside this one does not count again
                if r not in self.given:
                    bad.append(r)
        return bad

    def _show(self, s: str) -> None:
        if self.first_ms is None:
            self.first_ms = round((time.monotonic() - self.t0) * 1000)
        self.parts.append(s)
        self.emit({"type": "text", "text": s})

    def clear(self) -> None:
        self.held_back = 0
        if self.parts:
            self.parts.clear()
            self.first_ms = None
            self.emit({"type": "clear"})

    def text(self) -> str:
        return "".join(self.parts).strip()


def plain_manual(text: str) -> str:
    """The manual without pictures, links and section ids."""
    text = re.sub(r"!\[.*?\]\(.*?\)\n?", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r" \{#[\w-]+\}", "", text)
    text = re.sub(r"(?m)^\|[-| :]+\|\n", "", text)
    return re.sub(r"\n{2,}", "\n", text).strip()


def _fill(text: str, **values: str) -> str:
    for k, v in values.items():
        text = text.replace("{" + k + "}", v)
    return text


__all__ = ["LANGS", "MAX_QUESTION", "Chat", "LlamaError"]
