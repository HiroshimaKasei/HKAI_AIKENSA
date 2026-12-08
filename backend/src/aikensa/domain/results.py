"""Inspection result fields shared by every part (the results database itself arrives in Phase 2).

Every inspection row stores the inspector number (社員番号 / 検査員) and the PPMS number the operator entered,
for **all** parts, plus ``input_status`` so a forgotten entry is visible in the results instead of being
silently blank. Inspection is never blocked for a missing entry (production must not stop); the UI warns.

Legacy rows wrote a missing value as the strings ``None`` / ``Null`` / ``0`` (23GO: 1 109 of 508 255 rows
had no inspector, 39 202 no PPMS); :func:`clean_entry` turns those into a real ``None``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

InputStatus = Literal["complete", "no_inspector", "no_ppms", "missing"]

# what the legacy apps wrote when the field was empty
_LEGACY_EMPTY = {"", "none", "null", "0"}


def clean_entry(value: object) -> str | None:
    """An operator entry, stripped; blanks and the legacy placeholders become None."""
    if value is None:
        return None
    text = str(value).strip()
    return None if text.lower() in _LEGACY_EMPTY else text


class OperatorEntry(BaseModel):
    """What the operator typed before inspecting; stored with every result row."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    inspector_id: str | None = Field(None, description="社員番号 / 検査員 number")
    ppms: str | None = Field(None, description="PPMS (lot / production management) number")

    @field_validator("inspector_id", "ppms", mode="before")
    @classmethod
    def _clean(cls, v: object) -> str | None:
        return clean_entry(v)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def input_status(self) -> InputStatus:
        if self.inspector_id and self.ppms:
            return "complete"
        if self.ppms:
            return "no_inspector"
        if self.inspector_id:
            return "no_ppms"
        return "missing"
