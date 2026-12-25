"""Commands for agents: every command through a real MCP client against a real server on 127.0.0.1.

The station is simulated (sim I/O, fixed part image, FakeBackend models); the switches, the confirmation, the
commands and the production controller are the real code.
"""

from __future__ import annotations

import copy
import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any

import anyio
import httpx
import numpy as np
import pytest
import uvicorn
import yaml
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from typer.testing import CliRunner

from aikensa import cli
from aikensa.assistant import analyze, service
from aikensa.assistant.commands.common import labels, no_paths, pitch_table
from aikensa.assistant.core import COMMANDS, Caller, Ctx
from aikensa.assistant.manual import Manual
from aikensa.assistant.mcp_client import McpUnavailable, call_tool, list_tools, pretty
from aikensa.core.settings import Settings
from aikensa.domain.assistant import AREAS
from aikensa.inference.backend import FakeBackend
from aikensa.results.store import InspectionRow

from .test_production import BAD, GOOD, PROD_STATION, REPO_ROOT, TEST_PART, prod_home  # noqa: F401

SECRETS = {"host": "db.example.test", "user": "line_user_7", "password": "S3cret-pw!"}


class Station:
    """The running test server: REST as the screen uses it, ``call`` as an agent does."""

    def __init__(self, app: Any, port: int) -> None:
        self.app = app
        self.state = app.state.aikensa
        self.rt = self.state.runtime
        self.prod = self.rt.production
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=20)
        self.url = f"http://127.0.0.1:{port}/mcp"
        self.dets = {"clip": GOOD}
        self.gate = threading.Event()  # cleared = the camera capture blocks (an inspection stays busy)
        self.gate.set()

    def switch(self, **kw: Any) -> None:
        body = {"enabled": True, "test": True, "operate": True, "areas_off": [], **kw}
        self.http.put("/api/settings/assistant", json=body).raise_for_status()

    def call(self, tool: str, args: dict[str, Any] | None = None, query: str = "") -> dict[str, Any]:
        ok, text, jpg = call_tool(self.url + query, tool, args or {}, name="pytest")
        return {"ok": ok, "picture": jpg, **json.loads(text)}

    def asked(self, tool: str, args: dict[str, Any] | None, answer: bool | None) -> dict[str, Any]:
        """Call while a person at the screen answers (None = nobody does). Adds the card that was shown."""
        cards: list[dict[str, Any]] = []
        stop = threading.Event()

        def person() -> None:
            while not stop.is_set():
                card = self.http.get("/api/assistant/pending").json()
                if card:
                    cards.append(card)
                    if answer is not None:
                        r = self.http.post("/api/assistant/answer", json={"id": card["id"], "yes": answer})
                        assert r.status_code == 204
                    return
                time.sleep(0.01)

        t = threading.Thread(target=person)
        t.start()
        try:
            out = self.call(tool, args)
        finally:
            stop.set()
            t.join()
        return {**out, "card": cards[0] if cards else None}

    def log(self) -> list[dict[str, Any]]:
        return self.http.get("/api/assistant/log").json()  # type: ignore[no-any-return]

    def ready(self, part: str = "TP1") -> None:
        self.http.put("/api/production/part", json={"recipe_id": part}).raise_for_status()
        self.http.put("/api/production/operator", json={"inspector_id": "123", "ppms": "P-1"})
        assert self.prod.wait_idle()

    def inspect(self) -> dict[str, Any]:
        assert self.http.post("/api/production/trigger").json()["accepted"]
        assert self.prod.wait_idle()
        return self.prod.last  # type: ignore[return-value]

    @contextmanager
    def busy(self) -> Iterator[None]:
        self.gate.clear()
        try:
            assert self.http.post("/api/production/trigger").json()["accepted"]
            yield
        finally:
            self.gate.set()
            self.prod.wait_idle()


@pytest.fixture
def st(prod_home: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Station]:  # noqa: F811
    from aikensa.api.app import create_app

    parts = prod_home / "data" / "parts" / "TEST"
    two = copy.deepcopy(TEST_PART)  # the same number, left and right
    two["part_number"] = "TP-2"
    two["variants"] = {"LH": {"side": "LH"}, "RH": {}}  # RH: the side is only in the name
    (parts / "TP2.yaml").write_text(yaml.safe_dump(two, allow_unicode=True), encoding="utf-8")
    gauge = {k: v for k, v in copy.deepcopy(TEST_PART).items() if k != "operator"}
    gauge |= {"part_number": "GAUGE", "kind": "daily_check", "variants": {"1": {}, "2": {}}}
    (parts / "DC.yaml").write_text(yaml.safe_dump(gauge, allow_unicode=True), encoding="utf-8")
    station = PROD_STATION.replace("enabled: [TP1]", "enabled: [TP1, TP2, DC]")
    (prod_home / "config" / "stations" / "prod.yaml").write_text(station, encoding="utf-8")
    manual = prod_home / "frontend" / "src" / "help"
    manual.mkdir(parents=True)
    for f in (REPO_ROOT / "frontend" / "src" / "help").glob("*.md"):
        (manual / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")

    sam = prod_home / "config" / "models" / "sam2.yaml"
    sam.parent.mkdir(parents=True, exist_ok=True)
    sam.write_bytes((REPO_ROOT / "config" / "models" / "sam2.yaml").read_bytes())

    mysql = {f"mysql_{k}": v for k, v in SECRETS.items()}
    app = create_app(Settings(station="prod", home=prod_home, **mysql), configure_logging=False)
    rt = app.state.aikensa.runtime
    monkeypatch.setattr(rt.mysql, "start", lambda: None)  # never look for the server
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
    thread.start()
    try:
        deadline = time.monotonic() + 20
        while not server.started:
            assert time.monotonic() < deadline and thread.is_alive()
            time.sleep(0.01)
        s = Station(app, sock.getsockname()[1])
        rt.inspector._backend = FakeBackend(detections={"clip": lambda img, **kw: list(s.dets["clip"])})

        def merge(*a: Any, **kw: Any) -> tuple[np.ndarray, list[str]]:
            assert s.gate.wait(20)
            return np.zeros((60, 200, 3), np.uint8), []

        monkeypatch.setattr(rt.calibration, "merge", merge)
        yield s
    finally:
        server.should_exit = True
        thread.join(20)
        assert not thread.is_alive()


# -- off by default ------------------------------------------------------------------------------
def test_off_by_default(st: Station) -> None:
    s = st.http.get("/api/settings/assistant").json()
    assert (s["enabled"], s["operate"]) == (False, False)
    assert [a["id"] for a in s["areas"]] == list(AREAS)
    assert sum(len(a["commands"]) for a in s["areas"]) == len(COMMANDS)
    assert st.http.post("/mcp", json={}).status_code == 404
    with pytest.raises(McpUnavailable):
        st.call("get_status")
    assert st.state.mcp._task is None and st.log() == []


def test_switches(st: Station) -> None:
    def names(query: str = "") -> set[str]:
        return {t["name"] for t in list_tools(st.url + query)[0]}

    kinds = {k: {c.name for c in COMMANDS.values() if c.kind == k} for k in "RTO"}
    st.http.put("/api/settings/assistant", json={"enabled": True})
    assert names() == kinds["R"] | kinds["T"]  # the defaults: operating stays off
    st.switch()
    assert names() == set(COMMANDS)
    assert names("?access=read") == kinds["R"]  # this connection may only look
    st.switch(test=False, areas_off=["results", "inspection"])
    off = {c.name for c in COMMANDS.values() if c.area in ("results", "inspection")}
    assert names() == (kinds["R"] | kinds["O"]) - off
    assert st.call("test_part", {"part": "TP1"})["code"] == "off"
    assert st.call("search_results")["code"] == "off"
    st.switch(enabled=False)
    with pytest.raises(McpUnavailable):
        names()
    # the switches are saved on this PC and the changes are in the log
    f = st.rt.paths.settings_dir / "prod" / "assistant.yaml"
    assert yaml.safe_load(f.read_text(encoding="utf-8"))["enabled"] is False
    assert [r["command"] for r in st.log()].count("settings") == 4


def test_only_programs_on_this_pc(st: Station) -> None:
    st.switch()
    assert st.http.get("/mcp").status_code == 405
    head = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    web = st.http.post("/mcp", json=body, headers={**head, "origin": "http://evil.example"})
    assert web.status_code == 403  # a web page in the browser of this PC
    assert st.http.post("/mcp", json=body, headers={**head, "host": "evil.example"}).status_code == 421
    lan = TestClient(st.app, client=("192.168.0.55", 50000), base_url="http://127.0.0.1:8000")
    assert lan.post("/mcp", json=body, headers=head).status_code == 403
    # a screen on the LAN may look, not switch or answer
    assert lan.get("/api/settings/assistant").json()["here"] is False
    assert lan.put("/api/settings/assistant", json={"enabled": False}).status_code == 403
    assert lan.post("/api/assistant/answer", json={"id": "x", "yes": True}).status_code == 403


# -- commands that look or test ------------------------------------------------------------------
def test_every_read_and_test_command(st: Station) -> None:
    st.switch()
    st.ready()
    ok = st.inspect()
    st.dets["clip"] = BAD
    ng = st.inspect()
    today = date.today().isoformat()
    seen: set[str] = set()

    def call(name: str, **args: Any) -> dict[str, Any]:
        seen.add(name)
        out = st.call(name, args)
        assert out["ok"], (name, out)
        return out

    assert call("search_manual", question="日常点検のやり方")["sections"][0]["manual"] == "worker"
    assert call("read_manual_section", section="sam", language="en")["text"]
    r = call("explain_reason", reason="クリップピッチ不良")
    assert r["reason"]["code"] == "CLIP_PITCH_NG" and r["manual_says"]
    st.http.post("/api/assistant/screen", json={"path": "/results", "language": "ja"})
    assert call("get_screen_context")["screen"]["path"] == "/results"
    path = call("show_page", page="settings", tab="agents")["opened"]
    assert path == "/settings?tab=agents" and st.state.bus.recent(1)[0].type == "assistant.show_page"
    assert call("get_status")["plc"]["connected"] is True
    assert call("get_production_summary")["ok"] == 1
    assert call("get_recent_events", count=5)["events"]
    assert [p["id"] for p in call("list_parts", search="tp", side="LH")["parts"]] == ["TP2/LH"]
    assert [p["id"] for p in call("list_parts", side="RH")["parts"]] == ["TP2/RH"]
    assert call("list_parts")["count"] == 3  # the gauge is not a part
    assert [x["nominal_mm"] for x in call("get_current_part")["part"]["pitches"]] == [20.0, 20.0]
    s = call("get_inspection_state")
    assert (s["state"], s["employee_number"], s["counts"]["lot"]["ng"]) == ("ready", "123", 1)
    last = call("get_last_result")
    assert last["id"] == ng["id"] and last["pitches"][0]["over_by_mm"] == 4.5
    assert len(call("get_daily_check")["positions"]) == 2
    assert [r["id"] for r in call("search_results", verdict="OK")["results"]] == [ok["id"]]
    assert call("get_result", id=ng["id"])["steps"][0]["found"] == 3
    groups = call("count_results", group_by="pitch")["groups"]
    assert {g["group"]: g["count"] for g in groups} == {"P1": 1, "P2": 1}
    one = call("analyze_ng", result_id=ng["id"])["analysis"]
    stored = st.rt.results.inspection(ng["id"])
    assert stored is not None and stored["decided_by"] == one["decided_by_rule"] == "fail(pitch_ok)"
    assert one["last_ok"]["id"] == ok["id"]
    assert call("analyze_ng", day=today, part="TP1")["reasons"][0]["reason"]["code"] == "CLIP_PITCH_NG"
    assert call("download_results_csv", verdict="NG")["path"] == (
        "/api/results.csv?status=NG&kind=production&lang=ja"
    )
    for name, args in (
        ("look_at_last_result", {}),
        ("look_at_result", {"id": ng["id"], "picture": "raw"}),
        ("look_at_live_view", {}),
        ("look_at_camera", {"camera": "cam1"}),
        ("test_part", {"part": "TP1"}),
        ("run_detection", {"part": "TP1", "step": "raw", "result_id": ok["id"]}),
    ):
        assert call(name, **args)["picture"][:2] == b"\xff\xd8", name
    n = len(st.rt.results.recent())
    assert call("test_part", part="TP1")["status"] == "NG"
    assert len(st.rt.results.recent()) == n == 2  # a test is never stored
    for section in ("summary", "pitch", "area", "windows", "clips", "window_checks", "prompts", "ai"):
        assert call("get_part_settings", part="TP1", section=section)["settings"], section
    assert call("get_model_status", part="TP1")["recipe_id"] == "TP1"
    assert "models" in call("list_models")
    assert call("get_acquisition")["folder"]
    assert [c["camera_id"] for c in call("get_calibration_status")["cameras"]] == ["cam1"]
    assert "driver_info" not in call("get_io_state")["io"]
    assert call("get_setup_checklist")
    for section in ("display", "metrics", "images", "plc", "cameras", "mysql", "sam"):
        assert call("get_settings", section=section)["settings"] is not None
    assert call("get_system_info")["parts"] == 5
    assert "no lens calibration" in st.call("get_lens_quality", {"camera": "cam1"})["message"]
    seen.add("get_lens_quality")
    assert seen == {c.name for c in COMMANDS.values() if c.kind != "O"}

    # a T command waits for nobody, but production goes first
    with st.busy():
        assert st.call("test_part", {"part": "TP1"})["code"] == "busy"


def test_card_tells_parts_with_the_same_number_apart(st: Station) -> None:
    infos = {i.id: i for i in st.rt.inspector.library.infos()}
    ctx = Ctx(st.state, Caller("x"), st.state.assistant)
    assert labels(ctx, infos["TP2/LH"])["ja"] == "TP-2 (LH)"
    f = st.rt.paths.data_dir / "parts" / "TEST" / "TP2_MACHINE.yaml"
    twin = {
        **copy.deepcopy(TEST_PART),
        "part_number": "TP-2MACHINE",
        "name": {"ja": "機械用", "en": "Machine"},
    }
    twin["variants"] = {"LH": {}}
    f.write_text(yaml.safe_dump(twin, allow_unicode=True), encoding="utf-8")
    twin_info = next(i for i in st.rt.inspector.library.infos() if i.id == "TP2_MACHINE/LH")
    assert labels(ctx, twin_info) == {
        "ja": "TP-2 (LH) 機械用", "en": "TP-2 (LH) Machine", "id": "TP-2 (LH) Machine",
    }  # fmt: skip


def test_wrong_inputs_and_unknown_things(st: Station) -> None:
    st.switch()
    assert st.call("no_such_command")["code"] == "unknown"
    assert st.call("get_result", {"id": 999})["code"] == "not_found"
    assert st.call("get_result", {"id": "x"})["code"] == "bad_value"
    assert st.call("get_status", {"extra": 1})["code"] == "bad_value"
    assert st.call("show_page", {"page": "results", "tab": "x"})["code"] == "bad_value"
    assert st.call("get_last_result")["code"] == "no_result"
    both = st.call("select_part", {"part": "ＴＰ-2"})  # full width; left or right? it never guesses
    assert both["code"] == "ambiguous" and {p["id"] for p in both["parts"]} == {"TP2/LH", "TP2/RH"}
    assert st.call("select_part", {"part": "TP"})["code"] == "not_found"
    assert st.call("select_part", {"part": "DC/1"})["code"] == "not_found"  # a gauge is no part
    assert st.prod.part is None


# -- commands that operate -----------------------------------------------------------------------
OPERATE: dict[str, tuple[dict[str, Any], str]] = {  # name -> (inputs, part selected before)
    "select_part": ({"part": "TP2/LH"}, "TP1"),
    "press_inspect": ({}, "TP1"),
    "set_employee_number": ({"value": "1064"}, "TP1"),
    "set_ppms": ({"value": "12345"}, "TP1"),
    "adjust_finished_count": ({"ok": 5, "note": "recount"}, "TP1"),
    "set_finished_count": ({"ok": 40, "ng": 2}, "TP1"),
    "reset_finished_count": ({}, "TP1"),
    "confirm_prompt": ({}, "TP1"),
    "start_daily_check": ({"position": 2}, "TP1"),
    "measure_gauge": ({}, "DC/1"),
    "capture_image": ({}, "TP1"),
}


def snapshot(st: Station) -> dict[str, Any]:
    """Everything an O command could change."""
    c = st.prod.counters()
    return {
        "part": st.prod.part,
        "operator": st.prod.operator.model_dump(),
        "counters": c.to_json() if c else None,
        "results": len(st.rt.results.recent()),
        "captures": st.rt.acquisition.count,
        "prompt_done": sum(e.type == "production.prompt_done" for e in st.state.bus.recent(200)),
    }


def prepare(st: Station, name: str) -> dict[str, Any]:
    args, part = OPERATE[name]
    st.ready("TP1")
    st.inspect()
    st.inspect()  # 2 OK: the bundle prompt is open
    if part != "TP1":
        st.ready(part)
    st.rt.acquisition.save_settings(st.rt.acquisition.settings().model_copy(update={"source": "cameras"}))
    return args


def test_operate_list_is_complete() -> None:
    assert set(OPERATE) | {"set_language"} == {c.name for c in COMMANDS.values() if c.kind == "O"}
    assert all(c.confirm for c in COMMANDS.values() if c.kind == "O" and c.name != "set_language")
    assert not [n for n in COMMANDS if any(w in n for w in ("output", "delete", "quit", "import"))]


@pytest.mark.parametrize("name", OPERATE)
def test_operate_refusals_change_nothing(st: Station, name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    st.switch(operate=False)
    args = prepare(st, name)
    before = snapshot(st)
    assert st.asked(name, args, True) | {"card": None} == st.call(name, args) | {"card": None}
    assert st.call(name, args)["code"] == "off"

    st.switch()
    assert st.call(name, args, "?access=read")["code"] == "off"  # a read-only connection
    with st.busy():
        busy = st.asked(name, args, True)
    assert busy["code"] == "busy" and busy["card"] is None  # refused before anyone is asked
    before["results"] += 1  # the inspection that was running
    if before["counters"]:
        before["counters"] = st.prod.counters().to_json()  # type: ignore[union-attr]
    if name == "confirm_prompt":  # that 3rd OK brought the packing prompt
        assert st.prod.last["prompt"]["kind"] == "pack"  # type: ignore[index]

    no = st.asked(name, args, False)
    assert (no["ok"], no["code"]) == (False, "declined") and set(no["card"]["text"]) == {"ja", "en", "id"}
    monkeypatch.setattr(service, "CONFIRM_S", 1.0)  # long enough to be seen on a busy PC
    late = st.asked(name, args, None)
    assert late["code"] == "expired" and late["card"]["left_s"] <= 1.0
    # a はい that comes too late does nothing
    r = st.http.post("/api/assistant/answer", json={"id": late["card"]["id"], "yes": True})
    assert r.status_code == 409
    assert snapshot(st) == before
    assert {"off", "busy", "declined", "expired"} <= {e["result"] for e in st.log() if e["command"] == name}


@pytest.mark.parametrize("name", OPERATE)
def test_operate_after_yes(st: Station, name: str) -> None:
    st.switch()
    args = prepare(st, name)
    before = snapshot(st)
    out = st.asked(name, args, True)
    assert out["ok"], out
    assert out["card"]["agent"] == "pytest" and out["card"]["command"] == name
    after = snapshot(st)
    log = next(e for e in st.log() if e["command"] == name)
    assert (log["result"], log["agent"]) == ("done", "pytest")
    changed = {k for k in before if before[k] != after[k]}
    lot = after["counters"]["lot"] if after["counters"] else None
    if name == "select_part":
        assert after["part"] == "TP2/LH" and (log["old"], log["new"]) == ("TP1", "TP2/LH")
    elif name in ("press_inspect", "measure_gauge"):
        row = st.rt.results.recent(1)[0]
        assert row["trigger"] == "assistant" and out["result"]["id"] == row["id"]
        assert out["result"]["status"] == "OK" and changed == {"results", "counters"}
    elif name == "set_employee_number":
        assert after["operator"]["inspector_id"] == "1064" and after["operator"]["ppms"] == "P-1"
        assert (log["old"], log["new"]) == ("123", "1064") and changed == {"operator"}
    elif name == "set_ppms":
        assert after["operator"]["inspector_id"] == "123" and after["operator"]["ppms"] == "12345"
        assert "12345" in out["card"]["text"]["ja"] and changed == {"operator"}
        assert st.asked("set_ppms", {"value": None}, True)["new"] is None
        assert st.call("set_ppms", {"value": None})["code"] == "no_change"
    elif name == "adjust_finished_count":
        assert (lot["ok"], changed) == (7, {"counters"})
        assert st.call(name, {"ok": -8})["code"] == "bad_value"  # never below 0
        assert st.call(name, {})["code"] == "no_change"
    elif name == "set_finished_count":
        assert (lot["ok"], lot["ng"], after["results"]) == (40, 2, before["results"])
    elif name == "reset_finished_count":
        assert lot["ok"] == 0 and after["counters"]["today"]["ok"] == 2
    elif name == "confirm_prompt":
        assert after["prompt_done"] == 1 and out["confirmed"] == "bundle"
    elif name == "start_daily_check":
        ev = next(e for e in reversed(st.state.bus.recent(200)) if e.type == "assistant.show_page")
        assert after["part"] == "DC/2" and ev.data["path"] == "/daily-check?position=DC%2F2&before=TP1"
    elif name == "capture_image":
        assert after["captures"] == 1 and len(out["files"]) == 1


def test_same_refusals_as_the_screen(st: Station) -> None:
    st.switch()
    assert st.call("press_inspect")["code"] == "no_part"
    assert st.call("adjust_finished_count", {"ok": 1})["code"] == "no_part"
    assert st.call("confirm_prompt")["code"] == "no_prompt"
    st.http.put("/api/production/part", json={"recipe_id": "TP1"})
    assert st.call("press_inspect")["code"] == "no_inspector"
    assert st.call("measure_gauge")["code"] == "refused"
    assert st.call("set_employee_number", {"value": "0"})["code"] == "bad_value"  # legacy "empty"
    assert st.call("set_employee_number", {"value": "12; drop"})["code"] == "bad_value"
    assert st.call("start_daily_check", {"position": 9})["code"] == "bad_value"
    assert st.state.assistant.pending() is None


def test_situation_changed_while_the_question_was_open(st: Station) -> None:
    st.switch()
    st.ready()
    out: dict[str, Any] = {}
    t = threading.Thread(target=lambda: out.update(st.call("press_inspect")))
    t.start()
    while not (card := st.http.get("/api/assistant/pending").json()):
        time.sleep(0.01)
    assert st.call("set_ppms", {"value": "7"})["code"] == "pending"  # one question at a time
    st.http.put("/api/production/part", json={"recipe_id": "TP2/RH"})
    st.http.post("/api/assistant/answer", json={"id": card["id"], "yes": True})
    t.join()
    assert out["code"] == "changed" and st.rt.results.recent() == []

    # switched off while the question is open: withdrawn
    t = threading.Thread(target=lambda: out.update(st.call("press_inspect")))
    t.start()
    while not st.http.get("/api/assistant/pending").json():
        time.sleep(0.01)
    st.switch(operate=False)
    t.join()
    assert out["code"] == "off" and st.rt.results.recent() == []


@pytest.mark.parametrize("name", ["press_inspect", "confirm_prompt", "reset_finished_count", "measure_gauge"])
def test_a_question_ends_when_a_part_is_inspected_meanwhile(st: Station, name: str) -> None:
    """Somebody pressed the button while the question was open. Its words fit the next part too, so a
    late はい inspected (and counted) once more, or confirmed the next 拘束 / 梱包."""
    st.switch()
    args = prepare(st, name)
    out, t, card = _open_question(st, name, args)
    st.inspect()
    end = time.monotonic() + 5
    while t.is_alive() and time.monotonic() < end:  # goes away by itself: nobody answered
        time.sleep(0.01)
    assert out["code"] == "changed" and st.http.get("/api/assistant/pending").json() is None
    before = snapshot(st)
    r = st.http.post("/api/assistant/answer", json={"id": card["id"], "yes": True})
    assert r.status_code == 409 and snapshot(st) == before
    t.join()


def test_a_yes_that_is_faster_than_the_look_changes_nothing_either(
    st: Station, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "LOOK_S", 60.0)
    st.switch()
    st.ready()
    out, t, card = _open_question(st, "press_inspect", {})
    st.inspect()
    st.http.post("/api/assistant/answer", json={"id": card["id"], "yes": True}).raise_for_status()
    t.join()
    assert out["code"] == "changed" and len(st.rt.results.recent()) == 1


def test_a_number_is_still_asked_for_after_an_inspection(st: Station) -> None:
    """The PPMS belongs to the parts to come: the question stays."""
    st.switch()
    st.ready()
    out, t, card = _open_question(st, "set_ppms", {"value": "777"})
    st.inspect()
    time.sleep(3 * service.LOOK_S)
    st.http.post("/api/assistant/answer", json={"id": card["id"], "yes": True}).raise_for_status()
    t.join()
    assert out["ok"] and st.prod.operator.ppms == "777"


def _open_question(
    st: Station, name: str, args: dict[str, Any] | None
) -> tuple[dict[str, Any], threading.Thread, dict[str, Any]]:
    out: dict[str, Any] = {}
    t = threading.Thread(target=lambda: out.update(st.call(name, args)))
    t.start()
    while not (card := st.http.get("/api/assistant/pending").json()):
        time.sleep(0.01)
    return out, t, card


def test_camera_failure_is_reported(st: Station, monkeypatch: pytest.MonkeyPatch) -> None:
    st.switch()
    st.ready()
    monkeypatch.setattr(
        st.rt.calibration, "merge", lambda *a, **kw: (np.zeros((60, 200, 3), np.uint8), ["cam2"])
    )
    out = st.asked("press_inspect", {}, True)
    assert out["code"] == "failed" and "no frame from cam2" in out["message"]
    assert st.rt.results.recent() == []


def test_set_language_needs_no_question(st: Station) -> None:
    st.switch()
    assert st.call("set_language", {"language": "id"})["language"] == "id"
    assert [e.data for e in st.state.bus.recent(20) if e.type == "assistant.language"] == [{"language": "id"}]


def test_no_log_no_operation(st: Station, monkeypatch: pytest.MonkeyPatch) -> None:
    st.switch()
    st.ready()

    def broken() -> None:
        raise OSError("disk full")

    monkeypatch.setattr(st.state.assistant.log, "check", broken)
    out = st.asked("set_ppms", {"value": "9"}, True)
    assert out["code"] == "log_failed" and st.prod.operator.ppms == "P-1"


def test_logins_and_addresses_never_leave(st: Station) -> None:
    st.switch()
    st.ready()
    ng = st.inspect()
    st.state.bus.publish("mysql.error", message=f"Access denied for {SECRETS['user']}@{SECRETS['host']}")
    st.rt.mysql.last_error = f"cannot reach {SECRETS['host']} as {SECRETS['user']} / {SECRETS['password']}"
    calls: list[tuple[str, dict[str, Any]]] = [
        ("get_status", {}), ("get_recent_events", {"count": 200}), ("get_setup_checklist", {}),
        ("get_system_info", {}), ("get_io_state", {}), ("get_result", {"id": ng["id"]}),
        *(("get_settings", {"section": s}) for s in ("mysql", "plc", "cameras", "display")),
    ]  # fmt: skip
    for name, args in calls:
        text = json.dumps(st.call(name, args) | {"picture": None}, ensure_ascii=False)
        for secret in SECRETS.values():
            assert secret not in text, (name, secret)
    assert "[hidden]@[hidden]" in json.dumps(st.call("get_recent_events", {"count": 200}))
    red = st.state.assistant.redact({"a": f"x {SECRETS['password']}", "host": "10.0.0.9", "n": 3})
    assert red == {"a": "x [hidden]", "host": "[hidden]", "n": 3}


def test_connect_bridge_over_stdio(st: Station) -> None:
    """`aikensa mcp connect`, as Claude Code would start it; the agent's own name arrives."""
    import mcp_types as types

    st.switch(operate=False)
    cmd = StdioServerParameters(
        command=sys.executable, args=["-m", "aikensa", "mcp", "connect", "--url", st.url, "--read-only"]
    )

    async def agent() -> tuple[set[str], Any, Any]:
        who = types.Implementation(name="my-agent", version="1")
        async with Client(cmd, client_info=who) as c:
            tools = {t.name for t in (await c.list_tools()).tools}
            return tools, await c.call_tool("get_status", {}), await c.call_tool("get_result", {"id": 5})

    tools, good, bad = anyio.run(agent)
    assert tools == {c.name for c in COMMANDS.values() if c.kind == "R"}
    assert json.loads(good.content[0].text)["station"]["id"] == "prod"
    assert bad.is_error and st.log()[0]["agent"] == "my-agent"


def test_command_line(st: Station, tmp_path: Path) -> None:
    run = CliRunner()
    off = run.invoke(cli.app, ["mcp", "tools", "--url", st.url])
    assert off.exit_code == 1 and "AIKENSA does not answer" in off.output
    st.switch()
    listed = run.invoke(cli.app, ["mcp", "tools", "--url", st.url, "--area", "daily"])
    assert "measure_gauge()" in listed.output and "get_status" not in listed.output
    look = ["mcp", "call", "look_at_camera", "-", "--url", st.url, "--image", str(tmp_path / "c.jpg")]
    piped = b'\xef\xbb\xbf{"camera": "cam1"}\r\n'  # as PowerShell 5.1 pipes it
    assert run.invoke(cli.app, look, input=piped).exit_code == 0
    assert (tmp_path / "c.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert run.invoke(cli.app, ["mcp", "call", "get_result", '{"id": 9}', "--url", st.url]).exit_code == 1
    assert run.invoke(cli.app, ["mcp", "call", "get_result", "{id}", "--url", st.url]).exit_code == 2


# -- parts without a server ----------------------------------------------------------------------
def test_caller_can_be_limited_to_reading() -> None:
    from starlette.requests import Request

    from aikensa.assistant.mcp_server import caller_of

    scope = {"type": "http", "query_string": b"access=read", "headers": []}
    assert caller_of(Request(scope), "x\n\x00" + "y" * 99) == Caller("x" + "y" * 39, frozenset({"R"}))
    assert caller_of(None, None).name == "agent"


def test_manual_search() -> None:
    m = Manual(REPO_ROOT / "frontend" / "src" / "help")
    for lang, q, want in (
        ("ja", "検査ボタンを押しても動かない", "worker"),
        ("en", "What is RECHECK?", "worker"),
        ("id", "Bagaimana cara pemeriksaan harian?", "worker"),
    ):
        hits = m.search(q, lang)
        assert hits and any(s.doc == want for s in hits) and all(s.text for s in hits), q
    assert m.search("のです", "ja") == m.search("のです", "ja") and m.search("", "ja") == []
    chapter = m.section("settings", "ja", "engineer")
    assert chapter is not None and "(#mysql)" in chapter.text and m.section("nope") is None
    assert m.ids("ja") == m.ids("en") == m.ids("id")


def result(i: int, values: list[float], status: str) -> dict[str, Any]:
    spec = [20.0, 30.0]
    meas = {
        "labels": ["P1", "P2"],
        "spec": spec,
        "tol": [3.0, 3.0],
        "judge_tol": [1.0, 1.0],
        "values": values,
        "results": [abs(v - s) <= 1 for v, s in zip(values, spec, strict=True)],
    }
    why = None if status == "OK" else "CLIP_PITCH_NG"
    row = {"id": i, "ts": f"2026-12-15T0{i}:00:00", "day": "2026-12-15", "recipe_id": "A"}
    return {**row, "status": status, "reason": why, "measurements": meas, "trace": []}


def test_analysis_facts() -> None:
    rows = [result(4, [20, 32.5], "NG"), result(3, [20, 31.5], "NG"), result(2, [20, 30], "OK"),
            result(1, [18, 30], "NG")]  # fmt: skip
    day = analyze.explain_rows(rows)
    assert (day["ok"], day["ng"], day["now"]["not_ok_in_a_row"]) == (1, 3, 2)
    assert day["now"]["not_ok_since"]["id"] == 3 and day["longest_run_not_ok"] == 2
    p2 = day["pitches"][0]
    assert (p2["pitch"], p2["count"], p2["direction"], p2["average_difference_mm"]) == (
        "P2",
        2,
        "too long",
        2.0,
    )
    one = analyze.explain_result(rows[0], rows[1:], "fail(x)")
    assert one["off_pitches"][0]["over_by_mm"] == 1.5  # the judging tolerance, not the displayed one
    assert one["not_ok_in_a_row"] == 2 and one["last_ok"]["id"] == 2
    assert one["repeats_per_pitch"] == [
        {"pitch": "P2", "also_ng_in": 1, "of_previous_results": 3, "direction": "too long"}
    ]
    assert analyze.count(rows, "hour")[0]["group"] == "2026-12-15 01:00"
    # nothing measured: no invented numbers
    empty = analyze.pitches({"spec": [20.0], "values": [], "labels": ["P1"], "results": [False]})
    assert empty[0]["measured_mm"] is None and empty[0]["difference_mm"] is None
    clips = {"step": "class_sequence_check", "id": "colors",
             "output": {"ok": False, "expected": [0, 1], "actual": [0, 0]}}  # fmt: skip
    names = {
        "step": "x",
        "id": "d",
        "output": {"items": [{"cls": 0, "name": "WHITE"}, {"cls": 1, "name": "RED"}]},
    }
    bad = analyze.explain_result({**rows[0], "trace": [names, clips]}, [], None)
    assert bad["wrong_clips"] == [{"clip": 2, "expected": "RED", "found": "WHITE"}]


# -- answers a small local AI would repeat as they are (2026-12-15) --------------------------------
def store(st: Station, part: str, reason: str | None, **kw: Any) -> int:
    """One stored result without running an inspection."""
    info = next(i for i in st.rt.inspector.library.infos() if i.id == part)
    row = {
        "ts": datetime.now(), "station": "prod", "recipe_id": part, "part_number": info.part_number,
        "status": "OK" if reason is None else "NG", "reason": reason, "inspector_id": "1", "ppms": None,
        "input_status": "NOT_CHECKED", "trigger": "api", "duration_ms": 5.0, "measurements": {},
        "models": {}, "trace": [], "image_raw": None, "image_result": None,
    }  # fmt: skip
    return st.rt.results.add_inspection(InspectionRow(**{**row, **kw}))


UNMEASURED = {"labels": ["P1", "P2"], "spec": [20.0, 30.0], "tol": [1.0, 1.0], "judge_tol": [1.0, 1.0],
              "values": [], "results": [False, False], "count_ok": False}  # fmt: skip
NOTHING_TRACE = [
    {"id": "clips", "step": "detect_yolo", "output": {"type": "detections", "count": 0, "items": []}},
    {"id": "end", "step": "keypoint_point", "output": {"type": "point", "point": None}},
    {"id": "pitch_ok", "step": "tolerance_check",
     "output": {"type": "check", "ok": False, "count_ok": False, "actual": []}},
]  # fmt: skip


def test_not_measured_is_not_out_of_tolerance(st: Station) -> None:
    st.switch()
    rid = store(st, "TP1", "KATABU_NOT_FOUND", measurements=UNMEASURED, trace=NOTHING_TRACE)
    r = st.call("get_result", {"id": rid})
    assert [p["ok"] for p in r["pitches"]] == [None, None] and "no pitch was measured" in r["pitch_note"]
    assert r["steps"][2]["ok"] is None and r["reason"]["code"] == "KATABU_NOT_FOUND"
    brief = analyze_view(st, rid)
    assert brief["pitches_out_of_tolerance"] == [] and "pitches" not in brief
    assert brief["pitch_count"] == {"ok": 0, "out_of_tolerance": 0, "not_measured_or_not_judged": 2}
    assert st.call("count_results", {"group_by": "pitch"})["groups"] == []
    # 1 value for 2 pitches: measured, but nobody knows which pitch it is
    part = analyze.pitches({**UNMEASURED, "values": [49.0]})
    assert (part[0]["measured_mm"], part[0]["difference_mm"], part[0]["ok"]) == (49.0, None, None)
    assert "1 distances were measured but 2" in (analyze.pitch_note({**UNMEASURED, "values": [49.0]}) or "")
    # one pitch without a value beside a bad one
    mixed = {**UNMEASURED, "values": [25.0, None], "count_ok": True}
    assert [p["ok"] for p in analyze.pitches(mixed)] == [False, None]


def analyze_view(st: Station, rid: int) -> dict[str, Any]:
    from aikensa.assistant.commands.read import result_view

    row = st.rt.results.inspection(rid)
    assert row is not None
    return result_view(Ctx(st.state, Caller("x"), st.state.assistant), row, brief=True)


def test_nothing_detected_and_repeating_reason(st: Station) -> None:
    st.switch()
    store(st, "TP1", None)
    ids = [store(st, "TP1", "CLIP_PITCH_NG")]
    ids += [store(st, "TP1", "KATABU_NOT_FOUND", measurements=UNMEASURED, trace=NOTHING_TRACE) for _ in "123"]
    a = st.call("analyze_ng", {"result_id": ids[-1]})["analysis"]
    assert a["nothing_detected"] is True and "may not be in view" in a["possible_cause"]
    assert (a["not_ok_in_a_row"], a["not_ok_since"]["id"], a["or_more"]) == (4, ids[0], False)
    same = a["same_reason_in_a_row"]
    assert (same["reason"], same["count"], same["since"]["id"]) == ("KATABU_NOT_FOUND", 3, ids[1])
    assert a["same_reason_before"] == {"count": 2, "of_previous_results": 5 - 1}
    assert (
        "repeats_per_pitch" not in a and a["failed_steps"] == [] and a["not_compared_steps"] == ["pitch_ok"]
    )
    day = st.call("analyze_ng")
    assert day["nothing_detected"]["results"] == 3 and day["ng_without_any_measured_pitch"] == 3
    assert day["now"]["same_reason_in_a_row"]["reason"]["code"] == "KATABU_NOT_FOUND"
    # something was found, or a step failed: not "nothing"
    found = copy.deepcopy(NOTHING_TRACE)
    found[0]["output"]["count"] = 1
    broken = copy.deepcopy(NOTHING_TRACE)
    broken[0]["error"] = "no model"
    assert not analyze.nothing_detected({"trace": found}) and not analyze.nothing_detected({"trace": broken})
    assert not analyze.nothing_detected({"trace": []})
    assert analyze.streak([], False)["not_ok_in_a_row"] == 0
    bad = [{"id": 2, "ts": "b", "status": "NG", "reason": "X"}]
    assert analyze.streak(bad, limited=True)["or_more"] is True


def test_production_and_daily_check_are_told_apart(st: Station) -> None:
    st.switch()
    ok, ng = store(st, "TP1", None), store(st, "TP2/LH", "CLIP_NOT_FOUND")
    gauge = [store(st, "DC/1", "GAUGE_NOT_FOUND"), store(st, "DC/2", None), store(st, "DC/2", None)]
    every = {r["id"] for r in st.http.get("/api/results").json()}  # the 検査結果 page: both
    assert every == {ok, ng, *gauge}
    r = st.call("search_results")
    assert sum(r["verdicts"].values()) == r["total"]
    assert [x["id"] for x in r["results"]] == [ng, ok] and (r["kind"], r["total"]) == ("production", 2)
    assert r["left_out"]["daily_check_measurements"] == 3 and f"({len(every)})" in r["left_out"]["note"]
    c = st.call("count_results", {"group_by": "reason"})
    assert [g["group"] for g in c["groups"]] == ["CLIP_NOT_FOUND"] and c["left_out"]
    both = st.call("count_results", {"group_by": "verdict", "kind": "all"})
    assert both["total"] == 5 and "left_out" not in both
    assert st.call("search_results", {"kind": "daily_check"})["total"] == 3
    assert st.call("analyze_ng")["inspected"] == 2 and st.call("analyze_ng", {"part": "DC"})["inspected"] == 3
    # the dashboard counts production only, and so does the summary for an agent
    s = st.call("get_production_summary")
    dash = st.http.get("/api/production/summary").json()
    assert (s["total"], s["ok"], s["ng"]) == (dash["total"], dash["ok"], dash["ng"]) == (2, 1, 1)
    assert s["daily_check_not_counted"]["measurements"] == 3 and len(s["hours"]) == 1
    # the file an agent asks for has the rows it was told about
    csv = st.call("download_results_csv")
    assert st.http.get(csv["path"]).text.count("\n") == 1 + csv["total"] == 3
    gauge_csv = st.call("download_results_csv", {"part": "DC"})
    assert st.http.get(gauge_csv["path"]).text.count("\n") == 1 + 3


def test_filters_say_what_they_matched(st: Station) -> None:
    st.switch()
    a = store(st, "TP2/RH", "CLIP_NOT_FOUND")
    store(st, "TP1", "CLIP_PITCH_NG")
    for text in ("CLIP_NOT_FOUND", "クリップ未検出", "No clips detected"):
        assert [r["id"] for r in st.call("search_results", {"reason": text})["results"]] == [a]
    assert "CLIP_NOT_FOUND" in st.call("search_results", {"reason": "NO_SUCH"})["reasons"]
    none = st.call("search_results", {"text": "CLIP_NOT_FOUND"})
    assert none["total"] == 0 and none["hint"].endswith("use reason = CLIP_NOT_FOUND")
    csv = st.call("download_results_csv", {"reason": "CLIP_NOT_FOUND"})["path"]
    assert st.http.get(csv).text.count("\n") == 1 + 1
    other = st.call("search_results", {"part": "TP2/LH"})
    assert other["total"] == 0 and other["parts"][0]["side"] == "LH"
    assert [(v["id"], v["results"]) for v in other["results_of_its_other_variants"]] == [("TP2/RH", 1)]
    # the gauge by its file name: one part is asked for -> which position; results -> all positions
    asked = st.call("test_part", {"part": "DC"})
    assert asked["code"] == "ambiguous" and {p["id"] for p in asked["parts"]} == {"DC/1", "DC/2"}
    assert len(st.call("search_results", {"part": "DC"})["parts"]) == 2
    last = st.call("get_last_result")
    assert (last["code"], last["newest_stored"]["id"]) == ("no_result", a + 1)
    assert st.call("look_at_last_result")["newest_stored"]["reason"] == "CLIP_PITCH_NG"


def test_status_says_what_needs_attention(st: Station, monkeypatch: pytest.MonkeyPatch) -> None:
    st.switch(operate=False)
    for _ in "123":
        store(st, "TP1", "CLIP_PITCH_NG")
    store(st, "DC/1", None)  # a gauge measurement does not end the run of NG
    s = st.call("get_status")
    what = {a["what"]: a for a in s["attention"]}
    assert "position 2 not OK yet" in what["daily_check_not_done"]["text"]
    assert "last 3 production results" in what["ng_in_a_row"]["text"]
    assert s["ng_in_a_row"]["same_reason_in_a_row"]["reason"]["code"] == "CLIP_PITCH_NG"
    assert what["parts_not_ready"]["count"] == 5 and what["parts_not_ready"]["parts"][0]["name"]
    assert "operating" in s["commands_switched_off"] and "設定 → エージェント" in s["commands_switched_off"]
    store(st, "DC/2", None)
    store(st, "TP1", None)
    what = {a["what"]: a for a in st.call("get_status")["attention"]}
    assert not {"daily_check_not_done", "ng_in_a_row"} & set(what)


def test_parts_that_are_not_ready_say_why(st: Station) -> None:
    from aikensa.assistant.commands.common import part_problems

    st.switch()
    p = next(x for x in st.call("list_parts")["parts"] if x["id"] == "TP1")
    assert p["ready"] is False and "AI model clip: " in p["problem"]
    m = st.call("get_model_status")
    assert (m["parts"], m["ready"], len(m["not_ready"])) == (5, 0, 5)
    assert "aikensa models" not in json.dumps(m)
    one = st.call("get_model_status", {"part": "TP1"})
    assert one["models"][0]["status"] == "error" and one["problems"] == m["not_ready"][-3]["problems"]
    none = {"valid": True, "models": [{"name": n, "status": "not_registered"} for n in "ab"]}
    none["class_messages"] = []
    assert part_problems(none) == ["no AI model linked to: a, b (link one on the モデル管理 (Models) page)"]
    row = {"valid": True, "models": [{"name": "clip", "status": "error", "problem": "wrong task"}],
           "class_messages": ["step colors, expect: model 'clip' has no class id 7"]}  # fmt: skip
    assert part_problems(row) == ["AI model clip: wrong task", row["class_messages"][0]]


def test_part_settings_have_rows_and_no_paths(st: Station) -> None:
    st.switch()
    home = str(st.rt.paths.home)
    (st.rt.paths.settings_dir / "prod" / "parts").mkdir(parents=True, exist_ok=True)
    for section in ("pitch", "clips", "windows", "area", "summary"):
        d = st.call("get_part_settings", {"part": "TP1", "section": section})["settings"]
        text = json.dumps(d, ensure_ascii=False)
        assert json.dumps(home)[1:-1] not in text and "file" not in d, section
    s = st.call("get_part_settings", {"part": "TP1", "section": "summary"})["settings"]
    assert "PART_NOT_FOUND when nothing is found at all" in s["verdict_first"] and s["verdict"]
    p = st.call("get_part_settings", {"part": "TP1", "section": "pitch"})["settings"]
    assert p["pitches"][0]["nominal_mm"] == 20.0 and "allowed_plus_mm" in p["note"]
    ctx = Ctx(st.state, Caller("x"), st.state.assistant)
    assert no_paths(ctx, {"a": [f"cannot read {home}\\data\\x.yaml"]}) == {"a": ["cannot read x.yaml"]}
    shown = {"labels": ["P1"], "spec": [20.0], "judge_tol": [1.0], "judge_tol_minus": [1.0], "tol": [3.0],
             "tol_minus": [3.0], "spans": [("C1", "C2")]}  # fmt: skip
    assert pitch_table(shown) == [
        {"pitch": "P1", "nominal_mm": 20.0, "allowed_plus_mm": 1.0, "allowed_minus_mm": 1.0, "from": "C1",
         "to": "C2", "screen_plus_mm": 3.0, "screen_minus_mm": 3.0}
    ]  # fmt: skip
    assert pitch_table({**shown, "spans": [("katabu", "")]})[0]["measured_by_step"] == "katabu"


def test_explain_reason_says_what_to_do(st: Station) -> None:
    st.switch()
    for lang, word in (("ja", "もう一度測定"), ("en", "measure again"), ("id", "ukur lagi")):
        g = st.call("explain_reason", {"reason": "GAUGE_LENGTH_NG", "language": lang})
        assert any(word in v for v in g["manual_says"].values()) and g["section"] == "daily-ng"
        assert len(json.dumps(g, ensure_ascii=False)) < 1500
        k = st.call("explain_reason", {"reason": "KATABU_NOT_FOUND", "language": lang})
        assert k["section"] == "ng-reasons" and "LH / RH" in k["if_it_keeps_coming"]
    assert st.call("explain_reason", {"reason": "MARKING_NOT_FOUND"})["if_it_keeps_coming"]


def test_found_sections_can_be_read(st: Station) -> None:
    st.switch()
    for q in ("検査ボタンが効かない", "起動する", "サーバー: 切断"):
        for s in st.call("search_manual", {"question": q, "limit": 8})["sections"]:
            assert s["section"], s["title"]
            assert st.call("read_manual_section", {"section": s["section"], "manual": s["manual"]})["ok"]


def test_events_have_readable_times(st: Station) -> None:
    st.switch()
    st.ready()
    ts = st.call("get_recent_events", {"count": 1})["events"][0]["ts"]
    assert abs((datetime.now() - datetime.fromisoformat(ts)).total_seconds()) < 60


def test_refusal_and_list_tell_what_is_switched_off(st: Station) -> None:
    st.switch(operate=False, areas_off=["daily"])
    no = st.call("select_part", {"part": "TP1"})
    assert "exists" in no["message"] and "設定 → エージェント" in no["message"]
    assert "area 'daily'" in st.call("get_daily_check")["message"]
    rows, off = list_tools(st.url)
    assert off is not None and "operating" in off and "設定 → エージェント" in off
    inputs = {r["name"]: r["inputs"] for r in rows}
    assert "group_by=reason|hour|day|pitch|part|verdict" in inputs["count_results"]
    assert "[verdict=OK|NG|RECHECK]" in inputs["count_results"]
    assert "[language=ja|en|id]" in inputs["search_manual"]
    st.switch()
    assert list_tools(st.url)[1] is None
    out = CliRunner().invoke(cli.app, ["mcp", "tools", "--url", st.url + "?access=read"]).output
    assert "switched off" in out and "may only read" in out


def test_command_line_on_a_japanese_console(st: Station) -> None:
    """A console or pipe in cp932 cannot write U+2013 (–), which is in the manual."""
    st.switch()
    env = {**os.environ, "PYTHONIOENCODING": "cp932"}
    args = [sys.executable, "-m", "aikensa", "mcp", "call", "read_manual_section", "-", "--url", st.url]
    ask = {"section": "io", "manual": "engineer", "language": "en"}
    r = subprocess.run(args, input=json.dumps(ask).encode(), capture_output=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr.decode("cp932", "replace")
    assert b"\\u2013" in r.stdout and "IN0–IN15" in json.loads(r.stdout.decode("cp932"))["text"]
    tools = [sys.executable, "-m", "aikensa", "mcp", "tools", "--url", st.url]
    assert subprocess.run(tools, capture_output=True, env=env, timeout=60).returncode == 0

    async def agent() -> Any:  # the bridge always speaks UTF-8
        cmd = StdioServerParameters(command=sys.executable, args=["-m", "aikensa", "mcp", "connect",
                                    "--url", st.url], env=env)  # fmt: skip
        async with Client(cmd) as c:
            return await c.call_tool("read_manual_section", ask)

    assert "IN0–IN15" in json.loads(anyio.run(agent).content[0].text)["text"]


def test_readable_json() -> None:
    data = {"pitches": [{"pitch": f"P{i}", "ok": None} for i in range(9)], "n": [], "t": "–"}
    text = pretty(data)
    assert json.loads(text) == data and text.count("\n") == 14
    assert pretty([1.0] * 12) == json.dumps([1.0] * 12)
