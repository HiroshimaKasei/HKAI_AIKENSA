"""Part settings on the model repository (アセット管理): the publishing PC sends a part, a station sees it
and takes it by hand - never by itself -, an earlier version can be taken again, and only lists signed for
part settings by a known PC are read."""

from __future__ import annotations

import json
import shutil
import threading
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.domain.recipe import load_part_file
from aikensa.model_updates import settings as cfg
from aikensa.model_updates.part_releases import CONTEXT, HEAD, PartsRelease, content_of, crop_of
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
    """Change values of the part as it is on this PC (its classes may have names by now)."""
    now = yaml.safe_load(pc.part_file.read_text("utf-8")) if pc.part_file.is_file() else PART
    pc.part_file.write_text(yaml.safe_dump({**now, **changes}, allow_unicode=True), encoding="utf-8")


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


def test_the_camera_set_belongs_to_the_crop() -> None:
    """Another カメラ構成 on this PC is its own crop, not a changed part; published hashes stay."""
    f = next((Path(__file__).parent / "fixtures" / "library").rglob("828387YA6A.yaml"))
    a, b = load_part_file(f), load_part_file(f)
    b.raw["image"]["calibration_profile"] = "rear"
    assert content_of(a) == content_of(b) and crop_of(a) != crop_of(b)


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


# -- the 日常点検 gauge: comes with the program, only its PC values travel --------------------------------
GAUGE = "GAUGE_100MM"


def with_gauge(pc: Pc) -> Path:
    """The gauge as it comes with the program (config/builtin_parts); returns its file."""
    from tests.conftest import REPO_ROOT

    shutil.copytree(REPO_ROOT / "config" / "builtin_parts", pc.paths.builtin_parts_dir)
    return next(pc.paths.builtin_parts_dir.rglob(f"{GAUGE}.yaml"))


def gauge_values(pc: Pc, **values: Any) -> None:
    from aikensa.engine.part_settings import PartRegions, save_regions

    save_regions(pc.paths, "test", GAUGE, PartRegions.model_validate(values))


def gauge_file(pc: Pc) -> dict[str, Any]:
    from aikensa.engine.part_settings import regions_path

    return yaml.safe_load(regions_path(pc.paths, "test", GAUGE).read_text("utf-8"))


def gauge_offset(pc: Pc, dx: float | None = None) -> float | None:
    from aikensa.calibration.store import CalibrationStore
    from aikensa.domain.calibration import MergeAdjust, PartAdjust

    store = CalibrationStore.for_station(pc.paths.calibration_dir, "test")
    rid = f"{GAUGE}/1_LEFT"
    if dx is not None:
        cams = {"cam1": MergeAdjust(dx=dx)}
        store.save_part_adjust(
            PartAdjust(recipe_id=rid, profile="default", cameras=cams, updated_at=datetime.now())
        )
    pa = store.load_part_adjust(rid)
    return pa.cameras["cam1"].dx if pa else None


def take_gauge(c: TestClient, number: int | None = None, **choice: Any) -> dict[str, Any]:
    up = c.post("/api/part-updates/take", json={"file_id": GAUGE, "number": number})
    assert up.status_code == 200, up.text
    res = c.post(f"/api/part-updates/take/{up.json()['token']}/apply", json=choice)
    assert res.status_code == 200, res.text
    return {"plan": up.json()["plan"]["parts"][0], **res.json()}


V1 = {"image_rect": {"*": [500, 1300, 6000, 1300]}, "scale": {"*": 0.16},
      "regions": {"2_SEAM": {"gauge": [2000, 0, 1800, 1300]}}}  # fmt: skip
V2 = {"image_rect": {"*": [520, 1310, 6000, 1300]}, "scale": {"*": 0.161}, "rotation": {"*": 0.3}}


def test_daily_check_gauge_values_are_published_and_taken_by_hand(
    maker: Pc,  # noqa: F811
    line: Pc,
    share: Path,  # noqa: F811
) -> None:
    program = with_gauge(maker)
    shipped = program.read_bytes()
    gauge_values(maker, **V1, steps={"refine": {"margin_px": 20}})  # AI values stay on each PC
    gauge_offset(maker, 5.0)
    with app(maker.paths.home) as c:
        r = rows(c, publishing=True)[GAUGE]
        assert r["builtin"] and r["state"] == "only_here" and r["publishable"] and r["problem"] is None
        assert r["models_unpublished"] == []  # its models come with the model releases, not from here
        out = c.post("/api/part-updates/publish", json={"file_ids": [GAUGE], "note": "位置"}).json()
        assert out["done"] == [GAUGE]
        assert (
            c.post("/api/part-updates/publish", json={"file_ids": [GAUGE]}).json()["detail"]["code"]
            == "nothing"
        )
    with zipfile.ZipFile(next((share / "parts").iterdir())) as z:  # never the program's file
        names = z.namelist()
        assert (
            not [n for n in names if n.startswith("parts/")]
            and len([n for n in names if "offsets/" in n]) == 1
        )
        sent = yaml.safe_load(z.read(f"settings/parts/{GAUGE}.yaml"))
        assert "steps" not in sent and sent["image_rect"] == V1["image_rect"]
    assert program.read_bytes() == shipped

    line_program = with_gauge(line)
    gauge_values(line, image_rect={"*": [1, 1, 100, 100]}, steps={"refine": {"margin": 0.3}})
    with app(line.paths.home) as c:
        r = rows(c, check=True)[GAUGE]
        assert r["builtin"] and r["state"] == "changed" and r["crop_same"] is False and r["server_offsets"]
        line.updates.check(wait=True)  # nothing changes by itself
        assert gauge_file(line)["image_rect"] == {"*": [1, 1, 100, 100]} and gauge_offset(line) is None

        res = take_gauge(c, crop=False, offsets=True)  # only the camera offsets
        assert res["plan"]["builtin"] and res["plan"]["crop"] == "changed" and res["plan"]["offsets"] == "new"
        assert (
            res["result"]["offsets_written"] == [f"{GAUGE}/1_LEFT"]
            and res["result"]["settings_written"] == []
        )
        assert gauge_offset(line) == 5.0 and gauge_file(line)["image_rect"] == {"*": [1, 1, 100, 100]}
        r = rows(c)[GAUGE]  # it took the newest version and kept its own crop
        assert r["state"] == "same" and r["crop_same"] is False and r["offsets_same"] and r["taken"] == 1

        res = take_gauge(c, crop=True, offsets=False)  # now the crop values too
        assert res["result"]["settings_written"] == [GAUGE]
        mine = gauge_file(line)
        assert {k: mine.get(k) for k in V1} == V1 and mine["steps"] == {"refine": {"margin": 0.3}}
        insp = c.app.state.aikensa.runtime.inspector  # type: ignore[attr-defined]
        assert list(insp.recipe(f"{GAUGE}/2_SEAM").image.rect) == V1["image_rect"]["*"]
        r = rows(c)[GAUGE]
        assert r["state"] == "same" and r["crop_same"] and r["here_number"] == 1
    assert line_program.read_bytes() == shipped and not (line.paths.parts_dir / "DAILY_CHECK").exists()

    gauge_values(maker, **V2, steps={"refine": {"margin_px": 20}})
    with app(maker.paths.home) as c:
        r = rows(c, publishing=True)[GAUGE]
        assert r["state"] == "same" and r["crop_same"] is False and r["publishable"]
        assert c.post("/api/part-updates/publish", json={"file_ids": [GAUGE]}).json()["done"] == [GAUGE]
    with app(line.paths.home) as c:
        r = rows(c, check=True)[GAUGE]
        assert (
            r["state"] == "update"
            and r["here_number"] == 1
            and [v["number"] for v in r["versions"]] == [2, 1]
        )
        take_gauge(c, crop=True)
        assert gauge_file(line)["rotation"] == {"*": 0.3} and rows(c)[GAUGE]["here_number"] == 2
        take_gauge(c, number=1, crop=True)  # the wrong one came: back to version 1
        mine = gauge_file(line)
        assert {k: mine.get(k) for k in V1} == V1 and not mine.get("rotation")
        r = rows(c)[GAUGE]
        assert r["state"] == "update" and r["here_number"] == 1

    with app(maker.paths.home) as c:
        assert c.post("/api/part-updates/archive", json={"file_ids": [GAUGE]}).json()["done"] == [GAUGE]
    with app(line.paths.home) as c:
        assert rows(c, check=True)[GAUGE]["state"] == "archived"
    with app(maker.paths.home) as c:
        c.post("/api/part-updates/restore", json={"file_ids": [GAUGE]})
        out = c.post("/api/part-updates/delete", json={"file_ids": [GAUGE]}).json()
        assert out["done"] == [GAUGE] and rows(c)[GAUGE]["state"] == "only_here"
        assert not list((share / "parts").iterdir())
    assert program.read_bytes() == shipped and line_program.read_bytes() == shipped


def test_daily_check_gauge_tolerances_are_this_pcs_and_published(
    maker: Pc,  # noqa: F811
    line: Pc,
    share: Path,  # noqa: F811
) -> None:
    """The gauge's file comes with the program: its tolerances are saved on the PC (never in the file) and
    travel with its values in the asset manager."""
    program = with_gauge(maker)
    shipped = program.read_bytes()
    seam = f"{GAUGE}/2_SEAM"
    with app(maker.paths.home) as c:
        before = c.get(f"/api/parts/{seam}/pitch").json()
        assert before["builtin"] and not before["local_judge_tol"] and before["nominal_backups"] == 0
        assert sorted(before["applies_to"]) == ["1_LEFT", "2_SEAM", "3_RIGHT"]
        n = len(before["table"]["spec"])
        r = c.put(f"/api/parts/{seam}/pitch", json={"tol": [0.5] * n, "tol_minus": None})
        assert r.status_code == 200, r.text
        assert r.json()["local_judge_tol"] and r.json()["table"]["judge_tol"] == [0.5] * n
        for v in ("1_LEFT", "2_SEAM", "3_RIGHT"):  # every position (the table is what the check judges with)
            assert c.get(f"/api/parts/{GAUGE}/{v}/pitch").json()["table"]["judge_tol"] == [0.5] * n
        only = c.put(f"/api/parts/{GAUGE}/3_RIGHT/pitch", json={"tol": [0.7] * n, "variant_only": True})
        assert only.status_code == 200, only.text
        assert c.get(f"/api/parts/{seam}/pitch").json()["table"]["judge_tol"] == [0.5] * n
        assert c.post("/api/part-updates/publish", json={"file_ids": [GAUGE]}).json()["done"] == [GAUGE]
    assert program.read_bytes() == shipped
    with zipfile.ZipFile(next((share / "parts").iterdir())) as z:
        sent = yaml.safe_load(z.read(f"settings/parts/{GAUGE}.yaml"))
        assert [s["tol"] for s in sent["pitch"]["3_RIGHT"].values()] == [[0.7] * n]

    with_gauge(line)
    with app(line.paths.home) as c:
        n = len(c.get(f"/api/parts/{seam}/pitch").json()["table"]["spec"])
        program_tol = c.get(f"/api/parts/{seam}/pitch").json()["file_judge_tol"]
        assert rows(c, check=True)[GAUGE]["state"] == "changed"
        take_gauge(c, crop=True, offsets=False)
        assert c.get(f"/api/parts/{seam}/pitch").json()["table"]["judge_tol"] == [0.5] * n
        assert c.get(f"/api/parts/{GAUGE}/3_RIGHT/pitch").json()["table"]["judge_tol"] == [0.7] * n
        assert rows(c)[GAUGE]["crop_same"]
        back = c.put(f"/api/parts/{seam}/pitch", json={"tol": None})  # back to the program's value
        assert back.status_code == 200, back.text
        assert not back.json()["local_judge_tol"] and back.json()["table"]["judge_tol"] == program_tol
        assert rows(c)[GAUGE]["crop_same"] is False  # changed on this PC
