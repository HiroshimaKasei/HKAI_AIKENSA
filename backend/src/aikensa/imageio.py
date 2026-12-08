"""Unicode-safe image file I/O.

``cv2.imread`` / ``cv2.imwrite`` fail silently on Windows paths containing Japanese characters
(e.g. ``新しいフォルダー``). Always use these helpers instead.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np


def imread(path: str | Path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray | None:
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, flags)


def imwrite(path: str | Path, img: np.ndarray, params: list[int] | None = None) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(path.suffix or ".png", img, params or [])
    if not ok:
        raise OSError(f"cannot encode image for {path}")
    buf.tofile(str(path))


def encode_jpeg(img: np.ndarray, quality: int = 80, max_width: int | None = None) -> bytes:
    if max_width and img.shape[1] > max_width:
        scale = max_width / img.shape[1]
        img = cv2.resize(img, (max_width, max(int(img.shape[0] * scale), 1)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
    if not ok:
        raise ValueError("JPEG encoding failed")
    return buf.tobytes()
