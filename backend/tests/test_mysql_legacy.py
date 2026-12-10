"""MySQL rows (AIKENSAresults.inspection_results): the legacy columns, in one format for every part.

Expected rows are real rows copied from the legacy SQLite DBs (the MySQL mirror got the same values):
7GO aikensa/inspection_results/database_results.db and 23GO's. The 7GO rows are the common format, which
AIKENSA writes for every part (2026-12-10); the 23GO KENGEN rows show the per-part variants it no longer
reproduces. No network, no MySQL server.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import load_part_file
from aikensa.domain.results import OperatorEntry
from aikensa.engine.library import PartLibrary
from aikensa.results.mysql_legacy import (
    CREATE_TABLE_SQL,
    INSERT_COLUMNS,
    TABLE_COLUMNS,
    LegacyRecord,
    build_legacy_row,
    insert_sql,
    legacy_part_name,
    mysql_reason_texts,
    row_params,
    total_length,
)

from .conftest import REPO_ROOT

# Copied from the legacy MySQL INSERT (7GO inspection_thread.py:2365, 23GO inspection_thread.py:1823)
LEGACY_MYSQL_INSERT = (
    "partName, numofPart, currentnumofPart, timestampHour, timestampDate, deltaTime, kensainName, "
    "detected_pitch, delta_pitch, total_length, resultpitch, status, NGreason, PPMS"
)

# 7GO id 226302 / 226060 (828387YA6A), 23GO id 508540 / 508484 (82833W090PKENGEN): columns after `id`,
# without ClipInsertionMachine (never written)
OK_7GO = ("828387YA6A", "[520, 0]", "[50, 0]", "13:05:35", "20261127", 0.0, "10819",
          "[14.1, 131.8, 133.1, 133.7, 58.8, 61.9, 100.8, 85.8, 21.2, 741.1]", "None", 0.0,
          "[1, 1, 1, 1, 1, 1, 1, 1, 1, 1]", "OK", "", "None")  # fmt: skip
NG_7GO = ("828387YA6A", "[283, 1]", "[13, 1]", "10:21:02", "20261127", 0.0, "10819",
          "[15.1, 131.9, 133.7, 133.9, 58.7, 63.2, 100.8, 86.1, 21.3, 744.6]", "None", 0.0,
          "[1, 1, 1, 1, 1, 0, 1, 1, 1, 1]", "NG", "CLIP PITCH NG", "None")  # fmt: skip
OK_23GO = ("82833W090PKENGEN", "[60, 1]", "[60, 1]", "16:59:08", "20261207", 0.0, "10822",
           "[85.0, 86.6, 97.8, 98.1, 77.2, 61.7, 52.6, 38.7, 37.6, 28.2, 14.1]", "None", 0.0,
           "[1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]", "OK", "None", "Null")  # fmt: skip
NG_23GO = ("82833W090PKENGEN", "[5, 2]", "[5, 2]", "16:24:39", "20261207", 0.0, "10822",
           "[85.0, 86.8, 99.2, 95.9, 78.1, 61.5, 52.1, 38.5, 37.1, 28.3, 14.4]", "None", 0.0,
           "[1, 1, 1, 0, 1, 1, 1, 1, 1, 1, 1]", "NG", "CLIP PITCH NG", "Null")  # fmt: skip
# 23GO KENGEN code paths never passed PPMS ("Null") and wrote str(None) as NGreason of OK rows: AIKENSA writes
# the common format instead ("None" PPMS, "" OK reason)
UNIFORM = {"Null": "None"}


def _uniform(legacy: tuple) -> tuple:
    """A legacy row in AIKENSA's one format: OK reason '', missing PPMS 'None'."""
    row = list(legacy)
    if row[11] == "OK":
        row[12] = ""
    row[13] = UNIFORM.get(row[13], row[13])
    return tuple(row)


def _record(legacy: tuple, **kw: object) -> LegacyRecord:
    """A record carrying the values the legacy row was made from."""
    hh, mm, ss = map(int, legacy[3].split(":"))
    d = legacy[4]
    pitches = [float(v) for v in legacy[7].strip("[]").split(", ")]
    flags = [v == "1" for v in legacy[10].strip("[]").split(", ")]
    base = {
        "part_name": legacy[0],
        "timestamp": datetime(int(d[:4]), int(d[4:6]), int(d[6:]), hh, mm, ss),
        "today": tuple(int(v) for v in legacy[1].strip("[]").split(", ")),
        "session": tuple(int(v) for v in legacy[2].strip("[]").split(", ")),
        "operator": OperatorEntry(inspector_id=legacy[6]),
        "status": legacy[11],
        "pitches_mm": pitches,
        "pitch_ok": flags,
    }
    return LegacyRecord.model_validate({**base, **kw})


def test_columns_match_the_legacy_insert_and_table() -> None:
    assert ", ".join(INSERT_COLUMNS) == LEGACY_MYSQL_INSERT
    assert ("id", *INSERT_COLUMNS[:-1], "ClipInsertionMachine", "PPMS") == TABLE_COLUMNS
    assert (
        insert_sql()
        == f"INSERT INTO inspection_results ({LEGACY_MYSQL_INSERT}) VALUES ({', '.join(['%s'] * 14)})"
    )
    assert insert_sql("qmark").endswith(f"({', '.join(['?'] * 14)})")


@pytest.mark.parametrize(
    ("legacy", "reason"),
    [(OK_7GO, None), (NG_7GO, "CLIP_PITCH_NG"), (OK_23GO, None), (NG_23GO, "CLIP_PITCH_NG")],
)
def test_row_equals_real_legacy_row_in_one_format(legacy: tuple, reason: str | None) -> None:
    rec = _record(legacy, reason=reason, operator=OperatorEntry(inspector_id=legacy[6], ppms=None))
    row = build_legacy_row(rec, {"CLIP_PITCH_NG": "CLIP PITCH NG"})
    assert tuple(row) == INSERT_COLUMNS
    assert row_params(row) == _uniform(legacy)
    assert [type(v) for v in row_params(row)] == [type(v) for v in legacy]


def test_measured_values_formatting() -> None:
    """0.1 mm like legacy round(); unmeasured -> None in the list; -0.0 kept (7GO P658207LE0A id 233446)."""
    rec = _record(
        NG_7GO,
        reason="CLIP_PITCH_NG",
        pitches_mm=[np.float64(12.5321), 2.2, 0.66, None, 271.62],
        pitch_ok=[True, True, True, False, True],
        pitch_deltas_mm=[-0.46, 0.0, -0.04, None, -0.4],
    )
    row = build_legacy_row(rec)
    assert row["detected_pitch"] == "[12.5, 2.2, 0.7, None, 271.6]"
    assert row["delta_pitch"] == "[-0.5, 0.0, -0.0, None, -0.4]"  # every part writes its deltas
    assert row["resultpitch"] == "[1, 1, 1, 0, 1]"
    no_deltas = rec.model_copy(update={"pitch_deltas_mm": None})
    assert build_legacy_row(no_deltas)["delta_pitch"] == "None"  # not measured against the nominal values
    # part not found: nothing measured -> empty lists (never legacy's all-zero filler)
    gone = build_legacy_row(_record(NG_7GO, reason="PART_NOT_FOUND", pitches_mm=[], pitch_ok=[]))
    assert (gone["detected_pitch"], gone["resultpitch"]) == ("[]", "[]")
    assert gone["NGreason"] == "PART_NOT_FOUND"  # no text known: the code, never a blank NG reason


def test_missing_operator_entries_use_legacy_placeholders() -> None:
    rec = _record(OK_7GO, operator=OperatorEntry())
    assert rec.operator.input_status == "missing"  # the truth stays in the local DB
    row = build_legacy_row(rec)
    assert (row["kensainName"], row["PPMS"]) == ("None", "None")  # every part alike (no more "Null")
    # legacy placeholders typed back in are still "missing"; real values are written as entered (stripped)
    rec = _record(OK_7GO, operator=OperatorEntry(inspector_id=" 10821 ", ppms="Null"))
    assert (build_legacy_row(rec)["kensainName"], build_legacy_row(rec)["PPMS"]) == ("10821", "None")
    rec = _record(OK_7GO, operator=OperatorEntry(inspector_id="10822", ppms="00028787"))
    assert build_legacy_row(rec)["PPMS"] == "00028787"


def test_manual_and_counter_reset_rows() -> None:
    # 7GO id 235225 (MANUAL) and 226303 (COUNTERRESET)
    manual = LegacyRecord(
        part_name="808387YA0A", timestamp=datetime(2026, 12, 8, 4, 15, 47), today=(304, 31), session=(81, 11),
        operator=OperatorEntry(inspector_id="10821", ppms="P1"), kind="manual",
    )  # fmt: skip
    assert row_params(build_legacy_row(manual)) == (
        "808387YA0A", "[304, 31]", "[81, 11]", "04:15:47", "20261208", 0.0, "10821",
        "MANUAL", "MANUAL", 0.0, "MANUAL", "MANUAL", "MANUAL", "MANUAL",
    )  # fmt: skip
    reset = LegacyRecord(
        part_name="828387YA6A", timestamp=datetime(2026, 11, 27, 13, 6, 12), today=(520, 0), session=(0, 0),
        operator=OperatorEntry(inspector_id="10819"), kind="counter_reset",
    )  # fmt: skip
    assert row_params(build_legacy_row(reset)) == (
        "828387YA6A", "[520, 0]", "[0, 0]", "13:06:12", "20261127", 0.0, "10819",
        "COUNTERRESET", "COUNTERRESET", 0.0, "COUNTERRESET", "COUNTERRESET", "COUNTERRESET", "None",
    )  # fmt: skip
    with pytest.raises(ValidationError):
        LegacyRecord.model_validate({**reset.model_dump(), "session": (3, 1)})
    with pytest.raises(ValidationError):
        LegacyRecord.model_validate({**reset.model_dump(), "kind": "inspection"})  # no status


def test_recheck_is_written_as_recheck_and_timestamps_are_local() -> None:
    rec = _record(NG_7GO, status="RECHECK", reason="CLIP_HALF_INSERTED")
    row = build_legacy_row(rec, {"CLIP_HALF_INSERTED": "CLIP HALF INSERTED"})
    assert (row["status"], row["NGreason"]) == ("RECHECK", "CLIP HALF INSERTED")  # not NG (2026-12-10)
    aware = _record(NG_7GO, timestamp=datetime(2026, 11, 27, 10, 21, 2).astimezone(), reason="CLIP_PITCH_NG")
    assert (build_legacy_row(aware)["timestampHour"], build_legacy_row(aware)["timestampDate"]) == (
        "10:21:02",
        "20261127",
    )


def test_reason_texts_are_one_english_text_per_code() -> None:
    """NGreason = the catalogue's mysql text: English upper case, the same on every part (no recipe texts,
    no Japanese)."""
    cat = load_reasons(REPO_ROOT / "config" / "reasons.yaml")
    texts = mysql_reason_texts(cat)
    assert set(texts) == set(cat.reasons)
    assert texts["CLIP_PITCH_NG"] == "CLIP PITCH NG"
    assert texts["PART_NOT_FOUND"] == "PART IS NOT FOUND"
    assert texts["KATABU_NOT_FOUND"] == "KATABU MARKING NOT FOUND"
    for code, text in texts.items():
        assert text == text.upper() and text.isascii(), code  # English upper case, like the legacy texts
    assert mysql_reason_texts(None) == {}

    lib = PartLibrary(REPO_ROOT / "backend" / "tests" / "fixtures" / "library", cat)
    fixtures = Path(__file__).parent / "fixtures" / "parts"
    kengen_file = load_part_file(fixtures / "MMC" / "M_5A45" / "828XXW0X0P_KENGEN.yaml")
    assert legacy_part_name(kengen_file.resolve("080P")) == "82832W080PKENGEN"
    assert legacy_part_name(lib.recipe("5902A509/RH")) == "5902A510"

    rec = _record(NG_23GO, part_name=legacy_part_name(kengen_file.resolve("090P")), reason="KATABU_NOT_FOUND")
    row = build_legacy_row(rec, texts)
    assert (row["partName"], row["NGreason"], row["PPMS"]) == (
        "82833W090PKENGEN",
        "KATABU MARKING NOT FOUND",
        "None",
    )


def test_every_recipe_maps_its_legacy_texts() -> None:
    """Recipes keep legacy text -> code for replaying old results; 828387YA6A / 808387UA1A included."""
    cat = load_reasons(REPO_ROOT / "config" / "reasons.yaml")
    lib = PartLibrary(REPO_ROOT / "backend" / "tests" / "fixtures" / "library", cat)
    for rid, text, code in [
        ("828387YA6A/RH", "KATABU CLIP FLIP NG", "KATABU_CLIP_FLIPPED"),
        ("828387YA6A/RH", "CLIP TYPE NG", "CLIP_COLOR_MISMATCH"),
        ("808387UA1A", "NUMBER OF CLIP MISMATCH", "CLIP_COUNT_MISMATCH"),
        ("808387UA1A", "PART IS NOT FOUND", "PART_NOT_FOUND"),
    ]:
        legacy = lib.recipe(rid).legacy
        assert legacy is not None and legacy.reasons[text] == code, (rid, text)


def test_row_fits_the_legacy_table() -> None:
    """The legacy CREATE TABLE (AUTO_INCREMENT -> SQLite's AUTOINCREMENT) accepts the row unchanged."""
    con = sqlite3.connect(":memory:")
    con.execute(CREATE_TABLE_SQL.replace("AUTO_INCREMENT", "AUTOINCREMENT"))
    assert tuple(r[1] for r in con.execute("PRAGMA table_info(inspection_results)")) == TABLE_COLUMNS
    for legacy, reason in [(OK_7GO, None), (NG_23GO, "CLIP_PITCH_NG")]:
        row = build_legacy_row(_record(legacy, reason=reason), {"CLIP_PITCH_NG": "CLIP PITCH NG"})
        con.execute(insert_sql("qmark"), row_params(row))
    rows = con.execute("SELECT * FROM inspection_results ORDER BY id").fetchall()
    ok, ng = _uniform(OK_7GO), _uniform(NG_23GO)
    assert rows == [(1, *ok[:13], None, ok[13]), (2, *ng[:13], None, ng[13])]
    types = con.execute(
        "SELECT typeof(deltaTime), typeof(total_length), typeof(numofPart) FROM inspection_results"
    )
    assert set(types.fetchall()) == {("real", "real", "text")}


def test_deltas_and_total_length_for_every_part() -> None:
    """delta_pitch: measured - nominal per value for every part (None where nothing was measured, 'None' when
    the table does not match the nominal values); total_length: the measured TOTAL when the part has one."""
    from aikensa.runtime.production import _deltas

    m = {
        "labels": ["P1", "P2", "P3", "TOTAL"],
        "values": [13.4, 82.0, None, 272.1],
        "spec": [13, 82, 0.25, 272],
    }
    assert _deltas(m) == [0.4, 0.0, None, 0.1]
    assert _deltas({"values": [13.4], "spec": [13, 82]}) is None and _deltas({}) is None
    assert total_length(m) == 272.1
    assert total_length({"labels": ["P1", "P2"], "values": [1.0, 2.0]}) is None  # no total measured
    assert total_length({"labels": ["P1", "TOTAL"], "values": [1.0, None]}) is None
    assert total_length({}) is None

    rec = LegacyRecord(
        part_name="828387YA6A", timestamp=datetime(2026, 12, 9, 10, 0, 0), today=(1, 0), session=(1, 0),
        operator=OperatorEntry(inspector_id="1"), status="NG", reason="CLIP_PITCH_NG",
        pitches_mm=m["values"], pitch_ok=[True, True, False, True], pitch_deltas_mm=_deltas(m),
        total_length_mm=total_length(m),
    )  # fmt: skip
    row = build_legacy_row(rec)
    assert row["delta_pitch"] == "[0.4, 0.0, None, 0.1]"
    assert row["total_length"] == 272.1
