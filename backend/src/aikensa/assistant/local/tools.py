"""What the local AI may look up: reading commands for worker topics, nothing else.

It cannot operate anything, change anything or see engineer data in this phase. The commands are the ones of
the MCP server (:mod:`aikensa.assistant.commands`), run through the same service (checks, log, no logins in
answers), but with this fixed list: the switches for outside agents do not matter here.
"""

from __future__ import annotations

import json
from typing import Any

from aikensa.assistant.core import COMMANDS, Caller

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
CALLER = Caller(AGENT, frozenset({"R"}), only=frozenset(LOOKUPS))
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


def definitions() -> list[dict[str, Any]]:
    out = []
    for name in LOOKUPS:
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
