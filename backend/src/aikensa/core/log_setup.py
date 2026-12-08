"""Logging setup: console + rotating UTF-8 file + native fault log.

The native fault log (faulthandler) catches access violations inside camera SDKs / OpenCV / CUDA,
which never reach Python's exception hooks.
"""

from __future__ import annotations

import faulthandler
import logging
import logging.handlers
import sys
from pathlib import Path
from typing import TextIO

_FMT = "%(asctime)s.%(msecs)03d %(levelname)-7s %(threadName)-14s %(name)s: %(message)s"
_DATEFMT = "%Y-%m-%d %H:%M:%S"
_fault_file: TextIO | None = None


def setup_logging(logs_dir: Path, level: str = "INFO") -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(level)
    for h in list(root.handlers):
        root.removeHandler(h)

    formatter = logging.Formatter(_FMT, _DATEFMT)

    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(formatter)
    root.addHandler(console)

    file_handler = logging.handlers.RotatingFileHandler(
        logs_dir / "aikensa.log", maxBytes=10 * 1024 * 1024, backupCount=10, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    global _fault_file
    if _fault_file is None:
        _fault_file = open(logs_dir / "fault.log", "a", encoding="utf-8")  # noqa: SIM115 - kept open
        faulthandler.enable(file=_fault_file, all_threads=True)

    # uvicorn installs its own handlers; route them through ours.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True
    logging.getLogger("uvicorn.access").setLevel("WARNING")
    logging.getLogger("asyncio").addFilter(_drop_windows_disconnect_noise)


def _drop_windows_disconnect_noise(record: logging.LogRecord) -> bool:
    """Windows' Proactor loop logs a ConnectionResetError traceback every time a browser tab closes
    a WebSocket (asyncio _call_connection_lost). It is harmless; keep it out of the production log."""
    exc = record.exc_info[1] if record.exc_info else None
    return not (isinstance(exc, ConnectionResetError) and "_call_connection_lost" in record.getMessage())
