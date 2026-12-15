"""Window checks added from the part page: a detector or a classifier on one window of the part image
(engine/window_checks.py; docs/WORKFLOW_DESIGN.md §5.6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from aikensa.core.paths import AppPaths
from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import Recipe, load_part_file
from aikensa.engine import window_checks as wc
from aikensa.engine.part_edit import undo_last
from aikensa.inference.backend import ClassProbs, FakeBackend

from .test_recipe_engine import BASE, det, run_recipe

REPO_ROOT = Path(__file__).resolve().parents[2]
PARTS = REPO_ROOT / "backend" / "tests" / "fixtures" / "library"


# -- engine: the two new pieces -----------------------------------------------------------------------
def _recipe(steps: list[dict[str, Any]], verdict: list[dict[str, Any]]) -> Recipe:
    return Recipe.model_validate(
        {**BASE, "image": {"rect": [0, 0, 200, 100]},
         "models": {**BASE["models"], "mark": {"file": "m.pt", "task": "detect"}},
         "pipeline": [{"id": "c", "step": "detect_yolo", "model": "clip"}, *steps], "verdict": verdict}
    )  # fmt: skip


@pytest.mark.parametrize(
    ("mode", "found", "ok"),
    [("exact", 1, True), ("exact", 2, False), ("at_least", 2, True), ("at_least", 0, False),
     ("at_most", 1, True), ("at_most", 2, False)],
)  # fmt: skip
def test_count_check_modes(mode: str, found: int, ok: bool) -> None:
    r = _recipe(
        [{"id": "m_find", "step": "detect_yolo", "model": "mark", "roi": {"rect": [10, 10, 50, 40]}},
         {"id": "m", "step": "count_check", "source": "m_find", "expect": 1, "mode": mode}],
        [{"when": "fail(m)", "reason": "KATABU_NOT_FOUND"}],
    )  # fmt: skip
    fake = FakeBackend(
        detections={"clip": [det(90, 50, 0, "C")], "mark": [det(20, 20, 0, "M", w=6, h=6)] * found}
    )
    res = run_recipe(r, fake, np.zeros((100, 200, 3), np.uint8))
    assert (res.status == "OK") is ok
    assert (res.status, res.reason) == (("OK", None) if ok else ("NG", "KATABU_NOT_FOUND"))


def test_region_classify_sees_only_its_window() -> None:
    seen: list[tuple[int, ...]] = []

    def cls(images: list[np.ndarray], **_: Any) -> list[ClassProbs]:
        seen.extend(im.shape for im in images)
        bright = int(images[0].mean()) > 100
        return [ClassProbs(["right", "wrong"], [0.9, 0.1] if bright else [0.2, 0.8])]

    r = _recipe(
        [{"id": "label", "step": "region_classify", "model": "cls", "roi": {"rect": [100, 20, 60, 30]},
          "classes": {"right": "OK", "wrong": "NG"}}],
        [{"when": "ng(label)", "reason": "MARKING_COLOR_MISMATCH"}],
    )  # fmt: skip
    img = np.zeros((100, 200, 3), np.uint8)
    fake = FakeBackend(detections={"clip": [det(20, 50, 0, "C")]}, classes={"cls": cls})
    assert run_recipe(r, fake, img).reason == "MARKING_COLOR_MISMATCH"
    img[20:50, 100:160] = 200  # only the window is bright
    assert run_recipe(r, fake, img).status == "OK"
    assert seen == [(30, 60, 3), (30, 60, 3)]


# -- part-file edits ------------------------------------------------------------------------------------
@pytest.fixture
def env(tmp_path: Path) -> tuple[Path, AppPaths, Any]:
    src = PARTS / "NISSAN" / "M_J42U" / "828387YA6A.yaml"
    f = tmp_path / "828387YA6A.yaml"
    f.write_bytes(src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))  # a Windows checkout
    reasons = load_reasons(REPO_ROOT / "config" / "reasons.yaml")
    return f, AppPaths(home=tmp_path, data_dir=tmp_path / "data"), reasons


def _apply(f: Path, paths: AppPaths, reasons: Any, fn: Any) -> None:
    e = wc.start(load_part_file(f))
    fn(e)
    wc.save(e, reasons, paths)


DETECT = {"id": "hole", "kind": "detect", "rect": [1000, 50, 300, 200], "model": "hole_det", "expect": 1,
          "mode": "at_least", "classes": ["HOLE"], "reason": "AIR_HOLE_DIRECTION_NG",
          "note": "air hole there"}  # fmt: skip
CLASSIFY = {"id": "label", "kind": "classify", "rect": [2000, 40, 200, 120], "model": "label_cls",
            "classes": {"ok": "OK", "ng": "NG"}, "min_confidence": 0.6, "below": "recheck",
            "reason": "MARKING_COLOR_MISMATCH"}  # fmt: skip


def test_add_list_switch_and_remove(env: tuple[Path, AppPaths, Any]) -> None:
    f, paths, reasons = env
    before = f.read_text(encoding="utf-8")
    ready = {"label_cls": "classify"}
    _apply(f, paths, reasons, lambda e: (wc.add(e, DETECT, {}), wc.add(e, CLASSIFY, ready)))
    text = f.read_bytes()
    assert b"\r\n" in text and b"\n" not in text.replace(b"\r\n", b"")  # the file keeps its line endings
    pf = load_part_file(f)
    for v in ("RH", "LH"):  # every variant gets the checks
        rec = pf.resolve(v)
        checks = {c.id: c for c in wc.list_checks(rec)}
        hole, label = checks["hole"], checks["label"]
        assert (hole.kind, hole.rect, hole.expect, hole.mode, hole.keep_classes) == (
            "detect", (1000, 50, 300, 200), 1, "at_least", ["HOLE"])  # fmt: skip
        assert hole.steps == ["hole_find", "hole_keep", "hole"] and hole.reasons == ["AIR_HOLE_DIRECTION_NG"]
        assert not hole.enabled  # no usable model yet: saved switched off
        assert hole.note == "air hole there"
        assert label.enabled and label.classes == {"ok": "OK", "ng": "NG"} and label.below == "recheck"
        assert (
            rec.models["hole_det"].task == "detect"
            and rec.models["label_cls"].alias == "828387YA6A/label_cls@current"
        )
        assert [r.when for r in rec.verdict][-3:] == ["fail(hole)", "ng(label)", "recheck(label)"]
        # the legacy katabu detector is a window but not a window check (its count is not checked)
        assert "katabu_det" not in checks

    # switching on needs a usable model of the right task
    with pytest.raises(wc.WindowCheckError, match="not usable"):
        _apply(f, paths, reasons, lambda e: wc.set_enabled(e, "hole", True, {"hole_det": "classify"}))
    _apply(f, paths, reasons, lambda e: wc.set_enabled(e, "hole", True, {"hole_det": "detect"}))
    assert all(c.enabled for c in wc.list_checks(load_part_file(f).resolve("LH")))
    _apply(f, paths, reasons, lambda e: wc.set_enabled(e, "label", False, {}))
    assert not next(c for c in wc.list_checks(load_part_file(f).resolve("RH")) if c.id == "label").enabled

    _apply(f, paths, reasons, lambda e: (wc.remove(e, "hole"), wc.remove(e, "label")))
    after = load_part_file(f).resolve("RH")
    assert wc.list_checks(after) == [] and not any("hole" in r.when for r in after.verdict)
    # the model slots stay (a model may be linked to them); everything else is as before
    assert "hole_det:" in f.read_text(encoding="utf-8")
    for _ in range(4):  # undo the 4 saves (the refused one saved nothing): back to the original file
        undo_last(load_part_file(f), reasons, paths)
    assert f.read_text(encoding="utf-8") == before


def test_refused_edits(env: tuple[Path, AppPaths, Any]) -> None:
    f, paths, reasons = env

    def add(op: dict[str, Any]) -> None:
        _apply(f, paths, reasons, lambda e: wc.add(e, op, {}))

    with pytest.raises(wc.WindowCheckError, match="outside"):
        add({**DETECT, "rect": [6400, 0, 300, 200]})  # the part image is 6528 px wide
    with pytest.raises(wc.WindowCheckError, match="exists already"):
        add({**DETECT, "id": "katabu"})
    with pytest.raises(wc.WindowCheckError, match="not classify"):
        add({**CLASSIFY, "model": "katabu"})  # a detect slot
    with pytest.raises(wc.WindowCheckError, match="reason"):
        add({**DETECT, "reason": "nope"})
    with pytest.raises(Exception, match=r"NO_SUCH_REASON|unknown"):
        add({**DETECT, "reason": "NO_SUCH_REASON"})
    # a detector another step uses cannot be removed here (marker_pitch uses katabu_det)
    add({**DETECT, "id": "kb", "model": "katabu"})
    pf = load_part_file(f)
    assert any(c.id == "kb" for c in wc.list_checks(pf.resolve("RH")))
    with pytest.raises(wc.WindowCheckError, match="not a window check"):
        _apply(f, paths, reasons, lambda e: wc.remove(e, "katabu_det"))


def test_window_checks_api(tmp_path: Path) -> None:
    from .test_part_transfer import PART, app_client, make_home

    home = make_home(tmp_path, part=PART)
    f = home / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml"
    before = f.read_bytes()
    with app_client(home) as c:
        w = c.get("/api/parts/TP1/RH/window-checks").json()
        assert (
            w["checks"] == []
            and w["part_image_size"] == [200, 60]
            and sorted(w["applies_to"]) == ["LH", "RH"]
        )
        assert [m["name"] for m in w["models"]] == ["clip"]
        new = {"id": "mark", "kind": "detect", "rect": [10, 5, 60, 40], "model": "mark_det", "expect": 1,
               "mode": "at_least", "reason": "ZZ_TEST_ONLY"}  # fmt: skip
        r = c.post("/api/parts/TP1/RH/window-checks", json=new)
        assert r.status_code == 200, r.text
        (chk,) = r.json()["checks"]
        assert (chk["id"], chk["enabled"], chk["model_state"]) == ("mark", False, "missing")
        assert any(m["name"] == "mark_det" for m in r.json()["models"])
        assert c.get("/api/parts/TP1/LH/window-checks").json()["checks"][0]["id"] == "mark"  # every variant
        # the window shows up with the other windows of the part (moved / tested there)
        assert "mark_find" in [x["step"] for x in c.get("/api/parts/TP1/RH/regions").json()["windows"]]
        bad = c.put("/api/parts/TP1/RH/window-checks/mark/enabled", json={"on": True})
        assert bad.status_code == 422 and "not usable" in bad.json()["detail"]
        assert (
            c.post(
                "/api/parts/TP1/RH/window-checks", json={**new, "id": "m2", "rect": [180, 0, 60, 40]}
            ).status_code
            == 422
        )
        assert c.post("/api/parts/TP1/RH/window-checks", json={**new, "id": "Bad"}).status_code == 422
        r = c.delete("/api/parts/TP1/RH/window-checks/mark")
        assert r.status_code == 200 and r.json()["checks"] == []
        assert c.delete("/api/parts/TP1/RH/window-checks/mark").status_code == 422
        for _ in range(2):
            assert c.post("/api/parts/TP1/RH/nominal/undo").status_code == 200
    assert f.read_bytes() == before


def test_part_image_size_follows_dragged_corners() -> None:
    from aikensa.engine.part_settings import quad_size, windows_outside

    old = ((100.0, 100.0), (1100.0, 100.0), (1100.0, 300.0), (100.0, 300.0))
    assert quad_size(old, old, (5000, 1000)) == (5000, 1000)
    moved = tuple((x + 37.5, y - 12.0) for x, y in old)
    assert quad_size(moved, old, (5000, 1000)) == (5000, 1000)  # a move keeps the size
    wider = ((100.0, 100.0), (1300.0, 100.0), (1300.0, 300.0), (100.0, 300.0))
    assert quad_size(wider, old, (5000, 1000)) == (6000, 1000)  # 20 % longer on the canvas: same mm / px
    lower = ((100.0, 100.0), (1100.0, 100.0), (1100.0, 250.0), (100.0, 250.0))
    assert quad_size(lower, old, (5000, 1000)) == (5000, 750)
    rec = load_part_file(PARTS / "NISSAN" / "M_J42U" / "828387YA6A.yaml").resolve("RH")
    assert windows_outside(rec, (6528, 431)) == []
    assert "katabu_det" in windows_outside(rec, (5600, 431))  # its window starts at x = 5350, 480 wide
