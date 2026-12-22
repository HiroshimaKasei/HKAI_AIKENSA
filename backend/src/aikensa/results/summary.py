"""Production metrics of one day (dashboard; 出来高 on the 検査 page), computed from the stored inspections.

稼働時間 (operating time) is not recorded by anything: it is derived from the inspection times. Two
consecutive inspections closer than ``idle_gap_s`` belong to one run and the time between them counts as
running; a longer gap counts as stopped. Each run also counts the cycle time of its first inspection, so a
single inspection is not 0 s of work. 出来高 = inspections / 稼働時間 (parts per hour); サイクルタイム =
稼働時間 / inspections (seconds per part: 3600 / サイクルタイム = 出来高). The AI time (``duration_ms``) is
only the recipe run of one inspection (models + measuring), not the operator's handling between inspections.

Parts inspected with one press (inspection layout) took the same time: it counts once in the total and once
for each different part of the press.

Daily-check inspections (日常点検 gauge) are reported apart and never counted as production. RECHECK is
counted on its own (not NG), like the counters. Counter adjustments made by hand are not inspections and are
not counted here.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

MIN_ACTIVE_S = 60.0  # below this much running time a parts-per-hour figure means nothing


@dataclass(frozen=True)
class Insp:
    ts: datetime
    recipe_id: str
    part_number: str
    status: str
    reason: str | None
    duration_ms: float | None
    press: str | None = None  # parts inspected together (inspection layout) share it


@dataclass
class _Acc:
    ok: int = 0
    ng: int = 0
    recheck: int = 0  # RECHECK: not NG, counted on its own
    active_s: float = 0.0
    cycle_ms: float = 0.0
    cycles: int = 0
    last_hour: int = 0
    first: datetime | None = None
    last: datetime | None = None

    def add(self, r: Insp, now: datetime) -> None:
        if r.status == "OK":
            self.ok += 1
        elif r.status == "RECHECK":
            self.recheck += 1
        else:
            self.ng += 1
        if r.duration_ms is not None:
            self.cycle_ms += r.duration_ms
            self.cycles += 1
        if now - timedelta(hours=1) <= r.ts <= now:
            self.last_hour += 1
        self.first = self.first or r.ts
        self.last = r.ts

    def out(self) -> dict[str, Any]:
        n = self.ok + self.ng + self.recheck
        return {
            "ok": self.ok,
            "ng": self.ng,
            "recheck": self.recheck,
            "total": n,
            "yield_pct": round(100.0 * self.ok / n, 1) if n else None,
            "active_s": round(self.active_s, 1),
            "per_hour": round(n / (self.active_s / 3600.0), 1) if self.active_s >= MIN_ACTIVE_S else None,
            "last_hour": self.last_hour,
            # seconds per part, the same figure as per_hour (3600 / per_hour), shown when per_hour is
            "cycle_s": round(self.active_s / n, 1) if n and self.active_s >= MIN_ACTIVE_S else None,
            "avg_ai_ms": round(self.cycle_ms / self.cycles, 1) if self.cycles else None,
            "first_ts": self.first.isoformat(timespec="seconds") if self.first else None,
            "last_ts": self.last.isoformat(timespec="seconds") if self.last else None,
        }


@dataclass
class _Parts:
    acc: dict[str, _Acc] = field(default_factory=dict)
    numbers: dict[str, str] = field(default_factory=dict)

    def get(self, r: Insp) -> _Acc:
        self.numbers.setdefault(r.recipe_id, r.part_number)
        return self.acc.setdefault(r.recipe_id, _Acc())


def summarize(
    rows: Iterable[Insp],
    *,
    day: str,
    now: datetime,
    idle_gap_s: float,
    is_daily_check: Callable[[str], bool] = lambda _rid: False,
    reason_text: Callable[[str], Mapping[str, str | None]] = lambda _c: {"ja": None, "en": None},
    part_name: Callable[[str], Mapping[str, str | None]] = lambda _rid: {"ja": None, "en": None},
) -> dict[str, Any]:
    """Metrics of ``day`` (YYYY-MM-DD) from its inspections. ``now`` decides "last hour", whether the line is
    running and, for today, the stopped time since the last inspection."""
    prod: list[Insp] = []
    daily: list[Insp] = []
    for r in sorted(rows, key=lambda r: r.ts):
        (daily if is_daily_check(r.recipe_id) else prod).append(r)

    total, parts = _Acc(), _Parts()
    hours = [{"hour": h, "ok": 0, "ng": 0, "recheck": 0} for h in range(24)]
    reasons: Counter[str] = Counter()
    stopped_s = 0.0
    prev: Insp | None = None
    press_s, press_parts = 0.0, set[str]()  # running time of the current press, the parts that have it
    for r in prod:
        part = parts.get(r)
        total.add(r, now)
        part.add(r, now)
        hours[r.ts.hour]["ok" if r.status == "OK" else "recheck" if r.status == "RECHECK" else "ng"] += 1
        if r.status != "OK":
            reasons[r.reason or "UNKNOWN"] += 1
        if prev is not None and r.press is not None and r.press == prev.press:
            if r.recipe_id not in press_parts:
                part.active_s += press_s
                press_parts.add(r.recipe_id)
            prev = r
            continue
        gap = (r.ts - prev.ts).total_seconds() if prev else None
        if gap is not None and gap <= idle_gap_s:
            run_s = gap  # the time since the previous inspection was spent on this one
        else:
            if gap is not None:
                stopped_s += gap
            run_s = (r.duration_ms or 0.0) / 1000.0  # first inspection of a run
        total.active_s += run_s
        part.active_s += run_s
        press_s, press_parts = run_s, {r.recipe_id}
        prev = r

    is_today = now.date().isoformat() == day
    since_last = (now - prev.ts).total_seconds() if prev and is_today else None
    running = since_last is not None and since_last <= idle_gap_s
    if since_last is not None and not running:
        stopped_s += since_last  # stopped now: counts until it starts again

    out = total.out()
    out.update(
        {
            "day": day,
            "idle_gap_min": round(idle_gap_s / 60.0, 2),
            "stopped_s": round(stopped_s, 1),
            "running": running,
            "since_last_s": round(since_last, 1) if since_last is not None else None,
            "hours": hours,
            "reasons": [
                {"code": code, "text": dict(reason_text(code)), "count": n}
                for code, n in reasons.most_common()
            ],
            "parts": sorted(
                (
                    {
                        "recipe_id": rid,
                        "part_number": parts.numbers[rid],
                        "name": dict(part_name(rid)),
                        **a.out(),
                    }
                    for rid, a in parts.acc.items()
                ),
                key=lambda p: -p["total"],
            ),
            "daily_check": {
                "done": bool(daily),
                "ok": sum(r.status == "OK" for r in daily),
                "ng": sum(r.status == "NG" for r in daily),
                "recheck": sum(r.status == "RECHECK" for r in daily),
                "last_ts": daily[-1].ts.isoformat(timespec="seconds") if daily else None,
            },
        }
    )
    return out
