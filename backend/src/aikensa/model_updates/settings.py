"""This PC's connection to the model repository (``data/settings/model_updates.yaml``).

The access key and the signing key are encrypted for this Windows user (``core.secrets``) and never leave the
PC: not in part packages, connection codes, API answers or logs. What another PC needs - where the models are
and whose releases to trust - is the :class:`Connection` (part package or connection code).
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from aikensa.core import secrets
from aikensa.core.paths import AppPaths
from aikensa.model_updates.release import UpdateError, check_public_key
from aikensa.model_updates.sources import normalise

log = logging.getLogger(__name__)

CODE = "aikensa-models"


class Connection(BaseModel):
    """What a new PC needs to find and trust the releases. No secret in it."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(description="Hugging Face repository (owner/name) or folder")
    publishers: list[str] = Field(min_length=1, max_length=20, description="Public keys of publishing PCs")

    def code(self) -> str:
        return ";".join([CODE, self.source, *self.publishers])

    def checked(self) -> Connection:
        return Connection(
            source=normalise(self.source),
            publishers=list(dict.fromkeys(map(check_public_key, self.publishers))),
        )

    @classmethod
    def from_code(cls, text: str) -> Connection:
        head, *rest = [x.strip() for x in text.strip().split(";")]
        if head != CODE or len(rest) < 2:
            raise UpdateError("bad_code", "this is not a connection code of AIKENSA")
        return cls(source=rest[0], publishers=rest[1:]).checked()


class UpdateSettings(BaseModel):
    source: str | None = None
    publishers: list[str] = []
    auto_update: bool = True
    token: str | None = None  # encrypted
    signing_key: str | None = None  # encrypted; only on a publishing PC
    publisher: str = ""

    def connection(self) -> Connection | None:
        if not self.source or not self.publishers:
            return None
        return Connection(source=self.source, publishers=self.publishers)

    def secret(self, name: str) -> str | None:
        value = getattr(self, name)
        if not value:
            return None
        try:
            return secrets.unprotect(value)
        except ValueError:
            raise UpdateError(
                "key_unreadable", "the key was saved by another Windows user or PC: enter it again"
            ) from None


def settings_file(paths: AppPaths) -> Path:
    return paths.settings_dir / "model_updates.yaml"


def load(paths: AppPaths) -> UpdateSettings:
    f = settings_file(paths)
    if not f.is_file():
        return UpdateSettings()
    try:
        return UpdateSettings.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except (ValueError, yaml.YAMLError):
        log.error("ignoring %s: it cannot be read", f)  # never its content: there are keys in it
        return UpdateSettings()


def save(paths: AppPaths, s: UpdateSettings) -> None:
    f = settings_file(paths)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(s.model_dump(mode="json"), sort_keys=False, allow_unicode=True), "utf-8")
    os.replace(tmp, f)


def connect(paths: AppPaths, c: Connection) -> UpdateSettings:
    """Use another PC's connection. The access key belongs to a place: it is dropped when that changes
    (a key typed before any place was known stays). A publishing PC goes on trusting itself."""
    c = c.checked()
    s = load(paths)
    if s.source != c.source:
        s.token = None if s.source else s.token
        s.source = c.source
    s.publishers = c.publishers
    if s.signing_key:
        from aikensa.model_updates.release import public_key

        mine = public_key(s.secret("signing_key") or "")
        if mine not in s.publishers:
            s.publishers.append(mine)
    save(paths, s)
    return s
