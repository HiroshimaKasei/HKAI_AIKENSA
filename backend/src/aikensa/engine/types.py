"""Values that flow between recipe steps (all coordinates are part-image pixels, floats)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

Outcome = Literal["OK", "NG", "uncertain", "recheck"]


@dataclass(frozen=True)
class Detection:
    x1: float
    y1: float
    x2: float
    y2: float
    cls: int
    name: str
    conf: float
    # Centre as the producing backend defines it (ultralytics: xywh; SAHI: minx + w/2). Legacy parity
    # depends on using exactly these values, so they are not recomputed from the corners.
    cx: float
    cy: float

    @property
    def w(self) -> float:
        return self.x2 - self.x1

    @property
    def h(self) -> float:
        return self.y2 - self.y1

    def shifted(self, dx: float, dy: float) -> Detection:
        return Detection(
            self.x1 + dx, self.y1 + dy, self.x2 + dx, self.y2 + dy, self.cls, self.name, self.conf,
            self.cx + dx, self.cy + dy,
        )  # fmt: skip

    def to_json(self) -> dict[str, Any]:
        return {
            "box": [round(self.x1, 2), round(self.y1, 2), round(self.x2, 2), round(self.y2, 2)],
            "cls": self.cls,
            "name": self.name,
            "conf": round(self.conf, 4),
            "center": [round(self.cx, 2), round(self.cy, 2)],
        }


@dataclass(frozen=True)
class Point:
    x: float
    y: float
    conf: float | None = None

    def to_json(self) -> dict[str, Any]:
        return {"x": round(self.x, 2), "y": round(self.y, 2), "conf": self.conf}


@dataclass(frozen=True)
class SamShape:
    """What ``sam_refine`` did for one detection, for the result image: the enlarged box given to SAM (the
    border), the outline of the mask piece it measured and the rectangle the length was taken from. ``used`` =
    False: the mask was not used (no mask, or its length differs too much from the detection)."""

    prompt: tuple[float, float, float, float]
    outline: tuple[tuple[float, float], ...] = ()
    rect: tuple[tuple[float, float], ...] = ()
    used: bool = True


@dataclass
class Detections:
    items: list[Detection]
    sam: list[SamShape] = field(default_factory=list)  # sam_refine only: drawn on the result image

    @property
    def missing(self) -> bool:
        return not self.items

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "type": "detections",
            "count": len(self.items),
            "items": [d.to_json() for d in self.items],
        }
        if self.sam:  # the border given to SAM (part-image px) and whether its mask was used
            out["sam"] = [{"prompt": [round(v, 1) for v in s.prompt], "used": s.used} for s in self.sam]
        return out


@dataclass
class PointValue:
    point: Point | None

    @property
    def missing(self) -> bool:
        return self.point is None

    def to_json(self) -> dict[str, Any]:
        return {"type": "point", "point": None if self.point is None else self.point.to_json()}


@dataclass
class Presence:
    present: bool
    detail: dict[str, Any] = field(default_factory=dict)
    # segmentation: the masks found, rasterised on the part image (uint8 0 / 255; only inside the window, the
    # padding is not part of it) - the ends are found on it (mask_edge_point). Not in the result JSON.
    mask: np.ndarray | None = field(default=None, repr=False, compare=False)

    @property
    def missing(self) -> bool:
        return not self.present

    def to_json(self) -> dict[str, Any]:
        return {"type": "presence", "present": self.present, **self.detail}


@dataclass
class Scalar:
    """A single measurement (e.g. katabu mark distance, mm)."""

    value: float | None
    raw: float | None = None
    segment: tuple[Point, Point] | None = None

    @property
    def missing(self) -> bool:
        return self.value is None

    def to_json(self) -> dict[str, Any]:
        return {"type": "scalar", "value": self.value, "raw": self.raw}


@dataclass
class MarkingFound(Scalar):
    """A marking (painted mark, 型部 …) looked for in one place: found or not, a wrong-colour one there, and
    its distance from a reference point when the part measures it (``value``; None = not measured / not
    found). ``missing`` = the expected marking is not there."""

    found: bool = False
    wrong: bool = False
    gap: int | None = None  # where it was looked for (0 = before C1, k = between Ck and Ck+1)
    names: list[str] = field(default_factory=list)  # classes found there (expected and wrong)
    # for the result image only (not stored): the right-colour / wrong-colour detections in the place, and the
    # place looked in (x1, y1, x2, y2; a gap of the clip chain), drawn when the marking is missing
    items: list[Detection] = field(default_factory=list)
    wrong_items: list[Detection] = field(default_factory=list)
    area: tuple[float, float, float, float] | None = None

    @property
    def missing(self) -> bool:
        return not self.found

    def to_json(self) -> dict[str, Any]:
        return {"type": "marking", "found": self.found, "wrong": self.wrong, "gap": self.gap,
                "names": self.names, "value": self.value, "raw": self.raw}  # fmt: skip


@dataclass
class Measurements:
    """Pitch table: rounded values (what is judged and stored), raw values, and the geometry drawn. A value
    that could not be measured (e.g. no clip-height keypoint) is None: that position is NG, never a guess."""

    values: list[float | None]
    raw: list[float | None]
    labels: list[str]
    segments: list[tuple[Point, Point] | None]
    # per measured clip (clip heights), in part-image px: the crop the model saw (box), the clip box, the
    # keypoint and the point measured from (``{"box", "clip": [x1, y1, x2, y2], "kp", "ref": [x, y] | None}``)
    details: list[dict[str, Any]] | None = None

    @property
    def missing(self) -> bool:
        return not self.values

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": "measurements", "values": self.values, "labels": self.labels}
        if self.details is not None:
            out["clips"] = self.details
        return out


@dataclass
class Check:
    """Result of a check step: one flag per position, plus whether the counts matched."""

    ok: bool
    results: list[bool]
    count_ok: bool
    expected: list[Any]
    actual: list[Any]
    source: str | None = None  # the step whose values were checked (for annotation)

    @property
    def missing(self) -> bool:
        return False

    def to_json(self) -> dict[str, Any]:
        return {
            "type": "check",
            "ok": self.ok,
            "count_ok": self.count_ok,
            "results": self.results,
            "expected": self.expected,
            "actual": self.actual,
        }


@dataclass
class ClassifiedItem:
    index: int  # position in the source detections
    detection: Detection
    label: str | None
    conf: float | None
    outcome: Outcome
    next_step: str | None = None  # uncertain items go to this step
    crop: Any = None  # numpy crop (kept for the trace viewer / dataset; not serialised)

    def to_json(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "label": self.label,
            "conf": None if self.conf is None else round(self.conf, 4),
            "outcome": self.outcome,
            "next_step": self.next_step,
            "center": [round(self.detection.cx, 2), round(self.detection.cy, 2)],
        }


@dataclass
class Classified:
    items: list[ClassifiedItem]
    source: str
    root: str | None = None  # the detections step the item indexes refer to (the clip chain)
    skipped: str | None = None  # why nothing was checked ("count": the chain has the wrong clip count)

    @property
    def missing(self) -> bool:
        return False

    def uncertain_for(self, step_id: str) -> list[ClassifiedItem]:
        return [i for i in self.items if i.outcome == "uncertain" and i.next_step == step_id]

    def to_json(self) -> dict[str, Any]:
        return {
            "type": "classified",
            "source": self.source,
            "root": self.root,
            "skipped": self.skipped,
            "items": [i.to_json() for i in self.items],
        }


def final_outcome(outputs: dict[str, Any], item: ClassifiedItem) -> str:
    """Outcome of one judged item, following an uncertain item down the cascade (second-opinion steps). An
    uncertain item whose next stage did not run counts as NG (safe default)."""
    oc: str = item.outcome
    nxt = item.next_step
    while oc == "uncertain":
        nout = outputs.get(nxt or "")
        match = (
            next((i for i in nout.items if i.index == item.index), None)
            if isinstance(nout, Classified)
            else None
        )
        if match is None:
            return "NG"
        oc, nxt = match.outcome, match.next_step
    return oc
