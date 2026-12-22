"""Inspection images on disk: the part image as captured (nama) and the annotated result (kekka).

``<images dir>/<YYYYMMDD>/<recipe id, '/' -> '_'>/<HHMMSS_mmm>_<STATUS>[_P<position>]_{nama,kekka}.jpg``
(``_P2``: position 2 of an inspection layout; several positions can hold the same part in the same press)

Paths stored in the results DB are relative to the images dir, so the data folder can move. Files are
written with
:mod:`aikensa.imageio` (Japanese folder names). The raw image is JPEG quality 95 by default: a PNG of a
5672 x 1342 part is ~8 MB, i.e. several GB per shift.

Retention: day folders older than ``storage.keep_images_days`` (default 30; per PC on the Settings page)
are deleted by :func:`delete_old_images` (the station runtime runs it at start and then periodically). The
results DB keeps its rows; their image paths then point to missing files (the 検査結果 page says so).
"""

from __future__ import annotations

import contextlib
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

from aikensa.imageio import imwrite

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ImagePaths:
    raw: str
    result: str


def image_paths(ts: datetime, recipe_id: str, status: str, position: int | None = None) -> ImagePaths:
    folder = f"{ts:%Y%m%d}/{recipe_id.replace('/', '_')}"
    stem = f"{ts:%H%M%S}_{ts.microsecond // 1000:03d}_{status}" + (f"_P{position}" if position else "")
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


IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".bmp"})


def _day_folders(root: Path) -> list[tuple[date, Path]]:
    """The ``YYYYMMDD`` folders directly under the images dir (anything else is never touched)."""
    out = []
    if not root.is_dir():
        return out
    for p in root.iterdir():
        if not p.is_dir() or p.is_symlink() or len(p.name) != 8 or not p.name.isdigit():
            continue
        try:
            out.append((datetime.strptime(p.name, "%Y%m%d").date(), p))
        except ValueError:
            continue
    return sorted(out)


@dataclass
class CleanupResult:
    deleted_files: int = 0
    freed_bytes: int = 0
    days: list[str] = field(default_factory=list)  # the YYYYMMDD folders that were emptied
    failed: int = 0


def delete_old_images(root: Path, keep_days: int, today: date | None = None) -> CleanupResult:
    """Delete the inspection images of every day older than ``keep_days`` days (a day folder is deleted
    when ``today - day > keep_days``; ``keep_days`` 0 = keep everything). Only image files inside
    ``YYYYMMDD`` folders of the images dir are removed, then the folders left empty; the results DB, the
    MySQL outbox and any other file are never touched."""
    res = CleanupResult()
    if keep_days <= 0:
        return res
    limit = (today or date.today()) - timedelta(days=keep_days)
    for day, folder in _day_folders(root):
        if day >= limit:
            break
        for dirpath, dirnames, filenames in os.walk(folder, topdown=False, followlinks=False):
            d = Path(dirpath)
            for name in filenames:
                f = d / name
                if f.suffix.lower() not in IMAGE_SUFFIXES or f.is_symlink():
                    continue
                try:
                    size = f.stat().st_size
                    f.unlink()
                except OSError as exc:
                    log.warning("could not delete %s: %s", f, exc)
                    res.failed += 1
                    continue
                res.deleted_files += 1
                res.freed_bytes += size
            for name in dirnames:
                sub = d / name
                if not sub.is_symlink():
                    with contextlib.suppress(OSError):
                        sub.rmdir()  # only when empty
        with contextlib.suppress(OSError):
            folder.rmdir()
        if not folder.exists():
            res.days.append(folder.name)
    if res.deleted_files or res.failed:
        log.info(
            "image cleanup (keep %d days): %d file(s), %.1f MB deleted, %d failed",
            keep_days,
            res.deleted_files,
            res.freed_bytes / 1e6,
            res.failed,
        )
    return res


@dataclass
class ImageUsage:
    bytes: int = 0
    files: int = 0
    oldest_day: str | None = None  # ISO date
    newest_day: str | None = None


def image_usage(root: Path) -> ImageUsage:
    """Size and number of the inspection images (day folders only), and the oldest / newest day."""
    days = _day_folders(root)
    u = ImageUsage()
    for _, folder in days:
        for dirpath, _dirs, filenames in os.walk(folder, followlinks=False):
            for name in filenames:
                if Path(name).suffix.lower() in IMAGE_SUFFIXES:
                    with contextlib.suppress(OSError):
                        u.bytes += (Path(dirpath) / name).stat().st_size
                        u.files += 1
    if days:
        u.oldest_day, u.newest_day = days[0][0].isoformat(), days[-1][0].isoformat()
    return u


def resolve(root: Path, rel: str) -> Path | None:
    """An image path from the DB inside the images dir (None if it escapes it or does not exist)."""
    p = (root / rel).resolve()
    try:
        p.relative_to(root.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None
