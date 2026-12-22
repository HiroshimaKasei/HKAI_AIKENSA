"""Local results database of one station (SQLite, WAL): inspections, counter events and the MySQL outbox.

* **inspections**: one row per inspected part, values as measured (AGENTS.md rule 6), with the operator
  entries
  and ``input_status``, the models used (SHA-256), and where its images are.
* **counter_events**: operator counter changes (lot reset, ±1 / ±10). They are *not* inspections - legacy
  wrote
  fake rows for them; here they are their own kind of record.
* **outbox**: rows for the central MySQL table, written in the same transaction as the event that caused
  them and
  sent later by :mod:`aikensa.results.mysql_writer` (the station never waits for the network).

Counters are derived from these tables, never stored separately:

* *today* (legacy ``numofPart``): OK / NG inspections of the part on this calendar day plus manual
  adjustments;
* *lot* (legacy ``currentnumofPart``, the operator's counter): the same since the last lot reset of the part.

RECHECK counts as NG in the counters (it is not a good part), and stays RECHECK in the row.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from aikensa.results.summary import Insp

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS inspections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,               -- local ISO time
    day TEXT NOT NULL,              -- YYYY-MM-DD (local)
    station TEXT NOT NULL,
    recipe_id TEXT NOT NULL,
    part_number TEXT NOT NULL,
    status TEXT NOT NULL,           -- OK / NG / RECHECK
    reason TEXT,                    -- reason code (config/reasons.yaml)
    inspector_id TEXT,
    ppms TEXT,
    input_status TEXT NOT NULL,     -- complete / no_inspector / no_ppms / missing
    trigger TEXT,                   -- io / ui / api / assistant
    duration_ms REAL,
    measurements TEXT,              -- JSON: labels / values / results / spec / tol
    models TEXT,                    -- JSON: model name -> sha256
    trace TEXT,                     -- JSON: step trace
    image_raw TEXT,                 -- relative to the images dir
    image_result TEXT,
    decided_by TEXT,                -- the verdict rule that decided (NULL: OK, step error, old row)
    layout TEXT,                    -- inspection layout (L1 ...) the part was inspected in; NULL = alone
    position INTEGER,               -- its position there (1 = P1)
    press TEXT                      -- the same for all parts of one press
);
CREATE INDEX IF NOT EXISTS ix_insp_part_day ON inspections (recipe_id, day);
CREATE INDEX IF NOT EXISTS ix_insp_ts ON inspections (ts);
CREATE TABLE IF NOT EXISTS counter_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    day TEXT NOT NULL,
    station TEXT NOT NULL,
    recipe_id TEXT NOT NULL,
    kind TEXT NOT NULL,             -- reset / adjust
    ok_delta INTEGER NOT NULL DEFAULT 0,
    ng_delta INTEGER NOT NULL DEFAULT 0,
    inspector_id TEXT,
    note TEXT,
    last_insp INTEGER               -- reset: the newest inspection then; the lot is what came after it
);
CREATE INDEX IF NOT EXISTS ix_cnt_part ON counter_events (recipe_id, id);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created TEXT NOT NULL,
    target TEXT NOT NULL,           -- mysql
    payload TEXT NOT NULL,          -- JSON row (legacy column -> value)
    sent_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
CREATE INDEX IF NOT EXISTS ix_outbox_pending ON outbox (target, sent_at);
"""

Status = Literal["OK", "NG", "RECHECK"]


@dataclass(frozen=True)
class Counts:
    ok: int = 0
    ng: int = 0
    recheck: int = 0  # RECHECK verdicts: not NG, counted on their own (never in the legacy [ok, ng] pair)

    def as_pair(self) -> tuple[int, int]:
        return self.ok, self.ng

    def to_json(self) -> dict[str, int]:
        return {"ok": self.ok, "ng": self.ng, "recheck": self.recheck}


@dataclass(frozen=True)
class Counters:
    today: Counts
    lot: Counts

    def to_json(self) -> dict[str, Any]:
        return {"today": self.today.to_json(), "lot": self.lot.to_json()}


@dataclass
class InspectionRow:
    ts: datetime
    station: str
    recipe_id: str
    part_number: str
    status: Status
    reason: str | None
    inspector_id: str | None
    ppms: str | None
    input_status: str
    trigger: str | None
    duration_ms: float
    measurements: dict[str, Any]
    models: dict[str, str]
    trace: list[dict[str, Any]]
    image_raw: str | None = None
    image_result: str | None = None
    decided_by: str | None = None
    layout: str | None = None
    position: int | None = None
    press: str | None = None
    id: int | None = None


def _day(ts: datetime) -> str:
    return ts.date().isoformat()


class ResultStore:
    """Thread-safe (one connection, one lock); every write is one transaction."""

    def __init__(self, db_file: Path) -> None:
        db_file.parent.mkdir(parents=True, exist_ok=True)
        self.file = db_file
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_file, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(_SCHEMA)  # executescript commits by itself: not inside _tx
        with self._tx() as db:
            have = {r["name"] for r in db.execute("PRAGMA table_info(inspections)")}
            if "decided_by" not in have:  # a database from before 2026-12-15; older programs ignore it
                db.execute("ALTER TABLE inspections ADD COLUMN decided_by TEXT")
            for col, kind in (("layout", "TEXT"), ("position", "INTEGER"), ("press", "TEXT")):  # 2026-12-22
                if col not in have:
                    db.execute(f"ALTER TABLE inspections ADD COLUMN {col} {kind}")
            if "last_insp" not in {r["name"] for r in db.execute("PRAGMA table_info(counter_events)")}:
                db.execute("ALTER TABLE counter_events ADD COLUMN last_insp INTEGER")
            db.execute(
                "INSERT INTO meta (key, value) VALUES ('schema', ?) ON CONFLICT(key) DO NOTHING",
                (str(SCHEMA_VERSION),),
            )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    # -- writes ----------------------------------------------------------------------------------
    def add_inspection(self, row: InspectionRow, outbox: dict[str, Any] | None = None) -> int:
        """Store an inspection (and its MySQL outbox row, in the same transaction). Returns the row id."""
        with self._tx() as db:
            cur = db.execute(
                "INSERT INTO inspections (ts, day, station, recipe_id, part_number, status, reason,"
                " inspector_id,"
                " ppms, input_status, trigger, duration_ms, measurements, models, trace, image_raw,"
                " image_result, decided_by, layout, position, press)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row.ts.isoformat(timespec="milliseconds"),
                    _day(row.ts),
                    row.station,
                    row.recipe_id,
                    row.part_number,
                    row.status,
                    row.reason,
                    row.inspector_id,
                    row.ppms,
                    row.input_status,
                    row.trigger,
                    round(row.duration_ms, 1),
                    json.dumps(row.measurements, ensure_ascii=False, default=float),
                    json.dumps(row.models),
                    json.dumps(row.trace, ensure_ascii=False, default=str),
                    row.image_raw,
                    row.image_result,
                    row.decided_by,
                    row.layout,
                    row.position,
                    row.press,
                ),
            )
            rid = int(cur.lastrowid or 0)
            if outbox is not None:
                self._outbox(db, row.ts, outbox)
        row.id = rid
        return rid

    def add_counter_event(
        self,
        ts: datetime,
        station: str,
        recipe_id: str,
        kind: Literal["reset", "adjust"],
        ok_delta: int = 0,
        ng_delta: int = 0,
        inspector_id: str | None = None,
        note: str | None = None,
        outbox: dict[str, Any] | None = None,
    ) -> int:
        with self._tx() as db:
            cur = db.execute(
                "INSERT INTO counter_events (ts, day, station, recipe_id, kind, ok_delta, ng_delta,"
                " inspector_id,"
                " note, last_insp) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?,"
                " (SELECT COALESCE(MAX(id), 0) FROM inspections))",
                (
                    ts.isoformat(timespec="milliseconds"),
                    _day(ts),
                    station,
                    recipe_id,
                    kind,
                    ok_delta,
                    ng_delta,
                    inspector_id,
                    note,
                ),
            )
            if outbox is not None:
                self._outbox(db, ts, outbox)
            return int(cur.lastrowid or 0)

    @staticmethod
    def _outbox(db: sqlite3.Connection, ts: datetime, payload: dict[str, Any]) -> None:
        db.execute(
            "INSERT INTO outbox (created, target, payload) VALUES (?, 'mysql', ?)",
            (ts.isoformat(timespec="milliseconds"), json.dumps(payload, ensure_ascii=False)),
        )

    # -- counters --------------------------------------------------------------------------------
    def counters(self, recipe_id: str, today: date | None = None) -> Counters:
        day = (today or date.today()).isoformat()
        with self._lock:
            db = self._db
            last_reset = db.execute(
                "SELECT id, ts, last_insp FROM counter_events WHERE recipe_id = ? AND kind = 'reset'"
                " ORDER BY id DESC LIMIT 1",
                (recipe_id,),
            ).fetchone()
            since_ts = last_reset["ts"] if last_reset else ""
            since_id = last_reset["id"] if last_reset else 0

            def insp(where: str, args: tuple[Any, ...]) -> Counts:
                r = db.execute(
                    "SELECT SUM(status = 'OK') AS ok, SUM(status = 'NG') AS ng, SUM(status = 'RECHECK') AS rc"
                    " FROM inspections WHERE recipe_id = ?"
                    f" AND {where}",
                    (recipe_id, *args),
                ).fetchone()
                return Counts(int(r["ok"] or 0), int(r["ng"] or 0), int(r["rc"] or 0))

            def adj(where: str, args: tuple[Any, ...]) -> Counts:
                r = db.execute(
                    "SELECT SUM(ok_delta) AS ok, SUM(ng_delta) AS ng FROM counter_events WHERE recipe_id = ?"
                    f" AND kind = 'adjust' AND {where}",
                    (recipe_id, *args),
                ).fetchone()
                return Counts(int(r["ok"] or 0), int(r["ng"] or 0))

            t_i, t_a = insp("day = ?", (day,)), adj("day = ?", (day,))
            # by row, not by time: parts of one press have the same time, and the lot can end between them
            by_row = last_reset is not None and last_reset["last_insp"] is not None
            l_i = insp("id > ?", (last_reset["last_insp"],)) if by_row else insp("ts > ?", (since_ts,))
            l_a = adj("id > ?", (since_id,))
        clamp = lambda a, b: Counts(max(0, a.ok + b.ok), max(0, a.ng + b.ng), a.recheck)  # noqa: E731
        return Counters(today=clamp(t_i, t_a), lot=clamp(l_i, l_a))

    # -- reads -----------------------------------------------------------------------------------
    def inspection(self, rid: int) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM inspections WHERE id = ?", (rid,)).fetchone()
        return _row(r) if r else None

    def recent(
        self,
        limit: int = 50,
        recipe_id: str | None = None,
        day: str | None = None,
        status: str | None = None,
        *,
        before_id: int | None = None,
        day_from: str | None = None,
        day_to: str | None = None,
        q: str | None = None,
        reason: str | None = None,
        recipes: Collection[str] | None = None,
        not_recipes: Collection[str] | None = None,
        trace: bool = False,
    ) -> list[dict[str, Any]]:
        """Newest first. ``before_id`` pages back; ``day_from`` / ``day_to`` (YYYY-MM-DD, inclusive) a range;
        ``q`` matches part number, inspector or PPMS (substring, case ignored); ``recipes`` / ``not_recipes``
        only / without these recipe ids; ``trace`` adds what each step found (large)."""
        where, args = self._where(
            recipe_id=recipe_id, day=day, status=status, before_id=before_id, day_from=day_from,
            day_to=day_to, q=q, reason=reason, recipes=recipes, not_recipes=not_recipes,
        )  # fmt: skip
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM inspections{where} ORDER BY id DESC LIMIT ?", (*args, int(limit))
            ).fetchall()
        return [_row(r, with_trace=trace) for r in rows]

    def count(self, **filters: Any) -> int:
        """Number of inspections with the filters of :meth:`recent`."""
        where, args = self._where(**filters)
        with self._lock:
            return int(self._db.execute(f"SELECT COUNT(*) FROM inspections{where}", args).fetchone()[0])

    @contextmanager
    def _reader(self) -> Iterator[sqlite3.Connection]:
        """A read-only connection of its own (WAL): a long read never holds up the inspection that writes."""
        db = sqlite3.connect(f"{self.file.resolve().as_uri()}?mode=ro", uri=True)
        try:
            db.row_factory = sqlite3.Row
            yield db
        finally:
            db.close()

    def image_index(
        self, recipes: Collection[str], *, day_from: str | None = None, day_to: str | None = None
    ) -> list[sqlite3.Row]:
        """Every inspection of these parts in the period, oldest first: verdict and where its pictures are."""
        where, args = self._where(recipes=recipes, day_from=day_from, day_to=day_to)
        with self._reader() as db:
            return db.execute(
                f"SELECT id, ts, recipe_id, status, image_raw, image_result FROM inspections{where}"
                " ORDER BY id",
                args,
            ).fetchall()

    def images_after(self, last_id: int, limit: int = 200) -> list[sqlite3.Row]:
        """Inspections after ``last_id``, oldest first: verdict and where its pictures are (画像の共有)."""
        with self._reader() as db:
            return db.execute(
                "SELECT id, ts, day, recipe_id, status, image_raw, image_result FROM inspections"
                " WHERE id > ? ORDER BY id LIMIT ?",
                (last_id, limit),
            ).fetchall()

    def latest_of(self, recipe_id: str) -> dict[str, Any] | None:
        """The newest inspection of this part: id, ts, status, models (日常点検 before inspecting)."""
        with self._reader() as db:
            r = db.execute(
                "SELECT id, ts, status, models FROM inspections WHERE recipe_id = ? ORDER BY id DESC LIMIT 1",
                (recipe_id,),
            ).fetchone()
        if r is None:
            return None
        models = json.loads(r["models"] or "{}")
        return {"id": r["id"], "ts": r["ts"], "status": r["status"], "models": models}

    def count_after(self, last_id: int) -> int:
        with self._reader() as db:
            return int(db.execute("SELECT COUNT(*) FROM inspections WHERE id > ?", (last_id,)).fetchone()[0])

    def last_id(self) -> int:
        with self._reader() as db:
            return int(db.execute("SELECT COALESCE(MAX(id), 0) FROM inspections").fetchone()[0])

    def by_ids(self, ids: Collection[int]) -> Iterator[dict[str, Any]]:
        """These inspections (without the step trace), oldest first, read in small groups."""
        todo = sorted(ids)
        with self._reader() as db:
            for i in range(0, len(todo), 500):
                part = todo[i : i + 500]
                marks = ", ".join("?" * len(part))
                rows = db.execute(f"SELECT * FROM inspections WHERE id IN ({marks}) ORDER BY id", part)
                yield from [_row(r, with_trace=False) for r in rows]

    @staticmethod
    def _where(
        *,
        recipe_id: str | None = None,
        day: str | None = None,
        status: str | None = None,
        before_id: int | None = None,
        day_from: str | None = None,
        day_to: str | None = None,
        q: str | None = None,
        reason: str | None = None,
        recipes: Collection[str] | None = None,
        not_recipes: Collection[str] | None = None,
    ) -> tuple[str, list[Any]]:
        where: list[str] = []
        args: list[Any] = []
        for col, op, val in (
            ("recipe_id", "=", recipe_id),
            ("day", "=", day),
            ("status", "=", status),
            ("reason", "=", reason),
            ("id", "<", before_id),
            ("day", ">=", day_from),
            ("day", "<=", day_to),
        ):
            if val is not None:
                where.append(f"{col} {op} ?")
                args.append(val)
        if q and q.strip():
            # LIKE with '!' as the escape character: a typed % or _ is matched literally
            like = "%" + q.strip().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            where.append(
                "(part_number LIKE ? ESCAPE '!' OR inspector_id LIKE ? ESCAPE '!' OR ppms LIKE ? ESCAPE '!')"
            )
            args += [like, like, like]
        for op, ids in (("IN", recipes), ("NOT IN", not_recipes)):
            if ids is not None:
                where.append(f"recipe_id {op} ({', '.join('?' * len(ids))})")
                args += list(ids)
        return (f" WHERE {' AND '.join(where)}" if where else ""), args

    # -- outbox ----------------------------------------------------------------------------------
    def pending(self, limit: int = 50) -> list[tuple[int, dict[str, Any]]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, payload FROM outbox WHERE target = 'mysql' AND sent_at IS NULL ORDER BY id"
                " LIMIT ?",
                (limit,),
            ).fetchall()
        return [(int(r["id"]), json.loads(r["payload"])) for r in rows]

    def mark_sent(self, ids: list[int]) -> None:
        if not ids:
            return
        now = datetime.now().isoformat(timespec="seconds")
        with self._tx() as db:
            db.executemany(
                "UPDATE outbox SET sent_at = ?, last_error = NULL WHERE id = ?", [(now, i) for i in ids]
            )

    def mark_failed(self, oid: int, error: str) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE outbox SET attempts = attempts + 1, last_error = ? WHERE id = ?", (error[:500], oid)
            )

    def last_inspection_ts(self) -> datetime | None:
        """Time of the latest inspection of this station (None: none yet)."""
        with self._lock:
            r = self._db.execute("SELECT MAX(ts) FROM inspections").fetchone()
        return datetime.fromisoformat(r[0]) if r and r[0] else None

    def day_inspections(self, day: str) -> list[Insp]:
        """Every inspection of one local day (YYYY-MM-DD), the columns the metrics need (no JSON)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, recipe_id, part_number, status, reason, duration_ms, press FROM inspections"
                " WHERE day = ? ORDER BY ts",
                (day,),
            ).fetchall()
        return [
            Insp(
                ts=datetime.fromisoformat(r["ts"]),
                recipe_id=r["recipe_id"],
                part_number=r["part_number"],
                status=r["status"],
                reason=r["reason"],
                duration_ms=r["duration_ms"],
                press=r["press"],
            )
            for r in rows
        ]

    def outbox_status(self) -> dict[str, Any]:
        with self._lock:
            r = self._db.execute(
                "SELECT COUNT(*) AS n, MIN(created) AS oldest FROM outbox WHERE sent_at IS NULL"
            ).fetchone()
            err = self._db.execute(
                "SELECT last_error FROM outbox WHERE sent_at IS NULL AND last_error IS NOT NULL ORDER BY"
                " id DESC"
                " LIMIT 1"
            ).fetchone()
        return {
            "pending": int(r["n"]),
            "oldest": r["oldest"],
            "last_error": err["last_error"] if err else None,
        }


def _row(r: sqlite3.Row, with_trace: bool = True) -> dict[str, Any]:
    d = dict(r)
    for k in ("measurements", "models", "trace"):
        if k == "trace" and not with_trace:
            d.pop(k, None)
            continue
        d[k] = json.loads(d[k]) if d.get(k) else None
    return d
