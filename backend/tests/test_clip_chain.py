"""クリップ構成: checks at chosen clip positions, compound checks, and part-file edits of the clip chain
(docs/WORKFLOW_DESIGN.md §3.2, §5.4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from aikensa.core.paths import AppPaths
from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import Recipe, load_part_file
from aikensa.engine import clip_chain as cc
from aikensa.engine.part_edit import undo_last
from aikensa.engine.runner import RecipeError, compile_recipe
from aikensa.inference.backend import ClassProbs, FakeBackend, PoseInstance
from aikensa.inference.registry import ModelRegistry

from .test_recipe_engine import BASE, det, run_recipe

REPO_ROOT = Path(__file__).resolve().parents[2]
PARTS = REPO_ROOT / "backend" / "tests" / "fixtures" / "library"
J42U_NAMES = {0: "CLIPBROWN", 1: "CLIPWHITE", 2: "HOLE"}


# ------------------------------------------------------------------------------------------------
# Engine: positions, compound checks, wrong clip count
# ------------------------------------------------------------------------------------------------
def _image(n: int) -> np.ndarray:
    img = np.zeros((50, 20 * (n + 1), 3), np.uint8)
    for k in range(n):  # clip k+1 has brightness (k+1)*10 at its centre: the fake classifier reads it back
        x = 20 * (k + 1)
        img[:, x - 4 : x + 4] = (k + 1) * 10
    return img


def _classifier(ng: set[int]) -> Any:
    def f(images: list[np.ndarray], **_: Any) -> list[ClassProbs]:
        out = []
        for im in images:
            clip = round(int(im[im.shape[0] // 2, im.shape[1] // 2, 0]) / 10)
            out.append(ClassProbs(["ok", "half"], [0.1, 0.9] if clip in ng else [0.9, 0.1]))
        return out

    return f


def _recipe(steps: list[dict[str, Any]], verdict: list[dict[str, Any]], clip_ids: int = 5) -> Recipe:
    return Recipe.model_validate(
        {
            **BASE,
            "image": {"rect": [0, 0, 120, 50]},
            "models": {**BASE["models"], "cls2": {"file": "c2.pt", "task": "classify"}},
            "spec": {**BASE["spec"], "clip_ids": [0] * clip_ids},
            "pipeline": [
                {"id": "c", "step": "detect_yolo", "model": "clip"},
                {"id": "seq", "step": "class_sequence_check", "source": "c", "expect": "clip_ids"},
                *steps,
            ],
            "verdict": verdict,
        }
    )


H1 = {"id": "h1", "step": "crop_classify", "source": "c", "model": "cls", "crop": {"size": 8},
      "classes": {"ok": "OK", "half": "NG"}}  # fmt: skip


def test_positions_and_compound_checks() -> None:
    clips = [det(20 * (k + 1), 25, 0, "c", w=8, h=8) for k in range(5)]
    flip = {"id": "flip", "step": "crop_classify", "source": "h1.ok", "select": {"positions": [1, -1]},
            "model": "cls2", "crop": {"size": 8}, "classes": {"ok": "OK", "half": "NG"}}  # fmt: skip
    r = _recipe([{**H1, "select": {"positions": [2, 3, 5]}}, flip],
                [{"when": "ng(h1)", "reason": "HANIRE"}, {"when": "ng(flip)", "reason": "FLIP"}])  # fmt: skip

    def outputs(h1_ng: set[int], flip_ng: set[int]) -> Any:
        fake = FakeBackend(
            detections={"clip": clips}, classes={"cls": _classifier(h1_ng), "cls2": _classifier(flip_ng)}
        )
        return run_recipe(r, fake, _image(5))

    res = outputs(set(), set())
    h1 = next(t for t in res.trace if t.id == "h1").output
    fl = next(t for t in res.trace if t.id == "flip").output
    assert [i["index"] for i in h1["items"]] == [1, 2, 4]  # clips 2, 3, 5 only
    assert [i["index"] for i in fl["items"]] == [4]  # of the clips h1 found OK, only clip 1 / the last
    assert res.status == "OK" and h1["root"] == "c" and fl["root"] == "c"
    res = outputs({5}, {5})
    assert res.reason == "HANIRE"
    fl = next(t for t in res.trace if t.id == "flip").output
    assert fl["items"] == []  # clip 5 was NG for h1: the compound check does not look at it
    assert outputs(set(), {5}).reason == "FLIP"
    assert outputs(set(), {1}).status == "OK"  # clip 1 is not checked by h1, so flip never sees it


def test_position_checks_skip_a_wrong_clip_count() -> None:
    clips = [det(20 * (k + 1), 25, 0, "c", w=8, h=8) for k in range(4)]  # 4 clips, 5 expected
    r = _recipe([{**H1, "select": {"positions": [1, 2]}}], [{"when": "ng(h1)", "reason": "HANIRE"}])
    res = run_recipe(r, FakeBackend(detections={"clip": clips}, classes={"cls": _classifier({1})}), _image(5))
    h1 = next(t for t in res.trace if t.id == "h1").output
    assert h1["skipped"] == "count" and h1["items"] == []
    r = _recipe([H1], [{"when": "ng(h1)", "reason": "HANIRE"}])  # every clip: still checked (legacy)
    res = run_recipe(r, FakeBackend(detections={"clip": clips}, classes={"cls": _classifier({1})}), _image(5))
    assert res.reason == "HANIRE"


def test_compound_check_validation() -> None:
    early = {
        "id": "flip",
        "step": "crop_classify",
        "source": "h1.ok",
        "model": "cls2",
        "classes": {"ok": "OK"},
    }
    with pytest.raises(RecipeError, match=r"source 'h1\.ok' must name an earlier crop_classify step"):
        compile_recipe(_recipe([early, H1], []))
    cascade = {**H1, "min_confidence": 0.8, "below_confidence": "h2"}
    h2 = {
        "id": "h2",
        "step": "crop_classify",
        "source": "h1.uncertain",
        "model": "cls2",
        "classes": {"ok": "OK"},
    }
    with pytest.raises(RecipeError, match="must come after 'h2'"):
        compile_recipe(_recipe([cascade, early, h2], []))
    compile_recipe(_recipe([cascade, h2, early], []))
    with pytest.raises(ValueError, match="0 is not a position"):
        compile_recipe(_recipe([{**H1, "select": {"positions": [0]}}], []))


# ------------------------------------------------------------------------------------------------
# Part-file edits
# ------------------------------------------------------------------------------------------------
@pytest.fixture
def env(tmp_path: Path) -> tuple[Path, AppPaths, Any]:
    return (
        tmp_path,
        AppPaths(home=tmp_path, data_dir=tmp_path / "data"),
        load_reasons(REPO_ROOT / "config" / "reasons.yaml"),
    )


def _copy(src: Path, dst: Path) -> Path:
    dst.write_bytes(src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))  # a Windows checkout
    return dst


def _edit(path: Path, variant: str | None, ops: list[dict[str, Any]], reasons: Any, paths: AppPaths,
          names: dict[int, str] | None = J42U_NAMES, only: bool = False) -> cc.Draft:  # fmt: skip
    d = cc.start_draft(load_part_file(path), variant, only, names)
    cc.apply_ops(d, ops)
    cc.save(d, reasons, paths)
    return d


def test_add_and_remove_a_clip(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_J42U" / "808387YA0A.yaml", tmp / "808387YA0A.yaml")
    before = f.read_bytes()
    rr_before = load_part_file(f).resolve("RR")
    ch = cc.describe(load_part_file(f).resolve("FR"), J42U_NAMES)
    assert ch is not None and ch.clips == 8 and ch.columns[:3] == ["L-C1", "C1-C2", "C2-C3"]
    assert [r.id for r in ch.checks] == ["hanire"] and ch.checks[0].all_clips

    d = _edit(f, "FR", [{"op": "add_clip", "after": 3}], reasons, paths)
    assert d.scope == ["FR"] and d.flagged == {"C3-C4", "C4-C5"}
    pf = load_part_file(f)
    fr = pf.resolve("FR")
    assert fr.spec["pitch"] == [
        15,
        114.5,
        143.5,
        71,
        71,
        146,
        146,
        147.5,
        144.5,
        15,
        1014,
    ]  # 142 split, TOTAL kept
    assert fr.spec["tolerance"] == [3.0, *[1.7] * 8, 3.0, 10.0]
    assert fr.spec["tolerance_display"] == [3.0, *[1.5] * 8, 3.0, 10.0]
    assert fr.spec["clip_ids"] == [1] * 9
    assert pf.resolve("RR") == rr_before  # RR has its own lists: unchanged
    assert b"\r\n" in f.read_bytes() and b"\r\r" not in f.read_bytes()
    assert b"  pitch: [15, 114.5, 143.5, 71, 71, 146, 146, 147.5, 144.5, 15, 1014]\r\n" in f.read_bytes()

    _edit(f, "FR", [{"op": "remove_clip", "clip": 4}], reasons, paths)  # back: 71 + 71, the larger tolerance
    assert load_part_file(f).resolve("FR").spec["pitch"] == [
        15,
        114.5,
        143.5,
        142,
        146,
        146,
        147.5,
        144.5,
        15,
        1014,
    ]
    undo_last(load_part_file(f), reasons, paths)
    undo_last(load_part_file(f), reasons, paths)
    assert f.read_bytes() == before


def test_positions_follow_clip_edits_per_variant(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_J42U" / "808387YA0A.yaml", tmp / "808387YA0A.yaml")
    _edit(f, "FR", [{"op": "positions", "check": "hanire", "clips": [1, 8]}], reasons, paths)
    pf = load_part_file(f)
    assert pf.raw["variants"]["FR"]["steps"]["hanire"]["select"]["positions"] == [
        1,
        8,
    ]  # FR only: RR shares hanire
    assert (cc.describe(pf.resolve("RR")) or pytest.fail()).checks[0].clips == list(range(1, 9))
    _edit(f, "FR", [{"op": "add_clip", "after": 0}], reasons, paths)
    fr = cc.describe(load_part_file(f).resolve("FR"), J42U_NAMES)
    assert fr is not None and fr.clips == 9 and fr.checks[0].clips == [2, 9]  # the new clip 1 is not ticked
    _edit(f, "FR", [{"op": "positions", "check": "hanire", "clips": list(range(1, 10))}], reasons, paths)
    fr = cc.describe(load_part_file(f).resolve("FR"), J42U_NAMES)
    assert fr is not None and fr.checks[0].clips == list(range(1, 10))


def test_add_a_compound_check_and_remove_it(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_J42U" / "808387YA0A.yaml", tmp / "808387YA0A.yaml")
    before = f.read_bytes()
    op = {"op": "add_check", "id": "hanire2", "model": "hanire", "classes": {"OK": "OK", "NG": "NG"},
          "crop_size": 84, "reason": "CLIP_HALF_INSERTED", "after": {"check": "hanire", "outcome": "ok"},
          "clips": [1, 2], "min_confidence": 0.7, "below": "recheck"}  # fmt: skip
    d = _edit(f, "FR", [op], reasons, paths)
    assert d.touched == {"hanire2"}
    pf = load_part_file(f)
    for v in ("FR", "RR"):  # a new check is on every variant of the file
        ch = cc.describe(pf.resolve(v), J42U_NAMES)
        row = next(r for r in (ch.checks if ch else []) if r.id == "hanire2")
        assert (row.parent, row.after, row.clips) == ("hanire", "ok", [1, 2])
    whens = [(r.when, r.status) for r in pf.resolve("FR").verdict]
    i = whens.index(("ng(hanire)", "NG"))
    assert whens[i + 1 : i + 3] == [("ng(hanire2)", "NG"), ("recheck(hanire2)", "RECHECK")]
    with pytest.raises(cc.ChainError, match=r"run\(s\) after 'hanire'"):
        cc.apply_ops(cc.start_draft(load_part_file(f), "FR"), [{"op": "remove_check", "check": "hanire"}])
    _edit(f, "FR", [{"op": "remove_check", "check": "hanire2"}], reasons, paths)
    assert f.read_bytes() == before


def test_clip_type_and_left_out_segment(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_J42U" / "808387YA0A.yaml", tmp / "808387YA0A.yaml")
    _edit(f, "FR", [{"op": "set_type", "clip": 2, "type": "CLIPBROWN"}], reasons, paths)
    fr = load_part_file(f).resolve("FR")
    assert fr.spec["clip_ids"] == [1, 0, 1, 1, 1, 1, 1, 1]
    steps = {s.id: s.params for s in fr.pipeline}
    assert steps["clips"]["keep_classes"] == ["CLIPWHITE", "CLIPBROWN"]
    assert steps["wrong"]["drop_classes"] == ["CLIPWHITE", "CLIPBROWN"]  # brown is no longer a wrong clip
    with pytest.raises(cc.ChainError, match="no class 'BLUE'"):
        cc.apply_ops(cc.start_draft(load_part_file(f), "FR", names=J42U_NAMES),
                     [{"op": "set_type", "clip": 1, "type": "BLUE"}])  # fmt: skip

    d = _edit(f, "FR", [{"op": "exclude", "segment": 3, "on": True}], reasons, paths)
    fr = load_part_file(f).resolve("FR")
    assert next(s for s in fr.pipeline if s.id == "pitch").params["exclude_inner"] == [2]
    assert fr.spec["pitch"] == [15, 114.5, 143.5, 146, 146, 147.5, 144.5, 15, 872]  # TOTAL without the 142
    assert "TOTAL" in d.flagged
    _edit(f, "FR", [{"op": "exclude", "segment": 3, "on": False, "nominal": 142}], reasons, paths)
    fr = load_part_file(f).resolve("FR")
    assert fr.spec["pitch"] == [15, 114.5, 143.5, 142, 146, 146, 147.5, 144.5, 15, 1014]


def test_teach_and_a_trimmed_chain(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(PARTS / "MMC" / "M_5A45" / "828XXW0X0P.yaml", tmp / "828XXW0X0P.yaml")
    names = {0: "WHITECLIP", 1: "BROWNCLIP", 2: "YELLOWCLIP", 3: "ORANGECLIP", 4: "HOLE"}
    ch = cc.describe(load_part_file(f).resolve("090P"), names)
    assert ch is not None and ch.clips == 13 and ch.columns[0] == "C2-C3" and ch.columns[-1] == "katabu"
    assert ch.checks[0].id == "flip" and ch.checks[0].clips == [1]  # the yellow (katabu) clip
    _edit(f, "090P", [{"op": "teach", "nominal": {"C2-C3": 85.5, "katabu": 14.2}}], reasons, paths, names)
    pf = load_part_file(f)
    assert pf.resolve("090P").spec["pitch"][:2] == [85.5, 87] and pf.resolve("090P").spec["pitch"][-1] == 14.2
    assert pf.resolve("080P").spec["pitch"][0] == 28  # own list: unchanged
    with pytest.raises(cc.ChainError, match="'clip' must be a number from 1 to 13"):
        cc.apply_ops(cc.start_draft(pf, "090P"), [{"op": "remove_clip", "clip": 14}])


def test_clip_chain_api(tmp_path: Path) -> None:
    import json

    from .test_part_transfer import PART, app_client, make_home, png

    home = make_home(tmp_path, part=PART)
    f = home / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml"
    before = f.read_bytes()
    with app_client(home) as c:
        ch = c.get("/api/parts/TP1/RH/clip-chain").json()
        assert ch["available"] and ch["clips"] == 3 and sorted(ch["applies_to"]) == ["LH", "RH"]
        assert [x["key"] for x in ch["columns"]] == ["C1-C2", "C2-C3", "TOTAL"]
        assert [x["kind"] for x in ch["columns"]] == ["inner", "inner", "total"]
        edit = {"ops": [{"op": "add_clip", "after": 1}]}
        p = c.post("/api/parts/TP1/RH/clip-chain/preview", json=edit).json()
        assert p["chain"]["clips"] == 4 and p["flagged"] == ["C1-C2", "C2-C3"]
        assert [x["nominal"] for x in p["chain"]["columns"]] == [10, 10, 20, 40]
        assert any(x.startswith("+") for x in p["diff"]) and f.read_bytes() == before  # nothing saved

        fake = FakeBackend(detections={"clip": [det(20 + 20 * k, 30, 0, "c") for k in range(4)]})
        c.app.state.aikensa.runtime.inspector._backend = fake  # type: ignore[attr-defined]
        r = c.post(
            "/api/parts/TP1/RH/clip-chain/test",
            params={"source": "upload", "edit": json.dumps(edit)},
            content=png((0, 0, 0), (200, 60)),
        )
        assert r.status_code == 200, r.text
        t = r.json()
        assert t["detected"] == 4 and [x["clip"] for x in t["clips"]] == [1, 2, 3, 4]
        assert t["measured"] == {"C1-C2": 10.0, "C2-C3": 10.0, "C3-C4": 10.0, "TOTAL": 30.0}
        assert t["inspection"]["status"] == "NG" and t["inspection"]["image_jpeg_b64"]

        bad = c.post("/api/parts/TP1/RH/clip-chain/preview", json={"ops": [{"op": "remove_clip", "clip": 9}]})
        assert bad.status_code == 422 and "from 1 to 3" in bad.json()["detail"]
        s = c.put("/api/parts/TP1/RH/clip-chain", json=edit)
        assert s.status_code == 200, s.text
        assert s.json()["clips"] == 4 and c.get("/api/parts/TP1/LH/clip-chain").json()["clips"] == 4  # shared
        assert c.post("/api/parts/TP1/RH/nominal/undo").status_code == 200
        assert f.read_bytes() == before


def test_clip_heights_on_and_off(env: tuple[Path, AppPaths, Any]) -> None:
    """クリップの高さを測る: a keypoint step on the chain, one column per clip (every variant, before TOTAL,
    not in it), a pose model slot; settings change in place; off restores the file exactly."""
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_J42U" / "808387YA0A.yaml", tmp / "808387YA0A.yaml")
    before = f.read_bytes()
    d = _edit(f, "FR", [{"op": "height", "on": True, "nominal": 2.0, "tol": 0.8}], reasons, paths)
    assert d.scope == [None, "FR", "RR"] or set(d.scope) >= {"FR", "RR"}
    pf = load_part_file(f)
    assert pf.raw["models"]["clip_height"]["task"] == "pose"
    for v in ("FR", "RR"):
        rec = pf.resolve(v)
        ch = cc.describe(rec, J42U_NAMES)
        assert ch is not None and ch.height is not None and ch.total_of == "no_tables"
        assert ch.height.reference == "box_centre" and ch.height.pad == 84
        assert ch.columns[-9:] == [*(f"height@C{k}" for k in range(1, 9)), "TOTAL"]
        assert rec.spec["pitch"][-9:-1] == [2.0] * 8 and rec.spec["tolerance"][-9:-1] == [0.8] * 8
        assert compile_recipe(rec, reasons) is not None
    fr = pf.resolve("FR").spec["pitch"]
    assert fr[-1] == 1014  # TOTAL unchanged: the heights are not lengths

    _edit(f, "FR", [{"op": "height", "reference": "keypoint", "keypoint": 0, "ref_keypoint": 1, "pad": 40}],
          reasons, paths)  # fmt: skip
    h = cc.describe(load_part_file(f).resolve("RR"), J42U_NAMES).height  # type: ignore[union-attr]
    assert h is not None and (h.reference, h.pad, h.ref_keypoint) == ("keypoint", 40, 1)
    with pytest.raises(cc.ChainError, match="another keypoint"):
        _edit(f, "FR", [{"op": "height", "ref_keypoint": 0}], reasons, paths)
    with pytest.raises(cc.ChainError, match="pad"):
        _edit(f, "FR", [{"op": "height", "pad": -1}], reasons, paths)

    # add a clip: its height column comes with it (the neighbour's values)
    _edit(f, "FR", [{"op": "add_clip", "after": 8}], reasons, paths)
    ch = cc.describe(load_part_file(f).resolve("FR"), J42U_NAMES)
    assert ch is not None and ch.clips == 9 and "height@C9" in ch.columns
    _edit(f, "FR", [{"op": "remove_clip", "clip": 9}], reasons, paths)

    _edit(f, "FR", [{"op": "height", "on": False}], reasons, paths)
    assert f.read_bytes() == before


def test_height_model_needs_the_keypoints_the_part_reads() -> None:
    """Model check (新規 checklist, セットアップ): a pose model with fewer keypoints than the part uses."""
    from types import SimpleNamespace

    from aikensa.engine.model_check import keypoints_used, part_model_report

    from .test_recipe_engine import recipe

    models = {
        "clip": {"alias": "X/c@current", "task": "detect"},
        "hgt": {"alias": "X/h@current", "task": "pose"},
    }
    step = {"id": "height", "step": "clip_keypoint_offset", "source": "clips", "model": "hgt"}
    pipeline = [{"id": "clips", "step": "detect_yolo", "model": "clip"}, step]
    infos = {
        "X/c@current": {"task": "detect", "names": {0: "C"}},
        "X/h@current": {"task": "pose", "names": {0: "item"}, "kpt_shape": [1, 3]},
    }
    reg = SimpleNamespace(
        handle=lambda n, ref: SimpleNamespace(sha256=ref.alias, path=Path("x.pt")),
        info=lambda sha: infos[sha],
    )
    one = compile_recipe(recipe(pipeline, [], models=models), None)
    assert keypoints_used(one) == {"hgt": 0}
    reports, _ = part_model_report(reg, one)
    assert all(r.status == "ok" for r in reports)
    pipeline[1] = {**step, "reference": "keypoint", "ref_keypoint": 1}
    two = compile_recipe(recipe(pipeline, [], models=models), None)
    reports, _ = part_model_report(reg, two)
    bad = next(r for r in reports if r.name == "hgt")
    assert bad.status == "error" and "1 keypoint(s)" in (bad.problem or "")


def test_clip_heights_in_the_test_view(tmp_path: Path) -> None:
    """試す with clip heights: one crop per clip with its value and whether it is within tolerance."""
    import json

    from .test_part_transfer import PART, app_client, make_home, png

    home = make_home(tmp_path, part=PART)
    with app_client(home) as c:
        edit = {"ops": [{"op": "height", "on": True, "nominal": 2.0, "tol": 0.5}]}
        # the new slot has no model yet: 試す still runs, only the height step fails
        fake = FakeBackend(detections={"clip": [det(20 + 20 * k, 30, 0, "c") for k in range(3)]})
        c.app.state.aikensa.runtime.inspector._backend = fake  # type: ignore[attr-defined]
        q = {"source": "upload", "edit": json.dumps(edit)}
        r = c.post("/api/parts/TP1/RH/clip-chain/test", params=q, content=png((0, 0, 0), (200, 60)))
        assert r.status_code == 200, r.text
        assert r.json()["detected"] == 3 and r.json()["heights"] == []
        assert r.json()["inspection"]["reason"] == "STEP_ERROR"
        src = tmp_path / "h.pt"
        src.write_bytes(b"fake-height-model")
        ModelRegistry(home / "data" / "models").add(src, alias="TP1/clip_height@current", name="h.pt")
        p = c.post("/api/parts/TP1/RH/clip-chain/preview", json=edit).json()
        cols = p["chain"]["columns"]
        assert [x["key"] for x in cols] == ["C1-C2", "C2-C3", "height@C1", "height@C2", "height@C3", "TOTAL"]
        assert p["chain"]["height"]["model"]["task"] == "pose" and p["chain"]["total_of"] == "no_tables"

        def pose(image: np.ndarray, **_: Any) -> list[PoseInstance]:
            return [PoseInstance(det(5, 5, 0, "item"), np.array([[10.0, image.shape[0] / 2 + 4, 0.9]]))]

        fake = FakeBackend(detections={"clip": [det(20 + 20 * k, 30, 0, "c") for k in range(3)]},
                           poses={"clip_height": pose})  # fmt: skip
        c.app.state.aikensa.runtime.inspector._backend = fake  # type: ignore[attr-defined]
        r = c.post(
            "/api/parts/TP1/RH/clip-chain/test",
            params={"source": "upload", "edit": json.dumps(edit)},
            content=png((0, 0, 0), (200, 60)),
        )
        assert r.status_code == 200, r.text
        t = r.json()
        assert t["measured"]["height@C1"] == 2.0 and t["measured"]["TOTAL"] == 20.0
        hs = t["heights"]
        assert [h["clip"] for h in hs] == [1, 2, 3] and all(h["ok"] and h["image_jpeg_b64"] for h in hs)
        assert hs[0]["kp"] == [10.0, 34.0] and hs[0]["ref"] == [20.0, 30.0]


def test_left_out_segment_keeps_the_clip_count(env: tuple[Path, AppPaths, Any]) -> None:
    """9 clips or 10 with a segment left out give the same number of columns: the types decide."""
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_J42U" / "828387YA6A.yaml", tmp / "828387YA6A.yaml")
    ch = cc.describe(load_part_file(f).resolve("RH"))
    assert ch is not None and ch.clips == 9 and ch.exclude == [7]
    d = _edit(f, "RH", [{"op": "add_clip", "after": 1}], reasons, paths)
    ch = cc.describe(load_part_file(f).resolve("RH"))
    assert ch is not None and ch.clips == 10 and ch.exclude == [8] and d.flagged == {"C1-C2", "C2-C3"}
    assert ch.columns[:4] == ["L-C1", "C1-C2", "C2-C3", "C3-C4"] and ch.columns[-3:] == [
        "C8-C9",
        "katabu",
        "TOTAL",
    ]
    text = f.read_text("utf-8")
    assert (
        "pitch: [14, 66, 66, 133" in text and "tolerance: [3.0, 1.7, 1.7" in text
    )  # each list keeps its style


def test_skip_a_segment_on_and_off_again(env: tuple[Path, AppPaths, Any]) -> None:
    """測定しない on, off, on another, off: no empty `exclude_inner: []` left behind, values come back."""
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_JC2D" / "808387UA1A.yaml", tmp / "808387UA1A.yaml")
    original = load_part_file(f)
    d = cc.start_draft(original, None)
    cc.apply_ops(
        d, [{"op": "exclude", "segment": 2, "on": True}, {"op": "exclude", "segment": 2, "on": False}]
    )
    assert "exclude_inner" not in d.text and d.flagged == set() and d.diff() == []
    cc.apply_ops(d, [{"op": "exclude", "segment": 3, "on": True}])
    assert d.pf.resolve(None).spec["pitch"] == [15, 123, 122, 81, 122, 123, 15, 601]  # 81 out, TOTAL - 81
    cc.apply_ops(d, [{"op": "exclude", "segment": 3, "on": False}])
    assert d.diff() == [] and d.flagged == set()  # the 81 and the TOTAL are the file's again
    cc.save(d, reasons, paths)
    assert f.read_bytes() == _copy(original.path, tmp / "again.yaml").read_bytes()


def test_switch_a_check_on_and_off(env: tuple[Path, AppPaths, Any]) -> None:
    tmp = env[0]
    f = _copy(PARTS / "NISSAN" / "M_JC2D" / "808387UA1A.yaml", tmp / "808387UA1A.yaml")
    d = cc.start_draft(load_part_file(f), None)
    assert not (d.chain or pytest.fail()).checks[0].enabled  # hanire is off in this file
    cc.apply_ops(d, [{"op": "enable_check", "check": "hanire", "on": True}])
    assert (d.chain or pytest.fail()).checks[0].enabled and "enabled: false" not in d.text
    cc.apply_ops(d, [{"op": "enable_check", "check": "hanire", "on": False}])
    assert not (d.chain or pytest.fail()).checks[0].enabled and d.text.count("enabled: false") == 1


def test_a_check_waits_for_its_model(env: tuple[Path, AppPaths, Any]) -> None:
    """With the models of this PC known: a new check without a usable model is saved switched off, a check
    cannot be switched on before its model and mapping are ready, and the mapping is one edit (flow map)."""
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_J42U" / "808387YA0A.yaml", tmp / "808387YA0A.yaml")
    before = f.read_bytes()

    def draft(models: dict[str, list[str]] | None) -> cc.Draft:
        return cc.start_draft(load_part_file(f), "FR", False, J42U_NAMES, models)

    add = {"op": "add_check", "id": "flip", "model": "flip", "classes": {"OK": "OK", "FLIPPED": "NG"},
           "crop_size": 96, "reason": "KATABU_CLIP_FLIPPED",
           "after": {"check": "hanire", "outcome": "ok"}}  # fmt: skip
    d = cc.apply_ops(draft({"hanire": ["NG", "OK"]}), [add])
    row = next(r for r in (d.chain.checks if d.chain else []) if r.id == "flip")
    assert not row.enabled  # nothing linked to 'flip' yet: off, or every part would be NG
    with pytest.raises(cc.ChainError, match="no model is linked to 'flip'"):
        cc.apply_ops(draft({"hanire": ["NG", "OK"]}), [add, {"op": "enable_check", "check": "flip"}])
    d = cc.apply_ops(draft({"hanire": ["NG", "OK"], "flip": ["OK", "FLIPPED"]}), [add])
    assert next(r for r in (d.chain.checks if d.chain else []) if r.id == "flip").enabled  # model ready
    assert cc.apply_ops(draft(None), [add]).chain is not None  # models not known: no rule

    # hanire: the model linked here has other class names -> the mapping first, then on
    off = {"op": "enable_check", "check": "hanire", "on": False}
    on = {"op": "enable_check", "check": "hanire", "on": True}
    with pytest.raises(cc.ChainError, match="classes inserted, half of the model 'hanire' have no OK / NG"):
        cc.apply_ops(draft({"hanire": ["inserted", "half"]}), [off, on])
    mapping = {"op": "set_classes", "check": "hanire", "classes": {"inserted": "OK", "half": "NG"}}
    d = cc.apply_ops(draft({"hanire": ["inserted", "half"]}), [off, mapping, on])
    assert "classes: { inserted: OK, half: NG }" in d.text
    assert sum(x.startswith("+") for x in d.diff()) == 1  # one line changed
    cc.save(d, reasons, paths)
    rr = load_part_file(f).resolve("RR")
    assert next(s for s in rr.pipeline if s.id == "hanire").params["classes"] == {
        "inserted": "OK",
        "half": "NG",
    }  # shared by both variants
    with pytest.raises(cc.ChainError, match="each class of the classifier -> OK or NG"):
        cc.apply_ops(draft(None), [{"op": "set_classes", "check": "hanire", "classes": {"x": "maybe"}}])
    undo_last(load_part_file(f), reasons, paths)
    assert f.read_bytes() == before


# ------------------------------------------------------------------------------------------------
# Markings between clips (828387YA1A RH pink / LH yellow): shown with the chain (edits: test_markings.py)
# ------------------------------------------------------------------------------------------------
J42U_MARK_NAMES = {0: "CLIPBLACK", 1: "MARKINGYELLOW", 2: "MARKINGPINK", 3: "CLIPWHITE", 4: "CLIPYELLOW",
                   5: "CLIPORANGE", 6: "HOLES"}  # fmt: skip


def test_markings_are_described_with_the_chain(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_J42U" / "828387YA1A.yaml", tmp / "828387YA1A.yaml")
    pf = load_part_file(f)
    rh = cc.describe(pf.resolve("RH"), J42U_MARK_NAMES)
    assert rh is not None and rh.clips == 5 and rh.types is None and rh.markings is not None
    m = rh.markings
    assert (m.step, m.source, m.enabled) == ("sequence", "sequence_dets", True)
    assert m.clip_types == [0] * 5 and [(x.gap, x.type) for x in m.marks] == [(1, 2)]  # pink: C1-C2
    assert m.classes == ["MARKINGYELLOW", "MARKINGPINK"]
    assert [r.reason for r in m.rules] == ["CLIP_COLOR_MISMATCH"]
    assert m.color_steps == ["mark_expected", "mark_opposite"]
    assert [r.reason for r in m.color_rules] == ["MARKING_COLOR_MISMATCH"]
    lh = cc.describe(pf.resolve("LH"), J42U_MARK_NAMES)
    assert lh is not None and lh.markings is not None
    assert [(x.gap, x.type) for x in lh.markings.marks] == [(4, 1)]  # yellow: C4-C5
    # without the detector's class names the clip entries of the order cannot be told apart: nothing shown
    assert cc.describe(pf.resolve("RH")).markings is None  # type: ignore[union-attr]

    # a clip added / removed keeps the order list in step: the marking stays in its gap
    d = cc.start_draft(pf, "RH", False, J42U_MARK_NAMES)
    cc.apply_ops(d, [{"op": "add_clip", "after": 0}])
    cc.verify(d, reasons)
    assert d.pf.resolve("RH").spec["id_sequence"] == [0, 0, 2, 0, 0, 0, 0]  # pink still C(old 1)-C(old 2)
    assert d.pf.resolve("LH").spec["id_sequence"] == [0, 0, 0, 0, 1, 0]  # LH has its own list
    d = cc.start_draft(pf, "RH", False, J42U_MARK_NAMES)
    cc.apply_ops(d, [{"op": "remove_clip", "clip": 1}])
    cc.verify(d, reasons)
    assert d.pf.resolve("RH").spec["id_sequence"] == [2, 0, 0, 0, 0]  # pink now before the first clip
    # a nominal pitch still saves
    _edit(f, "RH", [{"op": "nominal", "column": "C1-C2", "value": 127.5}], reasons, paths, J42U_MARK_NAMES)
    assert load_part_file(f).resolve("RH").spec["pitch"][1] == 127.5


def test_markings_in_the_test_view() -> None:
    from types import SimpleNamespace

    from aikensa.api.routes.parts import _mark_views
    from aikensa.engine.types import Check, Detections

    from .test_recipe_engine import det

    pf = load_part_file(PARTS / "NISSAN" / "M_J42U" / "828387YA1A.yaml")
    ch = cc.describe(pf.resolve("RH"), J42U_MARK_NAMES)
    assert ch is not None
    clips = [det(100 + 200 * k, 50, 0, "CLIPBLACK") for k in range(5)]
    pink = det(150, 50, 2, "MARKINGPINK", conf=0.8)
    seq = sorted([*clips, pink], key=lambda d: d.x1)
    res = SimpleNamespace(
        outputs={"sequence_dets": Detections(seq), "sequence": Check(True, [True] * 6, True, [], [])}
    )
    marks, ok = _mark_views(ch, res, clips)
    assert ok is True and [(m.name, m.gap, m.conf) for m in marks] == [("MARKINGPINK", 1, 0.8)]
    plain = cc.describe(
        load_part_file(PARTS / "NISSAN" / "M_J42U" / "808387YA0A.yaml").resolve("FR"), J42U_NAMES
    )
    assert plain is not None and _mark_views(plain, res, clips) == ([], None)


def _bad_classes(f: Path, variant: str, names: dict[int, str]) -> list[tuple[str, str, Any]]:
    """What the 公開 checklist would refuse for the clip detector: (step, field, class)."""
    from aikensa.engine.model_check import check_classes, class_refs

    refs = [r for r in class_refs(compile_recipe(load_part_file(f).resolve(variant))) if r.model == "clip"]
    return [(c.step, c.field, c.key) for c in check_classes(refs, {"clip": names}) if c.status != "ok"]


def test_a_copied_part_takes_the_class_of_its_own_model(env: tuple[Path, AppPaths, Any]) -> None:
    """A part copied from 808387YA0A (clips CLIPWHITE) with a detector that only knows ``item``: changing the
    clip types leaves nothing of the old classes, so the draft can be published."""
    tmp, paths, reasons = env
    src, item = PARTS / "NISSAN" / "M_J42U" / "808387YA0A.yaml", {0: "item"}
    f = _copy(src, tmp / "808387YA0A.yaml")
    rec = load_part_file(f).resolve("FR")
    ch = cc.describe(rec, item)
    assert ch is not None and cc.stale_classes(rec, ch, item) == [1, "CLIPWHITE"]
    assert cc.stale_classes(rec, ch, J42U_NAMES) == [] and cc.stale_classes(rec, ch, None) == []
    with pytest.raises(cc.ChainError, match="choose the clips' class"):
        _edit(f, "FR", [{"op": "set_class"}], reasons, paths, item)

    # every clip at once, or one by one: the same part
    g = _copy(src, tmp / "one_by_one.yaml")
    _edit(f, "FR", [{"op": "set_class", "type": 0}], reasons, paths, item)
    _edit(g, "FR", [{"op": "set_type", "clip": k, "type": 0} for k in range(1, 9)], reasons, paths, item)
    for x in (f, g):
        fr = load_part_file(x).resolve("FR")
        steps = {s.id: s.params for s in fr.pipeline}
        assert fr.spec["clip_ids"] == [0] * 8
        assert steps["clips"]["keep_classes"] == ["item"] and steps["wrong"]["drop_classes"] == ["item"]
        assert _bad_classes(x, "FR", item) == []
        rr = load_part_file(x).resolve("RR")  # the other variant keeps its own clips
        assert next(s for s in rr.pipeline if s.id == "clips").params["keep_classes"] == ["CLIPBROWN"]


def test_a_part_left_with_the_old_class_is_repaired(env: tuple[Path, AppPaths, Any]) -> None:
    """Parts edited before 2026-12-15: the types are right, the filters still list the copied part's class."""
    tmp, paths, reasons = env
    f, item = tmp / "808387YA0A.yaml", {0: "item"}
    _copy(PARTS / "NISSAN" / "M_J42U" / "808387YA0A.yaml", f)
    t = f.read_bytes().decode("utf-8")
    t = t.replace("_classes: [CLIPWHITE]", "_classes: [CLIPWHITE, item]")
    f.write_bytes(
        t.replace("clip_ids: [1, 1, 1, 1, 1, 1, 1, 1]", "clip_ids: [0, 0, 0, 0, 0, 0, 0, 0]").encode()
    )
    assert len(_bad_classes(f, "FR", item)) == 2  # what the checklist showed
    _edit(f, "FR", [{"op": "set_class"}], reasons, paths, item)
    assert _bad_classes(f, "FR", item) == []
    assert load_part_file(f).resolve("FR").spec["clip_ids"] == [0] * 8


def test_set_class_on_a_part_without_a_type_check(env: tuple[Path, AppPaths, Any]) -> None:
    """Only a count check: the class is in the filter alone, and can be chosen too."""
    tmp, paths, reasons = env
    f = _copy(PARTS / "SUZUKI" / "M_YT3" / "8462284S00.yaml", tmp / "8462284S00.yaml")
    names = {0: "old", 1: "item"}
    _edit(f, None, [{"op": "set_class", "type": 1}], reasons, paths, names)
    rec = load_part_file(f).resolve(None)
    assert next(s for s in rec.pipeline if s.id == "clips").params["keep_classes"] == [1]
    with pytest.raises(cc.ChainError, match="no class 'BLUE'"):
        _edit(f, None, [{"op": "set_class", "type": "BLUE"}], reasons, paths, names)


def test_set_class_keeps_telling_known_types_apart(env: tuple[Path, AppPaths, Any]) -> None:
    """Both colours in the model: the other colour becomes the wrong clip again."""
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_J42U" / "808387YA0A.yaml", tmp / "808387YA0A.yaml")
    _edit(f, "FR", [{"op": "set_class", "type": 0}], reasons, paths)
    steps = {s.id: s.params for s in load_part_file(f).resolve("FR").pipeline}
    assert steps["clips"]["keep_classes"] == ["CLIPBROWN"] and steps["wrong"]["drop_classes"] == ["CLIPBROWN"]
