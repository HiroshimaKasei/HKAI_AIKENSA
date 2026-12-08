"""Inspector number / PPMS / input status stored with every result."""

from __future__ import annotations

import pytest

from aikensa.domain.results import OperatorEntry, clean_entry


@pytest.mark.parametrize("raw", [None, "", "  ", "None", "Null", "NULL", "0"])
def test_legacy_placeholders_are_empty(raw: object) -> None:
    assert clean_entry(raw) is None


def test_input_status() -> None:
    assert OperatorEntry(inspector_id="10818", ppms="P123").input_status == "complete"
    assert OperatorEntry(inspector_id=" 10818 ", ppms="Null").input_status == "no_ppms"
    assert OperatorEntry(inspector_id="None", ppms="P123").input_status == "no_inspector"
    entry = OperatorEntry()
    assert entry.input_status == "missing"
    assert entry.model_dump() == {"inspector_id": None, "ppms": None, "input_status": "missing"}
    assert OperatorEntry(inspector_id=10818).inspector_id == "10818"  # numbers are kept as text
