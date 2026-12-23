"""Conversations with the local AI: what it is given, the look-ups it asks for, and what may be shown.

The whole worker manual and the NG reasons stand in its instructions (``config/assistant/<lang>.md``), so they
stay in its memory and a question is read in a moment. The state of the station comes with each question;
totals and causes do not: it has to look them up. Every sentence goes through the number check
(:mod:`.numbers`) and the check of NG reasons before anybody sees it.

When it may operate (設定 → アシスタント), it proposes a command; the program checks that the person asked
for it (:func:`.tools.why_not`), shows the はい / いいえ question and tells on the screen what became of it.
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
from aikensa.assistant.local.llama import Answer, LlamaError, LlamaServer, Stopped
from aikensa.assistant.local.numbers import Known, Sentences

if TYPE_CHECKING:
    from aikensa.api.deps import AppState

log = logging.getLogger(__name__)

LANGS = ("ja", "en", "id")
MAX_ROUNDS = 3  # times it may look something up; then it has to answer
MAX_ROUNDS_OPERATE = 5  # "change the part to X and inspect it": look the part up, select, inspect
# a small model sometimes goes on after its answer by copying what it was given: the answer ends there
ENDS = ("<worker_manual", "<ng_reasons", "<about", "<state", "<question")
ANSWER_NOW = "(Answer the question now, in words, from what was looked up and the manual. No more look-ups.)"
DO_IT = (
    "(That was an order and you called no tool: nothing was done. "
    "Call the tool now, or ask for what is missing.)"
)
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
_WEEKDAYS = {
    "ja": ("月曜日", "火曜日", "水曜日", "木曜日", "金曜日", "土曜日", "日曜日"),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "id": ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"),
}
# today, yesterday
_DAYS = (
    re.compile(r"今日|本日|\btoday\b|\bhari ini\b", re.I),
    re.compile(r"昨日|\byesterday\b|\bkemarin\b", re.I),
)
# a small model can get stuck: the same few words again and again
_STUCK = re.compile(r"(.{1,40}?)\1{7,}$", re.S)
# the offer of help it would put under every answer
_OFFER = re.compile(
    r"^\s*(?:また|他に|ほかに)?(?:も)?何か(?:他に|ほかに)?.{0,12}(?:お手伝い|お困り|ご質問|分からないこと|わからないこと)"
    r".{0,12}(?:あれば|ありましたら).{0,12}(?:おっしゃって|聞いて|お声|お尋ね|お知らせ|教えて).{0,10}[！!。]\s*$"
    r"|^\s*(?:(?:他に|ほかに)?(?:も)?何か(?:他に|ほかに)?.{0,12}(?:お手伝い|お困り|ご質問).{0,24}"
    r"|(?:is there )?any(?:thing| part)\b.{0,70}(?:help|know|like|check)\b.{0,60}"
    r"|is there (?:anything|a specific part)\b.{0,90}"
    r"|(?:apakah )?ada (?:yang|lagi yang|hal lain yang) (?:bisa|ingin|perlu)\b.{0,80})[?？。]\s*$",
    re.I | re.S,
)
# a look-up the model wrote as text instead of asking for it
_MARKUP = re.compile(r"</?(?:tool_call|tool_response|function|parameter|think)\b[^>\n]*>?", re.I)


_SPOKEN = {
    "ja": "(声での会話。聞き間違いがあるかもしれない。答えは短く1〜3文、箇条書きなし。)",
    "en": "(Spoken; words may be misheard. Keep the answer to 1 to 3 short sentences, no lists.)",
    "id": "(Lisan; mungkin ada yang salah dengar. Jawab singkat, 1 sampai 3 kalimat, tanpa daftar.)",
}
# after a いいえ the program answers, not the model
_NOT_DONE = {
    "declined": {
        "ja": "分かりました。実行しません。",
        "en": "All right, I will not do it.",
        "id": "Baik, tidak saya lakukan.",
    },
    "expired": {
        "ja": "返事がなかったので、実行していません。",
        "en": "Nobody answered, so nothing was done.",
        "id": "Tidak ada jawaban, jadi tidak dilakukan.",
    },
    "pending": {
        "ja": "ほかの質問が画面に出ています。それに答えてから、もう一度言ってください。",
        "en": "Another question is open on the screen. Answer it first, then tell me again.",
        "id": "Ada pertanyaan lain di layar. Jawab dulu, lalu katakan lagi.",
    },
    "claimed": {
        "ja": "すみません、まだ実行していません。もう一度はっきり言ってください。",
        "en": "Sorry, nothing was done yet. Please tell me once more.",
        "id": "Maaf, belum dilakukan. Tolong katakan sekali lagi.",
    },
    "off": {"ja": "実行していません。", "en": "It was not done.", "id": "Tidak dilakukan."},
}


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
    # one list of messages per question: the last one with its state and look-ups, the older ones only
    # question and answer, so many of them fit
    turns: list[list[dict[str, Any]]] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)  # what the person wrote, per turn
    known: list[str] = field(default_factory=list)  # what was given so far, per turn (for the number check)
    tokens: int = 0  # of the last prompt + answer
    used: float = field(default_factory=time.monotonic)

    def shorten(self) -> None:
        """Keep only question and answer of the last turn, without its state and look-ups."""
        if self.turns:
            old = self.turns[-1]
            self.turns[-1] = [{"role": "user", "content": self.questions[-1]}, old[-1]]
            self.tokens -= _word_pieces([old]) - _word_pieces(self.turns[-1:])

    def forget(self, n: int) -> None:
        """Forget the ``n`` oldest questions."""
        self.tokens -= _word_pieces(self.turns[:n])
        del self.turns[:n], self.known[:n], self.questions[:n]


def _word_pieces(turns: list[list[dict[str, Any]]]) -> int:
    """At least so many (the true number is higher: it never counts on room that is not there)."""
    return sum(len(str(m["content"])) for turn in turns for m in turn) // 3


class Chat:
    def __init__(self, state: AppState, answer_tokens: int, thinking_tokens: int) -> None:
        self.state = state
        self.answer_tokens, self.thinking_tokens = answer_tokens, thinking_tokens
        self._prompts: dict[tuple[str, bool], tuple[tuple[float, ...], Prompt]] = {}
        self._talks: dict[str, Conversation] = {}

    # -- what it is given --------------------------------------------------------------------------
    def prompt(self, lang: str, operate: bool = False) -> Prompt:
        paths = self.state.runtime.paths
        files = (
            paths.assistant_dir / f"{lang}.md",
            paths.manual_dir / f"worker.{lang}.md",
            paths.reasons_file,
        )
        stamp = tuple(f.stat().st_mtime for f in files)
        hit = self._prompts.get((lang, operate))
        if hit and hit[0] == stamp:
            return hit[1]
        # rules, reminder, the engineer sentence, then both texts about operating: cannot / can
        sections = [x.strip() for x in re.split(r"(?m)^---\s*$", files[0].read_text(encoding="utf-8"))]
        rules, reminder, engineer = sections[:3]
        rule_2, remind_2 = sections[5:7] if operate else sections[3:5]
        rules, reminder = _fill(rules, operating=rule_2), _fill(reminder, operating=remind_2)
        about = m.group(1) if (m := re.search(r"<about>\n(.*?)</about>", rules, re.S)) else ""
        manual = plain_manual(files[1].read_text(encoding="utf-8"))
        cat = self.state.runtime.inspector.library.reasons
        texts = {code: cat.text(code) for code in cat.reasons} if cat else {}
        names = {code: t for code, x in texts.items() if (t := x.get(lang) or x.get("en"))}
        reasons = "\n".join(f"- {t}" for t in names.values())
        out = Prompt(
            system=_fill(rules, manual=manual, reasons=reasons, engineer=engineer),
            reminder=_fill(reminder, engineer=engineer),
            known=Known(f"{manual}\n{reasons}\n{about}"),
            names=names,
        )
        self._prompts[lang, operate] = (stamp, out)
        return out

    def station_state(self, page: str | None, lang: str) -> dict[str, Any]:
        """What the person sees on the screen now. Causes and other days must be looked up."""
        now = datetime.now()
        s = self.state.runtime.production.status()
        part, last = s["part"], self.last_result()
        c = s["counters"]
        name = part["name"] if part else None
        state = {
            "now": f"{now:%Y-%m-%d %H:%M} ({_WEEKDAYS[lang][now.weekday()]})",
            "yesterday": (now - timedelta(days=1)).strftime("%Y-%m-%d"),
            "open_page": page,
            "inspection": {"no_part": "no part selected", "busy": "inspecting"}.get(s["state"], s["state"]),
            "part": part
            and {"number": part["part_number"], "side": part.get("side"), "name": tools._brief(name, lang)},
            "employee_number": s["operator"]["inspector_id"] or "not entered",
            "ppms": s["operator"]["ppms"] or "not entered",
            # both, with their names: with one of them the model takes it for the other
            "inspected_today_this_part": c and _today(c["today"]),
            "current_count_since_reset_this_part": c and _counts(c["lot"]),
            "last_result": last and {**last, "reason": tools._brief(last["reason"], lang)},
        }
        if s["layout"]:  # several parts with one press
            self._add_layout(state, s["layout"], lang)
        return state

    @staticmethod
    def _add_layout(state: dict[str, Any], layout: dict[str, Any], lang: str) -> None:
        last = {r["no"]: r["state"] for r in (layout["last"] or {}).get("positions", [])}
        used = [p for p in layout["positions"] if p["enabled"]]
        state["inspection_layout"] = {
            "name": tools._brief(layout["name"], lang),
            "positions": len(used),
            "last_result_of_each_position": {f"P{p['no']}": last.get(p["no"]) or "none yet" for p in used},
        }
        if len(layout["parts"]) > 1:  # each part number has its own lot number and count
            for k in ("part", "ppms", "inspected_today_this_part", "current_count_since_reset_this_part"):
                del state[k]
            state["parts"] = [
                {
                    "number": p["part_number"],
                    "side": p.get("side"),
                    "ppms": p["ppms"] or "not entered",
                    "inspected_today": _today(p["counters"]["today"]),
                    "current_count_since_reset": _counts(p["counters"]["lot"]),
                }
                for p in layout["parts"]
            ]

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
        self, server: LlamaServer, lang: str, stop: threading.Event, use_tools: bool, operate: bool = False
    ) -> None:
        """Read the manual once, so the first question is as quick as the others."""
        system = self.prompt(lang, operate).system
        body = [{"role": "system", "content": system}, {"role": "user", "content": "."}]
        defs = tools.definitions(operate) if use_tools else None
        for _ in server.ask(body, Answer(), stop, defs, max_tokens=1):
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
        operate: bool = False,
        spoken: bool = False,
    ) -> dict[str, Any]:
        """Answers one question; everything to show goes through ``emit``. ``think``: True = think first,
        None = only when the question asks for a reason. ``operate``: it may propose operations.
        ``spoken``: the answer is read aloud."""
        t0 = time.monotonic()
        operate = operate and use_tools
        prompt, talk = self.prompt(lang, operate), self.talk(cid, lang)
        defs = tools.definitions(operate) if use_tools else None
        rounds = MAX_ROUNDS_OPERATE if operate else MAX_ROUNDS
        said = "\n".join([*talk.questions, question])
        ops = _Operations(self, lang, page, question, said, run, emit) if operate else None
        state = json.dumps(self.station_state(page, lang), ensure_ascii=False)
        user = f"<state>{state}</state>\n<question>{question}</question>\n{prompt.reminder}"
        if spoken:
            user = user.replace(
                prompt.reminder, f"{_SPOKEN[lang]}\n{prompt.reminder}"
            )  # the orders come last
        turn: list[dict[str, Any]] = [{"role": "user", "content": user}]
        given = f"{state}\n{question}"
        self._make_room(talk, server.context, len(user), bool(think) or bool(_WHY[lang].search(question)))
        known = prompt.known.copy()
        for text in talk.known:
            known.add(text)
        known.add(given)
        show = _Screen(known, prompt.reasons, emit, t0)
        show.given = "\n".join([*talk.known, given])
        order = ops is not None and tools.is_order(question)
        # a reason: look up first without thinking, then think about what was found
        why = think is None and bool(_WHY[lang].search(question))
        looked, out = 0, Answer()
        asked: set[tuple[str, str]] = set()

        def look_up(call: dict[str, Any]) -> None:
            nonlocal looked, given
            if ops is not None and call["name"] in tools.OPERATIONS:
                text = ops.do(call, prompt.names)
            elif (key := (call["name"], call["arguments"])) in asked:
                text = "error: this was looked up already, the result stands above. Answer the question now"
            else:
                asked.add(key)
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
            n, last, told = 0 if named is None else 1, False, False
            while True:
                if last := last or n >= rounds:  # or nothing came out: now it has to say something
                    show.clear()
                    turn.append({"role": "user", "content": ANSWER_NOW})
                now_think = not last and (bool(think) or (why and n > 0))
                emit({"type": "state", "state": "thinking" if now_think else "reading"})
                out = Answer()
                # an order: what it says is shown only when it is known whether a tool was called
                show.hold = order and ops is not None and not ops.called
                messages = [{"role": "system", "content": prompt.system}]
                for old in talk.turns:
                    messages += old
                for kind, piece in server.ask(
                    messages + turn,
                    out,
                    stop,
                    defs,
                    think=now_think,
                    max_tokens=self.answer_tokens,
                    may_call=not last,
                    ends=ENDS,
                ):
                    if kind == "text" and not show.feed(piece):
                        log.info("answer ended: it repeats itself")
                        break
                show.flush()
                idle = ops is not None and not (out.calls or ops.called)
                if idle and not (last or told) and (order or _only_announced(show.text())):
                    told = True
                    turn += [_said(show.text()), {"role": "user", "content": DO_IT}]
                    show.clear()
                    continue
                if idle and order and tools.claims_done(show.text()):
                    log.info("answer held back: it says that something was done")
                    show.say(_NOT_DONE["claimed"][lang])
                show.release()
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
                if stop.is_set():
                    raise Stopped("stopped")
                if ops is not None and ops.over:  # いいえ: nothing more to say, and no second attempt
                    show.say(_NOT_DONE.get(ops.why_over, _NOT_DONE["off"])[lang])
                    break
        finally:
            shown = show.text()
            if shown:  # also a stopped answer stays part of the conversation
                turn.append(_said(shown))
                talk.tokens = out.prompt_tokens + out.answer_tokens
                talk.shorten()
                talk.turns.append(turn)
                talk.known.append(given)
                talk.questions.append(question)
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
        """Before the reading memory is full: first drop what was looked up for the last question, then
        forget the oldest questions (half of them at once, because everything after the gap has to be read
        again). The last question and its answer always stay: the next one may continue them."""
        need = chars + self.answer_tokens + TOOL_RESERVE + (self.thinking_tokens if think else 0)
        if talk.tokens + need > context:
            talk.shorten()
        if talk.tokens + need > context and (n := len(talk.turns) // 2):
            log.info("conversation too long: %d of %d questions forgotten", n, len(talk.turns))
            talk.forget(n)


def which_result(question: str, lang: str, why: bool, last: dict[str, Any] | None) -> int | None:
    """The stored inspection a question "why is it NG" is about: the number it names, else the last one."""
    if not why:
        return None
    if m := _RESULT_NO[lang].search(question):
        return int(next(g for g in m.groups() if g))
    if last and last["verdict"] != "OK" and _NG.search(question) and not _PERIOD.search(question):
        return int(last["id"])
    return None


def _only_announced(text: str) -> bool:
    """ "Let me select it:" and then nothing."""
    return text[-1:] in (":", "：")


def _said(text: str) -> dict[str, Any]:
    return {"role": "assistant", "content": text}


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


def _inputs(call: dict[str, Any]) -> dict[str, Any]:
    args = json.loads(call["arguments"] or "{}")
    if not isinstance(args, dict):
        raise ValueError("not an object")
    return args


class _Operations:
    """The operations of one question. After a いいえ, or when nobody answered, no other one is proposed."""

    def __init__(
        self, chat: Chat, lang: str, page: str | None, question: str, said: str, run: Run, emit: Emit
    ) -> None:
        self.chat, self.lang, self.page = chat, lang, page
        self.question, self.said, self.run, self.emit = question, said, run, emit
        self.over = False
        self.why_over = ""
        self.done: set[str] = set()
        self.called = False  # any operation asked for, also a refused one

    def do(self, call: dict[str, Any], names: dict[str, str]) -> str:
        from aikensa.assistant.core import CommandError

        name = call["name"]
        self.called = True
        try:
            args = _inputs(call)
        except ValueError as exc:
            return f"error: the inputs are not valid JSON ({exc})"
        if name in ("select_part", "press_inspect", "measure_gauge") and name in self.done:
            return "not done: this was already done once for this order. Say what came out"
        if name == "select_part" and (other := self._other_side()):
            args = {"part": other}
        if name == "set_ppms" and not args.get("value"):
            args = {"value": None}
        if self.over:
            return "not done: the person did not agree to the operation before. Do not propose another one"
        part = self._part_text(str(args.get("part") or "")) if name == "select_part" else ""
        why = tools.why_not(name, args, self.question, self.said, part)
        if not why and name == "select_part":
            why = self._several(str(args.get("part") or ""))
        if why:
            log.info("operation %s not proposed: %s", name, why)
            return f"not done: {why}"
        self.emit({"type": "state", "state": "asking"})
        try:
            data = self.run(name, args)
        except CommandError as exc:
            self.over = exc.code in ("declined", "expired", "stopped", "off", "pending")
            self.why_over = exc.code
            self.emit({"type": "operated", "command": name, "result": exc.code})
            more = f" {tools.to_text(exc.data, self.lang, names)}" if exc.data else ""
            return f"NOT DONE ({exc.code}): {exc.message}{more}"
        self.done.add(name)
        self.emit({"type": "operated", "command": name, "result": "done"})
        if name in ("select_part", "press_inspect", "confirm_prompt") and self.page != "inspection":
            self.emit({"type": "page", "page": "inspection", "path": tools.PAGES["inspection"]})
        return f"DONE, the person agreed: {tools.to_text(data, self.lang, names)}"

    def _several(self, part: str) -> str | None:
        """Several parts fit what the person wrote now: they have to say which one, the model may not pick."""
        from aikensa.assistant.commands.common import labels_of, norm, side_of

        words, side = tools.part_words(self.question)
        rows = [i for i in self.chat.state.runtime.inspector.library.infos() if i.kind == "part"]
        if not words or any(norm(i.id) in norm(self.question) for i in rows if "/" in i.id):
            return None
        fit = [
            i
            for i in rows
            if all(w in tools._plain(i.id) or w in tools._plain(i.part_number) for w in words)
            and (side is None or side_of(i) == side)
        ]
        exact = [i for i in fit if norm(i.part_number) in words] if side is None else []
        fit = exact or fit
        if len(fit) < 2:
            return None
        return "several parts fit. Ask which one: " + " / ".join(labels_of(i, self.lang) for i in fit[:8])

    def _other_side(self) -> str | None:
        """ "LHに変えて": the other side of the part selected now, when its file has exactly one."""
        from aikensa.assistant.commands.common import file_id, side_of

        words, side = tools.part_words(self.question)
        runtime = self.chat.state.runtime
        rows = {i.id: i for i in runtime.inspector.library.infos()}
        now = rows.get(runtime.production.part or "")
        if words or side is None or now is None or side_of(now) == side:
            return None
        fit = [i.id for i in rows.values() if file_id(i) == file_id(now) and side_of(i) == side]
        return fit[0] if len(fit) == 1 and tools.ONLY_SIDE.search(self.question) else None

    def _part_text(self, part: str) -> str:
        """Id, number and names of the part it means; its side too when only the side changes."""
        from aikensa.assistant.commands.common import file_id, norm, side_of

        runtime = self.chat.state.runtime
        rows = {i.id: i for i in runtime.inspector.library.infos()}
        now = rows.get(runtime.production.part or "")
        out = [part]
        for i in rows.values():
            if norm(part) in (norm(i.id), norm(i.part_number)):
                out += [i.id, i.part_number, *(n for n in i.name.values() if n)]
                side = side_of(i)
                if side and now and file_id(now) == file_id(i):
                    out += [side, {"LH": "左", "RH": "右"}.get(side, side)]
        return "\n".join(out)


def _look_up(
    call: dict[str, Any], lang: str, run: Run, emit: Emit, question: str, names: dict[str, str]
) -> str:
    """Run one command the model asked for; also an error is an answer it can explain."""
    from aikensa.assistant.core import CommandError

    name = call["name"]
    try:
        args = _inputs(call)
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
        self.markup = False  # inside a look-up written as text: its inputs are no answer
        self.parts: list[str] = []
        self.repeated = 0  # sentences it said before
        self.hold = False  # keep the sentences until release()
        self.held_back = 0
        self.first_ms: int | None = None

    def feed(self, piece: str) -> bool:
        """False: it is stuck, nothing more is worth waiting for."""
        for s in self.cut.feed(piece):
            self._sentence(s)
        if self.repeated >= 3:
            return False
        if m := _STUCK.search(self.cut.rest[-400:]):
            if not m.group(1).strip():
                return True
            self.cut.rest = ""
            return False
        return True

    def flush(self) -> None:
        self._sentence(self.cut.flush())

    def _sentence(self, s: str) -> None:
        s = re.sub(r"\*\*|`|^#+ |^\s*(?:NOT )?DONE\b[.:,!]*\s*", "", s, flags=re.M)
        if self.markup or _MARKUP.search(s):
            if m := re.search(r"<(/?)(?:tool_call|tool_response|function|think)\b", s):
                self.markup = not m.group(1) and not re.search(r"</(?:tool_call|tool_response|think)", s)
            log.info("sentence held back: a look-up written as text")
            self.held_back += 1
            return
        if _OFFER.match(s):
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
        if sum(p.strip() == s.strip() for p in self.parts) >= (1 if len(s) > 15 else 2):
            self.repeated += 1
            return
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
        if not self.hold:
            self.emit({"type": "text", "text": s})

    def release(self) -> None:
        if self.hold:
            self.hold = False
            for s in self.parts:
                self.emit({"type": "text", "text": s})

    def say(self, text: str) -> None:
        """A sentence of the program itself."""
        self.clear()
        self._show(text)

    def clear(self) -> None:
        self.held_back = 0
        self.markup = False
        if self.parts:
            self.parts.clear()
            self.first_ms = None
            if not self.hold:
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
