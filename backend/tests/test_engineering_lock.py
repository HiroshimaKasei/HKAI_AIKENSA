"""エンジニアモード: while locked only the worker screens work, and nothing around it opens the rest."""

from __future__ import annotations

import json
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from fastapi import FastAPI
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from typer.testing import CliRunner

from aikensa import cli
from aikensa.api.lock_gate import COOKIE, WORKER, worker_may
from aikensa.core.paths import AppPaths
from aikensa.core.settings import Settings
from aikensa.inference.backend import Detection, FakeBackend
from aikensa.runtime.engineering_lock import MAX_TRIES, WAIT_S, EngineeringLock, LockError

from .test_layouts import BAD_PART, GOOD_PART, Rig, pos, rig  # noqa: F401
from .test_mcp import Station, st  # noqa: F401
from .test_production import GOOD, prod_home  # noqa: F401

PW = "test-pw-1"
NEW = "test-pw-2"

# Everything that changes something and still works while locked. A new entry is a decision: is it a worker's?
OPEN_CHANGES = {
    "PUT /api/production/part",
    "PUT /api/production/operator",
    "PUT /api/production/ppms",
    "POST /api/production/trigger",
    "POST /api/production/prompt-done",
    "POST /api/production/counters",
    "POST /api/system/quit",
    "POST /api/local-ai/ask",
    "POST /api/local-ai/start",
    "POST /api/local-ai/listen",
    "POST /api/local-ai/speak",
    "DELETE /api/local-ai/conversations/{cid}",
    "POST /api/assistant/answer",
    "POST /api/assistant/screen",
    "POST /api/engineering/unlock",
    "POST /api/engineering/lock",
    "POST /api/engineering/touch",
}


def make(home: Path, station: str = "prod") -> FastAPI:
    from aikensa.api.app import create_app

    return create_app(Settings(station=station, home=home), configure_logging=False)


def browser(app: FastAPI, host: str = "127.0.0.1") -> TestClient:
    """Another browser (own cookies) on a running app."""
    return TestClient(app, client=(host, 50000))


@pytest.fixture
def app(prod_home: Path) -> Iterator[FastAPI]:  # noqa: F811
    app = make(prod_home)
    with TestClient(app):  # the server runs
        yield app


@pytest.fixture
def locked(app: FastAPI) -> TestClient:
    """A worker's browser on a PC with a password."""
    assert browser(app).put("/api/engineering/password", json={"new": PW}).status_code == 200
    return browser(app)


def _calls(app: FastAPI) -> list[tuple[str, str, str]]:
    """(method, template, a path of it) of every route of the API."""
    out = []
    routes = [r for x in app.routes for r in getattr(getattr(x, "original_router", None), "routes", [x])]
    for r in routes:
        if isinstance(r, APIRoute | APIWebSocketRoute) and r.path.startswith(("/api", "/ws")):
            path = re.sub(r"\{\w+:path\}", "TP1/LH", r.path)
            path = re.sub(r"\{\w+\}", "1", path)
            methods = r.methods if isinstance(r, APIRoute) else {"WS"}
            out += [(m, r.path, path) for m in methods]
    return out


# -- which calls are locked --------------------------------------------------------------------------
def test_every_route_is_locked_or_a_workers(app: FastAPI, locked: TestClient) -> None:
    calls = _calls(app)
    assert len(calls) > 180
    open_changes = {f"{m} {t}" for m, t, p in calls if m not in ("GET", "WS") and worker_may(m, p)}
    assert open_changes == OPEN_CHANGES
    for m, t, p in calls:
        if m == "WS" or worker_may(m, p):
            continue
        r = locked.request(m, p)
        assert r.status_code == 423 and r.json()["detail"]["code"] == "locked", f"{m} {t}"
    # nothing on the list is a leftover of a route that is gone
    for m, pattern in WORKER:
        assert any(m == cm and re.fullmatch(pattern, p) for cm, _, p in calls), pattern


def test_sensitive_reads_are_locked(locked: TestClient) -> None:
    for path in (
        "/api/settings/mysql",
        "/api/settings/cameras",
        "/api/transfer/contents",
        "/api/transfer/export",
        "/api/setup",
        "/api/parts/TP1/pitch",
        "/api/models/all",
        "/api/station",
    ):
        assert locked.get(path).status_code == 423, path
    assert locked.get("/api/settings/assistant").status_code == 200  # read by every page
    assert locked.get("/api/settings/assistant/").status_code == 423  # not another spelling of it
    with pytest.raises(WebSocketDisconnect) as e, locked.websocket_connect("/ws/merge/default/preview"):
        pass
    assert e.value.code == 4423
    with locked.websocket_connect("/ws/events") as ws:
        assert ws.receive_json()["type"] == "hello"


def test_without_a_password_everything_is_open(app: FastAPI) -> None:
    c = browser(app)
    s = c.get("/api/engineering").json()
    assert not s["password_set"] and s["unlocked"] and s["lock_after_min"] == 15 and not s["damaged"]
    assert c.get("/api/settings/mysql").status_code == 200
    step = c.get("/api/setup").json()["steps"][-1]
    assert (step["key"], step["status"]) == ("lock", "warn")
    assert c.post("/api/engineering/unlock", json={"password": ""}).json()["unlocked"]


# -- the worker's day while locked -------------------------------------------------------------------
def test_inspection_and_daily_check_while_locked(prod_home: Path) -> None:  # noqa: F811
    from .test_part_transfer import GAUGE

    gauge = json.loads(json.dumps(GAUGE))
    gauge["models"] = {"gauge": {"file": "clip.pt", "task": "detect"}}
    d = prod_home / "data" / "parts" / "DAILY" / "G"
    d.mkdir(parents=True)
    (d / "GAUGE.yaml").write_text(yaml.safe_dump(gauge, allow_unicode=True), encoding="utf-8")
    station = prod_home / "config" / "stations" / "prod.yaml"
    station.write_text(station.read_text(encoding="utf-8").replace("[TP1]", "[TP1, GAUGE]"), encoding="utf-8")
    app = make(prod_home)
    with TestClient(app):
        rt = app.state.aikensa.runtime
        ends = [Detection(x, 10, x + 10, 90, 0, "g", 0.9, x + 5, 50) for x in (0, 190)]
        rt.inspector._backend = FakeBackend(detections={"clip": list(GOOD), "gauge": ends})
        rt.production._capture = lambda recipe, part: np.zeros((100, 300, 3), np.uint8)
        assert browser(app).put("/api/engineering/password", json={"new": PW}).status_code == 200
        c = browser(app)
        assert not c.get("/api/engineering").json()["unlocked"]

        positions = [p["recipe_id"] for p in c.get("/api/daily-check").json()["positions"]]
        assert positions and all(p.startswith("GAUGE") for p in positions)
        assert c.put("/api/production/operator", json={"inspector_id": "123", "ppms": ""}).status_code == 200
        for n, rid in enumerate([*positions, "TP1"], 1):
            assert c.put("/api/production/part", json={"recipe_id": rid}).status_code == 200
            assert c.post("/api/production/trigger").json()["accepted"]
            assert rt.production.wait_idle()
            rows = c.get("/api/results").json()
            assert len(rows) == n and c.get(f"/api/results/{rows[0]['id']}").status_code == 200
        assert c.post("/api/production/counters", json={"action": "adjust", "ok_delta": 1}).status_code == 200
        assert c.get("/api/results.csv").status_code == 200

        # the crop and the zone are shown, but only changed with the password
        rid = positions[0]
        geo = c.get(f"/api/parts/{rid}/geometry")
        assert geo.status_code == 200 and c.get(f"/api/parts/{rid}/regions").status_code == 200
        rect = {"image_rect": [0, 0, 250, 100]}
        assert c.put(f"/api/parts/{rid}/geometry", json=rect).status_code == 423
        assert c.put(f"/api/parts/{rid}/regions/zone", json={"rect": [0, 0, 100, 100]}).status_code == 423
        assert c.put("/api/daily-check/rule", json={"required": True, "hours": 24}).status_code == 423
        assert c.get(f"/api/parts/{rid}/geometry").json() == geo.json()
        assert c.post("/api/engineering/unlock", json={"password": PW}).json()["unlocked"]
        assert c.put(f"/api/parts/{rid}/geometry", json=rect).status_code != 423


def test_layout_day_while_locked(rig: Rig) -> None:  # noqa: F811
    """Choosing a layout, its PPMS per part and its pictures are a worker's; the 検査ビルダー is not."""
    rig.create(pos("TP1"), pos("TP2", y=100), select=False)
    app = rig.client.app
    assert browser(app).put("/api/engineering/password", json={"new": PW}).status_code == 200  # type: ignore[arg-type]
    c = browser(app)  # type: ignore[arg-type]
    assert not c.get("/api/engineering").json()["unlocked"]
    assert [x["layout"]["id"] for x in c.get("/api/layouts").json()["layouts"]] == ["L1"]
    assert c.put("/api/production/part", json={"recipe_id": "layout:L1"}).status_code == 200
    for part, lot in (("TP1", "LOT-1"), ("TP2", "LOT-2")):
        assert c.put("/api/production/ppms", json={"part": part, "ppms": lot}).status_code == 200
    rig.paint(GOOD_PART, BAD_PART)
    assert c.post("/api/production/trigger").json()["accepted"]
    assert rig.prod.wait_idle()
    shown = c.get("/api/production").json()["layout"]["last"]["positions"]
    assert [p["state"] for p in shown] == ["OK", "NG"]
    assert all(c.get(f"/api/production/positions/{n}.jpg").status_code == 200 for n in (1, 2))
    with c.websocket_connect("/ws/production/live?part=TP2&position=2&fps=15") as ws:
        assert ws.receive_bytes()[:2] == b"\xff\xd8"  # the live strip of one position
    lots = {(r["recipe_id"], r["ppms"]) for r in c.get("/api/results").json()}
    assert lots == {("TP1", "LOT-1"), ("TP2", "LOT-2")}

    new = {"name": {"ja": "x"}, "positions": [pos("TP1")]}
    for method, path, body in (
        ("GET", "/api/layouts/parts", None),
        ("POST", "/api/layouts", new),
        ("POST", "/api/layouts/check", new),
        ("POST", "/api/layouts/test", {"layout": new}),
        ("PUT", "/api/layouts/L1", new),
        ("DELETE", "/api/layouts/L1", None),
        ("GET", "/api/settings/dio", None),
        ("PUT", "/api/settings/dio", {"io": None}),
        ("GET", "/api/this-pc/cameras", None),
        ("PUT", "/api/this-pc/cameras", {"count": 1}),
    ):
        assert c.request(method, path, json=body).status_code == 423, f"{method} {path}"


# -- unlocking ---------------------------------------------------------------------------------------
def test_one_browser_is_unlocked_and_a_restart_locks(prod_home: Path) -> None:  # noqa: F811
    app = make(prod_home)
    with TestClient(app):
        boss, other = browser(app), browser(app)
        r = boss.put("/api/engineering/password", json={"new": PW})
        assert r.json()["unlocked"] and r.json()["password_set"]
        cookie = r.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie and "max-age" not in cookie
        assert boss.get("/api/setup").json()["steps"][-1]["status"] == "ok"
        assert other.get("/api/setup").status_code == 423
        for wrong in ("made-up", "", 'x"; a=b'):
            assert other.get("/api/setup", headers={"cookie": f"{COOKIE}={wrong}"}).status_code == 423
        assert other.post("/api/engineering/unlock", json={"password": PW}).json()["unlocked"]
        assert other.get("/api/setup").status_code == 200
        assert not other.post("/api/engineering/lock").json()["unlocked"]
        assert other.get("/api/setup").status_code == 423 and boss.get("/api/setup").status_code == 200
        kept = dict(boss.cookies)

    app = make(prod_home)
    with TestClient(app):
        boss = browser(app)
        boss.cookies.update(kept)
        s = boss.get("/api/engineering").json()
        assert s["password_set"] and not s["unlocked"]


def test_first_password_only_on_the_station_pc(app: FastAPI) -> None:
    lan = browser(app, "192.168.0.55")
    assert lan.put("/api/engineering/password", json={"new": PW}).status_code == 403
    assert not lan.get("/api/engineering").json()["password_set"]
    r = browser(app).put("/api/engineering/password", json={"new": "abc"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "lock_short"
    assert not lan.get("/api/engineering").json()["password_set"]
    assert browser(app).put("/api/engineering/password", json={"new": PW}).status_code == 200
    assert lan.post("/api/engineering/unlock", json={"password": PW}).json()["unlocked"]


def test_change_and_remove_need_the_current_password(app: FastAPI) -> None:
    boss, other = browser(app), browser(app)
    boss.put("/api/engineering/password", json={"new": PW})
    other.post("/api/engineering/unlock", json={"password": PW})
    for body in ({"new": NEW}, {"new": NEW, "current": "nope"}):
        r = boss.put("/api/engineering/password", json=body)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "lock_wrong"
    assert boss.post("/api/engineering/password/remove", json={"current": "nope"}).status_code == 403
    assert boss.put("/api/engineering/password", json={"new": NEW, "current": PW}).json()["unlocked"]
    assert boss.get("/api/setup").status_code == 200 and other.get("/api/setup").status_code == 423
    assert other.post("/api/engineering/unlock", json={"password": PW}).status_code == 403  # the old one
    assert other.put("/api/engineering/password", json={"new": PW, "current": NEW}).status_code == 423
    assert boss.post("/api/engineering/password/remove", json={"current": NEW}).status_code == 200
    assert other.get("/api/setup").status_code == 200
    assert not (app.state.aikensa.runtime.paths.settings_dir / "engineering.yaml").exists()


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_locks_by_itself(tmp_path: Path) -> None:
    clock = Clock()
    lock = EngineeringLock(AppPaths(home=tmp_path, data_dir=tmp_path / "data"), clock)
    token = lock.set_password(PW, None, "a", here=True)
    clock.now += 14 * 60
    assert lock.unlocked(token)  # asking does not extend it: the pages poll all the time
    clock.now += 61
    assert not lock.unlocked(token) and not lock.unlocked_here() and not lock.touch(token)
    token = lock.unlock(PW, "a", here=True)
    for _ in range(5):
        clock.now += 14 * 60
        assert lock.touch(token)
    lock.set_lock_after(5)
    clock.now += 5 * 60 + 1
    assert not lock.unlocked(token)
    token = lock.unlock(PW, "a", here=False)
    assert not lock.unlocked_here()  # somebody on another PC does not unlock this one's agents
    lock.set_lock_after(0)
    clock.now += 1e6
    assert lock.unlocked(token)


def test_wrong_passwords_have_to_wait(tmp_path: Path) -> None:
    clock = Clock()
    lock = EngineeringLock(AppPaths(home=tmp_path, data_dir=tmp_path / "data"), clock)
    lock.set_password(PW, None, "a", here=True)

    def code(pw: str, host: str = "a") -> str:
        try:
            lock.unlock(pw, host, here=True)
        except LockError as exc:
            return exc.code
        return "ok"

    assert [code("x") for _ in range(MAX_TRIES)] == ["wrong"] * (MAX_TRIES - 1) + ["wait"]
    assert code(PW) == "wait"  # the right one too, else the wait would tell which one is right
    assert code(PW, "b") == "ok"  # another PC cannot lock out this one
    clock.now += WAIT_S + 1
    assert code("x") == "wrong" and code(PW) == "ok"


def test_damaged_file_stays_locked(prod_home: Path) -> None:  # noqa: F811
    f = prod_home / "data" / "settings" / "engineering.yaml"
    f.parent.mkdir(parents=True, exist_ok=True)
    for text in ("", "password_hash: [", "nonsense"):
        f.write_text(text, encoding="utf-8")
        app = make(prod_home)
        with TestClient(app):
            c = browser(app)
            s = c.get("/api/engineering").json()
            assert s["damaged"] and s["password_set"] and not s["unlocked"]
            assert c.get("/api/setup").status_code == 423
            r = c.post("/api/engineering/unlock", json={"password": PW})
            assert r.status_code == 409 and r.json()["detail"]["code"] == "lock_damaged"
    f.unlink()  # what the manual says for a forgotten password
    assert make(prod_home).state.aikensa.lock.unlocked(None)


def test_forgotten_password_is_reset_while_it_runs(
    prod_home: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """bat/reset-password.bat: asks first, then engineering is open and a new password can be set."""
    monkeypatch.setenv("AIKENSA_HOME", str(prod_home))
    f = prod_home / "data" / "settings" / "engineering.yaml"
    run = CliRunner().invoke
    app = make(prod_home)
    with TestClient(app):
        boss, worker = browser(app), browser(app)
        boss.put("/api/engineering/password", json={"new": PW})
        assert run(cli.app, ["reset-password"], input="n\n").exit_code != 0
        assert f.exists() and worker.get("/api/setup").status_code == 423
        assert run(cli.app, ["reset-password"], input="y\n").exit_code == 0
        assert not f.exists() and worker.get("/api/setup").status_code == 200
        assert not worker.get("/api/engineering").json()["password_set"]
        assert run(cli.app, ["reset-password"]).exit_code == 0  # nothing to do
        assert boss.put("/api/engineering/password", json={"new": NEW}).status_code == 200
        assert worker.get("/api/setup").status_code == 423


# -- the password stays inside -----------------------------------------------------------------------
def test_password_and_hash_never_leave(
    prod_home: Path,  # noqa: F811
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")
    app = make(prod_home)
    with TestClient(app):
        c = browser(app)
        answers = [c.put("/api/engineering/password", json={"new": PW}).text]
        f = prod_home / "data" / "settings" / "engineering.yaml"
        text = f.read_text(encoding="utf-8")
        stored = yaml.safe_load(text)["password_hash"]
        assert stored.startswith("scrypt$") and PW not in text
        c.put("/api/engineering/lock-after", json={"lock_after_min": 30})
        c.put("/api/engineering/password", json={"new": NEW, "current": PW})
        assert yaml.safe_load(f.read_text(encoding="utf-8"))["lock_after_min"] == 30
        assert not (f.parent / "history").exists()
        hashes = {stored, yaml.safe_load(f.read_text(encoding="utf-8"))["password_hash"]}
        assert len(hashes) == 2
        c.post("/api/engineering/unlock", json={"password": "nope"})
        answers += [
            c.get(p).text for p in ("/api/engineering", "/api/station", "/api/system/info", "/api/setup")
        ]
        package = tmp_path / "p.zip"
        r = c.get("/api/transfer/export", params={"parts": "TP1"})
        assert r.status_code == 200
        package.write_bytes(r.content)
    with zipfile.ZipFile(package) as z:
        assert not [n for n in z.namelist() if "engineering" in n]
        answers += [z.read(n).decode("latin-1") for n in z.namelist()]
    everything = "\n".join([*answers, caplog.text])
    assert not [s for s in (PW, NEW, *hashes) if s in everything]


# -- agents run inside the server --------------------------------------------------------------------
def test_agents_cannot_go_around_it(st: Station) -> None:  # noqa: F811
    st.switch()
    st.ready()
    calls: list[tuple[str, dict[str, Any]]] = [
        ("test_part", {"part": "TP1"}),
        ("run_detection", {"part": "TP1"}),
        ("capture_image", {}),
        ("get_settings", {"section": "display"}),
    ]
    assert st.call("get_settings", {"section": "display"})["ok"]
    r = st.http.put("/api/engineering/password", json={"new": PW})  # this browser is unlocked now
    assert r.status_code == 200
    assert st.call("get_settings", {"section": "display"})["ok"]
    st.http.post("/api/engineering/lock")
    for name, args in calls:
        out = st.asked(name, args, None)
        assert out["code"] == "locked" and out["card"] is None, name
    for out in (st.call("get_status"), st.call("list_parts"), st.asked("press_inspect", {}, True)):
        assert "code" not in out  # the worker's commands go on
    st.http.post("/api/engineering/unlock", json={"password": PW})
    assert st.call("test_part", {"part": "TP1"}).get("code") != "locked"
