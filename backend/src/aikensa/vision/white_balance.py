"""White balance from an area of the live view (設定 → 画質 → 範囲でホワイトバランス).

The operator draws a box over something white or grey. The camera's balance ratios (red, blue; green
stays) are set so that the area gets the wanted R / G and B / G (1, 1 = neutral, the default; others give
white a set tint): ``red *= wanted / (R / G)``, blue the same, on the mean of the area's pixels, measured
again on a new frame after each change, for a few rounds (the image is not linear in the ratios: gamma, the
camera's own processing). Auto white balance is switched off, so the values stay (locked).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

SATURATED = 250  # a pixel with a channel this bright says nothing about the colour
DARK = 15  # nor one this dark
MIN_PIXELS = 200
TOLERANCE = 0.01  # R / G and B / G within 1 %: done
NEUTRAL = (1.0, 1.0)  # R / G, B / G of white without a tint
ROUNDS = 4

Rect = tuple[float, float, float, float]  # x, y, w, h as parts of the frame (0..1)


class AreaError(ValueError):
    """``code``: what the page explains (i18n ``settings.wbErr.<code>``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class AreaColour:
    b: float
    g: float
    r: float
    pixels: int

    def ratios(self) -> tuple[float, float]:
        """(R / G, B / G): 1, 1 = neutral."""
        return self.r / self.g, self.b / self.g


def crop(image: np.ndarray, rect: Rect) -> np.ndarray:
    """The pixels of ``image`` inside ``rect``."""
    h, w = image.shape[:2]
    x, y, rw, rh = rect
    x0, y0 = max(0, int(x * w)), max(0, int(y * h))
    x1, y1 = min(w, round((x + rw) * w)), min(h, round((y + rh) * h))
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise AreaError("small_area", "the area is too small")
    return image[y0:y1, x0:x1]


def area_colour(image: np.ndarray, rect: Rect) -> AreaColour:
    """Mean BGR of the usable pixels (neither clipped nor nearly black) inside ``rect``."""
    area = crop(image, rect).reshape(-1, 3).astype(np.float64)
    ok = (area.max(axis=1) < SATURATED) & (area.min(axis=1) > DARK)
    n = int(ok.sum())
    if n < MIN_PIXELS:
        bright = float(area.max(axis=1).mean())
        code = "too_bright" if bright >= SATURATED - 10 else "too_dark"
        raise AreaError(code, f"the area has too few usable pixels ({n}): {code.replace('_', ' ')}")
    b, g, r = area[ok].mean(axis=0)
    return AreaColour(float(b), float(g), float(r), n)


def corrected(
    current: tuple[float, float, float],
    colour: AreaColour,
    limits: dict[str, tuple[float, float]],
    target: tuple[float, float] = NEUTRAL,
) -> tuple[float, float, float]:
    """New (red, green, blue) ratios that give the area ``target`` (R / G, B / G); green stays."""
    red, green, blue = current
    rg, bg = colour.ratios()
    new_red, new_blue = red * target[0] / rg, blue * target[1] / bg

    def clamp(v: float, name: str) -> float:
        lo, hi = limits.get(name, (0.0, float("inf")))
        return float(min(max(v, lo), hi))

    return clamp(new_red, "wb_red"), green, clamp(new_blue, "wb_blue")


def balance(
    frame: Callable[[], np.ndarray],
    apply: Callable[[tuple[float, float, float]], None],
    current: tuple[float, float, float],
    limits: dict[str, tuple[float, float]],
    rect: Rect,
    target: tuple[float, float] = NEUTRAL,
) -> dict[str, object]:
    """Measure, correct, measure again (``frame`` gives a picture taken after the last ``apply``)."""

    def off(c: AreaColour) -> float:
        return max(abs(a / b - 1) for a, b in zip(c.ratios(), target, strict=True))

    apply(current)  # auto off with the values it had: they stay while we measure
    before = area_colour(frame(), rect)
    colour, rounds = before, 0
    values = current
    while rounds < ROUNDS:
        if off(colour) <= TOLERANCE:
            break
        new = corrected(values, colour, limits, target)
        if all(abs(a - b) < 1e-4 for a, b in zip(new, values, strict=True)):
            break  # at a limit of the camera: no better
        values = new
        apply(values)
        colour = area_colour(frame(), rect)
        rounds += 1
    rg, bg = colour.ratios()
    return {
        "before": {"r_g": round(before.ratios()[0], 4), "b_g": round(before.ratios()[1], 4)},
        "after": {"r_g": round(rg, 4), "b_g": round(bg, 4)},
        "target": {"r_g": target[0], "b_g": target[1]},
        "values": {"wb_red": values[0], "wb_green": values[1], "wb_blue": values[2]},
        "rounds": rounds,
        "reached": off(colour) <= 3 * TOLERANCE,
        "pixels": colour.pixels,
    }
