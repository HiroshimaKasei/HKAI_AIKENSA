"""Detector classes by name: a retrained model with the same names in another order must not change what a
part checks (engine/class_names.py)."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient

from aikensa.engine import new_part
from aikensa.engine.class_names import Origin, came_from, origin_of, uses_ids
from aikensa.engine.library import Inspector
from aikensa.engine.model_assign import check_assignment, compare
from aikensa.engine.part_edit import backups, set_values
from aikensa.engine.runner import run
from aikensa.inference.backend import FakeBackend
from aikensa.inference.registry import ModelRegistry
from aikensa.model_updates.part_releases import PartUpdates
from tests.test_layouts import Rig, layout, pos
from tests.test_model_import import PART
from tests.test_model_updates import Pc, _fake_checkpoints, maker, share  # noqa: F401  (fixtures)
from tests.test_part_updates import app, rows, take, wait_models
from tests.test_production import PROD_STATION, TEST_PART, prod_home  # noqa: F401  (fixture)
from tests.test_recipe_engine import det

LIBRARY = Path(__file__).parent / "fixtures" / "library"
CLIP, HANIRE = "TP2/clip@current", "TP2/hanire@current"
CLASSIFY = {"task": "classify", "names": {0: "OK", 1: "HANIRE"}}
OLD = {0: "CLIPBROWN", 1: "CLIPWHITE", 2: "HOLE"}
NEW = {0: "HOLE", 1: "CLIPBROWN", 2: "CLIPWHITE"}  # trained again: the same names, another order


def part(by_name: bool = False) -> dict[str, Any]:
    """Colour checked by a list of ids and no filter by name: nothing else would notice."""
    p = json.loads(json.dumps(PART))
    p["spec"]["clip_ids"] = [1, 0, 1]
    p["pipeline"][1] = {"id": "clips", "step": "filter_sort", "source": "raw", "drop_classes": ["HOLE"]}
    p["pipeline"].insert(
        2, {"id": "colour", "step": "class_sequence_check", "source": "clips", "expect": "clip_ids"}
    )
    p["verdict"].insert(0, {"when": "fail(colour)", "reason": "CLIP_COLOR_MISMATCH"})
    if by_name:
        p["spec"]["clip_ids"] = ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"]
        p["pipeline"][2]["by"] = "name"
    return p


def detect(names: dict[int, str]) -> dict[str, Any]:
    return {"task": "detect", "names": names}


def recipe(pc: Pc, rid: str = "TP2") -> Any:
    return pc.updates.inspector.library.recipe(rid)


def colour_ok(pc: Pc, names: dict[int, str], found: list[str]) -> bool:
    """The colour check on clips the detector (with these ids) calls ``found``."""
    ids = {n: i for i, n in names.items()}
    dets = [det(20 + 40 * i, 30, cls=ids[n], name=n) for i, n in enumerate(found)]
    c = pc.updates.inspector.compiled("TP2")
    out = run(c, np.zeros((60, 200, 3), np.uint8), FakeBackend(detections={"clip": dets}),
              pc.updates.inspector.models_for(c))  # fmt: skip
    return bool(out.outputs["colour"].ok)


@pytest.fixture
def pc(tmp_path: Path) -> Pc:
    p = Pc(tmp_path / "pc", part=part())
    p.link(CLIP, detect(OLD), "v1")
    p.link(HANIRE, CLASSIFY, "v1")
    return p


def test_the_ids_become_the_names_of_the_linked_model(pc: Pc) -> None:
    before = pc.part_file.read_bytes()
    assert uses_ids(recipe(pc))
    assert pc.updates.inspector.name_classes() == ["TP2"]
    r = recipe(pc)
    assert r.spec["clip_ids"] == ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"] and not uses_ids(r)
    kept = pc.paths.part_history_dir / "TP2" / "class-ids"
    assert [b.read_bytes() for b in kept.glob("*.yaml")] == [before]
    assert backups(pc.paths, "TP2") == []  # 元に戻す takes back what a person changed, not this
    assert pc.updates.inspector.name_classes() == []  # nothing left, nothing written
    assert len(list(kept.glob("*.yaml"))) == 1


def test_same_names_in_another_order_checks_the_same_colours(pc: Pc) -> None:
    good, wrong = ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"], ["CLIPBROWN", "HOLE", "CLIPBROWN"]
    assert colour_ok(pc, OLD, good)
    assert not colour_ok(pc, NEW, good)  # by id: the good part would be NG with the new model
    pc.updates.inspector.name_classes()
    for names in (OLD, NEW):
        assert colour_ok(pc, names, good) and not colour_ok(pc, names, wrong)


def test_linking_on_the_models_page_names_them_first(pc: Pc) -> None:
    new = pc.reg.add(_ckpt(pc, detect(NEW), "v2")).sha256
    other = pc.reg.add(_ckpt(pc, detect({**NEW, 2: "WHITE"}), "v3")).sha256
    with app(pc.paths.home) as c:
        body = {"recipe_id": "TP2", "model": "clip", "sha256": new, "dry_run": False}
        r = c.post("/api/models/assign", json=body)
        assert r.status_code == 200 and r.json()["applied"], r.text
        assert recipe(pc).spec["clip_ids"] == ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"]
        r = c.post("/api/models/assign", json={**body, "sha256": other})  # a wrong name is told, not linked
        assert r.status_code == 409 and "CLIPWHITE" in r.json()["detail"]


def _ckpt(pc: Pc, info: dict[str, Any], version: str) -> Path:
    f = pc.paths.data_dir / f"clip_{version}.pt"
    f.write_text(json.dumps({**info, "version": version}), "utf-8")
    return f


def test_ids_that_stay_are_warned_about(pc: Pc) -> None:
    """A part that still names classes by id (here: before the change): a moved id is not "ok"."""
    insp: Inspector = pc.updates.inspector
    same = pc.reg.add(_ckpt(pc, detect(OLD), "v2")).sha256
    moved = pc.reg.add(_ckpt(pc, detect(NEW), "v3")).sha256
    assert check_assignment(pc.reg, insp.compiled("TP2"), "clip", same).ok
    chk = check_assignment(pc.reg, insp.compiled("TP2"), "clip", moved)
    assert not chk.ok and len(chk.moved) == 2 and "CLIPWHITE" in chk.warnings[0]


@pytest.mark.parametrize(
    "names",
    [
        {0: "CLIPBROWN"},  # no class 1
        {0: "CLIP", 1: "CLIP", 2: "HOLE"},  # two classes with one name
    ],
)
def test_what_cannot_be_named_stays(pc: Pc, names: dict[int, str]) -> None:
    before = pc.part_file.read_bytes()
    pc.link(CLIP, detect(names), "v9")
    os.utime(pc.part_file)  # its ids were written with this model linked
    assert pc.updates.inspector.name_classes() == [] and pc.part_file.read_bytes() == before


def test_ids_that_do_not_fit_the_filter_stay(pc: Pc) -> None:
    """The model was exchanged before this program came: the names in the part say it, so nothing is fixed
    to the wrong colour."""
    p = part()
    p["spec"]["clip_ids"] = [1, 1, 1]
    p["pipeline"][1] = {"id": "clips", "step": "filter_sort", "source": "raw", "keep_classes": ["CLIPWHITE"]}
    pc.part_file.write_text(yaml.safe_dump(p), encoding="utf-8")
    pc.link(CLIP, detect(NEW), "v2")  # id 1 is CLIPBROWN here
    os.utime(pc.part_file)  # nothing tells that its ids are older
    assert pc.updates.inspector.name_classes() == [] and uses_ids(recipe(pc))


@pytest.mark.parametrize("by", ["this program", "an older one"])
def test_a_draft_means_the_model_it_was_tested_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, by: str
) -> None:
    """Its ids came with a template, before any model; a second model with another order was linked after the
    first one, and 公開 came after the test with that one."""
    p = {**part(), "status": "draft"}
    p["spec"]["clip_ids"] = [0, 0, 0]
    pc = Pc(tmp_path / "pc", part=p)
    long_ago = time.time() - 86400
    os.utime(pc.part_file, (long_ago, long_ago))
    pc.link(HANIRE, CLASSIFY, "v1")
    pc.link(CLIP, detect({0: "CLIPBROWN", 1: "CLIPWHITE", 2: "HOLE"}), "v1")
    pc.link(CLIP, detect({0: "CLIPWHITE", 1: "CLIPBROWN", 2: "HOLE"}), "v2")
    insp = pc.updates.inspector
    pf = insp.library.files()["TP2"]
    if by == "this program":
        monkeypatch.setattr(new_part, "checklist", lambda *_: {"blockers": []})
        new_part.publish(insp, pf, tmp_path)
    else:
        set_values(pf, None, {("status",): None}, insp.library.reasons, insp.paths)
        assert insp.name_classes() == ["TP2"]
    assert recipe(pc).spec["clip_ids"] == ["CLIPWHITE"] * 3


def test_another_spelling_is_still_the_same_class(tmp_path: Path) -> None:
    """A program that read ids took a model with other spellings without a word: the part keeps working."""
    pc = Pc(tmp_path / "pc", part=part())
    pc.link(CLIP, detect({0: "CLIP_BROWN", 1: "CLIP_WHITE", 2: "HOLE"}), "v1")
    pc.link(HANIRE, CLASSIFY, "v1")
    os.utime(pc.part_file)
    data = yaml.safe_load(pc.reg.file.read_text("utf-8"))
    data["aliases"][CLIP]["since"] = "2026-01-01T00:00:00"
    pc.reg.file.write_text(yaml.safe_dump(data), "utf-8")
    long_ago = time.time() - 3600
    os.utime(pc.part_file, (long_ago, long_ago))
    pc.link(CLIP, detect({0: "CLIPWHITE", 1: "CLIPBROWN", 2: "HOLE"}), "v2")
    assert pc.updates.inspector.name_classes() == ["TP2"]
    assert recipe(pc).spec["clip_ids"] == ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"]


def test_a_refused_note_does_not_stop_the_other_parts(tmp_path: Path) -> None:
    """The part list of アセット管理 cannot be written just now: every part still gets its names (one left
    with ids would be judged by them until the next start)."""
    pc = Pc(tmp_path / "pc", part=part())
    pc.part_file.with_name("TP9.yaml").write_text(yaml.safe_dump(part()), encoding="utf-8")
    pc.link(CLIP, detect(OLD), "v1")
    insp = pc.updates.inspector

    def refused(_: Any) -> None:
        raise PermissionError("in use")

    insp.on_classes_named = refused
    assert sorted(insp.name_classes()) == ["TP2", "TP9"]
    assert not any(uses_ids(insp.library.recipe(p)) for p in ("TP2", "TP9"))


def test_drafts_and_missing_models_wait(tmp_path: Path) -> None:
    pc = Pc(tmp_path / "new", part={**part(), "status": "draft"})
    pc.link(CLIP, detect(OLD), "v1")
    assert pc.updates.inspector.name_classes() == []
    pc.part_file.write_text(yaml.safe_dump(part()), encoding="utf-8")
    assert pc.updates.inspector.name_classes() == ["TP2"]
    empty = Pc(tmp_path / "empty", part=part())
    assert empty.updates.inspector.name_classes() == []


def test_every_reference_part_can_be_named(tmp_path: Path) -> None:
    """Every part file of the library, with made-up names: only the class lists change, for all variants."""
    pc = Pc(tmp_path / "lib", part=None)
    shutil.copytree(LIBRARY, pc.paths.parts_dir, dirs_exist_ok=True)
    lib = pc.updates.inspector.library
    recs = {i.id: lib.recipe(i.id) for i in lib.infos()}
    for r in recs.values():
        for m in r.models.values():
            if m.alias and m.alias not in pc.reg.aliases():
                names = {i: f"C{i}" for i in range(7)}
                names.update(_named_ids(recs, m.alias))
                f = pc.paths.data_dir / "x.pt"
                f.write_text(json.dumps({"task": m.task, "names": names, "a": m.alias}), "utf-8")
                pc.reg.add(f, alias=m.alias)
    want = {rid.partition("/")[0] for rid, r in recs.items() if uses_ids(r)}
    assert len(want) >= 8 and set(pc.updates.inspector.name_classes()) == want
    assert not [rid for rid in recs if uses_ids(lib.recipe(rid))]


def _named_ids(recs: dict[str, Any], alias: str) -> dict[int, str]:
    """The ids whose name the parts themselves tell: a filter by one name + an order list of one id."""
    out: dict[int, str] = {}
    for r in recs.values():
        if alias not in {m.alias for m in r.models.values()}:
            continue
        ids = set(r.spec.get("clip_ids") or [])
        keep = next((s.params["keep_classes"] for s in r.pipeline if s.id == "clips" and
                     s.params.get("keep_classes")), [])  # fmt: skip
        if len(ids) == 1 and len(keep) == 1 and isinstance(keep[0], str):
            out[ids.pop()] = keep[0]
        if "id_sequence" in r.spec:
            out.update({0: "CLIPBLACK", 1: "MARKINGYELLOW", 2: "MARKINGPINK"})
    return out


def test_released_model_in_another_order(tmp_path: Path, share: Path) -> None:  # noqa: F811
    """The whole way: the publishing PC releases a retrained model; a line PC whose part still has ids names
    them with its old model first, then takes the new one."""
    office = Pc(tmp_path / "office", part=part(by_name=True)).publisher(share)
    office.link(CLIP, detect(OLD), "v1")
    office.link(HANIRE, CLASSIFY, "v1")
    office.publish(CLIP, HANIRE)
    line = Pc(tmp_path / "line", part=part(by_name=True)).follow(office)
    assert line.check() == {CLIP: "same", HANIRE: "same"}
    line.part_file.write_text(yaml.safe_dump(part()), encoding="utf-8")  # as an older program left it
    v2 = office.link(CLIP, detect(NEW), "v2")
    office.publish(CLIP)
    assert line.check()[CLIP] == "same" and line.reg.aliases()[CLIP] == v2
    assert recipe(line).spec["clip_ids"] == ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"]
    assert colour_ok(line, NEW, ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"])


def test_asset_list_does_not_call_it_changed(maker: Pc, tmp_path: Path) -> None:  # noqa: F811
    """A version published with ids: the PC that took it still has that version after the change to names; the
    publishing PC may publish it again."""
    maker.link(CLIP, detect(OLD), "v2")
    maker.publish(CLIP)
    maker.part_file.write_text(yaml.safe_dump(part()), encoding="utf-8")
    parts = PartUpdates(maker.paths, maker.updates.inspector.library, maker.updates, "test")
    parts.publish(["TP2"], "with ids")
    line = Pc(tmp_path / "line", part=None).follow(maker)
    line.check()
    with app(line.paths.home) as c:
        assert rows(c, check=True)["TP2"]["state"] == "new"
        take(c)
        wait_models(c)
        for _ in range(100):  # the models came after the part: named then
            if not uses_ids(recipe(line)):
                break
            time.sleep(0.05)
        assert recipe(line).spec["clip_ids"] == ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"]
        assert rows(c)["TP2"]["state"] == "same"
    maker.updates.inspector.on_classes_named = parts.renamed
    assert maker.updates.inspector.name_classes() == ["TP2"]
    row = next(r for r in parts.rows(publishing=True) if r["file_id"] == "TP2")
    assert row["state"] == "changed" and row["publishable"]


def test_at_the_program_start(pc: Pc) -> None:
    with app(pc.paths.home):
        for _ in range(100):
            if not uses_ids(recipe(pc)):
                break
            time.sleep(0.05)
    assert recipe(pc).spec["clip_ids"] == ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"]


# -- old and new model side by side, before linking ------------------------------------------------------
def _rows(old: dict[int, str], new: dict[int, str], used: Any = ()) -> list[tuple[Any, ...]]:
    return [(r.name, r.old_id, r.new_id, r.status, r.used) for r in compare(old, new, used)]


def test_compare_two_models() -> None:
    assert {r[3] for r in _rows(OLD, OLD)} == {"same"}
    assert _rows(OLD, NEW, ["CLIPWHITE"]) == [
        ("CLIPBROWN", 0, 1, "moved", False),
        ("CLIPWHITE", 1, 2, "moved", True),
        ("HOLE", 2, 0, "moved", False),
    ]
    assert _rows({0: "CLIP", 1: "HOLE"}, {0: "CLIP", 1: "MARK"}, [1]) == [
        ("CLIP", 0, 0, "same", False),
        ("HOLE", 1, None, "missing", True),  # used by its id in the old model
        ("MARK", None, 1, "added", False),
    ]


def test_compare_finds_other_spellings() -> None:
    (r,) = compare({0: "CLIPWHITE"}, {0: "Clip White"}, ["CLIPWHITE"])
    assert (r.status, r.old_name, r.name, r.used) == ("spelling", "CLIPWHITE", "Clip White", True)
    # an exact name is never given to a similar one
    assert [x[3] for x in _rows({0: "clip", 1: "CLIP"}, {0: "CLIP"})] == ["missing", "moved"]


def test_the_link_check_compares(pc: Pc) -> None:
    new = pc.reg.add(_ckpt(pc, detect(NEW), "v2")).sha256
    fresh = Pc(pc.paths.home.parent / "fresh", part=part())
    with app(pc.paths.home) as c:
        body = {"recipe_id": "TP2", "model": "clip", "sha256": new, "dry_run": True}
        rows_ = c.post("/api/models/assign", json=body).json()["comparison"]
    assert [(r["name"], r["old_id"], r["new_id"], r["status"]) for r in rows_] == [
        ("CLIPBROWN", 0, 1, "moved"),
        ("CLIPWHITE", 1, 2, "moved"),
        ("HOLE", 2, 0, "moved"),
    ]
    assert [r["name"] for r in rows_ if r["used"]] == ["CLIPBROWN", "CLIPWHITE"]  # HOLE is only left out
    sha = fresh.reg.add(_ckpt(fresh, detect(OLD), "v1")).sha256  # an empty slot: nothing to compare
    assert (
        check_assignment(fresh.reg, fresh.updates.inspector.compiled("TP2"), "clip", sha).comparison is None
    )


def test_the_other_side_with_the_same_model_counts(pc: Pc) -> None:
    """RH does not ask for the brown clip, LH does: a model without it is refused from RH's page too."""
    p = part(by_name=True)
    p["variants"] = {
        "RH": {"spec": {"clip_ids": ["CLIPWHITE"] * 3}},
        "LH": {"spec": {"clip_ids": ["CLIPBROWN"] * 3}},
    }
    pc.part_file.write_text(yaml.safe_dump(p), encoding="utf-8")
    new = pc.reg.add(_ckpt(pc, detect({0: "CLIPWHITE", 1: "HOLE"}), "v2")).sha256
    with app(pc.paths.home) as c:
        body = {"recipe_id": "TP2/RH", "model": "clip", "sha256": new, "dry_run": False}
        out = c.post("/api/models/assign", json={**body, "dry_run": True}).json()
        r = c.post("/api/models/assign", json=body)
    brown = next(x for x in out["comparison"] if x["name"] == "CLIPBROWN")
    assert (brown["status"], brown["used"], out["ok"], out["by_name"]) == ("missing", True, False, True)
    assert r.status_code == 409 and "TP2/LH" in r.json()["detail"] and "CLIPBROWN" in r.json()["detail"]


# -- an older file with ids comes back when a model with another order is linked --------------------------
WHITE_BROWN = ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"]


def _link_at(pc: Pc, names: dict[int, str], version: str, since: str, trained: str | None = None) -> str:
    """Link a detector as if it had been done at ``since``."""
    info = {**detect(names), **({"trained_at": trained} if trained else {})}
    sha = str(pc.reg.add(_ckpt(pc, info, version), alias=CLIP).sha256)
    data = yaml.safe_load(pc.reg.file.read_text("utf-8"))
    a = data["aliases"][CLIP]
    a["since"] = since
    if a["history"]:
        a["history"][-1]["until"] = since
    pc.reg.file.write_text(yaml.safe_dump(data), "utf-8")
    return sha


def _written(f: Path, day: str) -> None:
    t = datetime.fromisoformat(day).timestamp()
    os.utime(f, (t, t))


def test_undo_does_not_give_old_ids_the_new_models_names(pc: Pc) -> None:
    _link_at(pc, OLD, "a", "2026-12-01T08:00:00")
    ids = pc.part_file.read_bytes()
    hist = pc.paths.part_history_dir / "TP2"
    hist.mkdir(parents=True)
    (hist / "20261216-090000-000000.yaml").write_bytes(ids)  # written on 12-10, edited after the new model
    _written(hist / "20261216-090000-000000.yaml", "2026-12-10")
    pc.updates.inspector.name_classes()
    _link_at(pc, NEW, "b", "2026-12-15T08:00:00")  # retrained since: id 1 is CLIPBROWN now
    with app(pc.paths.home) as c:
        r = c.post("/api/part-files/TP2/undo")
        assert r.status_code == 200, r.text
    assert recipe(pc).spec["clip_ids"] == WHITE_BROWN
    assert not (hist / "class-ids" / "from.json").exists()


def test_a_deleted_part_comes_back_with_its_own_names(pc: Pc) -> None:
    _link_at(pc, OLD, "a", "2026-12-01T08:00:00")
    ids = pc.part_file.read_bytes()
    with app(pc.paths.home) as c:
        assert c.delete("/api/part-files/TP2").status_code in (200, 204)
        old = next((pc.paths.part_history_dir / "TP2" / "deleted").iterdir())
        (old / "TP2.yaml").write_bytes(ids)  # deleted with an older program: still ids
        _written(old / "TP2.yaml", "2026-12-10")
        stamp = old.rename(old.with_name("20261210-090000")).name
        _link_at(pc, NEW, "b", "2026-12-15T08:00:00")
        r = c.post(f"/api/deleted-parts/TP2/{stamp}/restore")
        assert r.status_code == 200, r.text
    assert recipe(pc).spec["clip_ids"] == WHITE_BROWN


def _package(pc: Pc, models: bool, created: str) -> Path:
    from aikensa.transfer.package import plan_export, write_package

    plan = plan_export(pc.paths, "test", ["TP2"], models=models, settings=False, repo=False)
    plan.manifest.created_at = created
    z = pc.paths.data_dir / f"{models}.zip"
    write_package(plan, z)
    return z


def _import(pc: Pc, z: Path) -> Any:
    from aikensa.transfer.package import ImportChoice, apply_import, open_package

    pkg = open_package(z, pc.paths.data_dir / f"open-{z.stem}")
    return apply_import(pc.paths, "test", pkg, ImportChoice(overwrite=True, settings=False))


def test_a_package_brings_the_model_its_ids_mean(pc: Pc, tmp_path: Path) -> None:
    z = _package(pc, True, "2026-12-10T09:00:00")  # made by an older program: ids, and the model with them
    here = Pc(tmp_path / "here", part=part())
    here.link(CLIP, detect(NEW), "other")  # this PC's own part: id 1 = CLIPBROWN
    here.link(HANIRE, CLASSIFY, "v1")
    res = _import(here, z)
    assert res.imported == ["TP2"] and recipe(here).spec["clip_ids"] == WHITE_BROWN


def test_this_pcs_parts_are_named_before_an_import_moves_the_slot(pc: Pc, tmp_path: Path) -> None:
    z = _package(pc, True, "2026-12-10T09:00:00")
    here = Pc(tmp_path / "here", part=part())
    here.link(CLIP, detect(NEW), "other")
    other = here.part_file.with_name("TP3.yaml")  # shares the slot, still has ids: 1 = CLIPBROWN here
    other.write_text(yaml.safe_dump({**part(), "part_number": "TP-3"}), encoding="utf-8")
    _import(here, z)
    assert recipe(here, "TP3").spec["clip_ids"] == ["CLIPBROWN", "HOLE", "CLIPBROWN"]
    assert recipe(here).spec["clip_ids"] == WHITE_BROWN


def test_ids_of_a_model_nobody_has_are_refused(pc: Pc, tmp_path: Path) -> None:
    """An earlier version from the server, on a PC that only knows the model trained after it."""
    z = _package(pc, False, "2026-12-10T09:00:00")
    here = Pc(tmp_path / "here", part=None)
    _link_at(here, NEW, "b", "2026-12-20T08:00:00", trained="2026-12-15T10:00:00")
    here.link(HANIRE, CLASSIFY, "v1")
    res = _import(here, z)
    assert res.imported == [] and "older model" in res.skipped["TP2"]
    assert not here.part_file.exists()
    # trained before the version was made: its ids are the ones of this model
    _link_at(here, OLD, "c", "2026-12-21T08:00:00", trained="2026-12-05T10:00:00")
    old = here.reg.file.read_text("utf-8")
    here.reg.file.write_text(old, "utf-8")
    assert _import(here, _package(pc, False, "2026-12-21T09:00:00")).imported == ["TP2"]
    assert recipe(here).spec["clip_ids"] == WHITE_BROWN


def test_released_model_newer_than_the_ids_waits(tmp_path: Path, share: Path) -> None:  # noqa: F811
    """The part came first (ids, no model here yet), then a model trained after it: not linked, and told."""
    office = Pc(tmp_path / "office", part=part(by_name=True)).publisher(share)
    office.link(CLIP, {**detect(NEW), "trained_at": "2026-12-15T10:00:00"}, "v2")
    office.link(HANIRE, CLASSIFY, "v1")
    office.publish(CLIP, HANIRE)
    line = Pc(tmp_path / "line", part=part()).follow(office)
    came_from(line.paths, line.part_file, Origin(datetime(2026, 12, 10)))
    line.check()
    assert line.problems()[CLIP] == "classes" and CLIP not in line.reg.aliases()
    came_from(line.paths, line.part_file, Origin(datetime(2026, 12, 20)))
    line.check()
    assert recipe(line).spec["clip_ids"] == ["CLIPBROWN", "HOLE", "CLIPBROWN"]


def test_registry_knows_what_was_linked_when(pc: Pc) -> None:
    first = pc.reg.aliases()[CLIP]
    a = _link_at(pc, OLD, "a", "2026-12-01T08:00:00")
    b = _link_at(pc, NEW, "b", "2026-12-15T08:00:00")
    data = yaml.safe_load(pc.reg.file.read_text("utf-8"))
    data["aliases"][CLIP]["history"][0]["since"] = "2026-11-01T08:00:00"
    data["aliases"][CLIP]["history"][1]["since"] = "2026-12-01T08:00:00"
    pc.reg.file.write_text(yaml.safe_dump(data), "utf-8")
    at = [pc.reg.linked_at(CLIP, datetime(2026, m, d)) for m, d in ((10, 1), (11, 5), (12, 5), (12, 16))]
    assert at == [first, first, a, b]


def test_an_older_file_put_back_is_not_from_the_package(pc: Pc) -> None:
    def file() -> Any:
        return pc.updates.inspector.library.files()["TP2"]

    came_from(pc.paths, pc.part_file, Origin(datetime(2026, 12, 10), {CLIP: "x"}))
    assert origin_of(pc.paths, file()) == Origin(datetime(2026, 12, 10), {CLIP: "x"})
    _written(pc.part_file, "2026-12-01")  # 元に戻す: from before the package
    assert origin_of(pc.paths, file()) is None


# -- an older program linked a model with another order before this change came (2026-12-22, 828XXW0X0P) -----
def _linked_too_early(pc: Pc) -> None:
    _link_at(pc, OLD, "a", "2026-12-01T08:00:00")
    _written(pc.part_file, "2026-12-10")
    _link_at(pc, NEW, "b", "2026-12-15T08:00:00")


def test_ids_mean_the_model_linked_when_they_were_written(pc: Pc) -> None:
    _linked_too_early(pc)
    assert not colour_ok(pc, NEW, WHITE_BROWN)  # what the older program does now: a good part is NG
    assert pc.updates.inspector.name_classes() == ["TP2"]
    assert recipe(pc).spec["clip_ids"] == WHITE_BROWN and colour_ok(pc, NEW, WHITE_BROWN)


def test_another_edit_after_the_link_does_not_change_what_the_ids_mean(pc: Pc) -> None:
    from aikensa.engine.part_edit import set_values

    _linked_too_early(pc)
    insp: Inspector = pc.updates.inspector
    set_values(insp.library.files()["TP2"], None, {("spec", "pitch"): [31.0, 30.0]}, None, pc.paths)
    insp.name_classes()
    assert recipe(pc).spec["pitch"] == [31.0, 30.0] and recipe(pc).spec["clip_ids"] == WHITE_BROWN


def test_ids_written_for_the_new_model_mean_the_new_model(pc: Pc) -> None:
    from aikensa.engine.part_edit import set_values

    _linked_too_early(pc)
    insp: Inspector = pc.updates.inspector  # someone saw the NG and put the ids of the new model
    set_values(insp.library.files()["TP2"], None, {("spec", "clip_ids"): [2, 1, 2]}, None, pc.paths)
    insp.name_classes()
    assert recipe(pc).spec["clip_ids"] == WHITE_BROWN


def test_an_import_with_an_older_program_linked_the_model_after_the_file(pc: Pc) -> None:
    _link_at(pc, NEW, "a", "2026-12-01T08:00:00")
    _written(pc.part_file, "2026-12-15T07:58:00")  # unpacked, then looked at, then imported
    _link_at(pc, OLD, "b", "2026-12-15T08:00:00")
    data = yaml.safe_load(pc.reg.file.read_text("utf-8"))
    data["aliases"][CLIP]["note"] = "import (package lab 2026-12-15)"
    pc.reg.file.write_text(yaml.safe_dump(data), "utf-8")
    pc.updates.inspector.name_classes()
    assert recipe(pc).spec["clip_ids"] == WHITE_BROWN


def test_linking_a_newer_model_by_hand_is_warned_about(pc: Pc) -> None:
    came_from(pc.paths, pc.part_file, Origin(datetime(2026, 12, 10)))
    data = yaml.safe_load(pc.reg.file.read_text("utf-8"))
    del data["aliases"][CLIP]  # the part came first, its model is not here yet
    pc.reg.file.write_text(yaml.safe_dump(data), "utf-8")
    new = pc.reg.add(_ckpt(pc, {**detect(NEW), "trained_at": "2026-12-15T10:00:00"}, "v2")).sha256
    with app(pc.paths.home) as c:
        body = {"recipe_id": "TP2", "model": "clip", "sha256": new, "dry_run": True}
        r = c.post("/api/models/assign", json=body)
        assert r.status_code == 200, r.text
        assert not r.json()["ok"] and "older model" in " ".join(r.json()["warnings"])


def test_a_file_saved_at_the_same_moment_is_not_overwritten(pc: Pc, monkeypatch: pytest.MonkeyPatch) -> None:
    from aikensa.engine import class_names

    _link_at(pc, OLD, "a", "2026-12-01T08:00:00")
    named_text = class_names.named_text

    def saved_meanwhile(*a: Any, **kw: Any) -> Any:
        text = named_text(*a, **kw)
        pc.part_file.write_text(
            pc.part_file.read_text("utf-8").replace("mm_per_px: 0.5", "mm_per_px: 0.6"), "utf-8"
        )
        return text

    monkeypatch.setattr(class_names, "named_text", saved_meanwhile)
    assert pc.updates.inspector.name_classes() == []
    assert "mm_per_px: 0.6" in pc.part_file.read_text("utf-8")
    monkeypatch.undo()


# -- no inspection while part files change ---------------------------------------------------------
def _by_id(home: Path) -> None:
    """TP1 and TP2 as an older program left them: three white clips, by id, written before the slot got a
    detector with another order (id 1 was CLIPWHITE, now it is CLIPBROWN)."""
    p = json.loads(json.dumps({**TEST_PART, "operator": {}}))
    p["models"]["clip"] = {"alias": "TP1/clip@current", "task": "detect"}
    p["spec"]["clip_ids"] = [1, 1, 1]
    p["pipeline"].insert(
        2, {"id": "colour", "step": "class_sequence_check", "source": "clips", "expect": "clip_ids"}
    )
    p["verdict"].insert(0, {"when": "fail(colour)", "reason": "CLIP_COLOR_MISMATCH"})
    for n in ("TP1", "TP2"):
        f = home / "data" / "parts" / "TEST" / f"{n}.yaml"
        f.write_text(yaml.safe_dump({**p, "part_number": n}), encoding="utf-8")
        _written(f, "2026-12-10")


def test_first_press_of_a_layout_with_class_ids(prod_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """A press that comes before the ids have become names waits: judged by the old ids it could pass a wrong
    clip colour, for every position."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    slot, now = "TP1/clip@current", {0: "CLIPWHITE", 1: "CLIPBROWN"}
    st = prod_home / "config" / "stations" / "prod.yaml"
    st.write_text(PROD_STATION.replace("[TP1]", "[TP1, TP2]"), encoding="utf-8")
    _by_id(prod_home)
    reg = ModelRegistry(prod_home / "data" / "models")
    for names in ({0: "CLIPBROWN", 1: "CLIPWHITE"}, now):
        f = prod_home / "x.pt"
        f.write_text(json.dumps(detect(names)), "utf-8")
        reg.add(f, alias=slot)
    data = yaml.safe_load(reg.file.read_text("utf-8"))
    data["aliases"][slot]["since"] = "2026-12-15T08:00:00"
    data["aliases"][slot]["history"][0]["since"] = "2026-12-01T08:00:00"
    reg.file.write_text(yaml.safe_dump(data), "utf-8")
    mine = prod_home / "data" / "settings" / "prod"
    (mine / "layouts").mkdir(parents=True)
    (mine / "layouts" / "L1.yaml").write_text(yaml.safe_dump(layout(pos("TP1"), pos("TP2", y=100))), "utf-8")
    (mine / "production.yaml").write_text("{part: 'layout:L1', inspector_id: '123'}", "utf-8")

    def clips(img: np.ndarray, **kw: Any) -> list[Any]:
        i = 1 if img[2, 2, 0] == 40 else 0  # painted 30 = white clips, 40 = brown ones
        return [det(x, 30, cls=i, name=now[i]) for x in (50, 90, 130)]

    with TestClient(create_app(Settings(station="prod", home=prod_home), configure_logging=False)) as c:
        rt = c.app.state.aikensa.runtime  # type: ignore[attr-defined]
        rt.production._worker.submit(lambda: None).result(60)  # the warm-ups of the start
        rig = Rig(c, c.app)
        rt.inspector._backend = FakeBackend(detections={"clip": clips})

        def verdicts() -> list[str]:
            return [p["state"] for p in c.get("/api/production").json()["layout"]["last"]["positions"]]

        rig.paint(40, 30)  # the layout of the last run sees the new files
        rig.press()
        assert verdicts() == ["NG", "OK"] and not uses_ids(rt.inspector.library.recipe("TP2"))

        _by_id(prod_home)  # the start again, on a slow PC: the press comes before the names
        go, name = threading.Event(), rt.inspector.name_classes
        monkeypatch.setattr(rt.inspector, "name_classes", lambda *a, **k: go.wait(30) and name(*a, **k))
        rt.start_naming()
        rows = len(rig.rows())
        assert c.post("/api/production/trigger").json()["accepted"]
        time.sleep(0.5)
        assert rig.prod.state == "busy" and len(rig.rows()) == rows  # it waits: never judged by the old ids
        go.set()
        assert rig.prod.wait_idle() and verdicts() == ["NG", "OK"]
