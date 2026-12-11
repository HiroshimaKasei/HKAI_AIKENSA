"""Production metrics (dashboard, 出来高): 稼働時間 from inspection gaps, parts per hour, counts, reasons."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from aikensa.results.store import InspectionRow, ResultStore
from aikensa.results.summary import Insp, summarize

from .test_production import prod_home  # noqa: F401  (fixture)

T0 = datetime(2026, 12, 9, 8, 0, 0)


def stored(
    ts: datetime, status: str, recipe: str = "A", reason: str | None = None, ms: float = 1500.0
) -> InspectionRow:
    return InspectionRow(ts, "s", recipe, recipe, status, reason, None, None, "missing", "ui", ms, {}, {}, [])  # type: ignore[arg-type]


def insp(minutes: float, status: str = "OK", recipe: str = "A", reason: str | None = None) -> Insp:
    return Insp(T0 + timedelta(minutes=minutes), recipe, f"PN-{recipe}", status, reason, 2000.0)


def test_active_time_from_gaps_and_parts_per_hour() -> None:
    rows = [
        insp(0),
        insp(1),
        insp(2, "NG", reason="CLIP_PITCH_NG"),
        insp(3),  # run 1: 3 gaps of 60 s + 2 s first cycle = 182 s
        insp(60, recipe="B"),  # 57 min gap = stopped; run 2 starts (2 s)
        insp(61, "RECHECK", recipe="B", reason="CLIP_PITCH_NG"),  # +60 s
        insp(62, "NG", recipe="B", reason="PART_NOT_FOUND"),  # +60 s
        insp(5, recipe="DAILY"),  # daily check: reported apart, no effect on production numbers
    ]
    s = summarize(
        rows,
        day="2026-12-09",
        now=T0 + timedelta(minutes=63),
        idle_gap_s=600,
        is_daily_check=lambda rid: rid == "DAILY",
        reason_text=lambda c: {"ja": f"j{c}", "en": c},
    )
    assert (s["ok"], s["ng"], s["recheck"], s["total"]) == (4, 2, 1, 7)  # RECHECK is not NG
    assert s["active_s"] == 182 + 122
    # the daily check at minute 5 is not a production inspection: the gap is 3 -> 60 (57 min)
    assert s["stopped_s"] == 57 * 60
    assert s["per_hour"] == round(7 / (304 / 3600), 1)
    assert s["running"] and s["since_last_s"] == 60 and s["last_hour"] == 4  # minutes 3..62
    assert s["yield_pct"] == round(400 / 7, 1) and s["avg_ai_ms"] == 2000.0
    assert s["cycle_s"] == round(304 / 7, 1)  # seconds per part: the same figure as per_hour
    assert abs(3600 / s["cycle_s"] - s["per_hour"]) < 0.5
    assert s["hours"][8] == {"hour": 8, "ok": 3, "ng": 1, "recheck": 0}
    assert s["hours"][9] == {"hour": 9, "ok": 1, "ng": 1, "recheck": 1}
    assert s["reasons"][0] == {
        "code": "CLIP_PITCH_NG",
        "text": {"ja": "jCLIP_PITCH_NG", "en": "CLIP_PITCH_NG"},
        "count": 2,
    }
    a, b = s["parts"]
    assert (a["recipe_id"], a["total"], a["active_s"]) == ("A", 4, 182)
    assert (b["recipe_id"], b["total"], b["active_s"], b["ng"], b["recheck"]) == ("B", 3, 122, 1, 1)
    assert s["daily_check"]["done"] and s["daily_check"]["ok"] == 1


def test_stopped_now_and_other_days() -> None:
    rows = [insp(0), insp(1)]
    later = summarize(rows, day="2026-12-09", now=T0 + timedelta(minutes=31), idle_gap_s=600)
    assert not later["running"] and later["stopped_s"] == 30 * 60  # stopped since the last inspection
    assert later["per_hour"] == round(2 / (62 / 3600), 1)  # 60 s gap + 2 s first cycle
    other = summarize(rows, day="2026-12-09", now=T0 + timedelta(days=1), idle_gap_s=600)
    assert other["stopped_s"] == 0 and not other["running"] and other["last_hour"] == 0
    empty = summarize([], day="2026-12-09", now=T0, idle_gap_s=600)
    assert empty["total"] == 0 and empty["per_hour"] is None and empty["yield_pct"] is None


def test_store_day_inspections(tmp_path: Path) -> None:
    store = ResultStore(tmp_path / "r.db")
    for m, st in ((0, "OK"), (2, "NG")):
        store.add_inspection(stored(T0 + timedelta(minutes=m), st))
    rows = store.day_inspections("2026-12-09")
    assert [(r.status, r.duration_ms) for r in rows] == [("OK", 1500.0), ("NG", 1500.0)]
    assert store.day_inspections("2026-12-08") == []


def test_summary_api_and_idle_gap_setting(prod_home: Path) -> None:  # noqa: F811
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        m = client.get("/api/settings/metrics").json()
        assert m == {"idle_gap_min": 10.0, "station_idle_gap_min": 10.0, "local": False}
        assert client.put("/api/settings/metrics", json={"idle_gap_min": 0.5}).status_code == 422
        assert client.put("/api/settings/metrics", json={"idle_gap_min": 20}).json()["local"]
        store = app.state.aikensa.runtime.results
        now = datetime.now().replace(microsecond=0)
        for m_ago, st in ((3, "OK"), (2, "OK"), (1, "NG")):
            reason = "CLIP_PITCH_NG" if st == "NG" else None
            store.add_inspection(stored(now - timedelta(minutes=m_ago), st, "TP1", reason, 900.0))
        s = client.get("/api/production/summary").json()
        assert s["idle_gap_min"] == 20 and s["total"] == 3 and s["running"]
        assert s["parts"][0]["recipe_id"] == "TP1" and s["parts"][0]["last_hour"] == 3
        assert s["reasons"][0]["code"] == "CLIP_PITCH_NG" and s["reasons"][0]["text"]["ja"]
        assert s["previous"] is None
        assert client.get("/api/production/summary?day=2020-01-01").json()["total"] == 0
        assert client.get("/api/production/summary?day=bad").status_code == 422
        assert client.put("/api/settings/metrics", json={}).json()["idle_gap_min"] == 10.0
