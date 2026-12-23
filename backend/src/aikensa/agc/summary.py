"""The dashboard's numbers of a day on an AGC machine: the counted trays (``agc_counts``: one row per lot +
serial, the last tape check) instead of the 2-camera line's inspections, same rules (``results.summary``).

One position is one inspection, so 検査数 is the 本日合計 of the 検査 screen without the corrections made by
hand. The five positions of a tray come at one moment: the time since the previous tray belongs to the tray.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any

from aikensa.agc.store import TS
from aikensa.results.summary import Insp, summarize

if TYPE_CHECKING:
    from aikensa.agc.parts import AgcPart
    from aikensa.agc.store import AgcStore


def ng_reason(position: Mapping[str, Any]) -> str | None:
    """Reason code (config/reasons.yaml) of a position that is NG: the first of its checks that failed."""
    check = position.get("check") or {}
    for side in ("left", "right"):
        state = (check.get(side) or {}).get("state")
        if state in ("ng", "missing"):
            return f"AGC_{side.upper()}_{'OFF' if state == 'ng' else 'NOT_FOUND'}"
    return "AGC_CENTER_NG" if check.get("center") else None


def day_positions(store: AgcStore, day: str, part_ids: Mapping[int, str]) -> list[Insp]:
    """Every counted position of ``day`` (YYYY-MM-DD). ``part_ids``: partName in the results -> part id."""
    runs = {  # the check a row was counted from (the same moment), for its reasons and AI time
        (r["partName"], r["serialNumber"], r["ts"][:19].replace("T", " ")): r
        for r in store.query_runs(day_from=day, day_to=day, limit=100_000)
        if r["phase"] != "set"
    }
    out: list[Insp] = []
    for c in store.day_counts(day):
        run = runs.get((c["partName"], c["serialNumber"], c["timestamp"]))  # none: from the old app
        positions = (run["detail"].get("positions") or []) if run else []
        reasons = [ng_reason(p) for p in positions if p.get("state") == "ng"]
        ts = datetime.strptime(c["timestamp"], TS)
        part = part_ids.get(c["partName"], f"AGC {c['partName']}")
        first = float(run["duration_ms"] or 0) if run else None  # one AI time per tray
        for status, n in (("OK", c["ok_add"]), ("NG", c["ng_add"])):
            for i in range(int(n)):
                reason = reasons[i] if status == "NG" and i < len(reasons) else None
                out.append(Insp(ts, part, part, status, reason, first))
                first = None
    return out


def production_summary(
    store: AgcStore,
    parts: list[AgcPart],
    day: str,
    now: datetime,
    idle_gap_s: float,
    reason_text: Callable[[str], Mapping[str, str | None]],
) -> dict[str, Any]:
    names = {p.id: p.name.model_dump() for p in parts}
    return summarize(
        day_positions(store, day, {p.result_part: p.id for p in parts}),
        day=day,
        now=now,
        idle_gap_s=idle_gap_s,
        reason_text=reason_text,
        part_name=lambda pid: names.get(pid, {"ja": None, "en": None}),
    )
