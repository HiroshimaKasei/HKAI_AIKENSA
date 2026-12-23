"""Class names of a model set by hand, and a class taken out of a part: a model whose classes differ can be
used without training it again (inference/registry.with_classes, clip_chain.op_drop_class)."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest

from aikensa.core.files import replace_file
from aikensa.domain.recipe import load_part_file
from aikensa.engine import clip_chain as cc
from aikensa.inference import checkpoint
from aikensa.inference.registry import ModelRegistry
from aikensa.transfer.package import plan_export
from tests.test_class_names import CLASSIFY, CLIP, HANIRE, _ckpt, detect, part
from tests.test_clip_chain import PARTS
from tests.test_model_updates import Pc, _fake_checkpoints, maker, share  # noqa: F401  (fixtures)
from tests.test_part_updates import app

REAL_INFO = ModelRegistry.info  # (most tests here read JSON files as checkpoints)
OLD = {0: "CLIPBROWN", 1: "CLIPWHITE", 2: "HOLE"}
OTHER = {0: "White clip", 1: "CLIPBROWN", 2: "HOLE", 3: "SHADOW"}  # another spelling, and one class too many


@pytest.fixture
def pc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Pc:
    def copy(path: Path, sha: str, names: dict[int, str | None], dest: Path) -> None:
        d = json.loads(path.read_text("utf-8"))
        first = d.get("trained_names") or d["names"]
        d |= {"trained_names": first, "names": {str(i): n for i, n in names.items() if n is not None}}
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps({**d, "names_from": d.get("names_from") or sha}), "utf-8")

    monkeypatch.setattr(checkpoint, "class_copy", copy)
    p = Pc(tmp_path / "pc", part=part(by_name=True))
    p.link(CLIP, detect(OLD), "v1")
    p.link(HANIRE, CLASSIFY, "v1")
    return p


def test_a_model_with_other_class_names_is_linked_without_training(pc: Pc) -> None:
    sha = pc.reg.add(_ckpt(pc, detect(OTHER), "v2")).sha256
    body: dict[str, Any] = {"recipe_id": "TP2", "model": "clip", "sha256": sha}
    with app(pc.paths.home) as c:
        r = c.post("/api/models/assign", json=body).json()
        assert not r["ok"] and "CLIPWHITE" in r["asked"]
        assert r["model_classes"][3] == {"id": 3, "trained": "SHADOW", "name": "SHADOW"}
        body["classes"] = {"0": "CLIPWHITE", "3": None}
        r = c.post("/api/models/assign", json=body).json()  # looked at only: nothing is made
        assert r["ok"] and r["model_classes"][3]["name"] is None and len(pc.reg.entries()) == 3
        assert {x["name"]: x["status"] for x in r["comparison"]} == {
            "CLIPBROWN": "moved", "CLIPWHITE": "moved", "HOLE": "same",
        }  # fmt: skip
        r = c.post("/api/models/assign", json={**body, "dry_run": False}).json()
        assert r["applied"] and r["new_sha256"] != sha
    now = pc.reg.resolve_alias(CLIP)
    assert now.sha256 == r["new_sha256"] and sha in str(now.source)
    assert now.file.endswith("_classes.pt")
    assert pc.reg.info(now.sha256)["names"] == {0: "CLIPWHITE", 1: "CLIPBROWN", 2: "HOLE"}
    assert pc.reg.class_names(now.sha256)[3] == ("SHADOW", None)
    assert pc.reg.info(sha)["names"] == OTHER  # the model itself is as it was


def test_the_linked_model_can_be_changed_and_changed_back(pc: Pc) -> None:
    first = pc.reg.aliases()[CLIP]
    body: dict[str, Any] = {"recipe_id": "TP2", "model": "clip", "dry_run": False, "force": True}
    with app(pc.paths.home) as c:
        off = {**body, "sha256": first, "classes": {"2": None}}
        copy = c.post("/api/models/assign", json=off).json()["new_sha256"]
        assert copy != first and pc.reg.info(copy)["names"] == {0: "CLIPBROWN", 1: "CLIPWHITE"}
        on = {**body, "sha256": copy, "classes": {"2": "HOLE"}}
        assert c.post("/api/models/assign", json=on).json()["new_sha256"] == first  # no copy of a copy
        assert c.post("/api/models/assign", json=off).json()["new_sha256"] == copy  # made once
    assert pc.reg.alias_detail(CLIP)["history"][0]["sha256"] == first or pc.reg.aliases()[CLIP] == copy


@pytest.mark.parametrize(
    ("classes", "why"),
    [
        ({"0": "HOLE"}, "two classes"),
        ({"9": "HOLE"}, "no class id 9"),
        ({"0": " "}, "cannot be a class name"),
        ({"0": "unused:X"}, "cannot be a class name"),
        ({"0": None, "1": None, "2": None, "3": None}, "at least one"),
    ],
)
def test_names_that_cannot_be(pc: Pc, classes: dict[str, str | None], why: str) -> None:
    sha = pc.reg.add(_ckpt(pc, detect(OTHER), "v2")).sha256
    with app(pc.paths.home) as c:
        body = {"recipe_id": "TP2", "model": "clip", "sha256": sha, "classes": classes, "dry_run": False}
        r = c.post("/api/models/assign", json=body)
        assert r.status_code == 422 and why in r.json()["detail"]


def test_only_a_detector_can_leave_a_class_out(pc: Pc) -> None:
    sha = pc.reg.aliases()[HANIRE]
    with pytest.raises(ValueError, match="only a detector"):
        pc.reg.check_names(sha, {1: None})
    assert pc.reg.check_names(sha, {1: "NG"}) == {0: "OK", 1: "NG"}


def test_a_copy_has_the_same_weights_and_can_be_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ModelRegistry, "info", REAL_INFO)
    torch = pytest.importorskip("torch")
    tasks = pytest.importorskip("ultralytics.nn.tasks")
    m = tasks.DetectionModel("yolov8n.yaml", nc=3, verbose=False)
    m.names = {0: "A", 1: "B", 2: "C"}
    f = tmp_path / "m.pt"
    torch.save({"model": m, "ema": None, "date": "2026-12-22T10:00:00", "train_args": {"imgsz": 640}}, f)
    reg = ModelRegistry(tmp_path / "models")
    sha = reg.add(f).sha256
    new = reg.with_classes(sha, {0: "WHITE", 2: None})
    info = reg.info(new.sha256)
    assert info["names"] == {0: "WHITE", 1: "B"} and info["names_from"] == sha and info["task"] == "detect"
    assert info["trained_at"] == "2026-12-22T10:00:00"
    assert reg.class_names(new.sha256) == {0: ("A", "WHITE"), 1: ("B", "B"), 2: ("C", None)}
    again = checkpoint.read_checkpoint(reg.path(new.sha256)).model
    weights, copied = m.state_dict(), again.state_dict()
    assert weights.keys() == copied.keys() and all(torch.equal(weights[k], copied[k]) for k in weights)
    assert reg.with_classes(new.sha256, {0: "A", 2: "C"}).sha256 == sha
    from aikensa.inference.ultralytics_backend import _switched_off

    assert _switched_off(again.names) == ["unused:C"] and _switched_off({0: "A"}) == []


# -- a class the model does not have, taken out of the part ------------------------------------------------
BEFORE = {0: "WHITECLIP", 1: "BROWNCLIP", 2: "YELLOWCLIP", 3: "ORANGECLIP", 4: "HOLE"}
MODEL = {0: "BROWNCLIP", 1: "ORANGECLIP", 2: "WHITECLIP", 3: "YELLOWCLIP"}  # 2026-12-22: no HOLE any more


def _clipsounyuuki(tmp_path: Path) -> Any:
    src = next(PARTS.rglob("828XXW0X0P_CLIPSOUNYUUKI.yaml"))
    raw = src.read_text("utf-8").replace("{ id: colors,", "{ id: colors, by: name,")
    for ids in ("[0, 0, 0, 0, 4, 4, 4, 0, 0, 0]", "[1, 1, 1, 4, 4, 4, 1, 1, 1, 1]", "[0, 0, 0, 0, 4, 4, 0]",
                "[1, 4, 4, 1, 1, 1, 1]"):  # fmt: skip
        names = [{0: "WHITECLIP", 1: "BROWNCLIP", 4: "HOLE"}[i] for i in json.loads(ids)]
        raw = raw.replace(ids, f"[{', '.join(names)}]")
    f = tmp_path / src.name
    f.write_text(raw, "utf-8")
    return load_part_file(f)


def test_a_class_is_taken_out_with_its_clips(tmp_path: Path) -> None:
    pf = _clipsounyuuki(tmp_path)
    before = cc.describe(pf.resolve("090P"), MODEL)
    assert before is not None and before.clips == 10
    assert cc.stale_classes(pf.resolve("090P"), before, MODEL) == ["HOLE"]
    d = cc.apply_ops(cc.start_draft(pf, "090P", False, MODEL), [{"op": "drop_class", "type": "HOLE"}])
    new = cc.verify(d, None)
    after = cc.describe(new.resolve("090P"), MODEL)
    assert after is not None and after.clips == 7
    assert cc._clip_types(after) == ["WHITECLIP"] * 7
    assert not cc.stale_classes(d.pf.resolve("090P"), after, MODEL)
    was = cc._list_values(pf.resolve("090P"), before)["spec"]
    now = cc._list_values(d.pf.resolve("090P"), after)["spec"]
    k = before.columns.index("C4-C5")
    assert now[after.columns.index("C4-C5")] == pytest.approx(sum(was[k : k + 4]))  # C4 -> C8 in one
    assert d.flagged == {"C4-C5"}  # only the joined pitch has to be checked
    for v in pf.variants:  # each variant is changed for itself
        assert v == "090P" or new.resolve(v) == pf.resolve(v)
    d = cc.start_draft(pf, "090P", False, MODEL)
    d.flagged = {"C1-C2", "C6-C7", "C9-C10"}  # flagged by an earlier edit: C9-C10 is C6-C7 afterwards
    assert cc.apply_ops(d, [{"op": "drop_class", "type": "HOLE"}]).flagged == {"C1-C2", "C4-C5", "C6-C7"}


def test_the_detector_still_finds_the_class(tmp_path: Path) -> None:
    """Every detection is a clip of this part: HOLE has to be left out, or the clip count would be wrong."""
    pf = _clipsounyuuki(tmp_path)
    d = cc.apply_ops(cc.start_draft(pf, "090P", False, BEFORE), [{"op": "drop_class", "type": "HOLE"}])
    new = cc.verify(d, None)
    clips = next(s for s in new.resolve("090P").pipeline if s.id == "clips")
    assert clips.params["drop_classes"] == ["HOLE"]
    assert all(v == "090P" or new.resolve(v) == pf.resolve(v) for v in pf.variants)


def test_a_class_the_part_does_not_use(tmp_path: Path) -> None:
    pf = _clipsounyuuki(tmp_path)
    with pytest.raises(cc.ChainError, match="does not use 'PINK'"):
        cc.apply_ops(cc.start_draft(pf, "090P", False, MODEL), [{"op": "drop_class", "type": "PINK"}])
    with pytest.raises(cc.ChainError, match=r"last clip|no columns"):
        ops = [{"op": "drop_class", "type": "HOLE"}, {"op": "drop_class", "type": "WHITECLIP"}]
        cc.apply_ops(cc.start_draft(pf, "090P", False, MODEL), ops)


def _library(name: str) -> Any:
    return load_part_file(next(PARTS.rglob(f"{name}.yaml")))


@pytest.mark.parametrize("op", [{"op": "drop_class", "type": "HOLE"}, {"op": "set_class"}])
def test_the_rule_that_needs_the_class_goes_with_it(op: dict[str, Any]) -> None:
    """6582X7UX0A is NG while no HOLE is found: without the class in the model, that would be every part."""
    pf = _library("6582X7UX0A")
    names = {0: "CLIPORANGE", 1: "CLIPWHITE"}
    v = next(iter(pf.variants))
    d = cc.apply_ops(cc.start_draft(pf, v, False, names), [op])
    rec = cc.verify(d, None).resolve(v)
    steps = {s.id: s for s in rec.pipeline}
    assert not steps["holes"].enabled and steps["holes"].params["keep_classes"] == []
    assert d.switched_off == {"holes": ["AIR_HOLE_DIRECTION_NG"]}  # shown before saving
    assert not steps["clips"].params.get("drop_classes")
    ch = cc.describe(rec, names)
    assert ch is not None and ch.clips == cc.describe(pf.resolve(v), names).clips  # type: ignore[union-attr]
    assert cc.stale_classes(rec, ch, names) == []


def test_a_class_left_out_on_purpose_stays_out_while_it_is_found() -> None:
    pf = _library("6582X7UX0A")
    v = next(iter(pf.variants))
    names = {0: "CLIPORANGE", 1: "CLIPWHITE", 2: "HOLE"}
    d = cc.apply_ops(cc.start_draft(pf, v, False, names), [{"op": "drop_class", "type": "HOLE"}])
    steps = {s.id: s for s in cc.verify(d, None).resolve(v).pipeline}
    assert steps["clips"].params["drop_classes"] == ["HOLE"] and not steps["holes"].enabled


def test_a_wrong_clip_stays_wrong_while_it_is_found() -> None:
    """808387YA0A: anything but its class is a wrong clip: HOLE would be NG on every part."""
    pf = _library("808387YA0A")
    v = next(iter(pf.variants))
    d = cc.start_draft(pf, v, False, {1: "CLIPWHITE", 2: "HOLE"})
    ops = [{"op": "set_type", "clip": 2, "type": "HOLE"}, {"op": "drop_class", "type": "HOLE"}]
    with pytest.raises(cc.ChainError, match="switch the class off in the model"):
        cc.apply_ops(d, ops)


def test_guessed_values_keep_their_mark(tmp_path: Path) -> None:
    d = cc.start_draft(_clipsounyuuki(tmp_path), "090P", False, MODEL)
    d.flagged = {"height@C5", "height@C8", "TOTAL"}
    now = cc.apply_ops(d, [{"op": "drop_class", "type": "HOLE"}])
    ch = now.chain
    assert ch is not None and "C4-C5" in now.flagged and not now.flagged & {"height@C8"}


def test_a_package_with_a_class_switched_off_needs_this_program(pc: Pc) -> None:
    """An older program would find the class again: it refuses the package instead."""
    assert plan_export(pc.paths, None, ["TP2"], repo=False).manifest.schema_ == 1
    new = pc.reg.with_classes(pc.reg.aliases()[CLIP], {2: None}).sha256
    pc.reg.set_alias(CLIP, new)
    assert plan_export(pc.paths, None, ["TP2"], repo=False).manifest.schema_ == 2


def test_a_marking_is_not_a_clip_class() -> None:
    pf = _library("828387YA1A")
    d = cc.start_draft(pf, "RH", False, {0: "CLIPBLACK"})
    with pytest.raises(cc.ChainError, match="remove the marking"):
        cc.apply_ops(d, [{"op": "drop_class", "type": "MARKINGPINK"}])


def test_a_class_switched_off_never_reaches_the_merging(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from aikensa.inference.ultralytics_backend import UltralyticsBackend

    asked: list[Any] = []

    def yolo(names: dict[int, str]) -> Any:
        return SimpleNamespace(names=names, predict=lambda _im, **kw: asked.append(kw.get("classes")) or [])

    b = UltralyticsBackend.__new__(UltralyticsBackend)
    b.device, b.half = "cpu", False
    for names in ({0: "A", 1: "unused:B", 2: "C"}, {0: "A", 1: "B"}):
        monkeypatch.setattr(b, "_yolo", lambda _m, n=names: yolo(n))
        b._predict(None, None, conf=0.5, max_det=None)  # type: ignore[arg-type]
    assert asked == [[0, 2], None]


def test_replacing_a_file_waits_for_its_reader(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_text("new")
    b.write_text("old")
    f = b.open("rb")
    threading.Timer(0.15, f.close).start()
    replace_file(a, b)
    assert b.read_text() == "new" and not a.exists()
