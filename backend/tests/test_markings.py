"""Markings (クリップ構成 → マーキング, docs/WORKFLOW_DESIGN.md §3.9): the gap_marking step, and adding,
moving,
changing and removing markings in a part file (in a gap of the clip chain or in a window; only there, or a
distance with a tolerance)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from aikensa.core.paths import AppPaths
from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import Recipe, load_part_file
from aikensa.engine import clip_chain as cc
from aikensa.inference.backend import FakeBackend

from .test_clip_chain import J42U_MARK_NAMES, PARTS, REPO_ROOT, _copy
from .test_part_transfer import PART, app_client, make_home
from .test_recipe_engine import BASE, det, run_recipe

YA1A = PARTS / "NISSAN" / "M_J42U" / "828387YA1A.yaml"
YA6A = PARTS / "NISSAN" / "M_J42U" / "828387YA6A.yaml"
YA6A_NAMES = {0: "CLIPBROWN", 1: "CLIPWHITE", 2: "HOLE"}


@pytest.fixture
def env(tmp_path: Path) -> tuple[Path, AppPaths, Any]:
    return (
        tmp_path,
        AppPaths(home=tmp_path, data_dir=tmp_path / "data"),
        load_reasons(REPO_ROOT / "config" / "reasons.yaml"),
    )


def _draft(path: Path, variant: str | None, ops: list[dict[str, Any]], reasons: Any,
           names: dict[int, str] | None = J42U_MARK_NAMES) -> cc.Draft:  # fmt: skip
    d = cc.start_draft(load_part_file(path), variant, False, names)
    cc.apply_ops(d, ops)
    cc.verify(d, reasons)
    return d


# ------------------------------------------------------------------------------------------------
# Engine: gap_marking
# ------------------------------------------------------------------------------------------------
def _recipe(mark: dict[str, Any], measured: bool = True, pre: list[dict[str, Any]] | None = None) -> Recipe:
    pitch: dict[str, Any] = {"id": "pitch", "step": "pitch_chain", "chain": "clips", "total": True}
    spec = [20.0, 20.0, 40.0]
    if measured:
        pitch.update(append=["m1"], total_skip=["m1"])
        spec = [20.0, 20.0, 5.0, 40.0]
    return Recipe.model_validate(
        {
            **BASE,
            "image": {"rect": [0, 0, 1000, 100]},
            "models": {**BASE["models"], "win": {"file": "w.pt", "task": "detect"}},
            "spec": {"pitch": spec, "tol": [1.0] * len(spec)},
            "pipeline": [
                {"id": "dets", "step": "detect_yolo", "model": "clip"},
                {"id": "clips", "step": "filter_sort", "source": "dets", "keep_classes": ["CLIP"]},
                *(pre or []),
                {"id": "m1", "step": "gap_marking", **mark},
                pitch,
                {
                    "id": "pitch_ok",
                    "step": "tolerance_check",
                    "source": "pitch",
                    "spec": "pitch",
                    "tol": "tol",
                },
            ],
            "verdict": [
                {"when": "wrong(m1)", "reason": "MARKING_COLOR_MISMATCH"},
                {"when": "missing(m1)", "reason": "MARKING_NOT_FOUND"},
                {"when": "fail(pitch_ok)", "reason": "CLIP_PITCH_NG"},
            ],
        }
    )


CLIPS = [det(100 + 200 * k, 50, 0, "CLIP") for k in range(3)]  # centres 100, 300, 500 px = 20 mm apart
GAP2 = {"source": "dets", "chain": "clips", "gap": 2, "classes": ["PINK"], "wrong_classes": ["YELLOW"]}


def test_gap_marking_finds_and_measures_in_its_gap() -> None:
    r = _recipe({**GAP2, "measure": "left"})
    pink = det(350, 50, 1, "PINK")
    res = run_recipe(r, FakeBackend(detections={"clip": [*CLIPS, pink]}))
    assert res.status == "OK", res.reason
    m = res.outputs["m1"]
    assert (m.found, m.wrong, m.gap, m.value) == (True, False, 2, 5.0)  # 50 px from C2 at 0.1 mm/px
    assert res.outputs["pitch"].values == [20.0, 20.0, 5.0, 40.0]  # left out of TOTAL (total_skip)
    # measured from the right: from C3
    r2 = _recipe({**GAP2, "measure": "right"})
    r2.spec["pitch"] = [20.0, 20.0, 15.0, 40.0]
    assert run_recipe(r2, FakeBackend(detections={"clip": [*CLIPS, pink]})).outputs["m1"].value == 15.0
    # in another gap: not found -> MARKING_NOT_FOUND (before the short pitch table)
    res = run_recipe(r, FakeBackend(detections={"clip": [*CLIPS, det(150, 50, 1, "PINK")]}))
    assert (res.status, res.reason) == ("NG", "MARKING_NOT_FOUND")
    # a yellow one where the pink one belongs -> wrong colour
    res = run_recipe(r, FakeBackend(detections={"clip": [*CLIPS, det(350, 50, 2, "YELLOW")]}))
    assert (res.status, res.reason) == ("NG", "MARKING_COLOR_MISMATCH")
    assert res.outputs["m1"].names == ["YELLOW"]


def test_gap_marking_presence_only_and_ends() -> None:
    r = _recipe({**GAP2, "gap": 0}, measured=False)
    assert run_recipe(r, FakeBackend(detections={"clip": [*CLIPS, det(40, 50, 1, "PINK")]})).status == "OK"
    out = run_recipe(r, FakeBackend(detections={"clip": [*CLIPS, det(40, 50, 1, "PINK")]})).outputs["m1"]
    assert (out.found, out.value) == (True, None)  # only there or not: nothing measured
    assert run_recipe(r, FakeBackend(detections={"clip": [*CLIPS, det(600, 50, 1, "PINK")]})).reason == (
        "MARKING_NOT_FOUND"
    )
    # after the last clip
    r3 = _recipe({**GAP2, "gap": 3}, measured=False)
    assert run_recipe(r3, FakeBackend(detections={"clip": [*CLIPS, det(600, 50, 1, "PINK")]})).status == "OK"


def test_gap_marking_in_a_window_measures_from_the_nearest_clip() -> None:
    mark = {"source": "win_det", "classes": ["MARK"], "ref_classes": ["CLIP"], "measure": "left"}
    r = _recipe(mark, pre=[{"id": "win_det", "step": "detect_yolo", "model": "win"}])
    win = [det(700, 50, 0, "CLIP"), det(760, 50, 1, "MARK"), det(900, 50, 0, "CLIP")]
    res = run_recipe(r, FakeBackend(detections={"clip": CLIPS, "win": win}))
    assert res.outputs["m1"].value == 6.0 and res.status == "OK"  # 60 px from the clip left of it
    res = run_recipe(r, FakeBackend(detections={"clip": CLIPS, "win": win[2:]}))
    assert res.reason == "MARKING_NOT_FOUND"


# ------------------------------------------------------------------------------------------------
# Part file edits: markings of the clip order (828387YA1A)
# ------------------------------------------------------------------------------------------------
def test_order_markings_move_and_change_colour(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, _, reasons = env
    f = _copy(YA1A, tmp / "828387YA1A.yaml")
    d = _draft(f, "RH", [{"op": "order_mark", "mark": 0, "gap": 3}], reasons)
    assert d.pf.resolve("RH").spec["id_sequence"] == [0, 0, 0, 2, 0, 0]  # pink moved to C3-C4
    assert d.pf.resolve("LH").spec["id_sequence"] == [0, 0, 0, 0, 1, 0]
    d = _draft(f, "RH", [{"op": "order_mark", "mark": 0, "type": "MARKINGYELLOW"}], reasons)
    rh = d.pf.resolve("RH")
    assert rh.spec["id_sequence"] == [0, 1, 0, 0, 0, 0]
    steps = {s.id: s.params for s in rh.pipeline}
    # the colour rule follows: yellow expected, pink is now the wrong one
    assert steps["mark_expected"]["keep_classes"] == ["MARKINGYELLOW"]
    assert steps["mark_opposite"]["keep_classes"] == ["MARKINGPINK"]
    lh = {s.id: s.params for s in d.pf.resolve("LH").pipeline}
    assert lh["mark_expected"]["keep_classes"] == ["MARKINGYELLOW"]  # LH keeps its own
    with pytest.raises(cc.ChainError, match="last marking"):
        _draft(f, "RH", [{"op": "order_mark", "mark": 0, "remove": True}], reasons)
    with pytest.raises(cc.ChainError, match="clip class"):
        _draft(f, "RH", [{"op": "order_mark", "mark": 0, "type": "CLIPBLACK"}], reasons)


# ------------------------------------------------------------------------------------------------
# Part file edits: markings on their own step
# ------------------------------------------------------------------------------------------------
ADD_GAP = {"op": "add_marking", "id": "mark_w", "kind": "gap", "classes": ["MARKINGYELLOW"],
           "wrong_classes": ["MARKINGPINK"], "gap": 3, "measure": "left",
           "nominal": 20, "tol": 2}  # fmt: skip


def test_add_a_measured_marking_in_a_gap(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(YA1A, tmp / "828387YA1A.yaml")
    d = _draft(f, "RH", [ADD_GAP], reasons)
    rh, lh = d.pf.resolve("RH"), d.pf.resolve("LH")
    s_rh = next(s for s in rh.pipeline if s.id == "mark_w")
    s_lh = next(s for s in lh.pipeline if s.id == "mark_w")
    assert (s_rh.params["gap"], s_rh.params["measure"]) == (3, "left")
    assert (s_lh.params["gap"], s_lh.params["measure"]) == (2, "right")  # LH mirrored
    assert s_rh.params["start"] == "l_end" and s_rh.params["end"] == "r_end"
    ch = cc.describe(rh, J42U_MARK_NAMES)
    assert ch is not None and "mark_w" in ch.columns and ch.columns[-1] == "TOTAL"
    assert ch.columns.index("mark_w") == len(ch.columns) - 2
    assert rh.spec["pitch"] == [15, 128, 95, 39, 120, 15, 20, 412]  # TOTAL unchanged (left out of it)
    assert lh.spec["pitch"] == [15, 120, 39, 95, 128, 15, 20, 412]
    pitch = next(s for s in rh.pipeline if s.id == "pitch").params
    assert pitch["append"] == ["mark_w"] and pitch["total_skip"] == ["mark_w"]
    m = next(x for x in ch.marks if x.id == "mark_w")
    assert (m.kind, m.gap, m.column, m.wrong) == ("gap", 3, "mark_w", ["MARKINGPINK"])
    whens = [r.when for r in rh.verdict]
    assert whens.index("wrong(mark_w)") < whens.index("missing(mark_w)") < whens.index("fail(pitch_ok)")
    cc.save(d, reasons, paths)
    # the saved part still loads and the other markings are untouched
    rh2 = load_part_file(f).resolve("RH")
    assert rh2.spec["id_sequence"] == [0, 2, 0, 0, 0, 0]


def test_edit_and_remove_a_marking(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(YA1A, tmp / "828387YA1A.yaml")
    original = load_part_file(f)
    d = _draft(f, "RH", [ADD_GAP], reasons)
    cc.save(d, reasons, paths)
    # move it, change the tolerance, the side, the reason
    d = _draft(f, "RH", [{"op": "edit_marking", "marking": "mark_w", "gap": 4, "tol": 1.5, "measure": "right",
                          "reason": "KATABU_NOT_FOUND"}], reasons)  # fmt: skip
    rh = d.pf.resolve("RH")
    s = next(x for x in rh.pipeline if x.id == "mark_w").params
    assert (s["gap"], s["measure"]) == (4, "right")
    ch = cc.describe(rh, J42U_MARK_NAMES)
    assert ch is not None
    assert rh.spec["tolerance"][ch.columns.index("mark_w")] == 1.5
    assert next(r.reason for r in rh.verdict if r.when == "missing(mark_w)") == "KATABU_NOT_FOUND"
    lh = next(x for x in d.pf.resolve("LH").pipeline if x.id == "mark_w").params
    assert (lh["gap"], lh["measure"]) == (2, "right")  # LH has its own values: not changed by an RH edit
    # only there or not: the column goes, the rules stay
    d = _draft(f, "RH", [{"op": "edit_marking", "marking": "mark_w", "measure": "none"}], reasons)
    rh = d.pf.resolve("RH")
    assert rh.spec["pitch"] == [15, 128, 95, 39, 120, 15, 412]
    assert "measure" not in next(x for x in rh.pipeline if x.id == "mark_w").params
    assert "missing(mark_w)" in [r.when for r in rh.verdict]
    # no wrong colour: its rule goes
    d = _draft(f, "RH", [{"op": "edit_marking", "marking": "mark_w", "wrong_classes": []}], reasons)
    assert d.pf.resolve("RH").pipeline and "wrong(mark_w)" in [r.when for r in d.pf.resolve("LH").verdict]
    # removed: the part is as it was
    d = _draft(f, "RH", [{"op": "remove_marking", "marking": "mark_w"}], reasons)
    for v in ("RH", "LH"):
        assert d.pf.resolve(v).model_dump() == original.resolve(v).model_dump()


def test_a_clip_added_moves_the_marking_gaps(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(YA1A, tmp / "828387YA1A.yaml")
    cc.save(_draft(f, "RH", [{**ADD_GAP, "measure": "none"}], reasons), reasons, paths)
    d = _draft(f, "RH", [{"op": "add_clip", "after": 1}], reasons)
    s = next(x for x in d.pf.resolve("RH").pipeline if x.id == "mark_w").params
    assert s["gap"] == 4  # was C3-C4, a clip came in before it
    d = _draft(f, "RH", [{"op": "remove_clip", "clip": 5}], reasons)
    s = next(x for x in d.pf.resolve("RH").pipeline if x.id == "mark_w").params
    assert s["gap"] == 3  # C3-C4 is still C3-C4


def test_add_a_window_marking(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(YA1A, tmp / "828387YA1A.yaml")
    op = {"op": "add_marking", "id": "stamp", "kind": "window", "classes": ["MARK"], "model": "stamp_det",
          "rect": [100, 50, 400, 200], "ref_classes": ["CLIP"], "measure": "right", "nominal": 12, "tol": 1,
          "reason": "KATABU_NOT_FOUND"}  # fmt: skip
    d = _draft(f, "RH", [op], reasons)
    rh, lh = d.pf.resolve("RH"), d.pf.resolve("LH")
    assert rh.models["stamp_det"].task == "detect"
    det_rh = next(s for s in rh.pipeline if s.id == "stamp_det").params
    det_lh = next(s for s in lh.pipeline if s.id == "stamp_det").params
    assert det_rh["roi"] == {"rect": [100, 50, 400, 200]}
    assert det_lh["roi"] == {"rect": [3766 - 500, 50, 400, 200]}  # mirrored in the 3766 px wide part image
    ch = cc.describe(rh, J42U_MARK_NAMES)
    assert ch is not None
    m = next(x for x in ch.marks if x.id == "stamp")
    assert (m.kind, m.detect, m.model, m.rect, m.measure) == ("window", "stamp_det", "stamp_det",
                                                              (100, 50, 400, 200), "right")  # fmt: skip
    cc.save(d, reasons, paths)
    d = _draft(f, "RH", [{"op": "remove_marking", "marking": "stamp"}], reasons)
    assert "stamp_det" not in d.pf.resolve("RH").models
    assert all(s.id != "stamp_det" for s in d.pf.resolve("RH").pipeline)
    cc.save(d, reasons, paths)
    with pytest.raises(cc.ChainError, match="outside"):
        _draft(f, "RH", [{**op, "rect": [3700, 0, 400, 100]}], reasons)
    with pytest.raises(cc.ChainError, match="ref_classes"):
        _draft(f, "RH", [{**op, "ref_classes": []}], reasons)


def test_katabu_is_a_window_marking(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(YA6A, tmp / "828387YA6A.yaml")
    ch = cc.describe(load_part_file(f).resolve("RH"), YA6A_NAMES)
    assert ch is not None
    m = next(x for x in ch.marks if x.id == "katabu")
    assert (m.kind, m.step_type, m.column, m.pick, m.detect, m.rect) == (
        "window",
        "marker_pitch",
        "katabu",
        "rightmost",
        "katabu_det",
        (5350, 70, 480, 240),
    )
    assert [r.reason for r in m.rules] == ["KATABU_NOT_FOUND"]
    # only there or not: its column goes and TOTAL loses its 20 mm (legacy summed it)
    d = _draft(f, "RH", [{"op": "edit_marking", "marking": "katabu", "measure": "none"}], reasons, YA6A_NAMES)
    rh = d.pf.resolve("RH")
    assert rh.spec["pitch"] == [14, 132, 133, 133, 58.5, 61.5, 100.5, 85.5, 718]
    assert "TOTAL" in d.flagged
    # measured again: a column left out of TOTAL
    cc.save(d, reasons, paths)
    d = _draft(f, "RH", [{"op": "edit_marking", "marking": "katabu", "measure": "left", "nominal": 20,
                          "tol": 3}], reasons, YA6A_NAMES)  # fmt: skip
    rh = d.pf.resolve("RH")
    assert rh.spec["pitch"] == [14, 132, 133, 133, 58.5, 61.5, 100.5, 85.5, 20, 718]
    assert next(s for s in rh.pipeline if s.id == "pitch").params["total_skip"] == ["katabu"]
    d = _draft(
        f, "RH", [{"op": "edit_marking", "marking": "katabu", "pick": "leftmost"}], reasons, YA6A_NAMES
    )
    assert next(s for s in d.pf.resolve("RH").pipeline if s.id == "katabu").params["pick"] == "leftmost"


def test_bad_marking_edits_are_refused(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, _, reasons = env
    f = _copy(YA1A, tmp / "828387YA1A.yaml")
    for op, msg in [
        ({**ADD_GAP, "id": "Bad"}, "id:"),
        ({**ADD_GAP, "id": "dets"}, "exists already"),
        ({**ADD_GAP, "classes": []}, "classes"),
        ({**ADD_GAP, "classes": ["CLIPBLACK"]}, "clip class"),
        ({**ADD_GAP, "wrong_classes": ["MARKINGYELLOW"]}, "both"),
        ({**ADD_GAP, "gap": 9}, "gap"),
        ({**ADD_GAP, "measure": "up"}, "measure"),
        ({**ADD_GAP, "reason": "NOPE"}, "reason"),
        ({"op": "edit_marking", "marking": "nope"}, "not a marking"),
        ({"op": "edit_marking", "marking": "nope", "gap": 1}, "not a marking"),
    ]:
        with pytest.raises(cc.ChainError, match=msg):
            _draft(f, "RH", [op], reasons)


# ------------------------------------------------------------------------------------------------
# API
# ------------------------------------------------------------------------------------------------
def test_markings_through_the_api(tmp_path: Path) -> None:
    part = copy.deepcopy(PART)
    part["pipeline"][1]["keep_classes"] = ["CLIP"]
    home = make_home(tmp_path / "home", part=part)
    with app_client(home) as c:
        url = "/api/parts/TP1/RH/clip-chain"
        assert c.get(url).json()["marks"] == []
        op = {"op": "add_marking", "id": "dot", "kind": "gap", "classes": ["DOT"], "gap": 1,
              "measure": "left",
              "nominal": 5, "tol": 1}  # fmt: skip
        r = c.post(url + "/preview", json={"ops": [op]})
        assert r.status_code == 200, r.text
        marks = r.json()["chain"]["marks"]
        assert marks[0]["id"] == "dot" and marks[0]["gap"] == 1 and marks[0]["column"] == "dot"
        r = c.put(url, json={"ops": [op]})
        assert r.status_code == 200, r.text
        saved = yaml.safe_load(next((home / "data" / "parts").rglob("TP1.yaml")).read_text("utf-8"))
        assert any(s["id"] == "dot" for s in saved["pipeline"])
        assert saved["variants"]["LH"]["steps"]["dot"] == {"gap": 2, "measure": "right"}  # mirrored
        bad = c.post(url + "/preview", json={"ops": [{**op, "id": "dot"}]})
        assert bad.status_code == 422 and "exists already" in bad.text
