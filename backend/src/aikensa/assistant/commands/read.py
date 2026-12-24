"""Areas A-G: what a worker can see (docs/ASSISTANT_PLAN.md §5.3). Nothing here changes anything."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal
from urllib.parse import urlencode

from pydantic import Field

from aikensa.api.routes.daily_check import daily_check
from aikensa.api.routes.production import _live_plan, results_of_kind
from aikensa.assistant import analyze
from aikensa.assistant.commands.common import (
    TOLERANCE_NOTE,
    Lang,
    file_id,
    find_part,
    find_reason,
    infos,
    need_part,
    need_reason,
    no_paths,
    norm,
    part_brief,
    part_ok,
    part_problems,
    pitch_table,
    production,
    reason,
    side_of,
    small_jpeg,
)
from aikensa.assistant.core import CommandError, Ctx, Inputs, NoInputs, Result, command
from aikensa.assistant.manual import NG_REPEATS, Section
from aikensa.engine.library import RecipeInfo
from aikensa.results.images import resolve
from aikensa.runtime.setup_status import part_status

_DAY = r"^\d{4}-\d{2}-\d{2}$"
MAX_ROWS = 20_000  # results read for counts; more = "truncated"


# -- A. knowledge and guide ----------------------------------------------------------------------
class SearchManual(Inputs):
    question: str = Field(min_length=1, max_length=300)
    language: Lang = Field("ja", description="Language of the manual and of the question")
    limit: int = Field(3, ge=1, le=8)


def _section(s: Section, cut: int | None = None) -> dict[str, Any]:
    text = s.text if cut is None or len(s.text) <= cut else s.text[:cut] + " …"
    return {"section": s.id or s.chapter, "manual": s.doc, "title": s.title, "link": s.link, "text": text}


@command("knowledge", "R")
def search_manual(ctx: Ctx, p: SearchManual) -> dict[str, Any]:
    """Search the AIKENSA manual (worker and engineer manual, 取扱説明書). Returns the best sections with
    their text. Use it before explaining how something works."""
    hits = ctx.service.manual.search(p.question, p.language, p.limit)
    return {"sections": [_section(s, 2500) for s in hits]}


class ReadSection(Inputs):
    section: str = Field(description="Section id, e.g. 'daily-check' (from search_manual)")
    manual: Literal["worker", "engineer"] | None = None
    language: Lang = "ja"


@command("knowledge", "R")
def read_manual_section(ctx: Ctx, p: ReadSection) -> dict[str, Any]:
    """Read one full section of the manual; a chapter comes with its sub-sections."""
    s = ctx.service.manual.section(p.section.lstrip("#"), p.language, p.manual)
    if s is None:
        raise CommandError(
            "not_found", f"no section '{p.section}'", sections=ctx.service.manual.ids(p.language)
        )
    return _section(s)


class ExplainReason(Inputs):
    reason: str = Field(min_length=1, max_length=120, description="NG reason code or its text")
    language: Lang = "ja"


@command("knowledge", "R")
def explain_reason(ctx: Ctx, p: ExplainReason) -> dict[str, Any]:
    """What an NG / RECHECK reason means and what a worker does about it (from the worker manual)."""
    r = reason(ctx, need_reason(ctx, p.reason)) or {}
    manual = ctx.service.manual
    row = manual.reason_row(r.get("ja") or "", p.language)
    again = manual.section(NG_REPEATS, p.language, "worker")
    return {
        "reason": r,
        "manual_says": row[1] if row else None,  # the table row: meaning, or cause and what to do
        "section": row[0].id if row else None,
        "if_it_keeps_coming": again.text if again else None,
    }


def layout_view(s: dict[str, Any]) -> dict[str, Any]:
    """The selected inspection layout: several parts inspected with one press."""
    last = {r["no"]: r["state"] for r in (s["last"] or {}).get("positions", [])}
    return {
        "name": s["name"],
        "positions": [
            {"position": p["no"], "part": p["part"], "inspected": p["enabled"], "last": last.get(p["no"])}
            for p in s["positions"]
        ],
        "counts": {p["id"]: p["counters"] for p in s["parts"]},
        "ppms": {p["id"]: p["ppms"] for p in s["parts"]},
    }


@command("knowledge", "R")
def get_screen_context(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """Which page is open on the AIKENSA screen now, and the part selected for inspection."""
    prod = production(ctx)
    out: dict[str, Any] = {"screen": ctx.service.screen, "current_part": prod.part}
    if prod.layout is not None:
        out["layout"] = layout_view(prod.status()["layout"])
    return out


PAGES: dict[str, str] = {
    "dashboard": "/",
    "daily_check": "/daily-check",
    "select_part": "/parts",
    "inspection": "/inspection",
    "results": "/results",
    "setup": "/engineering/setup",
    "part_editor": "/engineering/parts",
    "layouts": "/engineering/layouts",
    "models": "/engineering/models",
    "detection": "/engineering/detection",
    "acquisition": "/engineering/acquisition",
    "calibration": "/engineering/calibration",
    "io": "/io",
    "settings": "/settings",
    "system": "/system",
    "manual": "/help",
}
TABS: dict[str, tuple[str, tuple[str, ...]]] = {  # page -> (query key, values)
    "settings": (
        "tab",
        (
            "pc",
            "cameras",
            "image",
            "plc",
            "display",
            "metrics",
            "storage",
            "share",
            "mysql",
            "updates",
            "sam",
            "assistant",
            "agents",
            "lock",
        ),
    ),
    "part_editor": ("ptab", ("basic", "area", "clips", "detect")),
    "manual": ("doc", ("worker", "engineer")),
}


class ShowPage(Inputs):
    page: Literal[
        "dashboard", "daily_check", "select_part", "inspection", "results", "setup", "part_editor", "layouts",
        "models", "detection", "acquisition", "calibration", "io", "settings", "system", "manual",
    ]  # fmt: skip
    tab: str | None = Field(
        None, description="; ".join(f"{page}: {', '.join(v)}" for page, (_, v) in TABS.items())
    )
    section: str | None = Field(None, pattern=r"^[\w-]+$", description="manual: section id to scroll to")
    part: str | None = Field(None, description="part_editor: part id or number to open")


@command("knowledge", "R")
def show_page(ctx: Ctx, p: ShowPage) -> dict[str, Any]:
    """Open a page on the AIKENSA screen, for example to show a person where something is. It only
    navigates; text typed on the page before and not saved is lost."""
    q: dict[str, str] = {}
    if p.tab is not None:
        key, values = TABS.get(p.page, ("", ()))
        if p.tab not in values:
            raise CommandError("bad_value", f"page {p.page} has no tab '{p.tab}' (has: {', '.join(values)})")
        q[key] = p.tab
    if p.part is not None:
        if p.page != "part_editor":
            raise CommandError("bad_value", "part is only for the page part_editor")
        q["part"] = find_part(ctx, p.part).id
    if p.section and p.page != "manual":
        raise CommandError("bad_value", "section is only for the page manual")
    path = PAGES[p.page] + (f"?{urlencode(q)}" if q else "") + (f"#{p.section}" if p.section else "")
    ctx.state.bus.publish("assistant.show_page", path=path)
    return {"opened": path}


# -- B. dashboard --------------------------------------------------------------------------------
def ng_in_a_row(ctx: Ctx) -> dict[str, Any]:
    """Counted back from the newest production result, over every part."""
    limit = 200
    rows = ctx.state.runtime.results.recent(limit, **results_of_kind(ctx.state, "production"))
    out = analyze.streak(rows, limited=len(rows) == limit)
    if out["same_reason_in_a_row"]:
        out["same_reason_in_a_row"]["reason"] = reason(ctx, out["same_reason_in_a_row"]["reason"])
    return out


def _attention(ctx: Ctx, run: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    day = daily_view(ctx)
    if not day["done_today"]:
        left = [x["position"] for x in day["positions"] if (x["today"] or {}).get("status") != "OK"]
        where = ", ".join(map(str, left))
        text = day["problem"] or f"today's 日常点検 is not done: position {where} not OK yet"
        out.append({"what": "daily_check_not_done", "text": text})
    known = infos(ctx)
    rows = [r for r in part_status(ctx.state.runtime) if r["enabled"] and not r["draft"] and not part_ok(r)]
    if rows:
        names = [{"id": r["recipe_id"], "name": known[r["recipe_id"]].name} for r in rows]
        out.append(
            {
                "what": "parts_not_ready",
                "text": f"{len(rows)} part(s) cannot be inspected; get_model_status says why",
                "count": len(rows),
                "parts": names[:10],
            }
        )
    if run["not_ok_in_a_row"] >= 2:
        n = f"{run['not_ok_in_a_row']}{' or more' if run['or_more'] else ''}"
        text = f"the last {n} production results are not OK, since {run['not_ok_since']['ts']}"
        out.append({"what": "ng_in_a_row", "text": text})
    return out


@command("dashboard", "R")
def get_status(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """State of the station: what needs attention first (daily check, parts that are not ready, NG in a row,
    cameras, PLC), then cameras, PLC connection and MySQL transfer."""
    s = ctx.state.runtime.status()
    io = s["io"]
    my = ctx.state.runtime.mysql_status()
    run = ng_in_a_row(ctx)
    attention = _attention(ctx, run)
    if bad := [c["camera_id"] for c in s["cameras"] if c.get("state") != "running"]:
        attention.append({"what": "camera_not_running", "text": f"not running: {', '.join(bad)}"})
    if io is not None and not io.get("connected"):
        attention.append({"what": "plc_not_connected", "text": "the PLC button does not work"})
    if my["state"] == "error":
        attention.append({"what": "mysql_error", "text": "results wait on this PC until MySQL answers"})
    return {
        "attention": attention,
        "ng_in_a_row": run,
        "station": s["station"],
        "running": s["running"],
        "inspection": s["production"],
        "cameras": [
            {k: c.get(k) for k in ("camera_id", "state", "fps", "width", "height", "last_error")}
            for c in s["cameras"]
        ],
        "plc": None if io is None else {k: io.get(k) for k in ("connected", "last_error")},
        "mysql": {"state": my["state"], "waiting_to_be_sent": my["pending"]},
        "camera_problems": s["camera_problems"],
        "commands_switched_off": ctx.service.off_note(ctx.caller),
    }


class Day(Inputs):
    day: str | None = Field(None, pattern=_DAY, description="YYYY-MM-DD; default today")


@command("dashboard", "R")
def get_production_summary(ctx: Ctx, p: Day) -> dict[str, Any]:
    """Production of one day, the same numbers as the dashboard: OK / NG / RECHECK, yield, running time, parts
    per hour, NG reasons, per part. 日常点検 measurements are not production and stand apart."""
    try:
        d = date.fromisoformat(p.day) if p.day else None
    except ValueError as exc:
        raise CommandError("bad_value", str(exc)) from None
    out = ctx.state.runtime.production_summary(d)
    out["hours"] = [h for h in out["hours"] if h["ok"] or h["ng"] or h["recheck"]]  # only hours with results
    check = {k: v for k, v in out.pop("daily_check").items() if k != "done"}  # "done" = measured, OK or not
    n = check["ok"] + check["ng"] + check["recheck"]
    out["daily_check_not_counted"] = {"measurements": n, **check}
    return out


class Count(Inputs):
    count: int = Field(20, ge=1, le=200)


@command("dashboard", "R")
def get_recent_events(ctx: Ctx, p: Count) -> dict[str, Any]:
    """The last events of the station (inspections, camera and PLC changes, problems), oldest first."""
    return {
        "events": [
            {"ts": datetime.fromtimestamp(e.ts).isoformat(timespec="seconds"), "type": e.type, "data": e.data}
            for e in ctx.state.bus.recent(p.count)
        ]
    }


# -- C. select part ------------------------------------------------------------------------------
class ListParts(Inputs):
    search: str | None = Field(None, description="Part of the number, name or vehicle; several words = all")
    side: Literal["LH", "RH"] | None = None


@command("select", "R")
def list_parts(ctx: Ctx, p: ListParts) -> dict[str, Any]:
    """Parts that can be selected for inspection on this station, whether they are ready, and if not, why."""
    status = {r["recipe_id"]: r for r in part_status(ctx.state.runtime)}
    words = [norm(w) for w in (p.search or "").split()]
    out = []
    for i in infos(ctx).values():
        if i.kind != "part" or i.status == "draft" or not production(ctx).enabled(i.id):
            continue
        d = i.to_json()
        keys = ("id", "part_number", "display_number", "vehicle_code", "vehicle", "customer")
        hay = norm(" ".join(str(x or "") for x in (*(d.get(k) for k in keys), *i.name.values())))
        if all(w in hay for w in words) and (p.side in (None, side_of(i))):
            row = status.get(i.id)
            ok = row is not None and part_ok(row)
            why = no_paths(ctx, "; ".join(part_problems(row))) if row and not ok else None
            out.append({**part_brief(i), "ready": ok, "problem": why})
    return {"count": len(out), "not_ready": sum(not x["ready"] for x in out), "parts": out}


@command("select", "R")
def get_current_part(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """The part selected for inspection, with its nominal pitches and tolerances."""
    part = production(ctx).status()["part"]
    if part is None:
        return {"part": None}
    out = {k: v for k, v in part.items() if k not in ("profile", "result_hold_s", "pitch")}
    return {"part": {**out, "pitches": pitch_table(part.get("pitch")), "pitch_note": TOLERANCE_NOTE}}


# -- D. inspection -------------------------------------------------------------------------------
def result_view(ctx: Ctx, r: dict[str, Any], brief: bool = False) -> dict[str, Any]:
    """One result as an agent sees it: verdict, reason, every pitch (``brief``: only the ones out of
    tolerance)."""
    out = {k: r.get(k) for k in ("id", "ts", "recipe_id", "part_number", "status")}
    out["reason"] = reason(ctx, r.get("reason"))
    table = analyze.pitches(r.get("measurements"))
    if brief:
        out["pitches_out_of_tolerance"] = [x for x in table if x["ok"] is False]
        out["pitch_count"] = {
            "ok": sum(x["ok"] is True for x in table),
            "out_of_tolerance": sum(x["ok"] is False for x in table),
            "not_measured_or_not_judged": sum(x["ok"] is None for x in table),
        }
    else:  # without the two that mean nothing for this pitch (not measured / within tolerance)
        out["pitches"] = [
            {k: v for k, v in x.items() if v is not None or k not in ("difference_mm", "over_by_mm")}
            for x in table
        ]
    if note := analyze.pitch_note(r.get("measurements")):
        out["pitch_note"] = note
    for k in ("inspector_id", "ppms", "input_status", "trigger", "duration_ms"):
        if k in r:
            out[k] = r[k]
    return out


@command("inspection", "R")
def get_inspection_state(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """State of the inspection screen: ready or running, part, counts (lot = the finished count on the
    screen), employee number, PPMS, timer, and the bundle / packing prompt of the last result."""
    s = production(ctx).status()
    last = s["last"]
    several = (
        s["layout"] is not None and len(s["layout"]["parts"]) > 1
    )  # each part has its own count and PPMS
    return {
        "state": s["state"],
        "part": s["part"]["id"] if s["part"] else None,
        **({"layout": layout_view(s["layout"])} if s["layout"] else {}),
        "employee_number": s["operator"]["inspector_id"],
        **({} if several else {"ppms": s["operator"]["ppms"], "counts": s["counters"]}),
        "timer": s["timer"],
        "last_result": None if last is None else {k: last[k] for k in ("id", "ts", "status", "prompt")},
    }


def no_last_result(ctx: Ctx) -> CommandError:
    """The screen starts empty when a part is selected; older results are still stored."""
    msg = "no result yet since the part was selected"
    rows = ctx.state.runtime.results.recent(1)
    if not rows:
        return CommandError("no_result", msg + "; no result is stored on this PC either")
    r = {k: rows[0][k] for k in ("id", "ts", "recipe_id", "status", "reason")}
    return CommandError(
        "no_result", f"{msg}. The newest stored result is {r['id']}: use get_result", newest_stored=r
    )


@command("inspection", "R")
def get_last_result(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """The last result of the selected part: verdict, reason, every pitch against its tolerance."""
    last = production(ctx).last
    if last is None:
        raise no_last_result(ctx)
    return {**result_view(ctx, last), "counts": last["counters"], "prompt": last["prompt"]}


# -- E. daily check ------------------------------------------------------------------------------
def daily_view(ctx: Ctx) -> dict[str, Any]:
    d = daily_check(ctx.state)
    rows = [
        {
            "position": n,
            "recipe_id": x.recipe_id,
            "name": x.name,
            "nominal_mm": x.spec_mm,
            "tolerance_mm": x.tol_mm,
            "today": x.today.model_dump() if x.today else None,
            "problem": x.error,
        }
        for n, x in enumerate(d.positions, 1)
    ]
    done = bool(rows) and all(x.today is not None and x.today.status == "OK" for x in d.positions)
    return {"done_today": done, "positions": rows, "problem": d.problem}


@command("daily", "R")
def get_daily_check(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """日常点検: the gauge positions and today's last result at each. Done = the last one at every position is
    OK."""
    return daily_view(ctx)


# -- F. results ----------------------------------------------------------------------------------
@dataclass(frozen=True)
class Selection:
    """What a result command looks at: the store filter, and what to tell about it."""

    query: dict[str, Any]
    kind: str
    parts: list[RecipeInfo]
    about: dict[str, Any]


class Filter(Inputs):
    day_from: str | None = Field(None, pattern=_DAY, description="First day, YYYY-MM-DD")
    day_to: str | None = Field(None, pattern=_DAY, description="Last day, YYYY-MM-DD")
    part: str | None = Field(None, description="Part id or number; GAUGE_100MM = the whole 日常点検")
    verdict: Literal["OK", "NG", "RECHECK"] | None = None
    reason: str | None = Field(None, max_length=120, description="NG reason: its code or its text")
    kind: Literal["production", "daily_check", "all"] | None = Field(
        None, description="Default production, without the 日常点検 gauge measurements"
    )
    text: str | None = Field(
        None, max_length=64, description="In part number, employee number or PPMS (not NG reasons)"
    )

    def select(self, ctx: Ctx) -> Selection:
        parts = _result_parts(ctx, self.part) if self.part else []
        kind = self.kind or (
            "daily_check" if parts and all(i.kind == "daily_check" for i in parts) else "production"
        )
        base = {
            "status": self.verdict,
            "reason": need_reason(ctx, self.reason) if self.reason else None,
            "day_from": self.day_from,
            "day_to": self.day_to,
            "q": self.text,
        }
        store = ctx.state.runtime.results
        about: dict[str, Any] = {"kind": kind}
        if parts:
            kinds = {"production": ("part",), "daily_check": ("daily_check",)}.get(kind)
            query = {**base, "recipes": [i.id for i in parts if kinds is None or i.kind in kinds]}
            about["parts"] = [part_brief(i) for i in parts]
        else:
            query = base | results_of_kind(ctx.state, None if kind == "all" else kind)
        total = about["total"] = store.count(**query)
        if kind == "production" and not parts:
            n = store.count(**base, **results_of_kind(ctx.state, "daily_check"))
            if n:
                about["left_out"] = {
                    "daily_check_measurements": n,
                    "note": f"日常点検 is not production. The 検査結果 page lists both ({total + n}); the "
                    "dashboard counts production only, like here",
                }
        if parts and total == 0:
            file = file_id(parts[0])
            others = [i for i in infos(ctx).values() if file_id(i) == file and i not in parts]
            counts = [{**part_brief(i), "results": store.count(**base, recipes=[i.id])} for i in others]
            if counts := [c for c in counts if c["results"]]:
                about["results_of_its_other_variants"] = counts
        if self.text and (code := find_reason(ctx, self.text)):
            about["hint"] = f"text does not search NG reasons: use reason = {code}"
        return Selection(query, kind, parts, about)


def _result_parts(ctx: Ctx, text: str) -> list[RecipeInfo]:
    """One part; or every position of a 日常点検 gauge, whose results belong together."""
    gauge = [i for i in infos(ctx).values() if i.kind == "daily_check" and norm(file_id(i)) == norm(text)]
    return gauge or [find_part(ctx, text)]


class SearchResults(Filter):
    limit: int = Field(30, ge=1, le=200)
    before_id: int | None = Field(None, ge=1, description="Next page: results older than this id")


@command("results", "R")
def search_results(ctx: Ctx, p: SearchResults) -> dict[str, Any]:
    """Stored inspection results, newest first; without the 日常点検 measurements unless kind says so."""
    sel = p.select(ctx)
    rows = ctx.state.runtime.results.recent(p.limit, before_id=p.before_id, **sel.query)
    keys = ("id", "ts", "recipe_id", "part_number", "status", "reason", "inspector_id", "ppms")
    more = len(rows) == p.limit
    if p.verdict is None and sel.about["total"]:  # or somebody counts the rows, perhaps not all of them
        count_of = ctx.state.runtime.results.count
        sel.about["verdicts"] = {v: count_of(**{**sel.query, "status": v}) for v in ("OK", "NG", "RECHECK")}
    return {**sel.about, "results": [{k: r[k] for k in keys} for r in rows], "more": more}


def _row(ctx: Ctx, rid: int) -> dict[str, Any]:
    r = ctx.state.runtime.results.inspection(rid)
    if r is None:
        raise CommandError("not_found", f"there is no result {rid}")
    return r


class ResultId(Inputs):
    id: int = Field(ge=1)


def step_view(t: dict[str, Any]) -> dict[str, Any]:
    o = t.get("output") or {}
    items = o.get("items")
    return {
        "step": t["id"],
        "type": t["step"],
        "ms": t.get("ms"),
        "error": t.get("error"),
        **({"found": len(items)} if isinstance(items, list) else {}),
        **({"ok": None if analyze.not_compared(t) else o["ok"]} if "ok" in o else {}),
        **({"note": "nothing to compare, so nothing is out of tolerance"} if analyze.not_compared(t) else {}),
    }


@command("results", "R")
def get_result(ctx: Ctx, p: ResultId) -> dict[str, Any]:
    """One stored result: verdict, every pitch, and what each inspection step found."""
    r = _row(ctx, p.id)
    return {**result_view(ctx, r), "steps": [step_view(t) for t in r.get("trace") or []]}


class CountResults(Filter):
    group_by: Literal["reason", "hour", "day", "pitch", "part", "verdict"]


def _rows(ctx: Ctx, sel: Selection) -> tuple[list[dict[str, Any]], bool]:
    rows = ctx.state.runtime.results.recent(MAX_ROWS + 1, **sel.query)
    return rows[:MAX_ROWS], len(rows) > MAX_ROWS


@command("results", "R")
def count_results(ctx: Ctx, p: CountResults) -> dict[str, Any]:
    """Count stored results by NG reason, hour, day, pitch (measured pitches out of tolerance), part or
    verdict; without the 日常点検 measurements unless kind says so."""
    sel = p.select(ctx)
    rows, cut = _rows(ctx, sel)
    groups = analyze.count(rows, p.group_by)
    if p.group_by == "reason":  # the text as on the screen, not only the code
        groups = [{**g, "reason": reason(ctx, g["group"])} for g in groups]
    return {**sel.about, "truncated": cut, "groups": groups}


class AnalyzeNg(Inputs):
    result_id: int | None = Field(None, ge=1, description="Explain this one result")
    day: str | None = Field(None, pattern=_DAY, description="Or: all results of this day (default today)")
    part: str | None = Field(None, description="With day: only this part; GAUGE_100MM = the 日常点検")


def _rule(ctx: Ctx, recipe_id: str, code: str | None) -> str | None:
    """For a result stored without it: the recipe's verdict rule with this reason (as the recipe is now)."""
    try:
        rules = ctx.state.runtime.inspector.recipe(recipe_id).verdict
    except Exception:  # the part was removed since
        return None
    return next((str(v.when) for v in rules if v.reason == code), None)


@command("results", "R")
def analyze_ng(ctx: Ctx, p: AnalyzeNg) -> dict[str, Any]:
    """Facts about NG, worked out by the program: which pitch is off and by how much, whether nothing was
    detected at all, whether the same reason or the same pitch repeats, how often in a row and since when,
    which step decided. Give result_id, or a day (production only, unless part is the gauge)."""
    store = ctx.state.runtime.results
    if p.result_id is not None:
        r = _row(ctx, p.result_id)
        out = {**result_view(ctx, r, brief=True), "analysis": None}  # all pitches: get_result
        if r["status"] != "OK":
            history = store.recent(200, before_id=p.result_id, recipe_id=r["recipe_id"])
            rule = r["decided_by"] or _rule(ctx, r["recipe_id"], r["reason"])
            out["analysis"] = analyze.explain_result(r, history, rule, limited=len(history) == 200)
        return out
    day = p.day or date.today().isoformat()
    sel = Filter(day_from=day, day_to=day, part=p.part).select(ctx)
    rows, cut = _rows(ctx, sel)
    out = analyze.explain_rows(rows)
    for g in (*out["reasons"], *filter(None, [out["now"]["same_reason_in_a_row"]])):
        g["reason"] = reason(ctx, g["reason"])
    newest = [r for r in store.recent(200, trace=True, **sel.query) if r["status"] != "OK"]
    n = sum(map(analyze.nothing_detected, newest))
    out["nothing_detected"] = {"results": n, "of_newest_not_ok": len(newest)}
    if n:
        out["nothing_detected"]["possible_cause"] = analyze.NOTHING
    return {"day": day, **sel.about, "truncated": cut, **out}


class CsvFilter(Filter):
    language: Lang = "ja"


@command("results", "R")
def download_results_csv(ctx: Ctx, p: CsvFilter) -> dict[str, Any]:
    """Start the CSV download of these results in the browser that shows AIKENSA; without the 日常点検
    measurements unless kind says so (the CSV button of the 検査結果 page has both)."""
    sel = p.select(ctx)
    q = {k: v for k, v in sel.query.items() if v and not k.endswith("recipes")}
    if len(sel.parts) == 1:
        q["recipe_id"] = sel.parts[0].id
    elif sel.kind != "all":
        q["kind"] = sel.kind
    path = f"/api/results.csv?{urlencode({**q, 'lang': p.language})}"
    ctx.state.bus.publish("assistant.download", path=path)
    return {"started": True, "path": path, **sel.about}


# -- G. pictures ---------------------------------------------------------------------------------
@command("pictures", "R")
def look_at_last_result(ctx: Ctx, p: NoInputs) -> Result:
    """The picture of the last result with the AI's marks, its stored verdict, and the pitches out of
    tolerance (all pitches: get_last_result). The stored values count; never judge from the picture."""
    prod = production(ctx)
    last, jpg = prod.last, prod.last_jpeg
    if last is None or jpg is None:
        raise no_last_result(ctx)
    return Result(result_view(ctx, last, brief=True), small_jpeg(jpg))


def result_picture(ctx: Ctx, r: dict[str, Any], raw: bool) -> bytes:
    rel = r["image_raw" if raw else "image_result"]
    f = resolve(ctx.state.runtime.images_root, rel) if rel else None
    if f is None:
        raise CommandError("not_found", f"result {r['id']} has no picture any more")
    return f.read_bytes()


class LookAtResult(ResultId):
    picture: Literal["result", "raw"] = Field("result", description="result = with the AI's marks")


@command("pictures", "R")
def look_at_result(ctx: Ctx, p: LookAtResult) -> Result:
    """The stored picture of a result, its verdict, and the pitches out of tolerance (all pitches:
    get_result). Old pictures are deleted after some days."""
    r = _row(ctx, p.id)
    return Result(result_view(ctx, r, brief=True), small_jpeg(result_picture(ctx, r, p.picture == "raw")))


class LiveView(Inputs):
    part: str | None = Field(None, description="Default: the selected part")
    window: str | None = Field(None, description="Only this window (step id, from get_part_settings)")


@command("pictures", "R")
def look_at_live_view(ctx: Ctx, p: LiveView) -> Result:
    """What the cameras see of the part right now (the cameras of its set merged, cut to the part)."""
    part = find_part(ctx, p.part).id if p.part else need_part(ctx)
    profile, plane, scale = _live_plan(ctx.state, part, p.window, 1600, 1600)
    img, missing = ctx.state.runtime.calibration.merge(profile, scale, False, part, None, plane)
    data = {"part": part, "window": p.window, "cameras_without_picture": list(missing)}
    return Result(data, small_jpeg(img))


class CameraId(Inputs):
    camera: str = Field(description="camera id, e.g. cam1 (get_status lists them)")


@command("pictures", "R")
def look_at_camera(ctx: Ctx, p: CameraId) -> Result:
    """The picture of one camera right now."""
    rt = ctx.state.runtime
    if p.camera not in rt.cameras:
        raise CommandError("not_found", f"no camera '{p.camera}' (cameras: {', '.join(rt.cameras)})")
    img = rt.frame(p.camera, fresh=False)
    if img is None:
        raise CommandError("no_picture", f"{p.camera} gives no picture now")
    return Result({"camera": p.camera, "size": [img.shape[1], img.shape[0]]}, small_jpeg(img))
