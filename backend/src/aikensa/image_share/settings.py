"""This PC's 画像の共有 settings (``data/settings/image_share.yaml``).

Sending is on by default on every station; where to (``target``) and the access key come from
設定 → モデル更新 unless this page sets its own. The collecting PC is the publishing PC (it has the
signing key) unless chosen otherwise; only it deletes. The access key is encrypted for this Windows
user and never leaves the PC.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from aikensa.core import secrets
from aikensa.core.paths import AppPaths

log = logging.getLogger(__name__)

PERCENT_DEFAULT = 30
KEEP_DAYS_DEFAULT = 14
KEEP_DAYS_MAX = 365


class ShareError(RuntimeError):
    """``code``: what the page explains in the user's language (i18n ``imageShare.err.<code>``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ShareSettings(BaseModel):
    model_config = ConfigDict(extra="ignore")

    upload: bool = Field(True, description="Send a share of the inspection images (in the background)")
    percent: int = Field(PERCENT_DEFAULT, ge=0, le=100, description="Share of the inspections sent, %")
    always_ng: bool = Field(True, description="Every NG / RECHECK inspection is sent, whatever the share")
    raw: bool = Field(True, description="Send the image as taken (nama)")
    result: bool = Field(True, description="Send the result image (kekka)")
    keep_days: int = Field(
        KEEP_DAYS_DEFAULT, ge=1, le=KEEP_DAYS_MAX, description="Days the images stay in the shared place"
    )
    target: str | None = Field(None, description="owner/name of a bucket or a folder; None = from モデル更新")
    token: str | None = Field(None, description="Encrypted access key; None = the key of モデル更新")
    collect: bool | None = Field(
        None, description="This PC takes the images and deletes; None = if it publishes"
    )
    auto_download: bool = Field(True, description="The collecting PC takes new images by itself")
    cleanup: bool = Field(True, description="The collecting PC deletes images older than keep_days there")

    def key(self) -> str | None:
        if not self.token:
            return None
        try:
            return secrets.unprotect(self.token)
        except ValueError:
            raise ShareError(
                "key_unreadable", "the key was saved by another Windows user or PC: enter it again"
            ) from None


def settings_file(paths: AppPaths) -> Path:
    return paths.settings_dir / "image_share.yaml"


def load(paths: AppPaths) -> ShareSettings:
    f = settings_file(paths)
    if not f.is_file():
        return ShareSettings()
    try:
        return ShareSettings.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except (ValueError, yaml.YAMLError):
        log.error("ignoring %s: it cannot be read", f)  # never its content: there may be a key in it
        return ShareSettings()


def save(paths: AppPaths, s: ShareSettings) -> None:
    f = settings_file(paths)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(s.model_dump(mode="json"), sort_keys=False, allow_unicode=True), "utf-8")
    os.replace(tmp, f)
