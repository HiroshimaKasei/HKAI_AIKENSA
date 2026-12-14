"""Part pictures shown on the part selection screen (品番選択).

A picture is an image file **next to the part file** in ``data/parts/...``, so it travels with the part
(export / import packages). Which file is used for a recipe, first match wins:

1. ``thumbnail: <file>`` in the part file (a variant can set its own: ``variants: {RH: {thumbnail: ...}}``);
2. ``<part file>.<variant>.jpg|jpeg|png|webp`` (a picture for one variant, e.g. ``828387YA6A.RH.jpg``);
3. ``<part file>.jpg|jpeg|png|webp`` (one picture for every variant).

A picture uploaded on the 品番・レシピ管理 page is stored under name 2 or 3 (as a JPEG of at most
``MAX_SIDE`` px), so an upload never rewrites the part file itself.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from aikensa.domain.recipe import THUMBNAIL_FILE, PartFile
from aikensa.imageio import imwrite

EXTS = (".jpg", ".jpeg", ".png", ".webp")
MEDIA_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
MAX_SIDE = 640
MAX_UPLOAD = 20 * 1024 * 1024
Source = Literal["recipe", "variant", "file"]
Scope = Literal["variant", "file"]


def declared(pf: PartFile, variant: str | None) -> str | None:
    """The ``thumbnail:`` the part file sets for this variant (the variant's own wins), if any."""
    v = ((pf.raw.get("variants") or {}).get(variant) or {}) if variant else {}
    name = v.get("thumbnail") if isinstance(v, dict) else None
    name = name or pf.raw.get("thumbnail")
    return str(name) if name else None


def _inside(folder: Path, name: str) -> Path | None:
    if not THUMBNAIL_FILE.match(name):
        return None
    p = (folder / name).resolve()
    return p if p.parent == folder.resolve() else None


def conventional(pf: PartFile, variant: str | None) -> list[Path]:
    """Existing files named by the convention for this scope (``variant`` None = the whole part file)."""
    if pf.path is None:
        return []
    stem = f"{pf.file_id}.{variant}" if variant else pf.file_id
    return [p for ext in EXTS if (p := pf.path.parent / f"{stem}{ext}").is_file()]


def find(pf: PartFile, variant: str | None) -> tuple[Path | None, Source | None]:
    """The picture of a recipe and where it comes from (``(None, "recipe")`` = declared but missing)."""
    if pf.path is None:
        return None, None
    name = declared(pf, variant)
    if name:
        p = _inside(pf.path.parent, name)
        return (p if p and p.is_file() else None), "recipe"
    if variant and (hits := conventional(pf, variant)):
        return hits[0], "variant"
    if hits := conventional(pf, None):
        return hits[0], "file"
    return None, None


def all_pictures(pf: PartFile) -> list[Path]:
    """Every picture file that belongs to a part file (declared and conventional), for export."""
    if pf.path is None:
        return []
    out: list[Path] = []
    names = [pf.raw.get("thumbnail")] + [
        (v or {}).get("thumbnail") for v in (pf.raw.get("variants") or {}).values() if isinstance(v, dict)
    ]
    for n in names:
        if n and (p := _inside(pf.path.parent, str(n))) and p.is_file() and p not in out:
            out.append(p)
    for p in sorted(pf.path.parent.iterdir()):
        if (
            p.is_file()
            and p.suffix.lower() in EXTS
            and (p.stem == pf.file_id or p.stem.startswith(f"{pf.file_id}."))
            and p not in out
        ):
            out.append(p)
    return out


def version(p: Path | None) -> str | None:
    """A token that changes when the picture changes (cache busting for the picture URL)."""
    if p is None:
        return None
    st = p.stat()
    return f"{st.st_mtime_ns:x}-{st.st_size:x}"


def decode(data: bytes) -> np.ndarray:
    """An uploaded picture as BGR, at most ``MAX_SIDE`` px; ValueError if it is not an image."""
    if not data:
        raise ValueError("empty upload")
    if len(data) > MAX_UPLOAD:
        raise ValueError("picture larger than 20 MB")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not a picture (.jpg / .png / .webp / .bmp expected)")
    h, w = img.shape[:2]
    f = MAX_SIDE / max(h, w)
    if f < 1:
        img = cv2.resize(img, (max(1, round(w * f)), max(1, round(h * f))), interpolation=cv2.INTER_AREA)
    return img


def save(pf: PartFile, variant: str | None, data: bytes) -> Path:
    """Store an uploaded picture for a variant (or, ``variant`` None, the whole part file)."""
    if pf.path is None:
        raise ValueError(f"{pf.file_id} has no file")
    if pf.builtin:
        raise ValueError(f"{pf.file_id} comes with the program: its pictures are not changed here")
    img = decode(data)
    stem = f"{pf.file_id}.{variant}" if variant else pf.file_id
    dest = pf.path.parent / f"{stem}.jpg"
    tmp = pf.path.parent / f"{stem}.uploading.jpg"
    imwrite(tmp, img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    for old in conventional(pf, variant):
        if old != dest:
            old.unlink()
    tmp.replace(dest)
    return dest


def delete(pf: PartFile, variant: str | None) -> bool:
    """Remove the uploaded picture of a scope; False when there was none."""
    if pf.builtin:
        raise ValueError(f"{pf.file_id} comes with the program: its pictures are not changed here")
    hits = conventional(pf, variant)
    for p in hits:
        p.unlink()
    return bool(hits)
