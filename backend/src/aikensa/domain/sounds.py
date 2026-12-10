"""Sound library (``config/sounds/``) and the operator count prompts (拘束 bundle / 梱包 pack).

``config/sounds/sounds.yaml`` names the default file for each role; a part file can choose other files
under ``operator:`` (see ``aikensa.domain.recipe.OperatorConfig``)::

    operator:
      bundle: { every: 10, sound: mixkit-bell-notification-933.wav, text: { ja: 束ねてください } }
      pack: { every: 150, text: { ja: ダンボールに入れてください } }   # sound: default
      sounds: { ok: positive_interface.wav }                              # ng: default

The runtime calls :func:`due_prompt` after every OK result with the new lot OK count.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from aikensa.domain.recipe import SOUND_FILE, OperatorConfig

MANIFEST = "sounds.yaml"
MEDIA_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".ogg": "audio/ogg"}
Role = Literal["ok", "ng", "bundle", "pack"]
ROLES: tuple[Role, ...] = ("ok", "ng", "bundle", "pack")
Prompt = Literal["bundle", "pack"]


def is_sound_name(name: str) -> bool:
    """A plain file name of a supported type (no folders, no '..')."""
    return bool(SOUND_FILE.match(name))


def sound_path(root: Path, name: str) -> Path | None:
    """The file for a sound name, or None (unsafe name, missing file, outside the folder)."""
    if not is_sound_name(name):
        return None
    folder = root.resolve()
    p = (folder / name).resolve()
    return p if p.parent == folder and p.is_file() else None


def sound_files(root: Path) -> list[str]:
    """The playable files in the folder (sorted names)."""
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_file() and is_sound_name(p.name))


class SoundDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ok: str
    ng: str
    bundle: str
    pack: str

    @field_validator("ok", "ng", "bundle", "pack")
    @classmethod
    def _name(cls, v: str) -> str:
        if not is_sound_name(v):
            raise ValueError(f"sound '{v}': a file name in config/sounds/ (.wav / .mp3 / .ogg)")
        return v


class SoundLibrary(BaseModel):
    """The sound folder and its default sound per role."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    schema_: Literal[1] = Field(1, alias="schema")
    defaults: SoundDefaults
    root: Path = Field(Path(), exclude=True)

    def path(self, name: str) -> Path | None:
        return sound_path(self.root, name)

    def files(self) -> list[str]:
        return sound_files(self.root)

    def effective(self, operator: OperatorConfig | None) -> dict[Role, str]:
        """The file played for each role on this part (part setting, else the library default)."""
        op = operator or OperatorConfig()
        chosen: dict[Role, str | None] = {
            "ok": op.sounds.ok,
            "ng": op.sounds.ng,
            "bundle": op.bundle.sound if op.bundle else None,
            "pack": op.pack.sound if op.pack else None,
        }
        return {r: chosen[r] or getattr(self.defaults, r) for r in ROLES}

    def problems(self, operator: OperatorConfig | None) -> list[str]:
        """Sound files a part would play that are not in the library."""
        op = operator or OperatorConfig()
        used = self.effective(op)
        roles = [r for r in ROLES if r in ("ok", "ng") or getattr(op, r) is not None]
        return [
            f"operator {role} sound '{used[role]}' is not in {self.root.as_posix()}"
            for role in roles
            if self.path(used[role]) is None
        ]


def load_sound_library(root: Path) -> SoundLibrary:
    manifest = root / MANIFEST
    if not manifest.is_file():
        raise FileNotFoundError(f"sound library {manifest} not found")
    raw = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{manifest}: must be a mapping")
    return SoundLibrary.model_validate({**raw, "root": root})


def due_prompt(operator: OperatorConfig | None, ok_count: int) -> Prompt | None:
    """Which count prompt is due after an OK part, given the lot OK count *including* that part.

    A prompt is due when ``ok_count`` is a positive multiple of its ``every``. When both are due the pack
    prompt wins and the bundle prompt is skipped (legacy 7GO priority / 23GO nested check). Call it only
    after an OK result (legacy never prompted on NG, and manual counter changes do not prompt).
    """
    if operator is None or ok_count <= 0:
        return None
    if operator.pack is not None and operator.pack.on and ok_count % operator.pack.every == 0:
        return "pack"
    if operator.bundle is not None and operator.bundle.on and ok_count % operator.bundle.every == 0:
        return "bundle"
    return None
