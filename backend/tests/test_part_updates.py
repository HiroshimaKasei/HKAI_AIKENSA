"""Part settings on the model repository (アセット管理): the publishing PC sends a part, a station sees it
and takes it by hand - never by itself -, an earlier version can be taken again, and only lists signed for
part settings by a known PC are read."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.model_updates import settings as cfg
from aikensa.model_updates.part_releases import CONTEXT, HEAD, PartsRelease
from aikensa.model_updates.release import RELEASE_FILE, new_key, public_key, sign
from tests.test_model_import import PART
from tests.test_model_updates import Pc, _fake_checkpoints, maker, share  # noqa: F401  (fixtures)


def app(home: Path) -> TestClient:
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings
    from tests.conftest import TEST_STATION

    f = home / "config" / "stations" / "test.yaml"
    if not f.is_file():
        f.write_text(TEST_STATION, encoding="utf-8")
    return TestClient(create_app(Settings(station="test", home=home), configure_logging=False))


def rows(c: TestClient, **params: Any) -> dict[str, dict[str, Any]]:
    r = c.get("/api/part-updates", params=params)
    assert r.status_code == 200, r.text
    return {x["file_id"]: x for x in r.json()["rows"]}


def take(c: TestClient, number: int | None = None) -> dict[str, Any]:
    up = c.post("/api/part-updates/take", json={"file_id": "TP2", "number": number})
    assert up.status_code == 200, up.text
    res = c.post(f"/api/part-updates/take/{up.json()['token']}/apply")
    assert res.status_code == 200, res.text
    return res.json()


def wait_models(c: TestClient) -> None:
    for _ in range(100):
        if c.get("/api/model-updates").json()["job"]["state"] != "running":
            return
        threading.Event().wait(0.05)


def edit(pc: Pc, name: str) -> None:
    pc.part_file.write_text(
        yaml.safe_dump({**PART, "name": {"ja": name, "en": name}}, allow_unicode=True), encoding="utf-8"
    )


@pytest.fixture
def line(tmp_path: Path, maker: Pc) -> Pc:  # noqa: F811
    """A new station: connected to the repository, no parts yet."""
    return Pc(tmp_path / "line", part=None).follow(maker)


def test_publish_check_take_and_go_back(maker: Pc, line: Pc) -> None:  # noqa: F811
    with app(maker.paths.home) as c:
        r = rows(c, publishing=True)["TP2"]
        assert r["state"] == "only_here" and r["problem"] is None and r["models_unpublished"] == []
        out = c.post("/api/part-updates/publish", json={"file_ids": ["TP2"], "note": "first"}).json()
        assert out["done"] == ["TP2"] and out["state"]["rows"][0]["state"] == "same"
        again = c.post("/api/part-updates/publish", json={"file_ids": ["TP2"]})
        assert again.status_code == 409 and again.json()["detail"]["code"] == "nothing"

    with app(line.paths.home) as c:
        r = rows(c, check=True)["TP2"]
        assert r["state"] == "new" and [v["note"] for v in r["versions"]] == ["first"]
        assert r["numbers"] == [PART["part_number"]]
        res = take(c)
        assert res["result"]["imported"] == ["TP2"] and res["state"]["rows"][0]["state"] == "same"
        wait_models(c)
        assert line.part_file.read_bytes() == maker.part_file.read_bytes()

    edit(maker, "二回目")
    with app(maker.paths.home) as c:
        assert rows(c)["TP2"]["state"] == "changed"
        c.post("/api/part-updates/publish", json={"file_ids": ["TP2"], "note": "second"})
    before = line.part_file.read_bytes()
    with app(line.paths.home) as c:
        r = rows(c, check=True)["TP2"]
        assert r["state"] == "update" and r["here_number"] == 1 and r["taken"] == 1
        assert [v["number"] for v in r["versions"]] == [2, 1]
        line.updates.check(wait=True)  # the timer of the models takes no part file
        assert line.part_file.read_bytes() == before
        take(c)
        assert "二回目" in line.part_file.read_text("utf-8") and rows(c)["TP2"]["state"] == "same"
        take(c, number=1)  # the wrong one came: back to version 1
        assert line.part_file.read_bytes() == before
        r = rows(c)["TP2"]
        assert r["state"] == "update" and r["here_number"] == 1

        edit(line, "この PC で変えた")
        assert rows(c)["TP2"]["state"] == "changed"
        assert list((line.paths.data_dir / "backups").iterdir())  # every replaced file is kept


def test_what_cannot_be_published(maker: Pc) -> None:  # noqa: F811
    edit(maker, "x")
    raw = yaml.safe_load(maker.part_file.read_text("utf-8"))
    raw["status"] = "draft"
    raw["models"]["extra"] = {"alias": "TP2/extra@current", "task": "classify"}
    maker.part_file.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with app(maker.paths.home) as c:
        r = rows(c, publishing=True)["TP2"]
        assert r["draft"] and r["problem"]["code"] == "draft"
        assert r["models_unpublished"] == ["TP2/extra@current"]  # publish the model of a new check too
        out = c.post("/api/part-updates/publish", json={"file_ids": ["TP2"]})
        assert out.status_code == 409 and out.json()["detail"]["code"] == "draft"


def test_only_part_lists_of_known_publishers(maker: Pc, line: Pc, share: Path) -> None:  # noqa: F811
    with app(maker.paths.home) as c:
        c.post("/api/part-updates/publish", json={"file_ids": ["TP2"]})
    good = (share / HEAD).read_bytes()
    rel = PartsRelease.model_validate_json(json.loads(good)["release"])

    with app(line.paths.home) as c:
        assert rows(c, check=True)["TP2"]["state"] == "new"

        stranger = new_key()  # a list signed by a PC this station does not know
        (share / HEAD).write_bytes(sign(rel.model_copy(update={"number": 5}), stranger, CONTEXT))
        s = c.get("/api/part-updates", params={"check": True}).json()
        assert s["problem"]["code"] == "bad_signature" and s["rows"][0]["state"] == "new"
        assert public_key(stranger) not in cfg.load(line.paths).publishers

        (share / HEAD).write_bytes((share / RELEASE_FILE).read_bytes())  # a model release is no part list
        assert c.get("/api/part-updates", params={"check": True}).json()["problem"]["code"] == "bad_signature"

        secret = cfg.load(maker.paths).secret("signing_key") or ""
        (share / HEAD).write_bytes(sign(rel.model_copy(update={"number": 3}), secret, CONTEXT))
        assert c.get("/api/part-updates", params={"check": True}).json()["problem"] is None
        (share / HEAD).write_bytes(good)  # list 1 again after list 3: refused
        assert c.get("/api/part-updates", params={"check": True}).json()["problem"]["code"] == "older"


def write(pc: Pc, **changes: Any) -> None:
    pc.part_file.write_text(yaml.safe_dump({**PART, **changes}, allow_unicode=True), encoding="utf-8")


def crop(pc: Pc) -> list[int]:
    return yaml.safe_load(pc.part_file.read_text("utf-8"))["image"]["rect"]


def take_with(c: TestClient, **choice: Any) -> dict[str, Any]:
    up = c.post("/api/part-updates/take", json={"file_id": "TP2"}).json()
    res = c.post(f"/api/part-updates/take/{up['token']}/apply", json=choice)
    assert res.status_code == 200, res.text
    return {"plan": up["plan"]["parts"][0], **res.json()}


def test_archive_restore_and_delete(maker: Pc, line: Pc, share: Path) -> None:  # noqa: F811
    with app(maker.paths.home) as c:
        c.post("/api/part-updates/publish", json={"file_ids": ["TP2"]})
        packages = list((share / "parts").iterdir())
        assert len(packages) == 1
        out = c.post("/api/part-updates/archive", json={"file_ids": ["TP2"]}).json()
        assert out["done"] == ["TP2"] and out["state"]["rows"][0]["state"] == "archived"
    with app(line.paths.home) as c:
        assert "TP2" not in rows(c, check=True)  # withdrawn: a PC without it no longer sees it
    with app(maker.paths.home) as c:
        assert c.post("/api/part-updates/restore", json={"file_ids": ["TP2"]}).json()["done"] == ["TP2"]
    with app(line.paths.home) as c:
        assert rows(c, check=True)["TP2"]["state"] == "new"
        take(c)
    with app(maker.paths.home) as c:
        c.post("/api/part-updates/archive", json={"file_ids": ["TP2"]})
    with app(line.paths.home) as c:
        r = rows(c, check=True)["TP2"]  # a PC that has it sees that it was withdrawn, and keeps its file
        assert r["state"] == "archived" and r["archived"] and line.part_file.is_file()

    with app(maker.paths.home) as c:
        out = c.post("/api/part-updates/delete", json={"file_ids": ["TP2"]}).json()
        assert out["done"] == ["TP2"] and out["state"]["rows"][0]["state"] == "only_here"
        assert not packages[0].exists() and maker.part_file.is_file()  # gone from the server, not from the PC
        again = c.post("/api/part-updates/delete", json={"file_ids": ["TP2"]})
        assert again.status_code == 409 and again.json()["detail"]["code"] == "unknown"
        assert c.post("/api/part-updates/publish", json={"file_ids": ["TP2"]}).json()["done"] == ["TP2"]
    with app(line.paths.home) as c:
        r = rows(c, check=True)["TP2"]
        assert r["state"] == "same" and [v["number"] for v in r["versions"]] == [6]


def test_crop_and_camera_offsets_are_chosen_per_pc(maker: Pc, line: Pc) -> None:  # noqa: F811
    from aikensa.calibration.store import CalibrationStore
    from aikensa.domain.calibration import MergeAdjust, PartAdjust

    def offset(pc: Pc, dx: float) -> None:
        store = CalibrationStore.for_station(pc.paths.calibration_dir, "test")
        store.save_part_adjust(
            PartAdjust(
                recipe_id="TP2",
                profile="default",
                cameras={"cam1": MergeAdjust(dx=dx)},
                updated_at=datetime.now(),
            )
        )

    def own_offset(pc: Pc) -> float | None:
        pa = CalibrationStore.for_station(pc.paths.calibration_dir, "test").load_part_adjust("TP2")
        return pa.cameras["cam1"].dx if pa else None

    offset(maker, 12.0)
    with app(maker.paths.home) as c:
        c.post("/api/part-updates/publish", json={"file_ids": ["TP2"]})
    with app(line.paths.home) as c:
        rows(c, check=True)
        res = take_with(c, crop=True, offsets=True)
        assert res["plan"]["offsets"] == "new" and res["result"]["offsets_written"] == ["TP2"]
        assert own_offset(line) == 12.0
        r = rows(c)["TP2"]
        assert r["server_offsets"] and r["offsets_same"] and r["crop_same"]

        write(line, image={"rect": [5, 5, 200, 60]})  # this PC's own crop is no change of the part
        r = rows(c)["TP2"]
        assert r["state"] == "same" and r["crop_same"] is False

    write(maker, image={"rect": [10, 0, 200, 60]}, mm_per_px=0.4)
    offset(maker, 20.0)
    with app(maker.paths.home) as c:
        assert rows(c, publishing=True)["TP2"]["publishable"]
        c.post("/api/part-updates/publish", json={"file_ids": ["TP2"], "note": "mm/px"})
    with app(line.paths.home) as c:
        assert rows(c, check=True)["TP2"]["state"] == "update"
        res = take_with(c, crop=False, offsets=False)  # the new values, this PC's crop and offset
        assert res["plan"]["crop"] == "changed" and res["result"]["crops_kept"] == ["TP2"]
        assert crop(line) == [5, 5, 200, 60] and own_offset(line) == 12.0
        assert yaml.safe_load(line.part_file.read_text("utf-8"))["mm_per_px"] == 0.4
        r = rows(c)["TP2"]
        assert r["state"] == "same" and r["crop_same"] is False and r["offsets_same"] is False
        take_with(c, crop=True, offsets=True)
        assert crop(line) == [10, 0, 200, 60] and own_offset(line) == 20.0


def test_zip_import_can_keep_this_pcs_crop(maker: Pc, line: Pc) -> None:  # noqa: F811
    with app(maker.paths.home) as c:
        package = c.get("/api/transfer/export", params={"models": False}).content
    write(line, image={"rect": [7, 7, 200, 60]}, mm_per_px=0.3)
    with app(line.paths.home) as c:
        up = c.post("/api/transfer/import", content=package).json()
        assert up["plan"]["parts"][0]["crop"] == "changed"
        res = c.post(
            f"/api/transfer/import/{up['token']}/apply",
            json={"overwrite": True, "crop": False, "model_repo": True},
        ).json()
        assert res["crops_kept"] == ["TP2"]
    raw = yaml.safe_load(line.part_file.read_text("utf-8"))
    assert raw["image"]["rect"] == [7, 7, 200, 60] and raw["mm_per_px"] == 0.5
