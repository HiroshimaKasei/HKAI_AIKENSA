"""GPU memory and driver version through NVML (``nvml.dll`` comes with the NVIDIA driver)."""

from __future__ import annotations

import ctypes
import os
import threading
from dataclasses import dataclass

GB = 1024**3


@dataclass(frozen=True)
class GpuMemory:
    total: int
    free: int

    @property
    def used(self) -> int:
        return self.total - self.free


class _Mem(ctypes.Structure):
    _fields_ = (("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong))


class Gpu:
    """The first NVIDIA GPU; every value is None when there is none."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lib: ctypes.CDLL | None = None
        self._dev = ctypes.c_void_p()
        self._tried = False

    def _open(self) -> ctypes.CDLL | None:
        with self._lock:
            if not self._tried:
                self._tried = True
                try:
                    lib = ctypes.CDLL("nvml.dll" if os.name == "nt" else "libnvidia-ml.so.1")
                    if (
                        lib.nvmlInit_v2() == 0
                        and lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self._dev)) == 0
                    ):
                        self._lib = lib
                except OSError:
                    pass
            return self._lib

    def memory(self) -> GpuMemory | None:
        lib = self._open()
        m = _Mem()
        if lib is None or lib.nvmlDeviceGetMemoryInfo(self._dev, ctypes.byref(m)) != 0:
            return None
        return GpuMemory(m.total, m.free)

    def name(self) -> str | None:
        lib = self._open()
        buf = ctypes.create_string_buffer(96)
        if lib is None or lib.nvmlDeviceGetName(self._dev, buf, 96) != 0:
            return None
        return buf.value.decode("utf-8", "replace")

    def driver(self) -> tuple[int, ...] | None:
        """(621, 47) for driver 621.47."""
        lib = self._open()
        buf = ctypes.create_string_buffer(80)
        if lib is None or lib.nvmlSystemGetDriverVersion(buf, 80) != 0:
            return None
        return tuple(int(x) for x in buf.value.decode().split(".") if x.isdigit())
