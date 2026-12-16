"""Downloads of the local AI: files with a known SHA-256 (``core.fetch``), and the Hugging Face search.

Only the search word or the model's name is sent, never anything about this PC.
"""

from __future__ import annotations

import json
import re
import shutil
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from aikensa.core.fetch import (
    CHUNK,
    HEADERS,
    Cancelled,
    DownloadError,
    allowed,
    fetch,
    need_disk,
    open_request,
    sha256_of,
    why,
)

__all__ = [
    "Cancelled",
    "DownloadError",
    "fetch",
    "files",
    "need_disk",
    "now",
    "search",
    "sha256_of",
    "unpack",
]

HF = "https://huggingface.co"


def unpack(archive: Path, dest: Path) -> None:
    """Unpack a release archive flat into ``dest`` (only plain files, never outside it)."""
    with zipfile.ZipFile(archive) as z:
        for i in z.infolist():
            name = Path(i.filename).name
            if i.is_dir() or not name:
                continue
            with z.open(i) as src, (dest / name).open("wb") as out:
                shutil.copyfileobj(src, out, CHUNK)


# -- Hugging Face --------------------------------------------------------------------------------
_REPO = re.compile(r"^[\w.-]+/[\w.-]+$")
_SPLIT = re.compile(r"-\d{5}-of-\d{5}\.gguf$", re.I)
# licences without any limit on commercial use that concerns us
FREE_LICENSES = {"apache-2.0", "mit", "bsd-3-clause", "bsd-2-clause", "cc0-1.0", "unlicense"}


def _api(path: str) -> Any:
    url = f"{HF}/api/{path}"
    allowed(url)
    try:
        with open_request(urllib.request.Request(url, headers=HEADERS), timeout=20) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 404):
            raise DownloadError("not found, or it needs a Hugging Face login (not supported)") from None
        raise DownloadError(f"Hugging Face: {why(exc)}") from None
    except (OSError, ValueError) as exc:
        raise DownloadError(f"Hugging Face: {why(exc)}") from None


def repo_name(text: str) -> str | None:
    """``publisher/model`` from a name or a pasted link; None = a search word."""
    t = text.strip()
    if "huggingface.co/" in t:
        t = "/".join(t.split("huggingface.co/", 1)[1].split("?")[0].split("/")[:2])
    return t if _REPO.match(t) else None


def _license(info: dict[str, Any]) -> str | None:
    tags = [t[8:] for t in info.get("tags") or [] if t.startswith("license:")]
    return tags[0] if tags else None


def search(text: str, limit: int = 15) -> list[dict[str, Any]]:
    if repo := repo_name(text):
        rows = [_api(f"models/{repo}")]
    else:
        rows = _api(f"models?search={quote(text.strip())}&filter=gguf&sort=downloads&limit={limit}")
    return [
        {
            "repo": r["id"],
            "license": _license(r),
            "downloads": r.get("downloads") or 0,
            "login": bool(r.get("gated")),
        }
        for r in rows
    ]


def files(repo: str) -> dict[str, Any]:
    """The usable files of a repository, at its present version, and the picture module that fits."""
    if not _REPO.match(repo):
        raise DownloadError("write it as publisher/model")
    info = _api(f"models/{repo}")
    rev = info["sha"]
    out, pictures, split = [], [], 0
    for f in _api(f"models/{repo}/tree/{rev}?recursive=true"):
        path, lfs = f.get("path", ""), f.get("lfs") or {}
        if not path.lower().endswith(".gguf") or not lfs.get("oid"):
            continue
        if _SPLIT.search(path):
            split += 1
            continue
        row = {
            "path": path,
            "size": f["size"],
            "sha256": lfs["oid"],
            "url": f"{HF}/{repo}/resolve/{rev}/{quote(path)}",
        }
        (pictures if "mmproj" in path.lower() else out).append(row)
    out.sort(key=lambda r: r["size"])
    small = [p for p in pictures if re.search(r"q8|f16", p["path"], re.I)] or pictures
    return {
        "repo": repo,
        "license": _license(info),
        "free_license": _license(info) in FREE_LICENSES,
        "login": bool(info.get("gated")),
        "files": out,
        "mmproj": min(small, key=lambda p: p["size"]) if small else None,
        "split_files": split,
    }


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")
