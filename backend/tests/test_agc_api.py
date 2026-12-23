"""AGC station end to end (branch agc): station file with ``agc:``, the runtime starts the Modbus server
and the cycle, the routes of the 検査 screen, 設定 → AGC, the I/O page's registers and the virtual PLC."""

from __future__ import annotations

import json
import shutil
import socket
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from aikensa.agc.legacy import legacy_parts
from aikensa.agc.parts import save_part
from aikensa.agc.registers import load_register_map
from aikensa.core.settings import Settings
from aikensa.engine.types import Detection
from aikensa.inference.backend import ClassProbs, FakeBackend, PoseInstance
from aikensa.inference.registry import ModelRegistry

REPO = Path(__file__).resolve().parents[2]
LEGACY = Path(__file__).parent / "fixtures" / "agc_legacy"
MAP = load_register_map(REPO / "config" / "agc" / "registers.yaml")
R, W = MAP.read, MAP.write


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _pose(cls: int, x: float) -> PoseInstance:
    return PoseInstance(Detection(x - 5, 45, x + 5, 55, cls, str(cls), 0.9, x, 50), np.array([[x, 50, 0.9]]))


STATION = """\
id: agctest
name: AGC テスト
cameras:
  - id: cam1
    driver: synthetic
    resolution: [3072, 2048]
    fps: 10
  - id: cam2
    driver: synthetic
    resolution: [320, 240]
    fps: 5
io:
  driver: sim
  poll_interval_ms: 20
agc:
  camera: cam1
  tape_camera: cam2
  plc_host: 127.0.0.1
  plc_port: {port}
  pause_ms: 0
  virtual_plc: {virtual}
mysql:
  enabled: false
"""


def _home(tmp_path: Path, virtual: bool = True) -> Path:
    stations = tmp_path / "config" / "stations"
    stations.mkdir(parents=True)
    (stations / "agctest.yaml").write_text(
        STATION.format(port=_free_port(), virtual=str(virtual).lower()), encoding="utf-8"
    )
    (tmp_path / "config" / "agc").mkdir()
    (tmp_path / "config" / "agc" / "registers.yaml").write_bytes(
        (REPO / "config/agc/registers.yaml").read_bytes()
    )
    shutil.copytree(REPO / "config" / "builtin_parts", tmp_path / "config" / "builtin_parts")
    shutil.copy2(REPO / "config" / "reasons.yaml", tmp_path / "config")
    parts = legacy_parts(LEGACY)
    reg = ModelRegistry(tmp_path / "data" / "models")
    dummy = tmp_path / "dummy.pt"
    for p in parts:
        save_part(tmp_path / "data" / "agc" / "parts" / f"{p.id}.yaml", p)
        for ref in p.models.values():
            dummy.write_bytes(ref.alias.encode())  # one file per alias (the registry keys by SHA-256)
            sha = reg.add(dummy, ref.alias).sha256
            names = {"exist": ["ari", "nashi"], "tray": [f"m_{i}" for i in range(8)]}
            info = {"task": ref.task, "names": dict(enumerate(names.get(ref.alias[4:-8], ["0", "1"])))}
            (tmp_path / "data" / "models" / "info").mkdir(exist_ok=True)
            (tmp_path / "data" / "models" / "info" / f"{sha}.json").write_text(json.dumps(info))
    return tmp_path


@pytest.fixture
def agc(tmp_path: Path) -> Iterator[tuple[TestClient, Any]]:
    from aikensa.api.app import create_app

    home = _home(tmp_path)
    app = create_app(Settings(station="agctest", home=home), configure_logging=False)
    with TestClient(app) as client:
        rt = app.state.aikensa.runtime
        rt.inspector._backend = FakeBackend(
            poses={k: [_pose(0, 100), _pose(1, 120)] for k in ("set_left", "tape_left")},
            classes={"exist": lambda imgs, **kw: [ClassProbs(["ari", "nashi"], [0.9, 0.1])] * len(imgs)},
        )
        for _ in range(100):  # the Modbus server and the first frame
            if rt.agc.server.listening and rt.frame("cam1", fresh=False) is not None:
                break
            time.sleep(0.05)
        yield client, rt


def _wait(fn: Any, timeout: float = 10.0) -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError("timed out")


def test_status_says_agc_and_the_plc_drives_a_tray(agc: tuple[TestClient, Any]) -> None:
    client, rt = agc
    st = client.get("/api/status").json()
    assert st["agc"] == {"plc_connected": False, "listening": True, "part": None}
    s = client.get("/api/agc/status").json()
    assert [p["id"] for p in s["parts"]] == ["AGC_J30LH", "AGC_J30RH", "AGC_J59JLH", "AGC_J59JRH"]
    assert s["camera"] == "cam1" and s["tape_camera"] == "cam2" and s["virtual_plc"]

    lot = [0x5349, 0x4B53, 0x2C47]  # "ISSKG,"
    words = {R.lot_ascii[0] + i: w for i, w in enumerate(lot)}
    words |= {R.lot_front: 33937, R.serial_front: 41065, R.serial_back: 1, R.part_number: 4}
    assert client.post("/api/agc/virtual-plc", json={"words": words}).status_code == 204
    assert client.post("/api/agc/virtual-plc", json={"words": {R.instruction: 1}}).status_code == 204
    _wait(lambda: rt.agc.bank.read(W.state) == [1])
    assert rt.agc.bank.read(W.set_ok) == [0b11111]
    client.post("/api/agc/virtual-plc", json={"words": {R.instruction: 2}})
    _wait(lambda: rt.agc.bank.read(W.state) == [2])

    def tape_done() -> dict[str, Any] | None:
        j = client.get("/api/agc/status").json()
        return j if "tape" in j["last"] else None

    s = _wait(tape_done)
    assert s["counters"]["lot_counts"] == {"ok": 5, "ng": 0}
    assert s["part"]["id"] == "AGC_J30LH" and s["lot"] == "ISSKG,0000033937" and s["serial"] == "0000141065"
    assert s["statuses"] == ["tape_ok"] * 5 and s["last"]["tape"]["jpegs"] == 5
    assert s["counters"]["today_total"] == 5
    r = client.get("/api/agc/strips/1.jpg?source=tape")
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    live = client.get("/api/agc/strips/1.jpg")
    assert live.status_code == 200, live.text  # live
    assert client.get("/api/agc/strips/9.jpg").status_code == 404
    runs = client.get("/api/agc/runs").json()
    assert [r["phase"] for r in runs] == ["tape", "set"]

    c = client.post("/api/agc/counters", json={"ok_delta": -1, "ng_delta": 10}).json()
    assert c["lot_counts"] == {"ok": 4, "ng": 10}
    c = client.post("/api/agc/counters/reset").json()
    assert c["lot_counts"] == {"ok": 0, "ng": 0} and c["today"] == {"ok": 4, "ng": 10}

    regs = client.get("/api/agc/registers").json()
    assert regs["decoded"]["lot"] == "ISSKG,0000033937" and regs["write"]["state"] == 2
    bad = client.post("/api/agc/virtual-plc", json={"words": {W.state: 1}})
    assert bad.status_code == 422  # a word AIKENSA writes


def test_screen_inspection_and_the_plcs_part(agc: tuple[TestClient, Any]) -> None:
    client, rt = agc
    assert client.post("/api/agc/inspect", json={"phase": "set"}).status_code == 409  # no part yet
    assert client.put("/api/agc/manual-part", json={"part_id": "AGC_J30RH"}).status_code in (404, 405)
    client.post("/api/agc/virtual-plc/fields", json={"part_number": 3})  # the PLC chooses the part
    _wait(lambda: rt.agc.controller.part is not None)
    assert rt.agc.controller.part.id == "AGC_J30RH"
    assert client.post("/api/agc/inspect", json={"phase": "set"}).status_code == 202
    s = _wait(lambda: (lambda j: j if "set" in j["last"] else None)(client.get("/api/agc/status").json()))
    assert s["last"]["set"]["source"] == "ui" and "manual_part" not in s
    assert rt.agc.bank.read(W.state) == [0]  # never written to the PLC
    assert s["lot"] == "0000000000"  # nothing from the PLC yet: the legacy showed the same


def test_settings_page_values(agc: tuple[TestClient, Any], tmp_path: Path) -> None:
    client, rt = agc
    s = client.get("/api/agc/settings").json()
    assert s["values"]["plc_host"] == "127.0.0.1" and s["local"] == [] and s["server"]["listening"]
    assert [c["id"] for c in s["cameras"]] == ["cam1", "cam2"]
    port = _free_port()
    s = client.put(
        "/api/agc/settings",
        json={
            "plc_port": port,
            "allow_shutdown": True,
            "pause_ms": 300,
            "tape_camera": "",
            "mysql_database": "agc_test",
        },
    ).json()
    assert s["values"]["plc_port"] == port and s["values"]["tape_camera"] is None
    assert sorted(s["local"]) == ["allow_shutdown", "mysql_database", "pause_ms", "plc_port", "tape_camera"]
    assert rt.agc.controller.pause_s == 0.3 and rt.agc.hooks.on_shutdown is not None
    assert _wait(lambda: rt.agc.server.listening and rt.agc.server.port == port)
    assert (tmp_path / "data" / "settings" / "agctest" / "agc.yaml").is_file()
    assert client.get("/api/settings/mysql").json()["database"] == "agc_test"
    s = client.put("/api/agc/settings", json={"plc_port": None, "tape_camera": None}).json()  # back
    assert s["values"]["plc_port"] == s["station"]["plc_port"] and s["values"]["tape_camera"] == "cam2"
    assert client.put("/api/agc/settings", json={"camera": "cam9"}).status_code == 422
    assert client.put("/api/agc/settings", json={"tape_camera": "cam1"}).status_code == 422


def test_virtual_plc_only_where_allowed(tmp_path: Path) -> None:
    from aikensa.api.app import create_app

    home = _home(tmp_path, virtual=False)
    app = create_app(Settings(station="agctest", home=home), configure_logging=False)
    with TestClient(app) as client:
        r = client.post("/api/agc/virtual-plc", json={"words": {R.instruction: 1}})
        assert r.status_code == 403


def test_not_an_agc_station(client: TestClient) -> None:
    assert client.get("/api/status").json()["agc"] is None
    assert client.get("/api/agc/status").status_code == 404


def test_dio_on_off_and_outputs(agc: tuple[TestClient, Any]) -> None:
    client, rt = agc
    s = client.get("/api/settings/io").json()
    assert s["dio"] is False and s["station_dio"] is False and s["outputs"]["ok"] is None
    assert client.put("/api/settings/io/dio", json={"enabled": True}).status_code == 422  # no address
    port = _free_port()  # nothing listens: the DIO is used but not connected
    s = client.put("/api/settings/io/dio", json={"enabled": True, "host": "127.0.0.1", "port": port}).json()
    assert s["dio"] and s["dio_local"] and s["driver"] == "sio" and s["port"] == port
    s = client.put("/api/settings/io/dio", json={"enabled": False}).json()
    assert not s["dio"] and s["driver"] == "sim"
    assert client.put("/api/settings/io/outputs", json={"outputs": {"ok": 0, "ng": 0}}).status_code == 422
    assert client.put("/api/settings/io/outputs", json={"outputs": {"ok": 99}}).status_code == 422
    s = client.put(
        "/api/settings/io/outputs", json={"outputs": {"ok": 0, "ng": 1, "busy": 2, "error": 3}}
    ).json()
    assert s["outputs"] == {"ok": 0, "ng": 1, "busy": 2, "error": 3} and s["outputs_local"]

    # a tray from the screen: OK on bit 0, busy off again
    client.post("/api/agc/virtual-plc/fields", json={"part_number": 3})
    _wait(lambda: rt.agc.controller.part is not None)
    client.post("/api/agc/inspect", json={"phase": "set"})
    _wait(lambda: "set" in client.get("/api/agc/status").json()["last"])
    outs = _wait(lambda: (lambda o: o if o[0] else None)(rt.io.status.outputs))
    assert outs[:4] == [True, False, False, False]
    # the button input does not start anything on an AGC station
    _, accepted, why = rt.trigger("io")
    assert not accepted and why == "agc"
    s = client.put("/api/settings/io/outputs", json={"outputs": None}).json()
    assert s["outputs"]["ok"] is None and not s["outputs_local"]
    _wait(lambda: rt.io.status.outputs[0] is False)  # switched off with its old meaning


def test_virtual_plc_fields_results_pictures_and_markers(agc: tuple[TestClient, Any]) -> None:
    client, rt = agc
    fields = {"part_number": 4, "lot": "ISSKG,0000033937", "serial": "0000141065"}
    assert client.post("/api/agc/virtual-plc/fields", json=fields).status_code == 204
    regs = client.get("/api/agc/registers").json()["decoded"]
    assert regs["lot"] == "ISSKG,0000033937" and regs["serial"] == "0000141065" and regs["part_number"] == 4
    assert client.post("/api/agc/virtual-plc/fields", json={"lot": "X" * 17}).status_code == 422
    client.post("/api/agc/virtual-plc/fields", json={"instruction": 1})
    _wait(lambda: rt.agc.bank.read(W.state) == [1])
    s = _wait(lambda: (lambda j: j if "set" in j["last"] else None)(client.get("/api/agc/status").json()))
    assert s["last"]["set"]["markers"] == 2
    for side in ("left", "right"):
        r = client.get(f"/api/agc/markers/{side}.jpg?source=set")
        assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    assert client.get("/api/agc/markers/left.jpg").status_code == 200  # live

    # an inspection from the screen's button
    client.post("/api/agc/inspect", json={"phase": "tape"})
    _wait(lambda: len(client.get("/api/agc/results").json()) == 2)
    rows = client.get("/api/agc/results").json()
    assert [(r["phase"], r["trigger"]) for r in rows] == [("tape", "ui"), ("set", "plc")]
    assert [r["phase"] for r in client.get("/api/agc/results?trigger=ui").json()] == ["tape"]
    assert client.get("/api/agc/results?verdict=ng").json() == []
    assert len(client.get("/api/agc/results?verdict=ok&text=33937").json()) == 2
    assert client.get(f"/api/agc/results?before_id={rows[0]['id']}").json()[0]["id"] == rows[1]["id"]
    csv_text = client.get("/api/agc/results.csv").content.decode("utf-8-sig")
    assert csv_text.splitlines()[0].startswith("id,ts,part_id") and len(csv_text.splitlines()) == 3
    for kind in ("nama", "kekka"):
        r = client.get(f"/api/agc/results/{rows[1]['id']}/images/1.jpg?kind={kind}")
        assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    assert client.get(f"/api/agc/results/{rows[1]['id']}/images/9.jpg").status_code == 404


def test_employee_number_goes_with_the_tape_counts(agc: tuple[TestClient, Any]) -> None:
    """The 社員番号 entered on 検査 is stored with every run and goes to MySQL as kensainName (the legacy
    left it empty)."""
    client, rt = agc
    assert (
        client.put("/api/production/operator", json={"inspector_id": "1234", "ppms": ""}).status_code == 200
    )
    fields = {"part_number": 3, "lot": "ISSKG,0000033937", "serial": "0000141066"}
    client.post("/api/agc/virtual-plc/fields", json=fields)
    client.post("/api/agc/virtual-plc/fields", json={"instruction": 2})
    _wait(lambda: rt.agc.bank.read(W.state) == [2])
    _wait(lambda: client.get("/api/agc/results").json() or None)
    run = client.get("/api/agc/results").json()[0]
    assert run["phase"] == "tape" and run["inspector"] == "1234"
    payloads = [pl for _id, pl in rt.agc.store.pending(10)]
    assert payloads and payloads[-1]["kensainName"] == "1234" and payloads[-1]["partName"] == 7
    csv_text = client.get("/api/agc/results.csv").content.decode("utf-8-sig")
    assert "1234" in csv_text.splitlines()[1]


def test_part_editor_save_test_restore(agc: tuple[TestClient, Any], tmp_path: Path) -> None:
    client, rt = agc
    p = client.get("/api/agc/parts/AGC_J30RH").json()
    assert p["id"] == "AGC_J30RH" and len(p["positions"]) == 5
    assert client.get("/api/agc/parts/NOPE").status_code == 404
    r = client.get("/api/agc/frame.jpg?width=640")
    assert r.status_code == 200 and int(r.headers["X-Frame-Width"]) == 3072

    # a test with the edited (unsaved) part
    edited = {**p, "set": {**p["set"], "left": {**p["set"]["left"], "dx_range": [100.0, 200.0]}}}
    t = client.post("/api/agc/parts/test", json={"part": edited, "phase": "set"}).json()
    assert len(t["strips"]) == 5 and len(t["markers"]) == 2
    assert t["result"]["ng"] == 5  # Δx 20 is outside 100..200 now
    assert client.post("/api/agc/parts/test", json={"part": {"id": "x"}}).status_code == 422

    # save: checked, the old file kept, the selected part follows
    client.post("/api/agc/virtual-plc/fields", json={"part_number": 3})
    _wait(lambda: rt.agc.controller.part is not None)
    assert client.put("/api/agc/parts/AGC_J30RH", json={**edited, "id": "OTHER"}).status_code == 422
    other = client.get("/api/agc/parts/AGC_J30LH").json()
    assert (
        client.put("/api/agc/parts/AGC_J30RH", json={**edited, "plc_code": other["plc_code"]}).status_code
        == 422
    )
    saved = client.put("/api/agc/parts/AGC_J30RH", json=edited).json()
    assert saved["set"]["left"]["dx_range"] == [100.0, 200.0]
    _wait(lambda: rt.agc.controller.part.set.left.dx_range == (100.0, 200.0))
    hist = client.get("/api/agc/parts/AGC_J30RH/history").json()
    assert len(hist) == 1
    back = client.post(f"/api/agc/parts/AGC_J30RH/history/{hist[0]}/restore").json()
    assert back["set"]["left"]["dx_range"] == p["set"]["left"]["dx_range"]
    assert client.post("/api/agc/parts/AGC_J30RH/history/../restore").status_code == 404


def test_setup_checklist_of_an_agc_station(agc: tuple[TestClient, Any]) -> None:
    """No lens / homography / recipes on the AGC: its own steps (PLC, AGC parts + models, MySQL)."""
    client, _rt = agc
    r = client.get("/api/setup").json()
    steps = {s["key"]: s for s in r["steps"]}
    assert list(steps) == ["pc", "install", "cameras", "plc", "agc_parts", "agc_mysql", "lock"]
    assert steps["plc"]["items"][0]["status"] == "ok"  # listening
    assert steps["plc"]["items"][1]["status"] == "warn"  # no PLC connected in the test
    parts = {i["label"]: i for i in steps["agc_parts"]["items"]}
    assert set(parts) == {"AGC_J30RH", "AGC_J30LH", "AGC_J59JRH", "AGC_J59JLH"}
    assert all(i["status"] == "ok" for i in parts.values())


def test_a_model_that_does_not_fit_is_shown_and_refused(agc: tuple[TestClient, Any], tmp_path: Path) -> None:
    """Not a checkpoint / a detector in a keypoint slot / a copy of a part file: セットアップ says so."""
    client, rt = agc
    part = rt.agc.parts.get("AGC_J30LH")
    reg = rt.inspector.registry

    def link(content: bytes, info: dict[str, Any] | None) -> dict[str, Any]:
        f = tmp_path / "new.pt"
        f.write_bytes(content)
        sha = reg.add(f, part.models["tape_left"].alias).sha256
        if info:
            (tmp_path / "data" / "models" / "info" / f"{sha}.json").write_text(json.dumps(info))
        steps = {s["key"]: s for s in client.get("/api/setup").json()["steps"]}
        return next(i for i in steps["agc_parts"]["items"] if i["label"] == part.id)

    assert link(b"damaged", None)["broken"] == ["tape_left"]
    it = link(b"detector", {"task": "detect", "names": {0: "0", 1: "1"}})
    assert (it["status"], it["broken"], it["missing"]) == ("todo", ["tape_left"], [])
    with pytest.raises(ValueError, match="is a detect model, not pose"):
        rt.agc._models(part)
    link(b"good", {"task": "pose", "names": {0: "1", 1: "0"}})  # the order does not matter
    assert rt.agc._models(part)
    unnamed = part.model_copy(deep=True)
    unnamed.tape.left.classes = None
    with pytest.raises(ValueError, match="does not name the classes of: tape_left"):
        rt.agc._models(unnamed)

    f = rt.agc.parts.folder / "AGC_J30LH.yaml"
    (f.parent / "AGC_J30LH - copy.yaml").write_bytes(f.read_bytes())
    items = {i["label"] for s in client.get("/api/setup").json()["steps"] for i in s["items"]}
    assert "AGC_J30LH - copy.yaml" in items and rt.agc._part_file("AGC_J30LH") == f

    body = client.get("/api/agc/parts/AGC_J30LH").json()
    body["tape"]["center"]["enabled"] = True  # its model is a detector
    r = client.put("/api/agc/parts/AGC_J30LH", json=body)
    assert r.status_code == 422 and "classifier" in r.text


def test_dashboard_counts_the_trays(agc: tuple[TestClient, Any]) -> None:
    """検査数 = the positions of the counted (tape) checks, like 本日合計; NG reasons per position."""
    client, rt = agc
    good, off, lost = [_pose(0, 100), _pose(1, 120)], [_pose(0, 100), _pose(1, 300)], [_pose(0, 100)]
    rt.agc.write_plc_fields({"part_number": 4, "lot": "ISSKG,0000033937", "serial": "0000141065"})
    be = rt.inspector._backend  # a new part runs its models once first (warm-up): 5 strips
    _wait(lambda: sum(c["model"] == "tape_left" for c in be.calls) == 5)
    strips = iter([good, off, lost])
    be.poses["tape_left"] = lambda _img, **_kw: next(strips, good)
    for code in (1, 2):
        rt.agc.write_plc_fields({"instruction": code})
        _wait(lambda c=code: rt.agc.bank.read(W.state) == [c])
    s = _wait(lambda: (x := client.get("/api/production/summary").json())["total"] and x)
    assert (s["total"], s["ok"], s["ng"]) == (5, 3, 2)  # the set check is not counted
    assert {r["code"]: r["count"] for r in s["reasons"]} == {"AGC_LEFT_OFF": 1, "AGC_LEFT_NOT_FOUND": 1}
    assert all(r["text"]["ja"] and r["text"]["en"] for r in s["reasons"])
    assert [(p["recipe_id"], p["name"]["ja"]) for p in s["parts"]] == [("AGC_J30LH", "AG 910931 LH")]
    assert s["running"] and s["avg_ai_ms"] is not None
    assert client.get("/api/agc/status").json()["counters"]["today"] == {"ok": 3, "ng": 2}


def test_nothing_of_the_daily_check_on_the_agc_line(agc: tuple[TestClient, Any]) -> None:
    """The 日常点検 gauge comes with the program: not on this line, so no SAM 2 download for it either."""
    client, rt = agc
    assert list(rt.paths.builtin_parts_dir.rglob("GAUGE_100MM.yaml"))
    assert rt.inspector.library.infos() == [] and rt.sam.missing() == []
    assert client.get("/api/acquisition").json()["settings"]["source"] == "cameras"  # no merged canvas


def test_a_missing_tape_camera_does_not_stop_inspections(agc: tuple[TestClient, Any]) -> None:
    """cam2 is only looked at: the screens say so instead of "no inspection"."""
    _, rt = agc
    rt.cameras["cam1"].stop()
    rt.cameras["cam2"].stop()
    for cid in ("cam1", "cam2"):
        rt.cameras[cid].status.state, rt.cameras[cid].status.last_error = "error", "unplugged"
    got = {p["camera_id"]: p["view_only"] for p in rt.status()["camera_problems"]}
    assert got == {"cam1": False, "cam2": True}


def test_no_quit_and_no_restart_during_a_tray(
    agc: tuple[TestClient, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from aikensa.core import lifecycle

    client, rt = agc
    asked: list[str] = []
    monkeypatch.setattr(lifecycle, "can_quit", lambda: True)
    monkeypatch.setattr(lifecycle, "request_quit", lambda: asked.append("quit"))
    station_pc = TestClient(client.app, client=("127.0.0.1", 50000))
    rt.agc.controller.busy = "set"
    assert station_pc.post("/api/system/quit").status_code == 409 and asked == []
    rt.agc.controller.busy = None
    assert station_pc.post("/api/system/quit").status_code == 200 and asked == ["quit"]


def test_the_cycle_stops_before_the_cameras(
    agc: tuple[TestClient, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tray that is being inspected when AIKENSA ends still gets its picture and its answer."""
    _, rt = agc
    order: list[str] = []
    for name, thing in (("agc", rt.agc), ("cam1", rt.cameras["cam1"])):
        real = thing.stop
        monkeypatch.setattr(thing, "stop", lambda real=real, name=name: (order.append(name), real())[1])
    rt.stop()
    assert order == ["agc", "cam1"]


def test_locked_engineering_leaves_the_line_running(agc: tuple[TestClient, Any]) -> None:
    """設定 → ロック on an AGC machine: the PLC is answered, worker screens work, the rest is refused."""
    client, rt = agc
    station_pc = TestClient(client.app, client=("127.0.0.1", 50000))
    assert station_pc.put("/api/engineering/password", json={"new": "test-pw-1"}).status_code == 200
    step = station_pc.get("/api/setup").json()["steps"][-1]
    assert (step["key"], step["status"]) == ("lock", "ok")
    assert not client.get("/api/engineering").json()["unlocked"]

    rt.agc.write_plc({R.part_number: 4})
    rt.agc.write_plc({R.instruction: 1})
    _wait(lambda: rt.agc.bank.read(W.state) == [1])
    assert rt.agc.bank.read(W.set_ok) == [0b11111]
    rt.agc.write_plc({R.instruction: 0})

    run = _wait(lambda: client.get("/api/agc/results").json())[0]
    assert client.get("/api/agc/results.csv").status_code == 200
    assert client.get(f"/api/agc/results/{run['id']}/images/1.jpg?kind=kekka").status_code != 423
    assert client.get("/api/agc/status").json()["part"]["id"] == run["part_id"]
    assert client.get("/api/agc/strips/1.jpg?source=set").status_code == 200
    assert client.get("/api/agc/markers/left.jpg").status_code != 423
    assert client.post("/api/agc/inspect", json={"phase": "tape"}).status_code == 202
    assert client.put("/api/production/operator", json={"inspector_id": "123", "ppms": ""}).status_code == 200
    assert client.post("/api/agc/counters", json={"ok_delta": 1, "ng_delta": 0}).status_code != 423
    assert client.post("/api/agc/counters/reset").status_code != 423

    part = run["part_id"]
    assert client.get("/api/agc/settings").status_code == 423
    assert client.put("/api/agc/settings", json={"shutdown_enabled": True}).status_code == 423
    assert client.put("/api/settings/io/dio", json={"enabled": True}).status_code == 423
    assert client.put(f"/api/agc/parts/{part}", json={}).status_code == 423
    assert client.post("/api/agc/mysql/prepare").status_code == 423
    assert client.get("/api/agc/registers").status_code == 423
    assert client.post("/api/agc/virtual-plc", json={"words": {R.instruction: 1}}).status_code == 423
