"""Annotated result image (kekka): one style for every part, Japanese text, never drawing on the input."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from aikensa.domain.recipe import AnnotateConfig, Recipe
from aikensa.engine import annotate as annotate_mod
from aikensa.engine.annotate import annotate
from aikensa.engine.annotate_style import FONT_FILE, PALETTE, Sizes, TextRenderer
from aikensa.engine.runner import compile_recipe, run
from aikensa.engine.types import Detection
from aikensa.inference.backend import ClassProbs, FakeBackend, ModelHandle

W, H = 1200, 240
K = 0.5  # mm / px


def det(cx: float, cy: float = 120.0, w: float = 20.0, h: float = 30.0) -> Detection:
    return Detection(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2, 0, "CLIP", 0.9, cx, cy)


def part(scale: float = 1.0, result_scale: float = 0.5) -> Recipe:
    return Recipe.model_validate(
        {
            "part_number": "T-100",
            "name": {"ja": "テスト部品", "en": "Test part"},
            "image": {"rect": [0, 0, W, H]},
            "mm_per_px": K,
            "models": {
                "clip": {"file": "c.pt", "task": "detect"},
                "cls": {"file": "h.pt", "task": "classify"},
            },
            "spec": {"pitch": [100.0, 100.0, 100.0, 300.0], "tol": [1.0, 1.0, 1.0, 2.0]},
            "pipeline": [
                {"id": "clips", "step": "detect_yolo", "model": "clip"},
                {
                    "id": "hanire",
                    "step": "crop_classify",
                    "source": "clips",
                    "model": "cls",
                    "classes": {"OK": "OK", "NG": "NG"},
                    "min_confidence": 0.6,
                    "below_confidence": "recheck",
                },
                {"id": "pitch", "step": "pitch_chain", "chain": "clips", "total": True},
                {
                    "id": "pitch_ok",
                    "step": "tolerance_check",
                    "source": "pitch",
                    "spec": "pitch",
                    "tol": "tol",
                },
            ],
            "verdict": [
                {
                    "when": "ng(hanire)",
                    "reason": "CLIP_HALF_INSERTED",
                    "msg": {"ja": "クリップ半入れ不良", "en": "Clip half inserted"},
                },
                {
                    "when": "recheck(hanire)",
                    "reason": "HANIRE_CHECK",
                    "status": "RECHECK",
                    "msg": {"ja": "半入れ確認", "en": "Check half insert"},
                },
                {"when": "fail(pitch_ok)", "reason": "CLIP_PITCH_NG", "msg": {"ja": "クリップピッチ不良"}},
            ],
            "annotate": {"scale": scale, "result_scale": result_scale},
        }
    )


def inspect(xs: list[float], cls: list[ClassProbs] | None = None, **kw: Any) -> tuple[Any, Any, np.ndarray]:
    r = part(**kw)
    c = compile_recipe(r)
    img = np.full((H, W, 3), 128, np.uint8)
    fake = FakeBackend(
        detections={"clip": [det(x) for x in xs]},
        classes={"cls": cls or ClassProbs(["OK", "NG"], [0.98, 0.02])},
    )
    models = {n: ModelHandle(n, Path(f"{n}.pt"), "sha", m.task, False) for n, m in r.models.items()}
    return c, run(c, img, fake, models), img


OK_XS = [150.0, 350.0, 550.0, 750.0]  # 200 px = 100 mm
NG_XS = [150.0, 350.0, 560.0, 750.0]  # P2 105 mm, P3 95 mm


def near(img: np.ndarray, colour: tuple[int, int, int], tol: int = 6) -> int:
    return int(np.all(np.abs(img.astype(int) - np.array(colour)) <= tol, axis=2).sum())


def test_copy_and_size_rules() -> None:
    c, res, img = inspect(OK_XS)
    before = img.copy()
    out = annotate(c, res, img)
    assert np.array_equal(img, before)  # never draws on the input
    assert not np.shares_memory(out, img)
    z = Sizes.for_image(W // 2, H // 2)
    assert out.shape == (H // 2 + z.banner, W // 2, 3) and out.dtype == np.uint8
    c1, res1, img1 = inspect(OK_XS, result_scale=1.0)
    out1 = annotate(c1, res1, img1)
    assert out1.shape == (H + Sizes.for_image(W, H).banner, W, 3)
    assert not np.shares_memory(out1, img1)


def test_ok_and_ng_use_the_shared_palette() -> None:
    c, ok, img = inspect(OK_XS)
    out = annotate(c, ok, img)
    banner = Sizes.for_image(W // 2, H // 2).banner
    assert ok.status == "OK"
    assert near(out[:banner], PALETTE.ok) > 100 and near(out, PALETTE.ng, 0) == 0  # OK chip, nothing NG

    c, ng, img = inspect(NG_XS)
    out = annotate(c, ng, img)
    assert ng.status == "NG" and ng.reason == "CLIP_PITCH_NG"
    assert near(out[:banner], PALETTE.ng) > 100  # NG chip
    assert near(out[banner:], PALETTE.ng) > 100  # the two failed pitches (lines + filled labels)
    assert near(out[banner:], PALETTE.ok) > 50  # P1 still passes


def test_ng_item_box_and_recheck() -> None:
    probs = [ClassProbs(["OK", "NG"], p) for p in ([0.98, 0.02], [0.05, 0.95], [0.97, 0.03], [0.5, 0.5])]
    c, res, img = inspect(OK_XS, probs)
    assert res.status == "NG" and res.reason == "CLIP_HALF_INSERTED"
    out = annotate(c, res, img)
    body = out[Sizes.for_image(W // 2, H // 2).banner :]
    s = 0.5
    ng_box = body[: int(140 * s), int(330 * s) : int(370 * s)]  # second clip, around and below it
    assert near(ng_box, PALETTE.ng) > 20
    recheck_box = body[: int(140 * s), int(735 * s) : int(765 * s)]  # fourth clip: uncertain -> dashed amber
    assert near(recheck_box, PALETTE.recheck) > 10


def test_japanese_text_renders() -> None:
    t = TextRenderer()
    assert FONT_FILE.is_file() and t.japanese
    a = np.zeros((60, 400, 3), np.uint8)
    b = np.zeros((60, 400, 3), np.uint8)
    t.draw(a, 2, 2, "クリップ半入れ不良", 32, (255, 255, 255))
    t.draw(b, 2, 2, "?????????", 32, (255, 255, 255))
    assert (a > 0).sum() > 500 and not np.array_equal(a, b)
    w, h = t.size("クリップ半入れ不良", 32)
    assert w > 200 and t.size("P1 85.0", 32)[1] == h  # one line height per size


def test_without_the_font_falls_back_to_english(monkeypatch: pytest.MonkeyPatch) -> None:
    plain = TextRenderer(Path("no-such-font.ttf"))
    assert not plain.japanese
    monkeypatch.setattr(annotate_mod, "text_renderer", lambda: plain)
    c, res, img = inspect(NG_XS)
    out = annotate(c, res, img)
    assert out.shape[1] == W // 2 and near(out, PALETTE.ng) > 100


def test_sizes_follow_the_image_and_scale() -> None:
    small, big = Sizes.for_image(1300, 300), Sizes.for_image(2600, 600)
    assert big.font > small.font and big.banner > small.banner
    assert Sizes.for_image(1300, 300, 1.5).font > small.font
    thin = Sizes.for_image(3264, 216)  # long thin parts: limited by the height
    assert thin.banner < 216 and thin.font < 216 / 4


def test_recipes_cannot_choose_colours() -> None:
    assert set(AnnotateConfig.model_fields) == {"scale", "labels", "result_scale"}


def test_long_thin_part_gets_readable_text() -> None:
    """A 15:1 strip: the text is sized by the width (readable when shown full width), labels go in lanes."""
    c, res, img = inspect(NG_XS)
    strip = np.ascontiguousarray(np.tile(img, (1, 6, 1))[:, : W * 6])  # 7200 x 240 -> 3600 x 120 at 0.5
    out = annotate(c, res, strip)
    z = Sizes.for_width(W * 3)
    assert z.unit > Sizes.for_image(W * 3, H // 2).unit * 1.2
    assert out.shape[1] == W * 3 and out.shape[0] > H // 2 + z.banner  # banner + lane + part + lane
    assert near(out[: z.banner], PALETTE.ng) > 100
