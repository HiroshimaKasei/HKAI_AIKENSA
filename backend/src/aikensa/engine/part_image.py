"""Cut a part image from the merged canvas (``image:`` section of a recipe)."""

from __future__ import annotations

import cv2
import numpy as np

from aikensa.domain.recipe import ImageSource


def make_part_image(canvas: np.ndarray, src: ImageSource) -> np.ndarray:
    if src.rect is not None:
        x, y, w, h = src.rect
        ch, cw = canvas.shape[:2]
        if x < 0 or y < 0 or x + w > cw or y + h > ch:
            raise ValueError(f"part rect {src.rect} is outside the {cw}x{ch} canvas")
        return canvas[y : y + h, x : x + w].copy()
    assert src.warp is not None and src.size is not None
    m = np.asarray(src.warp, np.float64)
    return cv2.warpPerspective(canvas, m, (int(src.size[0]), int(src.size[1])), flags=cv2.INTER_LINEAR)
