"""ML runtime environment: safe ultralytics settings and the GPU report used by ``aikensa ml check``.

Torch / ultralytics are optional (``ml`` extra + one ``torch-*`` build); nothing here imports them at
module import time.
"""

from __future__ import annotations

import os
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
    return rep
