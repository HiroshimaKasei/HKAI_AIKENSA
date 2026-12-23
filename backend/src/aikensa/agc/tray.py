"""One tray: cut the positions out of the camera frame, check each, and say what the PLC gets.

Legacy parity (AIKENSA_AGC ``thread/inspection_thread.py``):

- a position is the quadrilateral of the part file warped to ``crop_size`` (1771 x 121, linear, replicated
  border), then resized to ``inspect_size`` (1701 x 109): every check sees the resized strip;
- part there? the part-exist classifier on the strip resized to 512 x 512; ``absent_class`` = no part;
- an absent position is neither OK nor NG (its bit is set in the part-exist word only);
- the tray markers (left / right crop, 512 x 512, classifier) give the pallet error only when ``tray.check``
  (the legacy skipped this on every part: error 0).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

import cv2
import numpy as np

from aikensa.agc.check import StripResult, check_strip
from aikensa.agc.parts import AgcPart, Phase, Quad
from aikensa.agc.registers import position_word
from aikensa.inference.backend import InferenceBackend, ModelHandle

PRESENCE_SIZE = (512, 512)
PositionState = Literal["absent", "ok", "ng"]


def crop_quad(image: np.ndarray, quad: Quad, size: tuple[int, int]) -> np.ndarray:
    """Warp a quadrilateral (top-left, bottom-left, bottom-right, top-right) to a ``size`` (w, h)
    rectangle."""
    tl, bl, br, tr = quad
    w, h = size
    src = np.array([tl, tr, br, bl], dtype=np.float32)
    dst = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)
    m = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(image, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def position_strips(frame: np.ndarray, part: AgcPart) -> list[np.ndarray]:
    """The strips every check sees (legacy: warp to crop_size, then resize to inspect_size)."""
    out = []
    for q in part.positions:
        crop = crop_quad(frame, q, part.crop_size)
        out.append(cv2.resize(crop, part.inspect_size, interpolation=cv2.INTER_LINEAR))
    return out


def tray_marker_images(frame: np.ndarray, part: AgcPart) -> tuple[np.ndarray, np.ndarray]:
    return crop_quad(frame, part.tray.left, part.tray.size), crop_quad(frame, part.tray.right, part.tray.size)


@dataclass
class PositionResult:
    index: int  # 1-based, position 1 = bit 0
    state: PositionState
    presence_cls: int | None
    presence_conf: float | None
    strip: StripResult | None  # None: no part, not checked

    def to_json(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "state": self.state,
            "presence": {"cls": self.presence_cls, "conf": self.presence_conf},
            "check": None if self.strip is None else self.strip.to_json(),
        }


@dataclass
class TrayResult:
    phase: Phase
    positions: list[PositionResult]
    pallet_error: int
    markers: tuple[int | None, int | None] = (None, None)
    raw: list[np.ndarray] = field(default_factory=list)  # strips as checked
    annotated: list[np.ndarray] = field(default_factory=list)

    @property
    def absent_word(self) -> int:
        return position_word([p.state == "absent" for p in self.positions])

    @property
    def ok_word(self) -> int:
        return position_word([p.state == "ok" for p in self.positions])

    @property
    def ng_word(self) -> int:
        return position_word([p.state == "ng" for p in self.positions])

    @property
    def ok_count(self) -> int:
        return sum(p.state == "ok" for p in self.positions)

    @property
    def ng_count(self) -> int:
        return sum(p.state == "ng" for p in self.positions)

    def to_json(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "positions": [p.to_json() for p in self.positions],
            "pallet_error": self.pallet_error,
            "markers": list(self.markers),
            "words": {"absent": self.absent_word, "ok": self.ok_word, "ng": self.ng_word},
            "ok": self.ok_count,
            "ng": self.ng_count,
        }


def _top1(
    backend: InferenceBackend, model: ModelHandle, image: np.ndarray, imgsz: int | None
) -> tuple[int, str, float]:
    """(class id, class name, confidence)"""
    pr = backend.classify(model, [image], imgsz=imgsz)[0]
    i = int(np.argmax(pr.probs))
    return i, pr.names[i], float(pr.probs[i])


def _marker(top: tuple[int, str, float]) -> int:
    """The number of a tray marker: the one its class is named after ("m_2" = 2), whatever class id a newly
    trained model gives it; without a number in the name the class id."""
    number = re.search(r"\d+$", top[1])
    return int(number[0]) if number else top[0]


def check_markers(
    frame: np.ndarray,
    part: AgcPart,
    instruction: int,
    models: dict[str, ModelHandle],
    backend: InferenceBackend,
) -> tuple[int, tuple[int | None, int | None]]:
    """(pallet error, (left, right number)). Without ``tray.check`` the markers are not read: error 0."""
    t = part.tray
    if not t.check:
        return 0, (None, None)
    left, right = tray_marker_images(frame, part)
    handle = models[t.model]
    lid = _marker(_top1(backend, handle, left, None))
    rid = _marker(_top1(backend, handle, right, None))
    if (lid, rid) == tuple(t.expected_ids):
        return 0, (lid, rid)
    return int(t.mismatch_error.get(instruction, 1)), (lid, rid)


def inspect_tray(
    frame: np.ndarray,
    part: AgcPart,
    phase: Phase,
    instruction: int,
    models: dict[str, ModelHandle],
    backend: InferenceBackend,
) -> TrayResult:
    """Check every position of the tray in ``frame`` (BGR camera image) for one phase."""
    cfg = part.phase(phase)
    strips = position_strips(frame, part)
    presence = models[part.presence_model]
    positions: list[PositionResult] = []
    annotated: list[np.ndarray] = []
    for i, strip in enumerate(strips, start=1):
        small = cv2.resize(strip, PRESENCE_SIZE, interpolation=cv2.INTER_LINEAR)
        cls, name, conf = _top1(backend, presence, small, cfg.presence_imgsz)
        if part.absent_class in (cls, name):  # a name; an older part file has the id
            positions.append(PositionResult(i, "absent", cls, round(conf, 3), None))
            annotated.append(strip.copy())
            continue
        res = check_strip(strip, cfg, models, backend)
        positions.append(PositionResult(i, "ok" if res.ok else "ng", cls, round(conf, 3), res))
        annotated.append(res.annotated if res.annotated is not None else strip.copy())
    error, markers = check_markers(frame, part, instruction, models, backend)
    return TrayResult(phase, positions, error, markers, raw=strips, annotated=annotated)
