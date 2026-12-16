"""What the local AI may use: reading commands for worker topics, and, when 設定 → アシスタント allows
it, what a worker does on the screen. It never sees engineer data and has no command for engineer work.

The commands are the ones of the MCP server (:mod:`aikensa.assistant.commands`), run through the same service
(checks, the はい / いいえ question of every operation, log, no logins in answers), but with these fixed
lists: the switches for outside agents do not matter here.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from aikensa.assistant.core import COMMANDS, Caller
from aikensa.assistant.local.numbers import said_numbers

AGENT = "AIKENSA アシスタント"
LOOKUPS = (
    "get_status", "get_production_summary", "get_daily_check", "get_last_result", "get_result",
    "search_results", "count_results", "analyze_ng", "list_parts", "get_current_part",
)  # fmt: skip
# when to use it, for a small model: instead of the description outside agents read
WHEN = {
    "analyze_ng": "WHY something was NG: always use this for the cause or reason of an NG, or a trend. "
    "result_id = one inspection (検査39番 → 39; the last one = the id of last_result in <state>), or "
    "day = all results of a day. Never both.",
    "get_production_summary": "The results of ONE day (今日, 昨日の結果): how many were inspected, "
    "OK / NG / RECHECK, yield, running time, "
    "parts per hour, NG reasons, per part. Not the 日常点検.",
    "count_results": "How many results over SEVERAL days, or per reason / hour / day / pitch / part.",
    "search_results": "A list of stored results (which ones, when, by whom). Not for causes, "
    "totals or the results of a day.",
    "get_result": "Every measured pitch of one stored inspection.",
    "get_last_result": "Every measured pitch of the last inspection.",
    "get_status": "Is everything in order now? What needs attention: daily check, cameras, PLC, parts that "
    "are not ready, NG in a row.",
    "list_parts": "Which parts can be selected here, whether a part exists, why it is not ready.",
}
OPERATIONS = (
    "select_part", "press_inspect", "set_employee_number", "set_ppms", "adjust_finished_count",
    "set_finished_count", "reset_finished_count", "confirm_prompt", "start_daily_check", "measure_gauge",
)  # fmt: skip
_ORDER = "Only when the person tells you to do it now, never for a question. "
WHEN |= {
    "select_part": _ORDER
    + "Change the part to inspect (品番を変えて). part = the number or id the person said, "
    "with the side when they said one (LH, RH). Not for the 日常点検.",
    "press_inspect": _ORDER
    + "Press the 検査 button once (検査して, 検査ボタンを押して). Returns the result.",
    "set_employee_number": _ORDER + "Enter the employee number (社員番号, 検査員). Not the PPMS.",
    "set_ppms": _ORDER + "Enter the PPMS number; null clears it.",
    "adjust_finished_count": _ORDER + "Correct the current count by a difference (OKを1本増やして → ok 1; "
    "OKを1本減らして → ok -1; 不良を1つ追加 → ng 1). No verdict changes.",
    "set_finished_count": _ORDER
    + "Set the current count to a number the person says (OKを20、NGを3にして → ok 20, ng 3).",
    "reset_finished_count": _ORDER + "Set the current count back to 0 (リセットして). Today's count stays.",
    "confirm_prompt": _ORDER
    + "Close the 拘束 / 梱包 prompt, after the person did it (梱包しました、確認して).",
    "start_daily_check": _ORDER
    + "Begin the 日常点検 or go to one of its positions: opens the page and selects "
    "the position. The person puts the gauge there before it is measured. Without a number: position 1 "
    "(日常点検の2番をお願い → 2).",
    "measure_gauge": _ORDER
    + "Measure the gauge at the selected 日常点検 position, when the person says the gauge "
    "is there (測定して). Returns the length and OK / NG.",
}
CALLER = Caller(AGENT, frozenset({"R"}), only=frozenset(LOOKUPS))
OPERATOR = Caller(AGENT, frozenset({"R", "O"}), only=frozenset(LOOKUPS + OPERATIONS))
MAX_CHARS = 6000

# worker pages: the assistant shows a button, the person decides whether to leave the page
PAGES = {
    "dashboard": "/",
    "daily_check": "/daily-check",
    "select_part": "/parts",
    "inspection": "/inspection",
    "results": "/results",
    "manual": "/help?doc=worker",
}
OFFER_PAGE = "offer_page"


def definitions(operate: bool = False) -> list[dict[str, Any]]:
    out = []
    for name in LOOKUPS + (OPERATIONS if operate else ()):
        c = COMMANDS[name]
        out.append(_tool(name, WHEN.get(name, c.description), c.schema()))
    page = {"type": "string", "enum": list(PAGES)}
    out.append(
        _tool(
            OFFER_PAGE,
            "Show a button that opens a page of AIKENSA, when the person wants to see or open a page.",
            {"type": "object", "properties": {"page": page}, "required": ["page"]},
        )
    )
    return out


# asking how, why or what is never an order: the model sometimes wants to act on such a question
_QUESTION = re.compile(
    r"やり方|方法|仕方|手順|どうやって|どうやる|どうすれば|どうしたら|どうすると|なぜ|なんで|どうして|とは|意味|何ですか|って何"
    r"|どこ|いつ(?!も)|どうなる|ても?(?:いい|良い|よい|大丈夫)"
    r"|\bhow\b|\bwhy\b|\bwhat (?:is|are|does|do|happens)\b|\bwhere\b|\bwhen (?:do|should|must)\b|\bmay i\b"
    r"|\bcan i\b|\bshould i\b"
    r"|\bbagaimana\b|\bcara(?:nya)?\b|\bkenapa\b|\bmengapa\b|\bapa (?:itu|arti)|\bapakah\b"
    r"|\bdi mana\b|\bkapan\b|\bbolehkah\b",
    re.I,
)


# a plain order for one of OPERATIONS (to notice when the model only talks about it)
_ORDER_JA = re.compile(
    r"(?:検査(?!結果)|品番|部品|日常点検|測定|社員番号|PPMS|現在数|カウント|リセット|拘束|梱包|左|右|[LR]H"
    r"|(?:OK|NG|不良|良品).*(?:\d|[一二三四五六七八九十]|増|減)).*?"
    r"(?:(?:し|変え|かえ|替え|直し|なおし|始め|はじめ|増やし|減らし|入れ|にし|選ん|スタートし)[てで]"
    r"|開始|お願い(?:します)?)"
    r"(?:ください|下さい|ちょうだい|ね|よ)?[。.!！\s]*$",
    re.I | re.S,
)
_ORDER_OTHER = re.compile(
    r"^\W*(?:please |tolong |ok(?:ay)?,? )?(?:inspect|start|change|switch|set|reset|add|remove|measure|select"
    r"|enter|correct|clear|mulai|ganti|ubah|pilih|tambah|kurangi|masukkan|ukur|periksa|inspeksi|kosongkan|jalankan)\b[^?]*$",
    re.I,
)
# "it was done", as an answer to an order
_CLAIM = re.compile(
    r"(?:しました|ました|完了です)|\b(?:has|have|was|were|is now|i've)\b.{0,30}"
    r"\b(?:changed|set|reset|done|added|started"
    r"|entered|selected|updated|switched)\b|\b(?:sudah|telah|berhasil)\b",
    re.I | re.S,
)


def is_order(question: str) -> bool:
    q = _wide(question).strip()
    return not _QUESTION.search(q) and bool(_ORDER_JA.search(q) or _ORDER_OTHER.search(q))


def claims_done(text: str) -> bool:
    return bool(_CLAIM.search(text))


# "OKを20にして": the new count itself, not a difference
_NEW_COUNT = re.compile(r"\d\s*[本個つ件]?\s*に(?!ち)|\bset\b.*\bto\b|\bto \d|\bmenjadi\b|\bjadi \d", re.I)


def why_not(name: str, args: dict[str, Any], question: str, said: str, part_text: str) -> str | None:
    """What speaks against proposing this operation: the model is told, and no question is shown.

    ``said``: everything the person wrote in this conversation, ``part_text``: id, number and names of the
    part that ``args`` means. Nothing may be proposed that the person did not say: no made-up numbers
    or parts."""
    if _QUESTION.search(question):
        return "the person asked a question and gave no order. Answer the question in words"
    if name in ("set_employee_number", "set_ppms"):
        v = args.get("value")
        if v and _plain(str(v)) not in _plain(said):
            return "the person has not said this number. Ask which number to enter"
    elif name in ("set_finished_count", "adjust_finished_count"):
        if name == "adjust_finished_count" and _NEW_COUNT.search(_wide(question)):
            return "the person said the new count itself, not a difference: use set_finished_count"
        numbers = said_numbers(said)
        for k in ("ok", "ng"):
            v = args.get(k)
            if isinstance(v, int) and v and abs(v) not in numbers:
                return f"the person has not said {abs(v)}. Ask for the number"
    elif name == "select_part" and not _names(part_text, said):
        return "the person has not said which part. Ask for the part number"
    return None


def _wide(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _plain(text: str) -> str:
    return re.sub(r"[\s\-_/・()（）]", "", _wide(text)).lower()


# an order that names nothing but a side: 左に変えて, switch to LH
ONLY_SIDE = re.compile(
    r"^\W*(?:(?:次は?|今度は?|じゃあ|では)[、, ]*)?(?:[LR]H?|左|右)(?:側|用)?(?:の?(?:ほう|方|部品|品番))?"
    r"(?:に|へ|を|で)?\s*(?:変更|切り?替え|変え|かえ|選|して|お願い).{0,12}$"
    r"|^\W*(?:please )?(?:change|switch|set|select|ganti|ubah|pindah|pilih)\b(?: it| the part| part)?"
    r"(?: to| ke)?(?: the)? (?:[LR]H?|left|right|kiri|kanan)(?: side| one)?\W*$",
    re.I,
)


def part_words(question: str) -> tuple[list[str], str | None]:
    """The part numbers (or pieces of one) a person wrote, and the side."""
    text = _wide(question).upper()
    side = "LH" if re.search(r"(?<![A-Z])LH?(?![A-Z])|左|\bLEFT\b|\bKIRI\b", text) else None
    side = "RH" if re.search(r"(?<![A-Z])RH?(?![A-Z])|右|\bRIGHT\b|\bKANAN\b", text) else side
    return [_plain(w) for w in re.findall(r"[A-Z0-9][A-Z0-9_/-]{2,}", text) if re.search(r"\d", w)], side


def _names(part_text: str, said: str) -> bool:
    """Three characters in a row of the part's id, number or names occur in what the person wrote."""
    said = _plain(said)
    return any(
        w[i : i + 3] in said
        for w in map(_plain, part_text.split("\n"))
        for i in range(max(1, len(w) - 2))
        if w
    )


def _tool(name: str, description: str, schema: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": _small(schema)},
    }


def _small(v: Any) -> Any:
    """A schema without the parts that tell the model nothing (it reads every word of it)."""
    if isinstance(v, list):
        return [_small(x) for x in v]
    if not isinstance(v, dict):
        return v
    out = {
        k: ({n: _small(p) for n, p in x.items()} if k == "properties" else _small(x))
        for k, x in v.items()
        if k not in ("title", "default", "additionalProperties", "pattern", "maxLength", "minLength")
    }
    some = [x for x in out.get("anyOf") or [] if x != {"type": "null"}]
    if len(some) == 1:  # "or nothing" = simply not required
        del out["anyOf"]
        out = {**some[0], **out}
    return out


_NOT_MEASURED = {"ja": "測定できず", "en": "not measured", "id": "tidak terukur"}


def to_text(data: Any, lang: str, names: dict[str, str] | None = None) -> str:
    """The answer of a command as the model reads it: without empty values, texts only in its language.
    ``names``: reason code -> its text, so a code never reaches the person."""
    text = json.dumps(_brief(data, lang), ensure_ascii=False, separators=(",", ":"))
    for code, name in (names or {}).items():
        text = text.replace(f'"{code}"', json.dumps(name, ensure_ascii=False))
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + " … (cut: ask for less)"


def _in_words(v: dict[str, Any]) -> dict[str, Any]:
    """NG in a row and NG with the same reason in a row: two numbers a small model mixes up."""
    n, same = v["not_ok_in_a_row"], (v["same_reason_in_a_row"] or {}).get("count", 0)
    v = {k: x for k, x in v.items() if k not in ("not_ok_in_a_row", "same_reason_in_a_row", "or_more")}
    if n:
        v["in_a_row"] = f"{n} results in a row were not OK" + (
            ", all with this reason"
            if n == same > 1
            else f", for different reasons; with this same reason: {same} in a row"
            if n > 1
            else ": only this one, the one before was OK"
        )
    return v


def _both_rates(v: dict[str, Any]) -> dict[str, Any]:
    """The OK rate was once told as the defect rate: both, each under its own name (defect rate as on the
    dashboard: NG / all inspections)."""
    n = v["ok"] + v["ng"] + v.get("recheck", 0)
    rates = {
        "ok_rate_percent (良品率)": v["yield_pct"],
        "ng_rate_percent (不良率)": round(100 * v["ng"] / n, 1) if n else None,
    }
    return {k: x for k, x in v.items() if k != "yield_pct"} | rates


def _brief(v: Any, lang: str) -> Any:
    if isinstance(v, dict):
        if "ja" in v and "en" in v and set(v) <= {"ja", "en", "id", "code"}:
            return v.get(lang) or v["en"] or v["ja"] or v.get("code")
        if "not_ok_in_a_row" in v and "same_reason_in_a_row" in v:
            v = _in_words(v)
        if "yield_pct" in v and "ng" in v:
            v = _both_rates(v)
        return {
            k: _NOT_MEASURED[lang] if x is None else _brief(x, lang)
            for k, x in v.items()
            if x is not None or k == "measured_mm"
        }
    if isinstance(v, (list, tuple)):
        return [_brief(x, lang) for x in v]
    return v
