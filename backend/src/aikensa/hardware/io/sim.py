"""In-memory I/O unit. Inputs are set from the API/UI (e.g. a virtual inspect button)."""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from typing import Any

from aikensa.hardware.io.base import IoDriver


class SimIo(IoDriver):
    def __init__(self, input_count: int = 16, output_count: int = 16) -> None:
        self.input_count = input_count
        self.output_count = output_count
        self._lock = threading.Lock()
        self._inputs = [False] * input_count
        self._outputs = [False] * output_count
        self._pulses: list[tuple[int, float]] = []  # (bit, release_at monotonic)

    # -- driver interface (monitor thread) --------------------------------------------------------
    def connect(self) -> None:
        pass

    def close(self) -> None:
        pass

    def read_inputs(self) -> tuple[bool, ...]:
        now = time.monotonic()
        with self._lock:
            keep = []
            for bit, release_at in self._pulses:
                if now >= release_at:
                    self._inputs[bit] = False
                else:
                    keep.append((bit, release_at))
            self._pulses = keep
            return tuple(self._inputs)

    def write_outputs(self, bits: Sequence[bool]) -> None:
        with self._lock:
            for i, b in enumerate(bits[: self.output_count]):
                self._outputs[i] = bool(b)

    # -- simulation controls (any thread) ---------------------------------------------------------
    def set_input(self, bit: int, value: bool) -> None:
        self._check(bit)
        with self._lock:
            self._inputs[bit] = value
            self._pulses = [(b, t) for b, t in self._pulses if b != bit]

    def pulse_input(self, bit: int, duration_ms: int = 200) -> None:
        """Press and release an input, like a physical push button."""
        self._check(bit)
        with self._lock:
            self._inputs[bit] = True
            self._pulses = [(b, t) for b, t in self._pulses if b != bit]
            self._pulses.append((bit, time.monotonic() + duration_ms / 1000))

    @property
    def outputs(self) -> tuple[bool, ...]:
        with self._lock:
            return tuple(self._outputs)

    def _check(self, bit: int) -> None:
        if not 0 <= bit < self.input_count:
            raise ValueError(f"input bit {bit} out of range 0..{self.input_count - 1}")

    def describe(self) -> dict[str, Any]:
        return {"simulated": True}
