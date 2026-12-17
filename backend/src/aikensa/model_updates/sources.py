"""Where releases are kept: a private Hugging Face repository (``owner/name``) or a folder (network share, USB
stick). Both hold the same files (see ``release`` and ``part_releases``). Stations only read; publishing adds
files and never replaces a checkpoint or a part package."""

from __future__ import annotations

import os
import re
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Protocol

from aikensa.core.fetch import (
    CHUNK,
    LOOPBACK,
    NO_NETWORK_ENV,
    Cancelled,
    DownloadError,
    Progress,
    fetch,
    open_url,
    sha256_of,
    why,
)
from aikensa.model_updates.release import (
    MAX_RELEASE_BYTES,
    RELEASE_FILE,
    Release,
    ReleasedModel,
    UpdateError,
    model_path,
)

HF = "https://huggingface.co"
REPO = re.compile(r"^[A-Za-z0-9][\w.-]*/[A-Za-z0-9][\w.-]*$", re.ASCII)


class Source(Protocol):
    def read_release(self) -> bytes | None:
        """The newest release file (None = nothing published yet)."""

    def read_file(self, name: str) -> bytes | None:
        """A small file of the repository (None = not there)."""

    def download(self, m: ReleasedModel, dest: Path, progress: Progress, cancel: threading.Event) -> None: ...

    def fetch_file(
        self, path: str, sha256: str, size: int, dest: Path, progress: Progress, cancel: threading.Event
    ) -> None:
        """Download ``path`` to ``dest``; refused unless its SHA-256 is ``sha256``."""

    def check_write(self) -> None:
        """Raises when this PC may not publish here."""

    def publish(self, release: Release, body: bytes, files: dict[str, Path], was: bytes | None) -> None:
        """Add ``files`` (SHA-256 -> file) and make ``release`` the newest one, if that still is ``was``."""

    def publish_files(
        self,
        head: str,
        numbered: str,
        body: bytes,
        files: dict[str, Path],
        was: bytes | None,
        deletes: list[str] | None = None,
    ) -> None:
        """Add ``files`` (path in the repository -> file, never replaced), write ``body`` as ``numbered`` and,
        last, as ``head`` - if ``head`` still holds ``was``; then remove ``deletes``."""


@dataclass(frozen=True)
class _Remote:
    url: str
    sha256: str
    size: int


def normalise(source: str) -> str:
    """``owner/name`` (also from a pasted link) or an absolute folder path."""
    s = source.strip().strip('"')
    if "huggingface.co/" in s:
        s = "/".join(s.split("huggingface.co/", 1)[1].split("?")[0].strip("/").split("/")[:2])
    if REPO.match(s):
        return s
    if (
        "://" not in s
        and "\n" not in s
        and ";" not in s
        and (PureWindowsPath(s).is_absolute() or Path(s).is_absolute())
    ):
        return s
    raise UpdateError("bad_source", "write owner/name (Hugging Face) or the full path of a folder")


def is_repo(source: str) -> bool:
    return bool(REPO.match(source))


def open_source(source: str, token: str | None) -> Source:
    return HfSource(source, token) if is_repo(source) else FolderSource(Path(source))


class FolderSource:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _need(self) -> None:
        try:
            there = self.root.is_dir()
        except OSError:
            there = False
        if not there:
            raise UpdateError("offline", f"the folder cannot be opened: {self.root}")

    def read_release(self) -> bytes | None:
        return self.read_file(RELEASE_FILE)

    def read_file(self, name: str) -> bytes | None:
        self._need()
        f = self.root / name
        try:
            if not f.is_file():
                return None
            if f.stat().st_size > MAX_RELEASE_BYTES:
                raise UpdateError("bad_release", "the release file is too big")
            return f.read_bytes()
        except OSError as exc:
            raise UpdateError("offline", f"cannot read {f}: {exc}") from None

    def download(self, m: ReleasedModel, dest: Path, progress: Progress, cancel: threading.Event) -> None:
        self.fetch_file(model_path(m.sha256), m.sha256, m.size, dest, progress, cancel, m.name)

    def fetch_file(
        self,
        path: str,
        sha256: str,
        size: int,
        dest: Path,
        progress: Progress,
        cancel: threading.Event,
        name: str = "",
    ) -> None:
        self._need()
        src = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        try:
            with src.open("rb") as r, tmp.open("wb") as w:
                while chunk := r.read(CHUNK):
                    if cancel.is_set():
                        raise Cancelled("cancelled")
                    w.write(chunk)
                    progress(len(chunk))
        except OSError as exc:
            raise DownloadError(f"cannot copy {src.name}: {exc}") from None
        if sha256_of(tmp, cancel) != sha256:
            tmp.unlink()
            raise DownloadError(f"{name or src.name}: the checksum is wrong, the copy was deleted")
        os.replace(tmp, dest)

    def check_write(self) -> None:
        self._need()
        probe = self.root / f".aikensa-write-test-{os.getpid()}"
        try:
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as exc:
            raise UpdateError("no_write", f"cannot write into {self.root}: {exc}") from None

    def publish(self, release: Release, body: bytes, files: dict[str, Path], was: bytes | None) -> None:
        self.publish_files(
            RELEASE_FILE, release.file, body, {model_path(s): p for s, p in files.items()}, was
        )

    def publish_files(
        self,
        head: str,
        numbered: str,
        body: bytes,
        files: dict[str, Path],
        was: bytes | None,
        message: str = "",
        deletes: list[str] | None = None,
    ) -> None:
        self.check_write()
        lock = self.root / ".publishing"
        try:
            lock.mkdir()  # two PCs publishing into one folder: only one makes this
        except FileExistsError:
            raise UpdateError(
                "busy", f"another PC is publishing now (if not: delete the empty folder {lock})"
            ) from None
        except OSError as exc:
            raise UpdateError("no_write", str(exc)) from None
        try:
            if self.read_file(head) != was:
                raise UpdateError(
                    "conflict", "another release was published meanwhile: check it and try again"
                )
            for path, src in files.items():
                sha = sha256_of(src)
                dest = self.root / path
                if dest.is_file() and sha256_of(dest) == sha:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".part")
                shutil.copyfile(src, tmp)
                if sha256_of(tmp) != sha:
                    tmp.unlink()
                    raise UpdateError("upload", f"the copy of {src.name} is damaged")
                os.replace(tmp, dest)
            for name in (numbered, head):  # the newest one last: it makes the release visible
                dest = self.root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".part")
                tmp.write_bytes(body)
                os.replace(tmp, dest)
            for name in deletes or []:  # no longer named by the newest list
                (self.root / name).unlink(missing_ok=True)
        except OSError as exc:
            raise UpdateError("upload", f"could not write the release: {exc}") from None
        finally:
            lock.rmdir()


class HfSource:
    """Reading needs no extra package (plain https); publishing uses ``huggingface_hub`` (one commit, so a
    release and its files appear together or not at all)."""

    def __init__(self, repo: str, token: str | None) -> None:
        self.repo, self.token = repo, token

    def _url(self, path: str) -> str:
        return f"{HF}/{self.repo}/resolve/main/{path}"

    def _denied(self, status: int | None) -> UpdateError | None:
        if status == 401 or (status in (403, 404) and not self.token):
            return UpdateError(
                "no_access", f"Hugging Face refuses {self.repo}: the access key is missing or wrong"
            )
        if status == 403:
            return UpdateError("no_access", f"this access key may not read {self.repo}")
        return None

    def _repo_there(self) -> None:
        """404 on a file means "no such file" or "no such repository for this key": ask which."""
        try:
            with open_url(f"{HF}/api/models/{self.repo}", self.token, timeout=20) as r:
                r.read(1)
        except OSError as exc:
            raise self._error(exc, missing="repository") from None

    def _error(self, exc: Exception, missing: str = "file") -> UpdateError:
        status = getattr(exc, "code", None) or getattr(exc, "status", None)
        denied = self._denied(status)
        if denied is not None:
            return denied
        if status == 404:
            return UpdateError("no_repo", f"{missing} not found on Hugging Face ({self.repo})")
        if status == 429:
            return UpdateError("offline", "Hugging Face: too many requests, try again later")
        return UpdateError("offline", f"Hugging Face: {why(exc)}")

    def read_release(self) -> bytes | None:
        return self.read_file(RELEASE_FILE)

    def read_file(self, name: str) -> bytes | None:
        try:
            with open_url(self._url(name), self.token, timeout=20) as r:
                body: bytes = r.read(MAX_RELEASE_BYTES + 1)
        except (OSError, DownloadError) as exc:
            if getattr(exc, "code", None) == 404 and self.token:
                self._repo_there()
                return None
            raise self._error(exc) from None
        if len(body) > MAX_RELEASE_BYTES:
            raise UpdateError("bad_release", "the release file is too big")
        return body

    def download(self, m: ReleasedModel, dest: Path, progress: Progress, cancel: threading.Event) -> None:
        self.fetch_file(model_path(m.sha256), m.sha256, m.size, dest, progress, cancel)

    def fetch_file(
        self,
        path: str,
        sha256: str,
        size: int,
        dest: Path,
        progress: Progress,
        cancel: threading.Event,
        name: str = "",
    ) -> None:
        fetch(_Remote(self._url(path), sha256, size), dest, progress, cancel, self.token)

    def _api(self):  # type: ignore[no-untyped-def]
        if os.environ.get(NO_NETWORK_ENV) == "1" and LOOPBACK not in HF:
            raise UpdateError("offline", f"network access is off ({NO_NETWORK_ENV}=1)")
        # no usage statistics, and never a key from another program on this PC
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
        try:
            from huggingface_hub import HfApi
        except ImportError:
            raise UpdateError(
                "no_package", "huggingface_hub is not installed: run scripts\\setup.ps1"
            ) from None
        if not self.token:
            raise UpdateError("no_access", "publishing needs an access key that may write")
        return HfApi(endpoint=HF, token=self.token)

    def _hub_error(self, exc: Exception) -> UpdateError:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (401, 403):
            return UpdateError("no_write", f"this access key may not write to {self.repo}")
        if status == 404:
            return UpdateError("no_repo", f"repository not found on Hugging Face ({self.repo})")
        if status in (409, 412):
            return UpdateError("conflict", "another release was published meanwhile: check it and try again")
        text = str(exc).replace(self.token or "\0", "***")
        return UpdateError("upload", f"Hugging Face: {text.splitlines()[0] if text else type(exc).__name__}")

    def check_write(self) -> None:
        api = self._api()
        try:
            api.auth_check(self.repo, write=True)
        except Exception as exc:
            raise self._hub_error(exc) from None

    def publish(self, release: Release, body: bytes, files: dict[str, Path], was: bytes | None) -> None:
        self.publish_files(
            RELEASE_FILE,
            release.file,
            body,
            {model_path(s): p for s, p in files.items()},
            was,
            message=f"release {release.number}",
        )

    def publish_files(
        self,
        head: str,
        numbered: str,
        body: bytes,
        files: dict[str, Path],
        was: bytes | None,
        message: str = "",
        deletes: list[str] | None = None,
    ) -> None:
        api = self._api()
        from huggingface_hub import CommitOperationAdd, CommitOperationDelete

        try:
            info = api.model_info(self.repo)
            if not info.private:
                raise UpdateError("public_repo", f"{self.repo} is public: make it private first")
            if self.read_file(head) != was:
                raise UpdateError(
                    "conflict", "another release was published meanwhile: check it and try again"
                )
            paths = [*files, *(deletes or [])]
            there = {f.path for f in api.get_paths_info(self.repo, paths)} if paths else set()
            ops = [
                CommitOperationAdd(path_in_repo=n, path_or_fileobj=str(p))
                for n, p in files.items()
                if n not in there
            ]
            ops += [CommitOperationAdd(path_in_repo=n, path_or_fileobj=body) for n in (numbered, head)]
            ops += [CommitOperationDelete(path_in_repo=n) for n in deletes or [] if n in there]
            # parent_commit: refused when somebody else committed since ``model_info``
            api.create_commit(self.repo, ops, commit_message=message or numbered, parent_commit=info.sha)
        except UpdateError:
            raise
        except Exception as exc:
            raise self._hub_error(exc) from None
