"""Downloads of the local AI: files with a known SHA-256, and the Hugging Face search.

Only the search word or the model's name is sent, never anything about this PC. A download that was
interrupted goes on where it stopped. A file whose checksum differs is deleted.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

from aikensa.assistant.local.catalog import FileRef
from aikensa.inference.sam_download import NO_NETWORK_ENV

log = logging.getLogger(__name__)

HF = "https://huggingface.co"
CHUNK = 1 << 20
TIMEOUT_S = 60.0
TRIES = 5
HEADERS = {"User-Agent": "python-urllib"}
SPARE_DISK = 2 * 1024**3

Progress = Callable[[int], None]  # bytes added


class DownloadError(RuntimeError):
    pass


class Cancelled(DownloadError):
    pass


def _why(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code} {exc.reason}"
    if isinstance(exc, urllib.error.URLError):
        return f"cannot connect ({exc.reason})"
    if isinstance(exc, TimeoutError):
        return "no answer (timed out)"
    return str(exc) or type(exc).__name__


def _allowed(url: str) -> None:
    if os.environ.get(NO_NETWORK_ENV) == "1" and urlparse(url).hostname not in (None, "127.0.0.1"):
        raise DownloadError(f"network downloads are off ({NO_NETWORK_ENV}=1)")


def need_disk(folder: Path, size: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(folder).free
    if free < size + SPARE_DISK:
        raise DownloadError(
            f"not enough disk space: {size / 1e9:.1f} GB needed and 2 GB kept free, {free / 1e9:.1f} GB free"
        )


def sha256_of(path: Path, cancel: threading.Event | None = None) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK * 4):
            if cancel is not None and cancel.is_set():
                raise Cancelled("cancelled")
            h.update(chunk)
    return h.hexdigest()


def fetch(ref: FileRef, dest: Path, progress: Progress, cancel: threading.Event) -> None:
    """Download ``ref`` to ``dest``. The part that is already there (``dest.part``) is used again."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    have = tmp.stat().st_size if tmp.is_file() else 0
    if have > ref.size:
        tmp.unlink()
        have = 0
    progress(have)
    if have < ref.size:
        _allowed(ref.url)
    tries = 0
    while have < ref.size:
        got = 0
        try:
            got = _piece(ref, tmp, have, progress, cancel)
            if have + got < ref.size:
                raise DownloadError(f"the connection ended at {have + got} of {ref.size} bytes")
        except Cancelled:
            raise
        except (OSError, DownloadError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403, 404):
                raise DownloadError(_why(exc)) from None
            now = tmp.stat().st_size if tmp.is_file() else 0
            tries = 0 if now > have else tries + 1
            log.warning("download of %s: %s", dest.name, _why(exc))
            if tries >= TRIES:
                raise DownloadError(_why(exc)) from None
            if cancel.wait(min(2.0 * tries, 10.0)):
                raise Cancelled("cancelled") from None
        have = tmp.stat().st_size if tmp.is_file() else 0
    if sha256_of(tmp, cancel) != ref.sha256:
        tmp.unlink()
        raise DownloadError(f"{dest.name}: the checksum is wrong, the file was deleted")
    os.replace(tmp, dest)


def _piece(ref: FileRef, tmp: Path, have: int, progress: Progress, cancel: threading.Event) -> int:
    req = urllib.request.Request(
        ref.url, headers={**HEADERS, **({"Range": f"bytes={have}-"} if have else {})}
    )
    got = 0
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        if have and getattr(r, "status", None) != 206:  # it starts again from the beginning
            progress(-have)
            tmp.unlink()
            have = 0
        with tmp.open("ab") as f:
            while have + got < ref.size and (chunk := r.read(min(CHUNK, ref.size - have - got))):
                if cancel.is_set():
                    raise Cancelled("cancelled")
                f.write(chunk)
                got += len(chunk)
                progress(len(chunk))
    return got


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
    _allowed(url)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=20) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403, 404):
            raise DownloadError("not found, or it needs a Hugging Face login (not supported)") from None
        raise DownloadError(f"Hugging Face: {_why(exc)}") from None
    except (OSError, ValueError) as exc:
        raise DownloadError(f"Hugging Face: {_why(exc)}") from None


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
