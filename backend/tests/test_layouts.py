"""検査ビルダー: several parts inspected with one press (domain/layout.py, runtime/layouts.py, production.py).

Cameras and merging are replaced by a painted canvas (the crops, the cycle, the results and the PLC side are
the real code): a frame painted 10 holds a good part, 20 a bad one, 0 nothing."""

from __future__ import annotations

import base64
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from aikensa.assistant.core import COMMANDS, Caller, CommandError, Ctx, Plan
from aikensa.assistant.local.chat import Chat
from aikensa.domain.dio import DioFunctions
from aikensa.domain.layout import InspectionLayout, layout_id
from aikensa.domain.recipe import ImageSource
from aikensa.domain.station import ModbusIoConfig, SlmpIoConfig, SlmpRange
from aikensa.engine.part_image import make_part_image, part_plane
from aikensa.inference.backend import FakeBackend
from aikensa.results.store import ResultStore
from aikensa.results.summary import Insp, summarize
from aikensa.runtime.layouts import placed

from .test_production import BAD, GOOD, PROD_STATION, TEST_PART, prod_home, row, wait_for  # noqa: F401

GOOD_PART, BAD_PART, NOTHING = 10, 20, 0
SENSORS = [{"bit": n, "function": "position_present", "position": n} for n in (1, 2, 3)]
LAMPS = [
    {"bit": 0, "function": "position_ok", "position": 1},
    {"bit": 1, "function": "position_ng", "position": 2},
    {"bit": 2, "function": "position_wait", "position": 3},
    {"bit": 3, "function": "position_signal", "position": 2},
    {"bit": 4, "function": "ok"},
    {"bit": 5, "function": "ng"},
    {"bit": 6, "function": "error"},
    {"bit": 7, "function": "part_bit", "index": 1},
]
CODES = [{"code": 1, "part": "TP1"}, {"code": 2, "part": "layout:L1"}]
SELECT = [
    {"bit": 8, "function": "part_bit", "index": 0},
    {"bit": 9, "function": "part_bit", "index": 1},
    {"bit": 10, "function": "part_set"},
    {"bit": 11, "function": "ok_plus"},
    {"bit": 12, "function": "ok_plus", "part": "TP2"},
]


def pos(part: str = "TP1", y: float = 0, x: float = 0, **kw: Any) -> dict[str, Any]:
    return {"part": part, "x": x, "y": y, **kw}


def layout(*positions: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return {"name": {"ja": "五個並び", "en": "Five in a row"}, "positions": list(positions), **kw}


class Merger:
    camera_ids = ("cam1",)


class Rig:
    def __init__(self, client: TestClient, app: Any) -> None:
        self.client = client
        self.rt = app.state.aikensa.runtime
        self.prod = self.rt.production
        self.canvas = np.zeros((800, 1200, 3), np.uint8)
        self.frames = 0
        self.fail_at: int | None = None
        merger = Merger()

        def frames(cams: Any, fresh: bool = True) -> dict[str, np.ndarray]:
            cams = list(cams)
            self.frames += len(cams)
            return {cam: np.zeros((2, 2, 3), np.uint8) for cam in cams}

        self.rt.frames = frames
        self.rt.calibration.merger = lambda *a, **k: merger
        self.rt.calibration.merge = lambda *a, **k: (self.canvas, [])

        def clips(img: np.ndarray, **kw: Any) -> list[Any]:
            value = int(img[2, 2, 0])
            if value == self.fail_at:
                raise RuntimeError("the model broke")
            return {GOOD_PART: list(GOOD), BAD_PART: list(BAD)}.get(value, [])

        self.rt.inspector._backend = FakeBackend(detections={"clip": clips})
        client.put("/api/production/operator", json={"inspector_id": "123", "ppms": "LOT-A"})

    def paint(self, *values: int) -> None:
        """What lies at y = 0, 100, 200 …"""
        self.canvas[:] = 0
        for n, v in enumerate(values):
            self.canvas[n * 100 : n * 100 + 60, :200] = v

    def create(self, *positions: dict[str, Any], select: bool = True, **kw: Any) -> str:
        r = self.client.post("/api/layouts", json=layout(*positions, **kw))
        assert r.status_code == 200, r.text
        lid = r.json()["layout"]["id"]
        if select:
            r = self.client.put("/api/production/part", json={"recipe_id": f"layout:{lid}"})
            assert r.status_code == 200, r.text
        return lid

    def press(self) -> dict[str, Any]:
        assert self.prod.wait_idle()
        r = self.client.post("/api/production/trigger").json()
        assert r["accepted"], r
        assert self.prod.wait_idle()
        return self.client.get("/api/production").json()

    def rows(self) -> list[dict[str, Any]]:
        return self.client.get("/api/results").json()

    def events(self, kind: str) -> list[dict[str, Any]]:
        return [e.data for e in self.rt.bus.recent(200) if e.type == kind]


@pytest.fixture
def rig(prod_home: Path) -> Iterator[Rig]:  # noqa: F811
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    st = prod_home / "config" / "stations" / "prod.yaml"
    st.write_text(PROD_STATION.replace("[TP1]", "[TP1, TP2]"), encoding="utf-8")
    parts = prod_home / "data" / "parts" / "TEST"
    quiet = {**TEST_PART, "operator": {}, "part_number": "TP-2"}
    (parts / "TP2.yaml").write_text(yaml.safe_dump(quiet, allow_unicode=True), encoding="utf-8")
    (parts / "TP3.yaml").write_text(yaml.safe_dump({**quiet, "part_number": "TP-3"}), encoding="utf-8")
    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        yield Rig(client, app)


# -- geometry ------------------------------------------------------------------------------------
@pytest.mark.parametrize("rotation", [0.0, 7.5])
@pytest.mark.parametrize("cut", ["rect", "warp"])
def test_a_position_sees_what_the_part_sees_elsewhere(cut: str, rotation: float) -> None:
    """The part image at a position = the image the part's own crop gives when the picture is moved there."""
    rng = np.random.default_rng(1)
    canvas = np.zeros((500, 700, 3), np.uint8)
    canvas[60:260, 50:350] = rng.integers(0, 255, (200, 300, 3), np.uint8)
    moved = np.zeros_like(canvas)
    moved[60 + 170 : 260 + 170, 50 + 230 : 350 + 230] = canvas[60:260, 50:350]
    raw: dict[str, Any] = {"rect": [100, 100, 180, 90]}
    if cut == "warp":  # the frame is twice as fine as the canvas
        raw = {"warp": [[2, 0, -200], [0, 2, -200], [0, 0, 1]], "size": [360, 180]}
    own = ImageSource.model_validate({**raw, "rotation": rotation})
    there = placed(ImageSource.model_validate(raw), 100 + 230, 100 + 170, rotation, "rear")
    assert there.calibration_profile == "rear"
    a, b = make_part_image(canvas, own), make_part_image(moved, there)
    assert a.shape == b.shape and a.std() > 10
    assert np.abs(a.astype(int) - b.astype(int)).max() <= 1
    assert part_plane(there)[1] == part_plane(own)[1]


def test_a_layout_needs_a_name_and_a_position() -> None:
    for bad in (layout(), layout(pos(enabled=False)), {**layout(pos()), "name": {"ja": " "}}):
        with pytest.raises(ValidationError):
            InspectionLayout.model_validate(bad)
    with pytest.raises(ValidationError):
        InspectionLayout.model_validate(layout(*[pos()] * 17))
    x = InspectionLayout.model_validate(layout(pos(enabled=False), pos("TP2"), pos("TP2")))
    assert [n for n, _ in x.numbered()] == [2, 3] and x.parts() == ["TP2"]
    assert layout_id("layout:L7") == "L7" and layout_id("TP1/RH") is None


# -- the builder ---------------------------------------------------------------------------------
def test_layouts_are_checked_and_kept(rig: Rig) -> None:
    c = rig.client

    def codes(*positions: dict[str, Any]) -> list[tuple[int, str, str]]:
        r = c.post("/api/layouts/check", json=layout(*positions))
        return [(p["no"], p["code"], p["level"]) for p in r.json()]

    assert codes(pos(y=0), pos(y=100)) == []
    assert codes(pos(y=0), pos(y=30)) == [(2, "overlap", "warning")]
    assert codes(pos("GONE")) == [(1, "no_part", "error")]
    assert codes(pos("TP3")) == [(1, "not_enabled", "error")]
    assert codes(pos(camera_set="rear")) == [(1, "camera_set", "error")]
    assert codes(pos(x=-1)) == [(1, "outside", "error")]
    assert codes(pos(y=1, rotation=10)) == [(1, "outside", "error")]  # its corner leaves the canvas
    assert codes(pos("GONE", enabled=False), pos()) == []

    frames = {p["recipe_id"]: p for p in c.get("/api/layouts/parts").json()}
    assert set(frames) == {"TP1", "TP2"}  # what this station inspects
    assert frames["TP1"]["corners"] == [[0, 0], [200, 0], [200, 60], [0, 60]]

    assert c.post("/api/layouts", json=layout(pos("GONE"))).status_code == 422
    a, b = rig.create(pos(), select=False), rig.create(pos(), pos(y=100))
    assert (a, b) == ("L1", "L2")
    listed = c.get("/api/layouts").json()["layouts"]
    assert [(x["layout"]["id"], x["usable"], x["selected"]) for x in listed] == [
        ("L1", True, False),
        ("L2", True, True),
    ]
    assert c.delete("/api/layouts/L2").status_code == 409  # in use
    assert c.put("/api/layouts/L9", json=layout(pos())).status_code == 404
    c.put("/api/production/part", json={"recipe_id": "TP1"})
    assert c.delete("/api/layouts/L2").status_code == 200
    assert c.put("/api/production/part", json={"recipe_id": "layout:L2"}).status_code == 404
    assert rig.create(pos(), select=False) == "L3"  # a number names one layout for ever (results, PLC table)

    (rig.rt.layouts.root / "L8.yaml").write_text("name: [", encoding="utf-8")
    assert c.get("/api/layouts").json()["broken"] == ["L8.yaml"]


def test_a_test_stores_nothing(rig: Rig) -> None:
    rig.paint(GOOD_PART, BAD_PART, NOTHING)
    body = {"layout": layout(pos(), pos(y=100), pos(y=200, empty="skip"))}
    r = rig.client.post("/api/layouts/test", json=body).json()
    assert r["status"] == "NG"
    assert [p["state"] for p in r["positions"]] == ["OK", "NG", "EMPTY"]
    assert base64.b64decode(r["positions"][0]["image_jpeg_b64"])[:2] == b"\xff\xd8"
    assert rig.rows() == [] and not any(rig.rt.sim_io.outputs)


# -- one press -------------------------------------------------------------------------------------
def test_one_press_inspects_every_position(rig: Rig) -> None:
    rig.create(
        pos(), pos(y=100), pos(y=200, empty="skip"), pos(y=300, enabled=False), arrangement="grid", columns=2
    )
    rig.paint(GOOD_PART, BAD_PART, NOTHING, BAD_PART)
    s = rig.press()
    assert rig.frames == 1  # one picture per camera for all positions
    assert s["selected"] == "layout:L1" and s["layout"]["columns"] == 2 and s["part"]["id"] == "TP1"
    last = s["layout"]["last"]
    assert last["status"] == "NG" and s["last"]["status"] == "NG"
    assert [(p["no"], p["state"], p["by"]) for p in last["positions"]] == [
        (1, "OK", None),
        (2, "NG", None),
        (3, "EMPTY", "vision"),
        (4, "OFF", None),
    ]
    rows = sorted(rig.rows(), key=lambda r: r["id"])
    assert [(r["status"], r["layout"], r["position"]) for r in rows] == [("OK", "L1", 1), ("NG", "L1", 2)]
    assert len({r["press"] for r in rows}) == 1 and len({r["ts"] for r in rows}) == 1
    assert len({r["image_raw"] for r in rows}) == 2 and "_P2_" in rows[1]["image_raw"]
    root = rig.rt.images_root
    assert all((root / r[k]).is_file() for r in rows for k in ("image_raw", "image_result"))
    assert (s["counters"]["lot"]["ok"], s["counters"]["lot"]["ng"]) == (1, 1)
    assert rig.client.get("/api/production/positions/2.jpg").status_code == 200
    assert rig.client.get("/api/production/positions/4.jpg").status_code == 404
    ev = rig.events("inspection.result")
    assert len(ev) == 1 and [p["state"] for p in ev[0]["positions"]] == ["OK", "NG", "EMPTY", "OFF"]
    head, *lines = rig.client.get("/api/results.csv").content.decode("utf-8-sig").splitlines()
    assert head.endswith("layout,position") and lines[0].endswith("L1,2")


def test_a_missing_part_is_ng_unless_the_place_may_be_empty(rig: Rig) -> None:
    rig.create(pos(), pos(y=100))
    rig.paint(GOOD_PART, NOTHING)
    last = rig.press()["layout"]["last"]
    assert [p["state"] for p in last["positions"]] == ["OK", "NG"]
    assert last["positions"][1]["result"]["reason"] == "PART_NOT_FOUND"


def test_no_part_anywhere_is_no_result(rig: Rig) -> None:
    rig.client.put("/api/settings/dio", json={"io": {"driver": "sim", "functions": {"outputs": LAMPS}}})
    rig.create(pos(empty="skip"), pos(y=100, empty="skip"))
    rig.paint(NOTHING, NOTHING)
    s = rig.press()
    assert s["last"] is None and s["layout"]["last"]["status"] == "EMPTY" and rig.rows() == []
    assert len(rig.events("production.empty")) == 1 and not rig.events("inspection.result")
    wait_for(lambda: rig.rt.sim_io.outputs[6])  # error: never an OK
    assert not rig.rt.sim_io.outputs[4]


def test_a_failure_stores_nothing_of_the_press(rig: Rig) -> None:
    rig.create(pos(), pos(y=100))
    rig.paint(GOOD_PART, GOOD_PART)
    boom = rig.rt.inspector.inspect
    calls = []

    def inspect(part: str, image: np.ndarray, **kw: Any) -> Any:
        calls.append(part)
        if len(calls) == 2:
            raise RuntimeError("out of memory")
        return boom(part, image, **kw)

    time.sleep(0.2)
    assert rig.prod.wait_idle()
    rig.rt.inspector.inspect = inspect
    s = rig.press()
    assert rig.rows() == [] and s["layout"]["last"] is None
    assert "out of memory" in rig.events("production.error")[-1]["message"]


def test_the_lot_can_end_between_two_parts_of_a_press(rig: Rig) -> None:
    """梱包 every 3 with reset: five good parts = one box of 3 and 2 in the next one, and no part is lost."""
    rig.create(*[pos(y=100 * n) for n in range(5)])
    rig.paint(*[GOOD_PART] * 5)
    s = rig.press()
    assert s["counters"]["lot"]["ok"] == 2 and s["counters"]["today"]["ok"] == 5
    asked = []
    while (
        p := s["prompt"]
    ) is not None:  # 拘束 at 2, 梱包 at 3, 拘束 at 2 of the next box: one after the other
        asked.append((p["prompt"]["kind"], p["position"]))
        assert s["prompt_open"] == p["result_id"]
        s = rig.client.post("/api/production/prompt-done", json={"result_id": p["result_id"]}).json()
        assert len(asked) < 9
    assert asked == [("bundle", 2), ("pack", 3), ("bundle", 5)]
    s = rig.press()  # 2 + 5: a full box at the first part, another at the fourth
    assert s["counters"]["lot"]["ok"] == 1


def test_old_lot_resets_still_count_by_time(tmp_path: Path) -> None:
    st = ResultStore(tmp_path / "r.sqlite3")
    st.add_inspection(row(datetime(2026, 1, 1, 8)))
    st.add_counter_event(datetime(2026, 1, 1, 9), "s", "P", "reset")
    st._db.execute("UPDATE counter_events SET last_insp = NULL")  # stored before 2026-12-22
    st.add_inspection(row(datetime(2026, 1, 1, 10)))
    assert st.counters("P").lot.ok == 1
    st.close()


# -- several part numbers --------------------------------------------------------------------------
def test_each_part_number_has_its_own_count_and_lot(rig: Rig) -> None:
    c = rig.client
    rig.create(pos("TP1"), pos("TP2", y=100), pos("TP2", y=200))
    c.put("/api/production/ppms", json={"part": "TP2", "ppms": "LOT-2"})
    rig.paint(GOOD_PART, GOOD_PART, BAD_PART)
    s = rig.press()
    assert s["counters"] is None  # nobody may read one part's count as the layout's
    parts = {p["id"]: p for p in s["layout"]["parts"]}
    assert [parts[p]["counters"]["lot"][k] for p in ("TP1", "TP2") for k in ("ok", "ng")] == [1, 0, 1, 1]
    # the lot number typed for one part never lands on another part's result
    assert {(r["recipe_id"], r["ppms"]) for r in rig.rows()} == {("TP1", None), ("TP2", "LOT-2")}
    body = {"action": "adjust", "ok_delta": 1}
    assert c.post("/api/production/counters", json=body).status_code == 409
    r = c.post("/api/production/counters", json={**body, "part": "TP2"})
    assert r.json()["lot"]["ok"] == 2
    assert c.post("/api/production/counters", json={**body, "part": "TP3"}).status_code == 409
    assert c.post("/api/production/counters", json={"action": "reset", "part": "TP2"}).status_code == 200
    assert rig.prod.store.counters("TP2").lot.as_pair() == (0, 0)
    assert rig.prod.store.counters("TP1").lot.as_pair() == (1, 0)
    assert c.put("/api/production/ppms", json={"part": "TP3", "ppms": "x"}).status_code == 409


def test_a_layout_in_use_follows_its_changes(rig: Rig) -> None:
    c = rig.client
    lid = rig.create(pos())
    rig.paint(GOOD_PART, BAD_PART)
    assert rig.press()["layout"]["last"]["status"] == "OK"
    assert c.put(f"/api/layouts/{lid}", json=layout(pos(), pos(y=100))).status_code == 200
    assert c.get("/api/production").json()["layout"]["last"] is None  # not the result of these positions
    assert rig.press()["layout"]["last"]["status"] == "NG"
    # a part that cannot be inspected any more: refused at the press, not found out by a wrong result
    f = rig.rt.paths.parts_dir / "TEST" / "TP1.yaml"
    f.write_text(yaml.safe_dump({**TEST_PART, "status": "draft"}, allow_unicode=True), encoding="utf-8")
    rig.rt.inspector.library.infos()
    assert c.post("/api/production/trigger").json() == {"accepted": False, "reason": "layout_invalid"}


def test_a_layout_follows_a_renamed_variant_and_its_undo(rig: Rig) -> None:
    c, held = rig.client, rig.rt.part_files
    lid = rig.create(pos("TP2"), pos("TP1", y=100))
    c.put("/api/production/ppms", json={"part": "TP2", "ppms": "LOT-2"})

    def parts() -> list[str]:
        return [p.part for p in rig.rt.layouts.get(lid).positions]

    def ready() -> bool:
        ppms = {p["id"]: p["ppms"] for p in c.get("/api/production").json()["layout"]["parts"]}
        return rig.prod.why_not() is None and ppms[parts()[0]] == "LOT-2"  # the lot number goes along

    new = {"id": "RH", "part_number": "TP-2R", "name_ja": "右", "base_id": "LH"}
    assert c.post("/api/part-files/TP2/variants", json=new).status_code == 200
    assert parts() == ["TP2/LH", "TP1"] and ready()
    body = {"id": "L2", "part_number": "TP-2", "name_ja": "左"}
    assert c.put("/api/part-files/TP2/variants/LH", json=body).status_code == 200
    assert parts() == ["TP2/L2", "TP1"] and ready()
    assert c.post("/api/part-files/TP2/undo").status_code == 200
    assert parts() == ["TP2/LH", "TP1"] and ready()
    assert c.post("/api/part-files/TP2/undo").status_code == 200
    assert parts() == ["TP2", "TP1"] and ready() and not held.locked()


def test_layouts_and_plc_follow_a_part_with_another_id(rig: Rig) -> None:
    """Renamed, split off, moved into another file: nothing on this PC may name a part that is gone (the PLC
    could not select it, the layout could not inspect)."""
    c = rig.client
    new = {"id": "RH", "part_number": "TP-2R", "name_ja": "右", "base_id": "LH"}
    assert c.post("/api/part-files/TP2/variants", json=new).status_code == 200
    fn = DioFunctions(
        inputs=[{"bit": 4, "function": "part_select", "part": "TP2/RH"}],  # type: ignore[list-item]
        part_codes=[{"code": 1, "part": "TP1"}, {"code": 2, "part": "TP2/RH"}],  # type: ignore[list-item]
    )
    rig.rt.set_dio(rig.rt.config.io.model_copy(update={"functions": fn}))
    lid = rig.create(pos("TP2/RH"), pos("TP1", y=100), select=False)

    def named() -> tuple[str, str | None, str]:
        f, known = rig.rt.dio.functions, c.get("/api/settings/dio").json()
        assert known["unknown_parts"] == []
        return rig.rt.layouts.get(lid).positions[0].part, f.inputs[0].part, f.part_codes[1].part

    body = {"id": "R2", "part_number": "TP-2R", "name_ja": "右"}
    assert c.put("/api/part-files/TP2/variants/RH", json=body).status_code == 200
    assert named() == ("TP2/R2",) * 3
    r = c.post("/api/part-files/TP2/variants/R2/split", json={"file_id": "TP2R"})
    assert r.status_code == 200, r.text
    assert named() == ("TP2R",) * 3
    body = {"id": "R9", "part_number": "TP-2R", "name_ja": "右", "move_from": "TP2R"}
    r = c.post("/api/part-files/TP2/variants", json=body)
    assert r.status_code == 200, r.text
    assert named() == ("TP2/R9",) * 3
    from aikensa.runtime.local_settings import load_dio  # and after a restart

    saved = load_dio(rig.rt.paths, "prod")
    assert saved is not None and saved.io.functions is not None
    assert saved.io.functions.part_codes[1].part == "TP2/R9"


def test_the_check_of_a_layout_looks_at_its_own_parts_only(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """The ``ready`` output asks twice a second on the thread that reads the PLC inputs."""
    from aikensa.engine import library

    rig.create(pos("TP1"), pos("TP1", y=100))
    seen: list[Any] = []
    real = library.compile_recipe
    monkeypatch.setattr(library, "compile_recipe", lambda r, *a: seen.append(r.part_number) or real(r, *a))
    assert rig.prod.why_not() is None and len(seen) <= 1


def test_the_selection_survives_a_restart(rig: Rig, prod_home: Path) -> None:  # noqa: F811
    from aikensa.runtime.production import ProductionController

    rig.create(pos("TP1"), pos("TP2", y=100))
    rig.client.put("/api/production/ppms", json={"part": "TP2", "ppms": "LOT-2"})
    again = ProductionController(rig.rt, rig.rt.results, rig.rt.images_root)
    assert again.selected == "layout:L1" and again.state == "ready" and again.ppms_by_part == {"TP2": "LOT-2"}
    again.close()


# -- PLC -------------------------------------------------------------------------------------------
def test_sensors_and_lamps_of_the_positions(rig: Rig) -> None:
    fn = {"inputs": SENSORS, "outputs": LAMPS}
    assert (
        rig.client.put("/api/settings/dio", json={"io": {"driver": "sim", "functions": fn}}).status_code
        == 200
    )
    sim = rig.rt.sim_io
    rig.create(pos(), pos(y=100, empty="skip"), pos(y=200))
    rig.paint(GOOD_PART, NOTHING, GOOD_PART)
    sim.set_input(1, True)
    sim.set_input(2, True)
    wait_for(lambda: rig.rt.dio.positions_present() == {1: True, 2: True, 3: False})
    s = rig.press()
    # P2: the sensor sees a part, so finding nothing is a missing part, not an empty place; P3: not inspected
    assert [(p["state"], p["by"]) for p in s["layout"]["last"]["positions"]] == [
        ("OK", None),
        ("NG", None),
        ("EMPTY", "sensor"),
    ]
    assert [p["present"] for p in s["layout"]["positions"]] == [True, True, False]
    wait_for(lambda: all(sim.outputs[:2]) and sim.outputs[3] and sim.outputs[5])
    assert not sim.outputs[2]
    sim.set_input(3, True)  # a new part at P3: it waits for its inspection
    wait_for(lambda: sim.outputs[2])
    sim.set_input(1, False)  # the good part is taken away: the next one there is not OK yet
    wait_for(lambda: not sim.outputs[0])
    sim.set_input(1, True)
    time.sleep(0.1)
    assert not sim.outputs[0]


def test_plc_selects_a_layout_and_counts_on_one_part(rig: Rig) -> None:
    fn = {"inputs": SELECT, "outputs": LAMPS, "part_codes": CODES}
    r = rig.client.put("/api/settings/dio", json={"io": {"driver": "sim", "functions": fn}})
    assert r.json()["unknown_parts"] == ["layout:L1"]
    rig.create(pos("TP1"), pos("TP2", y=100), select=False)
    assert rig.client.get("/api/settings/dio").json()["unknown_parts"] == []
    sim = rig.rt.sim_io

    def press(bit: int) -> None:
        sim.set_input(bit, True)
        wait_for(lambda: rig.rt.io.status.inputs[bit])
        time.sleep(0.05)
        sim.set_input(bit, False)
        wait_for(lambda: not rig.rt.io.status.inputs[bit])

    sim.set_input(9, True)
    wait_for(lambda: rig.rt.io.status.inputs[9])
    press(10)
    wait_for(lambda: rig.prod.selected == "layout:L1")
    wait_for(lambda: sim.outputs[7])  # its code, back to the PLC
    press(11)
    wait_for(lambda: any(a["reason"] == "which_part" for a in rig.events("dio.action")))
    press(12)
    wait_for(lambda: rig.prod.store.counters("TP2").lot.ok == 1)
    assert rig.prod.store.counters("TP1").lot.ok == 0


def test_position_functions_need_their_position() -> None:
    for bad in (
        {"inputs": [{"bit": 1, "function": "position_present"}]},
        {"outputs": [{"bit": 1, "function": "position_ok"}]},
        {"inputs": [{**SENSORS[0], "bit": 4}, SENSORS[0]]},
    ):
        with pytest.raises(ValidationError, match="position"):
            DioFunctions.model_validate(bad)


# -- around it ---------------------------------------------------------------------------------------
def test_training_pictures_of_every_position(rig: Rig) -> None:
    c = rig.client
    settings = c.get("/api/acquisition").json()["settings"]
    c.put("/api/acquisition/settings", json={**settings, "source": "layout"})
    assert c.post("/api/acquisition/capture").status_code == 409  # no layout is selected
    rig.create(pos("TP1"), pos("TP2", y=100))
    assert rig.prod.wait_idle()
    files = c.post("/api/acquisition/capture").json()["files"]
    assert [f.split("_", 3)[3] for f in files] == ["P1_TP1.png", "P2_TP2.png"]
    assert rig.rows() == []


def test_the_time_of_a_press_counts_once() -> None:
    t = [datetime(2026, 12, 22, 9, 0, 0), datetime(2026, 12, 22, 9, 1, 0)]
    rows = [
        Insp(ts, rid, rid, "OK", None, 1.0, f"press{n}") for n, ts in enumerate(t) for rid in ("A", "A", "B")
    ]
    s = summarize(
        rows,
        day=t[0].date(),
        now=datetime(2026, 12, 22, 9, 5),
        idle_gap_s=600,
        is_daily_check=lambda rid: False,
        reason_text=lambda code: {},
        part_name=lambda rid: {},
    )
    assert s["active_s"] == 60 and s["total"] == 6
    assert {p["recipe_id"]: p["active_s"] for p in s["parts"]} == {"A": 60, "B": 60}


def test_live_view_of_a_position(rig: Rig) -> None:
    from aikensa.api.routes.production import _live_plan

    rig.create(pos(), pos(y=100, x=40))
    state = type("S", (), {"runtime": rig.rt})()
    _, own, _ = _live_plan(state, "TP1", None, 1000, 1000)
    profile, plane, _ = _live_plan(state, "TP1", None, 1000, 1000, 2)
    assert profile == "default" and plane[1] == own[1]
    assert (plane[0][0][2] - own[0][0][2], plane[0][1][2] - own[0][1][2]) == (-40, -100)
    with pytest.raises(KeyError):
        _live_plan(state, "TP1", None, 1000, 1000, 3)


def test_live_view_waits_while_an_inspection_runs(rig: Rig) -> None:
    """One stream per position: they must not take the time of the inspection."""
    rig.create(pos())
    assert rig.prod.wait_idle()
    merged: list[str] = []
    rig.rt.calibration.merge = lambda name, *a, **k: merged.append(name) or (rig.canvas, [])
    with rig.client.websocket_connect("/ws/production/live?part=TP1&position=1&fps=15"):
        wait_for(lambda: len(merged) > 2)
        rig.prod.state = "busy"
        time.sleep(0.2)
        n = len(merged)
        time.sleep(0.4)
        assert len(merged) == n
        rig.prod.state = "ready"
        wait_for(lambda: len(merged) > n)


def test_warm_up_prepares_the_camera_sets_of_the_positions(rig: Rig) -> None:
    rig.create(pos())
    assert rig.prod.wait_idle()
    merged: list[str] = []
    rig.rt.calibration.merge = lambda name, *a, **k: merged.append(name) or (rig.canvas, [])
    positions = [p.model_copy(update={"camera_set": "rear"}) for p in rig.prod.layout.positions]
    rig.prod.layout = rig.prod.layout.model_copy(update={"positions": positions})
    rig.prod._warm("TP1")
    assert merged == ["rear"]


def test_arrangement_on_the_screen(rig: Rig) -> None:
    """縦 / 横 / グリッド: positions side by side on 検査 (a switched off one takes no place)."""
    lid = rig.create(pos(), pos(y=100), pos(y=200), pos(y=300, enabled=False))
    row = rig.client.get("/api/layouts").json()["layouts"][0]["layout"]
    assert row["arrangement"] == "vertical"
    for change, columns in (
        ({"arrangement": "vertical", "columns": 4}, 1),
        ({"arrangement": "horizontal"}, 3),
        ({"arrangement": "grid", "columns": 2}, 2),
        ({"arrangement": "grid", "columns": 8}, 3),
    ):
        r = rig.client.put(f"/api/layouts/{lid}", json={**row, **change})
        assert r.status_code == 200, r.text
        assert rig.client.get("/api/production").json()["layout"]["columns"] == columns
    assert rig.client.put(f"/api/layouts/{lid}", json={**row, "arrangement": "circle"}).status_code == 422


def test_timer_of_a_layout(rig: Rig) -> None:
    """The layout's own 検査タイマー, not one of its parts'; none when it is not switched on."""
    lid = rig.create(pos(), pos(y=100), timer={"enabled": True, "seconds": 45})
    got = rig.client.get("/api/production").json()["timer"]
    assert got["seconds"] == 45 and got["state"] == "running"
    row = rig.client.get("/api/layouts").json()["layouts"][0]["layout"]
    assert rig.client.put(f"/api/layouts/{lid}", json={**row, "timer": None}).status_code == 200
    assert rig.client.get("/api/production").json()["timer"] is None


# -- agents and あい-ちゃん with a layout ---------------------------------------------------------------
def ask(rig: Rig, name: str, **args: Any) -> Any:
    """What a command answers (O commands: their plan, before はい)."""
    state = rig.client.app.state.aikensa  # type: ignore[attr-defined]
    cmd = COMMANDS[name]
    return cmd.fn(Ctx(state, Caller("test"), state.assistant), cmd.inputs.model_validate(args))


def test_commands_with_a_layout(rig: Rig) -> None:
    """The prompt on the screen is confirmed, not the last result's; the card names the layout."""
    rig.create(pos("TP1"), pos("TP1", y=100), pos("TP1", y=200))
    rig.paint(GOOD_PART, GOOD_PART, BAD_PART)  # 拘束 at position 2, the last result is NG
    s = rig.press()
    assert s["prompt"]["position"] == 2 and s["last"]["prompt"] is None
    assert ask(rig, "confirm_prompt").run() == {"confirmed": "bundle", "result_id": s["prompt_open"]}
    assert rig.client.get("/api/production").json()["prompt_open"] is None
    with pytest.raises(CommandError, match="no bundle"):
        ask(rig, "confirm_prompt")

    plan = ask(rig, "press_inspect")
    assert isinstance(plan, Plan) and "五個並び" in plan.text["ja"] and "Five in a row" in plan.text["en"]
    rig.create(pos("TP1", empty="skip"), pos("TP1", y=100, empty="skip"))
    rig.paint(NOTHING, NOTHING)
    with pytest.raises(CommandError, match="no part was found at any position"):
        ask(rig, "press_inspect").run()


def test_each_part_of_a_layout_has_its_own_ppms_for_agents(rig: Rig) -> None:
    """A common PPMS would be reported as entered and never stored."""
    rig.create(pos("TP1"), pos("TP2", y=100))
    assert rig.client.put("/api/production/ppms", json={"part": "TP1", "ppms": "LOT-1"}).status_code == 200
    with pytest.raises(CommandError, match="its own PPMS"):
        ask(rig, "set_ppms", value="LOT-9")
    s = ask(rig, "get_inspection_state")
    assert "ppms" not in s and "counts" not in s
    assert s["layout"]["ppms"] == {"TP1": "LOT-1", "TP2": None}

    rig.paint(GOOD_PART, BAD_PART)
    rig.press()
    told = Chat(rig.client.app.state.aikensa, 100, 100).station_state("inspection", "ja")  # type: ignore[attr-defined]
    assert "part" not in told and "ppms" not in told and "inspected_today_this_part" not in told
    assert told["inspection_layout"]["name"] == "五個並び"
    assert told["inspection_layout"]["last_result_of_each_position"] == {"P1": "OK", "P2": "NG"}
    assert [p["ppms"] for p in told["parts"]] == ["LOT-1", "not entered"]

    rig.create(pos("TP1"), pos("TP1", y=100))  # one part number: as without a layout
    assert ask(rig, "get_inspection_state")["ppms"] == "LOT-A"
    assert ask(rig, "set_ppms", value="LOT-9").run() == {"old": "LOT-A", "new": "LOT-9"}


def test_plc_address_stays_hidden_from_agents(rig: Rig) -> None:
    state = rig.client.app.state.aikensa  # type: ignore[attr-defined]
    for io in (
        ModbusIoConfig(driver="modbus", host="10.1.2.3"),
        SlmpIoConfig(driver="slmp", host="10.1.2.3", port=5007, input_range=SlmpRange(start="M100")),
    ):
        state.runtime.config = state.runtime.config.model_copy(update={"io": io})
        assert state.assistant.redact("PLC 10.1.2.3:502: timed out") == "PLC [hidden]:502: timed out"
