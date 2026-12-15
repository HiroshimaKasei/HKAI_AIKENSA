"""Commands for agents (MCP server): the areas and this PC's switches (docs/ASSISTANT_PLAN.md §5).

``data/settings/<station>/assistant.yaml``; a missing or damaged file = everything off.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

Kind = Literal["R", "T", "O"]
"""R = looks only; T = runs the AI on an image, nothing counted or stored; O = what a worker does on the
screen. E (editing settings or part files) does not exist yet."""

Area = Literal[
    "knowledge", "dashboard", "select", "inspection", "daily", "results", "pictures",
    "recipes", "models", "detection", "acquisition", "calibration", "system", "screen",
]  # fmt: skip
AREAS: tuple[Area, ...] = get_args(Area)


class AssistantFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = Field(False, description="The MCP server answers at /mcp (this PC only)")
    test: bool = Field(True, description="T commands are available while the server is on")
    operate: bool = Field(False, description="O commands are available (each confirmed on the screen)")
    areas_off: list[Area] = Field([], description="Areas whose commands are switched off")
    updated_at: datetime | None = None
