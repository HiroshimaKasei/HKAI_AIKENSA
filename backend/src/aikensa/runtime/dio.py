"""DIO functions at work: PLC inputs -> actions, state of the inspection -> PLC outputs (domain/dio.py).

* Inputs arrive from the I/O monitor thread (debounced edges). Actions run one after the other on one worker:
  a part selection is finished before the inspection that follows it. An action that waited longer than
  ``LATE_S`` is refused instead of surprising somebody.
* Every action calls the same function as the button on the screen; what the screen refuses is refused here.
* A part the PLC asked for that cannot be selected blocks inspections until a part is chosen
  (``ProductionController.part_refused``): the old part must not be inspected in its place.
* Sensors of an inspection layout (``position_present``) are levels: read at the press. When one goes off, the
  result of its position ends: a new part put there must not stand under the old part's OK.
* Outputs are worked out on every poll (:meth:`DioController.tick`) and written by the monitor.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from aikensa.domain.dio import BLINK_S, REFUSED_MS, RESULT_OUTPUTS, DioFunctions, DioInput, DioOutput
from aikensa.domain.station import IoConfig, io_functions

if TYPE_CHECKING:
    from aikensa.hardware.io.monitor import IoMonitor
    from aikensa.runtime.station import StationRuntime

log = logging.getLogger(__name__)

LATE_S = 2.0
READY_CHECK_S = 0.5
COUNTS = {
    "ok_plus": (1, 0),
    "ok_minus": (-1, 0),
    "ng_plus": (0, 1),
    "ng_minus": (0, -1),
    "ng_to_ok": (1, -1),
    "ok_to_ng": (-1, 1),
}


class Refused(RuntimeError):
    """The input is understood but cannot be carried out now (``code`` = why, for the screens)."""

    def __init__(self, code: str, detail: str | None = None, told: bool = False) -> None:
        super().__init__(detail or code)
        self.code = code
        self.told = told  # the screens know already (production.rejected)


class DioController:
    def __init__(self, rt: StationRuntime, clock: Callable[[], float] = time.monotonic) -> None:
        self.rt = rt
        self._clock = clock
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dio")
        self._lock = threading.Lock()
        self._held: dict[int, float] = {}  # input bit -> on since (functions that must be held)
        self._result: dict[str, float] = {}  # result output on -> since
        self._positions: dict[int, str] = {}  # layout position -> verdict of the last press
        self._taken: set[int] = set()  # positions whose part was taken away since the press
        self._refused_at: float | None = None
        self._ready: tuple[float, bool] = (-1e9, False)
        self._fn: tuple[IoConfig, DioFunctions] = (rt.config.io, io_functions(rt.config.io))

    @property
    def functions(self) -> DioFunctions:
        io = self.rt.config.io  # replaced as a whole when the settings change
        if io is not self._fn[0]:
            self._fn = (io, io_functions(io))
        return self._fn[1]

    # -- inputs (I/O monitor thread) -------------------------------------------------------------
    def on_connect(self, inputs: list[bool]) -> None:
        """What is on already is no press. Only a selector switch counts: its part is selected when another
        one is (it was turned while AIKENSA was off)."""
        self._held.clear()
        on = [
            r
            for r in self.functions.inputs
            if r.function == "part_select" and r.bit < len(inputs) and inputs[r.bit]
        ]
        if len(on) == 1 and on[0].part != self.rt.production.selected:
            self._submit(on[0], inputs)

    def on_input(self, bit: int, value: bool, inputs: list[bool]) -> None:
        row = next((r for r in self.functions.inputs if r.bit == bit), None)
        if row is None or row.function in ("inspect_enable", "part_bit"):  # levels: read when needed
            return
        if row.function == "position_present":
            if not value and row.position is not None:
                with self._lock:
                    self._positions.pop(row.position, None)
                    self._taken.add(row.position)
            return
        if not value:
            self._held.pop(bit, None)
        elif row.hold_ms:
            self._held[bit] = self._clock()
        else:
            self._submit(row, inputs)

    def _submit(self, row: DioInput, inputs: list[bool]) -> None:
        code = None
        if row.function == "part_set":  # the code as it was at this moment
            code = sum(
                1 << (r.index or 0)
                for r in self.functions.inputs
                if r.function == "part_bit" and r.bit < len(inputs) and inputs[r.bit]
            )
        self._worker.submit(self._do, row, code, self._clock())

    def _do(self, row: DioInput, code: int | None, asked: float) -> None:
        reason = detail = None
        told = row.function in ("inspect", "capture")  # they have their own events
        try:
            if self._clock() - asked > LATE_S:
                if row.function.startswith("part_"):
                    self.rt.production.part_refused = True
                raise Refused("late")
            self._act(row, code)
        except Refused as exc:
            reason, detail, told = exc.code, str(exc), exc.told
        except Exception as exc:  # e.g. an inspection is running, no part selected
            reason, detail, told = "failed", str(exc).strip("'\"") or type(exc).__name__, False
        if reason is not None:
            self._refused_at = self._clock()
            log.warning("DIO input %d (%s) refused: %s", row.bit, row.function, detail)
        else:
            log.info("DIO input %d: %s", row.bit, row.function)
        if not told:
            self.rt.bus.publish(
                "dio.action",
                bit=row.bit,
                function=row.function,
                ok=reason is None,
                reason=reason,
                detail=detail,
            )

    def _act(self, row: DioInput, code: int | None) -> None:
        prod = self.rt.production
        f = row.function
        if f == "inspect":
            _, accepted, why = self.rt.trigger("io")
            if not accepted:
                raise Refused(why or "failed", told=True)
        elif f in COUNTS:
            ok, ng = COUNTS[f]
            part = self._counted(row)
            if part is not None and ok + ng == 0:
                lot = prod.store.counters(part).lot
                if (lot.ok if ok < 0 else lot.ng) < 1:
                    raise Refused("no_count")  # nothing to move: never only the other half of the correction
            prod.adjust(ok, ng, note=f"DIO: {f}", part=part)
        elif f == "lot_reset":
            prod.reset_lot(note="DIO", part=self._counted(row))
        elif f == "prompt_confirm":
            if not prod.confirm_prompt():
                raise Refused("no_prompt")
        elif f in ("part_select", "part_set", "part_next", "part_prev"):
            self._select(row, code)
        elif f == "capture":
            accepted, why = self.rt.acquisition.trigger("io")
            if not accepted:
                raise Refused(why or "failed")
        elif f == "result_ack":
            self.clear_result()

    def _counted(self, row: DioInput) -> str | None:
        """The part whose counter this input changes (None: no part is selected)."""
        parts = self.rt.production.parts()
        if row.part is not None:
            if row.part not in parts:
                raise Refused("not_inspected", f"{row.part} is not inspected now")
            return row.part
        if len(parts) > 1:
            raise Refused("which_part", "several parts are inspected: give this input its part")
        return parts[0] if parts else None

    def _select(self, row: DioInput, code: int | None) -> None:
        prod = self.rt.production
        prod.wait_idle(LATE_S)  # the verdict is out before the pictures are written: a short wait is normal
        table = {c.code: c.part for c in self.functions.part_codes}
        try:
            if row.function == "part_select":
                part = row.part
            elif row.function == "part_set":
                part = table.get(code or 0)
                if part is None:
                    raise Refused("unknown_code", f"no part has the code {code}")
            else:
                parts = [table[c] for c in sorted(table)]
                step = 1 if row.function == "part_next" else -1
                now = prod.selected
                here = parts.index(now) if now in parts else (-1 if step > 0 else 0)
                part = parts[(here + step) % len(parts)]
            if part != prod.selected or prod.part_refused:
                prod.select_part(part)
        except Exception:
            prod.part_refused = True
            raise

    # -- sensors of a layout ---------------------------------------------------------------------
    def positions_present(self) -> dict[int, bool]:
        """Layout position -> does its sensor see a part. Only positions with a sensor, and none while the
        PLC is not connected (then nothing is known, and every position is inspected)."""
        rows = [r for r in self.functions.inputs if r.function == "position_present"]
        io = self.rt.io
        if not rows or io is None or not io.status.connected:
            return {}
        ins = io.status.inputs
        return {r.position: bool(ins[r.bit]) for r in rows if r.position is not None and r.bit < len(ins)}

    # -- interlock -------------------------------------------------------------------------------
    def interlocked(self) -> bool:
        """An ``inspect_enable`` input is set up and not on (or the PLC is not connected)."""
        bit = self.functions.input_bit("inspect_enable")
        if bit is None:
            return False
        io = self.rt.io
        if io is None or not io.status.connected:
            return True
        ins = io.status.inputs
        return bit >= len(ins) or not ins[bit]

    # -- outputs ---------------------------------------------------------------------------------
    def clear_result(self) -> None:
        with self._lock:
            self._result = {}
            self._positions = {}
            self._taken = set()

    def result(self, status: str | None, positions: dict[int, str] | None = None) -> None:
        """The verdict of a finished inspection; None = it failed (no result). ``positions``: the verdict of
        every part of an inspection layout."""
        now = self._clock()
        if status is None:
            on = ["error"]
        else:
            on = ["done", "ok" if status == "OK" else "ng"]
            if status == "RECHECK":
                on.append("recheck")
        with self._lock:
            self._result = dict.fromkeys(on, now)
            self._positions = {n: s for n, s in (positions or {}).items() if n not in self._taken}

    def _part_code(self) -> int:
        part = self.rt.production.selected
        return next((c.code for c in self.functions.part_codes if c.part == part), 0)

    def _is_ready(self, now: float) -> bool:
        prod = self.rt.production
        if prod.state != "ready" or self.interlocked():
            return False
        if now - self._ready[0] > READY_CHECK_S:  # reads the results DB (日常点検): not on every poll
            self._ready = (now, prod.why_not() is None)
        return self._ready[1]

    def tick(self, io: IoMonitor) -> None:
        """Before every poll's write (monitor thread): held inputs that are due, and all outputs."""
        now = self._clock()
        fn = self.functions
        for row in fn.inputs:
            since = self._held.get(row.bit)
            if since is not None and (now - since) * 1000 >= row.hold_ms:
                del self._held[row.bit]
                self._submit(row, io.status.inputs)
        if not fn.outputs:
            return
        with self._lock:
            result, verdicts = dict(self._result), dict(self._positions)
        present = self.positions_present()
        prod = self.rt.production
        for o in fn.outputs:
            f = o.function
            if f in RESULT_OUTPUTS:
                since = result.get(f)
                on = since is not None and (o.pulse_ms is None or (now - since) * 1000 < o.pulse_ms)
            elif f == "busy":
                on = prod.state == "busy"
            elif f == "ready":
                on = self._is_ready(now)
            elif f == "prompt":
                on = prod.prompt_open is not None
            elif f == "part_bit":
                on = bool(self._part_code() >> (o.index or 0) & 1) and not prod.part_refused
            elif f == "refused":
                at = self._refused_at
                on = at is not None and (now - at) * 1000 < (o.pulse_ms or REFUSED_MS)
            elif f == "heartbeat":
                on = int(now / fn.heartbeat_s) % 2 == 1
            elif f.startswith("position_"):
                on = self._position_on(o, verdicts, present, now)
            else:  # fault
                on = any(s.status.state != "running" for s in list(self.rt.cameras.values()))
            io.set_output(o.bit, on)

    def _position_on(
        self, o: DioOutput, verdicts: dict[int, str], present: dict[int, bool], now: float
    ) -> bool:
        layout, no = self.rt.production.layout, o.position or 0
        if layout is None or no > len(layout.positions) or not layout.positions[no - 1].enabled:
            return False
        verdict = verdicts.get(no)
        if o.function == "position_ok":
            return verdict == "OK"
        not_ok = verdict is not None and verdict != "OK"
        waits = verdict is None and present.get(no) is True
        if o.function == "position_ng":
            return not_ok
        if o.function == "position_wait":
            return waits
        return not_ok or (waits and int(now / BLINK_S) % 2 == 0)

    def close(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)
