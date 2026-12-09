"""`aikensa ml check` hints: an old MSVC runtime beside python.exe, and RTX 50xx on a pre-cu128 build."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from aikensa.inference import environment as env


def test_hint_old_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(env, "runtime_problem", lambda: "old msvcp140.dll")
    err = 'OSError: [WinError 1114] ... Error loading "c10.dll" or one of its dependencies.'
    assert env._hint({"error": err}) == "old msvcp140.dll"
    monkeypatch.setattr(env, "runtime_problem", lambda: None)
    assert "Visual C++" in str(env._hint({"error": err}))


@pytest.mark.parametrize(
    ("cap", "cuda", "needs_cu128"),
    [("12.0", "12.6", True), ("12.0", "11.8", True), ("12.0", "12.8", False), ("12.0", "12.10", False),
     ("8.6", "12.6", False), ("8.9", "11.8", False), ("7.5", "12.8", False)],
)  # fmt: skip
def test_hint_blackwell(cap: str, cuda: str, needs_cu128: bool) -> None:
    hint = env._hint({"error": None, "capability": cap, "cuda_build": cuda})
    assert (hint is not None and "cu128" in hint) is needs_cu128


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file versions")
def test_file_version_reads_system_dll() -> None:
    v = env._file_version(Path(r"C:\Windows\System32\kernel32.dll"))
    assert v is not None and v[0] >= 6
    assert env._file_version(Path(r"C:\nope\missing.dll")) is None
