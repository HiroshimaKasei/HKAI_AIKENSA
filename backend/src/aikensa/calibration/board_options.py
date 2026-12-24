"""The template boards that can be chosen for a camera set (``config/calibration_boards.yaml``)."""

from __future__ import annotations

import logging

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from aikensa.core.paths import AppPaths
from aikensa.domain.calibration import BoardOption, BoardSpec, CanvasSpec

log = logging.getLogger(__name__)


class BoardOptionsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    boards: list[BoardOption]

    @model_validator(mode="after")
    def _once(self) -> BoardOptionsFile:
        keys = [b.key for b in self.boards]
        if len(set(keys)) != len(keys):
            raise ValueError("two boards have the same key")
        return self


def load_board_options(paths: AppPaths) -> list[BoardOption]:
    """Every board of the catalogue, in its order (none without the file)."""
    f = paths.calibration_boards_file
    if not f.is_file():
        log.warning("%s is missing: a camera set keeps the board it has", f)
        return []
    return BoardOptionsFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {}).boards


def suggested(options: list[BoardOption], n: int) -> BoardOption | None:
    """The board for a set of ``n`` cameras: the smallest one that fits. None = no board is long enough."""
    fitting = [o for o in options if o.fits(n)]
    return min(fitting, key=lambda o: o.cameras[1], default=None)


def option_of(options: list[BoardOption], board: BoardSpec, canvas: CanvasSpec) -> BoardOption | None:
    """The catalogue entry a set's board and canvas come from (None = set by hand in the station file)."""
    return next((o for o in options if o.board.same_layout(board) and o.canvas.same_place(canvas)), None)
