"""One AIKENSA per PC (core/single_instance.py)."""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from aikensa.core import single_instance as si

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows named mutex")


def _name() -> str:
    return f"Local\\AIKENSA-test-{uuid.uuid4().hex}"  # never the real names: a running station is untouched


def test_second_lock_is_refused_until_released() -> None:
    name = _name()
    first = si.InstanceLock(name)
    assert first.acquired
    assert not si.InstanceLock(name).acquired
    first.release()
    with si.InstanceLock(name) as again:
        assert again.acquired


def test_wait_for_a_lock_that_is_being_freed() -> None:
    # a window still closing after 終了 holds its lock for a moment: a new start waits, not gives up
    import threading

    name = _name()
    first = si.InstanceLock(name)
    assert not si.wait_for_lock(name, timeout_s=0.3, poll_s=0.05).acquired
    threading.Timer(0.2, first.release).start()
    with si.wait_for_lock(name, timeout_s=3.0, poll_s=0.05) as lock:
        assert lock.acquired


def test_other_process_sees_the_lock() -> None:
    name = _name()
    code = (
        "import sys; from aikensa.core.single_instance import InstanceLock; "
        f"sys.exit(0 if InstanceLock({name!r}).acquired else 3)"
    )
    with si.InstanceLock(name) as lock:
        assert lock.acquired
        assert subprocess.run([sys.executable, "-c", code]).returncode == 3
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0  # freed with the holder


def test_guard_can_be_turned_off(monkeypatch: pytest.MonkeyPatch) -> None:
    name = _name()
    monkeypatch.setenv("AIKENSA_SINGLE_INSTANCE", "0")
    with si.InstanceLock(name) as a, si.InstanceLock(name) as b:
        assert a.acquired and b.acquired


def test_station_window_wait_page_shows_the_logo(tmp_path: Path) -> None:
    from aikensa.core.paths import AppPaths, find_home
    from aikensa.desktop import loading_html

    logo = AppPaths(find_home(), tmp_path).logo_file
    assert logo.is_file() and "<svg" in loading_html(logo)
    assert "__LOGO__" not in loading_html(None) and "<svg" not in loading_html(tmp_path / "missing.svg")
