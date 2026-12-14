"""Start-up progress, shared by the start scripts, the server and the station window.

A double-click on the AIKENSA shortcut opens the station window first (it shows a loading page at once), then
checks for updates, maybe installs one (minutes when the screens are rebuilt) and starts the server. Each of
them writes its step into one small JSON file, ``<data>/logs/startup.json``, which the loading page shows:

    {"session": 1765700000.1, "updated": 1765700004.2,
     "steps": {"update": {"state": "done", "code": "up_to_date", "args": {"head": "ebb73fa"}}, ...}}

Steps: ``update`` (git fetch), ``install`` (merge, backend packages, web UI build), ``server``
(aikensa serve). States: running, done, skipped, warn, failed. ``code`` names the message the page shows
(its own ja / en text); ``args`` fill it in. The PowerShell side is ``Set-StartupStatus`` in
scripts/_common.ps1 (same format). Writing never raises: progress display must never stop a start.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path
from typing import Any

FILE_NAME = "startup.json"
STEPS = ("update", "install", "server")
STATES = ("running", "done", "skipped", "warn", "failed")


def status_file(logs_dir: Path) -> Path:
    return logs_dir / FILE_NAME


def read(path: Path) -> dict[str, Any] | None:
    """The status, or None when there is none / it cannot be read (being replaced, broken)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("steps", {}), dict):
        return None
    return data


def _write(path: Path, data: dict[str, Any]) -> None:
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        for _ in range(5):  # the window may be reading it this very moment
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                time.sleep(0.05)
        tmp.unlink(missing_ok=True)


def reset(path: Path) -> None:
    """A new start: forget the steps of the last one."""
    now = time.time()
    _write(path, {"session": now, "updated": now, "steps": {}})


def write(path: Path, step: str, state: str, code: str = "", **args: object) -> None:
    """Set one step (the others are kept)."""
    now = time.time()
    data = read(path) or {"session": now, "steps": {}}
    data.setdefault("steps", {})[step] = {
        "state": state,
        "code": code,
        "args": {k: str(v) for k, v in args.items()},
    }
    data["updated"] = now
    _write(path, data)
