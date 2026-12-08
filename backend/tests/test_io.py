from __future__ import annotations

import threading
import time

from aikensa.hardware.io.monitor import Debouncer, IoMonitor
from aikensa.hardware.io.sim import SimIo


def test_debouncer_ignores_glitches() -> None:
    d = Debouncer(2, debounce_s=0.04)
    assert d.update((True, False), 0.00) == []
    assert d.update((False, False), 0.01) == []  # 10 ms glitch -> ignored
    assert d.update((False, False), 0.10) == []
    assert d.stable == [False, False]


def test_debouncer_reports_rising_and_falling_edges() -> None:
    d = Debouncer(1, debounce_s=0.04)
    d.update((True,), 0.00)
    assert d.update((True,), 0.02) == []
    assert d.update((True,), 0.05) == [(0, True)]
    assert d.update((True,), 0.20) == []  # held: no repeat
    d.update((False,), 0.30)
    assert d.update((False,), 0.35) == [(0, False)]


def test_monitor_fires_trigger_once_per_press_and_writes_outputs() -> None:
    io = SimIo(4, 4)
    fired = threading.Event()
    count: list[int] = []

    def on_trigger() -> None:
        count.append(1)
        fired.set()

    mon = IoMonitor(io, "sim", poll_interval_ms=5, trigger_bit=0, debounce_ms=10, on_trigger=on_trigger)
    mon.start()
    try:
        io.pulse_input(0, 100)
        assert fired.wait(2)
        mon.set_output(2, True)
        deadline = time.monotonic() + 2
        while not io.outputs[2] and time.monotonic() < deadline:
            time.sleep(0.01)
        assert io.outputs[2]
        time.sleep(0.2)  # button released by now; must not re-fire
    finally:
        mon.stop()
    assert len(count) == 1
