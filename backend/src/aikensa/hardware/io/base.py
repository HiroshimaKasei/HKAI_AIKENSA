"""Digital I/O driver interface (PLC / Ethernet I/O unit / simulator)."""

from __future__ import annotations

import abc
from collections.abc import Sequence
from typing import Any


class IoError(RuntimeError):
    """Recoverable I/O failure (connection lost, timeout); the monitor will reconnect."""


class IoDriver(abc.ABC):
    """All methods are called from the single I/O monitor thread."""

    input_count: int = 16
    output_count: int = 16

    @abc.abstractmethod
    def connect(self) -> None: ...

    @abc.abstractmethod
    def close(self) -> None: ...

    @abc.abstractmethod
    def read_inputs(self) -> tuple[bool, ...]: ...

    @abc.abstractmethod
    def write_outputs(self, bits: Sequence[bool]) -> None: ...

    def describe(self) -> dict[str, Any]:
        return {}
