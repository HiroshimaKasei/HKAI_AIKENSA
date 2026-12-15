"""Part file value edits (crop, rotation, windows, mm per px, 備考): only the edited text changes."""

from __future__ import annotations

import difflib
from pathlib import Path

import pytest

from aikensa.core.paths import AppPaths
from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import load_part_file
from aikensa.engine.part_edit import PartEditError, set_values, undo_last, value_text, where_written

REPO_ROOT = Path(__file__).resolve().parents[2]
PARTS = REPO_ROOT / "backend" / "tests" / "fixtures" / "library"


@pytest.fixture
def env(tmp_path: Path) -> tuple[Path, AppPaths, object]:
    return (
        tmp_path,
        AppPaths(home=tmp_path, data_dir=tmp_path / "data"),
        load_reasons(REPO_ROOT / "config" / "reasons.yaml"),
    )


def _copy(src: Path, dst: Path) -> Path:
    dst.write_bytes(src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))  # a Windows checkout
    return dst


def _diff(before: str, after: str) -> list[str]:
    lines = difflib.ndiff(before.split("\n"), after.split("\n"))
    return [x for x in lines if x[:2] in ("+ ", "- ")]


def test_crop_window_scale_note_in_a_variant_file(env: tuple[Path, AppPaths, object]) -> None:
    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_J42U" / "828387YA6A.yaml", tmp / "828387YA6A.yaml")
    before = f.read_text(encoding="utf-8")
    pf = load_part_file(f)
    # the crop is shared by RH and LH (base); the 型部 window of LH is LH's own
    assert where_written(pf, "RH", ("image", "rect")) == ["RH", "LH"]
    assert where_written(pf, "LH", ("steps", "katabu_det", "roi", "rect")) == ["LH"]
    assert where_written(pf, "RH", ("steps", "katabu_det", "roi", "rect")) == ["RH"]
    assert where_written(pf, "RH", ("image", "rect"), variant_only=True) == ["RH"]
    backup = set_values(
        pf,
        "LH",
        {
            ("image", "rect"): [120, 1780, 6520, 440],
            ("image", "rotation"): 0.35,
            ("mm_per_px",): 0.1601,
            ("steps", "katabu_det", "roi", "rect"): [570, 60, 480, 250],
            ("steps", "clips_raw", "note"): '白クリップ: 照明で "黄色" に見える',
        },
        reasons,
        paths,
    )
    assert backup is not None and backup.is_file()
    after = f.read_text(encoding="utf-8")
    pf = load_part_file(f)
    rh, lh = pf.resolve("RH"), pf.resolve("LH")
    assert rh.image.rect == lh.image.rect == (120, 1780, 6520, 440)
    assert rh.image.rotation == lh.image.rotation == 0.35 and rh.mm_per_px == 0.1601
    win = {r.id: next(s for s in r.pipeline if s.id == "katabu_det").params["roi"]["rect"] for r in (rh, lh)}
    assert win == {"828387YA6A/RH": [5350, 70, 480, 240], "828387YA6A/LH": [570, 60, 480, 250]}
    note = next(s for s in lh.pipeline if s.id == "clips_raw").note
    assert (
        note
        == next(s for s in rh.pipeline if s.id == "clips_raw").note
        == '白クリップ: 照明で "黄色" に見える'
    )
    # only those lines changed (+ rotation and note inserted as one line each), comments kept
    assert len(after.split("\n")) == len(before.split("\n")) + 2
    changed = _diff(before, after)
    assert len(changed) == 2 * 3 + 2, changed  # rect, mm/px, window replaced; rotation, note added
    assert "# 0 CLIPBROWN 1 CLIPWHITE 2 HOLE" in after
    raw = f.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")  # line endings kept
    # a note is changed and removed in place; nothing to change -> None
    set_values(pf, "RH", {("steps", "clips_raw", "note"): "short"}, reasons, paths)
    pf = load_part_file(f)
    assert next(s for s in pf.resolve("LH").pipeline if s.id == "clips_raw").note == "short"
    assert set_values(pf, "RH", {("steps", "clips_raw", "note"): "short"}, reasons, paths) is None
    set_values(pf, "RH", {("steps", "clips_raw", "note"): None, ("image", "rotation"): None}, reasons, paths)
    pf = load_part_file(f)
    assert next(s for s in pf.resolve("LH").pipeline if s.id == "clips_raw").note is None
    assert pf.resolve("RH").image.rotation == 0
    # a crop for one variant only goes into its patch
    set_values(pf, "RH", {("image", "rect"): [100, 1780, 6520, 440]}, reasons, paths, variant_only=True)
    pf = load_part_file(f)
    assert pf.resolve("RH").image.rect == (100, 1780, 6520, 440)
    assert pf.resolve("LH").image.rect == (120, 1780, 6520, 440)
    # every save can be undone, newest first
    for _ in range(4):
        undo_last(load_part_file(f), reasons, paths)
    assert f.read_text(encoding="utf-8") == before


def test_warp_matrix_block_list_and_flow_image(env: tuple[Path, AppPaths, object]) -> None:
    tmp, paths, reasons = env
    f = _copy(PARTS / "MMC" / "M_5A45" / "5819A107.yaml", tmp / "5819A107.yaml")  # warp as a block list
    pf = load_part_file(f)
    v = pf.variants[0] if pf.variants else None
    warp = [[0.98, 0.0, -293.5], [0.0, 0.9984, -2068.25], [-5.2071544710080625e-06, 0.0, 1.0]]
    set_values(pf, v, {("image", "warp"): warp}, reasons, paths)
    pf = load_part_file(f)
    got = pf.resolve(v).image.warp
    assert got == warp  # full precision kept (an exponent number stays a number)
    assert value_text(1e-06) == "1.0e-06" and value_text(2) == "2" and value_text("a'b") == '"a\'b"'
    # a list cannot take a value of another form
    with pytest.raises(PartEditError):
        set_values(pf, v, {("image", "warp"): 3.0}, reasons, paths)


def test_remove_step_clears_the_patches_of_every_variant() -> None:
    """A step patched in several variants (flow and block style): every patch goes, a `steps:` left empty
    too, the other patched steps stay."""
    from aikensa.engine.part_edit import remove_step

    text = "\n".join(
        [
            "pipeline:",
            "  - { id: a, step: x }",
            "  - { id: b, step: y }",
            "variants:",
            "  L: { steps: { b: { enabled: false } } }",
            "  R:",
            "    side: RH",
            "    steps:",
            "      a: { conf: 0.6 }",
            "      b: { enabled: false }",
            "  S:",
            "    steps:",
            "      b: { conf: 0.2 }",
            "    side: LH",
            "",
        ]
    )
    out = remove_step(text, "b")
    import yaml

    doc = yaml.safe_load(out)
    assert [s["id"] for s in doc["pipeline"]] == ["a"]
    assert doc["variants"]["L"] == {}
    assert doc["variants"]["R"] == {"side": "RH", "steps": {"a": {"conf": 0.6}}}
    assert doc["variants"]["S"] == {"side": "LH"}


def test_remove_a_check_patched_in_several_variants(env: tuple[Path, AppPaths, object]) -> None:
    """クリップ構成: a check whose clips were chosen per variant (この品番だけ) in several variants can be
    removed (before: only the first variant's patch went and the file would not load)."""
    from aikensa.engine import clip_chain as cc

    tmp, paths, reasons = env
    f = _copy(PARTS / "NISSAN" / "M_JC2D" / "6582X7UX0A.yaml", tmp / "6582X7UX0A.yaml")
    names = {0: "CLIPORANGE", 1: "CLIPWHITE", 2: "HOLE"}

    def edit(v: str, ops: list[dict[str, object]], only: bool) -> None:
        d = cc.start_draft(load_part_file(f), v, only, names)
        cc.apply_ops(d, ops)
        cc.save(d, reasons, paths)

    add = {"op": "add_check", "id": "flip", "model": "hanire", "classes": {"OK": "OK", "NG": "NG"},
           "reason": "CLIP_HALF_INSERTED"}  # fmt: skip
    edit("UA0A_LH", [add], False)
    for v, clips in (("UA0A_RH", [1, 2]), ("UJ0A_LH", [2, 3]), ("UJ0A_RH", [4])):
        edit(v, [{"op": "positions", "check": "flip", "clips": clips}], True)
    patched = [
        v for v, p in load_part_file(f).raw["variants"].items() if "flip" in ((p or {}).get("steps") or {})
    ]
    assert len(patched) >= 2
    edit("UA0A_LH", [{"op": "remove_check", "check": "flip"}], False)
    pf = load_part_file(f)
    for v in pf.variants:
        rec = pf.resolve(v)
        assert not any(s.id == "flip" for s in rec.pipeline)
        assert "flip" not in ((pf.raw["variants"][v] or {}).get("steps") or {})
