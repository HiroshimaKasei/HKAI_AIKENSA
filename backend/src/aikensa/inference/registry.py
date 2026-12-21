"""Model registry: checkpoints are immutable files identified by SHA-256; recipes use named aliases.

```
data/models/
  registry.yaml                  entries (sha -> file, source, added) + aliases (name@tag -> sha, history)
  store/<sha12>-<original>.pt    the checkpoint files (never overwritten)
```
An alias looks like ``828XXW0X0P/clip@current``. Changing it keeps the previous target in its history, so a
rollback is "point the alias back". Every inspection trace records the SHA of each model it used.
"""

from __future__ import annotations

import copy
import hashlib
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from aikensa.domain.recipe import ModelRef
from aikensa.inference.backend import ModelHandle

ALIAS = re.compile(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*@[A-Za-z0-9_.-]+$")
_hash_cache: dict[tuple[str, int, int], str] = {}
_hash_lock = threading.Lock()
# A file's (size, mtime) names its content only once the mtime is older than the file clock's step: Windows
# stamps files with a clock that moves in 15.6 ms steps (FAT: 2 s), so a rewrite of the same size within one
# step keeps the stamp. A cache keyed by a newer stamp returned the old SHA-256 of a rewritten checkpoint.
_SETTLE_NS = 2_000_000_000


def _settled(mtime_ns: int, now_ns: int) -> bool:
    """True when every later write to the file gets a newer mtime (``now_ns`` taken before the stat)."""
    return now_ns - mtime_ns > _SETTLE_NS


def sha256_file(path: Path) -> str:
    now = time.time_ns()
    st = path.stat()
    key = (str(path.resolve()), st.st_size, st.st_mtime_ns)
    with _hash_lock:
        if key in _hash_cache:
            return _hash_cache[key]
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    digest = h.hexdigest()
    if _settled(st.st_mtime_ns, now):
        with _hash_lock:
            _hash_cache[key] = digest
    return digest


def _replace(tmp: Path, dest: Path, tries: int = 50) -> None:
    """``os.replace`` that waits for a reader: on Windows the rename is refused (access denied) while another
    thread has ``dest`` open (e.g. the SAM 2 page polling while a download links a model)."""
    for i in range(tries):
        try:
            os.replace(tmp, dest)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.02)


@dataclass(frozen=True)
class ModelEntry:
    sha256: str
    file: str  # relative to the models dir
    source: str | None
    added_at: str


class ModelRegistry:
    def __init__(self, models_dir: Path) -> None:
        self.dir = models_dir
        self.file = models_dir / "registry.yaml"
        self._lock = threading.Lock()
        self._cached: tuple[tuple[int, int], dict[str, Any]] | None = None  # registry.yaml, while unchanged

    # -- storage ---------------------------------------------------------------------------------
    def _load(self) -> dict[str, Any]:
        if not self.file.is_file():
            return {"models": {}, "aliases": {}}
        now = time.time_ns()
        st = self.file.stat()
        stamp = (st.st_mtime_ns, st.st_size)
        cached = self._cached
        if cached is None or cached[0] != stamp:
            raw = yaml.safe_load(self.file.read_text(encoding="utf-8")) or {}
            raw.setdefault("models", {})
            raw.setdefault("aliases", {})
            cached = (stamp, raw)
            # Another registry object (the library, a package import) may rewrite the file within one step
            # of the file clock without changing its size: a fresh stamp is read again, never trusted.
            self._cached = cached if _settled(st.st_mtime_ns, now) else None
        return copy.deepcopy(cached[1])  # callers change it before saving

    def _save(self, data: dict[str, Any]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(data, sort_keys=True, allow_unicode=True), encoding="utf-8")
        _replace(tmp, self.file)

    # -- queries ---------------------------------------------------------------------------------
    def entries(self) -> list[ModelEntry]:
        return [ModelEntry(sha, **e) for sha, e in self._load()["models"].items()]

    def aliases(self) -> dict[str, str]:
        return {a: v["sha256"] for a, v in self._load()["aliases"].items()}

    def entry(self, sha: str) -> ModelEntry:
        e = self._load()["models"].get(sha)
        if e is None:
            raise KeyError(f"model {sha[:12]} is not in the registry")
        return ModelEntry(sha, **e)

    def resolve_alias(self, alias: str) -> ModelEntry:
        a = self._load()["aliases"].get(alias)
        if a is None:
            raise KeyError(
                f"model alias '{alias}' is not defined (aikensa models add <file> --alias {alias})"
            )
        return self.entry(a["sha256"])

    # -- changes ---------------------------------------------------------------------------------
    def add(
        self, src: Path, alias: str | None = None, source: str | None = None, name: str | None = None
    ) -> ModelEntry:
        """Copy a checkpoint into the store (idempotent) and optionally point an alias at it. ``name`` is the
        file name to keep (an upload arrives in a temporary file)."""
        if not src.is_file():
            raise FileNotFoundError(src)
        sha = sha256_file(src)
        with self._lock:
            data = self._load()
            if sha not in data["models"]:
                rel = Path("store") / f"{sha[:12]}-{Path(name or src.name).name}"
                dest = self.dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_suffix(".part")
                shutil.copy2(src, tmp)
                if sha256_file(tmp) != sha:
                    tmp.unlink()
                    raise OSError(f"copy of {src} is corrupt")
                os.replace(tmp, dest)
                data["models"][sha] = {
                    "file": rel.as_posix(),
                    "source": source or str(src),
                    "added_at": datetime.now().isoformat(timespec="seconds"),
                }
                self._save(data)
        if alias:
            self.set_alias(alias, sha)
        return self.entry(sha)

    def set_alias(self, alias: str, sha: str, note: str | None = None) -> None:
        """Point an alias at a model; the previous target joins the alias history (rollback: point back)."""
        self.set_aliases({alias: sha}, note)

    def set_aliases(self, targets: dict[str, str], note: str | None = None) -> None:
        """Several aliases in one step (all or none): a part never runs with half of an update."""
        for alias in targets:
            if not ALIAS.match(alias):
                raise ValueError(f"invalid alias '{alias}' (expected name/role@tag)")
        with self._lock:
            data = self._load()
            for sha in targets.values():
                if sha not in data["models"]:
                    raise KeyError(f"model {sha[:12]} is not in the registry")
            now = datetime.now().isoformat(timespec="seconds")
            changed = False
            for alias, sha in targets.items():
                cur = data["aliases"].get(alias)
                if cur and cur["sha256"] == sha:
                    continue
                history = list(cur.get("history", [])) if cur else []
                if cur:
                    old = {
                        "sha256": cur["sha256"],
                        "since": cur.get("since"),
                        "until": now,
                        "note": cur.get("note"),
                    }
                    history.append({k: v for k, v in old.items() if v is not None})
                data["aliases"][alias] = {"sha256": sha, "since": now, "note": note, "history": history}
                changed = True
            if changed:
                self._save(data)

    def alias_detail(self, alias: str) -> dict[str, Any]:
        """Current target (since when, why) and the earlier targets of an alias, newest first."""
        a = self._load()["aliases"].get(alias)
        if a is None:
            raise KeyError(f"model alias '{alias}' is not defined")
        return {
            "alias": alias,
            "sha256": a["sha256"],
            "since": a.get("since"),
            "note": a.get("note"),
            "history": list(reversed(a.get("history", []))),
        }

    # -- what is inside a checkpoint --------------------------------------------------------------
    def path(self, sha: str) -> Path:
        return self.dir / self.entry(sha).file

    def info(self, sha: str) -> dict[str, Any]:
        """Task, class id -> name, keypoints, training size of a stored checkpoint (cached per SHA-256)."""
        import json

        from aikensa.inference.checkpoint import checkpoint_info

        cache = self.dir / "info" / f"{sha}.json"
        if cache.is_file():
            info = dict(json.loads(cache.read_text(encoding="utf-8")))
            info["names"] = {int(k): v for k, v in info["names"].items()}  # JSON keys are strings
            return info
        info = checkpoint_info(self.path(sha))
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        _replace(tmp, cache)
        return info

    def alias_of(self, sha: str) -> list[str]:
        return sorted(a for a, s in self.aliases().items() if s == sha)

    # -- recipe models ---------------------------------------------------------------------------
    def handle(self, name: str, ref: ModelRef) -> ModelHandle:
        if ref.alias is not None:
            e = self.resolve_alias(ref.alias)
            path = self.dir / e.file
            sha = e.sha256
        else:
            path = Path(ref.file or "")
            path = path if path.is_absolute() else self.dir / path
            if not path.is_file():
                raise FileNotFoundError(f"model file not found: {path}")
            sha = sha256_file(path)
        if not path.is_file():
            raise FileNotFoundError(f"model file missing from the store: {path}")
        return ModelHandle(name=name, path=path, sha256=sha, task=ref.task, swap_rb=ref.swap_rb)
