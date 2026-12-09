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
* **Missing inspector / PPMS are written the way the legacy did** - the string ``"None"`` (``str(None)``: the
  operator never typed into the field) - because the dashboard has always seen that. The truth (a real
  ``None`` plus ``input_status``) lives only in the local results DB (``domain.results.OperatorEntry``).
  The placeholders are :class:`LegacyRowStyle` fields so a station / part can reproduce a legacy variant
  (23GO KENGEN wrote ``"Null"`` for PPMS because that code path never passed it).
* **Measured values are written as measured** (AGENTS.md rule 6): pitches rounded to 0.1 mm like legacy, a
  pitch that could not be measured is ``None`` inside the list (as legacy P658207LE0A did), a part that was
  not found gives an empty list - never the legacy "all zeros" filler. ``deltaTime`` / ``total_length`` were
  always ``0.0`` in legacy (never measured there; the total, when the spec has one, is the last element of
  ``detected_pitch``); ``0.0`` is written unless the caller passes a real value. ``deltaTime`` now carries the
  seconds since the previous inspection on the same machine (user decision 2026-12-09); ``0.0`` for the first
  one and for MANUAL / COUNTERRESET rows.
* NG reason text: recipes map legacy text -> reason code (``legacy.reasons``); :func:`legacy_reason_texts`
  inverts that, falling back to the reason catalogue (``config/reasons.yaml``) text for a code that has no
  legacy text. ``RECHECK`` is written as ``NG`` (the legacy table only knows OK / NG / MANUAL /
  COUNTERRESET); the local DB keeps RECHECK.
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

LegacyStatus = Literal["OK", "NG", "MANUAL", "COUNTERRESET"]
RowKind = Literal["inspection", "manual", "counter_reset"]

LEGACY_NONE = "None"  # str(None): what legacy wrote for a field the operator never filled in
LEGACY_NULL = "Null"  # legacy default PPMS when the code path did not pass one (23GO KENGEN, daily check)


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


class LegacyRowStyle(BaseModel):
    """Per-part / per-station differences between the legacy apps (defaults: the common case)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    empty_inspector: str = Field(LEGACY_NONE, description="kensainName when no inspector number was entered")
    empty_ppms: str = Field(LEGACY_NONE, description="PPMS when none was entered ('Null' = 23GO KENGEN rows)")
    ok_reason: str = Field(
        "", description="NGreason on OK rows ('' most parts; 'None' 23GO KENGEN/CLIPSOUNYUUKI)"
    )
    delta_pitch: Literal["none", "mm"] = Field(
        "none", description="'none': the string 'None' (most parts); 'mm': deltas (7GO P658207LE0A)"
    )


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
    total_length_mm: float | None = Field(None, description="Legacy never filled this column (0.0)")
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
    """The engine verdict as the legacy table knows it (RECHECK is not OK, so it counts as NG)."""
    return "OK" if status == "OK" else "NG"


def legacy_part_name(recipe: Recipe) -> str:
    """Legacy ``partName``: the recipe's ``legacy.result_dir``, else its part number (same for new parts)."""
    if recipe.legacy is not None and recipe.legacy.result_dir:
        return recipe.legacy.result_dir
    return recipe.part_number


def legacy_reason_texts(
    recipe: Recipe | None, catalogue: ReasonCatalog | None, lang: Literal["ja", "en"] = "ja"
) -> dict[str, str]:
    """Reason code -> NGreason text for one recipe.

    The recipe's ``legacy.reasons`` (legacy text -> code) inverted; when several legacy texts map to one code
    the **last one listed wins** (list the text legacy finally wrote last, e.g. 5902A509 ``TOTAL LENGTH NG``
    was always overwritten by ``CLIP PITCH NG``). A code with no legacy text gets the catalogue text in
    ``lang`` (Japanese by default: the primary UI language; 7GO already wrote Japanese reasons to this table).
    """
    texts: dict[str, str] = {}
    if catalogue is not None:
        texts.update({code: getattr(d, lang) for code, d in catalogue.reasons.items()})
    if recipe is not None and recipe.legacy is not None:
        for text, code in recipe.legacy.reasons.items():
            texts[code] = text
    return texts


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
    style: LegacyRowStyle | None = None,
) -> dict[str, str | float]:
    """One legacy row, keys in :data:`INSERT_COLUMNS` order. Pure: no clock, no database."""
    style = style or LegacyRowStyle()
    ts = record.timestamp.astimezone() if record.timestamp.tzinfo else record.timestamp
    inspector = record.operator.inspector_id or style.empty_inspector
    ppms = record.operator.ppms or style.empty_ppms

    if record.kind == "inspection":
        assert record.status is not None  # checked by the model
        status: str = legacy_status(record.status)
        if status == "OK":
            reason = style.ok_reason
        elif record.reason is None:
            reason = ""
        else:
            reason = (reason_texts or {}).get(record.reason, record.reason)
        detected = _mm(record.pitches_mm)
        result = _flags(record.pitch_ok)
        if style.delta_pitch == "mm" and record.pitch_deltas_mm is not None:
            delta = _mm(record.pitch_deltas_mm)
        else:
            delta = LEGACY_NONE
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
