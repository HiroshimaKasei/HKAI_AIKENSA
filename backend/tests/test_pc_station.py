"""This PC's own station: made / adopted on the first start, named and changed on この PC
(docs/WORKFLOW_DESIGN.md §6.3)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.core import lifecycle
from aikensa.core.paths import AppPaths
from aikensa.core.settings import Settings
from aikensa.runtime import pc_station as pcs
from tests.conftest import REPO_ROOT

SIM = """\
id: devx
name: 開発
cameras:
  - { id: cam1, driver: synthetic, resolution: [320, 240], fps: 20 }
io: { driver: sim, poll_interval_ms: 5, trigger: { input: 0, debounce_ms: 10 } }
"""

OLD = """\
# 2・3号機 (hand-written, old layout)
id: 23go
name: AI検査 2・3号機
cameras:
  - { id: cam1, driver: ic4, serial: "", resolution: [3072, 2048], fps: 15 }
io: { driver: sio, host: 192.168.0.100, port: 40001, trigger: { input: 0, debounce_ms: 40 } }
"""


def make(root: Path) -> AppPaths:
    (root / "config" / "stations").mkdir(parents=True)
    (root / "config" / "stations" / "devx.yaml").write_text(SIM, encoding="utf-8")
    (root / "config" / "stations" / "23go.yaml").write_text(OLD, encoding="utf-8")
    shutil.copytree(REPO_ROOT / "config" / "station_templates", root / "config" / "station_templates")
    for f in ("reasons.yaml", "sounds/sounds.yaml"):
        (root / "config" / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / "config" / f, root / "config" / f)
    (root / "data").mkdir()
    return AppPaths(home=root, data_dir=root / "data")


def test_repo_templates_are_valid() -> None:
    paths = AppPaths(home=REPO_ROOT, data_dir=REPO_ROOT / "data")
    ts = {t.key: t for t in pcs.templates(paths)}
    assert {"ic4x2-sio", "simulated"} <= set(ts)
    assert not ts["ic4x2-sio"].simulated and ts["simulated"].simulated
    assert pcs.DEFAULT_TEMPLATE in ts and pcs.default_template(paths) == "agc" and ts["agc"].default


def test_first_start_makes_the_pc_station(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = make(tmp_path)
    monkeypatch.setenv("COMPUTERNAME", "AIKENSA-02")
    with pytest.raises(pcs.StationNotSet):  # tools never make one
        pcs.resolve_station_id(paths, None, create=False)
    sid = pcs.resolve_station_id(paths, "2GO", create=True)  # the client's typo: no traceback any more
    assert sid == "aikensa-02"
    cfg = pcs.read_pc_station(paths)
    # branch agc: config/station_templates/agc.yaml says default: true
    assert cfg is not None and cfg.name == "" and cfg.template == "agc" and cfg.agc is not None
    assert cfg.camera("cam1").driver == "ic4" and cfg.agc.allow_shutdown is False
    assert "This PC's station" in paths.pc_station_file.read_text(encoding="utf-8")
    # later starts: the same station whatever old id a shortcut passes; a development station still runs
    assert pcs.resolve_station_id(paths, "2GO", create=True) == "aikensa-02"
    assert pcs.resolve_station_id(paths, "23go", create=True) == "aikensa-02"
    assert pcs.resolve_station_id(paths, None, create=False) == "aikensa-02"
    assert pcs.resolve_station_id(paths, "devx", create=True) == "devx"
    assert pcs.base_station(paths, "devx").name == "開発"


def test_ids_never_clash_with_config_stations(tmp_path: Path) -> None:
    paths = make(tmp_path)
    assert pcs.new_station_id(paths, "DEVX").startswith("pc-")
    assert pcs.new_station_id(paths, "").startswith("pc-")
    assert pcs.new_station_id(paths, "Line PC #7") == "line-pc-7"


def test_old_station_is_adopted_once(tmp_path: Path) -> None:
    paths = make(tmp_path)
    assert pcs.resolve_station_id(paths, "23GO", create=False) == "23go"  # tools: the old file as it is
    assert not paths.pc_station_file.exists()
    assert pcs.resolve_station_id(paths, "23go", create=True) == "23go"
    text = paths.pc_station_file.read_text(encoding="utf-8")
    assert "adopted from config/stations/23go.yaml" in text and "# 2・3号機 (hand-written" in text
    (paths.stations_dir / "23go.yaml").unlink()  # gone from git later: the PC keeps its own
    assert pcs.resolve_station_id(paths, "23go", create=True) == "23go"
    assert pcs.base_station(paths, "23go").name == "AI検査 2・3号機"


def test_simulated_station_is_not_adopted(tmp_path: Path) -> None:
    paths = make(tmp_path)
    assert pcs.resolve_station_id(paths, "devx", create=True) == "devx"
    assert not paths.pc_station_file.exists()


def test_rename_and_change_kind(tmp_path: Path) -> None:
    paths = make(tmp_path)
    pcs.resolve_station_id(paths, "23go", create=True)
    cfg = pcs.set_name(paths, '  2号機 "JC2D" ')
    assert cfg.name == '2号機 "JC2D"' and cfg.id == "23go"
    assert "# 2・3号機 (hand-written" in paths.pc_station_file.read_text(encoding="utf-8")  # comments kept
    with pytest.raises(ValueError):
        pcs.set_name(paths, "  ")
    cfg = pcs.set_template(paths, "simulated")
    assert (cfg.id, cfg.name, cfg.template, cfg.io.driver) == ("23go", '2号機 "JC2D"', "simulated", "sim")
    assert pcs.read_pc_station(paths) == cfg
    with pytest.raises(KeyError):
        pcs.set_template(paths, "nope")


def test_broken_pc_file_is_never_replaced(tmp_path: Path) -> None:
    paths = make(tmp_path)
    paths.pc_station_file.parent.mkdir(parents=True)
    paths.pc_station_file.write_text("id: x\nname: 1\ncameras: []\n", encoding="utf-8")
    with pytest.raises(ValueError):
        pcs.resolve_station_id(paths, None, create=True)
    assert paths.pc_station_file.read_text(encoding="utf-8").startswith("id: x")


def test_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from aikensa.api.app import create_app

    paths = make(tmp_path)
    monkeypatch.setenv("COMPUTERNAME", "LINE9")
    pcs.create_pc_station(paths, "simulated")  # a PC station whose hardware runs in a test
    app = create_app(Settings(home=tmp_path), configure_logging=False)
    with TestClient(app) as c:
        r = c.get("/api/this-pc").json()
        assert (r["id"], r["name"], r["name_set"], r["source"], r["template"]) == (
            "line9",
            "",
            False,
            "pc",
            "simulated",
        )
        assert r["file"] == "data/station/station.yaml"
        assert {t["key"] for t in r["templates"]} == {"agc", "ic4x2-sio", "simulated"}  # agc: branch agc
        steps = c.get("/api/setup").json()["steps"]
        assert steps[0]["key"] == "pc" and steps[0]["status"] == "todo"

        r = c.put("/api/this-pc", json={"name": "9号機", "machine_no": 9, "set_machine_no": True}).json()
        assert (r["name"], r["name_set"], r["machine_no"]) == ("9号機", True, 9)
        assert c.get("/api/status").json()["station"]["name"] == "9号機"  # header: live
        assert c.get("/api/setup").json()["steps"][0]["status"] == "ok"
        assert yaml.safe_load(paths.pc_station_file.read_text(encoding="utf-8"))["name"] == "9号機"
        assert c.put("/api/this-pc", json={"name": " "}).status_code == 422

        # another kind of machine: written now, applies at the next start (no restart in a test client)
        monkeypatch.setattr(lifecycle, "request_restart", lambda *a, **k: False)
        r = c.put("/api/this-pc/template", json={"template": "ic4x2-sio"}).json()
        assert (r["template"], r["file_template"], r["restarting"]) == ("simulated", "ic4x2-sio", False)
        assert c.put("/api/this-pc/template", json={"template": "nope"}).status_code == 404


def test_api_development_station_is_read_only(tmp_path: Path) -> None:
    from aikensa.api.app import create_app

    make(tmp_path)
    app = create_app(Settings(station="devx", home=tmp_path), configure_logging=False)
    with TestClient(app) as c:
        r = c.get("/api/this-pc").json()
        assert (r["source"], r["name_set"], r["file"]) == ("dev", True, "config/stations/devx.yaml")
        assert c.put("/api/this-pc", json={"name": "x"}).status_code == 409
        assert c.put("/api/this-pc/template", json={"template": "simulated"}).status_code == 409
