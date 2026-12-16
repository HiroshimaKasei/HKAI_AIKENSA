"""Importing a checkpoint and linking it to a recipe model slot (Models page)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]

PART = {
    "part_number": "TP-2",
    "name": {"ja": "テスト部品", "en": "Test part"},
    "image": {"rect": [0, 0, 200, 60]},
    "mm_per_px": 0.5,
    "models": {
        "clip": {"alias": "TP2/clip@current", "task": "detect"},
        "hanire": {"alias": "TP2/hanire@current", "task": "classify"},
    },
    "pipeline": [
        {"id": "raw", "step": "detect_yolo", "model": "clip"},
        {"id": "clips", "step": "filter_sort", "source": "raw", "keep_classes": [0]},
        {
            "id": "hanire",
            "step": "crop_classify",
            "source": "clips",
            "model": "hanire",
            "classes": {"OK": "OK", "HANIRE": "NG"},
        },
        {"id": "pitch", "step": "pitch_chain", "chain": "clips"},  # the clip chain (クリップ構成)
        {"id": "pitch_ok", "step": "tolerance_check", "source": "pitch", "spec": "pitch", "tol": "tol"},
    ],
    "spec": {"pitch": [20.0, 20.0], "tol": [0.5, 0.5]},
    "verdict": [
        {"when": "fail(hanire)", "reason": "CLIP_HALF_INSERTED"},
        {"when": "fail(pitch_ok)", "reason": "CLIP_PITCH_NG"},
    ],
}


def _classifier(path: Path, names: dict[int, str]) -> Path:
    """A tiny, untrained ultralytics classification checkpoint (built offline from the bundled yaml)."""
    import torch
    from ultralytics.nn.tasks import ClassificationModel

    m = ClassificationModel("yolov8n-cls.yaml", nc=len(names), verbose=False)
    m.names = names
    train = {"imgsz": 64, "task": "classify"}
    torch.save({"model": m, "ema": None, "train_args": train, "date": "2026-12-08", "version": "8.3"}, path)
    return path


@pytest.fixture(scope="module")
def checkpoints(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("ckpt")
    return {
        "good": _classifier(d / "hanire_v2.pt", {0: "OK", 1: "HANIRE"}),
        "renamed": _classifier(d / "hanire_v3.pt", {0: "GOOD", 1: "HALF"}),
    }


@pytest.fixture
def client(home: Path) -> Iterator[TestClient]:
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    d = home / "data" / "parts" / "TEST"
    d.mkdir(parents=True)
    reasons = (REPO_ROOT / "config" / "reasons.yaml").read_text(encoding="utf-8")
    (home / "config" / "reasons.yaml").write_text(reasons, encoding="utf-8")
    (d / "TP2.yaml").write_text(yaml.safe_dump(PART, allow_unicode=True), encoding="utf-8")
    app = create_app(Settings(station="test", home=home), configure_logging=False)
    with TestClient(app) as c:
        yield c


def _import(client: TestClient, path: Path, name: str | None = None) -> Any:
    return client.post(
        "/api/models/import",
        params={"filename": name or path.name},
        content=path.read_bytes(),
        headers={"Content-Type": "application/octet-stream"},
    )


def test_import_sent_in_pieces(client: TestClient, checkpoints: dict[str, Path], home: Path) -> None:
    """The UI sends checkpoints in pieces (/api/uploads) so the station window never holds a whole file."""
    data = checkpoints["good"].read_bytes()
    uid = client.post("/api/uploads").json()["id"]
    half = len(data) // 2
    assert client.put(f"/api/uploads/{uid}", params={"offset": 0}, content=data[:half]).status_code == 200
    assert client.put(f"/api/uploads/{uid}", params={"offset": half}, content=data[half:]).status_code == 200
    r = client.post("/api/models/import", params={"filename": "hanire_v2.pt", "upload": uid})
    assert r.status_code == 200, r.text
    assert r.json()["sha256"] == _import(client, checkpoints["good"]).json()["sha256"]
    assert not list((home / "data" / "uploads").glob("*.part"))
    empty = client.post("/api/uploads").json()["id"]
    assert client.post("/api/models/import", params={"filename": "x.pt", "upload": empty}).status_code == 422


def test_import_link_and_rollback(client: TestClient, checkpoints: dict[str, Path], home: Path) -> None:
    r = _import(client, checkpoints["good"])
    assert r.status_code == 200, r.text
    good = r.json()
    assert good["info"]["task"] == "classify" and good["info"]["names"] == {"0": "OK", "1": "HANIRE"}
    assert good["file"].endswith("-hanire_v2.pt") and good["aliases"] == []
    assert not list((home / "data" / "models" / "incoming").iterdir())  # the upload was moved / removed
    assert _import(client, checkpoints["good"]).json()["sha256"] == good["sha256"]  # idempotent

    body = {"recipe_id": "TP2", "model": "hanire", "sha256": good["sha256"]}
    dry = client.post("/api/models/assign", json=body).json()
    assert dry["ok"] and not dry["applied"] and dry["current_sha256"] is None
    assert {c["key"]: c["status"] for c in dry["classes"]} == {"OK": "ok", "HANIRE": "ok"}

    done = client.post("/api/models/assign", json={**body, "dry_run": False, "note": "v2"}).json()
    assert done["applied"]
    assert (
        client.get("/api/models/detail", params={"alias": "TP2/hanire@current"}).json()["sha256"]
        == good["sha256"]
    )

    # a checkpoint with other class names: a warning, linking needs force
    renamed = _import(client, checkpoints["renamed"]).json()
    body2 = {**body, "sha256": renamed["sha256"], "dry_run": False}
    r = client.post("/api/models/assign", json=body2)
    assert r.status_code == 409 and "HANIRE" in r.json()["detail"]
    assert client.post("/api/models/assign", json={**body2, "force": True, "note": "v3"}).json()["applied"]

    hist = client.get("/api/models/alias", params={"alias": "TP2/hanire@current"}).json()
    assert hist["sha256"] == renamed["sha256"] and hist["note"] == "v3" and hist["used_by"] == ["TP2"]
    assert [h["sha256"] for h in hist["history"]] == [good["sha256"]] and hist["history"][0]["note"] == "v2"

    # rollback = link the previous checkpoint again
    back = client.post("/api/models/assign", json={**body, "dry_run": False, "note": "rollback"}).json()
    assert back["applied"] and back["current_sha256"] == renamed["sha256"]
    assert (
        client.get("/api/models/alias", params={"alias": "TP2/hanire@current"}).json()["sha256"]
        == good["sha256"]
    )


def test_wrong_task_is_never_linked(client: TestClient, checkpoints: dict[str, Path]) -> None:
    sha = _import(client, checkpoints["good"]).json()["sha256"]
    body = {"recipe_id": "TP2", "model": "clip", "sha256": sha}
    r = client.post("/api/models/assign", json=body)
    assert r.status_code == 200, r.text
    dry = r.json()
    assert not dry["ok"] and "'detect' model" in dry["blocking"][0]
    r = client.post("/api/models/assign", json={**body, "dry_run": False, "force": True})
    assert r.status_code == 409
    assert client.post("/api/models/assign", json={**body, "model": "nope"}).status_code == 404


def test_import_rejects_non_checkpoints(client: TestClient, tmp_path: Path) -> None:
    junk = tmp_path / "junk.pt"
    junk.write_bytes(b"not a checkpoint")
    r = _import(client, junk)
    assert r.status_code == 422 and "cannot read" in r.json()["detail"]
    assert _import(client, junk, "model.exe").status_code == 422
    assert client.get("/api/models/all").json() == []


def test_link_a_model_from_a_check(client: TestClient, checkpoints: dict[str, Path], home: Path) -> None:
    """クリップ構成 → check panel → モデル: link a checkpoint with other class names and the check's class
    mapping in one step; a check cannot be switched on before its model is ready."""
    chain = client.get("/api/parts/TP2/clip-chain").json()
    row = next(c for c in chain["checks"] if c["id"] == "hanire")
    assert row["model_state"] == "missing" and row["enabled"]
    off_on = {"ops": [{"op": "enable_check", "check": "hanire", "on": False},
                      {"op": "enable_check", "check": "hanire", "on": True}]}  # fmt: skip
    r = client.post("/api/parts/TP2/clip-chain/preview", json=off_on)
    assert r.status_code == 422 and "no model is linked to 'hanire'" in r.json()["detail"]

    sha = _import(client, checkpoints["renamed"]).json()["sha256"]  # classes GOOD / HALF
    body = {"check": "hanire", "sha256": sha}
    dry = client.post("/api/parts/TP2/clip-chain/link-model", json=body).json()
    assert dry["model_classes"] == ["GOOD", "HALF"] and dry["classes"] == {"GOOD": "NG", "HALF": "NG"}
    assert dry["mapping_changes"] and dry["check"]["ok"] and not dry["applied"]  # its own classes: replaced

    f = home / "data" / "parts" / "TEST" / "TP2.yaml"
    before = f.read_text(encoding="utf-8")
    r = client.post(
        "/api/parts/TP2/clip-chain/link-model",
        json={**body, "dry_run": False, "classes": {"GOOD": "OK"}},
    )
    assert r.status_code == 409 and "HALF" in r.json()["detail"]
    assert f.read_text(encoding="utf-8") == before  # nothing written

    done = client.post(
        "/api/parts/TP2/clip-chain/link-model",
        json={**body, "dry_run": False, "classes": {"GOOD": "OK", "HALF": "NG"}, "note": "retrained"},
    ).json()
    assert done["applied"]
    assert yaml.safe_load(f.read_text(encoding="utf-8"))["pipeline"][2]["classes"] == {
        "GOOD": "OK",
        "HALF": "NG",
    }
    alias = client.get("/api/models/alias", params={"alias": "TP2/hanire@current"}).json()
    assert alias["sha256"] == sha and alias["note"] == "retrained"
    chain = client.get("/api/parts/TP2/clip-chain").json()
    row = next(c for c in chain["checks"] if c["id"] == "hanire")
    assert row["model_state"] == "ok" and row["unmapped"] == []
    slot = next(m for m in chain["classifiers"] if m["name"] == "hanire")
    assert slot["sha256"] == sha and slot["note"] == "retrained" and slot["file"].endswith("hanire_v3.pt")
    assert client.post("/api/parts/TP2/clip-chain/preview", json=off_on).status_code == 200  # ready now

    # the model linked again with the old classes: the mapping no longer covers them
    good = _import(client, checkpoints["good"]).json()["sha256"]
    client.post("/api/models/assign", json={"recipe_id": "TP2", "model": "hanire", "sha256": good,
                                            "dry_run": False, "force": True})  # fmt: skip
    row = next(c for c in client.get("/api/parts/TP2/clip-chain").json()["checks"] if c["id"] == "hanire")
    assert row["model_state"] == "classes" and row["unmapped"] == ["OK", "HANIRE"]
    assert (
        client.post("/api/parts/TP2/clip-chain/link-model", json={**body, "check": "nope"}).status_code == 404
    )


def test_new_check_that_is_off_gets_its_model_on_the_models_page(
    client: TestClient, checkpoints: dict[str, Path]
) -> None:
    """検査を追加 saves a check without a model switched off: its empty slot must be on the Models page."""
    op = {"op": "add_check", "id": "flip", "model": "flip", "classes": {"OK": "OK", "HANIRE": "NG"},
          "crop_size": 84, "reason": "KATABU_CLIP_FLIPPED"}  # fmt: skip
    r = client.put("/api/parts/TP2/clip-chain", json={"ops": [op]})
    assert r.status_code == 200, r.text
    slots = {m["name"]: m for m in client.get("/api/parts/TP2/models").json()["models"]}
    assert slots["flip"]["off"] and slots["flip"]["status"] == "not_registered"
    assert not slots["hanire"]["off"]
    # a check that is off never makes the part "not ready"
    status = next(s for s in client.get("/api/part-status").json() if s["recipe_id"] == "TP2")
    assert "flip" not in [m["name"] for m in status["models"]]

    sha = _import(client, checkpoints["renamed"]).json()["sha256"]
    body = {"recipe_id": "TP2", "model": "flip", "sha256": sha}
    wrong = client.post("/api/models/assign", json=body).json()
    assert not wrong["ok"] and "HANIRE" in wrong["warnings"][0]  # its classes are checked although it is off
    sha = _import(client, checkpoints["good"]).json()["sha256"]
    done = client.post("/api/models/assign", json={**body, "sha256": sha, "dry_run": False}).json()
    assert done["ok"] and done["applied"]  # no "link despite the warnings"
    on = {"ops": [{"op": "enable_check", "check": "flip", "on": True}]}
    assert client.put("/api/parts/TP2/clip-chain", json=on).status_code == 200
    slots = {m["name"]: m for m in client.get("/api/parts/TP2/models").json()["models"]}
    assert not slots["flip"]["off"] and slots["flip"]["status"] == "ok"
