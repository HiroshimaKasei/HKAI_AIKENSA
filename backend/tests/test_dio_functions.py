"""What the PLC inputs do and what the outputs tell (domain/dio.py, runtime/dio.py), on the simulated I/O."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from aikensa.domain.dio import DioFunctions
from aikensa.domain.station import StationConfig
from aikensa.inference.backend import FakeBackend

from .test_production import BAD, GOOD, PROD_STATION, TEST_PART, prod_home, wait_for  # noqa: F401

INPUTS = [
    {"bit": 0, "function": "inspect"},
    {"bit": 1, "function": "ok_plus"},
    {"bit": 2, "function": "ng_to_ok"},
    {"bit": 3, "function": "lot_reset", "hold_ms": 500},
    {"bit": 4, "function": "prompt_confirm"},
    {"bit": 5, "function": "part_bit", "index": 0},
    {"bit": 6, "function": "part_bit", "index": 1},
    {"bit": 7, "function": "part_set"},
    {"bit": 8, "function": "result_ack"},
    {"bit": 9, "function": "part_next"},
    {"bit": 10, "function": "part_select", "part": "TP1"},
    {"bit": 11, "function": "ok_minus"},
]
OUTPUTS = [
    {"bit": 0, "function": "ok"},
    {"bit": 1, "function": "ng"},
    {"bit": 2, "function": "done"},
    {"bit": 3, "function": "busy"},
    {"bit": 4, "function": "ready"},
    {"bit": 5, "function": "prompt"},
    {"bit": 6, "function": "part_bit", "index": 0},
    {"bit": 7, "function": "part_bit", "index": 1},
    {"bit": 8, "function": "refused"},
    {"bit": 9, "function": "heartbeat"},
    {"bit": 10, "function": "error"},
    {"bit": 11, "function": "fault"},
]
FUNCTIONS: dict[str, Any] = {
    "inputs": INPUTS,
    "outputs": OUTPUTS,
    "part_codes": [{"code": 1, "part": "TP1"}, {"code": 2, "part": "TP2"}, {"code": 3, "part": "GONE"}],
    "heartbeat_s": 0.2,
}


class Rig:
    """The running station with its simulated I/O unit."""

    def __init__(self, client: TestClient, app: Any) -> None:
        self.client = client
        self.rt = app.state.aikensa.runtime
        self.dets = {"clip": GOOD}
        self.rt.inspector._backend = FakeBackend(
            detections={"clip": lambda img, **kw: list(self.dets["clip"])}
        )
        self.prod = self.rt.production
        self.prod._capture = lambda recipe, part: np.zeros((60, 200, 3), np.uint8)
        client.put("/api/production/operator", json={"inspector_id": "123"})

    def put(self, **changes: Any) -> Any:
        io = {"driver": "sim", "functions": {**FUNCTIONS, **changes}}
        return self.client.put("/api/settings/dio", json={"io": io})

    @property
    def sim(self) -> Any:
        return self.rt.sim_io

    def out(self, function: str, index: int | None = None) -> bool:
        bit = next(o["bit"] for o in OUTPUTS if o["function"] == function and o.get("index") == index)
        return bool(self.sim.outputs[bit])

    def press(self, bit: int, ms: int = 60) -> None:
        """Press and release; returns when the release has been seen."""
        self.sim.set_input(bit, True)
        wait_for(lambda: self.rt.io.status.inputs[bit])
        time.sleep(ms / 1000)
        self.sim.set_input(bit, False)
        wait_for(lambda: not self.rt.io.status.inputs[bit])

    def actions(self) -> list[dict[str, Any]]:
        return [e.data for e in self.rt.bus.recent(200) if e.type == "dio.action"]

    def lot(self) -> tuple[int, int]:
        c = self.prod.counters()
        return (c.lot.ok, c.lot.ng)


@pytest.fixture
def rig(prod_home: Path) -> Iterator[Rig]:  # noqa: F811
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    st = prod_home / "config" / "stations" / "prod.yaml"
    st.write_text(PROD_STATION.replace("[TP1]", "[TP1, TP2]"), encoding="utf-8")
    two = {**TEST_PART, "part_number": "TP-2"}
    (prod_home / "data" / "parts" / "TEST" / "TP2.yaml").write_text(
        yaml.safe_dump(two, allow_unicode=True), encoding="utf-8"
    )
    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        r = Rig(client, app)
        assert r.put().status_code == 200
        yield r


# -- the table ---------------------------------------------------------------------------------
def bad(match: str, **fn: Any) -> None:
    with pytest.raises(ValidationError, match=match):
        DioFunctions.model_validate(fn)


def test_the_table_refuses_what_cannot_work() -> None:
    bad("two functions", inputs=[{"bit": 1, "function": "inspect"}, {"bit": 1, "function": "ok_plus"}])
    bad("held at least", inputs=[{"bit": 1, "function": "lot_reset"}])
    bad("choose the part", inputs=[{"bit": 1, "function": "part_select"}])
    bad("cannot be a pulse", outputs=[{"bit": 1, "function": "busy", "pulse_ms": 200}])
    bad("'take over' input", inputs=[{"bit": 1, "function": "part_bit", "index": 0}])
    bad("codes is empty", inputs=[{"bit": 1, "function": "part_next"}])
    code = [{"bit": 1, "function": "part_bit", "index": 0}, {"bit": 2, "function": "part_set"}]
    bad("needs more code bits", inputs=code, part_codes=[{"code": 2, "part": "A"}])
    bad("same code", part_codes=[{"code": 2, "part": "A"}, {"code": 2, "part": "B"}])


def test_bits_must_exist() -> None:
    raw = yaml.safe_load(PROD_STATION)
    raw["io"] = {"driver": "sim", "output_count": 4, "functions": {"outputs": [{"bit": 4, "function": "ok"}]}}
    with pytest.raises(ValidationError, match="output bit 4"):
        StationConfig.model_validate(raw)


# -- inspecting --------------------------------------------------------------------------------
def test_inspection_with_handshake(rig: Rig) -> None:
    assert not rig.out("ready")  # no part yet
    rig.press(0)
    wait_for(lambda: rig.out("refused"))  # and the PLC hears it
    assert rig.rt.results.recent() == []

    rig.client.put("/api/production/part", json={"recipe_id": "TP1"})
    wait_for(lambda: rig.out("ready"))
    assert rig.out("part_bit", 0) and not rig.out("part_bit", 1)  # TP1 = code 1
    rig.press(0)
    wait_for(lambda: rig.out("done") and rig.out("ok") and not rig.out("ng") and not rig.out("busy"))
    assert rig.rt.results.recent()[0]["trigger"] == "io"
    rig.press(8)  # the PLC has read it
    wait_for(lambda: not rig.out("done") and not rig.out("ok"))

    rig.dets["clip"] = BAD
    rig.press(0)
    wait_for(lambda: rig.out("done") and rig.out("ng") and not rig.out("ok"))
    # another part: the PLC must not read the old verdict for it
    rig.client.put("/api/production/part", json={"recipe_id": "TP2"})
    wait_for(lambda: not rig.out("done") and not rig.out("ng") and rig.out("part_bit", 1))


def test_a_failed_inspection_gives_error_not_ng(rig: Rig) -> None:
    rig.client.put("/api/production/part", json={"recipe_id": "TP1"})

    def broken(recipe: Any, part: str) -> Any:
        raise RuntimeError("no frame from cam1")

    rig.prod._capture = broken
    rig.press(0)
    wait_for(lambda: rig.out("error"))
    assert not rig.out("done") and not rig.out("ng") and not rig.out("ok") and rig.rt.results.recent() == []


def test_result_pulse(rig: Rig) -> None:
    outs = [{**o, "pulse_ms": 150} if o["function"] == "ok" else o for o in OUTPUTS]
    assert rig.put(outputs=outs).status_code == 200
    rig.client.put("/api/production/part", json={"recipe_id": "TP1"})
    rig.press(0)
    wait_for(lambda: rig.out("ok"))
    wait_for(lambda: not rig.out("ok"), 2)
    assert rig.out("done")  # this one stays until the next inspection


def test_inspect_enable_blocks_every_button(rig: Rig) -> None:
    assert rig.put(inputs=[*INPUTS, {"bit": 12, "function": "inspect_enable"}]).status_code == 200
    rig.client.put("/api/production/part", json={"recipe_id": "TP1"})
    wait_for(lambda: rig.rt.io.status.connected)
    assert rig.client.post("/api/production/trigger").json() == {"accepted": False, "reason": "interlock"}
    assert not rig.out("ready")
    rig.sim.set_input(12, True)
    wait_for(lambda: rig.out("ready"))
    assert rig.client.post("/api/production/trigger").json()["accepted"]
    assert rig.prod.wait_idle()


# -- counters ----------------------------------------------------------------------------------
def test_counter_inputs_never_touch_the_results(rig: Rig) -> None:
    rig.client.put("/api/production/part", json={"recipe_id": "TP1"})
    rig.dets["clip"] = BAD
    rig.press(0)
    wait_for(lambda: rig.lot() == (0, 1))
    rig.press(2)  # NG -> OK: a person judged it again
    wait_for(lambda: rig.lot() == (1, 0))
    rig.press(2)  # no NG left: refused as a whole, not "one OK more"
    wait_for(lambda: rig.actions()[-1]["reason"] == "no_count")
    assert rig.lot() == (1, 0)
    rig.press(1)
    wait_for(lambda: rig.lot() == (2, 0))
    rig.press(11)
    wait_for(lambda: rig.lot() == (1, 0))
    rows = rig.rt.results.recent()
    assert len(rows) == 1 and rows[0]["status"] == "NG"  # as measured

    rig.press(3, ms=100)  # the reset must be held
    time.sleep(0.6)
    assert rig.lot() == (1, 0)
    rig.press(3, ms=700)
    wait_for(lambda: rig.lot() == (0, 0))


def test_prompt_is_told_and_confirmed(rig: Rig) -> None:
    rig.client.put("/api/production/part", json={"recipe_id": "TP1"})
    rig.press(4)
    wait_for(lambda: rig.actions() and rig.actions()[-1]["reason"] == "no_prompt")
    for n in (1, 2):  # 拘束 every 2 OK
        rig.press(0)
        wait_for(lambda n=n: rig.lot() == (n, 0))
        assert rig.prod.wait_idle()
    wait_for(lambda: rig.out("prompt"))
    rid = rig.client.get("/api/production").json()["prompt_open"]
    assert rid == rig.prod.last["id"]
    rig.press(4)
    wait_for(lambda: not rig.out("prompt"))
    assert rig.client.get("/api/production").json()["prompt_open"] is None
    done = [e.data for e in rig.rt.bus.recent(200) if e.type == "production.prompt_done"]
    assert done == [{"result_id": rid}]  # closes the window on every screen


# -- parts -------------------------------------------------------------------------------------
def test_part_by_code(rig: Rig) -> None:
    rig.sim.set_input(6, True)  # code 2, taken over with the strobe
    rig.press(7)
    wait_for(lambda: rig.prod.part == "TP2" and rig.out("part_bit", 1) and not rig.out("part_bit", 0))
    rig.press(9)  # next in the table is GONE, which this PC does not have
    wait_for(lambda: rig.actions()[-1]["function"] == "part_next" and not rig.actions()[-1]["ok"])
    # the PLC wants another part than the one selected: nothing is inspected as the old one
    assert rig.prod.part == "TP2" and rig.prod.why_not() == "part_refused"
    wait_for(lambda: not rig.out("ready") and not rig.out("part_bit", 1))
    rig.press(0)
    time.sleep(0.1)
    assert rig.rt.results.recent() == []
    rig.press(10)  # its own input
    wait_for(lambda: rig.prod.part == "TP1" and rig.prod.why_not() is None)


def test_unknown_code_blocks_until_a_part_is_chosen(rig: Rig) -> None:
    rig.client.put("/api/production/part", json={"recipe_id": "TP1"})
    rig.press(7)  # code 0
    wait_for(lambda: rig.prod.part_refused)
    assert rig.actions()[-1]["reason"] == "unknown_code"
    r = rig.client.put("/api/production/part", json={"recipe_id": "TP1"})  # on the screen
    assert r.status_code == 200 and rig.prod.why_not() is None


def test_part_then_inspect_at_once_uses_the_new_part(rig: Rig) -> None:
    """Both inputs in one PLC cycle: the inspection waits for the part."""
    rig.client.put("/api/production/part", json={"recipe_id": "TP2"})
    slow = rig.prod.check_part

    def check(part: str) -> Any:
        time.sleep(0.3)
        return slow(part)

    rig.prod.check_part = check
    rig.sim.set_input(10, True)
    wait_for(lambda: rig.rt.io.status.inputs[10])
    rig.press(0)
    wait_for(lambda: len(rig.rt.results.recent()) == 1)
    assert rig.rt.results.recent()[0]["recipe_id"] == "TP1"


def test_selector_switch_turned_while_off(rig: Rig) -> None:
    rig.client.put("/api/production/part", json={"recipe_id": "TP2"})
    rig.sim.set_input(10, True)
    wait_for(lambda: rig.prod.part == "TP1")
    rig.client.put("/api/production/part", json={"recipe_id": "TP2"})
    counts = rig.lot()
    rig.rt.dio.on_connect([False, True] + [False] * 8 + [True] + [False] * 5)  # OK +1 is on as well
    wait_for(lambda: rig.prod.part == "TP1")
    assert rig.lot() == counts  # an input that was on already is no press


# -- signs of life -----------------------------------------------------------------------------
def test_heartbeat_fault_and_quiet_events(rig: Rig) -> None:
    seen = {rig.out("heartbeat")}
    end = time.monotonic() + 1
    while time.monotonic() < end and len(seen) < 2:
        seen.add(rig.out("heartbeat"))
        time.sleep(0.02)
    assert seen == {True, False}
    wait_for(lambda: not rig.out("fault"))
    time.sleep(0.2)
    before = len([e for e in rig.rt.bus.recent(500) if e.type == "io.outputs"])
    time.sleep(0.6)
    assert len([e for e in rig.rt.bus.recent(500) if e.type == "io.outputs"]) == before
    next(iter(rig.rt.cameras.values())).stop()
    wait_for(lambda: rig.out("fault"))


def test_all_outputs_off_at_the_end(rig: Rig) -> None:
    rig.client.put("/api/production/part", json={"recipe_id": "TP1"})
    wait_for(lambda: rig.out("ready"))
    sim = rig.sim
    rig.rt.io.stop()
    assert not any(sim.outputs)


# -- settings ----------------------------------------------------------------------------------
def test_settings_are_kept_and_go_back(rig: Rig, prod_home: Path) -> None:  # noqa: F811
    c = rig.client
    s = c.get("/api/settings/dio").json()
    assert s["local"] and s["functions"]["inputs"][1]["function"] == "ok_plus"
    assert s["unknown_parts"] == ["GONE"] and s["io"]["poll_interval_ms"] == 5
    assert (prod_home / "data" / "settings" / "prod" / "dio.yaml").is_file()
    assert c.put("/api/settings/io", json={"poll_interval_ms": 7, "debounce_ms": None}).status_code == 200
    s = c.get("/api/settings/dio").json()
    assert s["io"]["poll_interval_ms"] == 7 and len(s["functions"]["inputs"]) == len(INPUTS)
    assert c.get("/api/io").json()["functions"]["outputs"][0] == {
        "bit": 0, "function": "ok", "pulse_ms": None, "index": None, "position": None}  # fmt: skip
    assert rig.put(inputs=[{"bit": 16, "function": "inspect"}]).status_code == 422
    assert rig.put(inputs=[{"bit": 1, "function": "lot_reset"}]).status_code == 422
    assert len(c.get("/api/settings/dio").json()["functions"]["inputs"]) == len(INPUTS)  # nothing changed

    s = c.put("/api/settings/dio", json={"io": None}).json()
    assert not s["local"] and [i["function"] for i in s["functions"]["inputs"]] == ["inspect"]
    assert {o["function"]: o["bit"] for o in s["functions"]["outputs"]} == {"ok": 1, "ng": 2, "busy": 3}


def test_connection_test_never_writes(rig: Rig) -> None:
    from .test_plc_protocols import FakeModbus

    plc = FakeModbus()
    try:
        plc.bits[("discrete_input", 2)] = True
        io = {
            "driver": "modbus",
            "host": "127.0.0.1",
            "port": plc.port,
            "input_range": {"area": "discrete_input", "address": 0, "count": 4},
            "output_range": {"area": "coil", "address": 0, "count": 16},
            "functions": {"inputs": [{"bit": 0, "function": "inspect"}], "outputs": OUTPUTS},
        }
        out = rig.client.post("/api/settings/dio/test", json={"io": io}).json()
        assert out == {"ok": True, "in_use": False, "error": None, "inputs": [0, 0, 1, 0]}
        assert plc.writes == []
        # saved: the same functions now over Modbus, and the test does not open a second connection
        assert rig.client.put("/api/settings/dio", json={"io": io}).status_code == 200
        rt = rig.rt
        wait_for(lambda: rt.io.status.connected and plc.writes)
        n = plc.clients
        assert rig.client.post("/api/settings/dio/test", json={"io": io}).json()["in_use"]
        assert plc.clients == n
        rig.client.put("/api/production/part", json={"recipe_id": "TP1"})
        ready: Callable[[], bool] = lambda: bool(plc.writes[-1][2][4])  # noqa: E731
        wait_for(ready)
        plc.bits[("discrete_input", 0)] = True
        wait_for(lambda: len(rt.results.recent()) == 1)
        wait_for(lambda: plc.writes[-1][2][0] == 1 and plc.writes[-1][2][2] == 1)  # OK + done
    finally:
        rig.rt.io.stop()
        plc.close()
