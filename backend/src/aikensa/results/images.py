"""Inspection images on disk: the part image as captured (nama) and the annotated result (kekka).

``<images dir>/<YYYYMMDD>/<recipe id, '/' -> '_'>/<HHMMSS_mmm>_<STATUS>_{nama,kekka}.jpg``

Paths stored in the results DB are relative to the images dir, so the data folder can move. Files are
written with
:mod:`aikensa.imageio` (Japanese folder names). The raw image is JPEG quality 95 by default: a PNG of a
5672 x 1342 part is ~8 MB, i.e. several GB per shift.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from aikensa.imageio import imwrite

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ImagePaths:
    raw: str
    result: str


def image_paths(ts: datetime, recipe_id: str, status: str) -> ImagePaths:
    folder = f"{ts:%Y%m%d}/{recipe_id.replace('/', '_')}"
    stem = f"{ts:%H%M%S}_{ts.microsecond // 1000:03d}_{status}"
    return ImagePaths(raw=f"{folder}/{stem}_nama.jpg", result=f"{folder}/{stem}_kekka.jpg")


def save_images(
    root: Path, paths: ImagePaths, raw: np.ndarray, result: np.ndarray | None, quality: int = 95
) -> list[str]:
    """Write both images; returns the paths that failed (logged, never raised: the result is already"
    " stored)."""
    failed = []
    for rel, img in ((paths.raw, raw), (paths.result, result)):
        if img is None:
            continue
        try:
            imwrite(root / rel, img, [1, quality])  # cv2.IMWRITE_JPEG_QUALITY == 1
        except Exception as exc:
            log.error("could not write %s: %s", rel, exc)
            failed.append(rel)
    return failed


def resolve(root: Path, rel: str) -> Path | None:
    """An image path from the DB inside the images dir (None if it escapes it or does not exist)."""
    p = (root / rel).resolve()
    try:
        p.relative_to(root.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None
