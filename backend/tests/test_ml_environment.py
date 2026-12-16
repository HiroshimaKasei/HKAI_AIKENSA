"""`aikensa ml check` hints: an old / missing MSVC runtime, and RTX 50xx on a pre-cu128 build."""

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
    hint = str(env._hint({"error": err}))  # runtime fine: another cause, no advice to install it
    assert "new enough" in hint and "aka.ms" not in hint
    assert "paging file" in str(env._hint({"error": "OSError: [WinError 1455] ... torch_cuda.dll"}))


def _runtime(monkeypatch: pytest.MonkeyPatch, dll: Path, version: tuple[int, ...] | None) -> str | None:
    monkeypatch.setattr(env.sys, "platform", "win32")
    monkeypatch.setattr(env, "_system_runtime", lambda: Path("/win/System32/msvcp140.dll"))
    monkeypatch.setattr(env, "_runtime_dll", lambda: dll)
    monkeypatch.setattr(env, "_file_version", lambda _: version)
    return env.runtime_problem()


@pytest.mark.parametrize("version", [(14, 29, 30153, 0), (14, 36, 32532, 0), None])
def test_old_or_missing_windows_runtime(
    monkeypatch: pytest.MonkeyPatch, version: tuple[int, ...] | None
) -> None:
    msg = str(_runtime(monkeypatch, Path("/win/System32/msvcp140.dll"), version))
    assert env.VC_REDIST_URL in msg and "restart Windows" in msg
    assert "NVIDIA" not in msg and "CPU" not in msg
    if version:
        assert ".".join(map(str, version)) in msg


def test_old_runtime_beside_python(monkeypatch: pytest.MonkeyPatch) -> None:
    msg = str(_runtime(monkeypatch, Path("/miniconda/msvcp140.dll"), (14, 27, 29016, 0)))
    assert "-Python managed" in msg and "aka.ms" not in msg


def test_new_runtime_is_no_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _runtime(monkeypatch, Path("/win/System32/msvcp140.dll"), (14, 44, 35211, 0)) is None


def test_setup_script_uses_the_same_numbers() -> None:
    """scripts/_common.ps1 checks the runtime before the venv exists: same minimum and link as here."""
    ps1 = (Path(__file__).parents[2] / "scripts" / "_common.ps1").read_text(encoding="utf-8-sig")
    assert f"$MsvcRuntimeMin = [version]'{'.'.join(map(str, env.MIN_MSVC_RUNTIME))}'" in ps1
    assert f"$VcRedistUrl = '{env.VC_REDIST_URL}'" in ps1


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
