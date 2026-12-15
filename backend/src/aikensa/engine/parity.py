"""Replay stored part images through a recipe and compare with the legacy app's results database.

Legacy images are named ``YYYYMMDD_HHMMSS.png`` (the raw planarized part image, "nama"); the legacy DB row
of the same part has ``timestampDate`` / ``timestampHour``. Legacy took a fresh ``datetime.now()``
for each file and for the DB row, so the match allows a few seconds.
"""

from __future__ import annotations

import ast
import bisect
import csv
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from aikensa.engine.runner import FIRST_CHECK
from aikensa.imageio import imread

# PART_NOT_FOUND before the part's own (legacy) rule order: docs/DECISIONS.md
PART_CHECK_DECISION = "part check first (user, 2026-12-15)"
LEGACY_REASONS = {"None": None, "": None}
HEADER = [
    "image", "recipe", "status", "reason", "pitch", "ms", "legacy_time", "legacy_status", "legacy_reason",
    "legacy_pitch", "status_match", "reason_match", "pitch_match", "pitch_max_diff", "decided_deviation",
]  # fmt: skip


@dataclass
class LegacyRow:
    part: str
    when: datetime
    status: str
    reason: str | None
    pitch: list[float]


@dataclass
class ReplayRow:
    image: str
    recipe: str
    status: str
    reason: str | None
    pitch: list[float]
    ms: float
    legacy: LegacyRow | None = None
    status_match: bool | None = None
    reason_match: bool | None = None
    pitch_match: bool | None = None
    pitch_max_diff: float | None = None
    decided_deviation: str | None = None  # another reason than legacy on purpose: the decision behind it


@dataclass
class ReplaySummary:
    rows: list[ReplayRow] = field(default_factory=list)

    def counts(self) -> dict[str, Any]:
        matched = [r for r in self.rows if r.legacy is not None]
        comparable = [r for r in matched if r.pitch_match is not None]
        diffs = [r.pitch_max_diff for r in comparable if r.pitch_max_diff is not None]
        return {
            "images": len(self.rows),
            "ok": sum(r.status == "OK" for r in self.rows),
            "ng": sum(r.status != "OK" for r in self.rows),
            "legacy_matched": len(matched),
            "status_agree": sum(bool(r.status_match) for r in matched),
            "reason_agree": sum(bool(r.reason_match) for r in matched),
            "reason_decided_deviation": sum(r.decided_deviation is not None for r in matched),
            "pitch_compared": len(comparable),
            "pitch_identical": sum(bool(r.pitch_match) for r in comparable),
            "pitch_max_diff": max(diffs) if diffs else None,
            "mean_ms": round(float(np.mean([r.ms for r in self.rows])), 1) if self.rows else None,
        }


def normalize_reason(text: str | None, mapping: dict[str, str]) -> str | None:
    if text is None:
        return None
    t = text.strip()
    if t in mapping:
        return mapping[t]
    if t in LEGACY_REASONS:
        return LEGACY_REASONS[t]
    return t.upper().replace(" ", "_")


def load_legacy_rows(db: Path, part_names: list[str]) -> list[LegacyRow]:
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        marks = ",".join("?" * len(part_names))
        cur = con.execute(
            "SELECT partName, timestampDate, timestampHour, status, NGreason, detected_pitch "
            f"FROM inspection_results WHERE partName IN ({marks}) AND status IN ('OK', 'NG')",
            part_names,
        )
        rows = []
        for part, d, h, st, reason, pitch in cur:
            try:
                when = datetime.strptime(f"{d} {h}", "%Y%m%d %H:%M:%S")
                values = (
                    [float(v) for v in ast.literal_eval(pitch)] if pitch and pitch.startswith("[") else []
                )
            except (ValueError, SyntaxError):
                continue
            rows.append(LegacyRow(part, when, st, reason, values))
        rows.sort(key=lambda r: r.when)
        return rows
    finally:
        con.close()


def match_legacy(rows: list[LegacyRow], when: datetime, slack_s: int = 3) -> LegacyRow | None:
    """Nearest row within ``slack_s`` seconds (``rows`` sorted by time, as load_legacy_rows returns them)."""
    i = bisect.bisect_left(rows, when, key=lambda r: r.when)
    near = [r for r in rows[max(0, i - 2) : i + 2] if abs(r.when - when) <= timedelta(seconds=slack_s)]
    return min(near, key=lambda r: abs(r.when - when)) if near else None


def image_files(folder: Path, limit: int | None = None) -> Iterator[Path]:
    files = sorted(p for p in folder.glob("*.png") if "_" in p.stem and not p.stem.endswith("_katabu"))
    yield from files[:limit] if limit else files


def stamp_of(p: Path) -> datetime | None:
    try:
        return datetime.strptime(p.stem[:15], "%Y%m%d_%H%M%S")
    except ValueError:
        return None


def replay(
    folder: Path,
    inspect: Callable[[np.ndarray, LegacyRow | None], tuple[str, Any] | None],
    legacy_rows: list[LegacyRow] | None = None,
    reason_map: dict[str, str] | None = None,
    limit: int | None = None,
    on_row: Callable[[ReplayRow], None] | None = None,
) -> ReplaySummary:
    """``inspect(image, matched legacy row) -> (recipe id, InspectionResult)``, or None to skip the image."""
    summary = ReplaySummary()
    for path in image_files(folder, limit):
        when = stamp_of(path)
        leg = match_legacy(legacy_rows, when) if legacy_rows is not None and when is not None else None
        img = imread(path)
        if img is None:
            continue
        out = inspect(img, leg)
        if out is None:
            continue
        rid, res = out
        values = list(res.measurements.get("values") or [])
        row = ReplayRow(path.name, rid, res.status, res.reason, values, res.duration_ms)
        if leg is not None:
            row.legacy = leg
            row.status_match = leg.status == res.status
            row.reason_match = normalize_reason(leg.reason, reason_map or {}) == res.reason
            if not row.reason_match and (getattr(res, "decided_by", None) or "").startswith(FIRST_CHECK):
                row.decided_deviation = PART_CHECK_DECISION
            # legacy zero-fills the table on early NG returns: compare only real measurements
            if any(leg.pitch) and len(leg.pitch) == len(values):
                d = [abs(a - b) for a, b in zip(leg.pitch, values, strict=True)]
                row.pitch_max_diff = round(max(d), 3)
                row.pitch_match = row.pitch_max_diff == 0
        summary.rows.append(row)
        if on_row:
            on_row(row)
    return summary


def write_csv(summary: ReplaySummary, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for r in summary.rows:
            lg = r.legacy
            w.writerow([
                r.image, r.recipe, r.status, r.reason, r.pitch, round(r.ms, 1),
                lg.when.isoformat() if lg else "", lg.status if lg else "", lg.reason if lg else "",
                lg.pitch if lg else "", r.status_match, r.reason_match, r.pitch_match, r.pitch_max_diff,
                r.decided_deviation or "",
            ])  # fmt: skip
