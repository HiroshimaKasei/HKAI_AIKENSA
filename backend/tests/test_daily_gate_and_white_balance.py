"""日常点検 before inspecting (off by default; when on, every gauge position needs an OK result from the last
24 h, else production parts are refused, never the 日常点検 itself) and white balance from an area of the live
view (the area comes out neutral, auto white balance off)."""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from aikensa.core.paths import AppPaths
from aikensa.domain.results import OperatorEntry
from aikensa.results.store import InspectionRow, ResultStore
from aikensa.runtime.daily_gate import DailyGate
from aikensa.vision.gain_match import area_level, match_brightness
from aikensa.vision.white_balance import AreaError, area_colour, balance, corrected

GAUGES = ("GAUGE/1", "GAUGE/2")


class Library:
    def infos(self) -> list[Any]:
        gauges = [
            SimpleNamespace(id=g, kind="daily_check", file="GAUGE", valid=True, name={"ja": g, "en": g})
            for g in GAUGES
        ]
        return [*gauges, SimpleNamespace(id="TP1/RH", kind="part", file="TP1", valid=True, name={})]

    def recipe(self, rid: str) -> Any:
        return SimpleNamespace(kind="daily_check" if rid.startswith("GAUGE") else "part")


def runtime(tmp_path: Path, gauges: bool = True) -> Any:
    (tmp_path / "data" / "db").mkdir(parents=True)
    lib = Library()
    if not gauges:
        lib.infos = lambda: []  # type: ignore[method-assign]
    return SimpleNamespace(
        paths=AppPaths(home=tmp_path, data_dir=tmp_path / "data"),
        config=SimpleNamespace(id="line1"),
        results=ResultStore(tmp_path / "data" / "db" / "results.db"),
        inspector=SimpleNamespace(library=lib),
        production=Production(),
        bus=SimpleNamespace(publish=lambda *a, **k: None),
    )


class Production:
    def __init__(self) -> None:
        self.operator = OperatorEntry(inspector_id="1234", ppms="P1")

    def enabled(self, rid: str) -> bool:
        return True

    def set_operator(self, entry: OperatorEntry) -> None:
        self.operator = entry


def measure(rt: Any, rid: str, status: str, ts: datetime) -> None:
    rt.results.add_inspection(
        InspectionRow(
            ts=ts, station="line1", recipe_id=rid, part_number="GAUGE", status=status,  # type: ignore[arg-type]
            reason=None, inspector_id="1", ppms=None, input_status="complete", trigger="ui",
            duration_ms=1.0, measurements={}, models={}, trace=[],
        )
    )  # fmt: skip


def test_daily_check_before_inspecting(tmp_path: Path) -> None:
    rt = runtime(tmp_path)
    gate = DailyGate(rt)
    st = gate.status()
    assert (st["required"], st["hours"], st["state"], st["blocking"]) == (False, 24, "never", False)
    assert not gate.blocks("TP1/RH")  # off by default: nothing is refused

    gate.set_rule(True, 24)
    assert gate.status()["state"] == "never" and gate.blocks("TP1/RH")
    assert not gate.blocks("GAUGE/1")  # the 日常点検 itself is never refused

    now = datetime.now()
    measure(rt, "GAUGE/1", "OK", now - timedelta(hours=2))
    assert gate.status()["state"] == "expired" and gate.blocks("TP1/RH")  # one position still missing
    measure(rt, "GAUGE/2", "OK", now - timedelta(hours=1))
    st = gate.status()
    assert st["state"] == "ok" and not st["blocking"] and not gate.blocks("TP1/RH")
    assert st["valid_until"] == (now - timedelta(hours=2) + timedelta(hours=24)).isoformat(timespec="seconds")
    assert [p["ok"] for p in st["positions"]] == [True, True]

    later = gate.status(now=now + timedelta(hours=22, minutes=30))  # 24 h after the older one
    assert later["state"] == "expired" and later["blocking"]
    assert gate.set_rule(True, 48)["state"] == "ok"  # counts longer
    assert gate.status(now=now + timedelta(hours=22, minutes=30))["state"] == "ok"

    measure(rt, "GAUGE/1", "NG", now)  # the gauge measured out of tolerance: not OK any more
    st = gate.status()
    assert st["state"] == "ng" and st["blocking"] and gate.blocks("TP1/RH")
    measure(rt, "GAUGE/1", "OK", now + timedelta(seconds=1))
    assert gate.status()["state"] == "ok"

    gate.set_rule(False, 24)
    assert not gate.blocks("TP1/RH")


def test_inspector_number_cleared_when_the_daily_check_runs_out(tmp_path: Path) -> None:
    rt = runtime(tmp_path)
    gate = DailyGate(rt)
    t0 = datetime.now().replace(microsecond=0)
    measure(rt, "GAUGE/1", "OK", t0)
    measure(rt, "GAUGE/2", "OK", t0)
    assert not gate.check_expiry(t0 + timedelta(hours=30))  # rule off: nothing is cleared
    gate.set_rule(True, 24)

    assert not gate.check_expiry(t0 + timedelta(hours=1))  # OK: remembers until when
    assert not gate.check_expiry(t0 + timedelta(hours=23))
    assert rt.production.operator.inspector_id == "1234"
    assert gate.check_expiry(t0 + timedelta(hours=24, seconds=5))  # ran out: entered again
    assert rt.production.operator == OperatorEntry(inspector_id=None, ppms="P1")  # PPMS stays

    rt.production.set_operator(OperatorEntry(inspector_id="5678", ppms="P1"))  # the next worker
    measure(rt, "GAUGE/1", "OK", t0 + timedelta(hours=25))  # half of the new 日常点検
    assert not gate.check_expiry(t0 + timedelta(hours=25, minutes=1))  # cleared once only
    assert not DailyGate(rt).check_expiry(t0 + timedelta(hours=25, minutes=2))  # also after a restart
    assert rt.production.operator.inspector_id == "5678"
    measure(rt, "GAUGE/2", "OK", t0 + timedelta(hours=25, minutes=3))
    assert not gate.check_expiry(t0 + timedelta(hours=25, minutes=4))  # OK again
    assert gate.check_expiry(t0 + timedelta(hours=49, seconds=1))  # the next day: again
    assert rt.production.operator.inspector_id is None


def test_first_daily_check_half_done_clears_nothing(tmp_path: Path) -> None:
    rt = runtime(tmp_path)
    gate = DailyGate(rt)
    gate.set_rule(True, 24)
    t0 = datetime.now().replace(microsecond=0)
    measure(rt, "GAUGE/1", "OK", t0)  # never OK at every position yet
    assert gate.status(t0 + timedelta(hours=30))["state"] == "expired"
    assert not gate.check_expiry(t0 + timedelta(minutes=1))
    assert not gate.check_expiry(t0 + timedelta(hours=30))
    assert rt.production.operator.inspector_id == "1234"


def test_no_gauge_on_this_station_refuses_nothing(tmp_path: Path) -> None:
    gate = DailyGate(runtime(tmp_path, gauges=False))
    gate.set_rule(True, 24)
    st = gate.status()
    assert st["state"] == "no_gauge" and not st["blocking"] and not gate.blocks("TP1/RH")


def test_the_rule_on_the_page(client: TestClient) -> None:
    st = client.get("/api/daily-check/status").json()
    assert st["required"] is False and st["hours"] == 24 and st["state"] == "no_gauge"
    r = client.put("/api/daily-check/rule", json={"required": True, "hours": 12})
    assert r.status_code == 200 and r.json()["required"] and r.json()["hours"] == 12
    assert client.get("/api/daily-check/status").json()["required"] is True
    assert client.put("/api/daily-check/rule", json={"required": True, "hours": 0}).status_code == 422


# -- white balance -----------------------------------------------------------------------------------
class Camera:
    """A grey card seen through a colour cast; the balance ratios scale each channel."""

    def __init__(self, cast: tuple[float, float, float], grey: float = 110.0) -> None:
        self.cast = cast  # r, g, b
        self.grey = grey
        self.ratios = (1.0, 1.0, 1.0)
        self.applied: list[tuple[float, float, float]] = []

    def apply(self, v: tuple[float, float, float]) -> None:
        self.ratios = v
        self.applied.append(v)

    def frame(self) -> np.ndarray:
        img = np.full((120, 160, 3), 30.0)  # a dark background around the card
        r, g, b = (self.grey * c * k for c, k in zip(self.cast, self.ratios, strict=True))
        img[40:80, 50:110] = (b, g, r)  # BGR
        return np.clip(img, 0, 255).astype(np.uint8)


LIMITS = {"wb_red": (0.0, 4.0), "wb_blue": (0.0, 4.0)}
CARD = (50 / 160, 40 / 120, 60 / 160, 40 / 120)


def test_white_balance_makes_the_area_neutral() -> None:
    cam = Camera(cast=(1.4, 1.0, 0.7))
    out = balance(cam.frame, cam.apply, (1.0, 1.0, 1.0), LIMITS, CARD)
    assert out["reached"] and out["rounds"] >= 1
    assert out["before"]["r_g"] == pytest.approx(1.4, abs=0.02)  # type: ignore[index]
    values: dict[str, float] = out["values"]  # type: ignore[assignment]
    assert values["wb_red"] == pytest.approx(1 / 1.4, abs=0.02)
    assert values["wb_blue"] == pytest.approx(1 / 0.7, abs=0.03) and values["wb_green"] == 1.0
    colour = area_colour(cam.frame(), CARD)
    assert colour.ratios() == pytest.approx((1.0, 1.0), abs=0.03)
    assert cam.applied[0] == (1.0, 1.0, 1.0)  # auto off first, with the values it had


def test_white_balance_to_a_set_colour() -> None:
    """A white that is a little warm on purpose: R / G 1.10, B / G 0.90."""
    cam = Camera(cast=(0.8, 1.0, 1.3))
    out = balance(cam.frame, cam.apply, (1.0, 1.0, 1.0), LIMITS, CARD, (1.10, 0.90))
    assert out["reached"] and out["target"] == {"r_g": 1.10, "b_g": 0.90}
    assert area_colour(cam.frame(), CARD).ratios() == pytest.approx((1.10, 0.90), abs=0.03)
    # blue cannot go that low on this camera
    low = {"wb_red": (0.0, 4.0), "wb_blue": (0.9, 4.0)}
    assert not balance(cam.frame, cam.apply, (1.0, 1.0, 1.0), low, CARD, (1.10, 0.90))["reached"]


def test_white_balance_refuses_an_unusable_area() -> None:
    with pytest.raises(AreaError) as e:
        area_colour(Camera((1, 1, 1), grey=254).frame(), CARD)
    assert e.value.code == "too_bright"
    with pytest.raises(AreaError) as e:
        area_colour(Camera((1, 1, 1), grey=10).frame(), CARD)  # a card in the dark
    assert e.value.code == "too_dark"
    with pytest.raises(AreaError) as e:
        area_colour(Camera((1, 1, 1)).frame(), (0.5, 0.5, 0.001, 0.001))
    assert e.value.code == "small_area"
    # the camera's limits hold
    colour = area_colour(Camera((4.0, 1.0, 1.0), grey=50).frame(), CARD)
    assert corrected((1.0, 1.0, 1.0), colour, {"wb_red": (0.5, 4.0)})[0] == 0.5


def test_gain_brings_the_white_area_to_the_target() -> None:
    class Gained:
        """White paper through a gamma curve and a black level; the gain multiplies the light."""

        def __init__(self, light: float) -> None:
            self.light, self.db = light, 0.0

        def apply(self, db: float) -> None:
            self.db = round(db, 1)  # the camera sets steps of 0.1 dB

        def frame(self) -> np.ndarray:
            v = min(self.light * 10 ** (self.db / 20), 1.0) ** (1 / 2.2) * 250 + 5
            img = np.full((120, 160, 3), 20.0)
            img[40:80, 50:110] = v
            return img.astype(np.uint8)

    ends = []
    for light, start in ((0.10, 0.0), (0.18, 6.0), (0.30, 30.0)):  # the last one starts clipped
        cam = Gained(light)
        out = match_brightness(cam.frame, cam.apply, start, (0.0, 48.0), CARD, 200)
        assert out["reached"] and out["limit"] is None and out["rounds"] <= 10  # type: ignore[operator]
        ends.append(area_level(cam.frame(), CARD).level)
    assert max(ends) - min(ends) <= 4 and ends[0] == pytest.approx(200, abs=3)  # cameras match

    dark, bright = Gained(0.0005), Gained(0.9)
    out = match_brightness(dark.frame, dark.apply, 0.0, (0.0, 24.0), CARD, 200)
    assert not out["reached"] and out["limit"] == "max"
    out = match_brightness(bright.frame, bright.apply, 3.0, (0.0, 24.0), CARD, 120)
    assert not out["reached"] and out["limit"] == "min"


def test_area_level_on_the_page(client: TestClient) -> None:
    url = "/api/settings/cameras/cam1"
    deadline = time.monotonic() + 5
    while (r := client.get(f"{url}/area?x=0.1&y=0.1&w=0.5&h=0.5")).status_code == 409:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert r.status_code == 200 and 0 <= r.json()["level"] <= 255
    assert client.get(f"{url}/area?x=0.1&y=0.1&w=0&h=0.5").status_code == 422
    d = client.get(f"{url}/controls").json()
    assert (d["target"], d["match_by"], d["white"]) == (200, "gain", {"r_g": 1.0, "b_g": 1.0})
    r = client.post(f"{url}/brightness-match", json={"rect": [0.1, 0.1, 0.3, 0.3], "target": 200})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_gain"
    body = {"rect": [0.1, 0.1, 0.3, 0.3], "target": 200, "by": "exposure"}
    assert client.post(f"{url}/brightness-match", json=body).json()["detail"]["code"] == "no_exposure"
    for wrong in ({"target": 255}, {"by": "gamma"}):
        assert client.post(f"{url}/brightness-match", json={**body, **wrong}).status_code == 422
    r = client.post(f"{url}/white-balance", json={"rect": body["rect"], "white": {"r_g": 2, "b_g": 1}})
    assert r.status_code == 422


def test_white_balance_needs_a_camera_with_it(client: TestClient) -> None:
    r = client.post("/api/settings/cameras/cam1/white-balance", json={"rect": [0.1, 0.1, 0.3, 0.3]})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_wb"
    bad = client.post("/api/settings/cameras/cam1/white-balance", json={"rect": [0.9, 0.1, 0.0, 0.3]})
    assert bad.status_code == 422
    nope = client.post("/api/settings/cameras/nope/white-balance", json={"rect": [0, 0, 1, 1]})
    assert nope.status_code == 404
