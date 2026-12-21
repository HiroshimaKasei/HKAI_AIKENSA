"""日常点検 before inspecting (設定 → 検査画面 → 日常点検): when switched on, a production part is
inspected only while every 日常点検 position of this station has an OK result from the last ``hours``
(default 24).

Otherwise the 検査 button (PLC, screen, agents) is refused with ``daily_check`` and the 検査 / 品番選択
screens say what to do: go to 日常点検 and measure the gauge. A measurement made with other checkpoints
than the gauge has now (a model update) does not count. Without any 日常点検 position on this station
nothing is refused (the screens say that the gauge is missing). Off by default; the 日常点検 itself is
never refused.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from aikensa.domain.station import DailyRuleFile
from aikensa.engine.library import Inspector
from aikensa.runtime.local_settings import load_daily_rule, save_daily_rule

if TYPE_CHECKING:
    from aikensa.runtime.station import StationRuntime

log = logging.getLogger(__name__)

BLOCKING = ("never", "expired", "ng")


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
