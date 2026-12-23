"""One detector for two parts, trained again without a class only one of them needs (828XXW0X0P / HOLE): the
other one gets the new model everywhere, this one keeps the earlier model (engine/own_slot.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

from aikensa.engine import part_edit as pe
from aikensa.model_updates import release as rel
from aikensa.model_updates.release import Release, UpdateError
from aikensa.transfer.package import ImportChoice, apply_import, open_package, plan_export, write_package
from tests.test_class_names import CLASSIFY, CLIP, HANIRE, detect, part
from tests.test_model_updates import Pc, _fake_checkpoints, share  # noqa: F401  (fixtures)
from tests.test_part_updates import app

BEFORE = {0: "CLIPWHITE", 1: "CLIPBROWN", 2: "HOLE"}
NO_HOLE = {0: "CLIPBROWN", 1: "CLIPWHITE"}  # and another order
OWN = "TP3/clip@current"


def _parts(pc: Pc, ids: bool = False, only: str | None = None) -> None:
    """TP2 (the CTR PLR part) knows no HOLE; TP3 lists it among its clips. Both use TP2/clip@current."""
    p = part(by_name=not ids)
    p["pipeline"][1] = {"id": "clips", "step": "filter_sort", "source": "raw"}
    q = {**json.loads(json.dumps(p)), "part_number": "TP-3"}
    q["spec"]["clip_ids"] = [0, 2, 0] if ids else ["CLIPWHITE", "HOLE", "CLIPWHITE"]
    p["spec"]["clip_ids"] = [0, 1, 0] if ids else ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"]
    pc.part_file.unlink(missing_ok=True)
    for name, body in (("TP2", p), ("TP3", q)):
        if only in (None, name):
            f = pc.part_file.with_name(f"{name}.yaml")
            f.write_text(yaml.safe_dump(body, allow_unicode=True), "utf-8")


def _pc(home: Path, **kw: Any) -> Pc:
    pc = Pc(home)
    _parts(pc, **kw)
    return pc


@pytest.fixture
def maker(tmp_path: Path, share: Path) -> Pc:  # noqa: F811
    pc = _pc(tmp_path / "maker").publisher(share)
    pc.link(CLIP, detect(BEFORE), "v1")
    pc.link(HANIRE, CLASSIFY, "v1")
    pc.publish(CLIP, HANIRE)
    return pc


def _asks(pc: Pc, rid: str) -> tuple[str, list[Any]]:
    r = pc.updates.inspector.library.recipe(rid)
    return str(r.models["clip"].alias), list(r.spec["clip_ids"])


def _new_model(pc: Pc) -> tuple[str, str]:
    old = pc.reg.aliases()[CLIP]
    return old, pc.link(CLIP, detect(NO_HOLE), "v2")


@pytest.mark.parametrize("ids", [False, True])  # True: the line PC's files still list ids
def test_the_line_takes_the_model_without_hole(maker: Pc, tmp_path: Path, ids: bool) -> None:
    line = _pc(tmp_path / "line", ids=ids).follow(maker)
    line.check()
    old, new = _new_model(maker)
    with app(maker.paths.home) as c:
        row = {r["alias"]: r for r in c.get("/api/model-updates/publishable").json()}[CLIP]
        assert row["problem"]["code"] == "classes" and row["keep_earlier"] == ["TP3"]
        r = c.post("/api/models/own-slot", json={"file_id": "TP3", "alias": CLIP})
        assert r.status_code == 200 and r.json() == {"file_id": "TP3", "alias": OWN, "sha256": old}
        rows = {r["alias"]: r for r in c.get("/api/model-updates/publishable").json()}
        assert rows[CLIP]["problem"] is None and rows[CLIP]["changed"] and not rows[CLIP]["keep_earlier"]
    maker.publish(CLIP, note="no HOLE")

    line.check()
    assert not line.problems() and line.reg.aliases() | {HANIRE: ""} == {CLIP: new, OWN: old, HANIRE: ""}
    assert _asks(line, "TP2") == (CLIP, ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"])
    assert _asks(line, "TP3") == (OWN, ["CLIPWHITE", "HOLE", "CLIPWHITE"])
    insp = line.updates.inspector
    assert {r: insp.models_for(insp.compiled(r))["clip"].sha256 for r in ("TP2", "TP3")} == {
        "TP2": new, "TP3": old,
    }  # fmt: skip
    line.check()  # nothing more to do
    assert line.states()[CLIP] == "same" and len(line.reg.aliases()) == 3

    v3 = maker.link(OWN, detect(BEFORE), "v3")  # the own slot is released like any other
    maker.publish(OWN)
    line.check()
    assert line.reg.aliases()[OWN] == v3 and line.reg.aliases()[CLIP] == new


def test_a_line_that_was_off_for_a_while(maker: Pc, tmp_path: Path) -> None:
    """It still has the first model: the own slot is released with the second one, which knows HOLE too."""
    line = _pc(tmp_path / "line").follow(maker)
    line.check()
    first = line.reg.aliases()[CLIP]
    second = maker.link(CLIP, detect(BEFORE), "v1b")
    maker.publish(CLIP)
    _, new = _new_model(maker)
    with app(maker.paths.home) as c:
        assert (
            c.post("/api/models/own-slot", json={"file_id": "TP3", "alias": CLIP}).json()["sha256"] == second
        )
    maker.publish(CLIP, OWN)
    assert maker.updates.release().models[OWN].earlier == [first]  # type: ignore[union-attr]
    line.check()
    assert line.reg.aliases()[CLIP] == new and line.reg.aliases()[OWN] in (first, second)
    line.check()
    assert line.reg.aliases()[OWN] == second and not line.problems()


def test_a_line_with_only_the_part_that_needs_it_stays(maker: Pc, tmp_path: Path) -> None:
    line = _pc(tmp_path / "line", only="TP3").follow(maker)
    line.check()
    old, _ = _new_model(maker)
    maker.updates.inspector.name_classes()
    with app(maker.paths.home) as c:
        c.post("/api/models/own-slot", json={"file_id": "TP3", "alias": CLIP})
    maker.publish(CLIP)
    line.check()
    assert line.problems()[CLIP] == "classes" and line.reg.aliases()[CLIP] == old


def test_an_inspection_running_is_waited_for(maker: Pc, tmp_path: Path) -> None:
    line = _pc(tmp_path / "line").follow(maker)
    line.check()
    _new_model(maker)
    with app(maker.paths.home) as c:
        c.post("/api/models/own-slot", json={"file_id": "TP3", "alias": CLIP})
    maker.publish(CLIP)
    calls: list[bool] = []

    def when_idle(fn: Any) -> bool:
        calls.append(len(calls) % 2 == 1)  # busy at every first try
        if calls[-1]:
            fn()
        return calls[-1]

    line.updates._when_idle = when_idle  # type: ignore[method-assign]
    line.check()
    assert calls == [False, True, False, True] and _asks(line, "TP3")[0] == OWN


def test_linking_lets_the_other_part_keep_its_model(maker: Pc) -> None:
    old = maker.reg.aliases()[CLIP]
    f = maker.paths.data_dir / "clip_v2.pt"
    f.write_text(json.dumps(detect(NO_HOLE)), "utf-8")
    new = maker.reg.add(f).sha256
    body: dict[str, Any] = {"recipe_id": "TP2", "model": "clip", "sha256": new}
    with app(maker.paths.home) as c:
        r = c.post("/api/models/assign", json=body).json()
        assert r["apart"] == ["TP3"] and not r["ok"]
        assert r["unseen"] == {}  # TP3 needs it: said as a warning
        r = c.post("/api/models/assign", json={**body, "keep_others": True}).json()
        assert r["apart"] == ["TP3"] and r["ok"] and maker.reg.aliases()[CLIP] == old  # looked at only
        assert "HOLE" not in [x["name"] for x in r["comparison"] if x["used"]]
        assert r["unseen"] == {"HOLE": ["TP2"]}  # an extra clip there today: told, not refused
        r = c.post("/api/models/assign", json={**body, "keep_others": True, "dry_run": False}).json()
        assert r["applied"]
        assert _asks(maker, "TP3")[0] == OWN and maker.reg.aliases() | {HANIRE: ""} == {
            CLIP: new, OWN: old, HANIRE: "",
        }  # fmt: skip
        r = c.post("/api/models/own-slot", json={"file_id": "TP2", "alias": CLIP})
        assert r.status_code == 409  # nobody else is on the slot now
        assert c.post("/api/part-files/TP3/undo").status_code == 422  # nothing a person changed


def test_from_the_part_that_needs_the_class(maker: Pc) -> None:
    """Linking for TP3 itself: its own missing class stays a warning."""
    f = maker.paths.data_dir / "clip_v2.pt"
    f.write_text(json.dumps(detect(NO_HOLE)), "utf-8")
    body = {"recipe_id": "TP3", "model": "clip", "sha256": maker.reg.add(f).sha256, "keep_others": True}
    with app(maker.paths.home) as c:
        r = c.post("/api/models/assign", json=body).json()
        assert r["apart"] == [] and not r["ok"]


def test_programs_that_read_ids_do_not_take_the_list() -> None:
    """They would read a wrong clip colour: they refuse a list with schema 2; 1 is still read here."""
    base = {"number": 1, "created_at": "x", "publisher": "p", "models": {}}
    assert json.loads(Release.model_validate(base).model_dump_json(by_alias=True))["schema"] == 2
    key = rel.new_key()
    pub = [rel.public_key(key)]
    assert rel.verify(rel.sign(Release.model_validate({**base, "schema": 1}), key), pub).number == 1
    new = Release.model_validate(base)
    new.schema_ = 3  # type: ignore[assignment]
    with pytest.raises(UpdateError, match="cannot read"):
        rel.verify(rel.sign(new, key), pub)


# -- a part file that comes back, and other odd cases ------------------------------------------------------
@pytest.fixture
def split(maker: Pc, tmp_path: Path) -> tuple[Pc, str, str]:
    """A line PC after the update without HOLE, with a value somebody changed before it."""
    line = _pc(tmp_path / "line").follow(maker)
    line.check()
    pf = line.updates.inspector.library.files()["TP3"]
    pe.set_values(pf, None, {("mm_per_px",): 0.21}, line.updates.inspector.library.reasons, line.paths)
    old, new = _new_model(maker)
    with app(maker.paths.home) as c:
        c.post("/api/models/own-slot", json={"file_id": "TP3", "alias": CLIP})
    maker.publish(CLIP, OWN)
    line.check()
    assert _asks(line, "TP3")[0] == OWN
    return line, old, new


def test_an_older_part_file_finds_its_own_slot_again(maker: Pc, split: tuple[Pc, str, str]) -> None:
    """E.g. an earlier version from the server: it names the shared slot, which has the released model."""
    line, old, new = split
    _parts_back(line)  # as it was before the split
    assert _asks(line, "TP3")[0] == CLIP
    line.check()
    assert _asks(line, "TP3")[0] == OWN and line.reg.aliases()[OWN] == old and not line.problems()
    v3 = maker.link(CLIP, detect({**NO_HOLE, 2: "CLIPRED"}), "v3")
    _parts_back(line)
    maker.publish(CLIP)
    line.check()  # and it never holds back the next model of the others
    assert line.reg.aliases()[CLIP] == v3 != new and _asks(line, "TP3")[0] == OWN and not line.problems()


def _parts_back(pc: Pc) -> None:
    f = pc.part_file.with_name("TP3.yaml")
    body = yaml.safe_load(f.read_text("utf-8"))
    body["models"]["clip"]["alias"] = CLIP
    f.write_text(yaml.safe_dump(body, allow_unicode=True), "utf-8")


def test_undo_does_not_bring_the_shared_slot_back(split: tuple[Pc, str, str]) -> None:
    line, _, _ = split
    with app(line.paths.home) as c:
        assert c.post("/api/part-files/TP3/undo").status_code == 200  # the value, not the slot
    assert _asks(line, "TP3")[0] == OWN
    assert yaml.safe_load(line.part_file.with_name("TP3.yaml").read_text("utf-8"))["mm_per_px"] != 0.21


def test_a_class_that_is_only_left_out_is_not_needed(maker: Pc, tmp_path: Path) -> None:
    """HOLE was taken out of TP3 in クリップ構成 while the old model still found it: the new one fits both."""
    f = maker.part_file.with_name("TP3.yaml")
    body = yaml.safe_load(f.read_text("utf-8"))
    body["spec"]["clip_ids"] = ["CLIPWHITE", "CLIPBROWN", "CLIPWHITE"]
    body["pipeline"][1]["drop_classes"] = ["HOLE"]
    f.write_text(yaml.safe_dump(body, allow_unicode=True), "utf-8")
    line = Pc(tmp_path / "line")
    _parts(line)
    line.part_file.with_name("TP3.yaml").write_bytes(f.read_bytes())
    line.follow(maker).check()
    pt = maker.paths.data_dir / "clip_v2.pt"
    pt.write_text(json.dumps(detect(NO_HOLE)), "utf-8")
    new = maker.reg.add(pt).sha256
    with app(maker.paths.home) as c:
        body = {"recipe_id": "TP3", "model": "clip", "sha256": new, "dry_run": False, "keep_others": True}
        r = c.post("/api/models/assign", json=body).json()
        assert r["applied"] and r["ok"] and r["apart"] == [] and r["unseen"] == {"HOLE": ["TP2"]}
    maker.publish(CLIP)
    line.check()
    assert not line.problems() and OWN not in line.reg.aliases() and line.reg.aliases()[CLIP] == new


def test_the_own_slot_gets_a_model_that_was_never_released(maker: Pc, tmp_path: Path) -> None:
    """The publishing PC tried a second model with HOLE and never published it: it is the one TP3 keeps."""
    line = _pc(tmp_path / "line").follow(maker)
    line.check()
    first = line.reg.aliases()[CLIP]
    second = maker.link(CLIP, detect(BEFORE), "v1b")
    _new_model(maker)
    with app(maker.paths.home) as c:
        c.post("/api/models/own-slot", json={"file_id": "TP3", "alias": CLIP})
    maker.publish(CLIP, OWN)
    assert maker.updates.release().models[OWN].earlier == [first]  # type: ignore[union-attr]
    line.check()
    line.check()
    assert line.reg.aliases()[OWN] == second and line.states()[OWN] == "same"


def test_a_model_the_line_went_back_from_stays_away(maker: Pc, tmp_path: Path) -> None:
    line = _pc(tmp_path / "line").follow(maker)
    line.check()
    first = line.reg.aliases()[CLIP]
    maker.link(CLIP, detect(BEFORE), "v1b")
    maker.publish(CLIP)
    line.check()
    line.updates.go_back([CLIP])
    _, new = _new_model(maker)
    with app(maker.paths.home) as c:
        c.post("/api/models/own-slot", json={"file_id": "TP3", "alias": CLIP})
    maker.publish(CLIP, OWN)
    line.check()
    line.check()
    assert line.reg.aliases()[CLIP] == new and line.reg.aliases()[OWN] == first
    assert line.states()[OWN] == "kept"


def test_a_new_pc_with_part_files_from_before(maker: Pc, tmp_path: Path) -> None:
    old, new = _new_model(maker)
    with app(maker.paths.home) as c:
        c.post("/api/models/own-slot", json={"file_id": "TP3", "alias": CLIP})
    maker.publish(CLIP, OWN)
    line = _pc(tmp_path / "line").follow(maker)
    line.check()
    assert not line.problems()
    assert (line.reg.aliases()[CLIP], line.reg.aliases()[OWN]) == (new, old) and _asks(line, "TP3")[0] == OWN


@pytest.mark.parametrize("odd", ["variant", "name"])
def test_one_odd_part_stops_nothing_else(maker: Pc, tmp_path: Path, odd: str) -> None:
    line = _pc(tmp_path / "line")
    f = line.part_file.with_name("TP3.yaml")
    if odd == "variant":  # one variant is not valid
        body = {**yaml.safe_load(f.read_text("utf-8")), "variants": {"A": {}, "B": {"mm_per_px": "x"}}}
        f.write_text(yaml.safe_dump(body, allow_unicode=True), "utf-8")
    else:  # no model slot can have this name
        f.rename(f.with_name("品番 3.yaml"))
    line.follow(maker).check()
    old, _ = _new_model(maker)
    maker.updates.inspector.library.files()["TP3"].path.unlink()  # not on the publishing PC
    maker.publish(CLIP)
    line.check()
    assert line.updates.job["state"] == "done" and line.updates.problem is None
    assert line.problems()[CLIP] == "classes" and line.reg.aliases()[CLIP] == old
    with app(line.paths.home) as c:
        assert c.get("/api/model-updates/publishable").status_code == 200


def test_a_package_moves_the_slot_under_another_part(maker: Pc, tmp_path: Path) -> None:
    line = _pc(tmp_path / "line")
    line.link(CLIP, detect(BEFORE), "v1")
    line.link(HANIRE, CLASSIFY, "v1")
    old = line.reg.aliases()[CLIP]
    _, new = _new_model(maker)
    z = tmp_path / "p.zip"
    write_package(plan_export(maker.paths, None, ["TP2"], repo=False), z)
    apply_import(line.paths, None, open_package(z, tmp_path / "unpacked"), ImportChoice(overwrite=True))
    assert line.reg.aliases()[CLIP] == new and _asks(line, "TP2")[0] == CLIP
    assert _asks(line, "TP3")[0] == OWN and line.reg.aliases()[OWN] == old
