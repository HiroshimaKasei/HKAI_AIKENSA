"""Legacy-compatible rows for the MySQL table ``AIKENSAresults.inspection_results``.

A monitoring dashboard on another PC reads that table (docs/DECISIONS.md), so the new program writes rows
with exactly the columns, SQL types and value formats of the legacy apps (AIKENSA7GO / AIKENSA23_GO
``save_result_database``; reference: docs/RESULTS_SCHEMA.md). This module only *builds* the row; the
writer (outbox + connection, Phase 4) comes later and must take its credentials from ``AIKENSA_MYSQL_*``
environment variables only.

Rules
-----
* The INSERT names its 14 columns explicitly (:data:`INSERT_COLUMNS`); ``id`` is AUTO_INCREMENT and
  ``ClipInsertionMachine`` was created but never written by either legacy app (always NULL).
  :data:`CREATE_TABLE_SQL` is for tests and an empty server only. The one change to the server table is
  :data:`ADDED_COLUMNS` (user decision 2026-12-09): nullable columns at the end, added only by
  ``aikensa mysql add-columns --apply``; the legacy apps name their columns, so they keep working.
* ``machineNo`` = the 号機 number set on each PC (Settings -> MySQL); the writer sends it only when the
  server table has the column.
* **One format for every part and station** (user decision 2026-12-10; the legacy apps differed per part:
  ``Null`` PPMS, ``None`` OK reasons, Japanese reasons, deltas for one part only). The server side is adjusted
  to it where it differs.
* A missing inspector / PPMS is the string ``"None"`` (``str(None)``, what legacy wrote most); the truth (a
  real ``None`` plus ``input_status``) lives only in the local results DB (``domain.results.OperatorEntry``).
  OK rows have ``NGreason`` ``''``.
* **Measured values are written as measured** (AGENTS.md rule 6): pitches rounded to 0.1 mm like legacy, a
  pitch that could not be measured is ``None`` inside the list, a part that was not found gives an empty list
  - never the legacy "all zeros" filler. ``delta_pitch`` = measured - nominal per value (0.1 mm) for every
  part whose pitches were measured against the nominal values, else ``"None"``. ``total_length`` = the
  measured total length when the part measures one (the ``TOTAL`` value), else ``0.0``. ``deltaTime`` =
  seconds since the previous inspection on the same machine (user decision 2026-12-09); ``0.0`` for the first
  one and for MANUAL / COUNTERRESET rows.
* ``NGreason`` = the reason code's ``mysql`` text in ``config/reasons.yaml`` (English upper case, one per
  code, every part alike: :meth:`ReasonCatalog.mysql_texts`). ``status`` ``RECHECK`` is written as such (it is
  not NG; user decision 2026-12-10) with its reason; the ``[ok, ng]`` counters do not include it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aikensa.domain.reasons import ReasonCatalog
from aikensa.domain.recipe import Recipe
from aikensa.domain.results import OperatorEntry

DATABASE = "AIKENSAresults"
TABLE = "inspection_results"

# Verbatim from both legacy apps (7GO core/thread/inspection_thread.py:302-319, 23GO
# thread/inspection_thread.py:445-462), only re-indented. For tests / an empty server - never ALTER.
CREATE_TABLE_SQL = """\
CREATE TABLE IF NOT EXISTS inspection_results (
    id INTEGER PRIMARY KEY AUTO_INCREMENT,
    partName TEXT,
    numofPart TEXT,
    currentnumofPart TEXT,
    timestampHour TEXT,
    timestampDate TEXT,
    deltaTime REAL,
    kensainName TEXT,
    detected_pitch TEXT,
    delta_pitch TEXT,
    total_length REAL,
    resultpitch TEXT,
    status TEXT,
    NGreason TEXT,
    ClipInsertionMachine TEXT,
    PPMS TEXT
)"""

TABLE_COLUMNS: tuple[str, ...] = (
    "id", "partName", "numofPart", "currentnumofPart", "timestampHour", "timestampDate", "deltaTime",
    "kensainName", "detected_pitch", "delta_pitch", "total_length", "resultpitch", "status", "NGreason",
    "ClipInsertionMachine", "PPMS",
)  # fmt: skip

# The legacy MySQL INSERT (same order in both apps; the SQLite INSERT spelled the first one `partname`,
# column names are case-insensitive in MySQL and SQLite).
INSERT_COLUMNS: tuple[str, ...] = (
    "partName", "numofPart", "currentnumofPart", "timestampHour", "timestampDate", "deltaTime",
    "kensainName", "detected_pitch", "delta_pitch", "total_length", "resultpitch", "status", "NGreason",
    "PPMS",
)  # fmt: skip

# Columns AIKENSA adds to the legacy table (nullable, at the end): name -> SQL type.
MACHINE_COLUMN = "machineNo"
ADDED_COLUMNS: dict[str, str] = {MACHINE_COLUMN: "INT NULL DEFAULT NULL"}

LegacyStatus = Literal["OK", "NG", "RECHECK", "MANUAL", "COUNTERRESET"]
RowKind = Literal["inspection", "manual", "counter_reset"]

LEGACY_NONE = "None"  # str(None): written for a field the operator never filled in (and no deltas)


def insert_sql(paramstyle: Literal["format", "qmark"] = "format", extra: Sequence[str] = ()) -> str:
    """The INSERT statement: ``format`` (``%s``, mysql-connector / PyMySQL) or ``qmark`` (``?``, sqlite3).
    ``extra``: added columns (:data:`ADDED_COLUMNS`) after the legacy ones."""
    cols = (*INSERT_COLUMNS, *extra)
    marks = ", ".join(["%s" if paramstyle == "format" else "?"] * len(cols))
    return f"INSERT INTO {TABLE} ({', '.join(cols)}) VALUES ({marks})"


def add_columns_sql(table: str, missing: Sequence[str]) -> str | None:
    """``ALTER TABLE`` adding the :data:`ADDED_COLUMNS` in ``missing`` at the end (None: nothing to add)."""
    parts = [f"ADD COLUMN `{c}` {ADDED_COLUMNS[c]}" for c in ADDED_COLUMNS if c in missing]
    return f"ALTER TABLE `{table.replace('`', '')}` " + ", ".join(parts) if parts else None


class LegacyRecord(BaseModel):
    """What the runtime knows about one result row, before legacy formatting."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    part_name: str = Field(description="Legacy partName = recipe legacy.result_dir (see legacy_part_name)")
    timestamp: datetime = Field(
        description="When the row is written; local time (aware values are converted)"
    )
    today: tuple[int, int] = Field(description="numofPart: today's (OK, NG) total for the part")
    session: tuple[int, int] = Field(description="currentnumofPart: the operator's (OK, NG) counter")
    operator: OperatorEntry = OperatorEntry()
    kind: RowKind = "inspection"
    status: Literal["OK", "NG", "RECHECK"] | None = Field(
        None, description="Verdict (kind 'inspection' only)"
    )
    reason: str | None = Field(None, description="Reason code (config/reasons.yaml) of an NG / RECHECK")
    pitches_mm: list[float | None] = Field([], description="Measured pitches in spec order (total last)")
    pitch_ok: list[bool] = Field([], description="Per-pitch result, same order (legacy resultpitch)")
    pitch_deltas_mm: list[float | None] | None = Field(None, description="Measured - spec, per pitch")
    total_length_mm: float | None = Field(
        None, description="Measured total length (TOTAL value), when the part measures one"
    )
    delta_time_s: float | None = Field(
        None, description="Seconds since the previous inspection on this machine (legacy always 0.0)"
    )

    @model_validator(mode="after")
    def _check(self) -> LegacyRecord:
        if self.kind == "inspection" and self.status is None:
            raise ValueError("an inspection row needs a status")
        if self.kind != "inspection" and self.status is not None:
            raise ValueError(f"a {self.kind} row has no inspection status")
        if self.kind == "counter_reset" and tuple(self.session) != (0, 0):
            raise ValueError("a counter_reset row records the reset counter: session must be (0, 0)")
        return self


def legacy_status(status: Literal["OK", "NG", "RECHECK"]) -> LegacyStatus:
    """The engine verdict in the ``status`` column: OK / NG / RECHECK as they are (RECHECK is not NG)."""
    return status


def legacy_part_name(recipe: Recipe) -> str:
    """Legacy ``partName``: the recipe's ``legacy.result_dir``, else its part number (same for new parts)."""
    if recipe.legacy is not None and recipe.legacy.result_dir:
        return recipe.legacy.result_dir
    return recipe.part_number


def mysql_reason_texts(catalogue: ReasonCatalog | None) -> dict[str, str]:
    """Reason code -> NGreason text: the catalogue's ``mysql`` text, the same for every part."""
    return catalogue.mysql_texts() if catalogue is not None else {}


def total_length(measurements: Mapping[str, object]) -> float | None:
    """The measured total length: the ``TOTAL`` value of the pitch table, when the part measures one."""
    labels, values = measurements.get("labels") or [], measurements.get("values") or []
    if not isinstance(labels, list) or not isinstance(values, list) or not labels or not values:
        return None
    if labels[-1] != "TOTAL" or len(values) != len(labels) or values[-1] is None:
        return None
    return float(values[-1])  # type: ignore[arg-type]


def _counts(pair: Sequence[int]) -> str:
    return str([int(v) for v in pair])


def _mm(values: Sequence[float | None]) -> str:
    # float() first: str() of a numpy scalar inside a list is 'np.float64(..)' on numpy 2
    return str([None if v is None else round(float(v), 1) for v in values])


def _flags(values: Sequence[bool]) -> str:
    return str([1 if v else 0 for v in values])


def build_legacy_row(
    record: LegacyRecord,
    reason_texts: Mapping[str, str] | None = None,
) -> dict[str, str | float]:
    """One row, keys in :data:`INSERT_COLUMNS` order, in the one format of every part. Pure: no clock, no DB.
    ``reason_texts``: :func:`mysql_reason_texts` (an unknown code is written as the code itself)."""
    ts = record.timestamp.astimezone() if record.timestamp.tzinfo else record.timestamp
    inspector = record.operator.inspector_id or LEGACY_NONE
    ppms = record.operator.ppms or LEGACY_NONE

    if record.kind == "inspection":
        assert record.status is not None  # checked by the model
        status: str = legacy_status(record.status)
        if status == "OK" or record.reason is None:
            reason = ""
        else:
            reason = (reason_texts or {}).get(record.reason, record.reason)
        detected = _mm(record.pitches_mm)
        result = _flags(record.pitch_ok)
        delta = _mm(record.pitch_deltas_mm) if record.pitch_deltas_mm is not None else LEGACY_NONE
    else:
        # legacy fills every text column with the marker; MANUAL rows also overwrite PPMS
        marker = "MANUAL" if record.kind == "manual" else "COUNTERRESET"
        status = reason = detected = delta = result = marker
        if record.kind == "manual":
            ppms = marker

    row: dict[str, str | float] = {
        "partName": record.part_name,
        "numofPart": _counts(record.today),
        "currentnumofPart": _counts(record.session),
        "timestampHour": ts.strftime("%H:%M:%S"),
        "timestampDate": ts.strftime("%Y%m%d"),
        "deltaTime": float(record.delta_time_s or 0.0),
        "kensainName": inspector,
        "detected_pitch": detected,
        "delta_pitch": delta,
        "total_length": float(record.total_length_mm or 0.0),
        "resultpitch": result,
        "status": status,
        "NGreason": reason,
        "PPMS": ppms,
    }
    assert tuple(row) == INSERT_COLUMNS
    return row


def row_params(row: Mapping[str, str | float]) -> tuple[str | float, ...]:
    """The row as INSERT parameters, in :data:`INSERT_COLUMNS` order."""
    return tuple(row[c] for c in INSERT_COLUMNS)
