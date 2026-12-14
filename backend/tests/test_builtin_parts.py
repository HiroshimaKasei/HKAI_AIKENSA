"""Parts that come with the program (config/builtin_parts: the 日常点検 gauge). They are updated with the
program, never edited at run time; a PC's own values (crop, windows, mm/px, AI values such as the SAM
border) live in its settings. An old copy in data/parts is retired; a package brings only their models.
Also: every part is cut from the one merged canvas (a legacy ``calibration_profile: high`` reads as
default)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from aikensa.core.paths import AppPaths
from aikensa.domain.recipe import load_part_file
from aikensa.engine.library import Inspector, PartLibrary
from aikensa.engine.part_edit import PartEditError, set_values
from aikensa.engine.runner import compile_recipe
from aikensa.inference.registry import ModelRegistry
from aikensa.transfer.package import (
    ImportChoice,
    apply_import,
    open_package,
    plan_export,
    plan_import,
    write_package,
)

from .conftest import REPO_ROOT
from .test_sam_download import app_client, gauge_raw, make_home, weights

RID = "GAUGE_100MM/2_SEAM"
GAUGE_REL = Path("DAILY_CHECK") / "GAUGE" / "GAUGE_100MM.yaml"


def builtin_home(root: Path) -> Path:
    """A home whose gauge comes with the program (config/builtin_parts), none in data/parts."""
    home = make_home(root, {"sam2_t": [(root / "none" / "t.pt").as_uri()]})
    dest = home / "config" / "builtin_parts" / GAUGE_REL
    dest.parent.mkdir(parents=True)
    shutil.move(home / "data" / "parts" / GAUGE_REL, dest)
    return home


def paths_of(home: Path) -> AppPaths:
    return AppPaths(home=home, data_dir=home / "data")


def test_shipped_gauge_is_valid() -> None:
    """The gauge in git compiles with the shipped reason codes and outlines with SAM 2."""
    from aikensa.domain.reasons import load_reasons

    pf = load_part_file(REPO_ROOT / "config" / "builtin_parts" / GAUGE_REL)
    reasons = load_reasons(REPO_ROOT / "config" / "reasons.yaml")
    assert pf.raw["kind"] == "daily_check"
    assert pf.variants == ["1_LEFT", "2_SEAM", "3_RIGHT"]
    for rid in pf.recipe_ids():
        c = compile_recipe(pf.resolve(rid.partition("/")[2]), reasons)
        assert "refine" in {s.cfg.id for s in c.steps} and "sam" in c.model_names


def test_builtin_wins_and_an_old_copy_is_retired(tmp_path: Path) -> None:
    home = builtin_home(tmp_path / "h")
    paths = paths_of(home)
    old = paths.parts_dir / GAUGE_REL
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text(yaml.safe_dump({**gauge_raw(), "mm_per_px": 9.0}), encoding="utf-8")

    lib = PartLibrary.of(paths)
    pf = lib.files()["GAUGE_100MM"]
    assert pf.builtin and pf.raw["mm_per_px"] != 9.0  # the program's version, not the old copy
    assert lib.rel(pf) == GAUGE_REL.as_posix()

    insp = Inspector(paths, station="st")  # the start retires the old copy into the part history
    assert not old.exists()
    kept = list((paths.part_history_dir / "GAUGE_100MM" / "replaced-by-program").glob("*.yaml"))
    assert len(kept) == 1 and yaml.safe_load(kept[0].read_text("utf-8"))["mm_per_px"] == 9.0
    assert insp.library.files()["GAUGE_100MM"].builtin
    assert [i.file for i in insp.library.infos() if i.id == RID] == [GAUGE_REL.as_posix()]


def test_builtin_file_is_never_edited(tmp_path: Path) -> None:
    home = builtin_home(tmp_path / "h")
    paths = paths_of(home)
    pf = PartLibrary.of(paths).files()["GAUGE_100MM"]
    before = pf.path.read_bytes()  # type: ignore[union-attr]
    with pytest.raises(PartEditError, match="comes with the program"):
        set_values(pf, None, {("spec", "length"): [99.0]}, None, paths)
    assert pf.path.read_bytes() == before  # type: ignore[union-attr]


def test_ai_values_of_a_builtin_part_are_saved_on_this_pc(tmp_path: Path) -> None:
    home = builtin_home(tmp_path / "h")
    gauge = home / "config" / "builtin_parts" / GAUGE_REL
    before = gauge.read_bytes()
    local = home / "data" / "settings" / "st" / "parts" / "GAUGE_100MM.yaml"
    with app_client(home) as c:
        r = c.get(f"/api/parts/{RID}/inference").json()
        assert r["builtin"] is True and r["backups"] == 0
        step = next(s for s in r["steps"] if s["step"] == "refine")
        assert step["local_keys"] == [] and step["program"] == {"margin_px": 8, "margin": 0.1}

        r = c.put(f"/api/parts/{RID}/inference/refine", json={"values": {"margin_px": 20, "margin": 0.1}})
        assert r.status_code == 200, r.text
        step = next(s for s in r.json()["steps"] if s["step"] == "refine")
        assert step["margin_px"] == 20 and step["margin"] == 0.1
        assert step["local_keys"] == ["margin_px"]  # the same value as the program's is not kept
        assert gauge.read_bytes() == before  # the program's file is untouched
        assert yaml.safe_load(local.read_text("utf-8"))["steps"] == {"refine": {"margin_px": 20}}
        sam = c.get("/api/settings/sam").json()["parts"][0]
        assert sam["builtin"] and sam["local"] and sam["margin_px"] == 20
        assert (sam["program_margin_px"], sam["program_margin"]) == (8, 0.1)
        insp = c.app.state.aikensa.runtime.inspector  # type: ignore[attr-defined]
        for rid in ("GAUGE_100MM/1_LEFT", RID):  # every position
            assert next(s for s in insp.recipe(rid).pipeline if s.id == "refine").params["margin_px"] == 20

        # a note belongs to the program's file
        r = c.put(f"/api/parts/{RID}/inference/refine", json={"values": {}, "note": "x"})
        assert r.status_code == 422
        # back to the program's value
        r = c.delete(f"/api/parts/{RID}/inference/refine/local")
        assert r.status_code == 200, r.text
        step = next(s for s in r.json()["steps"] if s["step"] == "refine")
        assert step["margin_px"] == 8 and step["local_keys"] == []
        assert not c.get("/api/settings/sam").json()["parts"][0]["local"]
        assert not (yaml.safe_load(local.read_text("utf-8")) or {}).get("steps")


def test_package_brings_only_the_models_of_a_builtin_part(tmp_path: Path) -> None:
    src = builtin_home(tmp_path / "a")
    reg = ModelRegistry(paths_of(src).models_dir)
    e = reg.add(weights(tmp_path / "w" / "gauge.pt", b"gauge"), alias="DAILY_CHECK/gauge@current")
    plan = plan_export(paths_of(src), "st", ["GAUGE_100MM"], settings=False)
    zp = tmp_path / "pkg.zip"
    write_package(plan, zp)

    dst = builtin_home(tmp_path / "b")
    gauge = dst / "config" / "builtin_parts" / GAUGE_REL
    before = gauge.read_bytes()
    pkg = open_package(zp, tmp_path / "x")
    pp = next(p for p in plan_import(paths_of(dst), "st", pkg).parts if p.file_id == "GAUGE_100MM")
    assert pp.builtin and pp.status == "same" and pp.valid
    res = apply_import(paths_of(dst), "st", pkg, ImportChoice())
    assert "GAUGE_100MM" in res.imported
    assert not (paths_of(dst).parts_dir / GAUGE_REL).exists()  # the file is never written
    assert gauge.read_bytes() == before
    assert ModelRegistry(paths_of(dst).models_dir).aliases()["DAILY_CHECK/gauge@current"] == e.sha256


def test_every_part_uses_the_one_canvas(tmp_path: Path) -> None:
    """``calibration_profile: high`` (legacy second mounting height) reads as the default canvas: a part at
    another distance gets its own offset (手動補正, 品番毎) instead of its own homography."""
    raw = gauge_raw()
    raw["image"]["calibration_profile"] = "high"
    p = tmp_path / "P.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    pf = load_part_file(p)
    assert all(pf.resolve(v).image.calibration_profile == "default" for v in pf.variants)
    fixture = (
        REPO_ROOT / "backend" / "tests" / "fixtures" / "library" / "NISSAN" / "M_JC2D" / "808387UA1A.yaml"
    )
    assert "calibration_profile: high" in fixture.read_text("utf-8")
    old = load_part_file(fixture)
    for rid in old.recipe_ids():
        assert old.resolve(rid.partition("/")[2] or None).image.calibration_profile == "default"
