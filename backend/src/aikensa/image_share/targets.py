"""Where the shared images go: a private Hugging Face Storage Bucket (``owner/name``) or a folder.

A bucket has no history: a deleted file is gone and its space is free at once (a model repository would keep
every image in its history). Bucket files are
``<station>/<YYYYMMDD>/<part>/<HHMMSS_mmm>_<STATUS>_<nama|kekka>.jpg``.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from aikensa.core.fetch import LOOPBACK, NO_NETWORK_ENV
from aikensa.image_share.settings import ShareError
from aikensa.model_updates.sources import HF, is_repo

BATCH = 500  # files per delete / list request group


@dataclass(frozen=True)
class RemoteFile:
    path: str
    size: int
    when: datetime | None  # last change, if the place tells


class Target(Protocol):
    kind: str
    name: str

    def ensure(self) -> None:
        """Ready to write (a missing bucket is made, private); raises ShareError."""

    def upload(self, files: list[tuple[Path, str]]) -> None: ...

    def files(self, prefix: str | None = None) -> list[RemoteFile]: ...

    def delete(self, paths: list[str]) -> None: ...

    def download(self, pairs: list[tuple[str, Path]]) -> None: ...


def open_target(target: str, token: str | None, api: Callable[[str], Any] | None = None) -> Target:
    return HfBucket(target, token, api) if is_repo(target) else FolderTarget(Path(target))


class FolderTarget:
    kind = "folder"

    def __init__(self, root: Path) -> None:
        self.root = root
        self.name = str(root)

    def _safe(self, path: str) -> Path:
        p = (self.root / path).resolve()
        if not p.is_relative_to(self.root.resolve()):
            raise ShareError("bad_path", f"not inside the folder: {path}")
        return p

    def ensure(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            probe = self.root / ".aikensa-write-test"
            probe.write_bytes(b"1")
            probe.unlink()
        except OSError as exc:
            raise ShareError("no_folder", f"the folder cannot be written: {exc}") from None

    def upload(self, files: list[tuple[Path, str]]) -> None:
        for local, remote in files:
            dest = self._safe(remote)
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".part")
                shutil.copyfile(local, tmp)
                os.replace(tmp, dest)
            except OSError as exc:
                raise ShareError("no_folder", f"the folder cannot be written: {exc}") from None

    def files(self, prefix: str | None = None) -> list[RemoteFile]:
        base = self._safe(prefix) if prefix else self.root
        if not base.is_dir():
            return []
        out = []
        for p in base.rglob("*"):
            if p.is_file() and not p.name.endswith(".part") and not p.name.startswith("."):
                st = p.stat()
                rel = p.relative_to(self.root).as_posix()
                out.append(RemoteFile(rel, st.st_size, datetime.fromtimestamp(st.st_mtime)))
        return out

    def delete(self, paths: list[str]) -> None:
        for path in paths:
            p = self._safe(path)
            p.unlink(missing_ok=True)
            # empty folders go too (day, part, station)
            for parent in p.parents:
                if parent == self.root.resolve() or not parent.is_relative_to(self.root.resolve()):
                    break
                try:
                    parent.rmdir()
                except OSError:
                    break

    def download(self, pairs: list[tuple[str, Path]]) -> None:
        for remote, local in pairs:
            local.parent.mkdir(parents=True, exist_ok=True)
            tmp = local.with_name(local.name + ".part")
            shutil.copyfile(self._safe(remote), tmp)
            os.replace(tmp, local)


def _hf_api(token: str) -> Any:
    if os.environ.get(NO_NETWORK_ENV) == "1" and LOOPBACK not in HF:
        raise ShareError("offline", f"network access is off ({NO_NETWORK_ENV}=1)")
    # no usage statistics, and never a key from another program on this PC
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    try:
        from huggingface_hub import HfApi
    except ImportError:
        raise ShareError("no_package", "huggingface_hub is not installed: run scripts\\setup.ps1") from None
    return HfApi(endpoint=HF, token=token)


class HfBucket:
    kind = "hf"

    def __init__(self, bucket: str, token: str | None, api: Callable[[str], Any] | None = None) -> None:
        self.name = bucket
        self.token = token
        self._make = api or _hf_api
        self._api: Any = None
        self._checked = False

    def _hub(self) -> Any:
        if not self.token:
            raise ShareError("no_access", "an access key that may write is needed")
        if self._api is None:
            self._api = self._make(self.token)
        return self._api

    def _error(self, exc: Exception) -> ShareError:
        if isinstance(exc, ShareError):
            return exc
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403):
            return ShareError("no_write", f"this access key may not write to the bucket {self.name}")
        if status == 404:
            return ShareError("no_bucket", f"bucket not found on Hugging Face ({self.name})")
        text = str(exc).replace(self.token or "\0", "***")
        first = text.splitlines()[0] if text else type(exc).__name__
        if isinstance(exc, OSError) or "connect" in first.lower() or "timed out" in first.lower():
            return ShareError("offline", f"Hugging Face cannot be reached: {first}")
        return ShareError("hub", f"Hugging Face: {first}")

    def ensure(self) -> None:
        if self._checked:
            return
        api = self._hub()
        try:
            try:
                info = api.bucket_info(self.name)
            except Exception as exc:  # missing: made here, private (a key for one bucket may not make any)
                if getattr(getattr(exc, "response", None), "status_code", None) != 404:
                    raise
                api.create_bucket(self.name, private=True, exist_ok=True)
                info = api.bucket_info(self.name)
        except Exception as exc:
            raise self._error(exc) from None
        if not info.private:
            raise ShareError("public_bucket", f"{self.name} is public: make it private first")
        self._checked = True

    def upload(self, files: list[tuple[Path, str]]) -> None:
        self.ensure()
        try:
            self._hub().batch_bucket_files(self.name, add=[(str(p), r) for p, r in files])
        except Exception as exc:
            raise self._error(exc) from None

    def files(self, prefix: str | None = None) -> list[RemoteFile]:
        self.ensure()
        try:
            items = list(self._hub().list_bucket_tree(self.name, prefix=prefix, recursive=True))
        except Exception as exc:
            raise self._error(exc) from None
        return [
            RemoteFile(f.path, int(f.size or 0), getattr(f, "uploaded_at", None) or getattr(f, "mtime", None))
            for f in items
            if getattr(f, "type", "file") == "file"
        ]

    def delete(self, paths: list[str]) -> None:
        self.ensure()
        try:
            for i in range(0, len(paths), BATCH):
                self._hub().batch_bucket_files(self.name, delete=paths[i : i + BATCH])
        except Exception as exc:
            raise self._error(exc) from None

    def download(self, pairs: list[tuple[str, Path]]) -> None:
        self.ensure()
        for _, local in pairs:
            local.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._hub().download_bucket_files(self.name, [(r, str(p)) for r, p in pairs])
        except Exception as exc:
            raise self._error(exc) from None
