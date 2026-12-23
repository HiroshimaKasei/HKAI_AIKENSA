"""AGC part files: one YAML per part (``data/agc/parts/<id>.yaml``), the PLC picks the part by its number.

A part says where the 5 positions are in the camera image, which models check them and how, per phase
(``set`` = PLC instruction 1, ``tape`` = 2). Re-inspection (instruction 3) runs exactly the ``tape``
checks: it has no values of its own (decided 2026-12-21: the legacy kept a copy that had drifted, e.g.
J30LH right Δx [-28, 1] against the tape's [-28, 0]); only whether it counts for the lot is its own.
Values are the legacy ones (AIKENSA_AGC ``cameraconfig/part_pos.yaml`` +
``parts_config/AGC/widget_inspection_config.yaml``);
:func:`aikensa.agc.legacy.import_parts` writes them from a legacy folder.

Checks that the legacy app ran with a "debug bypass" (forced OK) are ``enabled: false`` here: the result says
the side was not checked, never that it was OK (AGENTS.md rule 6).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from aikensa.core.files import replace_file
from aikensa.domain.recipe import LocalizedText, ModelRef

Point = tuple[float, float]
Quad = tuple[Point, Point, Point, Point]  # legacy order: top-left, bottom-left, bottom-right, top-right
Pad = tuple[int, int, int, int]  # top, bottom, left, right
Phase = Literal["set", "tape", "reinspection"]
PHASES: tuple[Phase, ...] = ("set", "tape", "reinspection")
CHECK_PHASES: tuple[Phase, ...] = ("set", "tape")  # phases with checks of their own (re-inspection = tape)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SideCheck(_Strict):
    """Keypoint model on the left / right end tile: Δx = x(second class) - x(first class) of the best
    detection of each (mean of its keypoints) must lie in ``dx_range``."""

    enabled: bool = True
    model: str  # key in AgcPart.models
    classes: tuple[str, str] | None = Field(
        None, description="class names (first, second); None = ids 0, 1 (older files: agc/class_names.py)"
    )
    dx_range: tuple[float, float]
    pad: Pad = (0, 0, 0, 0)


class CenterCheck(_Strict):
    """Classifier on tiles between the two end tiles: all must be ``ok_class`` (name; older files: id)."""

    enabled: bool = True
    model: str
    ok_class: int | str = 0
    tile_width: int = Field(128, ge=1)
    overlap_pct: float = Field(0.0, ge=0, lt=100)
    pad: Pad = (0, 0, 0, 0)


class PhaseCheck(_Strict):
    """One phase (set / tape / re-inspection) of a position strip: legacy ``JXX_Check`` arguments."""

    presence_imgsz: int | None = None  # part-exist classifier input size (legacy: none for set, 512 for tape)
    crop_from_top: bool = False
    crop_from_bottom: bool = True
    crop_height: int = 80  # only used when smaller than the strip (legacy strips are 109 px: never)
    crop_top_half_fallback: bool = True
    trim_left: int = 0
    trim_right: int = 0
    left_width: int = 128
    right_width: int = 128
    yolo_conf: float = 0.2
    yolo_iou: float = 0.5
    imgsz_side: int = 384
    imgsz_center: int = 256
    left: SideCheck
    right: SideCheck
    center: CenterCheck | None = None
    persist_counts: bool = False  # tape: the OK / NG positions count for the lot (legacy persist_counts)
    iv4_bypass: bool = False  # tape: an "IV4" lot takes the IV4 sensor's result instead of inspecting


class Reinspection(_Strict):
    """PLC instruction 3: the ``tape`` checks, exactly (models, Δx ranges, thresholds, crops). Never an IV4
    bypass (the legacy inspected an IV4 lot again with the camera)."""

    persist_counts: bool = False  # the legacy did not count a re-inspection for the lot


class TrayMarkers(_Strict):
    """The tray marker crops (left / right) and the classifier that reads them. ``check: false`` = shown only
    (legacy ``skip_expected_id_check: true`` on every part)."""

    check: bool = False
    model: str = "tray"
    left: Quad
    right: Quad
    size: tuple[int, int] = (512, 512)
    expected_ids: tuple[int, int]  # the numbers of the markers: class "m_2" = 2
    mismatch_error: dict[int, int] = Field(
        default_factory=dict, description="instruction -> pallet error value when the markers do not match"
    )
    error_on_tape: bool = True  # write the pallet error with the tape / re-inspection result too


class AgcPart(_Strict):
    schema_: Literal[1] = Field(1, alias="schema")
    id: str
    plc_code: int = Field(ge=1, le=65535, description="part number the PLC writes (register part_number)")
    result_part: int = Field(description="partName in the results / MySQL table (legacy widget number 5..8)")
    name: LocalizedText
    positions: list[Quad] = Field(min_length=1, max_length=16)
    crop_size: tuple[int, int] = (1771, 121)  # legacy warp size of one position
    inspect_size: tuple[int, int] = (1701, 109)  # legacy: the warp is resized to this before every check
    presence_model: str = "exist"
    absent_class: int | str = 1  # part-exist classifier: this class (name, older files: id) = no part there
    tray: TrayMarkers
    set: PhaseCheck
    tape: PhaseCheck
    reinspection: Reinspection = Reinspection()
    models: dict[str, ModelRef]
    legacy: dict[str, str] = Field(default_factory=dict)  # notes on deviations / origin

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="before")
    @classmethod
    def _old_reinspection(cls, data: object) -> object:
        """A part file from before 2026-12-21 has a full copy of the checks under ``reinspection``: only
        whether it counts is kept, the checks are the tape's."""
        if (
            isinstance(data, dict)
            and isinstance(data.get("reinspection"), dict)
            and "left" in data["reinspection"]
        ):
            data = {
                **data,
                "reinspection": {"persist_counts": bool(data["reinspection"].get("persist_counts"))},
            }
        return data

    @model_validator(mode="after")
    def _models_named(self) -> AgcPart:
        used = {self.presence_model, self.tray.model}
        for ph in CHECK_PHASES:
            c = self.phase(ph)
            used |= {c.left.model, c.right.model}
            if c.center is not None:
                used.add(c.center.model)
        missing = sorted(used - set(self.models))
        if missing:
            raise ValueError(f"models not declared under models: {missing}")
        return self

    def phase(self, name: Phase) -> PhaseCheck:
        """The checks of a phase: re-inspection = the tape's."""
        return self.tape if name == "reinspection" else getattr(self, name)  # type: ignore[no-any-return]

    def counts(self, name: Phase) -> bool:
        """Do this phase's OK / NG positions count for the lot (and go to MySQL)?"""
        if name == "reinspection":
            return self.reinspection.persist_counts
        return self.phase(name).persist_counts


def load_part(path: Path) -> AgcPart:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return AgcPart.model_validate(raw)


def save_part(path: Path, part: AgcPart) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = part.model_dump(mode="json", by_alias=True, exclude_none=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(body, allow_unicode=True, sort_keys=False), encoding="utf-8")
    replace_file(tmp, path)  # waits while the cycle or the editor reads it


class AgcParts:
    """The part files of this PC (``data/agc/parts``), looked up by id or by the PLC's part number.

    A file that cannot be used (:meth:`problems`) takes only itself out: the other parts go on, and for this
    one the PLC gets "every position NG" with the reason."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._cache: dict[Path, tuple[int, AgcPart]] = {}

    def files(self) -> list[Path]:
        return sorted(self.folder.glob("*.yaml")) if self.folder.is_dir() else []

    def _load(self, f: Path) -> AgcPart:
        hit = self._cache.get(f)
        try:
            mtime = f.stat().st_mtime_ns
            if hit is None or hit[0] != mtime:
                hit = self._cache[f] = (mtime, load_part(f))
        except OSError:  # another program holds the file for a moment: what was read last
            if hit is None or not f.exists():
                raise
        return hit[1]

    def read(self) -> tuple[list[AgcPart], dict[str, str]]:
        """The parts that can be used, and for every other file why not (file name -> reason)."""
        found: dict[Path, AgcPart] = {}
        bad: dict[str, str] = {}
        for f in self.files():
            try:
                found[f] = self._load(f)
            except Exception as exc:
                bad[f.name] = f"cannot be read: {' '.join(str(exc).split())[:300]}"
        # a copy made in the folder has the id of the first: the file named after the part is the part
        for f, p in list(found.items()):
            twins = [g for g, q in found.items() if q.id == p.id and g != f]
            if twins and f.stem != p.id:
                bad[f.name] = f"has the id {p.id} of {twins[0].name}"
        found = {f: p for f, p in found.items() if f.name not in bad}
        for f, p in found.items():  # which of them the PLC means cannot be told: neither
            twins = [g for g, q in found.items() if q.plc_code == p.plc_code and g != f]
            if twins:
                bad[f.name] = f"has the PLC part number {p.plc_code} of {twins[0].name}"
        return [p for f, p in found.items() if f.name not in bad], bad

    def all(self) -> list[AgcPart]:
        return self.read()[0]

    def problems(self) -> dict[str, str]:
        return self.read()[1]

    def get(self, part_id: str) -> AgcPart:
        for p in self.all():
            if p.id == part_id:
                return p
        raise KeyError(f"AGC part {part_id!r} not found in {self.folder}")

    def by_code(self, code: int) -> AgcPart | None:
        return next((p for p in self.all() if p.plc_code == code), None)
