"""ML runtime environment: safe ultralytics settings and the GPU report used by ``aikensa ml check``.

Torch / ultralytics are optional (``ml`` extra + one ``torch-*`` build); nothing here imports them at
module import time.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from pathlib import Path
from typing import Any


def prepare_ultralytics(config_dir: Path) -> None:
    """Call before the first ``import ultralytics``.

    Keeps ultralytics' settings file under our data dir, and stops it from contacting the internet
    (hub, analytics, asset downloads) or pip-installing packages at runtime on a production PC.
    """
    config_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("YOLO_CONFIG_DIR", str(config_dir))
    os.environ["YOLO_OFFLINE"] = "1"
    os.environ["YOLO_AUTOINSTALL"] = "false"
    os.environ.setdefault("YOLO_VERBOSE", "false")


def _version(module: str) -> str | None:
    try:
        from importlib.metadata import version

        return version(module)
    except Exception:
        return None


# torch >= 2.8 on Windows needs the MSVC runtime 14.40+; an older msvcp140.dll next to python.exe (e.g. a 2020
# Anaconda / Miniconda base interpreter ships 14.27) is loaded first and c10.dll fails with WinError 1114.
MIN_MSVC_RUNTIME = (14, 40)


def _file_version(path: Path) -> tuple[int, ...] | None:
    """Windows file version (major, minor, build, private) of a DLL, or None."""
    if sys.platform != "win32" or not path.is_file():
        return None
    try:
        ver = ctypes.windll.version  # type: ignore[attr-defined]
        size = ver.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(str(path), 0, size, buf):
            return None
        ptr, n = ctypes.c_void_p(), ctypes.c_uint()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(n)) or not ptr.value:
            return None
        ms, ls = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint32 * 13)).contents[2:4]
        return (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
    except Exception:
        return None


def runtime_problem() -> str | None:
    """An outdated MSVC runtime beside the Python interpreter that torch would load (Windows), or None."""
    dll = Path(sys.base_prefix) / "msvcp140.dll"
    v = _file_version(dll)
    if v is None or v[:2] >= MIN_MSVC_RUNTIME:
        return None
    return (
        f"{dll} is version {'.'.join(map(str, v))} (older than "
        f"{'.'.join(map(str, MIN_MSVC_RUNTIME))}): Windows loads it instead of the up-to-date one in "
        "System32 and torch cannot start. Rebuild the venv on uv's own Python 3.11: "
        r"scripts\setup.ps1 (default -Python managed)"
    )


def _ver(s: object) -> tuple[int, ...]:
    return tuple(int(x) for x in str(s).split(".") if x.isdigit())


def _hint(rep: dict[str, Any]) -> str | None:
    err = rep.get("error") or ""
    if "1114" in err or "c10.dll" in err:
        fallback = "torch DLLs failed to load: update the Microsoft Visual C++ 2015-2022 runtime"
        return runtime_problem() or fallback
    cap, cuda = rep.get("capability"), rep.get("cuda_build")
    if cap and cuda and _ver(cap) >= (12, 0) and _ver(cuda) < (12, 8):
        return r"RTX 50xx (Blackwell) needs the cu128 PyTorch build: scripts\setup.ps1 -Torch cu128"
    return None


def ml_report(run_kernel: bool = True) -> dict[str, Any]:
    """What the installed ML stack can do on this PC (torch build, CUDA device, a real GPU kernel run)."""
    rep: dict[str, Any] = {
        "torch": _version("torch"),
        "torchvision": _version("torchvision"),
        "ultralytics": _version("ultralytics"),
        "sahi": _version("sahi"),
        "cuda_build": None,
        "cuda_available": False,
        "device": None,
        "capability": None,
        "memory_gb": None,
        "arch_list": None,
        "kernel_ms": None,
        "gpu_ok": False,
        "error": None,
        "hint": None,
    }
    if rep["torch"] is None:
        rep["error"] = r"torch is not installed (scripts\setup.ps1 installs the ml extra)"
        return rep
    try:
        import torch

        rep["cuda_build"] = torch.version.cuda
        rep["cuda_available"] = bool(torch.cuda.is_available())
        if not rep["cuda_available"]:
            rep["error"] = (
                "this torch build has no CUDA support"
                if torch.version.cuda is None
                else "CUDA build installed, but no usable GPU / driver"
            )
            return rep
        props = torch.cuda.get_device_properties(0)
        rep["device"] = props.name
        rep["capability"] = f"{props.major}.{props.minor}"
        rep["memory_gb"] = round(props.total_memory / 2**30, 1)
        rep["arch_list"] = torch.cuda.get_arch_list()
        if run_kernel:  # an unsupported GPU architecture fails here ("no kernel image is available")
            a = torch.randn(1024, 1024, device="cuda")
            torch.cuda.synchronize()
            t0 = time.perf_counter()
            b = (a @ a).sum().item()
            torch.cuda.synchronize()
            rep["kernel_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            if b != b:  # NaN
                raise RuntimeError("GPU kernel returned NaN")
        rep["gpu_ok"] = True
    except Exception as exc:
        rep["error"] = f"{type(exc).__name__}: {exc}"
    rep["hint"] = _hint(rep)
    return rep
