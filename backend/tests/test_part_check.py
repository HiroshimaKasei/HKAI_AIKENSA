"""PART_NOT_FOUND before a part's own verdict rules (user, 2026-12-15; docs/DECISIONS.md)."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import Recipe
from aikensa.engine import parity
from aikensa.engine.library import PartLibrary
from aikensa.engine.runner import FIRST_CHECK, InspectionResult, compile_recipe, run
from aikensa.inference.backend import ClassProbs, FakeBackend
from aikensa.results.store import ResultStore

from .test_recipe_engine import PARTS, REPO_ROOT, det, end_poses, handles, recipe

REASONS = load_reasons(REPO_ROOT / "config" / "reasons.yaml")
LIBRARY = PartLibrary(PARTS, REASONS)
IDS = [i.id for i in LIBRARY.infos() if i.kind == "part"]


def go(
    r: Recipe, fake: FakeBackend, check: bool = True, size: tuple[int, int] | None = None
) -> InspectionResult:
    c = compile_recipe(r, REASONS if r.verdict and r.verdict[0].msg is None else None)
    if not check:
        c = replace(c, part_check=None)  # the part's own rules alone, as before
    w, h = size or (r.image.size if r.image.size else r.image.rect[2:])  # type: ignore[index]
    models = handles(r)
    return run(
        c,
        np.zeros((int(h), int(w), 3), np.uint8),
        fake,
        {n: h for n, h in models.items() if n in c.model_names},
    )


def scene(r: Recipe, clips: bool, ends: bool, rubber: bool | None = None) -> FakeBackend:
    """Clips (a class the part looks for) and / or part ends in view; the marks never. ``rubber``: what the
    segmentation sees (default: like the ends)."""
    keep = next((s.params.get("keep_classes") for s in r.pipeline if s.id == "clips"), None) or [0]
    kinds = [keep[0]] * 3 if isinstance(keep[0], str) else r.spec.get("clip_ids", [keep[0]] * 3)
    found = [
        det(400 + 300 * i, 200, 0, k) if isinstance(k, str) else det(400 + 300 * i, 200, int(k), "clip")
        for i, k in enumerate(kinds)
    ]
    tasks = {n: m.task for n, m in r.models.items()}
    return FakeBackend(
        detections={n: found if clips and n == "clip" else [] for n, t in tasks.items() if t == "detect"},
        segments={n: int(ends if rubber is None else rubber) for n, t in tasks.items() if t == "segment"},
        poses={
            n: end_poses((50.0, 200.0), (300.0, 200.0)) if ends else []
            for n, t in tasks.items()
            if t == "pose"
        },
        classes={n: ClassProbs(["NG", "OK"], [0.1, 0.9]) for n, t in tasks.items() if t == "classify"},
    )


@pytest.mark.parametrize("rid", IDS)
def test_every_part_with_nothing_in_view_is_part_not_found(rid: str) -> None:
    r = LIBRARY.recipe(rid)
    res = go(r, scene(r, clips=False, ends=False))
    assert (res.status, res.reason) == ("NG", "PART_NOT_FOUND"), res.decided_by
    assert res.message["ja"] == "製品認識不良" and (res.decided_by or "").startswith(FIRST_CHECK)


@pytest.mark.parametrize("rid", IDS)
def test_only_the_reason_changes(rid: str) -> None:
    """A missing end is never OK by the part's own rules, so the check never changes a status."""
    r = LIBRARY.recipe(rid)
    for clips in (False, True):
        for ends in (False, True):
            new, old = go(r, scene(r, clips, ends)), go(r, scene(r, clips, ends), check=False)
            assert new.status == old.status and new.measurements == old.measurements
            has_ends = any(s.cfg.step == "keypoint_point" for s in compile_recipe(r, REASONS).steps)
            if not ends and has_ends:
                assert old.status == "NG" and new.reason == "PART_NOT_FOUND"
            elif clips or (ends and has_ends):
                assert new.reason == old.reason and new.decided_by == old.decided_by


def test_parts_that_gave_another_reason_before() -> None:
    """The order of these parts' own rules (legacy order) put another reason first: decided deviation."""
    before = {}
    for rid in IDS:
        r = LIBRARY.recipe(rid)
        for name, clips, rubber in (
            ("nothing", False, False),
            ("clips, no ends", True, True),
            ("rubber, no ends", False, True),
        ):
            new = go(r, scene(r, clips, False, rubber))
            old = go(r, scene(r, clips, False, rubber), check=False)
            if new.reason != old.reason:
                before[(rid, name)] = old.reason
    files = {rid.partition("/")[0] for rid, _ in before}
    assert files == CHANGED, before
    assert before[("828XXW0X0P/090P", "nothing")] == "KATABU_NOT_FOUND"
    assert before[("658207LE0A", "nothing")] == "CLIP_NOT_FOUND"


CHANGED = {"828XXW0X0P", "658207LE0A", "808387YA0A", "5819A107", "5902A509", "828387YA1A"}


def test_a_missing_mark_on_a_part_in_view_keeps_its_reason() -> None:
    r = LIBRARY.recipe("828XXW0X0P/090P")
    res = go(r, scene(r, clips=True, ends=False))
    assert res.reason == "KATABU_NOT_FOUND" and res.decided_by == "missing(katabu)"


def test_the_gauge_keeps_its_own_reason() -> None:
    lib = PartLibrary(PARTS, REASONS, builtin=REPO_ROOT / "config" / "builtin_parts")
    ids = [i.id for i in lib.infos() if i.kind == "daily_check"]
    assert ids
    for rid in ids:
        r = lib.recipe(rid)
        res = go(r, FakeBackend(detections={"gauge": []}), size=(6751, 1342))
        assert (res.reason, res.decided_by) == ("GAUGE_NOT_FOUND", "empty(gauge)")


def part(
    *extra: dict[str, Any], verdict: list[dict[str, Any]], start: str | None = None, **end: Any
) -> Recipe:
    models = {
        "clip": {"file": "c.pt", "task": "detect"},
        "kp": {"file": "k.pt", "task": "pose"},
        "seg": {"file": "s.pt", "task": "segment"},
        "cls": {"file": "l.pt", "task": "classify"},
    }
    return recipe(
        [
            {"id": "clips", "step": "detect_yolo", "model": "clip"},
            {"id": "left", "step": "keypoint_point", "model": "kp", **end},
            *extra,
            {"id": "pitch", "step": "pitch_chain", "chain": "clips", "start": start, "mm_per_px": 1.0},
            {"id": "ok", "step": "tolerance_check", "source": "pitch", "spec": [10.0], "tol": [1.0]},
        ],
        [{**v, "msg": {"ja": "x"}} for v in verdict],
        models=models,
    )


TWO = [det(20, 20, 0, "A"), det(30, 20, 0, "A")]


def test_switched_off_end_steps_do_not_count() -> None:
    rules = [{"when": "fail(ok)", "reason": "CLIP_PITCH_NG"}]
    one = FakeBackend(detections={"clip": TWO[:1]}, poses={"kp": []})
    assert go(part(verdict=rules, enabled=False), one).reason == "CLIP_PITCH_NG"
    # an end that the pitch table does not use is no reason either; one that it uses is
    assert go(part(verdict=rules), one).reason == "CLIP_PITCH_NG"
    used = go(part(verdict=rules, start="left"), one)
    assert (used.reason, used.decided_by) == ("PART_NOT_FOUND", FIRST_CHECK + "missing(left)")


def test_ok_and_recheck_keep_their_status_and_step_errors_come_first() -> None:
    nothing = FakeBackend(detections={"clip": []}, poses={"kp": []})
    # a recipe that calls an empty picture OK (e.g. it only looks for a defect) stays OK
    defect = part(verdict=[{"when": "not empty(clips)", "reason": "MARKING_COLOR_MISMATCH"}])
    res = go(defect, nothing)
    assert (res.status, res.reason, res.decided_by) == ("OK", None, None)
    again = part(verdict=[{"when": "empty(clips)", "reason": "CLIP_NOT_FOUND", "status": "RECHECK"}])
    res = go(again, nothing)
    assert (res.status, res.reason) == ("RECHECK", "PART_NOT_FOUND")

    def boom(*a: Any, **kw: Any) -> Any:
        raise RuntimeError("cuda error")

    res = go(again, FakeBackend(detections={"clip": []}, poses={"kp": boom}))
    assert (res.reason, res.decided_by) == ("STEP_ERROR", None)


def test_a_mask_edge_end_counts_like_a_keypoint_end() -> None:
    seg = {"id": "rubber", "step": "segment_presence", "model": "seg"}
    edge = {"id": "edge", "step": "mask_edge_point", "masks": ["rubber"], "chain": "clips", "side": "left"}
    r = part(
        seg, edge, verdict=[{"when": "fail(ok)", "reason": "CLIP_PITCH_NG"}], start="edge", enabled=False
    )
    gone = go(r, FakeBackend(detections={"clip": TWO}, segments={"seg": 0}))
    assert (gone.reason, gone.decided_by) == ("PART_NOT_FOUND", FIRST_CHECK + "missing(edge)")


def test_replay_marks_the_decided_deviation(tmp_path: Path) -> None:
    from datetime import datetime

    from aikensa.imageio import imwrite

    imwrite(tmp_path / "20251202_101500.png", np.zeros((10, 10, 3), np.uint8))
    r = LIBRARY.recipe("828XXW0X0P/090P")
    res = go(r, scene(r, False, False))
    when = datetime(2025, 12, 2, 10, 15)
    legacy = [parity.LegacyRow("x", when, "NG", "KATABU MARKING NOT FOUND", [])]
    s = parity.replay(
        tmp_path, lambda img, leg: ("x", res), legacy, {"KATABU MARKING NOT FOUND": "KATABU_NOT_FOUND"}
    )
    assert s.rows[0].reason_match is False and s.rows[0].decided_deviation == parity.PART_CHECK_DECISION
    assert s.counts()["reason_decided_deviation"] == 1


def test_old_result_database_gets_the_new_column(tmp_path: Path) -> None:
    f = tmp_path / "old.sqlite3"
    store = ResultStore(f)
    store.close()
    db = sqlite3.connect(f)
    db.execute("ALTER TABLE inspections DROP COLUMN decided_by")  # as before 2026-12-15
    db.execute(
        "INSERT INTO inspections (ts, day, station, recipe_id, part_number, status, reason, input_status)"
        " VALUES ('2026-12-01T08:00:00', '2026-12-01', 's', 'A', 'A', 'NG', 'KATABU_NOT_FOUND', 'complete')"
    )
    db.commit()
    db.close()
    for _ in "12":  # also when opened again
        store = ResultStore(f)
        old = store.inspection(1)
        store.close()
        assert old is not None and (old["reason"], old["decided_by"]) == ("KATABU_NOT_FOUND", None)
