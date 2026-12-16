"""Downloads of files with a known SHA-256 (the local AI's models, released checkpoints).

A download that was interrupted goes on where it stopped; a file whose checksum differs is deleted. An access
key (``token``) is sent only to the server it belongs to: Hugging Face forwards a download to another host,
and plain ``urllib`` would pass the ``Authorization`` header on to it.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, Any, Protocol
from urllib.parse import urlparse

log = logging.getLogger(__name__)

NO_NETWORK_ENV = "AIKENSA_NO_DOWNLOAD"  # "1" = no downloads from outside (the tests set it)
CHUNK = 1 << 20
TIMEOUT_S = 60.0
TRIES = 5
HEADERS = {"User-Agent": "python-urllib"}
SPARE_DISK = 2 * 1024**3
LOOPBACK = "127.0.0.1"

Progress = Callable[[int], None]  # bytes added


class DownloadError(RuntimeError):
    """``status``: the HTTP answer (401 / 403 / 404 …), None = no connection or another problem."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class Cancelled(DownloadError):
    pass


class RemoteFile(Protocol):
    @property
    def url(self) -> str: ...
    @property
    def sha256(self) -> str: ...
    @property
    def size(self) -> int: ...


def why(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code} {exc.reason}"
    if isinstance(exc, urllib.error.URLError):
        return f"cannot connect ({exc.reason})"
    if isinstance(exc, TimeoutError):
        return "no answer (timed out)"
    return str(exc) or type(exc).__name__


def allowed(url: str) -> None:
    if os.environ.get(NO_NETWORK_ENV) == "1" and urlparse(url).hostname not in (None, LOOPBACK):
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


def _server(url: str) -> tuple[str, str | None, int | None]:
    u = urlparse(url)
    return u.scheme, u.hostname, u.port


class _KeyStaysHome(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and _server(new.full_url) != _server(req.full_url):
            new.remove_header("Authorization")
        return new


_opener = urllib.request.build_opener(_KeyStaysHome)


def open_url(url: str, token: str | None = None, start: int = 0, timeout: float = TIMEOUT_S) -> Any:
    """GET ``url`` (from byte ``start``); ``token`` goes to this server only and never over plain http."""
    allowed(url)
    headers = dict(HEADERS)
    if start:
        headers["Range"] = f"bytes={start}-"
    if token:
        u = urlparse(url)
        if u.scheme != "https" and u.hostname != LOOPBACK:
            raise DownloadError("the access key is only sent over https")
        headers["Authorization"] = f"Bearer {token}"
    return _opener.open(urllib.request.Request(url, headers=headers), timeout=timeout)


def fetch(
    ref: RemoteFile, dest: Path, progress: Progress, cancel: threading.Event, token: str | None = None
) -> None:
    """Download ``ref`` to ``dest``. The part that is already there (``dest.part``) is used again."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    have = tmp.stat().st_size if tmp.is_file() else 0
    if have > ref.size:
        tmp.unlink()
        have = 0
    progress(have)
    if have < ref.size:
        allowed(ref.url)
    tries = 0
    while have < ref.size:
        got = 0
        try:
            got = _piece(ref, tmp, have, progress, cancel, token)
            if have + got < ref.size:
                raise DownloadError(f"the connection ended at {have + got} of {ref.size} bytes")
        except Cancelled:
            raise
        except (OSError, DownloadError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403, 404):
                raise DownloadError(why(exc), exc.code) from None
            now = tmp.stat().st_size if tmp.is_file() else 0
            tries = 0 if now > have else tries + 1
            log.warning("download of %s: %s", dest.name, why(exc))
            if tries >= TRIES:
                raise DownloadError(why(exc)) from None
            if cancel.wait(min(2.0 * tries, 10.0)):
                raise Cancelled("cancelled") from None
        have = tmp.stat().st_size if tmp.is_file() else 0
    if sha256_of(tmp, cancel) != ref.sha256:
        tmp.unlink()
        raise DownloadError(f"{dest.name}: the checksum is wrong, the file was deleted")
    os.replace(tmp, dest)


def _piece(
    ref: RemoteFile, tmp: Path, have: int, progress: Progress, cancel: threading.Event, token: str | None
) -> int:
    got = 0
    with open_url(ref.url, token, have) as r:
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
