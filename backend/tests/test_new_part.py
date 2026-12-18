"""新規品番: a new part file as a draft (copy / template), its checklist and test, 公開, removing a draft."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.engine import new_part as N
from aikensa.imageio import imwrite
from aikensa.inference.backend import FakeBackend
from aikensa.inference.registry import ModelRegistry

from .test_production import GOOD, REPO_ROOT, TEST_PART, prod_home  # noqa: F401

SOURCE: dict[str, Any] = {
    **json.loads(json.dumps(TEST_PART)),
    "part_number": "SRC-RH",
    "customer": "TEST",
    "vehicle": "V1",
    "models": {"clip": {"alias": "SRC/clip@current", "task": "detect"}},
    "legacy": {"result_dir": "SRC_LEGACY_NAME"},
    "variants": {
        "RH": {},
        "LH": {"part_number": "SRC-LH", "side": "LH", "spec": {"pitch": [21.0, 21.0], "tol": [0.5, 0.5]}},
    },
}


@pytest.fixture
def new_home(prod_home: Path) -> Path:  # noqa: F811
    station = prod_home / "config" / "stations" / "prod.yaml"
    text = station.read_text(encoding="utf-8").replace("parts: { enabled: [TP1] }", "parts: { enabled: all }")
    station.write_text(text, encoding="utf-8")
    shutil.copytree(REPO_ROOT / "config" / "part_templates", prod_home / "config" / "part_templates")
    d = prod_home / "data" / "parts" / "TEST" / "V1"
    d.mkdir(parents=True)
    (d / "SRC.yaml").write_text(yaml.safe_dump(SOURCE, allow_unicode=True), encoding="utf-8")
    # a model the registry knows (its checkpoint info cached, so it counts as ready)
    reg = ModelRegistry(prod_home / "data" / "models")
    e = reg.add(prod_home / "data" / "models" / "clip.pt", alias="SRC/clip@current")
    info = prod_home / "data" / "models" / "info" / f"{e.sha256}.json"
    info.parent.mkdir(parents=True, exist_ok=True)
    info.write_text(json.dumps({"task": "detect", "names": {"0": "c"}}), encoding="utf-8")
    return prod_home


def _client(home: Path) -> tuple[TestClient, Any]:
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    app = create_app(Settings(station="prod", home=home), configure_logging=False)
    return TestClient(app), app


def _new(**over: Any) -> dict[str, Any]:
    body = {"file_id": "NEW1", "part_number": "NEW-1", "name_ja": "新しい部品", "name_en": "New part",
            "side": "LH", "customer": "TEST", "vehicle": "V2",
            "source": "SRC/LH", "models": "own"}  # fmt: skip
    return {**body, **over}


def test_copy_is_a_hidden_draft_until_published(new_home: Path) -> None:
    client, app = _client(new_home)
    with client:
        rt = app.state.aikensa.runtime
        r = client.post("/api/part-files", json=_new())
        assert r.status_code == 200, r.text
        assert r.json()["linked"] == ["NEW1/clip@current"]
        f = new_home / "data" / "parts" / "TEST" / "V2" / "NEW1.yaml"
        raw = yaml.safe_load(f.read_text(encoding="utf-8"))
        # the LH part's own values, a new identity, no legacy block (MySQL partName), no variants
        assert raw["status"] == "draft" and raw["part_number"] == "NEW-1" and raw["side"] == "LH"
        assert raw["spec"]["pitch"] == [21.0, 21.0] and "legacy" not in raw and "variants" not in raw
        assert raw["models"]["clip"]["alias"] == "NEW1/clip@current"
        reg = rt.inspector.registry
        assert reg.resolve_alias("NEW1/clip@current").sha256 == reg.resolve_alias("SRC/clip@current").sha256
        info = {p["id"]: p for p in client.get("/api/parts").json()}
        assert info["NEW1"]["status"] == "draft" and info["SRC/RH"]["status"] == "released"

        # same file name / part number again: refused
        assert client.post("/api/part-files", json=_new(part_number="X")).status_code == 422
        taken = _new(file_id="NEW2", part_number="SRC-RH")  # a part number that exists
        assert client.post("/api/part-files", json=taken).status_code == 422
        # a draft cannot be inspected
        assert client.put("/api/production/part", json={"recipe_id": "NEW1"}).status_code == 409
        setup = client.get("/api/setup").json()
        parts = next(s for s in setup["steps"] if s["key"] == "parts")
        assert "NEW1" not in [i["label"] for i in parts["items"]]  # a draft does not hold up the setup

        c = client.get("/api/part-files/NEW1/draft").json()
        st = {i["key"]: i["status"] for i in c["items"]}
        assert c["draft"] and c["publishable"] and c["created"]["source"] == "SRC/LH"
        assert st == {"identity": "ok", "images": "warn", "crop": "warn", "scale": "warn", "clips": "warn",
                      "models": "ok", "test": "warn"}  # fmt: skip
        # the part page edits the new file like any other: a pitch value, then a variant (it stays a draft)
        assert client.put("/api/parts/NEW1/nominal", json={"spec": [22.0, 21.0]}).status_code == 200
        st = {i["key"]: i["status"] for i in client.get("/api/part-files/NEW1/draft").json()["items"]}
        assert st["clips"] == "ok" and st["crop"] == "warn"
        add = {"id": "RH", "part_number": "NEW-1R", "name_ja": "新しい部品 RH", "side": "RH", "base_id": "LH"}
        assert client.post("/api/part-files/NEW1/variants", json=add).status_code == 200
        info = {p["id"]: p["status"] for p in client.get("/api/parts").json()}
        assert info["NEW1/LH"] == info["NEW1/RH"] == "draft"
        assert client.post("/api/part-files/NEW1/undo").status_code == 200  # back to one part, NEW1

        # the test needs OK_ / NG_ images of the part from データ収集
        assert client.post("/api/part-files/NEW1/draft/test").status_code == 422
        ds = new_home / "data" / "datasets" / "NEW-1"
        img = np.zeros((60, 200, 3), np.uint8)
        imwrite(ds / "OK_20261214_101530_123_NEW1.png", img)  # データ収集 names (prefix, time, part)
        imwrite(ds / "NG_20261214_101531_456_NEW1.png", img)
        imwrite(ds / "OK_20261214_101532_789_XNEW1.png", img)  # another part
        rt.inspector._backend = FakeBackend(detections={"clip": GOOD})  # 20 mm pitches: NG for 21 mm
        c = client.post("/api/part-files/NEW1/draft/test").json()
        assert c["images"]["ok"] == 1 and c["images"]["ng"] == 1
        assert (c["test"]["total"], c["test"]["passed"]) == (2, 1)
        assert {r["expected"]: r["passed"] for r in c["test"]["rows"]} == {"OK": False, "NG": True}
        assert results_empty(rt)  # a test writes no results

        # 公開: on 品番選択, can be inspected; 元に戻す makes it a draft again
        c = client.post("/api/part-files/NEW1/publish").json()
        assert not c["draft"] and "status" not in yaml.safe_load(f.read_text(encoding="utf-8"))
        assert client.put("/api/production/part", json={"recipe_id": "NEW1"}).status_code == 200
        assert client.delete("/api/part-files/NEW1").status_code == 409  # selected
        client.put("/api/production/part", json={"recipe_id": None})
        # a released part made by mistake: deleted (to the part history) and put back
        before = f.read_bytes()
        assert client.delete("/api/part-files/NEW1").status_code == 200 and not f.exists()
        gone = client.get("/api/deleted-parts").json()
        assert [(d["file_id"], d["draft"], d["exists"]) for d in gone] == [("NEW1", False, False)]
        r = client.post(f"/api/deleted-parts/NEW1/{gone[0]['stamp']}/restore")
        assert r.status_code == 200 and f.read_bytes() == before
        assert client.get("/api/deleted-parts").json() == []
        assert client.post("/api/part-files/NEW1/undo").status_code == 200
        assert yaml.safe_load(f.read_text(encoding="utf-8"))["status"] == "draft"
        r = client.delete("/api/part-files/NEW1")
        assert r.status_code == 200 and not f.exists() and Path(r.json()["moved_to"]).is_file()
        assert [d["draft"] for d in client.get("/api/deleted-parts").json()] == [True]


def results_empty(rt: Any) -> bool:
    return rt.results.recent() == []


def test_shipped_templates_make_valid_drafts(new_home: Path) -> None:
    client, _ = _client(new_home)
    with client:
        tpl = client.get("/api/part-templates").json()
        ids = [t["id"] for t in tpl]
        assert ids == ["clip_pitch_ends", "clip_pitch_katabu", "clip_pitch_height", "clip_to_clip"]
        for i, t in enumerate(tpl):
            fid = f"T{i}"
            body = _new(file_id=fid, part_number=f"T-{i}", source=None, template=t["id"], side=None)
            r = client.post("/api/part-files", json=body)
            assert r.status_code == 200, r.text
            raw = yaml.safe_load((new_home / r.json()["part_file"]).read_text(encoding="utf-8"))
            assert raw["status"] == "draft" and "side" not in raw
            assert all(m["alias"].startswith(f"{fid}/") for m in raw["models"].values())
            # the part page can edit it (clip chain), but it cannot be published without models
            chain = client.get(f"/api/parts/{fid}/clip-chain").json()
            assert chain["available"]
            if t["id"] == "clip_pitch_height":  # one height column per clip, not in TOTAL
                assert chain["height"]["reference"] == "box_centre" and chain["total_of"] == "no_tables"
                assert [c["key"] for c in chain["columns"] if c["kind"] == "table"] == [
                    "height@C1", "height@C2", "height@C3",
                ]  # fmt: skip
            c = client.get(f"/api/part-files/{fid}/draft").json()
            assert c["blockers"] == ["models"] and not c["publishable"]
            assert client.post(f"/api/part-files/{fid}/publish").status_code == 422


def test_shared_models_keep_the_source_alias(new_home: Path) -> None:
    client, _ = _client(new_home)
    with client:
        r = client.post("/api/part-files", json=_new(models="share", source="SRC/RH", side=None))
        assert r.status_code == 200 and r.json()["linked"] == []
        raw = yaml.safe_load((new_home / r.json()["part_file"]).read_text(encoding="utf-8"))
        assert raw["models"]["clip"]["alias"] == "SRC/clip@current"
        # a file with variants needs one of its parts; both a source and a template is refused
        whole = _new(file_id="N3", part_number="N3", source="SRC")
        assert client.post("/api/part-files", json=whole).status_code == 422
        both = _new(file_id="N4", part_number="N4", template="clip_to_clip")
        assert client.post("/api/part-files", json=both).status_code == 422
        bad = _new(file_id="N5", part_number="N5", vehicle="../x")
        assert client.post("/api/part-files", json=bad).status_code == 422


def test_an_old_history_of_the_same_name_is_put_aside(new_home: Path) -> None:
    old = new_home / "data" / "part_history" / "NEW1"
    old.mkdir(parents=True)
    (old / "20260101-000000-000000.yaml").write_text("part_number: OLD\n", encoding="utf-8")
    client, _ = _client(new_home)
    with client:
        assert client.post("/api/part-files", json=_new()).status_code == 200
        assert client.get("/api/part-files/NEW1/variants").json()["backups"] == 0  # nothing to undo into
        assert any(p.name.startswith("NEW1.before-") for p in old.parent.iterdir())


def test_dataset_images_match_the_whole_part_name(tmp_path: Path) -> None:
    names = (
        "OK_20261214_101530_123_TP1.png",
        "NG_HANIRE_20261214_101530_124_TP1.png",
        "OK_20261214_101530_125_X_TP1.png",
        "20261214_101530_126_TP1-RH.jpg",
        "notes_TP1.png",
    )
    for name in names:
        imwrite(tmp_path / "a" / name, np.zeros((4, 4, 3), np.uint8))
    got = N.dataset_images(tmp_path, ["TP1", "TP1/RH"])
    assert sorted((Path(g["path"]).name, g["expected"]) for g in got) == [
        ("20261214_101530_126_TP1-RH.jpg", None),
        ("NG_HANIRE_20261214_101530_124_TP1.png", "NG"),
        ("OK_20261214_101530_123_TP1.png", "OK"),
    ]


def test_deleted_part_comes_back_with_pictures_and_never_over_another(new_home: Path) -> None:
    from aikensa.core.paths import AppPaths
    from aikensa.engine import part_trash
    from aikensa.engine.library import PartLibrary
    from aikensa.engine.part_edit import PartEditError

    paths = AppPaths(home=new_home, data_dir=new_home / "data")
    files = PartLibrary.of(paths).files()
    fid, pf = next((k, v) for k, v in files.items() if not v.builtin)
    assert pf.path is not None
    pic = pf.path.with_suffix(".jpg")
    pic.write_bytes(b"jpeg")
    text = pf.path.read_bytes()
    e = part_trash.delete(paths, pf, paths.parts_dir)
    assert not pf.path.exists() and not pic.exists() and e.files == [pf.path.name, pic.name]
    builtin = next((v for v in PartLibrary.of(paths).files().values() if v.builtin), None)
    if builtin is not None:
        with pytest.raises(PartEditError):
            part_trash.delete(paths, builtin, paths.parts_dir)

    pf.path.write_bytes(text)  # a new part with the same file id meanwhile
    with pytest.raises(PartEditError):
        part_trash.restore(paths, fid, e.stamp, {fid}, paths.parts_dir)
    pf.path.unlink()
    part_trash.restore(paths, fid, e.stamp, set(), paths.parts_dir)
    assert pf.path.read_bytes() == text and pic.read_bytes() == b"jpeg" and part_trash.deleted(paths) == []
