"""Image regions a step works on (strips, rectangles, padding) and the coordinate mapping back."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Region(BaseModel):
    """Part of the part image. ``strip``: full-height left/right strip ``px`` wide; ``rect``: [x, y, w, h].
    ``pad`` adds a constant border (legacy segmentation padded its strips with white)."""

    model_config = ConfigDict(extra="forbid")

    strip: Literal["left", "right"] | None = None
    px: int | None = Field(None, gt=0)
    rect: tuple[int, int, int, int] | None = None
    pad: int = Field(0, ge=0, le=4096)
    pad_value: int = Field(255, ge=0, le=255)

    @model_validator(mode="after")
    def _check(self) -> Region:
        if self.strip is not None and self.rect is not None:
            raise ValueError("give strip or rect, not both")
        if self.strip is not None and self.px is None:
            raise ValueError("strip needs px")
        return self


@dataclass(frozen=True)
class RegionImage:
    image: np.ndarray
    dx: float  # add to region coordinates to get part-image coordinates
    dy: float


def cut(image: np.ndarray, region: Region | None) -> RegionImage:
    """Cut a region (a view, no copy unless padded). Coordinates map back with ``x + dx, y + dy``."""
    h, w = image.shape[:2]
    if region is None:
        return RegionImage(image, 0.0, 0.0)
    x0, y0, x1, y1 = 0, 0, w, h
    if region.strip == "left":
        x1 = min(w, region.px or w)
    elif region.strip == "right":
        x0 = max(0, w - (region.px or w))
    elif region.rect is not None:
        rx, ry, rw, rh = region.rect
        x0, y0, x1, y1 = max(0, rx), max(0, ry), min(w, rx + rw), min(h, ry + rh)
        if x1 <= x0 or y1 <= y0:
            raise ValueError(f"region {region.rect} is outside the {w}x{h} image")
    sub = image[y0:y1, x0:x1]
    p = region.pad
    if p:
        sub = cv2.copyMakeBorder(sub, p, p, p, p, cv2.BORDER_CONSTANT, value=(region.pad_value,) * 3)
    return RegionImage(sub, float(x0 - p), float(y0 - p))


def square_crop(
    image: np.ndarray, cx: int, cy: int, size: int, border: Literal["replicate", "constant"] = "replicate"
) -> np.ndarray:
    """``size`` x ``size`` crop with its top-left at (cx - size//2, cy - size//2); outside is filled."""
    h, w = image.shape[:2]
    x0, y0 = cx - size // 2, cy - size // 2
    x1, y1 = x0 + size, y0 + size
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if sx1 <= sx0 or sy1 <= sy0:
        return np.zeros((size, size, image.shape[2]), image.dtype)
    sub = image[sy0:sy1, sx0:sx1]
    pads = (sy0 - y0, y1 - sy1, sx0 - x0, x1 - sx1)
    if any(pads):
        mode = cv2.BORDER_REPLICATE if border == "replicate" else cv2.BORDER_CONSTANT
        sub = cv2.copyMakeBorder(sub, *pads, mode, value=(0, 0, 0))
    return np.ascontiguousarray(sub)
