"""The log of every command an agent asked for: one JSON line each, one file per month.

``data/logs/assistant/<YYYY-MM>.jsonl``. It cannot be switched off, and an O command is refused when it cannot
be written.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any


class CommandLog:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._lock = threading.Lock()

    def _file(self, when: datetime) -> Path:
        return self.folder / f"{when:%Y-%m}.jsonl"

    def check(self) -> None:
        """Raises OSError when the log cannot be written."""
        self.folder.mkdir(parents=True, exist_ok=True)
        with self._lock, self._file(datetime.now()).open("a", encoding="utf-8"):
            pass

    def add(self, **entry: Any) -> dict[str, Any]:
        now = datetime.now()
        row = {"ts": now.isoformat(timespec="milliseconds"), **entry}
        self.folder.mkdir(parents=True, exist_ok=True)
        line = json.dumps(row, ensure_ascii=False, default=str) + "\n"
        with self._lock, self._file(now).open("a", encoding="utf-8") as f:
            f.write(line)
        return row

    def recent(self, limit: int = 100) -> list[dict[str, Any]]:
        """Newest first. A damaged line is skipped."""
        out: list[dict[str, Any]] = []
        files = sorted(self.folder.glob("????-??.jsonl"), reverse=True) if self.folder.is_dir() else []
        for f in files:
            with self._lock:
                lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
            for line in reversed(lines):
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
                if len(out) >= limit:
                    return out
        return out
