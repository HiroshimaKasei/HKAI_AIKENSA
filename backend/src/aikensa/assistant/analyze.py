"""Facts about NG results, worked out by code (never by a language model) from the results store."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Any

Row = dict[str, Any]


def _at(values: Any, i: int) -> float | None:
    v = values[i] if isinstance(values, list) and i < len(values) else None
    return None if v is None else float(v)


def pitches(m: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The pitch table of a result: measured, nominal, difference, judging tolerance, ok."""
    m = m or {}
    labels, spec, values = m.get("labels") or [], m.get("spec") or [], m.get("values") or []
    plus = m.get("judge_tol") or m.get("tol") or []
    minus = m.get("judge_tol_minus") or m.get("tol_minus") or plus
    results = m.get("results") or []
    out = []
    for i in range(max(len(spec), len(values))):
        v, s, p, n = _at(values, i), _at(spec, i), _at(plus, i), _at(minus, i)
        diff = None if v is None or s is None else round(v - s, 2)
        over = None
        if diff is not None:
            limit = p if diff > 0 else n
            if limit is not None and abs(diff) > limit:
                over = round(abs(diff) - limit, 2)
        out.append(
            {
                "pitch": labels[i] if i < len(labels) else f"P{i + 1}",
                "measured_mm": None if v is None else round(v, 2),
                "nominal_mm": s,
                "difference_mm": diff,
                "allowed_plus_mm": p,
                "allowed_minus_mm": n,
                "over_by_mm": over,
                "ok": bool(results[i]) if i < len(results) else None,
            }
        )
    return out


def off_pitches(row: Row) -> list[dict[str, Any]]:
    """The pitches that were measured and judged NG."""
    return [p for p in pitches(row.get("measurements")) if p["ok"] is False and p["measured_mm"] is not None]


def _clip_faults(trace: list[dict[str, Any]]) -> dict[str, Any]:
    """Clip count and clips of the wrong type, from the class check of the recipe."""
    names: dict[int, str] = {}
    for t in trace:
        for it in (t.get("output") or {}).get("items") or []:
            if isinstance(it, dict) and it.get("name") is not None and it.get("cls") is not None:
                names.setdefault(int(it["cls"]), str(it["name"]))
    out: dict[str, Any] = {}
    for t in trace:
        o = t.get("output") or {}
        if t.get("step") != "class_sequence_check" or o.get("ok") is not False:
            continue
        want, got = o.get("expected") or [], o.get("actual") or []
        if len(want) != len(got):
            out["clip_count"] = {"expected": len(want), "found": len(got)}
            continue
        wrong = [
            {"clip": i + 1, "expected": names.get(w, f"class {w}"), "found": names.get(g, f"class {g}")}
            for i, (w, g) in enumerate(zip(want, got, strict=True))
            if w != g
        ]
        if wrong:
            out["wrong_clips"] = wrong
    return out


def _direction(diffs: Iterable[float]) -> str:
    signs = {d > 0 for d in diffs}
    return "mixed" if len(signs) > 1 else ("too long" if True in signs else "too short")


def explain_result(row: Row, history: list[Row], rule: str | None) -> dict[str, Any]:
    """Why one result is NG. ``history`` = older results of the same part, newest first; ``rule`` = the
    recipe's verdict rule with this reason."""
    trace = row.get("trace") or []
    off = off_pitches(row)
    table = pitches(row.get("measurements"))
    out: dict[str, Any] = {
        "off_pitches": off,
        "not_measured": [p["pitch"] for p in table if p["measured_mm"] is None],
        **_clip_faults(trace),
        "failed_steps": [
            {"step": t["id"], "type": t["step"], "error": t.get("error")}
            for t in trace
            if t.get("error") or (t.get("output") or {}).get("ok") is False
        ],
        "decided_by_rule": rule,
    }
    streak = 1
    for r in history:
        if r["status"] == "OK":
            break
        streak += 1
    last_ok = next((r for r in history if r["status"] == "OK"), None)
    out["not_ok_in_a_row"] = streak
    out["last_ok"] = {"id": last_ok["id"], "ts": last_ok["ts"]} if last_ok else None
    repeats = []
    for p in off:
        same = [q["difference_mm"] for r in history for q in off_pitches(r) if q["pitch"] == p["pitch"]]
        repeats.append(
            {
                "pitch": p["pitch"],
                "also_ng_in": len(same),
                "of_previous_results": len(history),
                "direction": _direction([*same, p["difference_mm"]]),
            }
        )
    out["repeats"] = repeats
    return out


def explain_rows(rows: list[Row]) -> dict[str, Any]:
    """NG results of a period (newest first): which reasons, which pitches, since when."""
    old_first = rows[::-1]
    ng = [r for r in old_first if r["status"] != "OK"]
    reasons: dict[str, list[Row]] = defaultdict(list)
    by_pitch: dict[str, list[tuple[Row, float]]] = defaultdict(list)
    for r in ng:
        reasons[r["reason"] or "?"].append(r)
        for p in off_pitches(r):
            by_pitch[p["pitch"]].append((r, p["difference_mm"]))
    streak, longest, since = 0, 0, None
    for r in old_first:
        if r["status"] == "OK":
            streak, since = 0, None
        else:
            since = since or {"id": r["id"], "ts": r["ts"]}
            streak += 1
            longest = max(longest, streak)
    counts = Counter(r["status"] for r in rows)
    return {
        "inspected": len(rows),
        "ok": counts["OK"],
        "ng": counts["NG"],
        "recheck": counts["RECHECK"],
        "reasons": [
            {"reason": k, "count": len(v), "first": v[0]["ts"], "last": v[-1]["ts"]}
            for k, v in sorted(reasons.items(), key=lambda x: -len(x[1]))
        ],
        "pitches": [
            {
                "pitch": k,
                "count": len(v),
                "average_difference_mm": round(sum(d for _, d in v) / len(v), 2),
                "direction": _direction(d for _, d in v),
                "first": v[0][0]["ts"],
                "last": v[-1][0]["ts"],
            }
            for k, v in sorted(by_pitch.items(), key=lambda x: -len(x[1]))
        ],
        "longest_run_not_ok": longest,
        "not_ok_in_a_row_now": streak,
        "not_ok_since": since,
    }


def count(rows: list[Row], by: str) -> list[dict[str, Any]]:
    """Counts per group, largest first (hours and days in order of time)."""
    groups: dict[str, Counter[str]] = defaultdict(Counter)
    for r in rows:
        if by == "pitch":
            keys = [p["pitch"] for p in off_pitches(r)]
        elif by == "reason":
            keys = [r["reason"]] if r["reason"] else []
        elif by == "hour":
            keys = [r["ts"][:13].replace("T", " ") + ":00"]
        else:
            keys = [str(r[{"day": "day", "part": "recipe_id", "verdict": "status"}[by]])]
        for k in keys:
            groups[k][r["status"]] += 1
    out = [
        {"group": k, "count": sum(c.values()), "ok": c["OK"], "ng": c["NG"], "recheck": c["RECHECK"]}
        for k, c in groups.items()
    ]
    return sorted(out, key=lambda g: g["group"] if by in ("hour", "day") else (-g["count"], g["group"]))  # type: ignore[return-value]
