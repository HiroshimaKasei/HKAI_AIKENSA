"""Part pictures (品番選択), the pitch table (displayed vs judging tolerance) and part packages
(export on one machine, import on another), through the API with throw-away install roots."""

from __future__ import annotations

import io
import math
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.core.settings import Settings
from aikensa.inference.registry import ModelRegistry
from aikensa.transfer.package import PackageError, open_package

REPO_ROOT = Path(__file__).resolve().parents[2]

STATION = """\
id: st
name: 転送テスト
cameras:
  - { id: cam1, driver: synthetic, resolution: [320, 240], fps: 20 }
io: { driver: sim, poll_interval_ms: 5, trigger: { input: 0, debounce_ms: 10 } }
mysql: { enabled: false }
parts: { enabled: all }
"""

PART: dict[str, Any] = {
    "part_number": "TP-RH",
    "name": {"ja": "テスト部品", "en": "Test part"},
    "customer": "TEST",
    "vehicle": "M_T1",
    "image": {"rect": [0, 0, 200, 60]},
    "mm_per_px": 0.5,
    "models": {"clip": {"alias": "TP1/clip@current", "task": "detect"}},
    "spec": {"pitch": [20.0, 20.0, 40.0], "tol": [0.5, 0.5, 1.0]},
    "pipeline": [
        {"id": "raw", "step": "detect_yolo", "model": "clip"},
        {"id": "clips", "step": "filter_sort", "source": "raw"},
        {"id": "pitch", "step": "pitch_chain", "chain": "clips", "total": True},
        {"id": "pitch_ok", "step": "tolerance_check", "source": "pitch", "spec": "pitch", "tol": "tol"},
    ],
    "verdict": [
        {"when": "empty(clips)", "reason": "ZZ_TEST_ONLY"},
        {"when": "fail(pitch_ok)", "reason": "CLIP_PITCH_NG"},
    ],
    "variants": {"RH": {}, "LH": {"part_number": "TP-LH"}},
}


def make_home(root: Path, *, part: dict[str, Any] | None = None, model: bytes = b"fake-model-1") -> Path:
    (root / "config" / "stations").mkdir(parents=True)
    (root / "config" / "stations" / "st.yaml").write_text(STATION, encoding="utf-8")
    for f in ("reasons.yaml", "sounds/sounds.yaml"):
        (root / "config" / f).parent.mkdir(parents=True, exist_ok=True)
        (root / "config" / f).write_text((REPO_ROOT / "config" / f).read_text(encoding="utf-8"), "utf-8")
    if part is not None:
        d = root / "data" / "parts" / "TEST" / "M_T1"
        d.mkdir(parents=True)
        (d / "TP1.yaml").write_text(yaml.safe_dump(part, allow_unicode=True), encoding="utf-8")
        with (root / "config" / "reasons.yaml").open("a", encoding="utf-8") as f:
            f.write("  ZZ_TEST_ONLY: { ja: テスト専用, en: Test only }\n")
        src = root / "tmp-model.pt"
        src.write_bytes(model)
        ModelRegistry(root / "data" / "models").add(src, alias="TP1/clip@current", name="tp1_clip.pt")
        src.unlink()
    (root / "data").mkdir(exist_ok=True)
    return root


@contextmanager
def app_client(home: Path) -> Iterator[TestClient]:
    from aikensa.api.app import create_app

    app = create_app(Settings(station="st", home=home), configure_logging=False)
    with TestClient(app) as c:
        yield c


def png(color: tuple[int, int, int], size: tuple[int, int] = (900, 300)) -> bytes:
    img = np.zeros((size[1], size[0], 3), np.uint8)
    img[:] = color
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def info(c: TestClient, rid: str) -> dict[str, Any]:
    return next(p for p in c.get("/api/parts").json() if p["id"] == rid)


# -- part pictures ----------------------------------------------------------------------------------
def test_part_pictures(tmp_path: Path) -> None:
    home = make_home(tmp_path / "a", part=PART)
    folder = home / "data" / "parts" / "TEST" / "M_T1"
    with app_client(home) as c:
        assert info(c, "TP1/RH")["thumbnail"] is None
        r = c.put("/api/parts/TP1/RH/thumbnail", content=png((0, 0, 255)))
        assert r.status_code == 200, r.text
        assert r.json()["thumbnail_source"] == "variant" and r.json()["thumbnail"]
        assert (folder / "TP1.RH.jpg").is_file()
        stored = cv2.imread(str(folder / "TP1.RH.jpg"))
        assert max(stored.shape[:2]) == 640  # shrunk to MAX_SIDE, aspect kept
        assert info(c, "TP1/LH")["thumbnail"] is None  # a variant picture is that variant's only

        r = c.put("/api/parts/TP1/LH/thumbnail?scope=file", content=png((255, 0, 0), (200, 200)))
        assert r.json()["thumbnail_source"] == "file"
        assert info(c, "TP1/RH")["thumbnail_source"] == "variant"  # its own picture still wins
        img = c.get(f"/api/parts/TP1/LH/thumbnail?v={r.json()['thumbnail']}")
        assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"

        assert c.put("/api/parts/TP1/RH/thumbnail", content=b"not an image").status_code == 422
        assert c.delete("/api/parts/TP1/RH/thumbnail").json()["thumbnail_source"] == "file"
        assert c.delete("/api/parts/TP1/RH/thumbnail").status_code == 404
        assert c.get("/api/parts/NOPE/thumbnail").status_code == 404

    declared = {**PART, "thumbnail": "picture.png"}
    (folder / "TP1.yaml").write_text(yaml.safe_dump(declared), encoding="utf-8")
    (folder / "picture.png").write_bytes(png((0, 255, 0)))
    with app_client(home) as c:
        assert info(c, "TP1/RH")["thumbnail_source"] == "recipe"
        assert c.put("/api/parts/TP1/RH/thumbnail", content=png((0, 0, 0))).status_code == 409
        assert c.get("/api/parts/TP1/RH/thumbnail").headers["content-type"] == "image/png"


def test_thumbnail_name_must_stay_next_to_the_part() -> None:
    from aikensa.domain.recipe import Recipe

    base = {k: v for k, v in PART.items() if k != "variants"}
    for bad in ("../x.jpg", "sub/x.jpg", "x.gif", "C:x.jpg"):
        with pytest.raises(ValueError):
            Recipe.model_validate({**base, "thumbnail": bad})


# -- pitch table ------------------------------------------------------------------------------------
def test_pitch_table_and_tolerances(tmp_path: Path) -> None:
    home = make_home(tmp_path / "a", part=PART)
    part_file = home / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml"
    with app_client(home) as c:
        r = c.get("/api/parts/TP1/RH/pitch").json()
        assert r["table"]["labels"] == ["P1", "P2", "TOTAL"]
        assert r["table"]["tol"] == r["table"]["judge_tol"] == [0.5, 0.5, 1.0]
        assert r["file_display_tol"] is None and not r["local_display_tol"]
        assert sorted(r["applies_to"]) == ["LH", "RH"]

        # tolerances are saved in the part file: the shown one is new, so it goes into the step (shared)
        r = c.put("/api/parts/TP1/RH/pitch", json={"display_tol": [0.3, 0.3, 0.8]}).json()
        assert r["table"]["tol"] == [0.3, 0.3, 0.8] and r["table"]["judge_tol"] == [0.5, 0.5, 1.0]
        assert r["file_display_tol"] == [0.3, 0.3, 0.8] and not r["local_display_tol"]
        assert c.get("/api/parts/TP1/LH/pitch").json()["table"]["tol"] == [0.3, 0.3, 0.8]
        # the judging tolerance is the named list spec.tol: changed in place (RH and LH share it)
        r = c.put("/api/parts/TP1/RH/pitch", json={"tol": [0.9, 0.9, 2.0]}).json()
        assert r["table"]["judge_tol"] == [0.9, 0.9, 2.0] and r["table"]["tol"] == [0.3, 0.3, 0.8]
        assert c.get("/api/parts/TP1/LH/pitch").json()["table"]["judge_tol"] == [0.9, 0.9, 2.0]
        assert yaml.safe_load(part_file.read_text(encoding="utf-8"))["spec"]["tol"] == [0.9, 0.9, 2.0]
        # RH only on request: LH keeps the shared value
        r = c.put("/api/parts/TP1/RH/pitch", json={"tol": [1.1, 1.1, 2.0], "variant_only": True}).json()
        assert r["table"]["judge_tol"] == [1.1, 1.1, 2.0] and r["applies_to"] == ["RH"]
        assert c.get("/api/parts/TP1/LH/pitch").json()["table"]["judge_tol"] == [0.9, 0.9, 2.0]
        assert yaml.safe_load(part_file.read_text(encoding="utf-8"))["variants"]["RH"] == {
            "spec": {"tol": [1.1, 1.1, 2.0]}
        }

        c.put("/api/production/part", json={"recipe_id": "TP1/RH"})
        part = c.get("/api/production").json()["part"]
        assert part["pitch"]["tol"] == [0.3, 0.3, 0.8] and part["pitch"]["spec"] == [20.0, 20.0, 40.0]

        assert c.put("/api/parts/TP1/RH/pitch", json={"tol": [1.0]}).status_code == 422
        assert c.put("/api/parts/TP1/RH/pitch", json={"tol": [1, 1, -1]}).status_code == 422
        assert c.get("/api/parts/TP1/RH/pitch").json()["nominal_backups"] == 3
        # values left on this PC from before: they apply until moved in / dropped; null drops them
        left = home / "data" / "settings" / "st" / "parts" / "TP1.yaml"
        left.parent.mkdir(parents=True, exist_ok=True)
        left.write_text(
            "schema: 1\npitch: { LH: { pitch_ok: { tol: [2.0, 2.0, 3.0] } } }\n", encoding="utf-8"
        )
        r = c.get("/api/parts/TP1/LH/pitch").json()
        assert r["local_judge_tol"] and r["table"]["judge_tol"] == [2.0, 2.0, 3.0]
        assert c.get("/api/parts/TP1/LH/geometry").json()["leftover"]
        r = c.put("/api/parts/TP1/LH/pitch", json={"tol": None}).json()
        assert not r["local_judge_tol"] and r["table"]["judge_tol"] == [0.9, 0.9, 2.0]
        assert not c.get("/api/parts/TP1/LH/geometry").json()["leftover"]
        left.write_text(
            "schema: 1\npitch: { LH: { pitch_ok: { tol: [2.0, 2.0, 3.0] } } }\n", encoding="utf-8"
        )
        c.post("/api/parts/TP1/LH/local-settings", json={"action": "adopt"})
        r = c.get("/api/parts/TP1/LH/pitch").json()
        assert not r["local_judge_tol"] and r["file_judge_tol"] == [2.0, 2.0, 3.0]
        assert c.get("/api/parts/TP1/RH/pitch").json()["table"]["judge_tol"] == [1.1, 1.1, 2.0]
        # undo: the part file's last changes, one by one
        for _ in range(4):
            assert c.post("/api/parts/TP1/RH/nominal/undo").status_code == 200
        assert yaml.safe_load(part_file.read_text(encoding="utf-8")) == PART


def test_display_tolerance_in_the_recipe(tmp_path: Path) -> None:
    from aikensa.engine.library import Inspector
    from aikensa.engine.runner import RecipeError, pitch_spec

    part = {**PART, "spec": {**PART["spec"], "shown": [0.4, 0.4, 0.9]}}
    part["pipeline"] = [dict(s) for s in PART["pipeline"]]
    part["pipeline"][3]["display_tol"] = "shown"
    home = make_home(tmp_path / "a", part=part)
    insp = Inspector(Settings(station="st", home=home).paths, station="st")
    sp = pitch_spec(insp.compiled("TP1/RH"))
    assert sp is not None and sp["tol"] == [0.4, 0.4, 0.9] and sp["judge_tol"] == [0.5, 0.5, 1.0]

    part["spec"]["shown"] = [0.4]
    (home / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml").write_text(yaml.safe_dump(part), "utf-8")
    with pytest.raises(RecipeError, match="display_tol has 1 values"):
        insp.compiled("TP1/LH")


# -- packages ---------------------------------------------------------------------------------------
def export(c: TestClient, **params: Any) -> bytes:
    r = c.get("/api/transfer/export", params=params)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    return r.content


def test_export_import_roundtrip(tmp_path: Path) -> None:
    a = make_home(tmp_path / "a", part=PART)
    left = a / "data" / "settings" / "st" / "parts" / "TP1.yaml"  # this PC's values (from before)
    left.parent.mkdir(parents=True)
    left.write_text("schema: 1\npitch: { RH: { pitch_ok: { display_tol: [0.3, 0.3, 0.8] } } }\n", "utf-8")
    with app_client(a) as c:
        c.put("/api/parts/TP1/RH/thumbnail", content=png((0, 0, 255)))
        contents = c.get("/api/transfer/contents").json()
        assert [p["file_id"] for p in contents["parts"]] == ["TP1"]
        assert contents["parts"][0]["settings"] and contents["parts"][0]["pictures"] == 1
        assert [m["name"] for m in contents["models"]] == ["tp1_clip.pt"]
        assert "ZZ_TEST_ONLY" in contents["reasons"]
        package = export(c)
        # the 品番選択 picture travels in every package, also without models / PC settings
        bare = c.get("/api/transfer/contents", params={"models": False, "settings": False}).json()
        assert bare["parts"][0]["pictures"] == 1
        with zipfile.ZipFile(io.BytesIO(export(c, models=False, settings=False))) as z:
            assert "parts/TEST/M_T1/TP1.RH.jpg" in z.namelist()

    b = make_home(tmp_path / "b")  # another machine: no parts, no models, no ZZ_TEST_ONLY
    with app_client(b) as c:
        assert c.get("/api/parts").json() == []
        up = c.post("/api/transfer/import?filename=pkg.zip", content=package)
        assert up.status_code == 200, up.text
        plan = up.json()["plan"]
        assert [(p["file_id"], p["status"], p["valid"]) for p in plan["parts"]] == [("TP1", "new", True)]
        assert plan["parts"][0]["settings"] == "new"
        assert plan["models"][0]["present"] is False
        assert {r["name"]: r["status"] for r in plan["reasons"]}["ZZ_TEST_ONLY"] == "new"

        res = c.post(f"/api/transfer/import/{up.json()['token']}/apply", json={}).json()
        assert res["imported"] == ["TP1"] and res["models_added"] == ["tp1_clip.pt"]
        assert res["aliases_set"] == ["TP1/clip@current"] and res["reasons_added"] == ["ZZ_TEST_ONLY"]
        assert res["settings_written"] == []  # station settings only when asked
        assert (Path(res["backup"]) / "config" / "reasons.yaml").is_file()  # changed: kept first
        assert (b / "data" / "parts" / "TEST" / "M_T1" / "TP1.RH.jpg").is_file()
        shown = {p["id"]: p for p in c.get("/api/parts").json()}  # what 品番選択 shows on this PC
        assert shown["TP1/RH"]["thumbnail"] and shown["TP1/RH"]["thumbnail_source"] == "variant"
        pic = c.get("/api/parts/TP1/RH/thumbnail")
        assert pic.status_code == 200 and pic.headers["content-type"] == "image/jpeg"
        assert {p["id"]: p["valid"] for p in c.get("/api/parts").json()} == {"TP1/RH": True, "TP1/LH": True}
        assert c.get("/api/parts/TP1/RH/pitch").json()["table"]["tol"] == [0.5, 0.5, 1.0]
        reg = ModelRegistry(b / "data" / "models")
        assert (
            b / "data" / "models" / reg.resolve_alias("TP1/clip@current").file
        ).read_bytes() == b"fake-model-1"
        assert "ZZ_TEST_ONLY:" in (b / "config" / "reasons.yaml").read_text(encoding="utf-8")
        assert c.post(f"/api/transfer/import/{up.json()['token']}/apply", json={}).status_code == 404  # used

        # the same package again: everything is the same; settings on request
        up = c.post("/api/transfer/import", content=package).json()
        assert up["plan"]["parts"][0]["status"] == "same"
        assert all(x["status"] == "same" for x in up["plan"]["aliases"] + up["plan"]["reasons"])
        res = c.post(f"/api/transfer/import/{up['token']}/apply", json={"settings": True}).json()
        assert res["settings_written"] == ["TP1"]
        assert c.get("/api/parts/TP1/RH/pitch").json()["table"]["tol"] == [0.3, 0.3, 0.8]


def test_import_never_replaces_without_overwrite(tmp_path: Path) -> None:
    a = make_home(tmp_path / "a", part=PART, model=b"model-v2")
    with app_client(a) as c:
        package = export(c, settings=False)
    local = {**PART, "part_number": "TP-LOCAL"}
    b = make_home(tmp_path / "b", part=local, model=b"model-v1")
    part_file = b / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml"
    with app_client(b) as c:
        up = c.post("/api/transfer/import", content=package).json()
        assert up["plan"]["parts"][0]["status"] == "changed"
        assert up["plan"]["aliases"][0]["status"] == "changed"
        res = c.post(f"/api/transfer/import/{up['token']}/apply", json={}).json()
        assert res["imported"] == [] and "overwrite" in res["skipped"]["TP1"]
        assert "TP-LOCAL" in part_file.read_text(encoding="utf-8")

        up = c.post("/api/transfer/import", content=package).json()
        res = c.post(f"/api/transfer/import/{up['token']}/apply", json={"overwrite": True}).json()
        assert res["imported"] == ["TP1"] and res["backup"]
        assert "TP-LOCAL" not in part_file.read_text(encoding="utf-8")
        assert "TP-LOCAL" in (Path(res["backup"]) / "data/parts/TEST/M_T1/TP1.yaml").read_text("utf-8")
        alias = ModelRegistry(b / "data" / "models").alias_detail("TP1/clip@current")
        assert len(alias["history"]) == 1  # the previous checkpoint stays for a rollback

        up = c.post("/api/transfer/import", content=package).json()
        assert c.delete(f"/api/transfer/import/{up['token']}").status_code == 204
        assert c.get(f"/api/transfer/import/{up['token']}").status_code == 404


def test_package_sent_in_pieces(tmp_path: Path) -> None:
    """The station window (WebView2) cannot hold a 1 GB request body: the UI sends big files in pieces."""
    a = make_home(tmp_path / "a", part=PART, model=b"model-v2")
    with app_client(a) as c:
        package = export(c, settings=False)
    b = make_home(tmp_path / "b")
    with app_client(b) as c:
        uid = c.post("/api/uploads").json()["id"]
        step = max(1, len(package) // 3)
        sent = 0
        while sent < len(package):
            piece = package[sent : sent + step]
            r = c.put(f"/api/uploads/{uid}", params={"offset": sent}, content=piece)
            assert r.status_code == 200, r.text
            sent += len(piece)
            assert r.json()["size"] == sent
        # a repeated piece is refused, never appended twice
        assert c.put(f"/api/uploads/{uid}", params={"offset": 0}, content=package[:step]).status_code == 409
        up = c.post("/api/transfer/import", params={"upload": uid, "filename": "p.zip"})
        assert up.status_code == 200, up.text
        assert up.json()["plan"]["parts"][0]["file_id"] == "TP1"
        assert not list((b / "data" / "uploads").glob("*.part"))  # the import took the file over
        # used once only; unknown / malformed ids are 404
        assert c.post("/api/transfer/import", params={"upload": uid}).status_code == 404
        assert c.put("/api/uploads/../x", params={"offset": 0}, content=b"x").status_code == 404
        assert c.post("/api/transfer/import", params={"upload": "nothex"}).status_code == 404
        empty = c.post("/api/uploads").json()["id"]
        assert c.post("/api/transfer/import", params={"upload": empty}).status_code == 422
        gone = c.post("/api/uploads").json()["id"]
        assert c.delete(f"/api/uploads/{gone}").status_code == 204
        assert c.put(f"/api/uploads/{gone}", params={"offset": 0}, content=b"x").status_code == 404


def test_bad_packages_are_refused(tmp_path: Path) -> None:
    a = make_home(tmp_path / "a", part=PART)
    with app_client(a) as c:
        package = export(c)
        assert c.post("/api/transfer/import", content=b"not a zip").status_code == 422
    good = tmp_path / "good.zip"
    good.write_bytes(package)

    def variant(name: str, edit: Any) -> Path:
        out = tmp_path / name
        with zipfile.ZipFile(good) as src, zipfile.ZipFile(out, "w") as dst:
            for i in src.infolist():
                data = edit(i.filename, src.read(i))
                if data is not None:
                    dst.writestr(i.filename, data)
        return out

    damaged = variant("damaged.zip", lambda n, d: d + b"x" if n.endswith(".pt") else d)
    with pytest.raises(PackageError, match="damaged"):
        open_package(damaged, tmp_path / "x1")

    slip = tmp_path / "slip.zip"
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(slip, "w") as dst:
        for i in src.infolist():
            dst.writestr(i.filename, src.read(i))
        dst.writestr("../evil.txt", b"x")
    with pytest.raises(PackageError, match="unsafe"):
        open_package(slip, tmp_path / "x2")
    assert not (tmp_path / "evil.txt").exists()

    no_manifest = variant("nomani.zip", lambda n, d: None if n == "manifest.yaml" else d)
    with pytest.raises(PackageError, match="manifest"):
        open_package(no_manifest, tmp_path / "x3")


# -- scale (mm/px) and canvas crop per PC, 日常点検 -----------------------------------------------------
GAUGE: dict[str, Any] = {
    "kind": "daily_check",
    "part_number": "GAUGE",
    "name": {"ja": "ゲージ"},
    "image": {"rect": [0, 0, 300, 100]},  # one crop shared by both positions
    "mm_per_px": 0.5,
    "models": {"gauge": {"alias": "TP1/clip@current", "task": "detect"}},
    "spec": {"length": [100.0], "tolerance": [1.0]},
    "pipeline": [
        {"id": "g", "step": "detect_yolo", "model": "gauge", "roi": {"rect": [0, 0, 100, 100]}},
        {"id": "length", "step": "span", "source": "g"},
        {"id": "ok", "step": "tolerance_check", "source": "length", "spec": "length", "tol": "tolerance"},
    ],
    "verdict": [
        {"when": "empty(g)", "reason": "GAUGE_NOT_FOUND"},
        {"when": "fail(ok)", "reason": "GAUGE_LENGTH_NG"},
    ],
    "variants": {"1_LEFT": {}, "2_SEAM": {"steps": {"g": {"roi": {"rect": [150, 0, 100, 100]}}}}},
}


def test_part_scale_and_rect_per_pc(tmp_path: Path) -> None:
    home = make_home(tmp_path / "a", part=PART)
    d = home / "data" / "parts" / "DAILY" / "G"
    d.mkdir(parents=True)
    (d / "GAUGE.yaml").write_text(yaml.safe_dump(GAUGE, allow_unicode=True), encoding="utf-8")
    with app_client(home) as c:
        g = c.get("/api/parts/TP1/RH/geometry").json()
        assert g["file_mm_per_px"] == g["mm_per_px"] == 0.5 and not g["local_mm_per_px"]
        assert g["rect_mode"] and g["image_rect"] == [0, 0, 200, 60] and g["gauge_mm_per_px"] == 0.5
        assert g["storage"] == "part_file" and sorted(g["applies_to"]) == ["LH", "RH"] and g["backups"] == 0
        # a part's scale and crop go into the part file (every station); RH only on request
        g = c.put("/api/parts/TP1/RH/geometry", json={"mm_per_px": 0.51, "variant_only": True}).json()
        assert g["mm_per_px"] == g["file_mm_per_px"] == 0.51 and not g["local_mm_per_px"]
        assert g["backups"] == 1 and g["part_file"].endswith("TP1.yaml")
        assert c.get("/api/parts/TP1/LH/geometry").json()["mm_per_px"] == 0.5  # LH keeps the shared value
        g = c.put(
            "/api/parts/TP1/RH/geometry", json={"image_rect": [10, 5, 200, 60], "rotation_deg": 0.4}
        ).json()
        assert g["image_rect"] == g["file_image_rect"] == [10, 5, 200, 60] and g["mm_per_px"] == 0.51
        assert g["rotation_deg"] == g["file_rotation_deg"] == 0.4
        lh = c.get("/api/parts/TP1/LH/geometry").json()  # the crop is shared by RH and LH in the file
        assert lh["image_rect"] == [10, 5, 200, 60] and lh["rotation_deg"] == 0.4
        assert c.put("/api/parts/TP1/RH/geometry", json={"image_rect": [0, 0, 0, 60]}).status_code == 422
        assert c.put("/api/parts/TP1/RH/geometry", json={"mm_per_px": -1}).status_code == 422
        text = (home / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml").read_text(encoding="utf-8")
        assert "rotation: 0.4" in text and "mm_per_px: 0.51" in text
        g = c.put("/api/parts/TP1/RH/geometry", json={"rotation_deg": 0}).json()  # straight: line removed
        assert g["rotation_deg"] == 0 and "rotation:" not in (
            home / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml"
        ).read_text(encoding="utf-8")
        # values left on this PC from before (per-PC crops): they apply until moved in or dropped
        left = home / "data" / "settings" / "st" / "parts" / "TP1.yaml"
        left.parent.mkdir(parents=True, exist_ok=True)
        left.write_text(
            "schema: 1\nscale: { LH: 0.49 }\nimage_rect: { LH: [20, 0, 200, 60] }\n", encoding="utf-8"
        )
        g = c.get("/api/parts/TP1/LH/geometry").json()
        assert g["leftover"] and g["mm_per_px"] == 0.49 and g["image_rect"] == [20, 0, 200, 60]
        assert g["file_image_rect"] == [10, 5, 200, 60] and g["local_image_rect"]
        g = c.post("/api/parts/TP1/LH/local-settings", json={"action": "adopt"}).json()
        assert not g["leftover"] and g["mm_per_px"] == g["file_mm_per_px"] == 0.49
        assert g["image_rect"] == g["file_image_rect"] == [20, 0, 200, 60]
        rh = c.get("/api/parts/TP1/RH/geometry").json()  # RH had the same crop: LH's own now, RH's stays
        assert rh["image_rect"] == [10, 5, 200, 60] and rh["mm_per_px"] == 0.51
        left.write_text("schema: 1\nscale: { RH: 0.7 }\n", encoding="utf-8")
        g = c.post("/api/parts/TP1/RH/local-settings", json={"action": "discard"}).json()
        assert not g["leftover"] and g["mm_per_px"] == 0.51
        # every save can be undone (the part file's last change)
        assert c.post("/api/parts/TP1/RH/nominal/undo").status_code == 200
        assert c.get("/api/parts/TP1/LH/geometry").json()["image_rect"] == [10, 5, 200, 60]

        # the 日常点検 page: its positions, not on 品番選択
        dc = c.get("/api/daily-check").json()
        assert [p["recipe_id"] for p in dc["positions"]] == ["GAUGE/1_LEFT", "GAUGE/2_SEAM"]
        p0, p = dc["positions"]
        assert p0["crop"] == p["crop"] == [0, 0, 300, 100] and p["zone_step"] == "g"
        assert p0["zone"] == [0, 0, 100, 100] and p["zone"] == [150, 0, 100, 100]
        assert p["rect"] == [150, 0, 100, 100] and p["spec_mm"] == 100.0 and p["tol_mm"] == 1.0
        assert p["outline"] == [[150, 0], [250, 0], [250, 100], [150, 100]]
        assert p["today"] is None and dc["problem"] is None
        kinds = {i["id"]: i["kind"] for i in c.get("/api/production/parts").json()}
        assert kinds["GAUGE/1_LEFT"] == "daily_check" and kinds["TP1/RH"] == "part"
        # the crop (and scale) is shared: set on one position, every position moves with it
        c.put("/api/parts/GAUGE/2_SEAM/geometry", json={"image_rect": [20, 0, 280, 100], "mm_per_px": 0.49})
        p0, p = c.get("/api/daily-check").json()["positions"]
        assert p["crop"] == p0["crop"] == [20, 0, 280, 100] and p0["mm_per_px"] == p["mm_per_px"] == 0.49
        assert p["rect"] == [170, 0, 100, 100] and p0["rect"] == [20, 0, 100, 100]
        g1 = c.get("/api/parts/GAUGE/1_LEFT/geometry").json()
        assert g1["image_rect"] == [20, 0, 280, 100] and g1["local_image_rect"]
        # a crop too small for a window: the windows are fitted into it (reported), not refused
        c.put("/api/parts/GAUGE/2_SEAM/regions/g", json={"rect": [150, 20, 100, 60]})  # an own window
        r = c.put("/api/parts/GAUGE/1_LEFT/geometry", json={"image_rect": [20, 10, 200, 50]}).json()
        fit = [(w["recipe_id"], w["before"], w["after"]) for w in r["windows_fitted"]]
        assert fit == [
            ("GAUGE/1_LEFT", [0, 0, 100, 100], [0, 0, 100, 50]),  # shrunk to the crop height
            ("GAUGE/2_SEAM", [150, 20, 100, 60], [100, 0, 100, 50]),  # pushed in and shrunk
        ]
        p0, p = c.get("/api/daily-check").json()["positions"]
        assert p0["zone"] == [0, 0, 100, 50] and p["zone"] == [100, 0, 100, 50]
        # the window editor draws on this PC's crop (not the part file's 300 x 100), the size a save checks
        assert c.get("/api/parts/GAUGE/2_SEAM/regions").json()["image_size"] == [200, 50]
        assert c.put("/api/parts/GAUGE/2_SEAM/regions/g", json={"rect": [100, 0, 100, 60]}).status_code == 422
        # back to the crop of before: the windows already fit, nothing changes
        r = c.put("/api/parts/GAUGE/1_LEFT/geometry", json={"image_rect": [20, 0, 280, 100]}).json()
        assert r["windows_fitted"] == []
        c.put("/api/parts/GAUGE/1_LEFT/regions/g", json={"rect": None})
        c.put("/api/parts/GAUGE/2_SEAM/regions/g", json={"rect": None})
        # each position's window is its own (per PC), checked against this PC's crop
        assert (
            c.put("/api/parts/GAUGE/2_SEAM/regions/g", json={"rect": [180, 0, 100, 100]}).status_code == 200
        )
        assert (
            c.put("/api/parts/GAUGE/2_SEAM/regions/g", json={"rect": [190, 0, 100, 100]}).status_code == 422
        )
        p0, p = c.get("/api/daily-check").json()["positions"]
        assert p["zone"] == [180, 0, 100, 100] and p0["zone"] == [0, 0, 100, 100]
        # with a turned crop the zone outline turns around the crop centre
        assert c.put("/api/parts/GAUGE/1_LEFT/geometry", json={"rotation_deg": 10}).status_code == 200
        p0 = c.get("/api/daily-check").json()["positions"][0]
        a = math.radians(10)  # corner (20, 0) around the crop centre (160, 50)
        want = [
            160 + (20 - 160) * math.cos(a) + 50 * math.sin(a),
            50 + (20 - 160) * math.sin(a) - 50 * math.cos(a),
        ]
        assert p0["outline"][0] == pytest.approx(want, abs=0.06) and p0["crop"] == [20, 0, 280, 100]


def test_asymmetric_tolerance_in_part_file(tmp_path: Path) -> None:
    home = make_home(tmp_path / "a", part=PART)
    part_file = home / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml"
    with app_client(home) as c:
        r = c.get("/api/parts/TP1/RH/pitch").json()
        assert r["table"]["judge_tol_minus"] == r["table"]["judge_tol"] == [0.5, 0.5, 1.0]
        r = c.put(
            "/api/parts/TP1/RH/pitch", json={"tol": [1.0, 1.0, 2.0], "tol_minus": [0.3, 0.3, 0.6]}
        ).json()
        assert r["table"]["judge_tol"] == [1.0, 1.0, 2.0] and r["table"]["judge_tol_minus"] == [0.3, 0.3, 0.6]
        assert r["table"]["tol_minus"] == [0.3, 0.3, 0.6] and not r["local_judge_tol"]  # shown = judged
        steps = yaml.safe_load(part_file.read_text(encoding="utf-8"))["pipeline"]
        assert steps[3]["tol_minus"] == [0.3, 0.3, 0.6]  # a new - side goes into the step (RH and LH)
        assert c.get("/api/parts/TP1/LH/pitch").json()["table"]["judge_tol_minus"] == [0.3, 0.3, 0.6]
        assert c.put("/api/parts/TP1/RH/pitch", json={"tol_minus": [0.3]}).status_code == 422
        r = c.put("/api/parts/TP1/RH/pitch", json={"tol": [0.7, 0.7, 0.7], "tol_minus": None}).json()
        assert r["table"]["judge_tol_minus"] == [0.7, 0.7, 0.7]  # symmetric again: - side = + side


def test_nominal_saved_in_part_file(tmp_path: Path) -> None:
    home = make_home(tmp_path / "a", part=PART)
    f = home / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml"
    with app_client(home) as c:
        r = c.get("/api/parts/TP1/RH/pitch").json()
        assert r["table"]["spec"] == [20.0, 20.0, 40.0] and r["nominal_backups"] == 0
        assert r["part_file"] == "data/parts/TEST/M_T1/TP1.yaml"
        # RH and LH share the base list: the change goes into RH only
        r = c.put("/api/parts/TP1/RH/nominal", json={"spec": [21, 19.5, 40.5]}).json()
        assert r["table"]["spec"] == [21.0, 19.5, 40.5] and r["nominal_backups"] == 1
        assert c.get("/api/parts/TP1/LH/pitch").json()["table"]["spec"] == [20.0, 20.0, 40.0]
        raw = yaml.safe_load(f.read_text(encoding="utf-8"))
        assert raw["spec"]["pitch"] == [20.0, 20.0, 40.0] and raw["variants"]["RH"]["spec"]["pitch"] == [
            21,
            19.5,
            40.5,
        ]
        # second change of RH: edited where it now lives; LH next
        c.put("/api/parts/TP1/RH/nominal", json={"spec": [22, 19.5, 40.5]})
        r = c.put("/api/parts/TP1/LH/nominal", json={"spec": [18, 20, 38]}).json()
        assert r["table"]["spec"] == [18.0, 20.0, 38.0]
        assert c.get("/api/parts/TP1/RH/pitch").json()["table"]["spec"] == [22.0, 19.5, 40.5]
        assert c.put("/api/parts/TP1/RH/nominal", json={"spec": [1, 2]}).status_code == 422
        assert c.put("/api/parts/TP1/RH/nominal", json={"spec": [1, 2, -3]}).status_code == 422
        # undo walks back, last change first
        r = c.post("/api/parts/TP1/LH/nominal/undo").json()
        assert r["table"]["spec"] == [20.0, 20.0, 40.0] and r["nominal_backups"] == 2
        for _ in range(2):
            c.post("/api/parts/TP1/RH/nominal/undo")
        assert c.get("/api/parts/TP1/RH/pitch").json()["table"]["spec"] == [20.0, 20.0, 40.0]
        assert yaml.safe_load(f.read_text(encoding="utf-8")) == PART
        assert c.post("/api/parts/TP1/RH/nominal/undo").status_code == 409


def test_inference_settings_saved_in_part_file(tmp_path: Path) -> None:
    """Confidence and image size of a model step: listed, written into the part file (all variants), checked,
    undone like the nominal values."""
    home = make_home(tmp_path / "a", part=PART)
    f = home / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml"
    with app_client(home) as c:
        r = c.get("/api/parts/TP1/RH/inference").json()
        assert [s["step"] for s in r["steps"]] == ["raw"]  # only steps that run a model
        s = r["steps"][0]
        assert (s["conf_key"], s["conf"], s["size_key"], s["imgsz"]) == ("conf", 0.25, "imgsz", None)
        assert s["scope"] == "all" and sorted(s["variants"]) == ["LH", "RH"] and s["model"] == "clip"
        r = c.put("/api/parts/TP1/RH/inference/raw", json={"values": {"conf": 0.4, "imgsz": 1280}})
        assert r.status_code == 200, r.text
        assert r.json()["steps"][0]["conf"] == 0.4 and r.json()["backups"] == 1
        raw = yaml.safe_load(f.read_text(encoding="utf-8"))
        want = {"id": "raw", "step": "detect_yolo", "model": "clip", "conf": 0.4, "imgsz": 1280}
        assert raw["pipeline"][0] == want
        lh = c.get("/api/parts/TP1/LH/inference").json()["steps"][0]
        assert (lh["conf"], lh["imgsz"]) == (0.4, 1280)  # the step's value: every variant
        r = c.put("/api/parts/TP1/RH/inference/raw", json={"values": {"imgsz": None}}).json()
        assert r["steps"][0]["imgsz"] is None and r["backups"] == 2
        for bad in ({"imgsz": 16}, {"imgsz": 8192}, {"conf": 1.5}, {"iou": 0.5}):
            assert c.put("/api/parts/TP1/RH/inference/raw", json={"values": bad}).status_code == 422
        assert c.put("/api/parts/TP1/RH/inference/clips", json={"values": {"conf": 0.5}}).status_code == 422
        assert c.put("/api/parts/TP1/RH/inference/nope", json={"values": {"conf": 0.5}}).status_code == 404
        assert c.post("/api/parts/TP1/RH/test?source=canvas&values=notjson").status_code == 422
        for _ in range(2):
            c.post("/api/parts/TP1/RH/nominal/undo")
        assert yaml.safe_load(f.read_text(encoding="utf-8")) == PART
        # 備考: a note per step, in the part file (one line), shared like the step; empty removes it
        r = c.put("/api/parts/TP1/RH/inference/raw", json={"note": " 白クリップのみ\n 学習: 2026-12 "})
        assert r.status_code == 200, r.text
        assert r.json()["steps"][0]["note"] == "白クリップのみ 学習: 2026-12"
        assert (
            c.get("/api/parts/TP1/LH/inference").json()["steps"][0]["note"] == "白クリップのみ 学習: 2026-12"
        )
        assert (
            yaml.safe_load(f.read_text(encoding="utf-8"))["pipeline"][0]["note"]
            == "白クリップのみ 学習: 2026-12"
        )
        assert c.put("/api/parts/TP1/RH/inference/raw", json={"note": "x" * 501}).status_code == 422
        r = c.put("/api/parts/TP1/RH/inference/raw", json={"note": ""}).json()
        assert r["steps"][0]["note"] is None and yaml.safe_load(f.read_text(encoding="utf-8")) == PART


def test_tolerances_of_a_real_variant_file(tmp_path: Path) -> None:
    """828XXW0X0P: each variant has its own tolerance list and pitch count. A save changes only that
    variant's lines; a new - side goes into that variant's step patch; every other variant is unchanged."""
    import difflib

    home = make_home(tmp_path / "a")
    d = home / "data" / "parts" / "MMC" / "M_5A45"
    d.mkdir(parents=True)
    src = REPO_ROOT / "backend" / "tests" / "fixtures" / "library" / "MMC" / "M_5A45" / "828XXW0X0P.yaml"
    f = d / "828XXW0X0P.yaml"
    f.write_bytes(src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))  # a Windows checkout
    before = f.read_bytes().decode("utf-8").replace("\r\n", "\n")
    with app_client(home) as c:
        ids = [p["id"] for p in c.get("/api/parts").json()]
        others = {i: c.get(f"/api/parts/{i}/pitch").json()["table"] for i in ids if i != "828XXW0X0P/080P"}
        r = c.get("/api/parts/828XXW0X0P/080P/pitch").json()
        assert r["applies_to"] == ["080P"]
        n = len(r["table"]["spec"])
        plus = [2.0] * n
        minus = [1.5] * n
        r = c.put("/api/parts/828XXW0X0P/080P/pitch", json={"tol": plus, "tol_minus": minus})
        assert r.status_code == 200, r.text
        t = r.json()["table"]
        assert t["judge_tol"] == plus and t["judge_tol_minus"] == minus
        for i, table in others.items():  # untouched
            assert c.get(f"/api/parts/{i}/pitch").json()["table"] == table, i
    after = f.read_bytes()
    assert b"\r\n" in after and b"\n" not in after.replace(b"\r\n", b"")  # CRLF kept
    changed = [
        x
        for x in difflib.ndiff(before.split("\n"), after.decode("utf-8").replace("\r\n", "\n").split("\n"))
        if x[:2] in ("+ ", "- ")
    ]
    assert len(changed) == 3, changed  # the 080P tolerance line (- / +) and its new - side
    assert all("1.5" in x or "tolerance:" in x for x in changed)
    raw = yaml.safe_load(after)
    assert raw["variants"]["080P"]["steps"]["pitch_ok"]["tol_minus"] == minus


# -- camera offsets (手動補正, 品番毎) travel as a start for a new PC ----------------------------------
def test_camera_offsets_travel(tmp_path: Path) -> None:
    from datetime import datetime

    from aikensa.calibration.store import CalibrationStore
    from aikensa.domain.calibration import MergeAdjust, PartAdjust

    def store(home: Path) -> CalibrationStore:
        return CalibrationStore.for_station(home / "data" / "calibration", "st")

    def save(home: Path, rid: str, profile: str = "default", **cams: MergeAdjust) -> None:
        rec = PartAdjust(recipe_id=rid, profile=profile, cameras=cams, updated_at=datetime(2026, 12, 1))
        store(home).save_part_adjust(rec)

    def zipped(c: TestClient, **query: Any) -> bytes:
        r = c.get("/api/transfer/export", params=query)
        assert r.status_code == 200, r.text
        return r.content

    def plan(c: TestClient, body: bytes) -> tuple[str, dict[str, Any]]:
        r = c.post("/api/transfer/import", content=body)
        assert r.status_code == 200, r.text
        return r.json()["token"], {p["file_id"]: p for p in r.json()["plan"]["parts"]}

    def manifest(body: bytes) -> dict[str, Any]:
        return yaml.safe_load(zipfile.ZipFile(io.BytesIO(body)).read("manifest.yaml"))

    up, turned = MergeAdjust(dx=12.5, dy=-40, scale=1.01), MergeAdjust(rotate_deg=0.3)
    a, b = make_home(tmp_path / "a", part=PART), make_home(tmp_path / "b")
    d = a / "data" / "parts" / "DAILY"
    d.mkdir(parents=True)
    (d / "GAUGE.yaml").write_text(yaml.safe_dump(GAUGE, allow_unicode=True), encoding="utf-8")
    with app_client(a) as c:
        assert all("offsets" not in p for p in manifest(zipped(c))["parts"])  # an older AIKENSA reads it
        save(a, "TP1/RH", cam1=up, cam2=turned)
        save(a, "TP1/LH", cam1=MergeAdjust())  # nothing to correct
        save(a, "GAUGE/2_SEAM", cam1=turned)  # 日常点検, one position
        save(a, "GAUGE/1_LEFT", profile="high", cam1=up)  # another homography: not in use
        body = zipped(c)
        got = {p["file_id"]: list(p.get("offsets", {})) for p in manifest(body)["parts"]}
        assert got["TP1"] == ["TP1/RH"] and got["GAUGE"] == ["GAUGE/2_SEAM"]
        assert all("offsets" not in p for p in manifest(zipped(c, settings=False))["parts"])
        contents = c.get("/api/transfer/contents").json()["parts"]
        assert {p["file_id"]: p["offsets"] for p in contents}["TP1"] == 1

    with app_client(b) as c:
        token, parts = plan(c, body)
        assert parts["TP1"]["offsets"] == "new" and parts["GAUGE"]["offsets"] == "new"
        r = c.post(f"/api/transfer/import/{token}/apply", json={"overwrite": True}).json()
        assert r["imported"] and r["offsets_written"] == []  # only when asked
        assert store(b).list_part_adjusts() == []
        token, parts = plan(c, body)
        assert parts["TP1"]["status"] == "same" and parts["TP1"]["offsets"] == "new"
        r = c.post(f"/api/transfer/import/{token}/apply", json={"offsets": True}).json()
        assert sorted(r["offsets_written"]) == ["GAUGE/2_SEAM", "TP1/RH"]
        rec = store(b).load_part_adjust("TP1/RH")
        assert (
            rec is not None and rec.cameras == {"cam1": up, "cam2": turned} and "import" in (rec.note or "")
        )
        token, parts = plan(c, body)
        assert parts["TP1"]["offsets"] == "same"
        # this PC's own correction differs: said so, replaced only on request, and kept in the history
        save(b, "TP1/RH", cam1=turned)
        token, parts = plan(c, body)
        assert parts["TP1"]["offsets"] == "changed" and parts["GAUGE"]["offsets"] == "same"
        r = c.post(f"/api/transfer/import/{token}/apply", json={"offsets": True}).json()
        assert r["offsets_written"] == ["TP1/RH"]
        old = [yaml.safe_load(f.read_text("utf-8")) for f in store(b).history_dir.glob("part-TP1__RH-*.yaml")]
        assert any(o["cameras"] == {"cam1": turned.model_dump()} for o in old)


def test_unreadable_offset_is_refused(tmp_path: Path) -> None:
    from aikensa.core.paths import AppPaths
    from aikensa.transfer.package import Manifest, ManifestPart, Package, plan_import

    home = make_home(tmp_path / "a", part=PART)
    pkg = tmp_path / "pkg"
    (pkg / "offsets").mkdir(parents=True)
    (pkg / "parts").mkdir()
    (pkg / "parts" / "TP1.yaml").write_text(yaml.safe_dump(PART, allow_unicode=True), encoding="utf-8")
    head = "recipe_id: {}\nprofile: default\nupdated_at: 2026-12-01T00:00:00\ncameras: {{cam1: {{dx: {}}}}}\n"
    part = ManifestPart(
        file_id="TP1",
        path="parts/TP1.yaml",
        recipes=["TP1/RH", "TP1/LH"],
        offsets={"TP1/RH": "offsets/o.yaml"},
    )
    m = Manifest(created_at="2026-12-16", app_version="0", parts=[part])
    paths = AppPaths(home=home, data_dir=home / "data")
    for text in (head.format("TP1/LH", 5), head.format("TP1/RH", 9999), "]"):  # other part, too far, no YAML
        (pkg / "offsets" / "o.yaml").write_text(text, encoding="utf-8")
        with pytest.raises(PackageError, match="camera offset of TP1/RH"):
            plan_import(paths, "st", Package(pkg, m))
