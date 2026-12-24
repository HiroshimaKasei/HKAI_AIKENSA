"""Production: the inspection cycle behind the operator screen (Phase 2 state machine).

States: ``no_part`` (nothing selected) -> ``ready`` -> ``busy`` (capturing + inspecting) -> ``ready``.

A trigger (PLC button, UI button, API) while ``ready`` starts one cycle on a single worker thread:

1. fresh frames of the part's calibration profile are merged and the part image is cut (this station's crops
   and merge adjustments applied);
2. the recipe runs (:meth:`Inspector.inspect`; a step error is an NG ``STEP_ERROR``, never a pass);
3. the row goes to the local results DB with the operator entries (and the MySQL outbox, same transaction);
4. the result is published (``inspection.result``) with counters, sounds and a 拘束 / 梱包 prompt when due;
5. the images (nama / kekka) are written.

With an inspection layout selected (検査レイアウト, domain/layout.py) one press inspects every position: one
frame per camera for all of them, one row, count and picture pair per part found, one overall verdict (see
:meth:`ProductionController._inspect_layout`). If one position fails, nothing of that press is stored.

A trigger while ``busy``, without a part or without a 検査員 (inspector) number is refused with an event
(never queued: the operator presses again).
A capture failure (camera missing, no calibration) produces no row - the part was not inspected - and an
``production.error`` event. What the PLC outputs tell is worked out from here by ``runtime/dio.py``.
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

from aikensa.calibration.service import CropProblem
from aikensa.domain.layout import InspectionLayout, LayoutPosition, layout_id
from aikensa.domain.recipe import Recipe, prompt_every
from aikensa.domain.results import OperatorEntry
from aikensa.domain.sounds import SoundLibrary, due_prompt, load_sound_library
from aikensa.engine.part_image import make_part_image
from aikensa.engine.part_settings import part_image_size
from aikensa.engine.runner import InspectionResult, pitch_spec
from aikensa.imageio import encode_jpeg
from aikensa.results.images import ImagePaths, image_paths, save_images
from aikensa.results.mysql_legacy import (
    LegacyRecord,
    build_legacy_row,
    legacy_part_name,
    mysql_reason_texts,
    total_length,
)
from aikensa.results.store import Counters, Counts, InspectionRow, ResultStore
from aikensa.runtime.layouts import place
from aikensa.runtime.part_timer import PartTimer
from aikensa.vision.merge import CanvasMerger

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


def layout_timer(layout: InspectionLayout) -> float | None:
    return layout.timer.seconds if layout.timer is not None and layout.timer.enabled else None


def overall(states: list[str]) -> str:
    """The verdict of one press from its positions: NG before RECHECK before OK; EMPTY = no part anywhere."""
    return next((s for s in ("NG", "RECHECK", "OK") if s in states), "EMPTY")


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
        self.part: str | None = None  # with a layout: its first part
        self.layout: InspectionLayout | None = None
        self.operator = OperatorEntry()
        self.ppms_by_part: dict[str, str] = {}  # layout with several parts: each has its own lot
        self.last: dict[str, Any] | None = None  # with a layout: the result that decided the press
        self.last_jpeg: bytes | None = None
        self.last_layout: dict[str, Any] | None = None  # every position of the last press
        self.position_jpegs: dict[int, bytes] = {}
        self.busy_since: float | None = None
        self.prompts: list[dict[str, Any]] = []  # 拘束 / 梱包 prompts not confirmed yet, the first is shown
        self.part_refused = False  # the PLC asked for a part that could not be selected: no inspection
        self.timer = PartTimer()
        self._sounds: SoundLibrary | None = self._load_sounds()
        self._load_state()

    # -- what is selected ------------------------------------------------------------------------
    @property
    def selected(self) -> str | None:
        """The selection: a recipe id, or ``layout:<id>``."""
        return self.layout.key if self.layout is not None else self.part

    def parts(self) -> list[str]:
        """Every part that one press inspects."""
        if self.layout is not None:
            return self.layout.parts()
        return [self.part] if self.part else []

    @property
    def prompt_open(self) -> int | None:
        """The result whose 拘束 / 梱包 prompt waits for 確認."""
        return self.prompts[0]["result_id"] if self.prompts else None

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
            self.ppms_by_part = {str(k): str(v) for k, v in (raw.get("ppms_by_part") or {}).items()}
            part = raw.get("part")
            if part:
                self.layout, self.part, _ = self._check_selection(part)
                self.state = "ready"
        except Exception as exc:  # a removed part / bad file: start without a part
            log.warning("production state not restored: %s", exc)

    def _save_state(self) -> None:
        f = self._state_file
        f.parent.mkdir(parents=True, exist_ok=True)
        body = {
            "part": self.selected,
            "inspector_id": self.operator.inspector_id,
            "ppms": self.operator.ppms,
        }
        if self.ppms_by_part:
            body["ppms_by_part"] = self.ppms_by_part
        tmp = f.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(body, allow_unicode=True), encoding="utf-8")
        tmp.replace(f)

    def part_renamed(self, old: str, new: str) -> None:
        """A part of the layout got another recipe id: its lot number stays."""
        with self._lock:
            if old in self.ppms_by_part:
                self.ppms_by_part[new] = self.ppms_by_part.pop(old)
                self._save_state()

    def _load_sounds(self) -> SoundLibrary | None:
        try:
            return load_sound_library(self.rt.paths.sounds_dir)
        except (FileNotFoundError, ValueError) as exc:
            log.warning("sound library not loaded: %s", exc)
            return None

    # -- operator actions ------------------------------------------------------------------------
    def enabled(self, recipe_id: str) -> bool:
        return self.rt.part_enabled(recipe_id)

    def check_part(self, recipe_id: str) -> Recipe:
        if not self.enabled(recipe_id):
            raise ProductionError(f"part {recipe_id} is not enabled on station {self.rt.config.id}")
        self.rt.inspector.compiled(recipe_id)  # raises for an unknown / invalid recipe
        recipe = self.rt.inspector.recipe(recipe_id)
        if recipe.status == "draft":  # a new part being set up: publish it first (品番・レシピ管理)
            raise ProductionError(f"part {recipe_id} is a draft (下書き): publish it on the part page first")
        return recipe

    def _check_selection(self, selection: str) -> tuple[InspectionLayout | None, str, float | None]:
        """(layout, part, timer seconds) of a selection; raises when it cannot be inspected."""
        lid = layout_id(selection)
        if lid is None:
            return None, selection, timer_seconds(self.check_part(selection))
        layout = self.rt.layouts.get(lid)
        bad = [p for p in self.rt.layouts.problems(layout) if p.level == "error"]
        if bad:
            what = ", ".join(f"P{p.no}: {p.code}" + (f" ({p.detail})" if p.detail else "") for p in bad)
            raise ProductionError(f"layout {layout.name.ja} cannot be used: {what}")
        return layout, layout.parts()[0], layout_timer(layout)

    def layout_saved(self, layout: InspectionLayout) -> None:
        """The layout in use was changed in the 検査ビルダー: the next press uses the new one."""
        with self._lock:
            if self.layout is None or self.layout.id != layout.id:
                return
            if self.state == "busy":
                raise ProductionError("an inspection is running")
            self.layout, self.part = layout, layout.parts()[0]
            self._forget_results()
            self.timer.restart(layout_timer(layout))
        self._publish_state()
        for part in layout.parts():
            self.warm_up(part)

    def _forget_results(self) -> None:
        self.last, self.last_jpeg, self.last_layout, self.position_jpegs = None, None, None, {}
        self.prompts = []
        self.rt.dio.clear_result()  # the PLC must not read the other part's verdict

    def _is_draft(self, recipe_id: str) -> bool:
        try:
            return self.rt.inspector.library.recipe(recipe_id).status == "draft"
        except Exception:  # an unknown / broken part fails on its own in the cycle
            return False

    def select_part(self, recipe_id: str | None) -> None:
        with self._lock:
            if self.state == "busy":
                raise ProductionError("an inspection is running")
            layout, part, seconds = (
                (None, None, None) if recipe_id is None else self._check_selection(recipe_id)
            )
            self.timer.restart(seconds)
            self.layout, self.part = layout, part
            self.state = "ready" if part else "no_part"
            self._forget_results()
            self.part_refused = False
            self._save_state()
        self._publish_state()
        for p in self.parts():
            self.warm_up(p)

    def set_operator(self, entry: OperatorEntry) -> None:
        with self._lock:
            self.operator = entry
            self._save_state()
        self._publish_state()

    def set_part_ppms(self, part: str, ppms: str | None) -> None:
        """PPMS of one part of the layout in use (each part number is a lot of its own)."""
        if part not in self.parts():
            raise ProductionError(f"{part} is not inspected now")
        value = OperatorEntry(inspector_id=None, ppms=ppms).ppms
        with self._lock:
            self.ppms_by_part = {k: v for k, v in self.ppms_by_part.items() if k != part}
            if value is not None:
                self.ppms_by_part[part] = value
            self._save_state()
        self._publish_state()

    def _operator_of(
        self, part: str, op: OperatorEntry, ppms_by_part: dict[str, str], n: int
    ) -> OperatorEntry:
        """The entries stored with a result of ``part``: with several parts in the layout the PPMS of this
        one, never another part's lot number."""
        if n < 2:
            return op
        return OperatorEntry(inspector_id=op.inspector_id, ppms=ppms_by_part.get(part))

    def camera_problem(self, part: str) -> CropProblem | None:
        """Why the cameras do not see the part's whole crop. Without any calibration the merge refuses."""
        try:
            p = self.rt.crop_problem(part)
        except Exception:  # an unknown / broken part fails on its own in the cycle
            return None
        return None if p is None or p.code == "no_calibration" else p

    def why_not(self) -> str | None:
        """Why an inspection would be refused now: no_part, busy, part_refused, interlock, draft, cameras,
        layout_invalid, no_inspector, daily_check (None = ready)."""
        if self.part is None:
            return "no_part"
        if self.state != "ready":
            return self.state
        if self.part_refused:  # the PLC wants another part than the one on the screen
            return "part_refused"
        if self.rt.dio.interlocked():  # the PLC's 検査許可 is off
            return "interlock"
        if self.layout is not None:
            if not self.rt.layouts.usable(self.layout):  # a part of it was deleted or changed meanwhile
                return "layout_invalid"
        elif self._is_draft(self.part):  # put back to a draft (元に戻す) while selected: no results
            return "draft"
        elif self.camera_problem(self.part) is not None:  # a camera it needs is missing: never judged half
            return "cameras"
        if not self.operator.inspector_id:  # every result must say who inspected it
            return "no_inspector"
        if any(
            self.rt.daily_gate.blocks(p) for p in self.parts()
        ):  # 日常点検 first (設定 → 検査画面, off by default)
            return "daily_check"
        return None

    def trigger(self, source: str) -> tuple[bool, str | None]:
        """Start one inspection cycle; returns (accepted, why not)."""
        with self._lock:
            why = self.why_not()
            if why is not None or self.part is None:
                self.rt.bus.publish("production.rejected", source=source, reason=why)
                return False, why
            self.rt.dio.clear_result()  # a new cycle clears the previous verdict
            self.prompts = []
            self.state, self.busy_since = "busy", time.monotonic()
            part, op, layout = self.part, self.operator, self.layout
        self.rt.gpu.begin()  # at the press, not when the pictures are there; ends in _cycle
        self.timer.inspecting()
        self._publish_state()
        self._worker.submit(self._cycle, part, op, source, layout)
        return True, None

    def prompt_done(self, result_id: int) -> None:
        """The 拘束 / 梱包 prompt of this result is confirmed (screen, PLC or agent): the part timer goes on
        and every screen closes the window. A layout can have several: the next one opens."""
        with self._lock:
            if self.prompt_open != result_id:
                return
            self.prompts = self.prompts[1:]
            more = bool(self.prompts)
        if not more and self.timer.prompt_done():
            self._publish_state()
        self.rt.bus.publish("production.prompt_done", result_id=result_id)

    def confirm_prompt(self) -> bool:
        """Confirm the prompt that is open (PLC input); False = none is."""
        rid = self.prompt_open
        if rid is None:
            return False
        self.prompt_done(rid)
        return True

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
        """Of the part being inspected; None without one, and with a layout of several parts (each has its
        own: ``status()["layout"]["parts"]``)."""
        parts = self.parts()
        return self.store.counters(parts[0]) if len(parts) == 1 else None

    def reset_lot(self, note: str | None = None, part: str | None = None) -> Counters:
        """Lot counter back to 0 (the today counter keeps counting). Logged with a COUNTERRESET MySQL row.
        ``part``: which one, when the layout inspects several."""
        part = self._need_part(part)
        now = datetime.now()
        today = self.store.counters(part).today
        rec = LegacyRecord(
            part_name="",
            timestamp=now,
            today=today.as_pair(),
            session=(0, 0),
            operator=self._operator_of(part, self.operator, self.ppms_by_part, len(self.parts())),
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

    def adjust(
        self, ok_delta: int, ng_delta: int, note: str | None = None, part: str | None = None
    ) -> Counters:
        """Operator correction of the counters (±1 / ±10). Logged as a counter event (and a MANUAL MySQL row
        with the counters after the change), never as an inspection. The lot counter never goes below 0.
        ``part``: which one, when the layout inspects several."""
        part = self._need_part(part)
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
            operator=self._operator_of(part, self.operator, self.ppms_by_part, len(self.parts())),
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

    def _need_part(self, part: str | None = None) -> str:
        parts = self.parts()
        if not parts:
            raise ProductionError("no part selected")
        if part is None:
            if len(parts) > 1:  # never count on a part nobody named
                raise ProductionError("the layout inspects several parts: say which one")
            return parts[0]
        if part not in parts:
            raise ProductionError(f"{part} is not inspected now")
        return part

    def _counters_changed(self, part: str) -> Counters:
        c = self.store.counters(part)
        self.rt.bus.publish("production.counters", part=part, counters=c.to_json())
        return c

    # -- status ----------------------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        main, layout = self.part, self.layout
        part = self._part_status(main) if main else None
        seconds: float | None = None
        if layout is not None:
            seconds = layout_timer(layout)
        elif main and part and not part.get("error"):
            seconds = timer_seconds(self.rt.inspector.recipe(main))
        timer = None
        if main and part and not (layout is None and part.get("error")):
            self.timer.sync(seconds)
            timer = self.timer.snapshot()
        c = self.counters()
        return {
            "state": self.state,
            "selected": self.selected,
            "part": part,
            "layout": self._layout_status(layout) if layout is not None else None,
            "operator": self.operator.model_dump(),
            "counters": c.to_json() if c else None,
            "last": self.last,
            "timer": timer,
            "prompt_open": self.prompt_open,
            "prompt": self.prompts[0] if self.prompts else None,
            "mysql": self.rt.mysql_status(),
        }

    def _part_status(self, part: str) -> dict[str, Any]:
        try:
            r = self.rt.inspector.recipe(part)
            op = r.operator
            return {
                "id": part,
                "part_number": r.part_number,
                "name": r.name.model_dump(),
                "bundle_every": prompt_every(op.bundle),
                "pack_every": prompt_every(op.pack),
                "result_hold_s": op.result_hold_s
                if op.result_hold_s is not None
                else self.rt.display_settings()["result_hold_s"],
                "profile": r.image.calibration_profile,
                "side": r.side,
                "pitch": pitch_spec(self.rt.inspector.compiled(part)),
                "size": part_image_size(r),
            }
        except Exception as exc:
            return {"id": part, "part_number": "?", "name": {"ja": None, "en": None}, "error": str(exc)}

    def _layout_status(self, layout: InspectionLayout) -> dict[str, Any]:
        """The layout in use for the 検査 screen: positions, the parts with their counters, the last press."""
        seen = self.rt.dio.positions_present()
        hold = layout.result_hold_s
        parts = layout.parts()
        return {
            "id": layout.id,
            "name": layout.name.model_dump(),
            "columns": layout.screen_columns,
            "result_hold_s": self.rt.display_settings()["result_hold_s"] if hold is None else hold,
            "positions": [
                {**p.model_dump(), "no": n, "present": seen.get(n)} for n, p in enumerate(layout.positions, 1)
            ],
            "parts": [
                {
                    **self._part_status(p),
                    "counters": self.store.counters(p).to_json(),
                    "ppms": self.ppms_by_part.get(p) if len(parts) > 1 else self.operator.ppms,
                }
                for p in parts
            ],
            "last": self.last_layout,
        }

    def _publish_state(self) -> None:
        self.rt.bus.publish("production.state", state=self.state, part=self.part, selected=self.selected)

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
            layout = self.layout  # the positions decide from which camera sets the part is cut
            sets = {p.camera_set for _, p in layout.numbered() if p.part == part} if layout else set()
            for name in sets or {recipe.image.calibration_profile}:
                with contextlib.suppress(Exception):  # merge maps; no camera frame / calibration yet is fine
                    self.rt.calibration.merge(name, 1.0, fresh=False, part=part)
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
    def _cycle(
        self, part: str, op: OperatorEntry, source: str, layout: InspectionLayout | None = None
    ) -> None:
        try:
            with self.rt.part_files:  # waits while part files change (class names at the start, an import)
                if layout is None:
                    self._inspect(part, op, source)
                else:
                    self._inspect_layout(layout, op, source)
        except Exception as exc:
            log.exception("inspection of %s failed", part)
            self.rt.dio.result(None)  # the PLC must not wait for a result that never comes
            self.rt.bus.publish("production.error", part=part, message=f"{type(exc).__name__}: {exc}")
        finally:
            with self._lock:
                if self.state == "busy":
                    self.state = "ready" if self.part else "no_part"
                self.busy_since = None
            self.rt.gpu.end()
            self.timer.inspected()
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
        out, paths = self._record(recipe, part, op, source, ts, self._since_last(ts), res, kekka is not None)
        prompt = out["prompt"]
        self.last_jpeg = encode_jpeg(kekka if kekka is not None else image, 88, RESULT_JPEG_WIDTH)
        self.last = out
        # the next part begins (after its prompt)
        self.timer.restart(timer_seconds(recipe), prompt["kind"] if prompt else None)
        self.prompts = [_prompt_entry(out)] if prompt else []
        self.rt.dio.result(res.status)
        self.rt.bus.publish("inspection.result", **self.last)
        self._reset_after(recipe, part, prompt)
        self._save(part, [(paths, image, kekka)])

    def _since_last(self, ts: datetime) -> float | None:
        """deltaTime: seconds since the previous inspection here."""
        prev = self.store.last_inspection_ts()
        return round((ts - prev).total_seconds(), 3) if prev is not None and ts > prev else None

    def _record(
        self,
        recipe: Recipe,
        part: str,
        op: OperatorEntry,
        source: str,
        ts: datetime,
        delta_s: float | None,
        res: InspectionResult,
        has_result_image: bool,
        place: tuple[str, int, str] | None = None,
    ) -> tuple[dict[str, Any], ImagePaths]:
        """Store one inspected part (row + MySQL outbox); returns what the screens get and where its images
        go. ``place`` = (layout id, position, press) of a part inspected in a layout."""
        m = _jsonable(res.measurements)
        paths = image_paths(ts, part, res.status, place[1] if place else None)
        before = self.store.counters(part)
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
            image_result=paths.result if has_result_image else None,
            decided_by=res.decided_by,
            layout=place[0] if place else None,
            position=place[1] if place else None,
            press=place[2] if place else None,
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
        out = {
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
        return out, paths

    def _reset_after(self, recipe: Recipe, part: str, prompt: dict[str, Any] | None) -> None:
        if prompt is not None and getattr(recipe.operator, prompt["kind"]).reset_count:
            self.reset_lot(note=f"automatic after the {prompt['kind']} prompt", part=part)

    def _save(self, part: str, images: list[tuple[ImagePaths, np.ndarray, np.ndarray | None]]) -> None:
        failed = [f for paths, raw, kekka in images for f in save_images(self.images_root, paths, raw, kekka)]
        if failed:
            self.rt.bus.publish(
                "production.error", part=part, message=f"image not saved: {', '.join(failed)}"
            )

    # -- several parts with one press --------------------------------------------------------------
    def capture_layout(
        self,
        positions: list[tuple[int, LayoutPosition]],
        recipes: dict[str, Recipe],
        samples: dict[str, str] | None = None,
    ) -> dict[int, np.ndarray]:
        """The part image of every position, all from the same moment: one new frame per camera.
        ``samples``: camera set -> saved merged canvas to use instead of its cameras (a test)."""
        cal = self.rt.calibration
        samples = samples or {}
        mergers = {
            no: cal.merger(p.camera_set, 1.0, p.part) for no, p in positions if p.camera_set not in samples
        }
        frames = self.rt.frames(dict.fromkeys(cam for m in mergers.values() for cam in m.camera_ids))
        canvases: dict[CanvasMerger, np.ndarray] = {}  # one per set and camera offsets (手動補正 品番毎)
        out: dict[int, np.ndarray] = {}
        for no, p in positions:
            merger = mergers.get(no)
            if merger is None:
                canvas = cal.merged_sample(p.camera_set, samples[p.camera_set])
                out[no] = make_part_image(canvas, place(recipes[p.part].image, p))
                continue
            if merger not in canvases:
                canvases[merger], missing = cal.merge(p.camera_set, 1.0, part=p.part, frames=frames)
                if missing:
                    raise ProductionError(f"no frame from {', '.join(missing)}")
            out[no] = make_part_image(canvases[merger], place(recipes[p.part].image, p))
        return out

    def _inspect_layout(self, layout: InspectionLayout, op: OperatorEntry, source: str) -> None:
        """One press for every position. A position whose sensor (PLC input ``position_present``) sees no
        part is left out. Nothing at all found where the layout allows an empty place (and no sensor says
        there is a part): not counted, no row. Every position is inspected before anything is stored, so
        a failed capture or inspection leaves no half press behind."""
        t0 = time.monotonic()
        ts = datetime.now()
        insp = self.rt.inspector
        ppms = dict(self.ppms_by_part)
        seen = self.rt.dio.positions_present()
        todo = [(no, p) for no, p in layout.numbered() if seen.get(no) is not False]
        recipes = {p.part: insp.recipe(p.part) for _, p in todo}
        images = self.capture_layout(todo, recipes) if todo else {}
        t_images = time.monotonic()
        found: dict[int, tuple[InspectionResult, np.ndarray | None]] = {}
        jpegs: dict[int, bytes] = {}
        for no, p in todo:
            res, kekka = found[no] = insp.inspect(p.part, images[no])
            jpegs[no] = encode_jpeg(kekka if kekka is not None else images[no], 88, RESULT_JPEG_WIDTH)
        t_judged = time.monotonic()

        delta_s, press = self._since_last(ts), f"{ts:%Y%m%d%H%M%S%f}"
        parts = layout.parts()
        rows: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        prompts: list[dict[str, Any]] = []
        files: list[tuple[ImagePaths, np.ndarray, np.ndarray | None]] = []
        for no, p in enumerate(layout.positions, 1):
            row: dict[str, Any] = {"no": no, "part": p.part, "state": "OFF", "by": None, "result": None}
            rows.append(row)
            if not p.enabled:
                continue
            if no not in found:
                row.update(state="EMPTY", by="sensor")
                continue
            res, kekka = found[no]
            if res.nothing_found and p.empty == "skip" and seen.get(no) is not True:
                row.update(state="EMPTY", by="vision")
                continue
            recipe = recipes[p.part]
            who = self._operator_of(p.part, op, ppms, len(parts))
            out, paths = self._record(
                recipe, p.part, who, source, ts, delta_s, res, kekka is not None, (layout.id, no, press)
            )
            row.update(state=res.status, result=out)
            results.append(out)
            files.append((paths, images[no], kekka))
            if out["prompt"]:
                prompts.append(_prompt_entry(out, no))
                self._reset_after(recipe, p.part, out["prompt"])  # the next position is in the new lot

        status = overall([r["state"] for r in rows])
        decided = next((r for r in results if r["status"] == status), None)
        self.last = decided
        self.position_jpegs = jpegs
        self.last_jpeg = next((jpegs[r["no"]] for r in rows if decided and r["result"] is decided), None)
        self.last_layout = {
            "press": press,
            "ts": ts.isoformat(timespec="milliseconds"),
            "status": status,
            "duration_ms": round((time.monotonic() - t0) * 1000, 1),
            "positions": rows,
        }
        self.prompts = prompts
        if decided is not None:
            self.timer.restart(layout_timer(layout), prompts[0]["prompt"]["kind"] if prompts else None)
        self.rt.dio.result(
            None if status == "EMPTY" else status,  # no part anywhere: no result, never an OK
            {r["no"]: r["state"] for r in rows if r["result"] is not None},
        )
        log.info(
            "layout %s: %s, %d position(s): pictures %d ms, inspection %d ms, stored %d ms",
            layout.id,
            status,
            len(todo),
            (t_images - t0) * 1000,
            (t_judged - t_images) * 1000,
            (time.monotonic() - t_judged) * 1000,
        )
        states = [{"no": r["no"], "state": r["state"]} for r in rows]
        where = {"layout": layout.id, "layout_name": layout.name.model_dump(), "positions": states}
        if decided is None:
            self.rt.bus.publish("production.empty", **where)
        else:
            self.rt.bus.publish("inspection.result", **{**decided, "prompt": None}, **where)
        self._save(self.part or parts[0], files)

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

    def close(self) -> None:
        self._worker.shutdown(wait=True, cancel_futures=True)


def _prompt_entry(out: dict[str, Any], position: int | None = None) -> dict[str, Any]:
    """A 拘束 / 梱包 prompt that waits for 確認, with the result it came with."""
    return {
        "result_id": out["id"],
        "recipe_id": out["recipe_id"],
        "part_number": out["part_number"],
        "position": position,
        "prompt": out["prompt"],
    }


def _deltas(m: dict[str, Any]) -> list[float | None] | None:
    """Measured - nominal per value (0.1 mm; None where nothing was measured); None when the table does not
    match the nominal values (a part that was not measured: never the legacy [0] * n filler)."""
    values, spec = m.get("values") or [], m.get("spec") or []
    if not values or len(values) != len(spec):
        return None
    return [None if v is None else round(float(v) - float(s), 1) for v, s in zip(values, spec, strict=True)]
