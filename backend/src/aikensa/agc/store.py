"""AGC results in the station's SQLite DB (tables ``agc_*``, next to the platform's own).

- ``agc_counts``: the legacy table (AIKENSA_AGC ``inspection_results``, MySQL
  ``aikensa_agc.inspection_results``): one row per (part, lot, serial) with the OK / NG positions of its tape
  inspection; inspecting the same serial again replaces the row (legacy: delete + insert / ON DUPLICATE KEY
  UPDATE). Counters are sums over it.
- ``agc_runs``: every tray inspection (set / tape / re-inspection), with what each position gave.
- ``agc_adjustments``: the operator's +1 / -1 / +10 / -10 and リセット (legacy kept them in memory only).
- ``agc_outbox``: the rows for MySQL, written in the same transaction as ``agc_counts``.

Timestamps in ``agc_counts`` are local time ``YYYY-MM-DD HH:MM:SS``, as in the legacy table.
"""

from __future__ import annotations

import itertools
import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

TS = "%Y-%m-%d %H:%M:%S"

SCHEMA = """
CREATE TABLE IF NOT EXISTS agc_counts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    partName INTEGER NOT NULL,
    lotNumber TEXT NOT NULL,
    serialNumber TEXT NOT NULL,
    ok_add INTEGER NOT NULL DEFAULT 0,
    ng_add INTEGER NOT NULL DEFAULT 0,
    timestamp TEXT NOT NULL,
    kensainName TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS agc_counts_part_lot_serial ON agc_counts(partName, lotNumber, serialNumber);
CREATE INDEX IF NOT EXISTS agc_counts_part_lot_time ON agc_counts(partName, lotNumber, timestamp);
CREATE INDEX IF NOT EXISTS agc_counts_time ON agc_counts(timestamp);

CREATE TABLE IF NOT EXISTS agc_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    station TEXT NOT NULL,
    part_id TEXT NOT NULL,
    partName INTEGER NOT NULL,
    phase TEXT NOT NULL,
    instruction INTEGER NOT NULL,
    trigger TEXT NOT NULL,
    lotNumber TEXT,
    serialNumber TEXT,
    inspector TEXT,
    ok INTEGER NOT NULL,
    ng INTEGER NOT NULL,
    absent INTEGER NOT NULL,
    pallet_error INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'aikensa',
    duration_ms REAL,
    detail TEXT NOT NULL,
    image_dir TEXT
);
CREATE INDEX IF NOT EXISTS agc_runs_ts ON agc_runs(ts);

CREATE TABLE IF NOT EXISTS agc_adjustments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    partName INTEGER NOT NULL,
    lotNumber TEXT NOT NULL,
    day TEXT NOT NULL,
    ok_delta INTEGER NOT NULL,
    ng_delta INTEGER NOT NULL,
    in_lot INTEGER NOT NULL,
    in_today INTEGER NOT NULL,
    kind TEXT NOT NULL,
    note TEXT
);

CREATE TABLE IF NOT EXISTS agc_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created TEXT NOT NULL,
    payload TEXT NOT NULL,
    sent TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
"""

# 時間当たり (parts per hour), legacy constants (inspection_thread.py): gaps longer than BREAK_GAP_MIN are
# breaks; such a gap counts as CROSS_LOT_BREAK_MIN between two lots, as INTRA_LOT_BREAK_MIN within one lot.
BREAK_GAP_MIN = 30.0
CROSS_LOT_BREAK_MIN = 5.0
INTRA_LOT_BREAK_MIN = 3.0


@dataclass(frozen=True)
class Pair:
    ok: int = 0
    ng: int = 0

    def to_json(self) -> dict[str, int]:
        return {"ok": self.ok, "ng": self.ng}


@dataclass(frozen=True)
class AgcCounters:
    part: int
    lot: str | None
    lot_counts: Pair
    today: Pair

    def to_json(self) -> dict[str, Any]:
        return {
            "part": self.part,
            "lot": self.lot,
            "lot_counts": self.lot_counts.to_json(),
            "today": self.today.to_json(),
        }


def parts_per_hour(rows: list[tuple[datetime, str]], finished: int) -> float:
    """Today's parts per hour with breaks taken out (legacy ``_calculate_daily_parts_per_hour``).

    ``rows``: (time, lot) of today's counted inspections, in time order; ``finished``: OK + NG positions."""
    if finished <= 0 or not rows:
        return 0.0
    if len(rows) < 2:
        return float(finished / (1 / 60))
    elapsed = 0.0
    for (t0, lot0), (t1, lot1) in itertools.pairwise(rows):
        gap = (t1 - t0).total_seconds()
        if gap <= 0:
            continue
        if gap / 60.0 > BREAK_GAP_MIN:
            elapsed += (CROSS_LOT_BREAK_MIN if lot0 != lot1 else INTRA_LOT_BREAK_MIN) * 60.0
        else:
            elapsed += gap
    return float(finished / max(elapsed / 3600.0, 1 / 60))


class AgcStore:
    def __init__(self, db_file: Path) -> None:
        db_file.parent.mkdir(parents=True, exist_ok=True)
        self.db_file = db_file
        self._db = sqlite3.connect(db_file, check_same_thread=False, timeout=30)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(SCHEMA)
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                self._db.execute("BEGIN")
                yield self._db
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    def _q(self, sql: str, args: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._db.execute(sql, args))

    # -- writing ------------------------------------------------------------------------------------
    def add_run(self, run: dict[str, Any]) -> int:
        """One tray inspection (any phase). ``run`` has the agc_runs columns; ``detail`` is JSON-encoded
        here."""
        row = dict(run)
        row["detail"] = json.dumps(row.get("detail") or {}, ensure_ascii=False)
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        with self._tx() as db:
            cur = db.execute(f"INSERT INTO agc_runs ({cols}) VALUES ({marks})", tuple(row.values()))
            return int(cur.lastrowid or 0)

    def put_counts(
        self,
        part: int,
        lot: str,
        serial: str,
        ok: int,
        ng: int,
        inspector: str | None,
        ts: datetime,
        mysql: bool = True,
    ) -> None:
        """The OK / NG positions of one tray (tape); the same (part, lot, serial) again replaces its row."""
        stamp = ts.strftime(TS)
        row = (part, lot, serial, int(ok), int(ng), stamp, inspector or "")
        with self._tx() as db:
            db.execute(
                "DELETE FROM agc_counts WHERE partName=? AND lotNumber=? AND serialNumber=?",
                (part, lot, serial),
            )
            db.execute(
                "INSERT INTO agc_counts (partName, lotNumber, serialNumber, ok_add, ng_add, timestamp,"
                " kensainName) VALUES (?, ?, ?, ?, ?, ?, ?)",
                row,
            )
            if mysql:
                payload = dict(
                    zip(
                        (
                            "partName",
                            "lotNumber",
                            "serialNumber",
                            "ok_add",
                            "ng_add",
                            "timestamp",
                            "kensainName",
                        ),
                        row,
                        strict=True,
                    )
                )
                db.execute(
                    "INSERT INTO agc_outbox (created, payload) VALUES (?, ?)",
                    (stamp, json.dumps(payload, ensure_ascii=False)),
                )

    def adjust(
        self,
        part: int,
        lot: str,
        ok_delta: int,
        ng_delta: int,
        note: str | None = None,
        now: datetime | None = None,
    ) -> None:
        """+1 / -1 / +10 / -10 on the lot and today counters (legacy: both changed)."""
        now = now or datetime.now()
        with self._tx() as db:
            db.execute(
                "INSERT INTO agc_adjustments (ts, partName, lotNumber, day, ok_delta, ng_delta, in_lot,"
                " in_today, kind, note) VALUES (?, ?, ?, ?, ?, ?, 1, 1, 'adjust', ?)",
                (now.strftime(TS), part, lot, now.date().isoformat(), int(ok_delta), int(ng_delta), note),
            )

    def reset_lot(self, part: int, lot: str, note: str | None = None, now: datetime | None = None) -> None:
        """The lot counter back to 0 (today's stays; legacy リセット)."""
        now = now or datetime.now()
        c = self.counters(part, lot, now.date())
        with self._tx() as db:
            db.execute(
                "INSERT INTO agc_adjustments (ts, partName, lotNumber, day, ok_delta, ng_delta, in_lot,"
                " in_today, kind, note) VALUES (?, ?, ?, ?, ?, ?, 1, 0, 'reset', ?)",
                (
                    now.strftime(TS),
                    part,
                    lot,
                    now.date().isoformat(),
                    -c.lot_counts.ok,
                    -c.lot_counts.ng,
                    note,
                ),
            )

    # -- reading ------------------------------------------------------------------------------------
    def counters(self, part: int, lot: str | None, today: date | None = None) -> AgcCounters:
        day = (today or date.today()).isoformat()
        lot_pair = Pair()
        if lot:
            ((ok, ng),) = [
                tuple(r)
                for r in self._q(
                    "SELECT COALESCE(SUM(ok_add),0), COALESCE(SUM(ng_add),0) FROM agc_counts"
                    " WHERE partName=? AND lotNumber=?",
                    (part, lot),
                )
            ]
            ((aok, ang),) = [
                tuple(r)
                for r in self._q(
                    "SELECT COALESCE(SUM(ok_delta),0), COALESCE(SUM(ng_delta),0) FROM agc_adjustments"
                    " WHERE partName=? AND lotNumber=? AND in_lot=1",
                    (part, lot),
                )
            ]
            lot_pair = Pair(max(0, ok + aok), max(0, ng + ang))
        ((ok, ng),) = [
            tuple(r)
            for r in self._q(
                "SELECT COALESCE(SUM(ok_add),0), COALESCE(SUM(ng_add),0) FROM agc_counts"
                " WHERE partName=? AND substr(timestamp,1,10)=?",
                (part, day),
            )
        ]
        ((aok, ang),) = [
            tuple(r)
            for r in self._q(
                "SELECT COALESCE(SUM(ok_delta),0), COALESCE(SUM(ng_delta),0) FROM agc_adjustments"
                " WHERE partName=? AND day=? AND in_today=1",
                (part, day),
            )
        ]
        return AgcCounters(part, lot, lot_pair, Pair(max(0, ok + aok), max(0, ng + ang)))

    def day_counts(self, day: str) -> list[dict[str, Any]]:
        """The counted trays of a day (YYYY-MM-DD) in time order."""
        rows = self._q(
            "SELECT partName, lotNumber, serialNumber, ok_add, ng_add, timestamp FROM agc_counts"
            " WHERE substr(timestamp,1,10)=? ORDER BY timestamp, id",
            (day,),
        )
        return [dict(r) for r in rows]

    def today_total(self, parts: list[int], today: date | None = None) -> int:
        """本日合計: OK + NG positions of today over the given parts (legacy: partName IN (5, 6, 7, 8))."""
        if not parts:
            return 0
        day = (today or date.today()).isoformat()
        marks = ",".join("?" for _ in parts)
        ((n,),) = [
            tuple(r)
            for r in self._q(
                f"SELECT COALESCE(SUM(ok_add + ng_add),0) FROM agc_counts WHERE partName IN ({marks})"
                " AND substr(timestamp,1,10)=?",
                (*parts, day),
            )
        ]
        return int(n)

    def parts_per_hour(self, parts: list[int], today: date | None = None) -> float:
        """時間当たり of today over the given parts (rounded to 0.1 like the legacy screen)."""
        if not parts:
            return 0.0
        day = (today or date.today()).isoformat()
        marks = ",".join("?" for _ in parts)
        rows = self._q(
            f"SELECT timestamp, lotNumber, ok_add, ng_add FROM agc_counts WHERE partName IN ({marks})"
            " AND (ok_add > 0 OR ng_add > 0) AND substr(timestamp,1,10)=? ORDER BY timestamp ASC",
            (*parts, day),
        )
        finished = sum(int(r["ok_add"]) + int(r["ng_add"]) for r in rows)
        parsed = []
        for r in rows:
            try:
                parsed.append((datetime.strptime(str(r["timestamp"]), TS), str(r["lotNumber"] or "")))
            except ValueError:
                continue
        return round(parts_per_hour(parsed, finished), 1)

    def query_runs(
        self,
        day_from: str | None = None,
        day_to: str | None = None,
        part_id: str | None = None,
        phase: str | None = None,
        trigger: str | None = None,
        verdict: str | None = None,
        text: str | None = None,
        before_id: int | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """検査結果: runs newest first. Days are YYYY-MM-DD (inclusive); verdict ``ng`` = at least one NG
        position, ``ok`` = none NG and at least one OK, ``none`` = no part at all; text: lot / serial /
        inspector."""
        where, args = [], []
        if day_from:
            where.append("ts >= ?")
            args.append(day_from)
        if day_to:
            where.append("ts < ?")
            args.append(day_to + "T99")  # every time of that day
        for col, val in (("part_id", part_id), ("phase", phase), ("trigger", trigger)):
            if val:
                where.append(f"{col} = ?")
                args.append(val)
        if verdict == "ng":
            where.append("ng > 0")
        elif verdict == "ok":
            where.append("ng = 0 AND ok > 0")
        elif verdict == "none":
            where.append("ng = 0 AND ok = 0")
        if text:
            where.append("(lotNumber LIKE ? OR serialNumber LIKE ? OR inspector LIKE ?)")
            args += [f"%{text}%"] * 3
        if before_id:
            where.append("id < ?")
            args.append(int(before_id))
        sql = "SELECT * FROM agc_runs" + (" WHERE " + " AND ".join(where) if where else "")
        out = []
        for r in self._q(sql + " ORDER BY id DESC LIMIT ?", (*args, int(limit))):
            d = dict(r)
            d["detail"] = json.loads(d["detail"] or "{}")
            out.append(d)
        return out

    def run(self, run_id: int) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM agc_runs WHERE id = ?", (int(run_id),))
        if not rows:
            return None
        d = dict(rows[0])
        d["detail"] = json.loads(d["detail"] or "{}")
        return d

    def recent_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        out = []
        for r in self._q("SELECT * FROM agc_runs ORDER BY id DESC LIMIT ?", (int(limit),)):
            d = dict(r)
            d["detail"] = json.loads(d["detail"] or "{}")
            out.append(d)
        return out

    # -- MySQL outbox -------------------------------------------------------------------------------
    def pending(self, limit: int = 50) -> list[tuple[int, dict[str, Any]]]:
        rows = self._q("SELECT id, payload FROM agc_outbox WHERE sent IS NULL ORDER BY id LIMIT ?", (limit,))
        return [(int(r["id"]), json.loads(r["payload"])) for r in rows]

    def mark_sent(self, ids: list[int]) -> None:
        if not ids:
            return
        now = datetime.now().strftime(TS)
        with self._tx() as db:
            db.executemany("UPDATE agc_outbox SET sent=? WHERE id=?", [(now, i) for i in ids])

    def mark_failed(self, oid: int, error: str) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE agc_outbox SET attempts=attempts+1, last_error=? WHERE id=?", (error[:500], oid)
            )

    def outbox_status(self) -> dict[str, Any]:
        """Same keys as the platform's outbox (設定 → MySQL shows them)."""
        ((n, oldest),) = [
            tuple(r) for r in self._q("SELECT COUNT(*), MIN(created) FROM agc_outbox WHERE sent IS NULL")
        ]
        return {"pending": int(n), "oldest": oldest}

    # -- legacy ------------------------------------------------------------------------------------
    def import_legacy(self, legacy_db: Path) -> dict[str, int]:
        """Copy the legacy ``inspection_results`` rows (AIKENSA_AGC
        ``inspection_results/agc_database_results.db``) so lot / today counters and 時間当たり go on where the
        legacy app stopped. Read-only on the legacy file; a (part, lot, serial) already here is kept. Nothing
        goes to the MySQL outbox (the legacy app sent them)."""
        src = sqlite3.connect(f"file:{legacy_db.as_posix()}?mode=ro", uri=True)
        try:
            rows = src.execute(
                "SELECT partName, lotNumber, serialNumber, ok_add, ng_add, timestamp,"
                " COALESCE(kensainName, '') FROM inspection_results ORDER BY id"
            ).fetchall()
        finally:
            src.close()
        with self._tx() as db:
            before = db.total_changes
            db.executemany(
                "INSERT OR IGNORE INTO agc_counts (partName, lotNumber, serialNumber, ok_add, ng_add,"
                " timestamp, kensainName) VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            added = db.total_changes - before
        return {"read": len(rows), "added": added}
