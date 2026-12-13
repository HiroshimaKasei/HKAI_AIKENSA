"""Download SAM 2 weights from the sources in ``config/models/sam2.yaml`` (設定 → SAM 2).

Every source is tried in order. A source counts only when the whole file arrived (the size the server
announced) and the weights are the SAM 2 model the catalogue names (:func:`verify_weights`: the Hiera trunk
of the weights, then ultralytics builds the model from the file with every weight in place). When every
source fails, :class:`SamDownloadError` names each source and why: nothing half-downloaded is ever used.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from aikensa.inference.sam import ARCH_FILES, weights_arch

log = logging.getLogger(__name__)

CHUNK = 1 << 20
MIN_BYTES = 1_000_000  # an error page is never a model
TIMEOUT_S = 60.0  # per network read (not for the whole file)
USER_AGENT = "AIKENSA"
NO_NETWORK_ENV = "AIKENSA_NO_DOWNLOAD"  # "1" = only file:// sources (the tests set it: they never download)

Progress = Callable[[int, int | None, str], None]  # (bytes so far, total or None, url)


class SamDownloadError(RuntimeError):
    pass


class SamCancelled(SamDownloadError):
    pass


class SamOption(BaseModel):
    label: dict[str, str]
    file: str = Field(description="The name ultralytics knows: sam2_t.pt …")
    size_mb: float = Field(gt=0)
    sources: list[str] = Field(min_length=1)

    @field_validator("file")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in ARCH_FILES or not v.startswith("sam2"):
            raise ValueError(f"'{v}' is not a SAM 2 model file ultralytics knows")
        return v

    @field_validator("sources")
    @classmethod
    def _urls(cls, v: list[str]) -> list[str]:
        for u in v:
            if urlparse(u).scheme not in ("https", "http", "file"):
                raise ValueError(f"'{u}': only https / http / file sources")
        return v


class SamCatalog(BaseModel):
    default: str
    models: dict[str, SamOption] = Field(min_length=1)

    @model_validator(mode="after")
    def _default_known(self) -> SamCatalog:
        if self.default not in self.models:
            raise ValueError(f"default '{self.default}' is not one of the models")
        return self


def load_catalog(path: Path) -> SamCatalog:
    if not path.is_file():
        raise FileNotFoundError(f"SAM 2 model list {path} not found")
    return SamCatalog.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def fetch(
    url: str,
    dest: Path,
    progress: Progress | None = None,
    cancel: threading.Event | None = None,
    timeout: float = TIMEOUT_S,
) -> None:
    """Download ``url`` into ``dest`` (written as ``dest.part`` first). Raises on any failure, a short
    file (fewer bytes than the server announced) included."""
    if os.environ.get(NO_NETWORK_ENV) == "1" and urlparse(url).scheme != "file":
        raise SamDownloadError(f"network downloads are off ({NO_NETWORK_ENV}=1)")
    tmp = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r, tmp.open("wb") as f:
            length = r.headers.get("Content-Length")
            total = int(length) if length and length.isdigit() else None
            got = 0
            while True:
                if cancel is not None and cancel.is_set():
                    raise SamCancelled("download cancelled")
                chunk = r.read(CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if progress:
                    progress(got, total, url)
        if total is not None and got != total:
            raise SamDownloadError(f"the download stopped at {got} of {total} bytes")
        if got < MIN_BYTES:
            raise SamDownloadError(f"only {got} bytes arrived: not a model")
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def verify_weights(path: Path, file: str) -> None:
    """The weights are the SAM 2 model ``file`` names and ultralytics builds it from them (every weight
    in place). Raises SamDownloadError."""
    arch = weights_arch(path)
    if arch != file:
        raise SamDownloadError(f"the file holds {arch or 'no SAM 2 model'}, not {file}")
    try:
        from ultralytics.models.sam.build import sam_model_map

        sam_model_map[file](str(path))  # loads the weights strictly (a missing / extra weight fails)
    except Exception as exc:
        raise SamDownloadError(f"ultralytics cannot load it as {file}: {exc}") from exc


def _where(url: str) -> str:
    p = urlparse(url)
    return p.netloc or p.path


def _why(exc: Exception) -> str:
    """A short reason: HTTP status, no connection (proxy / no internet), timeout, or the error itself."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code} {exc.reason}"
    if isinstance(exc, urllib.error.URLError):
        return f"cannot connect ({exc.reason})"
    if isinstance(exc, TimeoutError):
        return "no answer (timed out)"
    return str(exc)


def download(
    option: SamOption,
    work_dir: Path,
    progress: Progress | None = None,
    cancel: threading.Event | None = None,
    fetcher: Callable[..., None] = fetch,
    verify: Callable[[Path, str], None] = verify_weights,
) -> tuple[Path, str]:
    """Try every source of ``option`` in order; (the verified file named ``option.file``, its URL).
    The file lies in its own folder of ``work_dir``; the caller moves it into the model store."""
    folder = work_dir / option.file.removesuffix(".pt")
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / option.file  # the name decides the architecture ultralytics builds (verify)
    errors = []
    for url in option.sources:
        try:
            log.info("downloading %s from %s", option.file, url)
            fetcher(url, dest, progress, cancel)
            verify(dest, option.file)
            log.info("downloaded %s from %s (%d bytes)", option.file, url, dest.stat().st_size)
            return dest, url
        except SamCancelled:
            raise
        except Exception as exc:  # the next source; every reason is reported when all fail
            log.warning("%s from %s failed: %s", option.file, url, exc)
            errors.append(f"{_where(url)}: {_why(exc)}")
            dest.unlink(missing_ok=True)
    raise SamDownloadError(f"{option.file} could not be downloaded from any source — " + " / ".join(errors))
