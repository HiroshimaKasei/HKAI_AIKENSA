"""Brightness of an area of the live view, and the gain or exposure time that brings it to a set value
(設定 → 画質).

Used after the white balance: the operator draws a box over the white part and the gain or the exposure time
(the station's choice) is changed until the area has the wanted brightness (0-255). Two cameras (or two
machines) matched to the same value on the same white show the same picture. Auto exposure and auto gain are
switched off first (they would work against it); the other one of the two keeps the value it had.

The search works in dB for both: twice the exposure time is as much light as +6 dB of gain.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from aikensa.vision.white_balance import SATURATED, AreaError, Rect, crop

TOLERANCE = 1.5  # brightness levels: done
NEAR = 4.0  # good enough when the camera's gain steps or its noise allow no better
CLIPPED = 0.02  # more clipped pixels than this: the area is brighter than it measures
CLIPPED_STEP_DB = 3.0
ROUNDS = 10
MIN_STEP_DB = 1e-3


@dataclass(frozen=True)
class AreaLevel:
    r: float
    g: float
    b: float
    level: float  # brightness (Rec. 601 luma), 0-255
    clipped: float  # part of the pixels with a channel at its limit (0..1)
    pixels: int

    def as_dict(self) -> dict[str, float | int]:
        return {
            "r": round(self.r, 1),
            "g": round(self.g, 1),
            "b": round(self.b, 1),
            "level": round(self.level, 1),
            "clipped": round(self.clipped, 4),
            "pixels": self.pixels,
        }


def area_level(image: np.ndarray, rect: Rect) -> AreaLevel:
    """Mean colour and brightness of every pixel inside ``rect`` (BGR image)."""
    area = crop(image, rect).reshape(-1, 3)
    b, g, r = (float(v) for v in area.mean(axis=0, dtype=np.float64))
    clipped = float((area.max(axis=1) >= SATURATED).mean())
    return AreaLevel(r, g, b, 0.299 * r + 0.587 * g + 0.114 * b, clipped, len(area))


def exposure_db(us: float) -> float:
    return 20 * math.log10(us)


def exposure_us(db: float) -> float:
    return float(10 ** (db / 20))


def match_brightness(
    frame: Callable[[], np.ndarray],
    apply: Callable[[float], None],
    current_db: float,
    limits: tuple[float, float],
    rect: Rect,
    target: float,
) -> dict[str, object]:
    """Change the gain (or the exposure, in dB) until ``rect`` has the brightness
    ``target``. ``frame`` gives a picture taken after the last ``apply``. ``reached`` False: ``limit`` says
    at which end of the camera's range it stopped (None = it did not settle, e.g. flickering light)."""
    lo, hi = limits
    db = min(max(current_db, lo), hi)
    apply(db)
    before = now = area_level(frame(), rect)
    best_db, best = db, before
    slope = 1.0  # how strongly the picture follows; below 1 with a gamma curve, learned on the way
    rounds, limit = 0, None
    while rounds < ROUNDS and abs(now.level - target) > TOLERANCE:
        step = 20 * math.log10(target / max(now.level, 1.0)) / slope
        if now.clipped > CLIPPED and now.level > target:
            step = min(step, -CLIPPED_STEP_DB)
        new = min(max(db + step, lo), hi)
        if abs(new - db) < MIN_STEP_DB:
            limit = "min" if now.level > target else "max"
            break
        apply(new)
        after = area_level(frame(), rect)
        rounds += 1
        moved = new - db
        if (
            abs(moved) > 0.2
            and max(now.clipped, after.clipped) <= CLIPPED
            and min(now.level, after.level) > 1
        ):
            slope = min(max(20 * math.log10(after.level / now.level) / moved, 0.25), 2.0)
        db, now = new, after
        if abs(now.level - target) < abs(best.level - target):
            best_db, best = db, now
    if best_db != db:
        apply(best_db)
    return {
        "before": before.as_dict(),
        "after": best.as_dict(),
        "target": target,
        "db": best_db,
        "rounds": rounds,
        "reached": abs(best.level - target) <= NEAR,
        "limit": limit,
    }


__all__ = ["AreaError", "AreaLevel", "area_level", "exposure_db", "exposure_us", "match_brightness"]
