"""I/O monitor thread: polls the driver, debounces inputs, reports edges, writes outputs."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from aikensa.core.events import EventBus
from aikensa.hardware.io.base import IoDriver

log = logging.getLogger(__name__)


class Debouncer:
    """A bit changes its stable value only after the raw value held for ``debounce_s``.

    Pure logic (time is passed in) so it is unit-testable without threads.
    """

    def __init__(self, n_bits: int, debounce_s: float) -> None:
        self.debounce_s = debounce_s
        self.stable = [False] * n_bits
        self._candidate = [False] * n_bits
        self._since = [0.0] * n_bits

    def prime(self, raw: Sequence[bool]) -> None:
        """Take ``raw`` as it is, without edges (after a new connection)."""
        n = len(self.stable)
        self.stable = [bool(v) for v in raw[:n]] + [False] * (n - len(raw))
        self._candidate = list(self.stable)

    def update(self, raw: tuple[bool, ...], now: float) -> list[tuple[int, bool]]:
        """Feed one sample; return the list of (bit, new_stable_value) changes."""
        edges: list[tuple[int, bool]] = []
        for i, v in enumerate(raw[: len(self.stable)]):
            if v != self._candidate[i]:
                self._candidate[i] = v
                self._since[i] = now
            if self._candidate[i] != self.stable[i] and now - self._since[i] >= self.debounce_s:
                self.stable[i] = self._candidate[i]
                edges.append((i, self.stable[i]))
        return edges


@dataclass
class IoStatus:
    driver: str
    connected: bool = False
    last_error: str | None = None
    inputs: list[bool] = field(default_factory=list)
    outputs: list[bool] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


class IoMonitor:
    def __init__(
        self,
        driver: IoDriver,
        driver_name: str,
        poll_interval_ms: int,
        trigger_bit: int | None,
        debounce_ms: int,
        on_trigger: Callable[[], None] | None = None,
        bus: EventBus | None = None,
        owns_outputs: bool = False,
        prime_inputs: bool = False,
        on_connect: Callable[[list[bool]], None] | None = None,
        on_input: Callable[[int, bool, list[bool]], None] | None = None,
        on_poll: Callable[[IoMonitor], None] | None = None,
        quiet_outputs: frozenset[int] = frozenset(),
    ) -> None:
        """``owns_outputs``: outputs are written once after every connection, so an old OK never stays (a PLC
        keeps its memory when AIKENSA goes), and switched off when AIKENSA stops. Otherwise they are only
        written when one changes.

        ``prime_inputs``: what is already on when the connection comes is no press. ``on_connect(inputs)``,
        ``on_input(bit, value, inputs)`` (every edge) and ``on_poll(monitor)`` (before outputs are written:
        call :meth:`set_output` there) run on this thread: they must be quick. Changes of ``quiet_outputs``
        alone (the heartbeat) are not published."""
        self.driver = driver
        self.owns_outputs = owns_outputs
        self.poll_s = poll_interval_ms / 1000
        self.trigger_bit = trigger_bit
        self.on_trigger = on_trigger
        self.bus = bus
        self.prime_inputs = prime_inputs
        self.on_connect = on_connect
        self.on_input = on_input
        self.on_poll = on_poll
        self.quiet_outputs = quiet_outputs
        self._hook_failed = False
        self.debouncer = Debouncer(driver.input_count, debounce_ms / 1000)
        self.status = IoStatus(
            driver=driver_name, inputs=[False] * driver.input_count, outputs=[False] * driver.output_count
        )
        self._desired_outputs = [False] * driver.output_count
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="io-monitor", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
        self._thread = None

    def set_timing(self, poll_interval_ms: int, debounce_ms: int) -> None:
        """Change poll interval / debounce live (Settings page); takes effect on the next poll."""
        self.poll_s = poll_interval_ms / 1000
        self.debouncer.debounce_s = debounce_ms / 1000

    def set_output(self, bit: int, value: bool) -> None:
        """Request an output change; it is written on the next poll cycle."""
        with self._lock:
            self._desired_outputs[bit] = value

    def describe(self) -> dict[str, Any]:
        d = self.status.to_dict()
        d["trigger_bit"] = self.trigger_bit
        d["poll_interval_ms"] = round(self.poll_s * 1000)
        d["debounce_ms"] = round(self.debouncer.debounce_s * 1000)
        d["driver_info"] = self.driver.describe()
        return d

    def _publish(self, type_: str, **data: Any) -> None:
        if self.bus:
            self.bus.publish(type_, **data)

    def _set_connected(self, connected: bool, error: str | None = None) -> None:
        if connected != self.status.connected or error != self.status.last_error:
            self.status.connected = connected
            self.status.last_error = error
            self._publish("io.connection", connected=connected, error=error)

    def _run(self) -> None:
        backoff = 0.5
        while not self._stop.is_set():
            try:
                self.driver.connect()
            except Exception as exc:
                log.warning("I/O connect failed: %s", exc)
                self._set_connected(False, str(exc))
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 30.0)
                continue
            try:
                if self.prime_inputs:
                    self._prime()
                if self.on_connect:
                    self._hook(self.on_connect, list(self.status.inputs))
                if self.owns_outputs:
                    self._write_all()
                self._set_connected(True)
                while not self._stop.is_set():
                    self._poll_once()
                    backoff = 0.5
                    self._stop.wait(self.poll_s)
                if self.owns_outputs:
                    self.driver.write_outputs([False] * self.driver.output_count)
            except Exception as exc:
                log.warning("I/O error: %s", exc)
                self._set_connected(False, str(exc))
            finally:
                try:
                    self.driver.close()
                except Exception:
                    log.exception("I/O close failed")
            if not self._stop.is_set():  # connected but refused (e.g. a wrong address): not in a tight loop
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 30.0)
        self._set_connected(False)

    def _hook(self, fn: Callable[..., None], *args: Any) -> None:
        """A failing hook must not cut the connection; the same failure on every poll is logged once."""
        try:
            fn(*args)
            self._hook_failed = False
        except Exception:
            if not self._hook_failed:
                log.exception("I/O handler failed")
            self._hook_failed = True

    def _prime(self) -> None:
        raw = self.driver.read_inputs()
        self.debouncer.prime(raw)
        self.status.inputs = list(self.debouncer.stable)

    def _write_all(self) -> None:
        if self.on_poll:  # what is true now, not what was wanted before the connection was lost
            self._hook(self.on_poll, self)
        with self._lock:
            desired = list(self._desired_outputs)
        self.driver.write_outputs(desired)
        self.status.outputs = desired

    def _poll_once(self) -> None:
        raw = self.driver.read_inputs()
        now = time.monotonic()
        edges = self.debouncer.update(raw, now)
        self.status.inputs = list(self.debouncer.stable)
        for bit, value in edges:
            self._publish("io.input", bit=bit, value=value)
            if self.on_input:
                self._hook(self.on_input, bit, value, list(self.status.inputs))
            if bit == self.trigger_bit and value and self.on_trigger:
                log.info("trigger input %d rising edge", bit)
                try:
                    self.on_trigger()
                except Exception:
                    log.exception("trigger handler failed")
        if self.on_poll:
            self._hook(self.on_poll, self)
        with self._lock:
            desired = list(self._desired_outputs)
        if desired != self.status.outputs:
            self.driver.write_outputs(desired)
            before, self.status.outputs = self.status.outputs, desired
            if any(
                a != b and i not in self.quiet_outputs
                for i, (a, b) in enumerate(zip(before, desired, strict=True))
            ):
                self._publish("io.outputs", outputs=desired)
