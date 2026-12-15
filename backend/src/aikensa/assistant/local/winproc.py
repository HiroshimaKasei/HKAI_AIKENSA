"""A child process that can be frozen, and that never outlives AIKENSA.

* :func:`tie` puts the child into a Windows job that ends it when this process ends, however that happens: a
  crashed AIKENSA never leaves a program behind that holds GPU memory.
* :func:`freeze` / :func:`thaw` stop and continue every thread of the child. A frozen AI model sends no more
  work to the GPU, so an inspection has it alone, and afterwards the answer simply goes on.
"""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
from ctypes import wintypes

_job: int | None = None


class _Basic(ctypes.Structure):
    _fields_ = (
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    )


class _Extended(ctypes.Structure):
    _fields_ = (
        ("Basic", _Basic),
        ("IoInfo", ctypes.c_ulonglong * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    )


_KILL_ON_CLOSE = 0x2000
_EXTENDED_INFO = 9


def tie(p: subprocess.Popen[bytes]) -> bool:
    """End ``p`` when this process ends. False = not possible here (it is still stopped normally)."""
    global _job
    if os.name != "nt":
        return False
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    if _job is None:  # one job, open as long as this process lives
        job = k.CreateJobObjectW(None, None)
        info = _Extended()
        info.Basic.LimitFlags = _KILL_ON_CLOSE
        if not job or not k.SetInformationJobObject(
            job, _EXTENDED_INFO, ctypes.byref(info), ctypes.sizeof(info)
        ):
            return False
        _job = job
    return bool(k.AssignProcessToJobObject(_job, int(p._handle)))  # type: ignore[attr-defined]


def _nt(name: str, p: subprocess.Popen[bytes]) -> None:
    fn = getattr(ctypes.WinDLL("ntdll"), name)
    fn.argtypes = [wintypes.HANDLE]
    status = fn(int(p._handle))  # type: ignore[attr-defined]
    if status != 0 and p.poll() is None:
        raise OSError(f"{name} failed: 0x{status & 0xFFFFFFFF:08x}")


def freeze(p: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        _nt("NtSuspendProcess", p)
    else:
        p.send_signal(signal.SIGSTOP)


def thaw(p: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        _nt("NtResumeProcess", p)
    else:
        p.send_signal(signal.SIGCONT)
