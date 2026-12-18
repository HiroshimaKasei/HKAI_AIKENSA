"""``config/models/assistant.yaml`` (what can be downloaded, limits) and this PC's choice
(``data/settings/local_ai.yaml``: the whole PC, like the MySQL login and SAM 2)."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from aikensa.core.paths import AppPaths

log = logging.getLogger(__name__)
_STRICT = ConfigDict(extra="forbid")


class FileRef(BaseModel):
    model_config = _STRICT
    url: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(gt=0)

    @field_validator("url")
    @classmethod
    def _scheme(cls, v: str) -> str:
        if not v.startswith(("https://", "http://127.0.0.1", "file://")):
            raise ValueError(f"'{v}': only https (or a local file)")
        return v


class RuntimeBuild(BaseModel):
    model_config = _STRICT
    id: str = Field(pattern=r"^[\w-]+$")
    min_driver: tuple[int, int]
    files: list[FileRef] = Field(min_length=1)

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)


class RuntimeSpec(BaseModel):
    model_config = _STRICT
    version: str = Field(pattern=r"^[\w.-]+$")
    license: str
    builds: list[RuntimeBuild] = Field(min_length=1)

    def build_for(self, driver: tuple[int, ...] | None) -> RuntimeBuild | None:
        """The first build this NVIDIA driver can run (None = no GPU or a driver that is too old)."""
        return next((b for b in self.builds if driver and driver >= b.min_driver), None)


class CatalogModel(BaseModel):
    model_config = _STRICT
    label: dict[str, str]
    note: dict[str, str]
    tested: bool = False
    license: str
    model: FileRef
    mmproj: FileRef | None = None


class VoiceFile(FileRef):
    to: str = Field(pattern=r"^[\w-][\w.-]*(/[\w-][\w.-]*)*$", description="File or folder inside the pack")
    unpack: Literal["none", "zip", "tar"] = "none"


class Speaker(BaseModel):
    model_config = _STRICT
    id: str = Field(pattern=r"^[\w-]+$")
    style: int
    label: dict[str, str]
    credit: str = Field(description="Its terms ask for this line on the screen")


class EarsSpec(BaseModel):
    """A Whisper model. Without ``files`` it is the one inside the voice pack (``whisper/``)."""

    model_config = _STRICT
    id: str = Field(pattern=r"^[\w-]+$")
    label: dict[str, str]
    note: dict[str, str]
    gpu_gb: float
    files: list[VoiceFile] = []

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)


class VoiceSpec(BaseModel):
    """Speech to text and text to speech: one download (the voice pack)."""

    model_config = _STRICT
    version: str = Field(pattern=r"^[\w.-]+$")
    ears: list[EarsSpec] = Field(min_length=1, description="Speech recognition; the first is the default")
    speakers: list[Speaker] = Field(min_length=1)
    files: list[VoiceFile] = Field(min_length=1)

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)

    def speaker(self, sid: str | None) -> Speaker:
        return next((s for s in self.speakers if s.id == sid), self.speakers[0])

    def hearing(self, eid: str | None) -> EarsSpec:
        return next((e for e in self.ears if e.id == eid), self.ears[0])


class ContextRule(BaseModel):
    model_config = _STRICT
    min_gpu_gb: float
    tokens: int = Field(ge=8192)


class Limits(BaseModel):
    model_config = _STRICT
    contexts: list[ContextRule] = Field(min_length=1)
    inspection_gb: float
    spare_gb: float
    low_gb: float
    overhead_gb: float
    answer_tokens: int
    thinking_tokens: int
    threads: int


class Catalog(BaseModel):
    model_config = _STRICT
    runtime: RuntimeSpec
    models: dict[str, CatalogModel]
    voice: VoiceSpec
    limits: Limits


def catalog_file(paths: AppPaths) -> Path:
    return paths.models_config_dir / "assistant.yaml"


def load_catalog(paths: AppPaths) -> Catalog:
    return Catalog.model_validate(yaml.safe_load(catalog_file(paths).read_text(encoding="utf-8")))


VOLUME_MIN, VOLUME_MAX = 25, 250  # % of her voice (設定 → アシスタント)


class LocalAiFile(BaseModel):
    model_config = _STRICT

    enabled: bool = Field(False, description="The assistant runs, now and after every start of AIKENSA")
    model: str | None = Field(None, description="Installed model in use")
    previous: str | None = Field(None, description="The one before it (元に戻す)")
    context: Literal["auto"] | int = Field("auto", description="Reading memory in word-pieces")
    think_why: bool = Field(True, description="Think first when a question asks for a reason")
    operate: bool = Field(False, description="It may propose operations; each one waits for a はい")
    voice: bool = Field(False, description="Talking mode: she hears her name and answers aloud")
    speaker: str | None = Field(
        None, description="Japanese voice (config/models/assistant.yaml); None = first"
    )
    voice_volume: int = Field(
        100, ge=VOLUME_MIN, le=VOLUME_MAX, description="How loud she speaks, % (sentences evened out first)"
    )
    ears: str | None = Field(
        None, description="Whisper model (config/models/assistant.yaml); None = the first, in the voice pack"
    )
    updated_at: datetime | None = None


def settings_file(paths: AppPaths) -> Path:
    return paths.settings_dir / "local_ai.yaml"


def load_local_ai(paths: AppPaths) -> LocalAiFile:
    """A missing or damaged file = off."""
    f = settings_file(paths)
    if not f.is_file():
        return LocalAiFile()
    try:
        return LocalAiFile.model_validate(yaml.safe_load(f.read_text(encoding="utf-8")) or {})
    except (ValueError, yaml.YAMLError) as exc:
        log.error("ignoring %s: %s", f, exc)
        return LocalAiFile()


def save_local_ai(paths: AppPaths, new: LocalAiFile) -> LocalAiFile:
    new = new.model_copy(update={"updated_at": datetime.now().replace(microsecond=0)})
    f = settings_file(paths)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(yaml.safe_dump(new.model_dump(mode="json"), sort_keys=False), encoding="utf-8")
    os.replace(tmp, f)
    return new
