"""日常点検 before inspecting (設定 → 検査画面 → 日常点検): when switched on, a production part is
inspected only while every 日常点検 position of this station has an OK result from the last ``hours``
(default 24).

Otherwise the 検査 button (PLC, screen, agents) is refused with ``daily_check`` and the 検査 / 品番選択
screens say what to do: go to 日常点検 and measure the gauge. A measurement made with other checkpoints
than the gauge has now (a model update) does not count. Without any 日常点検 position on this station
nothing is refused (the screens say that the gauge is missing). Off by default; the 日常点検 itself is
never refused.

When the 日常点検 runs out (rule on), the 検査員 number (社員番号) is cleared once, so whoever works next
enters their own number again (a background check every 15 s, also right after the start: a PC switched
on the next morning). Only the end of a complete 日常点検 counts; when it ended and which end was handled
are kept in ``daily_check_state.yaml``, so a restart in the middle of the 日常点検 clears nothing again.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from aikensa.domain.results import OperatorEntry
from aikensa.domain.station import DailyRuleFile
from aikensa.engine.library import Inspector
from aikensa.runtime.local_settings import load_daily_rule, save_daily_rule

if TYPE_CHECKING:
    from aikensa.runtime.station import StationRuntime

log = logging.getLogger(__name__)

BLOCKING = ("never", "expired", "ng")
CHECK_S = 15.0  # how often the background thread looks whether the 日常点検 ran out


def other_models(insp: Inspector, recipe_id: str, used: dict[str, str] | None) -> bool:
    """Was the measurement made with other checkpoints than the gauge has now?"""
    if not used:
        return False
    try:
        now = {n: h.sha256 for n, h in insp.models_for(insp.compiled(recipe_id)).items()}
    except Exception:  # a model is missing: shown elsewhere
        return False
    return any(now.get(n, sha) != sha for n, sha in used.items())


class DailyGate:
    def __init__(self, rt: StationRuntime) -> None:
        self.rt = rt
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- the 検査員 number is entered again after the 日常点検 ran out ------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="daily_gate", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._thread = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.check_expiry()
            except Exception:  # never stop checking for one bad read
                log.exception("日常点検 expiry check failed")
            self._stop.wait(CHECK_S)

    @property
    def _state_file(self) -> Path:
        return self.rt.paths.settings_dir / self.rt.config.id / "daily_check_state.yaml"

    def _read_state(self) -> dict[str, Any]:
        try:
            raw = yaml.safe_load(self._state_file.read_text(encoding="utf-8")) or {}
            return raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write_state(self, **values: Any) -> None:
        f = self._state_file
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump({**self._read_state(), **values}), encoding="utf-8")
        tmp.replace(f)

    def check_expiry(self, now: datetime | None = None) -> bool:
        """Clear the 検査員 number once when a complete 日常点検 has run out (rule on). True when cleared.

        Only the end of a period in which every position was OK counts (``valid_until`` seen while OK):
        a first 日常点検 that is only half done, or one measured again half-way, clears nothing."""
        if not self.rule().required:
            return False
        now = now or datetime.now()
        st = self.status(now)
        state = self._read_state()
        if st["state"] == "ok":
            if st["valid_until"] and st["valid_until"] != state.get("valid_until"):
                self._write_state(valid_until=st["valid_until"])
            return False
        until = state.get("valid_until")
        if st["state"] != "expired" or not until or until == state.get("inspector_cleared_for"):
            return False
        if datetime.fromisoformat(until) > now:
            return False  # not run out yet (e.g. a gauge position added since)
        self._write_state(inspector_cleared_for=until)
        prod = self.rt.production
        if not prod.operator.inspector_id:
            return False
        prod.set_operator(OperatorEntry(inspector_id=None, ppms=prod.operator.ppms))
        log.info("日常点検 ran out (%s): 検査員 number cleared", until)
        self.rt.bus.publish("daily_check.expired", since=until)
        return True

    def rule(self) -> DailyRuleFile:
        return load_daily_rule(self.rt.paths, self.rt.config.id)

    def set_rule(self, required: bool, hours: int) -> dict[str, Any]:
        save_daily_rule(self.rt.paths, self.rt.config.id, DailyRuleFile(required=required, hours=hours))
        log.info("日常点検 before inspecting: %s, %d h", "on" if required else "off", hours)
        self.rt.bus.publish("daily_check.rule", required=required, hours=hours)
        return self.status()

    def _positions(self) -> list[Any]:
        prod = self.rt.production
        infos = [
            i for i in self.rt.inspector.library.infos() if i.kind == "daily_check" and prod.enabled(i.id)
        ]
        if not infos:
            return []
        file = infos[0].file  # one gauge file per station (as the 日常点検 page)
        return [i for i in infos if i.file == file and i.valid]

    def status(self, now: datetime | None = None) -> dict[str, Any]:
        """Is the 日常点検 valid now, until when, and what each position measured last."""
        rule = self.rule()
        now = now or datetime.now()
        within = timedelta(hours=rule.hours)
        positions = []
        for info in self._positions():
            last = self.rt.results.latest_of(info.id)
            if last is not None and other_models(self.rt.inspector, info.id, last["models"]):
                last = None  # measured with the gauge's old model: measure again
            ts = datetime.fromisoformat(last["ts"]) if last else None
            ok_until = ts + within if last and last["status"] == "OK" and ts else None
            positions.append(
                {
                    "recipe_id": info.id,
                    "name": info.name,
                    "last_ts": last["ts"] if last else None,
                    "last_status": last["status"] if last else None,
                    "ok_until": ok_until.isoformat(timespec="seconds") if ok_until else None,
                    "ok": ok_until is not None and ok_until > now,
                }
            )
        if not positions:
            state = "no_gauge"
        elif all(p["ok"] for p in positions):
            state = "ok"
        elif any(
            p["last_status"] not in (None, "OK") and p["last_ts"] and _within(p, now, within)
            for p in positions
        ):
            state = "ng"
        elif not any(p["last_ts"] for p in positions):
            state = "never"
        else:
            state = "expired"
        until = min((p["ok_until"] for p in positions), default=None) if state == "ok" else None
        last_ok = max((p["last_ts"] for p in positions if p["last_status"] == "OK"), default=None)
        return {
            "required": rule.required,
            "hours": rule.hours,
            "state": state,
            "blocking": rule.required and state in BLOCKING,
            "valid_until": until,
            "last_ok_at": last_ok,
            "positions": positions,
        }

    def blocks(self, recipe_id: str) -> bool:
        """Would an inspection of this part be refused for a missing 日常点検?"""
        if not self.rule().required:
            return False
        try:
            if self.rt.inspector.library.recipe(recipe_id).kind == "daily_check":
                return False  # the 日常点検 itself
        except Exception:  # an unknown / broken part fails on its own in the cycle
            return False
        return bool(self.status()["blocking"])


def _within(p: dict[str, Any], now: datetime, within: timedelta) -> bool:
    return datetime.fromisoformat(p["last_ts"]) + within > now
