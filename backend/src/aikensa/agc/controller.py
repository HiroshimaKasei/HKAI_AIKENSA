"""The AGC cycle: the PLC's words in, tray inspections, the result words out.

One worker thread looks at the newest register snapshot whenever it changes (and every ``idle_s``), like the
legacy camera loop (AIKENSA_AGC ``thread/inspection_thread.py``):

- part number: 1..n selects that part file (``plc_code``); 0 keeps the last one; another number = no part.
  The part is always the PLC's: no screen can choose another (the AGC line has no 日常点検);
- instruction (handled once each time it changes to a value):
  0 = idle: state word 0; on the change to 0 every result word is cleared (serial echoed);
  1 = SET: inspect the tray, write the set words, then state 1;
  2 = TAPE: inspect (or, for an "IV4" lot with ``iv4_bypass``, take the IV4 sensor's words), count the OK / NG
  positions for the lot (``persist_counts``), write the tape words, then state 2;
  3 = re-inspection: exactly the TAPE checks (never the IV4 bypass; counted only with
  ``reinspection.persist_counts``), state 2;
  5 = shut the PC down (only when the station allows it: ``on_shutdown``);
  an instruction waits ``no_part_wait_ms`` for a part (the PLC may write the part number just after it); still
  none, the PLC gets every position NG;
- the PLC always gets an answer (decided 2026-12-21): a failed inspection (no frame, model missing, …)
  writes every position NG with the phase's words and state, is stored as an error run
  (``source: error``) and reported as ``agc.error``. It is not counted for the lot nor sent to MySQL
  (nothing was measured; AGENTS.md rule 6). The instruction counts as handled, so it is not retried.

The state word is always written last, after the words it announces (legacy order), and ``pause_ms`` before
the results as the legacy did for the PLC.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from aikensa.agc.modbus import RegisterBank
from aikensa.agc.parts import AgcPart, AgcParts, Phase
from aikensa.agc.registers import (
    POSITIONS,
    Instruction,
    LotSerial,
    PlcWords,
    RegisterMap,
    decode,
    position_word,
    word_positions,
)
from aikensa.agc.store import AgcStore
from aikensa.agc.tray import TrayResult, inspect_tray, position_strips, tray_marker_images
from aikensa.imageio import encode_jpeg, imwrite
from aikensa.inference.backend import InferenceBackend, ModelHandle

log = logging.getLogger(__name__)

PHASE_OF = {Instruction.SET: "set", Instruction.TAPE: "tape", Instruction.REINSPECT: "reinspection"}
STRIP_JPEG_WIDTH = 1701
MARKER_JPEG_WIDTH = 256  # tray marker crops on the screen


class Publisher(Protocol):
    def publish(self, type_: str, **data: Any) -> None: ...


@dataclass
class AgcHooks:
    """What the controller needs from the station (all replaceable in tests)."""

    grab: Callable[[], np.ndarray]  # a fresh BGR camera frame; raises when there is none
    models: Callable[[AgcPart], dict[str, ModelHandle]]  # the part's models, loaded
    backend: Callable[[], InferenceBackend]
    inspector: Callable[[], str | None] = lambda: None  # 検査員 number on the screen
    on_shutdown: Callable[[], None] | None = None  # instruction 5; None = ignored (logged)
    gpu: Callable[[], Any] | None = None  # context manager: inspection has the GPU
    # DIO outputs: ("busy", True / False), ("result", "OK" / "NG" / None = no part), ("error", True)
    signal: Callable[[str, Any], None] | None = None


@dataclass
class PhaseView:
    """The last result of a phase, for the screen."""

    phase: Phase
    ts: str
    part_id: str
    lot: str | None
    serial: str | None
    result: dict[str, Any]
    source: str
    jpegs: list[bytes] = field(default_factory=list)
    markers: list[bytes] = field(default_factory=list)  # tray marker crops, left / right


class AgcController:
    def __init__(
        self,
        bank: RegisterBank,
        regmap: RegisterMap,
        parts: AgcParts,
        store: AgcStore,
        hooks: AgcHooks,
        bus: Publisher | None = None,
        images_root: Path | None = None,
        station: str = "agc",
        pause_ms: int = 150,
        idle_s: float = 0.5,
        no_part_wait_ms: int = 2000,
        on_part: Callable[[AgcPart | None], None] | None = None,
    ) -> None:
        self.bank = bank
        self.map = regmap
        self.parts = parts
        self.store = store
        self.hooks = hooks
        self.bus = bus
        self.images_root = images_root
        self.station = station
        self.pause_s = pause_ms / 1000
        self.idle_s = idle_s
        self.no_part_wait_s = no_part_wait_ms / 1000
        self._waiting: tuple[int, float] | None = None  # (instruction, since): waiting for a part
        self.on_part = on_part  # a new part is selected (the station loads its models)
        self.lot_serial = LotSerial()
        self.part: AgcPart | None = None
        self.words: PlcWords | None = None
        self.last_handled: int | None = None  # legacy InstructionCode_prev
        self.busy: str | None = None  # phase being inspected
        self.last: dict[str, PhaseView] = {}
        self.statuses: list[str | None] = [
            None
        ] * 5  # per position: absent / set_ok / set_ng / tape_ok / tape_ng
        self._lock = threading.Lock()
        self._wake = threading.Condition()
        self._dirty = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # live view: part, when, strips, markers
        self._live: tuple[str, float, list[bytes], list[bytes]] | None = None
        # (phase, source): an inspection asked on the screen
        self._ui_request: tuple[Phase, str] | None = None
        bank.subscribe(self._on_registers)

    # -- lifecycle ----------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="agc-cycle", daemon=True)
        self._thread.start()
        self.poke()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        self.poke()
        if self._thread:
            self._thread.join(timeout)
        self._thread = None

    def poke(self) -> None:
        with self._wake:
            self._dirty = True
            self._wake.notify_all()

    def _on_registers(self, _snap: dict[int, int], source: str) -> None:
        if source != "aikensa":  # our own answers do not need a look
            self.poke()

    # -- operator -----------------------------------------------------------------------------------
    def request(self, phase: Phase, source: str = "ui") -> None:
        """Inspect now from the screen (legacy 検査 / テープ検査 buttons): results are shown and stored like a
        PLC instruction, but nothing is written to the PLC."""
        with self._lock:
            self._ui_request = (phase, source)
        self.poke()

    # -- the loop -----------------------------------------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.is_set():
            with self._wake:
                if not self._dirty:
                    self._wake.wait(self.idle_s)
                self._dirty = False
            if self._stop.is_set():
                break
            try:
                self.step()
            except Exception:
                log.exception("AGC cycle step failed")

    def step(self) -> None:
        """Look at the registers once and do what they ask (public for tests)."""
        w = decode(self.bank.snapshot(), self.map)
        changed = self.lot_serial.update(w)
        with self._lock:
            self.words = w
        if changed:
            self._publish("agc.lot", lot=self.lot_serial.lot, serial=self.lot_serial.serial)
        try:
            self._select_part(w.part_number)
        except Exception:  # whatever it is, the PLC must not wait: no part = every position NG
            log.exception("the AGC part files could not be read")
            self.part = None

        with self._lock:
            ui, self._ui_request = self._ui_request, None
        if ui is not None and self.part is not None:
            self._run(self.part, ui[0], 0, w, ui[1], write_plc=False)

        code = w.instruction
        if self._waiting is not None and self._waiting[0] != code:
            self._waiting = None
        if code == Instruction.IDLE:
            self._write(self.map.write.state, 0)
            if self.last_handled != Instruction.IDLE:
                self.last_handled = Instruction.IDLE
                self._clear(w)
            return
        if code == self.last_handled:
            return
        if code == Instruction.SHUTDOWN:
            self.last_handled = code
            self._publish("agc.shutdown", allowed=self.hooks.on_shutdown is not None)
            if self.hooks.on_shutdown is not None:
                log.warning("PLC instruction 5: shutting this PC down")
                self.hooks.on_shutdown()
            else:
                log.warning("PLC instruction 5 (shut down) ignored: not allowed on this station")
            return
        phase = next((ph for ins, ph in PHASE_OF.items() if ins == code), None)
        if phase is None:
            return  # unknown instruction: nothing (legacy: nothing)
        if self.part is None:
            now = time.monotonic()
            if self._waiting is None:
                self._waiting = (code, now)  # the PLC may write the part number just after the instruction
                return
            if now - self._waiting[1] < self.no_part_wait_s:
                return  # looked at again by the loop (idle_s)
            self._waiting = None
            self.last_handled = code
            msg = f"no AGC part file has PLC part number {w.part_number}"
            if bad := self.parts.problems():
                msg += " (not used: " + "; ".join(f"{f} {why}" for f, why in bad.items()) + ")"
            self._fail(None, phase, code, w, "plc", True, msg, datetime.now(), time.monotonic())
            return
        self._waiting = None
        self.last_handled = code
        self._run(self.part, phase, code, w, "plc", write_plc=True)

    def _select_part(self, code: int) -> None:
        """The part is always the PLC's (register part_number); nothing on the screens can choose another."""
        new = self.part
        if code != 0:
            new = self.parts.by_code(code)
        elif self.part is not None:  # code 0 keeps the part: its file may have been edited
            new = next((p for p in self.parts.all() if p.id == self.part.id), None)
        if new is not None and self.part is not None and new.id == self.part.id and new != self.part:
            self.part = new  # the part file changed (part editor): the next tray uses it
            log.info("AGC part file %s changed", new.id)
            self._publish("agc.part", part=new.id, code=code, edited=True)
            return
        if (new.id if new else None) != (self.part.id if self.part else None):
            self.part = new
            self.statuses = [None] * len(new.positions) if new else [None] * 5
            log.info("AGC part: %s", new.id if new else None)
            self._publish("agc.part", part=new.id if new else None, code=code)
            if self.on_part is not None:
                try:
                    self.on_part(new)
                except Exception:
                    log.exception("part change hook failed")

    # -- one inspection -----------------------------------------------------------------------------
    def _run(self, part: AgcPart, phase: Phase, code: int, w: PlcWords, source: str, write_plc: bool) -> None:
        wr = self.map.write
        cfg = part.phase(phase)
        lot, serial = self.lot_serial.lot, self.lot_serial.serial
        ts = datetime.now()
        t0 = time.monotonic()
        self.busy = phase
        self._signal("busy", True)
        self._publish("agc.busy", phase=phase, part=part.id, source=source)
        markers: list[bytes] = []
        try:
            tray: TrayResult | None = None
            iv4 = phase == "tape" and cfg.iv4_bypass and w.iv4_lot
            if iv4:
                result: dict[str, Any] = {
                    "iv4": True,
                    "ok_word": w.iv4_ok,
                    "ng_word": w.iv4_ng,
                    "pallet_error": 0,
                }
            else:
                frame = self.hooks.grab()
                gpu = self.hooks.gpu() if self.hooks.gpu else None
                if gpu is not None:
                    with gpu:
                        tray = inspect_tray(
                            frame, part, phase, code, self.hooks.models(part), self.hooks.backend()
                        )
                else:
                    tray = inspect_tray(
                        frame, part, phase, code, self.hooks.models(part), self.hooks.backend()
                    )
                result = tray.to_json()
                markers = [encode_jpeg(m, 85, MARKER_JPEG_WIDTH) for m in tray_marker_images(frame, part)]
            duration = (time.monotonic() - t0) * 1000
        except Exception as exc:
            log.exception("AGC %s inspection of %s failed", phase, part.id)
            self._fail(part, phase, code, w, source, write_plc, f"{type(exc).__name__}: {exc}", ts, t0)
            return

        if write_plc:
            time.sleep(self.pause_s)
            self._write(wr.serial_front, w.serial_front)
            self._write(wr.serial_back, w.serial_back)
            if phase == "set":
                assert tray is not None
                self._write(wr.set_partexist, tray.absent_word)
                self._write(wr.set_ok, tray.ok_word)
                self._write(wr.set_ng, tray.ng_word)
                self._write(wr.pallet_error, tray.pallet_error)
                self._write(wr.state, 1)
            else:
                if tray is not None:
                    self._write(wr.tape_partexist, tray.absent_word)
                    self._write(wr.tape_ok, tray.ok_word)
                    self._write(wr.tape_ng, tray.ng_word)
                else:  # IV4 lot: the sensor's words (legacy: part-exist word left as it was)
                    self._write(wr.tape_ok, w.iv4_ok)
                    self._write(wr.tape_ng, w.iv4_ng)
                if part.tray.error_on_tape:
                    self._write(wr.pallet_error, tray.pallet_error if tray is not None else 0)
                self._write(wr.state, 2)

        # a trial from the screen before the PLC sent a lot and a serial belongs to no tray
        theirs = source == "plc" or self.lot_serial.known
        counted = bool(tray is not None and part.counts(phase) and lot and serial and theirs)
        if counted:
            assert tray is not None and lot is not None and serial is not None
            self.store.put_counts(
                part.result_part, lot, serial, tray.ok_count, tray.ng_count, self.hooks.inspector(), ts
            )
        image_dir, images = (
            self._save_images(part, phase, tray, ts, lot, serial) if tray is not None else (None, {})
        )
        self.store.add_run(
            {
                "ts": ts.isoformat(timespec="milliseconds"),
                "station": self.station,
                "part_id": part.id,
                "partName": part.result_part,
                "phase": phase,
                "instruction": code,
                "trigger": source,
                "lotNumber": lot,
                "serialNumber": serial,
                "inspector": self.hooks.inspector(),
                "ok": tray.ok_count if tray else 0,
                "ng": tray.ng_count if tray else 0,
                "absent": sum(p.state == "absent" for p in tray.positions) if tray else 0,
                "pallet_error": tray.pallet_error if tray else 0,
                "source": "aikensa" if tray else "iv4",
                "duration_ms": round(duration, 1),
                "detail": {**result, "images": images},
                "image_dir": image_dir,
            }
        )
        view = PhaseView(
            phase=phase,
            ts=ts.isoformat(timespec="milliseconds"),
            part_id=part.id,
            lot=lot,
            serial=serial,
            result=result,
            source=source,
            jpegs=[encode_jpeg(a, 85, STRIP_JPEG_WIDTH) for a in tray.annotated] if tray else [],
            markers=markers,
        )
        with self._lock:  # the screen sees the statuses and their pictures together
            if tray is not None:
                kind = "set" if phase == "set" else "tape"
                self.statuses = [
                    "absent" if p.state == "absent" else f"{kind}_{p.state}" for p in tray.positions
                ]
            else:  # an IV4 lot: what the sensor says of each position
                n = len(part.positions)
                pairs = zip(word_positions(w.iv4_ok, n), word_positions(w.iv4_ng, n), strict=True)
                self.statuses = ["tape_ng" if ng else "tape_ok" if ok else None for ok, ng in pairs]
            self.last[phase] = view
        self.busy = None
        if tray is not None:
            verdict = "NG" if tray.ng_count else "OK" if tray.ok_count else None
        else:
            verdict = "NG" if w.iv4_ng else "OK" if w.iv4_ok else None
        self._signal("result", verdict)
        self._signal("busy", False)
        if write_plc:
            time.sleep(self.pause_s)
        self._publish(
            "agc.result",
            phase=phase,
            part=part.id,
            lot=lot,
            serial=serial,
            source=source,
            counted=counted,
            statuses=self.statuses,
            result=result,
            counters=self.counters(),
        )

    def _fail(
        self,
        part: AgcPart | None,
        phase: Phase,
        code: int,
        w: PlcWords,
        source: str,
        write_plc: bool,
        message: str,
        ts: datetime,
        t0: float,
    ) -> None:
        """No result: the PLC still gets one, every position NG (decided 2026-12-21). Stored as an error run,
        never counted for the lot nor sent to MySQL."""
        wr = self.map.write
        n = len(part.positions) if part is not None else POSITIONS
        ng = position_word([True] * n)
        lot, serial = self.lot_serial.lot, self.lot_serial.serial
        self._signal("error", True)
        try:
            if write_plc:
                time.sleep(self.pause_s)
                self._write(wr.serial_front, w.serial_front)
                self._write(wr.serial_back, w.serial_back)
                if phase == "set":
                    self._write(wr.set_partexist, 0)
                    self._write(wr.set_ok, 0)
                    self._write(wr.set_ng, ng)
                    self._write(wr.pallet_error, 0)
                    self._write(wr.state, 1)
                else:
                    self._write(wr.tape_partexist, 0)
                    self._write(wr.tape_ok, 0)
                    self._write(wr.tape_ng, ng)
                    if part is None or part.tray.error_on_tape:
                        self._write(wr.pallet_error, 0)
                    self._write(wr.state, 2)
            result: dict[str, Any] = {
                "phase": phase,
                "error": message,
                "positions": [
                    {"index": i + 1, "state": "ng", "presence": None, "check": None} for i in range(n)
                ],
                "pallet_error": 0,
                "markers": [None, None],
                "words": {"absent": 0, "ok": 0, "ng": ng},
                "ok": 0,
                "ng": n,
            }
            self.store.add_run(
                {
                    "ts": ts.isoformat(timespec="milliseconds"),
                    "station": self.station,
                    "part_id": part.id if part is not None else "",
                    "partName": part.result_part if part is not None else 0,
                    "phase": phase,
                    "instruction": code,
                    "trigger": source,
                    "lotNumber": lot,
                    "serialNumber": serial,
                    "inspector": self.hooks.inspector(),
                    "ok": 0,
                    "ng": n,
                    "absent": 0,
                    "pallet_error": 0,
                    "source": "error",
                    "duration_ms": round((time.monotonic() - t0) * 1000, 1),
                    "detail": {**result, "images": {}},
                    "image_dir": None,
                }
            )
            view = PhaseView(
                phase=phase,
                ts=ts.isoformat(timespec="milliseconds"),
                part_id=part.id if part is not None else "",
                lot=lot,
                serial=serial,
                result=result,
                source=source,
            )
            kind = "set" if phase == "set" else "tape"
            with self._lock:
                self.statuses = [f"{kind}_ng"] * n
                self.last[phase] = view
        finally:
            self.busy = None
            self._signal("result", "NG")
            self._signal("busy", False)
        self._publish(
            "agc.error",
            phase=phase,
            part=part.id if part is not None else None,
            message=message,
            answered="NG" if write_plc else None,
        )
        if write_plc:
            time.sleep(self.pause_s)
        self._publish(
            "agc.result",
            phase=phase,
            part=part.id if part is not None else None,
            lot=lot,
            serial=serial,
            source=source,
            counted=False,
            statuses=self.statuses,
            result=result,
            counters=self.counters(),
        )

    def _clear(self, w: PlcWords) -> None:
        """Instruction back to 0: every result word cleared, the serial echoed (legacy
        ``_emit_zero_registers``)."""
        wr = self.map.write
        self._write(wr.serial_front, w.serial_front)
        self._write(wr.serial_back, w.serial_back)
        for a in (
            wr.set_partexist,
            wr.set_ok,
            wr.set_ng,
            wr.tape_partexist,
            wr.tape_ok,
            wr.tape_ng,
            wr.pallet_error,
            wr.state,
        ):
            self._write(a, 0)
        self.statuses = [None] * len(self.statuses)
        self._publish("agc.idle")

    def _write(self, address: int, value: int) -> None:
        self.bank.write(address, [int(value)], source="aikensa")

    def _signal(self, kind: str, value: Any) -> None:
        if self.hooks.signal is None:
            return
        try:
            self.hooks.signal(kind, value)
        except Exception:
            log.exception("DIO output %s failed", kind)

    def _publish(self, type_: str, **data: Any) -> None:
        if self.bus is not None:
            try:
                self.bus.publish(type_, **data)
            except Exception:
                log.exception("event %s not published", type_)

    # -- images -------------------------------------------------------------------------------------
    def _save_images(
        self, part: AgcPart, phase: Phase, tray: TrayResult, ts: datetime, lot: str | None, serial: str | None
    ) -> tuple[str | None, dict[str, str]]:
        """nama / kekka of every OK / NG position (legacy: absent ones are not saved) under
        ``<images>/<YYYYMMDD>/agc/<part>/<phase>/<OK|NG>/{nama,kekka}/``: the image retention deletes them by
        day. Returns the folder and, per position, the file's path below ``nama`` / ``kekka``
        (``OK/<name>``)."""
        if self.images_root is None:
            return None, {}
        saved: dict[str, str] = {}
        base = self.images_root / ts.strftime("%Y%m%d") / "agc" / part.id / phase
        stamp = ts.strftime("%Y%m%d_%H%M%S_%f")
        safe = "".join(
            c if c.isalnum() or c in "-_" else "-" for c in f"{lot or 'NOLOT'}_{serial or 'NOSERIAL'}"
        )
        for p, raw, ann in zip(tray.positions, tray.raw, tray.annotated, strict=True):
            if p.state == "absent":
                continue
            verdict = p.state.upper()
            name = f"{stamp}_pos{p.index}_{safe}.jpg"
            kekka = ann.copy()
            color = (0, 200, 0) if p.state == "ok" else (0, 0, 220)
            h, w = kekka.shape[:2]
            cv2.putText(
                kekka, verdict, (w // 2, int(h * 0.8)), cv2.FONT_HERSHEY_SIMPLEX, 2.2, color, 5, cv2.LINE_AA
            )
            try:
                imwrite(base / verdict / "nama" / name, raw)
                imwrite(base / verdict / "kekka" / name, kekka)
                saved[str(p.index)] = f"{verdict}/{name}"
            except Exception as exc:
                self._publish("agc.error", phase=phase, part=part.id, message=f"image not saved: {exc}")
        return str(base), saved

    # -- for the screens ----------------------------------------------------------------------------
    def counters(self) -> dict[str, Any] | None:
        part = self.part
        if part is None:
            return None
        all_parts = [p.result_part for p in self.parts.all()]
        c = self.store.counters(part.result_part, self.lot_serial.lot)
        return {
            **c.to_json(),
            "today_total": self.store.today_total(all_parts),
            "per_hour": self.store.parts_per_hour(all_parts),
        }

    def _live_view(self, max_age_s: float = 0.4) -> tuple[list[bytes], list[bytes]]:
        """Strips and tray markers of the selected part, cut from one fresh frame and kept ``max_age_s``: the
        screen's seven requests (5 positions + 2 markers) cut the frame once."""
        part = self.part
        if part is None:
            return [], []
        now = time.monotonic()
        with self._lock:
            cached = self._live
        if cached is not None and cached[0] == part.id and now - cached[1] < max_age_s:
            return cached[2], cached[3]
        frame = self.hooks.grab()
        strips = [encode_jpeg(s, 80, STRIP_JPEG_WIDTH) for s in position_strips(frame, part)]
        markers = [encode_jpeg(m, 85, MARKER_JPEG_WIDTH) for m in tray_marker_images(frame, part)]
        with self._lock:
            self._live = (part.id, now, strips, markers)
        return strips, markers

    def live_strips(self) -> list[bytes]:
        """The positions of the selected part in a fresh frame (the live view of the 検査 page)."""
        return self._live_view()[0]

    def live_markers(self) -> list[bytes]:
        """The tray marker crops (left / right) of the selected part in a fresh frame."""
        return self._live_view()[1]

    def status(self) -> dict[str, Any]:
        w = self.words
        with self._lock:
            last = {
                k: {**v.__dict__, "jpegs": len(v.jpegs), "markers": len(v.markers)}
                for k, v in self.last.items()
            }
        return {
            "part": None
            if self.part is None
            else {
                "id": self.part.id,
                "name": self.part.name.model_dump(),
                "plc_code": self.part.plc_code,
                "positions": len(self.part.positions),
            },
            "lot": self.lot_serial.lot,
            "serial": self.lot_serial.serial,
            "plc": None
            if w is None
            else {
                "part_number": w.part_number,
                "instruction": w.instruction,
                "iv4_lot": w.iv4_lot,
            },
            "busy": self.busy,
            "statuses": self.statuses,
            "last": last,
            "counters": self.counters(),
        }
