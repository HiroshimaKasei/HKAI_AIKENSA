"""Replacing a file that another thread may be reading at the same moment."""

from __future__ import annotations

import os
import time
from pathlib import Path


def replace_file(src: Path, dest: Path, tries: int = 50) -> None:
    """``os.replace`` that waits for a reader. On Windows the rename is refused (access denied, in use) while
    a thread has one of the two files open: the SAM 2 page polling while a download links a model, a part file
    read at the start while it is deleted."""
    for i in range(tries):
        try:
            os.replace(src, dest)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.02)
