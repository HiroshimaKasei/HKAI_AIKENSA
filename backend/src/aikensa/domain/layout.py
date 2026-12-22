"""Inspection layouts (検査レイアウト, made in the 検査ビルダー): several parts inspected with one press.

A layout is an ordered list of positions P1, P2 … Each position names a part and the place on the merged
canvas of a camera set where it lies: ``x`` / ``y`` = top-left corner of the part's crop frame before it is
turned by ``rotation`` around its centre. Size, windows, models and tolerances stay the part's own. Two
positions can hold the same part or different ones, on the same camera set or on different ones.

Kept per PC (``data/settings/<station>/layouts/<id>.yaml``): the places only mean something on its canvas.
Design: docs/UNIVERSAL_PLAN.md §8.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aikensa.domain.recipe import LocalizedText, PartTimerConfig

MAX_POSITIONS = 16
PREFIX = "layout:"  # a selection is a recipe id or "layout:<id>" (":" is never in a part file name)
ID = r"^L[0-9]{1,6}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LayoutPosition(_Strict):
    part: str = Field(min_length=1, max_length=200, description="Recipe id")
    camera_set: str = Field("default", pattern=r"^[A-Za-z0-9_-]{1,32}$", description="Camera set (canvas)")
    x: float = Field(description="Canvas px: left edge of the crop frame (before the rotation)")
    y: float = Field(description="Canvas px: top edge of the crop frame (before the rotation)")
    rotation: float = Field(
        0.0, ge=-45, le=45, description="Degrees around the frame's centre (+ = clockwise)"
    )
    label: str | None = Field(None, max_length=40, description="Name on the screen; None = P1, P2 …")
    enabled: bool = Field(True, description="False = kept in the layout, not inspected")
    empty: Literal["ng", "skip"] = Field(
        "ng",
        description="Nothing at all found here: ng = the part is missing (NG); skip = no part was put here "
        "(not counted, no result)",
    )


class InspectionLayout(_Strict):
    schema_: Literal[1] = Field(1, alias="schema")
    id: str = Field("L0", pattern=ID, description="Given by the program; L0 = not saved yet")
    name: LocalizedText
    positions: list[LayoutPosition] = Field(min_length=1, max_length=MAX_POSITIONS)
    arrangement: Literal["vertical", "horizontal", "grid"] = Field(
        "vertical", description="検査 screen: positions one under the other, side by side, or as a grid"
    )
    columns: int = Field(2, ge=1, le=8, description="Grid: positions side by side")
    result_hold_s: float | None = Field(
        None, ge=0, le=600, description="Seconds the results stay on screen; None = this PC's default"
    )
    timer: PartTimerConfig | None = Field(None, description="Timer from one press to the next; None = off")

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    @model_validator(mode="after")
    def _check(self) -> InspectionLayout:
        if not self.name.ja.strip():
            raise ValueError("the layout needs a name")
        if not any(p.enabled for p in self.positions):
            raise ValueError("no position is switched on")
        return self

    @property
    def key(self) -> str:
        """What is selected for inspection: ``layout:<id>``."""
        return PREFIX + self.id

    @property
    def screen_columns(self) -> int:
        """Positions side by side on the 検査 screen."""
        n = len(self.numbered())
        return {"vertical": 1, "horizontal": n, "grid": min(self.columns, n)}[self.arrangement]

    def numbered(self) -> list[tuple[int, LayoutPosition]]:
        """(position number, position) of the positions that are inspected, in their order."""
        return [(n, p) for n, p in enumerate(self.positions, 1) if p.enabled]

    def parts(self) -> list[str]:
        """The different parts one press inspects."""
        return list(dict.fromkeys(p.part for _, p in self.numbered()))


def layout_id(selection: str) -> str | None:
    """The layout id of a selection, or None when it is a part."""
    return selection[len(PREFIX) :] if selection.startswith(PREFIX) else None
