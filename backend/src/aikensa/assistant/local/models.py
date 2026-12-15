"""Installed AI models (``data/models/assistant/<id>/``) and the program that runs them.

Every model folder holds ``model.gguf``, perhaps ``mmproj.gguf`` (its picture module) and ``info.json``: where
it came from, its licence, its checksum and the result of its self-test.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

from pydantic import BaseModel, Field

from aikensa.assistant.local.catalog import Catalog, Limits, RuntimeBuild
from aikensa.assistant.local.gguf import Gguf, GgufError, read_gguf
from aikensa.assistant.local.gpu import GB
from aikensa.core.paths import AppPaths


class SelfTest(BaseModel):
    ok: bool = Field(description="It loads and answers in Japanese: it may be used")
    at: str
    error: str | None = None
    load_s: float | None = None
    memory_gb: float | None = None
    tokens_per_s: float | None = None
    japanese: bool = False
    tools: bool = Field(False, description="It uses commands: answers about today's numbers are possible")
    picture: bool | None = Field(None, description="None = it has no picture module")


class ModelInfo(BaseModel):
    id: str
    name: str
    source: str = Field(description="recommended | huggingface | file")
    origin: str | None = None
    license: str | None = None
    free_license: bool = False
    sha256: str
    size: int
    mmproj_size: int | None = None
    added_at: str
    test: SelfTest | None = None


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", text.lower()).strip("-.")[:60] or "model"


class ModelStore:
    def __init__(self, paths: AppPaths) -> None:
        self.root = paths.models_dir / "assistant"

    # -- models ------------------------------------------------------------------------------------
    def folder(self, mid: str) -> Path:
        if mid != slug(mid) or mid in ("runtime", "downloads"):
            raise KeyError(f"no model '{mid}'")
        return self.root / mid

    def model_file(self, mid: str) -> Path:
        return self.folder(mid) / "model.gguf"

    def mmproj_file(self, mid: str) -> Path | None:
        f = self.folder(mid) / "mmproj.gguf"
        return f if f.is_file() else None

    def installed(self) -> list[ModelInfo]:
        out = []
        for f in sorted(self.root.glob("*/info.json")):
            try:
                info = ModelInfo.model_validate_json(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if info.id == f.parent.name and (f.parent / "model.gguf").is_file():
                out.append(info)
        return out

    def get(self, mid: str) -> ModelInfo:
        for m in self.installed():
            if m.id == mid:
                return m
        raise KeyError(f"model '{mid}' is not installed")

    def save(self, info: ModelInfo) -> None:
        f = self.folder(info.id) / "info.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(info.model_dump(), ensure_ascii=False, indent=1), encoding="utf-8")
        for left in range(50, -1, -1):
            try:
                os.replace(tmp, f)
                return
            except PermissionError:  # Windows: the settings page is reading it in this moment
                if not left:
                    raise
                time.sleep(0.02)

    def remove(self, mid: str) -> None:
        self.get(mid)
        shutil.rmtree(self.folder(mid))

    def gguf(self, mid: str) -> Gguf:
        return read_gguf(self.model_file(mid))

    # -- program -----------------------------------------------------------------------------------
    def runtime_exe(self, catalog: Catalog, build: RuntimeBuild | None) -> Path | None:
        if build is None:
            return None
        exe = self.runtime_folder(catalog, build) / "llama-server.exe"
        return exe if exe.is_file() else None

    def runtime_folder(self, catalog: Catalog, build: RuntimeBuild) -> Path:
        return self.root / "runtime" / f"{catalog.runtime.version}-{build.id}"


def check_chat_model(path: Path) -> Gguf:
    g = read_gguf(path)
    if g.is_picture_module:
        raise GgufError("this is a picture module, not an AI model")
    if g.split_count > 1:
        raise GgufError("a model split into several files is not supported")
    if not g.is_chat_model:
        raise GgufError("this model is not made for conversations (it has no chat template)")
    return g


def check_picture_module(path: Path) -> Gguf:
    g = read_gguf(path)
    if not g.is_picture_module:
        raise GgufError("this is not a picture module (mmproj)")
    return g


# -- memory ----------------------------------------------------------------------------------------
def need_gb(g: Gguf, context: int, limits: Limits, mmproj: int = 0) -> float:
    """GPU memory of the model with this reading memory (an estimate from the file's header)."""
    return (g.size + g.context_bytes(context) + mmproj) / GB + limits.overhead_gb


WINDOWS_GB = 0.8  # Windows and the AIKENSA window


def fits(size: int, total: int | None, limits: Limits) -> str | None:
    """``yes`` / ``tight`` / ``no`` on this PC's card, before a download (only the file size is known)."""
    if total is None:
        return None
    ctx_gb = 0.03 * size / 2.7e9 * limits.contexts[-1].tokens / 1024  # like Qwen3.5 4B, larger in proportion
    left = total / GB - WINDOWS_GB - limits.inspection_gb - limits.spare_gb
    left -= size / GB + ctx_gb + limits.overhead_gb
    return "yes" if left >= 0.5 else "tight" if left >= 0 else "no"
