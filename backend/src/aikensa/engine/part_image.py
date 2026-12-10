"""Cut a part image from the merged canvas (``image:`` section of a recipe)."""

from __future__ import annotations

import cv2
import numpy as np

from aikensa.domain.recipe import ImageSource

Plane = tuple[np.ndarray, tuple[int, int]]


def _turned(src: ImageSource) -> Plane:
    """Canvas -> part image of a crop frame turned by ``src.rotation`` degrees around its centre (+ =
    clockwise on screen): the turned corners are mapped onto the unturned size."""
    if src.rect is not None:
        x, y, w, h = (float(v) for v in src.rect)
        corners = np.array([[x, y], [x + w, y], [x + w, y + h], [x, y + h]], np.float64)
        size = (int(src.rect[2]), int(src.rect[3]))
    else:
        assert src.warp is not None and src.size is not None
        size = (int(src.size[0]), int(src.size[1]))
        box = np.array([[[0, 0], [size[0], 0], [size[0], size[1]], [0, size[1]]]], np.float64)
        corners = cv2.perspectiveTransform(box, np.linalg.inv(np.asarray(src.warp, np.float64)))[0]
    a = np.deg2rad(src.rotation)
    c, s = np.cos(a), np.sin(a)
    centre = corners.mean(axis=0)
    rel = corners - centre
    turned = np.stack([rel[:, 0] * c - rel[:, 1] * s, rel[:, 0] * s + rel[:, 1] * c], axis=1) + centre
    dst = np.float32([[0, 0], [size[0], 0], [size[0], size[1]], [0, size[1]]])
    return cv2.getPerspectiveTransform(np.float32(turned), dst).astype(np.float64), size


def make_part_image(canvas: np.ndarray, src: ImageSource) -> np.ndarray:
    if src.rotation:
        m, size = _turned(src)
        return cv2.warpPerspective(canvas, m, size, flags=cv2.INTER_LINEAR)
    if src.rect is not None:
        x, y, w, h = src.rect
        ch, cw = canvas.shape[:2]
        if x < 0 or y < 0 or x + w > cw or y + h > ch:
            raise ValueError(f"part rect {src.rect} is outside the {cw}x{ch} canvas")
        return canvas[y : y + h, x : x + w].copy()
    assert src.warp is not None and src.size is not None
    m = np.asarray(src.warp, np.float64)
    return cv2.warpPerspective(canvas, m, (int(src.size[0]), int(src.size[1])), flags=cv2.INTER_LINEAR)


def part_plane(src: ImageSource, window: tuple[int, int, int, int] | None = None) -> Plane:
    """(G, (w, h)): G maps canvas px to part-image px (or, with ``window`` = [x, y, w, h] in part-image px, to
    that window's px), the size is the part image's (or the window's). A merge straight onto this plane gives
    the same image as ``make_part_image`` on the merged canvas, without building the whole canvas."""
    if src.rotation:
        g, size = _turned(src)
    elif src.rect is not None:
        x, y, w, h = (int(v) for v in src.rect)
        g = np.array([[1, 0, -x], [0, 1, -y], [0, 0, 1]], np.float64)
        size = (w, h)
    else:
        assert src.warp is not None and src.size is not None
        g = np.asarray(src.warp, np.float64)
        size = (int(src.size[0]), int(src.size[1]))
    if window is not None:
        wx, wy, ww, wh = (int(v) for v in window)
        if wx < 0 or wy < 0 or ww <= 0 or wh <= 0 or wx + ww > size[0] or wy + wh > size[1]:
            raise ValueError(f"window {list(window)} is outside the {size[0]}x{size[1]} part image")
        g = np.array([[1, 0, -wx], [0, 1, -wy], [0, 0, 1]], np.float64) @ g
        size = (ww, wh)
    return g, size
