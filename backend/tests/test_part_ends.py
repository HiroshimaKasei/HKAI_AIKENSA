"""Part ends from the segmentation mask (legacy 658217UA0A / UJ0A find_edge_point_mask) or from end keypoints,
chosen in クリップ構成 (op ``ends``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from aikensa.core.paths import AppPaths
from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import load_part_file
from aikensa.engine import clip_chain as cc
from aikensa.engine.regions import Region, cut
from aikensa.engine.steps import window_mask
from aikensa.inference.backend import FakeBackend, MaskInstance, PoseInstance

from .test_recipe_engine import det, run_recipe

REPO_ROOT = Path(__file__).resolve().parents[2]
JC2D = REPO_ROOT / "backend" / "tests" / "fixtures" / "library" / "NISSAN" / "M_JC2D" / "6582X7UX0A.yaml"
NAMES = {0: "CLIPORANGE", 1: "CLIPWHITE", 2: "HOLE"}
W, H = 2644, 512


@pytest.fixture
def env(tmp_path: Path) -> tuple[Path, AppPaths, Any]:
    return (
        tmp_path,
        AppPaths(home=tmp_path, data_dir=tmp_path / "data"),
        load_reasons(REPO_ROOT / "config" / "reasons.yaml"),
    )


def _copy(tmp: Path) -> Path:
    f = tmp / "6582X7UX0A.yaml"
    f.write_bytes(JC2D.read_bytes())
    return f


def _edit(
    f: Path, ops: list[dict[str, Any]], reasons: Any, paths: AppPaths, variant: str = "UA0A_LH"
) -> cc.Draft:
    d = cc.start_draft(load_part_file(f), variant, False, NAMES)
    cc.apply_ops(d, ops)
    cc.save(d, reasons, paths)
    return d


def legacy_edge(
    mask: np.ndarray, center: tuple[float, float], direction: str, y_off: int = 0
) -> tuple[float, float]:
    """P658217UA0A.py find_edge_point_mask (Xoffsetval 0), copied for the parity check."""
    x, y = center
    if direction == "left":
        while x >= 0:
            if mask[int(y + y_off), int(x)] == 0:
                return x, y
            x -= 1
        return 0, y
    while x < mask.shape[1]:
        if mask[int(y + y_off), int(x)] == 0:
            return x, y
        x += 1
    return mask.shape[1] - 1, y


def legacy_mask(polys_left: list[np.ndarray], polys_right: list[np.ndarray]) -> np.ndarray:
    """create_masks on the padded strips (int corners), pad removed, placed at x 256-768 / w-768..w-256."""
    full = np.zeros((H, W), np.uint8)
    for polys, x0 in ((polys_left, 256), (polys_right, W - 768)):
        canvas = np.zeros((H + 1024, 512 + 1024), np.uint8)
        import cv2

        for p in polys:
            cv2.fillPoly(canvas, [p.astype(np.int32)], 255)
        full[:, x0 : x0 + 512] = canvas[512:-512, 512:-512]
    return full


def _blob(x0: float, x1: float, y0: float, y1: float, strip_x: int) -> np.ndarray:
    """A strip mask outline (part-image px) in the padded strip's px (as the model returns it)."""
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return np.array([(x - strip_x + 512, y + 512) for x, y in pts], np.float64)


def test_window_mask_cuts_the_padding_off() -> None:
    img = np.zeros((H, W, 3), np.uint8)
    region = Region(rect=(256, 0, 512, 512), pad=512)
    r = cut(img, region)
    # a mask that also covers the white padding on the left: only the window part is kept
    poly = np.array([(0, 0), (900, 0), (900, 1535), (0, 1535)], np.float64)
    m = window_mask((H, W), r, 512, [poly])
    assert m[:, :256].max() == 0 and m[:, 256 : 256 + 388].min() == 255 and m[:, 256 + 389 :].max() == 0


@pytest.mark.parametrize("y_off", [0, -80])
def test_mask_ends_match_the_legacy_scan(env: tuple[Path, AppPaths, Any], y_off: int) -> None:
    tmp, paths, reasons = env
    f = _copy(tmp)
    _edit(f, [{"op": "ends", "method": "mask", "y_offset": y_off}], reasons, paths)
    rec = load_part_file(f).resolve("UA0A_LH")
    k = rec.mm_per_px
    xs = [400.37]
    for p in rec.spec["pitch"][1:4]:
        xs.append(xs[-1] + p / k + 0.4)
    clips = [det(x, 300.5 + i, 0, "CLIPORANGE") for i, x in enumerate(xs)]
    hole = det(1200.0, 250.0, 2, "HOLE")
    left = [_blob(300.2, 610.0, 150.0, 450.0, 256)]
    right = [_blob(1880.0, xs[-1] + 15 / k + 0.6, 150.0, 450.0, W - 768)]
    outs = iter([left, right])

    def seg(img: np.ndarray, **kw: Any) -> list[MaskInstance]:
        return [MaskInstance(p, 0.9) for p in next(outs)]

    fake = FakeBackend(
        detections={"clip": [*clips, hole]}, segments={"end_seg": seg}, classes={"hanire": _ok()}
    )
    res = run_recipe(rec, fake, np.zeros((H, W, 3), np.uint8))
    assert "end_kp" not in {c["model"] for c in fake.calls}  # the keypoint steps are switched off

    mask = legacy_mask(left, right)
    le = legacy_edge(mask, (clips[0].cx, clips[0].cy), "left", y_off)
    re_ = legacy_edge(mask, (clips[-1].cx, clips[-1].cy), "right", y_off)
    l_out = next(t for t in res.trace if t.id == "l_edge").output
    r_out = next(t for t in res.trace if t.id == "r_edge").output
    assert (l_out["point"]["x"], l_out["point"]["y"]) == pytest.approx(le)
    assert (r_out["point"]["x"], r_out["point"]["y"]) == pytest.approx(re_)
    first = abs(clips[0].cx - le[0]) * k
    assert res.measurements["values"][0] == round(first, 1)


def _ok() -> Any:
    from aikensa.inference.backend import ClassProbs

    return ClassProbs(["NG", "OK"], [0.1, 0.9])


def test_switch_between_keypoint_and_mask_ends(env: tuple[Path, AppPaths, Any]) -> None:
    tmp, paths, reasons = env
    f = _copy(tmp)
    before = load_part_file(f)
    ch = cc.describe(before.resolve("UA0A_LH"), NAMES)
    assert ch is not None and ch.ends is not None
    assert (ch.ends.method, ch.ends.keypoint, ch.ends.edge) == ("keypoint", ("l_end", "r_end"), None)
    assert ch.ends.mask_steps == ["seg_l", "seg_r"]

    # legacy: UA0A scans at the clip centre, UJ0A 80 px higher; the method is shared by every variant
    _edit(f, [{"op": "ends", "method": "mask"}], reasons, paths)
    for v in ("UJ0A_LH", "UJ0A_RH"):
        _edit(f, [{"op": "ends", "method": "mask", "y_offset": -80}], reasons, paths, v)
    pf = load_part_file(f)
    for v in pf.variants:
        rec = pf.resolve(v)
        e = cc.describe(rec, NAMES).ends  # type: ignore[union-attr]
        want = -80 if v.startswith("UJ0A") else 0
        assert e is not None and (e.method, e.edge, e.y_offset) == ("mask", ("l_edge", "r_edge"), want)
        steps = {s.id: s for s in rec.pipeline}
        assert not steps["l_end"].enabled and not steps["r_end"].enabled
        assert (
            steps["l_edge"].params["masks"] == ["seg_l", "seg_r"]
            and steps["r_edge"].params["side"] == "right"
        )
        assert steps["l_edge"].params.get("center", "float") == "float"  # the pitch's end_center

    _edit(f, [{"op": "ends", "method": "mask", "y_offset": 0}], reasons, paths, "UJ0A_RH")
    pf = load_part_file(f)
    assert cc.describe(pf.resolve("UJ0A_RH"), NAMES).ends.y_offset == 0  # type: ignore[union-attr]
    assert cc.describe(pf.resolve("UJ0A_LH"), NAMES).ends.y_offset == -80  # type: ignore[union-attr]

    _edit(f, [{"op": "ends", "method": "keypoint"}], reasons, paths)
    rec = load_part_file(f).resolve("UA0A_RH")
    e = cc.describe(rec, NAMES).ends  # type: ignore[union-attr]
    assert e is not None and e.method == "keypoint" and e.edge == ("l_edge", "r_edge")
    steps = {s.id: s for s in rec.pipeline}
    assert steps["l_end"].enabled and not steps["l_edge"].enabled  # the mask steps stay, switched off

    with pytest.raises(cc.ChainError, match="method"):
        _edit(f, [{"op": "ends", "method": "laser"}], reasons, paths)


def test_keypoint_ends_still_work(env: tuple[Path, AppPaths, Any]) -> None:
    rec = load_part_file(JC2D).resolve("UA0A_LH")
    pose = [PoseInstance(det(100.0, 300.0, 0, "TIP"), np.array([[100.0, 300.0, 0.9]]))]
    fake = FakeBackend(detections={"clip": [det(400.0, 300.0, 0, "CLIPORANGE")]}, segments={"end_seg": 1},
                       poses={"end_kp": pose}, classes={"hanire": _ok()})  # fmt: skip
    res = run_recipe(rec, fake, np.zeros((H, W, 3), np.uint8))
    assert next(t for t in res.trace if t.id == "l_end").output["point"]["x"] == pytest.approx(356.0)
