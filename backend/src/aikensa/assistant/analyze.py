"""Facts about NG results, worked out by code (never by a language model) from the results store."""

from __future__ import annotations

import itertools
from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Any

Row = dict[str, Any]


def _at(values: Any, i: int) -> float | None:
    v = values[i] if isinstance(values, list) and i < len(values) else None
    return None if v is None else float(v)


def _comparable(m: dict[str, Any]) -> bool:
    """The number of measured values fits the nominal values. If not, the engine stores every pitch as not OK
    although none was compared: value 3 may be the distance of pitch 5."""
    return bool(m.get("count_ok", len(m.get("values") or []) == len(m.get("spec") or [])))


def pitch_note(m: dict[str, Any] | None) -> str | None:
    """Why pitches of this result have ``ok: null``."""
    m = m or {}
    values = m.get("values") or []
    if not m.get("spec"):
        return None
    if all(v is None for v in values):
        return "no pitch was measured: that is not the same as out of tolerance"
    if not _comparable(m):
        return (
            f"{len(values)} distances were measured but {len(m['spec'])} are expected, so they cannot be "
            "compared with the nominal values: none of them was judged"
        )
    if any(v is None for v in values):
        return "ok null = this pitch was not measured"
    return None


def pitches(m: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The pitch table of a result: measured, nominal, difference, judging tolerance, ok (None = not measured
    or not compared, see :func:`pitch_note`)."""
    m = m or {}
    fits = _comparable(m)
    labels, spec, values = m.get("labels") or [], m.get("spec") or [], m.get("values") or []
    plus = m.get("judge_tol") or m.get("tol") or []
    minus = m.get("judge_tol_minus") or m.get("tol_minus") or plus
    results = m.get("results") or []
    out = []
    for i in range(max(len(spec), len(values))):
        v, s, p, n = _at(values, i), _at(spec, i), _at(plus, i), _at(minus, i)
        diff = None if v is None or s is None or not fits else round(v - s, 2)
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
                "ok": bool(results[i]) if i < len(results) and fits and v is not None else None,
            }
        )
    return out


def _unmeasured(row: Row) -> bool:
    m = row.get("measurements") or {}
    return bool(m.get("spec")) and all(v is None for v in m.get("values") or [])


def off_pitches(row: Row) -> list[dict[str, Any]]:
    """The pitches that were measured and judged NG."""
    return [p for p in pitches(row.get("measurements")) if p["ok"] is False]


def not_compared(step: dict[str, Any]) -> bool:
    """A tolerance check that had nothing to compare (nothing measured, or another number of values): stored
    as not OK, but no value was out of tolerance."""
    o = step.get("output") or {}
    if step.get("step") != "tolerance_check" or o.get("ok") is not False:
        return False
    return not o.get("count_ok") or all(v is None for v in o.get("actual") or [])


NOTHING = (
    "nothing was detected in the picture (0 clips, 0 marks): the part may not be in view, or another part "
    "than the selected one may be there. This is only a possibility; the stored reason stays as it is"
)


def nothing_detected(row: Row) -> bool:
    """The AI ran and found no object at all (needs the trace). A step with an error says nothing."""
    trace = row.get("trace") or []
    out = [t["output"] for t in trace if (t.get("output") or {}).get("type") == "detections"]
    if not out or any(t.get("error") for t in trace):
        return False
    points = [t["output"] for t in trace if (t.get("output") or {}).get("type") == "point"]
    return not any(o.get("count") for o in out) and not any(o.get("point") for o in points)


def _clip_faults(trace: list[dict[str, Any]]) -> dict[str, Any]:
    """Clip count and clips of the wrong type, from the class check of the recipe."""
    names: dict[int, str] = {}
    for t in trace:
        for it in (t.get("output") or {}).get("items") or []:
            if isinstance(it, dict) and it.get("name") is not None and it.get("cls") is not None:
                names.setdefault(int(it["cls"]), str(it["name"]))

    def name(k: Any) -> str:  # older results and parts list class ids, the others names
        return k if isinstance(k, str) else names.get(k, f"class {k}")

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
            {"clip": i + 1, "expected": name(w), "found": name(g)}
            for i, (w, g) in enumerate(zip(want, got, strict=True))
            if w != g
        ]
        if wrong:
            out["wrong_clips"] = wrong
    return out


def _direction(diffs: Iterable[float]) -> str:
    signs = {d > 0 for d in diffs}
    return "mixed" if len(signs) > 1 else ("too long" if True in signs else "too short")


def _mark(r: Row) -> dict[str, Any]:
    return {"id": r["id"], "ts": r["ts"]}


def streak(rows: list[Row], limited: bool = False) -> dict[str, Any]:
    """How many results in a row are not OK, counted back from the newest (``rows``: newest first), and how
    many of those in a row have the newest one's reason. ``limited``: there are older rows not given here."""
    bad = list(itertools.takewhile(lambda r: r["status"] != "OK", rows))
    same = list(itertools.takewhile(lambda r: r["reason"] == bad[0]["reason"], bad))
    return {
        "not_ok_in_a_row": len(bad),
        "not_ok_since": _mark(bad[-1]) if bad else None,
        "same_reason_in_a_row": {
            "reason": bad[0]["reason"],
            "count": len(same),
            "since": _mark(same[-1]),
            "or_more": limited and len(same) == len(rows),
        }
        if bad
        else None,
        "or_more": limited and len(bad) == len(rows),
    }


def explain_result(
    row: Row, history: list[Row], rule: str | None, limited: bool = False, compare: int = 20
) -> dict[str, Any]:
    """Why one result is NG. ``history`` = older results of the same part, newest first (``limited``: there
    are even older ones); ``rule`` = the recipe's verdict rule with this reason. Pitches and reasons are
    compared with the last ``compare`` of them."""
    trace = row.get("trace") or []
    off = off_pitches(row)
    table = pitches(row.get("measurements"))
    none = nothing_detected(row)
    out: dict[str, Any] = {
        "nothing_detected": none,
        **({"possible_cause": NOTHING} if none else {}),
        "off_pitches": off,
        "not_measured": [p["pitch"] for p in table if p["measured_mm"] is None],
        **_clip_faults(trace),
        "failed_steps": [
            {"step": t["id"], "type": t["step"], "error": t.get("error")}
            for t in trace
            if (t.get("error") or (t.get("output") or {}).get("ok") is False) and not not_compared(t)
        ],
        "not_compared_steps": [t["id"] for t in trace if not_compared(t)],
        "decided_by_rule": rule,
    }
    out.update(streak([row, *history], limited))
    last_ok = next((r for r in history if r["status"] == "OK"), None)
    out["last_ok"] = _mark(last_ok) if last_ok else None
    history = history[:compare]
    out["same_reason_before"] = {
        "count": sum(r["status"] != "OK" and r["reason"] == row["reason"] for r in history),
        "of_previous_results": len(history),
    }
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
    if repeats:
        out["repeats_per_pitch"] = repeats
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
    runs = (len(list(g)) for ok, g in itertools.groupby(rows, lambda r: r["status"] == "OK") if not ok)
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
        "ng_without_any_measured_pitch": sum(_unmeasured(r) for r in ng),
        "longest_run_not_ok": max(runs, default=0),
        "now": streak(rows),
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
