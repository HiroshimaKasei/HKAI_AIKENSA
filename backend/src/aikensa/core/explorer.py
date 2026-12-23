"""Open a folder in Windows Explorer on the screen of this PC."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def open_folder(folder: Path) -> None:
    """The caller makes sure that the person sits at this PC. ``OSError`` when it cannot be opened."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        raise OSError("only on Windows")
    os.startfile(folder)
