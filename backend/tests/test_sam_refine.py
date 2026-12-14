"""Two-step gauge detection: YOLO finds the gauge, SAM 2 outlines it (step ``sam_refine``), the length is
measured on the outline. SAM is faked: it returns the bright pixels inside the prompt box, like a SAM that
segments the gauge well."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
import yaml

from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import PartFile, Recipe
from aikensa.engine.runner import compile_recipe
from aikensa.engine.types import Detection
from aikensa.inference.backend import FakeBackend
from aikensa.inference.sam import arch_from_name, arch_from_state_dict, sam_info

from .conftest import REPO_ROOT
from .test_recipe_engine import run_recipe

GAUGE = (
    REPO_ROOT / "backend" / "tests" / "fixtures" / "library" / "DAILY_CHECK" / "GAUGE" / "GAUGE_100MM.yaml"
)


def gauge_recipe(**refine: Any) -> Recipe:
    """The 日常点検 gauge with the SAM step: detect → gauge (window) → count → refine → length."""
    raw = yaml.safe_load(GAUGE.read_text(encoding="utf-8"))
    raw = copy.deepcopy(raw)
    raw["models"]["sam"] = {"alias": "DAILY_CHECK/sam@current", "task": "sam"}
    pipe = raw["pipeline"]
    i = next(n for n, s in enumerate(pipe) if s["id"] == "count")
    pipe.insert(i + 1, {"id": "refine", "step": "sam_refine", "source": "gauge", "model": "sam", **refine})
    next(s for s in pipe if s["id"] == "length")["source"] = "refine"
    raw["verdict"].insert(2, {"when": "empty(refine)", "reason": "GAUGE_OUTLINE_NG"})
    r = PartFile(raw=raw, file_id="GAUGE_100MM", path=None).resolve("2_SEAM")
    compile_recipe(r, load_reasons(REPO_ROOT / "config" / "reasons.yaml"))
    return r


def scene(r: Recipe, length_px: int, angle: float = 0.0) -> tuple[np.ndarray, float, float]:
    """The shared crop with a white gauge (length_px x 60 px) in 2_SEAM's window; returns image and centre."""
    assert r.image.rect is not None
    img = np.zeros((r.image.rect[3], r.image.rect[2], 3), np.uint8)
    cx, cy = 2100 + 900.0, 600.0
    # fillPoly fills both edge pixels: corners one pixel inside give a gauge of length_px pixels
    pts = cv2.boxPoints(((cx, cy), (length_px - 1, 59), angle))
    cv2.fillPoly(img, [np.round(pts - 0.5).astype(np.int32)], (255, 255, 255))
    return img, cx, cy


def yolo(cx: float, cy: float, w: float, h: float = 60.0) -> Detection:
    return Detection(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2, 0, "MARKING", 0.9, cx, cy)


def fake_sam(image: np.ndarray, boxes: list[tuple[float, float, float, float]]) -> list[np.ndarray | None]:
    out = []
    for x1, y1, x2, y2 in boxes:
        m = np.zeros(image.shape[:2], bool)
        sl = (slice(max(0, int(y1)), int(np.ceil(y2))), slice(max(0, int(x1)), int(np.ceil(x2))))
        m[sl] = image[sl][..., 0] > 127
        out.append(m)
    return out


def test_sam_measures_the_gauge_the_yolo_box_cut_short() -> None:
    r = gauge_recipe()
    k = r.mm_per_px
    n = round(100.0 / k)  # a gauge of exactly 100 mm in whole pixels
    img, cx, cy = scene(r, n)
    box = yolo(cx, cy, n - 24)  # the YOLO box misses 12 px (≈ 1.9 mm) at each end
    fb = FakeBackend(detections={"gauge": [box]}, masks={"sam": fake_sam})
    res = run_recipe(r, fb, img)
    assert res.status == "OK", res.reason
    assert res.measurements["values"] == [round(n * k, 2)]
    call = next(c for c in fb.calls if c["method"] == "segment_boxes")
    h, w = call["shape"][:2]
    assert w < img.shape[1] / 3 and h < img.shape[0]  # SAM sees a crop around the gauge, not the whole band
    (bx1, _, bx2, _) = call["boxes"][0]
    assert bx2 - bx1 > n  # the prompt box was enlarged past the gauge's ends

    # without the margin SAM only sees what YOLO saw: too short
    short = run_recipe(
        gauge_recipe(margin=0, margin_px=0),
        FakeBackend(detections={"gauge": [box]}, masks={"sam": fake_sam}),
        img,
    )
    assert short.reason == "GAUGE_LENGTH_NG"


def test_tilted_gauge_rotated_and_box() -> None:
    r = gauge_recipe()
    k = r.mm_per_px
    n = round(100.0 / k)
    img, cx, cy = scene(r, n, angle=3.0)
    box = yolo(cx, cy, n * 0.98, 60 + n * 0.05)
    rot = run_recipe(r, FakeBackend(detections={"gauge": [box]}, masks={"sam": fake_sam}), img)
    assert rot.status == "OK" and abs(rot.measurements["values"][0] - n * k) < 0.3
    upright = run_recipe(
        gauge_recipe(measure="box"), FakeBackend(detections={"gauge": [box]}, masks={"sam": fake_sam}), img
    )
    assert upright.measurements["values"][0] > rot.measurements["values"][0]  # the upright box is wider


def test_border_outline_and_rectangle_are_kept_and_drawn() -> None:
    """The result image shows what SAM was given (the border) and what was measured (outline, rectangle)."""
    from aikensa.engine.annotate import annotate
    from aikensa.engine.annotate_style import PALETTE

    r = gauge_recipe(margin=0.1, margin_px=8)
    n = round(100.0 / r.mm_per_px)
    img, cx, cy = scene(r, n, angle=3.0)
    box = yolo(cx, cy, n - 24, 120)
    res = run_recipe(r, FakeBackend(detections={"gauge": [box]}, masks={"sam": fake_sam}), img)
    (sh,) = res.outputs["refine"].sam
    mx = (n - 24) * 0.1 + 8
    assert sh.used  # the border = the YOLO box made larger by the margins
    assert sh.prompt[0] == pytest.approx(box.x1 - mx) and sh.prompt[2] == pytest.approx(box.x2 + mx)
    assert len(sh.rect) == 4 and len(sh.outline) >= 4
    sides = [float(np.hypot(*np.subtract(sh.rect[i], sh.rect[i - 1]))) for i in range(4)]
    measured_px = res.measurements["values"][0] / r.mm_per_px
    assert max(sides) == pytest.approx(measured_px, abs=0.1)  # the drawn rectangle is what was measured
    out = annotate(compile_recipe(r), res, img)
    assert np.all(out == PALETTE.sam, axis=2).any()  # the border / outline colour is drawn

    def everything(image: np.ndarray, boxes: list[Any]) -> list[np.ndarray]:
        return [np.ones(image.shape[:2], bool) for _ in boxes]

    bad = run_recipe(r, FakeBackend(detections={"gauge": [box]}, masks={"sam": everything}), img)
    assert [s.used for s in bad.outputs["refine"].sam] == [False]  # drawn as "not used"


def test_no_outline_is_ng_never_the_yolo_box() -> None:
    r = gauge_recipe()
    n = round(100.0 / r.mm_per_px)
    img, cx, cy = scene(r, n)
    box = yolo(cx, cy, n)

    def nothing(image: np.ndarray, boxes: list[Any]) -> list[None]:
        return [None for _ in boxes]

    def everything(image: np.ndarray, boxes: list[Any]) -> list[np.ndarray]:
        return [np.ones(image.shape[:2], bool) for _ in boxes]  # SAM outlined the background

    for sam in (nothing, everything):
        res = run_recipe(r, FakeBackend(detections={"gauge": [box]}, masks={"sam": sam}), img)
        assert res.status == "NG" and res.reason == "GAUGE_OUTLINE_NG"
    assert (
        run_recipe(r, FakeBackend(detections={"gauge": []}, masks={"sam": nothing}), img).reason
        == "GAUGE_NOT_FOUND"
    )


def test_the_model_must_be_a_sam_model() -> None:
    r = gauge_recipe(model="gauge")  # the YOLO model in the SAM slot
    n = round(100.0 / r.mm_per_px)
    img, cx, cy = scene(r, n)
    res = run_recipe(r, FakeBackend(detections={"gauge": [yolo(cx, cy, n)]}, masks={"gauge": fake_sam}), img)
    assert res.status == "NG" and res.reason == "STEP_ERROR"


# ------------------------------------------------------------------------------------------------
# SAM checkpoints
# ------------------------------------------------------------------------------------------------
def sam2_state(embed: int, blocks: int) -> dict[str, Any]:
    import torch

    sd: dict[str, Any] = {"image_encoder.trunk.patch_embed.proj.weight": torch.zeros(embed, 3, 1, 1)}
    for b in range(blocks):
        sd[f"image_encoder.trunk.blocks.{b}.norm1.weight"] = torch.zeros(1)
    sd["sam_mask_decoder.iou_token.weight"] = torch.zeros(1)
    return sd


def test_sam_architecture_by_name_and_weights(tmp_path: Path) -> None:
    import torch

    assert arch_from_name("0a1b2c3d4e5f-sam2_t.pt") == "sam2_t.pt"
    assert arch_from_name("x-sam2.1_b.pt") == "sam2.1_b.pt"
    assert arch_from_name("gauge.pt") is None
    assert arch_from_state_dict(sam2_state(96, 12)) == "sam2_t.pt"
    assert arch_from_state_dict(sam2_state(112, 24)) == "sam2_b.pt"
    assert arch_from_state_dict(sam2_state(100, 12)) is None
    assert arch_from_state_dict({"model.0.conv.weight": torch.zeros(1)}) is None

    from aikensa.inference.checkpoint import checkpoint_info

    nested = tmp_path / "my_gauge_sam.pt"  # an upload under its own name: known by its weights
    torch.save({"model": sam2_state(96, 12)}, nested)
    flat = tmp_path / "other.pt"
    torch.save(sam2_state(112, 24), flat)
    for p in (nested, flat):
        info = checkpoint_info(p)
        assert info["task"] == "sam" and info["names"] == {} and not info["blocking"]
    assert sam_info(tmp_path / "missing_sam2_t.pt") is not None  # by name alone (ultralytics reads the name)
    junk = tmp_path / "junk.pt"
    torch.save({"model": {"a": torch.zeros(1)}}, junk)
    with pytest.raises(Exception, match="not a model"):
        checkpoint_info(junk)
