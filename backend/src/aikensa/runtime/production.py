"""Production: the inspection cycle behind the operator screen (Phase 2 state machine).

States: ``no_part`` (nothing selected) -> ``ready`` -> ``busy`` (capturing + inspecting) -> ``ready``.

A trigger (PLC button, UI button, API) while ``ready`` starts one cycle on a single worker thread:

1. fresh frames of the part's calibration profile are merged and the part image is cut (this station's crops
and
   merge adjustments applied);
2. the recipe runs (:meth:`Inspector.inspect`; a step error is an NG ``STEP_ERROR``, never a pass);
3. the row goes to the local results DB with the operator entries (and the MySQL outbox, same transaction);
4. the result is published (``inspection.result``) with counters, sounds and a 拘束 / 梱包 prompt when due;
5. the images (nama / kekka) are written.

A trigger while ``busy``, without a part or without a 検査員 (inspector) number is refused with an event
(never queued: the operator presses again).
A capture failure (camera missing, no calibration) produces no row - the part was not inspected - and an
``production.error`` event. PLC outputs are driven only here, only on configured bits (``io.outputs``).
Selected part and operator entries are kept machine-locally (``data/settings/<station>/production.yaml``).
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
import yaml

from aikensa.domain.recipe import Recipe, prompt_every
from aikensa.domain.results import OperatorEntry
from aikensa.domain.sounds import SoundLibrary, due_prompt, load_sound_library
from aikensa.engine.part_image import make_part_image
from aikensa.engine.part_settings import part_image_size
from aikensa.engine.runner import pitch_spec
from aikensa.imageio import encode_jpeg
from aikensa.results.images import image_paths, save_images
from aikensa.results.mysql_legacy import (
    LegacyRecord,
    build_legacy_row,
    legacy_part_name,
    mysql_reason_texts,
    total_length,
)
from aikensa.results.store import Counters, Counts, InspectionRow, ResultStore
from aikensa.runtime.part_timer import PartTimer

if TYPE_CHECKING:
    from aikensa.runtime.station import StationRuntime

log = logging.getLogger(__name__)

State = Literal["no_part", "ready", "busy"]
RESULT_JPEG_WIDTH = 2400  # the operator screen's result image (the full one is on disk)


class ProductionError(RuntimeError):
    pass


def timer_seconds(recipe: Recipe) -> float | None:
    """Seconds of the part's timer on the 検査 page; None = off (a 日常点検 gauge has none)."""
    t = recipe.operator.timer
    return t.seconds if t is not None and t.enabled and recipe.kind == "part" else None


def _jsonable(v: Any) -> Any:
    """Plain JSON types (numpy scalars / arrays from the engine)."""
    return json.loads(json.dumps(v, default=lambda o: o.item() if hasattr(o, "item") else str(o)))


class ProductionController:
    def __init__(self, rt: StationRuntime, store: ResultStore, images_root: Path) -> None:
        self.rt = rt
        self.store = store
        self.images_root = images_root
        self._lock = threading.Lock()
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="inspect")
        self.state: State = "no_part"
        self.part: str | None = None
        self.operator = OperatorEntry()
        self.last: dict[str, Any] | None = None
        self.last_jpeg: bytes | None = None
        self.busy_since: float | None = None
        self.timer = PartTimer()
        self._sounds: SoundLibrary | None = self._load_sounds()
        self._load_state()

    # -- persistence of the operator's choices ---------------------------------------------------
    @property
    def _state_file(self) -> Path:
        return self.rt.paths.settings_dir / self.rt.config.id / "production.yaml"

    def _load_state(self) -> None:
        f = self._state_file
        if not f.is_file():
            return
        try:
            raw = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            self.operator = OperatorEntry(inspector_id=raw.get("inspector_id"), ppms=raw.get("ppms"))
            part = raw.get("part")
            if part:
                self.check_part(part)
                self.part, self.state = part, "ready"
        except Exception as exc:  # a removed part / bad file: start without a part
            log.warning("production state not restored: %s", exc)

    def _save_state(self) -> None:
        f = self._state_file
        f.parent.mkdir(parents=True, exist_ok=True)
        body = {"part": self.part, "inspector_id": self.operator.inspector_id, "ppms": self.operator.ppms}
        tmp = f.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(body, allow_unicode=True), encoding="utf-8")
        tmp.replace(f)

    def _load_sounds(self) -> SoundLibrary | None:
        try:
            return load_sound_library(self.rt.paths.sounds_dir)
        except (FileNotFoundError, ValueError) as exc:
            log.warning("sound library not loaded: %s", exc)
            return None

    # -- operator actions ------------------------------------------------------------------------
    def enabled(self, recipe_id: str) -> bool:
        """Is the part inspected on this station (station file ``parts.enabled``: file ids or recipe ids)?"""
        enabled = self.rt.config.parts.enabled
        return enabled == "all" or recipe_id in enabled or recipe_id.partition("/")[0] in enabled

    def check_part(self, recipe_id: str) -> Recipe:
        if not self.enabled(recipe_id):
            raise ProductionError(f"part {recipe_id} is not enabled on station {self.rt.config.id}")
        self.rt.inspector.compiled(recipe_id)  # raises for an unknown / invalid recipe
        recipe = self.rt.inspector.recipe(recipe_id)
        if recipe.status == "draft":  # a new part being set up: publish it first (品番・レシピ管理)
            raise ProductionError(f"part {recipe_id} is a draft (下書き): publish it on the part page first")
        return recipe

    def _is_draft(self, recipe_id: str) -> bool:
        try:
            return self.rt.inspector.library.recipe(recipe_id).status == "draft"
        except Exception:  # an unknown / broken part fails on its own in the cycle
            return False

    def select_part(self, recipe_id: str | None) -> None:
        with self._lock:
            if self.state == "busy":
                raise ProductionError("an inspection is running")
            recipe = None if recipe_id is None else self.check_part(recipe_id)
            self.timer.restart(None if recipe is None else timer_seconds(recipe))
            self.part = recipe_id
            self.state = "ready" if recipe_id else "no_part"
            self.last, self.last_jpeg = None, None
            self._save_state()
        self._publish_state()
        if recipe_id is not None:
            self.warm_up(recipe_id)

    def set_operator(self, entry: OperatorEntry) -> None:
        with self._lock:
            self.operator = entry
            self._save_state()
        self._publish_state()

    def why_not(self) -> str | None:
        """Why an inspection would be refused now: no_part, busy, draft, no_inspector, daily_check
        (None = ready)."""
        if self.part is None:
            return "no_part"
        if self.state != "ready":
            return self.state
        if self._is_draft(self.part):  # put back to a draft (元に戻す) while selected: no results
            return "draft"
        if not self.operator.inspector_id:  # every result must say who inspected it
            return "no_inspector"
        if self.rt.daily_gate.blocks(self.part):  # 日常点検 first (設定 → 検査画面, off by default)
            return "daily_check"
        return None

    def trigger(self, source: str) -> tuple[bool, str | None]:
        """Start one inspection cycle; returns (accepted, why not)."""
        with self._lock:
            why = self.why_not()
            if why is not None or self.part is None:
                self.rt.bus.publish("production.rejected", source=source, reason=why)
                return False, why
            self.state, self.busy_since = "busy", time.monotonic()
            part, op = self.part, self.operator
        self.rt.gpu.begin()  # at the press, not when the pictures are there; ends in _cycle
        self.timer.inspecting()
        self._outputs(busy=True)
        self._publish_state()
        self._worker.submit(self._cycle, part, op, source)
        return True, None

    def prompt_done(self, result_id: int) -> None:
        """The operator confirmed the 拘束 / 梱包 prompt of this result: the part timer goes on."""
        if self.last is not None and self.last["id"] == result_id and self.timer.prompt_done():
            self._publish_state()

    def wait_idle(self, timeout: float = 30.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.state != "busy":
                return True
            time.sleep(0.01)
        return False

    def when_idle(self, fn: Callable[[], None]) -> bool:
        """Run ``fn`` (short) while no inspection runs and none can start; False = one is running now."""
        with self._lock:
            if self.state == "busy":
                return False
            fn()
            return True

    def counters(self) -> Counters | None:
        return self.store.counters(self.part) if self.part else None

    def reset_lot(self, note: str | None = None) -> Counters:
        """Lot counter back to 0 (the today counter keeps counting). Logged with a COUNTERRESET MySQL row."""
        part = self._need_part()
        now = datetime.now()
        today = self.store.counters(part).today
        rec = LegacyRecord(
            part_name="",
            timestamp=now,
            today=today.as_pair(),
            session=(0, 0),
            operator=self.operator,
            kind="counter_reset",
        )
        self.store.add_counter_event(
            now,
            self.rt.config.id,
            part,
            "reset",
            inspector_id=self.operator.inspector_id,
            note=note,
            outbox=self._legacy_row(part, rec),
        )
        return self._counters_changed(part)

    def adjust(self, ok_delta: int, ng_delta: int, note: str | None = None) -> Counters:
        """Operator correction of the counters (±1 / ±10). Logged as a counter event (and a MANUAL MySQL row
        with the counters after the change), never as an inspection. The lot counter never goes below 0."""
        part = self._need_part()
        before = self.store.counters(part)
        ok_delta = max(ok_delta, -before.lot.ok)
        ng_delta = max(ng_delta, -before.lot.ng)
        if ok_delta == 0 and ng_delta == 0:
            raise ProductionError("nothing to change")
        now = datetime.now()

        def add(c: Counts) -> tuple[int, int]:
            return max(0, c.ok + ok_delta), max(0, c.ng + ng_delta)

        rec = LegacyRecord(
            part_name="",
            timestamp=now,
            today=add(before.today),
            session=add(before.lot),
            operator=self.operator,
            kind="manual",
        )
        self.store.add_counter_event(
            now,
            self.rt.config.id,
            part,
            "adjust",
            ok_delta,
            ng_delta,
            self.operator.inspector_id,
            note,
            outbox=self._legacy_row(part, rec),
        )
        return self._counters_changed(part)

    def _need_part(self) -> str:
        if self.part is None:
            raise ProductionError("no part selected")
        return self.part

    def _counters_changed(self, part: str) -> Counters:
        c = self.store.counters(part)
        self.rt.bus.publish("production.counters", part=part, counters=c.to_json())
        return c

    # -- status ----------------------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        part, timer = None, None
        if self.part:
            try:
                r = self.rt.inspector.recipe(self.part)
                op = r.operator
                self.timer.sync(timer_seconds(r))
                timer = self.timer.snapshot()
                part = {
                    "id": self.part,
                    "part_number": r.part_number,
                    "name": r.name.model_dump(),
                    "bundle_every": prompt_every(op.bundle),
                    "pack_every": prompt_every(op.pack),
                    "result_hold_s": op.result_hold_s
                    if op.result_hold_s is not None
                    else self.rt.display_settings()["result_hold_s"],
                    "profile": r.image.calibration_profile,
                    "side": r.side,
                    "pitch": pitch_spec(self.rt.inspector.compiled(self.part)),
                }
            except Exception as exc:
                part = {
                    "id": self.part,
                    "part_number": "?",
                    "name": {"ja": None, "en": None},
                    "error": str(exc),
                }
        c = self.counters()
        return {
            "state": self.state,
            "part": part,
            "operator": self.operator.model_dump(),
            "counters": c.to_json() if c else None,
            "last": self.last,
            "timer": timer,
            "mysql": self.rt.mysql_status(),
        }

    def _publish_state(self) -> None:
        self.rt.bus.publish("production.state", state=self.state, part=self.part)

    # -- warm-up ---------------------------------------------------------------------------------
    def warm_up(self, part: str) -> None:
        """Load the part's models and run them once in the background (part selected / station start), so
        the operator's first press is not slowed down by CUDA start-up and model loading (~30 s on a cold
        GPU). Runs on the inspection worker: a press during the warm-up simply waits for it."""
        self._worker.submit(self._warm, part)

    def _warm(self, part: str) -> None:
        t0 = time.monotonic()
        try:
            recipe = self.rt.inspector.recipe(part)
            with contextlib.suppress(Exception):  # merge maps; no camera frame / calibration yet is fine
                self.rt.calibration.merge(recipe.image.calibration_profile, 1.0, fresh=False, part=part)
            w, h = part_image_size(recipe) or (640, 480)
            with self.rt.gpu.inspection():
                self.rt.inspector.inspect(part, np.zeros((h, w, 3), np.uint8), with_image=False)
            ms = round((time.monotonic() - t0) * 1000)
            log.info("warm-up of %s done in %d ms", part, ms)
            self.rt.bus.publish("production.warmed", part=part, ms=ms)
        except Exception as exc:  # the real inspection reports any problem; never block on the warm-up
            log.warning("warm-up of %s failed: %s", part, exc)
        self.rt.gpu.part_loaded(part)

    # -- the cycle -------------------------------------------------------------------------------
    def _cycle(self, part: str, op: OperatorEntry, source: str) -> None:
        try:
            self._inspect(part, op, source)
        except Exception as exc:
            log.exception("inspection of %s failed", part)
            self.rt.bus.publish("production.error", part=part, message=f"{type(exc).__name__}: {exc}")
        finally:
            with self._lock:
                if self.state == "busy":
                    self.state = "ready" if self.part else "no_part"
                self.busy_since = None
            self.rt.gpu.end()
            self.timer.inspected()
            self._outputs(busy=False)
            self._publish_state()

    def _capture(self, recipe: Recipe, part: str) -> np.ndarray:
        canvas, missing = self.rt.calibration.merge(
            recipe.image.calibration_profile, 1.0, fresh=True, part=part
        )
        if missing:
            raise ProductionError(f"no frame from {', '.join(missing)}")
        return make_part_image(canvas, recipe.image)

    def _inspect(self, part: str, op: OperatorEntry, source: str) -> None:
        insp = self.rt.inspector
        recipe = insp.recipe(part)
        if recipe.kind == "daily_check":  # 日常点検: no lot, so no PPMS (its page does not ask for one)
            op = OperatorEntry(inspector_id=op.inspector_id, ppms=None)
        ts = datetime.now()
        image = self._capture(recipe, part)
        res, kekka = insp.inspect(part, image)
        m = _jsonable(res.measurements)
        paths = image_paths(ts, part, res.status)
        before = self.store.counters(part)
        prev = self.store.last_inspection_ts()  # deltaTime: seconds since the previous inspection here
        delta_s = round((ts - prev).total_seconds(), 3) if prev is not None and ts > prev else None
        is_ok, is_ng = res.status == "OK", res.status == "NG"  # RECHECK is neither: counted on its own
        after_lot = (before.lot.ok + is_ok, before.lot.ng + is_ng)
        after_today = (before.today.ok + is_ok, before.today.ng + is_ng)
        record = LegacyRecord(
            part_name="",
            timestamp=ts,
            today=after_today,
            session=after_lot,
            operator=op,
            status=res.status,
            reason=res.reason,
            pitches_mm=[None if v is None else float(v) for v in (m.get("values") or [])],
            pitch_ok=[bool(v) for v in (m.get("results") or [])],
            pitch_deltas_mm=_deltas(m),
            total_length_mm=total_length(m),
            delta_time_s=delta_s,
        )
        row = InspectionRow(
            ts=ts,
            station=self.rt.config.id,
            recipe_id=part,
            part_number=res.part_number,
            status=res.status,
            reason=res.reason,
            inspector_id=op.inspector_id,
            ppms=op.ppms,
            input_status=op.input_status,
            trigger=source,
            duration_ms=res.duration_ms,
            measurements=m,
            models=res.models,
            trace=_jsonable([t.to_json() for t in res.trace]),
            image_raw=paths.raw,
            image_result=paths.result if kekka is not None else None,
            decided_by=res.decided_by,
        )
        rid = self.store.add_inspection(row, self._legacy_row(part, record))
        counters = self.store.counters(part)

        prompt = due_prompt(recipe.operator, counters.lot.ok) if is_ok else None
        prompt_info = None
        sounds = self._sounds.effective(recipe.operator) if self._sounds else {}
        if prompt is not None:
            cfg = getattr(recipe.operator, prompt)
            prompt_info = {
                "kind": prompt,
                "every": cfg.every,
                "text": cfg.text.model_dump() if cfg.text else None,
                "sound": sounds.get(prompt),
            }
        self.last_jpeg = encode_jpeg(kekka if kekka is not None else image, 88, RESULT_JPEG_WIDTH)
        self.last = {
            "id": rid,
            "ts": ts.isoformat(timespec="milliseconds"),
            "recipe_id": part,
            "part_number": res.part_number,
            "status": res.status,
            "reason": res.reason,
            "message": res.message,
            "measurements": m,
            "duration_ms": round(res.duration_ms, 1),
            "counters": counters.to_json(),
            "prompt": prompt_info,
            "sound": sounds.get("ok" if is_ok else "ng"),
            "input_status": op.input_status,
        }
        self.timer.restart(timer_seconds(recipe), prompt)  # the next part begins (after its prompt)
        self._outputs(result=res.status)
        self.rt.bus.publish("inspection.result", **self.last)
        if prompt_info is not None and getattr(recipe.operator, prompt or "").reset_count:
            self.reset_lot(note=f"automatic after the {prompt} prompt")
        failed = save_images(self.images_root, paths, image, kekka)
        if failed:
            self.rt.bus.publish(
                "production.error", part=part, message=f"image not saved: {', '.join(failed)}"
            )

    # -- helpers ---------------------------------------------------------------------------------
    def _legacy_row(self, part: str, record: LegacyRecord) -> dict[str, Any] | None:
        """The central MySQL row (or None when this station does not mirror to MySQL)."""
        mysql = self.rt.config.mysql
        if not mysql.enabled:
            return None
        recipe = self.rt.inspector.recipe(part)
        name = mysql.part_name_override or legacy_part_name(recipe)  # test stations: never a real part
        record = record.model_copy(update={"part_name": name})
        return dict(build_legacy_row(record, mysql_reason_texts(self.rt.inspector.library.reasons)))

    def _outputs(self, busy: bool | None = None, result: str | None = None) -> None:
        """PLC outputs on configured bits only (all unset by default: legacy never drove outputs)."""
        io, bits = self.rt.io, self.rt.config.io.outputs
        if io is None:
            return
        if busy is not None and bits.busy is not None:
            io.set_output(bits.busy, busy)
        if busy and result is None:  # a new cycle clears the previous verdict
            for b in (bits.ok, bits.ng):
                if b is not None:
                    io.set_output(b, False)
        if result is not None:
            if bits.ok is not None:
                io.set_output(bits.ok, result == "OK")
            if bits.ng is not None:
                io.set_output(bits.ng, result != "OK")

    def close(self) -> None:
        self._worker.shutdown(wait=True, cancel_futures=True)


def _deltas(m: dict[str, Any]) -> list[float | None] | None:
    """Measured - nominal per value (0.1 mm; None where nothing was measured); None when the table does not
    match the nominal values (a part that was not measured: never the legacy [0] * n filler)."""
    values, spec = m.get("values") or [], m.get("spec") or []
    if not values or len(values) != len(spec):
        return None
    return [None if v is None else round(float(v) - float(s), 1) for v, s in zip(values, spec, strict=True)]
