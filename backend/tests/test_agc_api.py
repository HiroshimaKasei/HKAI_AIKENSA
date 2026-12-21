"""AGC station end to end (branch agc): station file with ``agc:``, the runtime starts the Modbus server
and the cycle, the routes of the 検査 screen, 設定 → AGC, the I/O page's registers and the virtual PLC."""

from __future__ import annotations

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
    parts = legacy_parts(LEGACY)
    reg = ModelRegistry(tmp_path / "data" / "models")
    dummy = tmp_path / "dummy.pt"
    for p in parts:
        save_part(tmp_path / "data" / "agc" / "parts" / f"{p.id}.yaml", p)
        for ref in p.models.values():
            dummy.write_bytes(ref.alias.encode())  # one file per alias (the registry keys by SHA-256)
            reg.add(dummy, ref.alias)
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


def test_screen_inspection_and_manual_part(agc: tuple[TestClient, Any]) -> None:
    client, rt = agc
    assert client.post("/api/agc/inspect", json={"phase": "set"}).status_code == 409  # no part yet
    assert client.put("/api/agc/manual-part", json={"part_id": "NOPE"}).status_code == 404
    assert client.put("/api/agc/manual-part", json={"part_id": "AGC_J30RH"}).status_code == 204
    _wait(lambda: rt.agc.controller.part is not None)
    assert client.post("/api/agc/inspect", json={"phase": "set"}).status_code == 202
    s = _wait(lambda: (lambda j: j if "set" in j["last"] else None)(client.get("/api/agc/status").json()))
    assert s["last"]["set"]["source"] == "ui" and s["manual_part"] == "AGC_J30RH"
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
    client.put("/api/agc/manual-part", json={"part_id": "AGC_J30RH"})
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
