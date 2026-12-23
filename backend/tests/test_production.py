"""Phase 2: results DB, MySQL outbox and the production controller (inspection cycle) through the API.

The camera merge is replaced by a fixed part image (calibration is tested elsewhere) and the models by
FakeBackend; everything after the capture is the real code path.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import types
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.domain.station import MySqlConfig
from aikensa.inference.backend import Detection, FakeBackend
from aikensa.results.mysql_legacy import INSERT_COLUMNS
from aikensa.results.mysql_writer import MySqlCredentials, MySqlWriter, add_columns, is_offline
from aikensa.results.store import InspectionRow, ResultStore
from aikensa.runtime.production import ProductionError

REPO_ROOT = Path(__file__).resolve().parents[2]

PROD_STATION = """\
id: prod
name: 生産テスト
cameras:
  - { id: cam1, driver: synthetic, resolution: [320, 240], fps: 20 }
io:
  driver: sim
  poll_interval_ms: 5
  trigger: { input: 0, debounce_ms: 10 }
  outputs: { ok: 1, ng: 2, busy: 3 }
mysql: { enabled: true }
parts: { enabled: [TP1] }
"""

TEST_PART: dict[str, Any] = {
    "part_number": "TP-1",
    "name": {"ja": "テスト部品", "en": "Test part"},
    "image": {"rect": [0, 0, 200, 60]},
    "mm_per_px": 0.5,
    "models": {"clip": {"file": "clip.pt", "task": "detect"}},
    "spec": {"pitch": [20.0, 20.0], "tol": [0.5, 0.5]},
    "pipeline": [
        {"id": "raw", "step": "detect_yolo", "model": "clip"},
        {"id": "clips", "step": "filter_sort", "source": "raw"},
        {"id": "pitch", "step": "pitch_chain", "chain": "clips"},
        {"id": "pitch_ok", "step": "tolerance_check", "source": "pitch", "spec": "pitch", "tol": "tol"},
    ],
    "verdict": [{"when": "fail(pitch_ok)", "reason": "CLIP_PITCH_NG"}],
    "operator": {"bundle": {"every": 2}, "pack": {"every": 3, "reset_count": True}},
}


def det(cx: float) -> Detection:
    return Detection(cx - 12, 12, cx + 12, 48, 0, "c", 0.9, cx, 30)


GOOD = [det(130), det(50), det(90)]  # 40 px = 20 mm pitches
BAD = [det(130), det(50), det(100)]  # 25 / 15 mm


@pytest.fixture
def prod_home(home: Path) -> Path:
    (home / "config" / "stations" / "prod.yaml").write_text(PROD_STATION, encoding="utf-8")
    d = home / "data" / "parts" / "TEST"
    d.mkdir(parents=True)
    (d / "TP1.yaml").write_text(yaml.safe_dump(TEST_PART, allow_unicode=True), encoding="utf-8")
    for f in ("reasons.yaml", "sounds/sounds.yaml"):
        (home / "config" / f).parent.mkdir(parents=True, exist_ok=True)
        (home / "config" / f).write_text(
            (REPO_ROOT / "config" / f).read_text(encoding="utf-8"), encoding="utf-8"
        )
    (home / "data" / "models").mkdir(parents=True, exist_ok=True)
    (home / "data" / "models" / "clip.pt").write_bytes(b"fake")
    return home


def row(ts: datetime, status: str = "OK", recipe: str = "P") -> InspectionRow:
    return InspectionRow(ts, "s", recipe, "PN", status, None, None, None, "missing", "ui", 1.0, {}, {}, [])  # type: ignore[arg-type]


# -- store --------------------------------------------------------------------------------------
def test_store_counters(tmp_path: Path) -> None:
    st = ResultStore(tmp_path / "db" / "r.sqlite3")
    now = datetime.now()
    st.add_inspection(row(now - timedelta(days=1)))  # yesterday: lot only
    st.add_inspection(row(now))
    st.add_inspection(row(now, "NG"))
    st.add_inspection(row(now, "RECHECK"))  # not NG: counted on its own
    st.add_inspection(row(now, recipe="OTHER"))
    c = st.counters("P")
    assert (c.today.as_pair(), c.lot.as_pair()) == ((1, 1), (2, 1))
    assert (c.today.recheck, c.lot.recheck) == (1, 1)

    st.add_counter_event(now, "s", "P", "reset", outbox={"x": 1})
    st.add_inspection(row(now + timedelta(milliseconds=5)))
    st.add_counter_event(now, "s", "P", "adjust", 5, -1)
    c = st.counters("P")
    assert c.lot.as_pair() == (6, 0)  # clamped at 0
    assert c.today.as_pair() == (7, 0)  # 1 NG - 1 (the RECHECK is not NG)
    tomorrow = st.counters("P", today=(now + timedelta(days=1)).date())
    assert tomorrow.today.as_pair() == (0, 0) and tomorrow.lot.as_pair() == (6, 0)  # the lot goes on

    assert [p for _, p in st.pending()] == [{"x": 1}]
    assert st.outbox_status()["pending"] == 1
    st.mark_sent([oid for oid, _ in st.pending()])
    assert st.pending() == [] and st.outbox_status()["pending"] == 0
    assert st.recent(2, status="NG") == [] or all(r["status"] == "NG" for r in st.recent(2, status="NG"))
    assert st.inspection(1)["trace"] == []  # type: ignore[index]
    st.close()


def test_store_rolls_back_with_outbox(tmp_path: Path) -> None:
    st = ResultStore(tmp_path / "r.sqlite3")
    with pytest.raises(TypeError):
        st.add_inspection(row(datetime.now()), outbox={"bad": object()})  # not JSON: nothing is stored
    assert st.recent() == [] and st.pending() == []


# -- MySQL writer -------------------------------------------------------------------------------
class FakeCursor:
    def __init__(self, conn: FakeConn) -> None:
        self.conn = conn
        self.result: list[tuple[Any, ...]] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        if self.conn.fail:
            raise RuntimeError("server gone")
        if "information_schema.COLUMNS" in sql:
            self.result = [(c,) for c in self.conn.columns]
            return
        if sql.startswith("SELECT VERSION"):
            self.result = [("8.0.36",)]
            return
        self.conn.pending.append((sql, params))

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self.result

    def fetchone(self) -> tuple[Any, ...]:
        return self.result[0]

    def close(self) -> None:
        pass


class FakeConn:
    def __init__(self) -> None:
        self.fail = False
        self.pending: list[tuple[str, tuple[Any, ...]]] = []
        self.committed: list[tuple[str, tuple[Any, ...]]] = []
        self.columns: list[str] = ["id", *INSERT_COLUMNS, "ClipInsertionMachine"]

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def commit(self) -> None:
        self.committed += self.pending
        self.pending = []

    def rollback(self) -> None:
        self.pending = []

    def close(self) -> None:
        pass


def test_mysql_writer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    conn = FakeConn()
    seen: dict[str, Any] = {}

    def connect(**kw: Any) -> FakeConn:
        seen.update(kw)
        return conn

    pkg, mod = types.ModuleType("mysql"), types.ModuleType("mysql.connector")
    mod.connect = connect  # type: ignore[attr-defined]
    pkg.connector = mod  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "mysql", pkg)
    monkeypatch.setitem(sys.modules, "mysql.connector", mod)

    st = ResultStore(tmp_path / "r.sqlite3")
    payload = {c: f"v{i}" for i, c in enumerate(INSERT_COLUMNS)}
    st.add_inspection(row(datetime.now()), outbox=payload)
    w = MySqlWriter(st, MySqlConfig(enabled=True, table="t_x"), MySqlCredentials("h", "u", "pw"))

    conn.fail = True
    with pytest.raises(RuntimeError):
        w.send_pending()
    assert st.outbox_status()["pending"] == 1 and conn.committed == []  # kept for the retry

    conn.fail = False
    assert w.send_pending() == 1
    sql, params = conn.committed[0]
    assert "INSERT INTO t_x" in sql and params == tuple(payload.values())
    assert seen["database"] == "AIKENSAresults" and seen["password"] == "pw"
    assert st.outbox_status()["pending"] == 0 and w.send_pending() == 0

    assert MySqlWriter(st, MySqlConfig(enabled=False), MySqlCredentials("h", "u", None)).status()[
        "state"
    ] == ("disabled")
    off = MySqlWriter(st, MySqlConfig(enabled=True), MySqlCredentials(None, None, None))
    off.start()
    assert off.status()["state"] == "not_configured"

    # machineNo goes along only once the server table has the column
    w.machine_no = 7
    st.add_inspection(row(datetime.now()), outbox=payload)
    assert w.send_pending() == 1
    assert "machineNo" not in conn.committed[-1][0] and len(conn.committed[-1][1]) == len(INSERT_COLUMNS)
    cfg, creds = MySqlConfig(enabled=True, table="t_x"), MySqlCredentials("h", "u", "pw")
    dry = add_columns(cfg, creds)
    assert dry == {"server": "8.0.36", "missing": ["machineNo"], "applied": False,
                   "sql": "ALTER TABLE `t_x` ADD COLUMN `machineNo` INT NULL DEFAULT NULL"}  # fmt: skip
    assert not any("ALTER" in s for s, _ in conn.committed + conn.pending)  # dry run: nothing sent
    assert add_columns(cfg, creds, apply=True)["applied"]
    assert conn.committed[-1][0].startswith("ALTER TABLE `t_x` ADD COLUMN `machineNo`")
    conn.columns.append("machineNo")
    assert add_columns(cfg, creds) == {"server": "8.0.36", "missing": [], "sql": None, "applied": False}
    w._close()  # a new connection reads the columns again
    st.add_inspection(row(datetime.now()), outbox=payload)
    assert w.send_pending() == 1
    sql, params = conn.committed[-1]
    assert sql.endswith("PPMS, machineNo) VALUES (" + ", ".join(["%s"] * 15) + ")") and params[-1] == 7
    w.machine_no = None
    st.add_inspection(row(datetime.now()), outbox=payload)
    assert w.send_pending() == 1 and conn.committed[-1][1][-1] is None  # no number on this PC: NULL


# -- production cycle through the API ------------------------------------------------------------
def wait_for(cond: Any, timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def test_production_cycle(prod_home: Path) -> None:
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    dets = {"clip": GOOD}
    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        rt = app.state.aikensa.runtime
        rt.inspector._backend = FakeBackend(detections={"clip": lambda img, **kw: list(dets["clip"])})
        prod = rt.production
        prod._capture = lambda recipe, part: np.zeros((60, 200, 3), np.uint8)
        sim = rt.sim_io

        s = client.get("/api/production").json()
        assert s["state"] == "no_part" and s["mysql"]["state"] == "not_configured"
        assert client.post("/api/production/trigger").json() == {"accepted": False, "reason": "no_part"}
        assert [p["id"] for p in client.get("/api/production/parts").json()] == ["TP1"]
        assert client.put("/api/production/part", json={"recipe_id": "NOPE"}).status_code == 409

        s = client.put("/api/production/part", json={"recipe_id": "TP1"}).json()
        assert s["state"] == "ready" and s["part"]["bundle_every"] == 2 and s["part"]["pack_every"] == 3
        # no 検査員 number: refused, nothing inspected (every result must say who inspected it)
        no_one = client.post("/api/production/trigger").json()
        assert no_one == {"accepted": False, "reason": "no_inspector"} and rt.results.recent() == []
        # PPMS is optional (user 2026-12-09: it may not be available): every press below runs without it
        s = client.put("/api/production/operator", json={"inspector_id": " 123 ", "ppms": ""}).json()
        assert s["operator"] == {"inspector_id": "123", "ppms": None, "input_status": "no_ppms"}

        def inspect() -> dict[str, Any]:
            assert client.post("/api/production/trigger").json()["accepted"]
            assert prod.wait_idle()
            return client.get("/api/production").json()["last"]  # type: ignore[no-any-return]

        last = inspect()
        assert last["status"] == "OK" and last["measurements"]["values"] == [20.0, 20.0]
        assert last["counters"]["lot"] == {"ok": 1, "ng": 0, "recheck": 0} and last["prompt"] is None
        assert last["sound"] == "positive_interface.wav"
        assert client.get("/api/production/last.jpg").content[:2] == b"\xff\xd8"
        wait_for(lambda: sim.outputs[1] and not sim.outputs[2] and not sim.outputs[3])

        last = inspect()
        assert (
            last["prompt"]["kind"] == "bundle"
            and last["prompt"]["sound"] == "mixkit-bell-notification-933.wav"
        )

        dets["clip"] = BAD
        last = inspect()
        assert last["status"] == "NG" and last["reason"] == "CLIP_PITCH_NG" and last["prompt"] is None
        assert last["counters"]["lot"] == {"ok": 2, "ng": 1, "recheck": 0}
        wait_for(lambda: sim.outputs[2] and not sim.outputs[1])

        dets["clip"] = GOOD
        last = inspect()
        assert last["prompt"]["kind"] == "pack"  # 3 OK: pack wins over bundle
        assert client.get("/api/production").json()["counters"]["lot"] == {
            "ok": 0,
            "ng": 0,
            "recheck": 0,
        }  # reset_count
        assert client.get("/api/production").json()["counters"]["today"] == {"ok": 3, "ng": 1, "recheck": 0}

        assert client.post("/api/production/counters", json={"action": "adjust", "ok_delta": 10}).json()[
            "lot"
        ] == {"ok": 10, "ng": 0, "recheck": 0}
        c = client.post("/api/production/counters", json={"action": "adjust", "ok_delta": -50}).json()
        assert c["lot"] == {"ok": 0, "ng": 0, "recheck": 0} and c["today"] == {"ok": 3, "ng": 1, "recheck": 0}
        assert (
            client.post("/api/production/counters", json={"action": "adjust", "ok_delta": -1}).status_code
            == 409
        )
        c = client.post("/api/production/counters", json={"action": "reset"}).json()
        assert c["lot"] == {"ok": 0, "ng": 0, "recheck": 0}

        # results DB + images
        rows = client.get("/api/results").json()
        assert [r["status"] for r in rows] == ["OK", "NG", "OK", "OK"]
        assert rows[0]["inspector_id"] == "123" and rows[0]["input_status"] == "no_ppms"
        assert client.get("/api/results", params={"status": "NG"}).json()[0]["reason"] == "CLIP_PITCH_NG"
        detail = client.get(f"/api/results/{rows[1]['id']}").json()
        assert [t["id"] for t in detail["trace"]] == ["raw", "clips", "pitch", "pitch_ok"]
        assert detail["models"]["clip"]
        for kind in ("nama", "kekka"):
            r = client.get(f"/api/results/{rows[0]['id']}/{kind}.jpg")
            assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
        first = client.get(f"/api/results/{rows[0]['id']}").json()
        assert first["image_raw_exists"] and first["image_result_exists"]
        # an image deleted after the retention days: the row stays, the page is told the file is gone
        (rt.images_root / first["image_result"]).unlink()
        gone = client.get(f"/api/results/{rows[0]['id']}").json()
        assert gone["image_raw_exists"] and not gone["image_result_exists"]
        assert client.get(f"/api/results/{rows[0]['id']}/kekka.jpg").status_code == 404
        # retention setting (this PC): default 30 days, 0 = keep forever, null = station file
        img = client.get("/api/settings/images").json()
        assert (img["keep_images_days"], img["local"]) == (30, False) and img["usage"]["files"] >= 7
        assert client.put("/api/settings/images", json={"keep_images_days": -1}).status_code == 422
        assert (
            client.put("/api/settings/images", json={"keep_images_days": 0}).json()["keep_images_days"] == 0
        )
        assert not client.put("/api/settings/images", json={}).json()["local"]
        assert client.get("/api/results/999").status_code == 404
        assert client.get(f"/api/results/{rows[0]['id']}/x.jpg").status_code == 404

        # MySQL outbox: 4 inspections, the automatic reset after 梱包, 2 adjustments, the manual reset
        out = [p for _, p in rt.results.pending(100)]
        assert [p["status"] for p in out] == [
            "OK",
            "OK",
            "NG",
            "OK",
            "COUNTERRESET",
            "MANUAL",
            "MANUAL",
            "COUNTERRESET",
        ]
        assert out[0]["kensainName"] == "123" and out[0]["partName"] == "TP-1"
        assert out[0]["numofPart"] == "[1, 0]" and out[2]["NGreason"]
        assert out[4]["currentnumofPart"] == "[0, 0]" and out[5]["currentnumofPart"] == "[10, 0]"
        assert out[6]["currentnumofPart"] == "[0, 0]"
        # deltaTime = seconds since the previous inspection on this machine (first one: 0.0)
        ts = [datetime.fromisoformat(r["ts"]) for r in reversed(rows)]
        assert out[0]["deltaTime"] == 0.0
        for i in (1, 2, 3):
            assert out[i]["deltaTime"] == pytest.approx((ts[i] - ts[i - 1]).total_seconds(), abs=0.002)
            assert out[i]["deltaTime"] > 0
        assert out[4]["deltaTime"] == out[5]["deltaTime"] == 0.0  # counter rows

        # a capture failure stores nothing
        n = len(rows)

        def no_frame(recipe: Any, part: str) -> np.ndarray:
            raise ProductionError("no frame from cam1")

        prod._capture = no_frame
        assert client.post("/api/production/trigger").json()["accepted"]
        assert prod.wait_idle()
        assert len(client.get("/api/results").json()) == n
        assert any(e.type == "production.error" for e in rt.bus.recent(20))
        assert client.get("/api/production").json()["state"] == "ready"

        # a trigger while busy is refused, never queued
        gate = threading.Event()

        def slow(recipe: Any, part: str) -> np.ndarray:
            gate.wait(5)
            return np.zeros((60, 200, 3), np.uint8)

        prod._capture = slow
        assert client.post("/api/production/trigger").json()["accepted"]
        assert client.post("/api/production/trigger").json() == {"accepted": False, "reason": "busy"}
        assert client.put("/api/production/part", json={"recipe_id": None}).status_code == 409
        wait_for(lambda: sim.outputs[3])
        gate.set()
        assert prod.wait_idle()
        assert len(client.get("/api/results").json()) == n + 1

    # the operator's choices survive a restart
    saved = yaml.safe_load((prod_home / "data" / "settings" / "prod" / "production.yaml").read_text("utf-8"))
    assert saved == {"part": "TP1", "inspector_id": "123", "ppms": None}
    app2 = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    s = app2.state.aikensa.runtime.production.status()
    assert s["state"] == "ready" and s["part"]["id"] == "TP1" and s["counters"]["today"]["ok"] == 4


def test_trigger_from_plc_button(prod_home: Path) -> None:
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        rt = app.state.aikensa.runtime
        rt.inspector._backend = FakeBackend(detections={"clip": GOOD})
        rt.production._capture = lambda recipe, part: np.zeros((60, 200, 3), np.uint8)
        client.put("/api/production/part", json={"recipe_id": "TP1"})
        seen: list[dict[str, Any]] = []
        publish = rt.bus.publish

        def spy(kind: str, **data: Any) -> None:
            if kind == "production.rejected":
                seen.append(data)
            publish(kind, **data)

        rt.bus.publish = spy  # type: ignore[method-assign]
        rt.sim_io.pulse_input(0, 60)  # no 検査員 number yet: the press is refused
        wait_for(lambda: any(d.get("reason") == "no_inspector" for d in seen))
        assert rt.results.recent() == []
        client.put("/api/production/operator", json={"inspector_id": "123"})
        time.sleep(0.3)  # the first press is released (a new press needs a new edge)
        rt.sim_io.pulse_input(0, 60)
        wait_for(lambda: len(rt.results.recent()) == 1)
        assert rt.results.recent()[0]["trigger"] == "io"


def test_daily_check_rows_go_to_mysql(prod_home: Path) -> None:
    """A 日常点検 result is stored and queued for MySQL like an inspection (partName dailyTenken_0x)."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    from .test_part_transfer import GAUGE

    gauge = json.loads(json.dumps(GAUGE))
    gauge["models"] = {"gauge": {"file": "clip.pt", "task": "detect"}}
    gauge["variants"]["1_LEFT"]["legacy"] = {
        "app": "AIKENSA23_GO",
        "widget": 21,
        "result_dir": "dailyTenken_01",
    }
    d = prod_home / "data" / "parts" / "DAILY" / "G"
    d.mkdir(parents=True)
    (d / "GAUGE.yaml").write_text(yaml.safe_dump(gauge, allow_unicode=True), encoding="utf-8")
    station = prod_home / "config" / "stations" / "prod.yaml"
    station.write_text(station.read_text(encoding="utf-8").replace("[TP1]", "[TP1, GAUGE]"), encoding="utf-8")
    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        rt = app.state.aikensa.runtime
        gauge_dets = [
            Detection(0, 10, 10, 90, 0, "g", 0.9, 5, 50),
            Detection(190, 10, 200, 90, 0, "g", 0.9, 195, 50),
        ]
        rt.inspector._backend = FakeBackend(detections={"gauge": gauge_dets})
        rt.production._capture = lambda recipe, part: np.zeros((100, 300, 3), np.uint8)
        assert client.put("/api/production/part", json={"recipe_id": "GAUGE/1_LEFT"}).status_code == 200
        # a PPMS entered for production does not belong to a 日常点検 (no lot): never in its row
        client.put("/api/production/operator", json={"inspector_id": "123", "ppms": "LOT-77"})
        assert client.post("/api/production/trigger").json()["accepted"]
        wait_for(lambda: len(rt.results.recent()) == 1)
        ((_, payload),) = rt.results.pending()
        assert payload["partName"] == "dailyTenken_01" and payload["kensainName"] == "123"
        assert payload["PPMS"] != "LOT-77" and rt.results.recent()[0]["ppms"] is None
        assert client.get("/api/production").json()["operator"]["ppms"] == "LOT-77"  # kept for production

        def today() -> Any:
            rows = client.get("/api/daily-check").json()["positions"]
            return next(p["today"] for p in rows if p["recipe_id"] == "GAUGE/1_LEFT")

        assert today() is not None
        (prod_home / "data" / "models" / "clip.pt").write_bytes(b"another model")  # e.g. a model update
        assert today() is None  # measured with another model: the check has to be done again


# -- Settings page: PLC timing, MySQL connection, test partName -----------------------------------
def test_io_timing_setting(prod_home: Path) -> None:
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        t = client.get("/api/settings/io").json()
        assert (t["poll_interval_ms"], t["debounce_ms"], t["min_press_ms"], t["local"]) == (5, 10, 15, False)
        t = client.put("/api/settings/io", json={"poll_interval_ms": 20, "debounce_ms": 150}).json()
        assert (t["poll_interval_ms"], t["debounce_ms"], t["min_press_ms"], t["local"]) == (
            20,
            150,
            170,
            True,
        )
        rt = app.state.aikensa.runtime
        assert rt.io.poll_s == 0.02 and rt.io.debouncer.debounce_s == 0.15  # applied live
        # a 60 ms press is now too short; a 400 ms press still triggers
        before = rt.status()["trigger_count"]
        rt.sim_io.pulse_input(0, 60)
        time.sleep(0.4)
        assert rt.status()["trigger_count"] == before
        rt.sim_io.pulse_input(0, 400)
        wait_for(lambda: rt.status()["trigger_count"] == before + 1)
        assert client.put("/api/settings/io", json={"debounce_ms": -1}).status_code == 422
    # kept after a restart, and null goes back to the station file
    app2 = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app2) as client:
        assert client.get("/api/settings/io").json()["debounce_ms"] == 150
        t = client.put("/api/settings/io", json={}).json()
        assert (t["poll_interval_ms"], t["debounce_ms"], t["local"]) == (5, 10, False)


def test_mysql_settings(prod_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    monkeypatch.setitem(sys.modules, "mysql", None)  # no driver: the sender never connects in this test
    monkeypatch.setitem(sys.modules, "mysql.connector", None)
    st = prod_home / "config" / "stations" / "prod.yaml"
    st.write_text(
        st.read_text("utf-8").replace(
            "mysql: { enabled: true }", "mysql: { enabled: true, part_name_override: ZZTEST }"
        ),
        encoding="utf-8",
    )
    env = Settings(station="prod", home=prod_home, mysql_host="envhost", mysql_user="envuser")
    app = create_app(env, configure_logging=False)
    with TestClient(app) as client:
        m = client.get("/api/settings/mysql").json()
        assert (m["host"], m["user"], m["password_set"]) == ("envhost", "envuser", False)
        assert m["sources"] == {"host": "env", "port": "env", "user": "env", "password": "none"}
        m = client.put(
            "/api/settings/mysql",
            json={"host": " db.local ", "user": "kensa", "password": "s3cret", "port": 3307},
        ).json()
        assert (m["host"], m["user"], m["port"], m["password_set"]) == ("db.local", "kensa", 3307, True)
        assert "s3cret" not in str(m)
        assert m["sources"]["password"] == "settings"
        saved = (prod_home / "data" / "settings" / "mysql.yaml").read_text("utf-8")
        assert "s3cret" not in saved and "dpapi:" in saved  # encrypted on disk
        rt = app.state.aikensa.runtime
        assert rt.mysql.creds.password == "s3cret" and rt.mysql.creds.port == 3307
        # 号機 number of this PC (MySQL machineNo)
        assert m["machine_no"] is None and rt.mysql.machine_no is None
        m = client.put("/api/settings/mysql", json={"machine_no": 3}).json()
        assert m["machine_no"] == 3 and rt.mysql.machine_no == 3 and m["host"] == "db.local"
        assert client.put("/api/settings/mysql", json={"machine_no": -1}).status_code == 422
        # check() without the driver says so (and writes nothing)
        c = client.post("/api/settings/mysql/check", json={}).json()
        assert c["ok"] is False and "not installed" in c["error"]
        # turn it off on this PC only, then follow the station file again
        assert client.put("/api/settings/mysql", json={"enabled": False}).json()["enabled"] is False
        assert rt.config.mysql.enabled is False
        m = client.put("/api/settings/mysql", json={"enabled": None, "password": ""}).json()
        assert m["enabled"] is True and m["password_set"] is False and m["host"] == "db.local"
        # rows of a station with part_name_override never carry the real part name
        prod = rt.production
        prod.select_part("TP1")
        prod.adjust(1, 0, "test")
        payload = json.loads(rt.results._db.execute("SELECT payload FROM outbox").fetchall()[-1][0])
        assert payload["partName"] == "ZZTEST"
    app2 = create_app(env, configure_logging=False)
    assert app2.state.aikensa.runtime.mysql.creds.host == "db.local"  # kept after a restart
    assert app2.state.aikensa.runtime.mysql.machine_no == 3


def test_part_operator_in_part_file(prod_home: Path) -> None:
    """拘束 / 梱包 intervals set on the part page are saved in the part file (0 = off, text and sound kept);
    a value left on this PC from before applies until dropped."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings
    from aikensa.domain.recipe import CountPrompt, OperatorConfig
    from aikensa.domain.sounds import due_prompt

    part_file = prod_home / "data" / "parts" / "TEST" / "TP1.yaml"
    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        o = client.get("/api/parts/TP1/operator").json()
        want = {"every": 2, "reset_count": False, "recipe_every": 2, "recipe_reset_count": False}
        assert o["bundle"] == {**want, "local": False} and o["backups"] == 0
        assert o["pack"]["every"] == 3 and o["pack"]["reset_count"] is True
        o = client.put("/api/parts/TP1/operator", json={"kind": "bundle", "every": 0}).json()
        assert (
            o["bundle"]["every"] is None and o["bundle"]["recipe_every"] is None and not o["bundle"]["local"]
        )
        o = client.put(
            "/api/parts/TP1/operator", json={"kind": "pack", "every": 5, "reset_count": False}
        ).json()
        assert (o["pack"]["every"], o["pack"]["reset_count"], o["pack"]["recipe_every"]) == (5, False, 5)
        assert yaml.safe_load(part_file.read_text(encoding="utf-8"))["operator"] == {
            "bundle": {"every": 0},
            "pack": {"every": 5, "reset_count": False},
        }
        client.put("/api/production/part", json={"recipe_id": "TP1"})
        part = client.get("/api/production").json()["part"]
        assert (part["bundle_every"], part["pack_every"]) == (None, 5)
        # a value left on this PC from before applies; null drops it
        left = prod_home / "data" / "settings" / "prod" / "parts" / "TP1.yaml"
        left.parent.mkdir(parents=True, exist_ok=True)
        left.write_text("schema: 1\noperator: { bundle: { every: 7 } }\n", encoding="utf-8")
        o = client.get("/api/parts/TP1/operator").json()
        assert o["bundle"]["every"] == 7 and o["bundle"]["local"]
        o = client.put("/api/parts/TP1/operator", json={"kind": "bundle", "every": None}).json()
        assert o["bundle"]["every"] is None and not o["bundle"]["local"]
        assert client.put("/api/parts/NOPE/operator", json={"kind": "pack", "every": 1}).status_code == 404
        assert client.post("/api/parts/TP1/nominal/undo").status_code == 200
        assert client.post("/api/parts/TP1/nominal/undo").status_code == 200
        assert yaml.safe_load(part_file.read_text(encoding="utf-8")) == TEST_PART
    # every: 0 = off, never a division by zero
    op = OperatorConfig(bundle=CountPrompt(every=0, text={"ja": "束ねて"}), pack=CountPrompt(every=3))
    assert [due_prompt(op, n) for n in (1, 2, 3)] == [None, None, "pack"]


def test_warm_up_on_select_and_start(prod_home: Path) -> None:
    """Selecting a part, or starting with a remembered part, runs its models once in the background."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    def warmed(rt: Any) -> list[Any]:
        return [e for e in rt.bus.recent(200) if e.type == "production.warmed"]

    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        rt = app.state.aikensa.runtime
        assert warmed(rt) == []
        client.put("/api/production/part", json={"recipe_id": "TP1"})
        wait_for(lambda: len(warmed(rt)) == 1, 30)  # the first warm-up loads the libraries: slow on a busy PC
        assert warmed(rt)[0].data["part"] == "TP1"
        assert rt.results.counters("TP1").today.ok == 0  # nothing stored, no counter changed
    app2 = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app2):
        rt2 = app2.state.aikensa.runtime
        wait_for(lambda: len(warmed(rt2)) == 1)  # remembered part warmed at start


def test_results_history_filters_paging_csv(prod_home: Path) -> None:
    """検査結果 page: newest first, paging back with before_id, day range, text search, CSV export."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        st = app.state.aikensa.runtime.results
        base = datetime(2026, 12, 8, 9, 0, 0)
        for i in range(5):  # 8 Dec: 5 rows, every second one NG
            r = row(base + timedelta(minutes=i), "NG" if i % 2 else "OK", "TP1")
            st.add_inspection(replace(r, inspector_id="10819" if i < 3 else "20001", ppms=f"LOT_{i}"))
        st.add_inspection(replace(row(base + timedelta(days=1), "OK", "TP1"), reason=None))  # 9 Dec

        page1 = client.get("/api/results", params={"limit": 4}).json()
        assert len(page1) == 4 and page1[0]["day"] == "2026-12-09"
        page2 = client.get("/api/results", params={"limit": 4, "before_id": page1[-1]["id"]}).json()
        assert [r["id"] for r in page2] == [page1[-1]["id"] - 1, page1[-1]["id"] - 2]  # the rest, in order
        day8 = {"day_from": "2026-12-08", "day_to": "2026-12-08"}
        assert len(client.get("/api/results", params=day8).json()) == 5
        assert len(client.get("/api/results", params={**day8, "status": "NG"}).json()) == 2
        assert len(client.get("/api/results", params={"q": "2000"}).json()) == 2  # inspector contains
        assert len(client.get("/api/results", params={"q": "lot_4"}).json()) == 1  # PPMS, case ignored
        assert client.get("/api/results", params={"q": "%"}).json() == []  # % is a plain character
        assert client.get("/api/results", params={"day_from": "8 Dec"}).status_code == 422

        r = client.get("/api/results.csv", params={**day8, "status": "NG"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        assert r.content.startswith(b"\xef\xbb\xbf")  # BOM for Excel
        lines = r.content.decode("utf-8-sig").splitlines()
        assert lines[0].startswith("id,time,station,recipe,part_number,status") and len(lines) == 3
        assert ",NG," in lines[1] and "LOT_3" in lines[1]
        assert "aikensa_prod_2026-12-08.csv" in r.headers["content-disposition"]
        # the reason text in the language asked for (Indonesian from config/reasons.yaml)
        st.add_inspection(replace(row(datetime(2026, 12, 10, 9), "NG", "TP1"), reason="CLIP_PITCH_NG"))
        day10 = {"day_from": "2026-12-10", "day_to": "2026-12-10"}
        csv = {
            lang: client.get("/api/results.csv", params={**day10, "lang": lang}).content.decode("utf-8-sig")
            for lang in ("ja", "en", "id")
        }
        assert "クリップピッチ不良" in csv["ja"] and "Clip pitch out of tolerance" in csv["en"]
        assert "Pitch klip di luar toleransi" in csv["id"]
        assert client.get("/api/results.csv", params={"lang": "fr"}).status_code == 422


def test_result_hold_time_pc_and_part(prod_home: Path) -> None:
    """検査 page: a result stays on screen N s (station file -> this PC -> part file -> this PC per part)."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        d = client.get("/api/settings/display").json()
        assert d == {
            "result_hold_s": 3.0,
            "station_result_hold_s": 3.0,
            "result_line_width": 0.6,
            "station_result_line_width": 0.6,
            "local": False,
        }
        assert client.put("/api/settings/display", json={"result_hold_s": -1}).status_code == 422
        assert client.put("/api/settings/display", json={"result_hold_s": 1.5}).json()["local"]
        assert client.put("/api/production/part", json={"recipe_id": "TP1"}).status_code == 200
        assert client.get("/api/production").json()["part"]["result_hold_s"] == 1.5  # PC default

        op = client.put("/api/parts/TP1/result-hold", json={"seconds": 0}).json()["result_hold"]
        assert op == {"seconds": 0.0, "recipe_seconds": 0.0, "pc_seconds": 1.5, "local": False}  # part file
        assert client.get("/api/production").json()["part"]["result_hold_s"] == 0  # stays until switched
        assert client.put("/api/parts/TP1/result-hold", json={"seconds": 9999}).status_code == 422
        part_file = prod_home / "data" / "parts" / "TEST" / "TP1.yaml"
        assert yaml.safe_load(part_file.read_text(encoding="utf-8"))["operator"]["result_hold_s"] == 0
        # a value left on this PC from before applies until dropped
        left = prod_home / "data" / "settings" / "prod" / "parts" / "TP1.yaml"
        left.parent.mkdir(parents=True, exist_ok=True)
        left.write_text("schema: 1\nresult_hold_s: 4.0\n", encoding="utf-8")
        assert client.get("/api/parts/TP1/operator").json()["result_hold"]["local"]
        back = client.put("/api/parts/TP1/result-hold", json={"seconds": None}).json()["result_hold"]
        assert back["seconds"] == 0 and not back["local"]
        back = client.put("/api/parts/TP1/result-hold", json={"pc_default": True}).json()["result_hold"]
        assert back["seconds"] == 1.5 and back["recipe_seconds"] is None
        assert "result_hold_s" not in part_file.read_text(encoding="utf-8")
        assert client.put("/api/settings/display", json={}).json()["result_hold_s"] == 3.0


def test_part_timer_counts_and_pauses() -> None:
    """Full at each restart, negative after the time, paused while inspecting / while a prompt waits."""
    from aikensa.runtime.part_timer import PartTimer

    now = [100.0]
    t = PartTimer(clock=lambda: now[0])

    def after(s: float) -> tuple[float, str, str | None]:
        now[0] += s
        snap = t.snapshot()
        assert snap is not None
        return snap["remaining_s"], snap["state"], snap["pause"]

    assert t.snapshot() is None
    t.sync(10)  # program start with a remembered part: full, waiting for the first result
    assert after(500) == (10, "waiting", None)
    t.inspecting()
    assert after(5) == (10, "paused", "inspect")
    t.inspected()  # no result (capture failed): still waiting
    assert after(5) == (10, "waiting", None)

    t.restart(10)
    assert after(4) == (6, "running", None)
    t.sync(10)  # nothing changed: goes on
    t.inspecting()
    assert after(3) == (6, "paused", "inspect")
    t.inspected()  # no result: goes on where it was
    assert after(7.5) == (-1.5, "running", None)  # over: below 0

    t.inspecting()
    t.restart(10, "pack")  # a result with a 梱包 prompt: full, held by the prompt
    t.inspected()
    assert after(60) == (10, "paused", "pack")
    assert t.prompt_done() and not t.prompt_done()
    assert after(1) == (9, "running", None)
    t.restart(10, "bundle")
    t.inspecting()  # PLC button instead of 確認: the prompt is over
    t.inspected()
    assert after(2) == (8, "running", None)

    t.sync(20)  # seconds changed on the part page: full again
    assert after(1) == (19, "running", None)
    t.sync(None)
    assert t.snapshot() is None
    t.restart(None, "pack")  # off: a prompt leaves nothing behind
    t.sync(20)
    assert after(1) == (19, "running", None)


def test_part_timer_saved_in_part_file(prod_home: Path) -> None:
    """The timer of a part (検査 page): off by default, saved in the part file, seconds kept when off."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    part_file = prod_home / "data" / "parts" / "TEST" / "TP1.yaml"
    before = part_file.read_text(encoding="utf-8")

    def saved() -> Any:
        return yaml.safe_load(part_file.read_text(encoding="utf-8"))["operator"].get("timer")

    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:

        def put(**body: Any) -> Any:
            return client.put("/api/parts/TP1/timer", json=body)

        assert client.get("/api/parts/TP1/operator").json()["timer"] == {"enabled": False, "seconds": 60}
        assert put(enabled=False, seconds=60).status_code == 200  # nothing to save
        assert part_file.read_text(encoding="utf-8") == before
        client.put("/api/production/part", json={"recipe_id": "TP1"})
        assert client.get("/api/production").json()["timer"] is None

        o = put(enabled=True, seconds=12.5).json()
        assert o["timer"] == {"enabled": True, "seconds": 12.5} and o["backups"] == 1
        assert saved() == {"enabled": True, "seconds": 12.5}
        t = client.get("/api/production").json()["timer"]
        assert t["seconds"] == 12.5 and t["state"] == "running" and 11 < t["remaining_s"] <= 12.5
        assert put(enabled=False, seconds=12.5).json()["timer"] == {"enabled": False, "seconds": 12.5}
        assert saved() == {"enabled": False, "seconds": 12.5}
        assert client.get("/api/production").json()["timer"] is None

        for bad in (0, -5, 3601):
            assert put(enabled=True, seconds=bad).status_code == 422
        assert client.put("/api/parts/NOPE/timer", json={"enabled": True, "seconds": 5}).status_code == 404
        for _ in range(2):
            assert client.post("/api/parts/TP1/nominal/undo").status_code == 200
        assert part_file.read_text(encoding="utf-8") == before
        assert put(enabled=True, seconds=12.5).status_code == 200
    # a program start with the remembered part: full until the first result
    app2 = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app2) as client:
        t = client.get("/api/production").json()["timer"]
        assert t == {"seconds": 12.5, "remaining_s": 12.5, "state": "waiting", "pause": None}


def test_part_timer_variants_and_gauge(prod_home: Path) -> None:
    """Every variant gets the timer unless it has its own; a 日常点検 gauge has none."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    part_file = prod_home / "data" / "parts" / "TEST" / "TP1.yaml"
    own = {"operator": {"timer": {"enabled": True, "seconds": 90}}}
    part = {k: v for k, v in TEST_PART.items() if k != "operator"}
    part_file.write_text(
        yaml.safe_dump({**part, "variants": {"LH": {}, "RH": {}, "X": own}}, allow_unicode=True),
        encoding="utf-8",
    )
    (part_file.parent / "GAUGE.yaml").write_text(
        yaml.safe_dump({**part, "kind": "daily_check"}, allow_unicode=True), encoding="utf-8"
    )
    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:

        def timer(rid: str) -> Any:
            return client.get(f"/api/parts/{rid}/operator").json()["timer"]

        assert client.put("/api/parts/TP1/LH/timer", json={"enabled": True, "seconds": 30}).status_code == 200
        assert timer("TP1/LH") == timer("TP1/RH") == {"enabled": True, "seconds": 30}
        assert timer("TP1/X") == {"enabled": True, "seconds": 90}
        raw = yaml.safe_load(part_file.read_text(encoding="utf-8"))
        assert raw["operator"] == {"timer": {"enabled": True, "seconds": 30}}
        assert timer("GAUGE") is None
        r = client.put("/api/parts/GAUGE/timer", json={"enabled": True, "seconds": 30})
        assert r.status_code == 422


def test_part_timer_in_the_inspection_cycle(prod_home: Path) -> None:
    """Result = full again; paused while inspecting and by 拘束 / 梱包 until 確認 or the next inspection."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    d = prod_home / "data" / "parts" / "TEST" / "TP1.yaml"
    op = {**TEST_PART["operator"], "timer": {"enabled": True, "seconds": 100}}
    d.write_text(yaml.safe_dump({**TEST_PART, "operator": op}, allow_unicode=True), encoding="utf-8")
    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        rt = app.state.aikensa.runtime
        prod = rt.production
        now = [0.0]
        prod.timer._clock = lambda: now[0]
        gate = threading.Event()
        gate.set()
        fail = [False]

        def capture(recipe: Any, part: str) -> Any:
            assert gate.wait(10)
            if fail[0]:
                raise ProductionError("no frame from cam1")
            return np.zeros((60, 200, 3), np.uint8)

        prod._capture = capture
        rt.inspector._backend = FakeBackend(detections={"clip": GOOD})

        def timer() -> tuple[float, str, str | None]:
            t = client.get("/api/production").json()["timer"]
            return t["remaining_s"], t["state"], t["pause"]

        def inspect() -> Any:
            assert client.post("/api/production/trigger").json()["accepted"]
            assert prod.wait_idle()
            wait_for(lambda: prod.timer.snapshot()["pause"] != "inspect")
            return client.get("/api/production").json()["last"]

        client.put("/api/production/part", json={"recipe_id": "TP1"})
        client.put("/api/production/operator", json={"inspector_id": "1", "ppms": None})
        now[0] += 30
        assert timer() == (70, "running", None)

        gate.clear()  # the inspection is running: paused
        assert client.post("/api/production/trigger").json()["accepted"]
        now[0] += 5
        assert timer() == (70, "paused", "inspect")
        gate.set()
        assert prod.wait_idle()
        wait_for(lambda: timer() == (100, "running", None))  # OK result: the next part

        now[0] += 10
        fail[0] = True  # no picture, no result: the same part goes on
        inspect()
        assert timer() == (90, "running", None)
        fail[0] = False

        last = inspect()  # 2nd OK: 拘束
        now[0] += 40
        assert last["prompt"]["kind"] == "bundle" and timer() == (100, "paused", "bundle")
        url = "/api/production/prompt-done"
        assert client.post(url, json={"result_id": last["id"] + 1}).json()["timer"]["state"] == "paused"
        assert client.post(url, json={"result_id": last["id"]}).json()["timer"]["state"] == "running"
        now[0] += 101
        assert timer() == (-1, "running", None)

        last = inspect()  # 3rd OK: 梱包, not confirmed; the next press ends it
        assert last["prompt"]["kind"] == "pack" and timer() == (100, "paused", "pack")
        rt.inspector._backend = FakeBackend(detections={"clip": BAD})
        assert inspect()["status"] == "NG"
        now[0] += 1
        assert timer() == (99, "running", None)  # NG starts again too


def test_result_line_width_setting(prod_home: Path) -> None:
    """Settings → 検査画面: the result image's line width, per PC; text sizes stay."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings
    from aikensa.engine.annotate_style import Sizes

    thin, base = Sizes.for_image(5672, 1342, line=0.5), Sizes.for_image(5672, 1342)
    assert thin.line < base.line and thin.line_ng < base.line_ng and thin.box_flag < base.box_flag
    assert thin.font == base.font and thin.marker == base.marker

    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        rt = app.state.aikensa.runtime
        assert rt.inspector.line_width == 0.6  # the station default, handed over at start
        assert client.put("/api/settings/display", json={"result_line_width": 0.1}).status_code == 422
        d = client.put("/api/settings/display", json={"result_hold_s": 2, "result_line_width": 1.5}).json()
        assert d["result_line_width"] == 1.5 and d["result_hold_s"] == 2 and d["local"]
        assert rt.inspector.line_width == 1.5
        rt.inspector._backend = FakeBackend(detections={"clip": GOOD})
        rt.production._capture = lambda recipe, part: np.zeros((60, 200, 3), np.uint8)
        client.put("/api/production/part", json={"recipe_id": "TP1"})
        client.put("/api/production/operator", json={"inspector_id": "1"})
        from aikensa.engine import library

        seen: list[float] = []
        draw = library.annotate
        library.annotate = lambda c, res, img, lw=1.0: seen.append(lw) or draw(c, res, img, lw)  # type: ignore[assignment]
        try:
            client.put("/api/settings/display", json={"result_line_width": 0.3})
            assert rt.inspector.inspect("TP1", np.zeros((60, 200, 3), np.uint8))[1] is not None
        finally:
            library.annotate = draw
        assert seen == [0.3]  # the result image is drawn with this PC's value
        assert client.put("/api/settings/display", json={}).json()["result_line_width"] == 0.6


def test_part_live_view_reports_problems(prod_home: Path) -> None:
    """/ws/production/live: without a calibration the stream sends an error text (and keeps trying)."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        with client.websocket_connect("/ws/production/live?part=TP1&fps=5") as ws:
            assert "error" in ws.receive_json()
        with client.websocket_connect("/ws/production/live?part=TP1&window=nope") as ws:
            assert "has no window" in ws.receive_json()["error"]
        with client.websocket_connect("/ws/production/live?part=NOPE") as ws:
            assert "NOPE" in ws.receive_json()["error"]


def test_setup_checklist_and_part_status(prod_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """セットアップ: the onboarding steps in order; a part whose model does not load is not ready."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings
    from aikensa.runtime import setup_status

    monkeypatch.setattr(setup_status, "_ml", lambda: {"gpu_ok": False, "error": "no GPU", "hint": None})
    app = create_app(Settings(station="prod", home=prod_home), configure_logging=False)
    with TestClient(app) as client:
        rows = client.get("/api/part-status").json()
        tp1 = next(r for r in rows if r["recipe_id"] == "TP1")
        assert tp1["enabled"] and tp1["valid"] and not tp1["ready"] and not tp1["local_crop"]
        assert tp1["models"][0]["name"] == "clip" and tp1["models"][0]["status"] == "error"

        s = client.get("/api/setup").json()
        assert [st["key"] for st in s["steps"]] == [
            "pc",
            "install",
            "cameras",
            "lens",
            "homography",
            "parts",
            "lock",
        ]
        steps = {st["key"]: st for st in s["steps"]}
        assert steps["install"]["status"] == "warn"  # no GPU: inspection still runs, slowly
        assert steps["install"]["items"][1]["detail"] == "no GPU"
        assert steps["lens"]["status"] == "todo" and steps["homography"]["status"] == "todo"
        parts = steps["parts"]
        assert parts["status"] == "todo" and parts["counts"] == {"enabled": 1, "ready": 0, "crop": 0}
        item = parts["items"][0]
        assert item["label"] == "TP1" and item["code"] == "models" and item["broken"] == ["clip"]
        assert not s["done"]

        r = client.post("/api/parts/TP1/test", params={"source": "sample"})
        assert r.status_code == 422  # a saved sample needs its name


def test_mysql_offline_keeps_rows_and_sends_them_all_later(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Started without a network: the rows wait on this PC, and go out in order once the server answers."""
    conn, net = FakeConn(), {"up": False, "tries": 0}

    class NoServer(Exception):
        errno = 2003

    def connect(**kw: Any) -> FakeConn:
        net["tries"] += 1
        if not net["up"]:
            raise NoServer("Can't connect to MySQL server")
        return conn

    pkg, mod = types.ModuleType("mysql"), types.ModuleType("mysql.connector")
    mod.connect = connect  # type: ignore[attr-defined]
    pkg.connector = mod  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "mysql", pkg)
    monkeypatch.setitem(sys.modules, "mysql.connector", mod)
    monkeypatch.setattr("aikensa.results.mysql_writer.OFFLINE_RETRY_S", 0.02)

    def wait(check: Callable[[], bool]) -> None:
        end = time.monotonic() + 5
        while not check():
            assert time.monotonic() < end
            time.sleep(0.01)

    st = ResultStore(tmp_path / "r.sqlite3")
    for i in range(5):
        st.add_inspection(row(datetime.now()), outbox={c: f"{i}" for c in INSERT_COLUMNS})
    w = MySqlWriter(st, MySqlConfig(enabled=True), MySqlCredentials("h", "u", "pw"), interval_s=0.01, batch=2)
    w.start()
    try:
        wait(lambda: net["tries"] >= 3)
        assert w.status()["state"] == "offline" and w.status()["pending"] == 5
        net["up"] = True
        wait(lambda: w.status()["pending"] == 0)
        wait(lambda: w.status()["state"] == "ok")
        assert [p[0] for _, p in conn.committed] == ["0", "1", "2", "3", "4"]
    finally:
        w.stop()
    assert not is_offline(RuntimeError("Access denied"))
