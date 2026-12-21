"""Recipe engine: schema, compiler, steps (legacy-parity formulas), cascades, verdicts, registry, parity, API.

Models are replaced by FakeBackend, so the logic is tested exactly; real-model parity runs with
``aikensa parts replay`` on the legacy sample images (see docs/LEGACY_NOTES.md).
"""

from __future__ import annotations

import base64
import itertools
import math
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml

from aikensa.core.paths import AppPaths
from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import LocalizedText, PartFile, Recipe, load_part_file
from aikensa.engine.annotate import annotate
from aikensa.engine.library import Inspector, PartLibrary
from aikensa.engine.regions import Region, cut, square_crop
from aikensa.engine.runner import RecipeError, compile_recipe, run
from aikensa.engine.types import Detection
from aikensa.imageio import imwrite
from aikensa.inference.backend import ClassProbs, FakeBackend, ModelHandle, PoseInstance
from aikensa.inference.registry import ModelRegistry

from .conftest import REPO_ROOT

PARTS = REPO_ROOT / "backend" / "tests" / "fixtures" / "library"
# Parts no longer in production whose recipes stay as legacy-parity references (KENGEN, removed 2026-12-09)
FIXTURE_PARTS = Path(__file__).parent / "fixtures" / "parts"
CTR_NAMES = {0: "WHITECLIP", 1: "BROWNCLIP", 2: "YELLOWCLIP", 3: "ORANGECLIP", 4: "HOLE"}


def det(
    cx: float, cy: float, cls: int, name: str, w: float = 24.0, h: float = 36.0, conf: float = 0.9
) -> Detection:
    x1, y1 = cx - w / 2, cy - h / 2
    return Detection(x1, y1, x1 + w, y1 + h, cls, name, conf, x1 + w / 2, y1 + h / 2)


def handles(recipe: Recipe) -> dict[str, ModelHandle]:
    return {
        n: ModelHandle(n, Path(f"{n}.pt"), f"sha-{n}", m.task, m.swap_rb) for n, m in recipe.models.items()
    }


def run_recipe(recipe: Recipe, fake: FakeBackend, image: np.ndarray | None = None) -> Any:
    c = compile_recipe(recipe)
    img = image if image is not None else np.zeros((1342, 5672, 3), np.uint8)
    return run(c, img, fake, {n: h for n, h in handles(recipe).items() if n in c.model_names})


def legacy_dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)  # legacy calclength


# ------------------------------------------------------------------------------------------------
# Library / schema / compiler
# ------------------------------------------------------------------------------------------------
def test_all_shipped_recipes_compile() -> None:
    infos = PartLibrary(PARTS, load_reasons(REPO_ROOT / "config" / "reasons.yaml")).infos()
    assert {i.id for i in infos} >= {
        "828XXW0X0P_CLIPSOUNYUUKI/090P", "828XXW0X0P_CLIPSOUNYUUKI/040P",
        "828387YA6A/RH", "828387YA6A/LH", "808387UA1A",
    }  # fmt: skip
    bad = [f"{i.id}: {i.error}" for i in infos if not i.valid]
    assert not bad, bad


def test_variant_merge_and_step_patches() -> None:
    pf = load_part_file(PARTS / "NISSAN" / "M_J42U" / "828387YA6A.yaml")
    lh = pf.resolve("LH")
    steps = {s.id: s.params for s in lh.pipeline}
    assert lh.part_number == "828397YA6A" and lh.id == "828387YA6A/LH"
    assert steps["end"]["roi"] == {"strip": "right", "px": 1260}
    assert steps["pitch"]["start"] is None and steps["pitch"]["end"] == "end"
    assert lh.legacy is not None and lh.legacy.widget == 42 and lh.legacy.app == "AIKENSA7GO"
    with pytest.raises(KeyError):
        pf.resolve(None)
    with pytest.raises(KeyError):
        pf.resolve("XX")
    bad = PartFile(raw={**pf.raw, "variants": {"Z": {"steps": {"nope": {"a": 1}}}}}, file_id="x")
    with pytest.raises(ValueError, match="unknown steps"):
        bad.resolve("Z")


BASE: dict[str, Any] = {
    "part_number": "T1",
    "name": {"ja": "テスト"},
    "image": {"rect": [0, 0, 100, 50]},
    "mm_per_px": 0.1,
    "models": {"clip": {"file": "clip.pt", "task": "detect"}, "cls": {"file": "c.pt", "task": "classify"}},
    "spec": {"pitch": [10.0, 10.0], "tol": [1.0, 1.0]},
}


def recipe(pipeline: list[dict[str, Any]], verdict: list[dict[str, Any]] | None = None, **kw: Any) -> Recipe:
    return Recipe.model_validate({**BASE, "pipeline": pipeline, "verdict": verdict or [], **kw})


def test_compiler_reports_every_problem() -> None:
    r = recipe(
        [
            {"id": "a", "step": "detect_yolo", "model": "nomodel"},
            {"id": "b", "step": "filter_sort", "source": "zzz"},
            {"id": "c", "step": "nosuchstep"},
            {"id": "d", "step": "tolerance_check", "source": "b", "spec": "missing_spec", "tol": "tol"},
            {"id": "e", "step": "detect_yolo", "model": "clip", "conf": 7},
            {
                "id": "f",
                "step": "crop_classify",
                "source": "a",
                "model": "cls",
                "classes": {"OK": "OK"},
                "below_confidence": "a",
            },
        ],
        [
            {"when": "fail(q)", "reason": "X", "msg": {"ja": "x"}},
            {"when": "bogus", "reason": "Y", "msg": {"ja": "y"}},
        ],
    )
    with pytest.raises(RecipeError) as ei:
        compile_recipe(r)
    msg = str(ei.value)
    needles = ["model 'nomodel'", "'zzz'", "unknown step type 'nosuchstep'", "spec 'missing_spec'"]
    needles += ["e (detect_yolo)", "below_confidence 'a'", "unknown step 'q'", "cannot read 'bogus'"]
    for needle in needles:
        assert needle in msg, needle


# ------------------------------------------------------------------------------------------------
# CTRPLR KENGEN (23GO) - logic parity
# ------------------------------------------------------------------------------------------------
def kengen_clips(ids: list[int], spec_mm: list[float], k: float, y0: float = 440.0) -> list[Detection]:
    xs = [400.3]
    for p in spec_mm:
        xs.append(xs[-1] + p / k + 0.37)
    return [det(x, y0 + i * 0.6, c, CTR_NAMES[c]) for i, (x, c) in enumerate(zip(xs, ids, strict=True))]


def kengen_fake(clips: list[Detection], katabu: list[Detection], flip_label: str = "OK") -> FakeBackend:
    return FakeBackend(
        detections={"clip": list(reversed(clips)), "katabu": katabu},  # SAHI output order is arbitrary
        classes={"flip": ClassProbs(["NG", "OK"], [0.9, 0.1] if flip_label == "NG" else [0.02, 0.98])},
    )


def test_kengen_090p_ok_and_pitch_formula() -> None:
    r = load_part_file(FIXTURE_PARTS / "MMC" / "M_5A45" / "828XXW0X0P_KENGEN.yaml").resolve("090P")
    k = r.mm_per_px
    # 13 clips: pitches between all of them (first and last are dropped by the recipe)
    inner_spec = [62.0, *r.spec["pitch"][:10], 31.0]
    clips = kengen_clips(r.spec["clip_ids"], inner_spec, k)
    # katabu crop at (4800, 360): CLIP centre then MARK; 833 parts measure to the mark's left edge
    katabu = [det(100.4, 80.2, 0, "CLIP", 20, 30, 0.8), det(190.9, 82.7, 1, "MARK", 18, 30, 0.7)]
    res = run_recipe(r, kengen_fake(clips, katabu))
    assert res.status == "OK", res.measurements

    # legacy formula: int() centres, Euclidean, x0.1598, drop first+last, round(.,1); katabu int(x - w/2)
    cs = [(int(d.cx), int(d.cy)) for d in clips]
    want = [round(legacy_dist(a, b) * k, 1) for a, b in itertools.pairwise(cs)][1:-1]
    a, b = (int(4800 + 100.4), int(360 + 80.2)), (int(4800 + 190.9 - 18 / 2), int(360 + 82.7))
    want.append(round(legacy_dist(a, b) * k, 1))
    assert res.measurements["values"] == want


def test_kengen_verdict_order_and_reasons() -> None:
    r = load_part_file(FIXTURE_PARTS / "MMC" / "M_5A45" / "828XXW0X0P_KENGEN.yaml").resolve("080P")
    k = r.mm_per_px
    clips = kengen_clips(r.spec["clip_ids"], [40.0, *r.spec["pitch"][:10], 50.0], k)
    katabu = [det(50.0, 80.0, 0, "CLIP"), det(50.0 + 14 / k - 9, 80.0, 1, "MARK", 18, 30)]  # 832: right edge

    fake = kengen_fake(clips, katabu)
    res = run_recipe(r, fake)
    assert res.status == "OK"
    shapes = {c["model"]: c["shape"] for c in fake.calls}
    assert shapes["katabu"] == (160, 320, 3) and shapes["clip"] == (1342, 5672, 3)
    assert shapes["flip"] == [(128, 128, 3)]  # only the yellow clip goes to the flip classifier

    assert run_recipe(r, kengen_fake(clips, katabu[:1])).reason == "KATABU_NOT_FOUND"
    assert run_recipe(r, kengen_fake(clips, katabu, "NG")).reason == "KATABU_CLIP_FLIPPED"
    assert run_recipe(r, kengen_fake([], katabu)).reason == "PART_NOT_FOUND"
    swapped = [*clips[:2], det(clips[2].cx, clips[2].cy, 3, "ORANGECLIP"), *clips[3:]]
    assert run_recipe(r, kengen_fake(swapped, katabu)).reason == "CLIP_COLOR_MISMATCH"
    assert (
        run_recipe(r, kengen_fake(clips[:2], katabu)).reason == "CLIP_COLOR_MISMATCH"
    )  # legacy crashed here
    far = [*clips[:5], *(det(d.cx + 40, d.cy, d.cls, d.name) for d in clips[5:])]
    bad = run_recipe(r, kengen_fake(far, katabu))
    assert bad.reason == "CLIP_PITCH_NG" and bad.measurements["results"].count(False) == 1


def test_tolerance_is_inclusive_on_doubles() -> None:
    # legacy: abs(spec - round(v, 1)) <= tol in IEEE doubles -> 29.8 vs 28 +- 1.8 FAILS (1.8000000000000007)
    r = recipe(
        [
            {"id": "c", "step": "detect_yolo", "model": "clip"},
            {"id": "p", "step": "pitch_chain", "chain": "c", "inner_center": "float", "mm_per_px": 1.0},
            {"id": "t", "step": "tolerance_check", "source": "p", "spec": [28.0, 85.0], "tol": [1.8, 2.0]},
        ],
        [{"when": "fail(t)", "reason": "PITCH", "msg": {"ja": "p"}}],
    )
    fake = FakeBackend(
        detections={"clip": [det(0, 10, 0, "A"), det(29.8, 10, 0, "A"), det(29.8 + 87.0, 10, 0, "A")]}
    )
    res = run_recipe(r, fake, np.zeros((50, 200, 3), np.uint8))
    assert res.measurements["results"] == [False, True]


# ------------------------------------------------------------------------------------------------
# 828387YA6A (7GO) - measurement vector composition
# ------------------------------------------------------------------------------------------------
def ya6a_scene(r: Recipe, side: str) -> tuple[FakeBackend, list[Detection], tuple[float, float]]:
    k = r.mm_per_px
    want_cls, other = (1, 0) if side == "RH" else (0, 1)
    name = {0: "CLIPBROWN", 1: "CLIPWHITE"}
    spec = r.spec["pitch"]
    if side == "RH":
        end = (210.7, 215.4)
        xs = [end[0] + spec[0] / k]
        for p in [*spec[1:8], 22.0]:  # c0..c7 from spec, c7->c8 (katabu clip) unmeasured
            xs.append(xs[-1] + p / k)
    else:
        xs = [900.2]
        for p in [21.0, *spec[:7]]:  # c0->c1 unmeasured, then c1..c8
            xs.append(xs[-1] + p / k)
        end = (xs[-1] + spec[7] / k, 215.4)
    clips = [det(x, 216.0 + i * 0.3, want_cls, name[want_cls]) for i, x in enumerate(xs)]
    noise = [det(xs[3] + 100, 216, other, name[other]), det(xs[5] + 90, 216, 2, "HOLE")]  # ignored
    kx = 5350 if side == "RH" else 560
    # katabu: mark 20 mm from the clip (rightmost of each for RH, leftmost for LH)
    clip_k = det(240.0, 120.0, 0, "CLIP")
    mark_k = det(240.0 + (20.0 / k) * (1 if side == "RH" else -1), 120.0, 1, "MARKING")
    decoy = det(clip_k.cx + (-300 if side == "RH" else 300), 120, 0, "CLIP")
    roi_x = 0 if side == "RH" else 6528 - 1260
    fake = FakeBackend(
        detections={"clip": [*clips, *noise], "katabu": [decoy, mark_k, clip_k]},
        poses={
            "end_kp": [
                PoseInstance(det(end[0] - roi_x, end[1], 0, "WS"), np.array([[end[0] - roi_x, end[1], 0.9]]))
            ]
        },
        classes={n: ClassProbs(["NG", "OK"], [0.1, 0.9]) for n in ("katabu_flip", "hanire")},
    )
    assert kx  # crop offsets cancel out of the katabu distance
    return fake, clips, end


@pytest.mark.parametrize("side", ["RH", "LH"])
def test_ya6a_vector_matches_legacy(side: str) -> None:
    r = load_part_file(PARTS / "NISSAN" / "M_J42U" / "828387YA6A.yaml").resolve(side)
    k = r.mm_per_px
    fake, clips, end = ya6a_scene(r, side)
    res = run_recipe(r, fake, np.zeros((431, 6528, 3), np.uint8))
    assert res.status == "OK", (res.reason, res.measurements)

    cs = [(int(d.cx), int(d.cy)) for d in clips]
    inner = [legacy_dist(a, b) * k for a, b in itertools.pairwise(cs)]
    ep = (int(end[0]), int(end[1]))
    if side == "RH":
        vec = [legacy_dist(ep, cs[0]) * k, *inner[:-1]]
    else:
        vec = [*inner[1:], legacy_dist(cs[-1], ep) * k]
    kat = round(20.0, 1)
    vec.append(
        round(
            legacy_dist((int(240.0), 120), (int(240.0 + (20.0 / k) * (1 if side == "RH" else -1)), 120)) * k,
            1,
        )
    )
    assert abs(vec[-1] - kat) < 0.15
    total = sum(vec)
    want = [round(v, 1) for v in [*vec, round(total, 1)]]
    assert res.measurements["values"] == want and len(want) == 10

    sent = {c["model"]: c["shape"] for c in fake.calls if c["method"] == "classify"}
    assert len(sent["katabu_flip"]) == 1 and len(sent["hanire"]) == 8


def test_ya6a_count_and_classifier_reasons() -> None:
    r = load_part_file(PARTS / "NISSAN" / "M_J42U" / "828387YA6A.yaml").resolve("RH")
    img = np.zeros((431, 6528, 3), np.uint8)
    fake, clips, _ = ya6a_scene(r, "RH")
    fake.detections["clip"] = clips[:8]
    assert run_recipe(r, fake, img).reason == "CLIP_COUNT_MISMATCH"
    fake, _, _ = ya6a_scene(r, "RH")
    fake.classes["hanire"] = lambda imgs, **kw: (
        [ClassProbs(["NG", "OK"], [0.8, 0.2])] + [ClassProbs(["NG", "OK"], [0.1, 0.9])] * (len(imgs) - 1)
    )
    assert run_recipe(r, fake, img).reason == "CLIP_HALF_INSERTED"
    fake, _, _ = ya6a_scene(r, "RH")
    fake.poses["end_kp"] = []
    assert run_recipe(r, fake, img).reason == "PART_NOT_FOUND"
    fake, _, _ = ya6a_scene(r, "RH")

    def boom(imgs: Any, **kw: Any) -> Any:
        raise RuntimeError("cuda error")

    fake.classes["katabu_flip"] = boom  # legacy counted this as OK; here it is NG
    res = run_recipe(r, fake, img)
    assert res.status == "NG" and res.reason == "STEP_ERROR"
    assert next(t for t in res.trace if t.id == "katabu_flip").error


# ------------------------------------------------------------------------------------------------
# 808387UA1A (23GO) - horizontal end pitch with float centres, total before rounding
# ------------------------------------------------------------------------------------------------
def test_808387_end_pitch_and_disabled_hanire() -> None:
    r = load_part_file(PARTS / "NISSAN" / "M_JC2D" / "808387UA1A.yaml").resolve(None)
    k = r.mm_per_px
    w = r.image.size[0] if r.image.size else 0
    xs = [300.6]
    for p in r.spec["pitch"][1:7]:
        xs.append(xs[-1] + p / k + 0.2)
    clips = [det(x, 200.0 + i, 0, "CLIP") for i, x in enumerate(xs)]
    kl, kr = (300.6 - 15 / k + 0.31, 177.0), (xs[-1] + 15 / k - 0.27 - (w - 512), 190.0)
    ends = iter([kl, kr] * 2)  # left strip is inspected first, then the right one

    def pose(img: np.ndarray, **kw: Any) -> list[PoseInstance]:
        x, y = next(ends)
        return [PoseInstance(det(x, y, 0, "E"), np.array([[x, y, 0.9]]))]

    fake = FakeBackend(detections={"clip": clips}, segments={"end_seg": 1}, poses={"end_kp": pose})
    res = run_recipe(r, fake, np.zeros((423, w, 3), np.uint8))
    assert res.status == "OK", (res.reason, res.measurements)
    cs = [(int(d.cx), int(d.cy)) for d in clips]
    left = legacy_dist((clips[0].cx, clips[0].cy), (kl[0], clips[0].cy)) * k
    right = legacy_dist((clips[-1].cx, clips[-1].cy), (kr[0] + w - 512, clips[-1].cy)) * k
    vec = [left, *(legacy_dist(a, b) * k for a, b in itertools.pairwise(cs)), right]
    assert res.measurements["values"] == [round(v, 1) for v in [*vec, round(sum(vec), 1)]]
    assert "hanire" not in {c["model"] for c in fake.calls}  # disabled like legacy
    pads = [c["shape"] for c in fake.calls if c["method"] == "segment"]
    assert pads == [(423 + 1024, 512 + 1024, 3)] * 2  # strips padded with a 512 px white border

    fake.segments["end_seg"] = 0
    assert run_recipe(r, fake, np.zeros((423, w, 3), np.uint8)).reason == "PART_NOT_FOUND"


# ------------------------------------------------------------------------------------------------
# Second-stage classifier cascade
# ------------------------------------------------------------------------------------------------
def cascade_recipe(last: str = "recheck", enabled2: bool = True) -> Recipe:
    return recipe(
        [
            {"id": "c", "step": "detect_yolo", "model": "clip"},
            {
                "id": "h1",
                "step": "crop_classify",
                "source": "c",
                "model": "cls",
                "crop": {"size": 16},
                "classes": {"ok": "OK", "half": "NG"},
                "min_confidence": 0.8,
                "below_confidence": "h2",
            },
            {
                "id": "h2",
                "step": "crop_classify",
                "source": "h1.uncertain",
                "model": "cls2",
                "enabled": enabled2,
                "crop": {"mode": "bbox_expand", "expand": 0.5},
                "classes": {"ok": "OK", "half": "NG"},
                "min_confidence": 0.7,
                "below_confidence": last,
            },
        ],
        [
            {"when": "ng(h1)", "reason": "HANIRE", "msg": {"ja": "半入れ"}},
            {"when": "recheck(h1)", "reason": "HANIRE_CHECK", "msg": {"ja": "確認"}, "status": "RECHECK"},
        ],
        models={**BASE["models"], "cls2": {"file": "c2.pt", "task": "classify"}},
    )


def test_cascade_outcomes() -> None:
    img = np.zeros((50, 100, 3), np.uint8)
    dets = [det(20, 25, 0, "c"), det(50, 25, 0, "c"), det(80, 25, 0, "c")]
    first = [ClassProbs(["ok", "half"], [0.95, 0.05]), ClassProbs(["ok", "half"], [0.6, 0.4]),
             ClassProbs(["ok", "half"], [0.55, 0.45])]  # fmt: skip

    def fake(second: list[ClassProbs]) -> FakeBackend:
        return FakeBackend(detections={"clip": dets}, classes={"cls": first, "cls2": second})

    ok = run_recipe(cascade_recipe(), fake([ClassProbs(["ok", "half"], [0.9, 0.1])] * 2), img)
    assert ok.status == "OK"
    h2 = next(t for t in ok.trace if t.id == "h2").output
    assert h2 is not None and [i["index"] for i in h2["items"]] == [1, 2]  # only the uncertain ones

    ng = run_recipe(
        cascade_recipe(),
        fake([ClassProbs(["ok", "half"], [0.9, 0.1]), ClassProbs(["ok", "half"], [0.05, 0.95])]),
        img,
    )
    assert ng.reason == "HANIRE"
    re = run_recipe(cascade_recipe(), fake([ClassProbs(["ok", "half"], [0.6, 0.4])] * 2), img)
    assert re.status == "RECHECK" and re.reason == "HANIRE_CHECK"
    off = run_recipe(cascade_recipe(enabled2=False), fake([]), img)
    assert off.reason == "HANIRE"  # an uncertain item whose next stage did not run is NG (safe)
    res = run(compile_recipe(cascade_recipe()), img, fake([ClassProbs(["ok", "half"], [0.6, 0.4])] * 2),
              handles(cascade_recipe()))  # fmt: skip
    out = annotate(compile_recipe(cascade_recipe()), res, img)  # result banner on top of the half-size image
    assert out.shape[1] == 50 and out.shape[0] > 25


def test_cascade_validation() -> None:
    r = cascade_recipe()
    raw = r.model_dump(by_alias=True)
    raw["pipeline"][2]["source"] = "c"  # stage 2 must take stage 1's uncertain items
    with pytest.raises(RecipeError, match=r"must have source 'h1\.uncertain'"):
        compile_recipe(Recipe.model_validate(raw))
    raw = r.model_dump(by_alias=True)
    raw["pipeline"][2]["below_confidence"] = "h1"  # loop
    with pytest.raises(RecipeError, match="no loops"):
        compile_recipe(Recipe.model_validate(raw))


# ------------------------------------------------------------------------------------------------
# Regions, registry, parity matcher
# ------------------------------------------------------------------------------------------------
def test_regions_and_crops() -> None:
    img = np.arange(40 * 60 * 3, dtype=np.uint32).reshape(40, 60, 3).astype(np.uint8)
    r = cut(img, Region(strip="right", px=20, pad=5))
    assert r.image.shape == (50, 30, 3) and (r.dx, r.dy) == (35.0, -5.0) and r.image[0, 0, 0] == 255
    assert cut(img, Region(rect=(10, 5, 20, 10))).image.shape == (10, 20, 3)
    with pytest.raises(ValueError):
        cut(img, Region(rect=(100, 100, 5, 5)))
    c = square_crop(img, 2, 2, 16)
    assert c.shape == (16, 16, 3) and (c[0, 0] == img[0, 0]).all()  # replicated border


def test_model_registry(tmp_path: Path) -> None:
    src = tmp_path / "m.pt"
    src.write_bytes(b"weights-1")
    reg = ModelRegistry(tmp_path / "models")
    e1 = reg.add(src, "p/clip@current")
    assert reg.add(src).sha256 == e1.sha256 and len(reg.entries()) == 1  # idempotent
    src.write_bytes(b"weights-2")
    e2 = reg.add(src, "p/clip@current")
    assert reg.aliases()["p/clip@current"] == e2.sha256
    raw = yaml.safe_load(reg.file.read_text(encoding="utf-8"))
    assert raw["aliases"]["p/clip@current"]["history"][0]["sha256"] == e1.sha256
    from aikensa.domain.recipe import ModelRef

    h = reg.handle("clip", ModelRef(alias="p/clip@current", task="detect"))
    assert h.sha256 == e2.sha256 and h.path.read_bytes() == b"weights-2"
    with pytest.raises(KeyError):
        reg.handle("x", ModelRef(alias="p/none@current", task="detect"))
    with pytest.raises(ValueError):
        reg.set_alias("bad alias", e1.sha256)


def _rewrite_keeping_stamp(path: Path, data: bytes) -> None:
    """A rewrite of the same size within one step of the Windows file clock (15.6 ms): the mtime stays."""
    st = path.stat()
    path.write_bytes(data)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def test_model_registry_rewrite_with_same_stamp(tmp_path: Path) -> None:
    src = tmp_path / "m.pt"
    src.write_bytes(b"weights-1")
    reg = ModelRegistry(tmp_path / "models")
    e1 = reg.add(src, "p/clip@current")
    _rewrite_keeping_stamp(src, b"weights-2")
    e2 = reg.add(src, "p/clip@current")
    assert e2.sha256 != e1.sha256 and reg.path(e2.sha256).read_bytes() == b"weights-2"
    assert [h["sha256"] for h in reg.alias_detail("p/clip@current")["history"]] == [e1.sha256]

    # another registry object (the part library, a package import) sees a same-size rewrite of the file
    other = ModelRegistry(tmp_path / "models")
    assert other.resolve_alias("p/clip@current").sha256 == e2.sha256
    raw = reg.file.read_bytes()  # bytes: the same size (read_text would drop the CR of CRLF)
    _rewrite_keeping_stamp(reg.file, raw.replace(e2.sha256.encode(), e1.sha256.encode()))
    assert reg.file.stat().st_size == len(raw)
    assert other.resolve_alias("p/clip@current").sha256 == e1.sha256


def test_parity_replay(tmp_path: Path) -> None:
    from aikensa.engine import parity

    db = tmp_path / "legacy.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE inspection_results "
        "(partName, timestampHour, timestampDate, status, NGreason, detected_pitch)"
    )
    con.executemany("INSERT INTO inspection_results VALUES (?,?,?,?,?,?)", [
        ("82833W090PKENGEN", "16:21:51", "20261207", "OK", "None", "[10.0, 10.1]"),
        ("82833W090PKENGEN", "16:22:30", "20261207", "NG", "KATABU MARKING NOT FOUND", "[0, 0]"),
        ("82833W090PKENGEN", "16:23:00", "20261207", "MANUAL", "MANUAL", "MANUAL"),
    ])  # fmt: skip
    con.commit()
    con.close()
    rows = parity.load_legacy_rows(db, ["82833W090PKENGEN"])
    assert len(rows) == 2
    assert parity.match_legacy(rows, datetime(2026, 12, 7, 16, 21, 53)) is rows[0]
    assert parity.match_legacy(rows, datetime(2026, 12, 7, 16, 25, 0)) is None

    imgs = tmp_path / "imgs"
    for stem in ("20261207_162152", "20261207_162230", "20261207_162230_katabu"):
        imwrite(imgs / f"{stem}.png", np.zeros((4, 4, 3), np.uint8))

    class R:
        def __init__(self, st: str, reason: str | None, v: list[float]) -> None:
            self.status, self.reason, self.measurements, self.duration_ms = st, reason, {"values": v}, 1.0

    answers = iter([R("OK", None, [10.0, 10.2]), R("NG", "KATABU_NOT_FOUND", [])])
    s = parity.replay(
        imgs, lambda img, leg: ("x", next(answers)), rows, {"KATABU MARKING NOT FOUND": "KATABU_NOT_FOUND"}
    )
    c = s.counts()
    assert c["images"] == 2 and c["status_agree"] == 2 and c["reason_agree"] == 2
    assert c["pitch_compared"] == 1 and c["pitch_max_diff"] == 0.1
    parity.write_csv(s, tmp_path / "r.csv")
    assert (tmp_path / "r.csv").read_text(encoding="utf-8-sig").count("\n") == 3


# ------------------------------------------------------------------------------------------------
# Inspector + API
# ------------------------------------------------------------------------------------------------
TEST_PART = {
    "part_number": "TP-1",
    "name": {"ja": "テスト部品", "en": "Test part"},
    "image": {"rect": [0, 0, 200, 60]},
    "mm_per_px": 0.5,
    "models": {"clip": {"file": "clip.pt", "task": "detect"}},
    "spec": {"pitch": [20.0, 20.0], "tol": [0.5, 0.5]},
    "pipeline": [
        {"id": "raw", "step": "detect_yolo", "model": "clip"},
        {"id": "clips", "step": "filter_sort", "source": "raw"},
        {"id": "pitch", "step": "pitch_chain", "chain": "clips"},
        {"id": "pitch_ok", "step": "tolerance_check", "source": "pitch", "spec": "pitch", "tol": "tol"},
    ],
    "verdict": [{"when": "fail(pitch_ok)", "reason": "CLIP_PITCH_NG"}],
}


@pytest.fixture
def part_home(home: Path) -> Path:
    d = home / "data" / "parts" / "TEST"
    d.mkdir(parents=True)
    reasons = (REPO_ROOT / "config" / "reasons.yaml").read_text(encoding="utf-8")
    (home / "config" / "reasons.yaml").write_text(reasons, encoding="utf-8")
    (d / "TP1.yaml").write_text(yaml.safe_dump(TEST_PART, allow_unicode=True), encoding="utf-8")
    (home / "data" / "models").mkdir(parents=True, exist_ok=True)
    (home / "data" / "models" / "clip.pt").write_bytes(b"fake")
    return home


def three_clips() -> FakeBackend:
    return FakeBackend(detections={"clip": [det(130, 30, 0, "c"), det(50, 30, 0, "c"), det(90, 30, 0, "c")]})


def test_inspector(part_home: Path) -> None:
    insp = Inspector(AppPaths(part_home, part_home / "data"), backend=three_clips())
    res, img = insp.inspect("TP1", np.zeros((60, 200, 3), np.uint8))
    assert res.status == "OK" and res.measurements["values"] == [20.0, 20.0] and img is not None
    assert (
        res.models["clip"] == insp.registry.handle("clip", insp.compiled("TP1").recipe.models["clip"]).sha256
    )


def test_parts_api(part_home: Path) -> None:
    from fastapi.testclient import TestClient

    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    app = create_app(Settings(station="test", home=part_home), configure_logging=False)
    with TestClient(app) as client:
        app.state.aikensa.runtime.inspector._backend = three_clips()
        parts = client.get("/api/parts").json()
        assert parts[0]["id"] == "TP1" and parts[0]["valid"] and parts[0]["models"] == ["clip"]
        detail = client.get("/api/parts/TP1").json()
        assert detail["recipe"]["pipeline"][0]["step"] == "detect_yolo"
        assert client.get("/api/parts/NOPE").status_code == 404
        steps = {s["name"]: s for s in client.get("/api/steps").json()}
        assert {"detect_sahi", "crop_classify", "pitch_chain", "marker_pitch"} <= set(steps)
        assert steps["crop_classify"]["schema"]["properties"]["model"]["x-ref"] == "model"

        png = cv2_png(np.zeros((60, 200, 3), np.uint8))
        r = client.post("/api/parts/TP1/test", content=png, headers={"content-type": "image/png"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "OK" and body["measurements"]["values"] == [20.0, 20.0]
        assert base64.b64decode(body["image_jpeg_b64"])[:2] == bytes([0xFF, 0xD8])
        assert [t["id"] for t in body["trace"]] == ["raw", "clips", "pitch", "pitch_ok"]
        assert client.post("/api/parts/TP1/test").status_code == 422  # no image
        assert client.post("/api/parts/TP1/test", content=b"xx").status_code == 422
        assert (
            client.post("/api/parts/TP1/test", params={"source": "canvas"}).status_code == 422
        )  # no calibration


def cv2_png(img: np.ndarray) -> bytes:
    import cv2

    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


# -- NG reason catalogue -------------------------------------------------------------------------
def test_reason_catalogue_keeps_names_identical() -> None:
    cat = load_reasons(REPO_ROOT / "config" / "reasons.yaml")
    base = {"part_number": "X", "name": {"ja": "X"}, "mm_per_px": 0.1, "image": {"rect": [0, 0, 10, 10]}}

    def recipe(verdict: list[dict], legacy: dict | None = None) -> Recipe:
        raw = {
            **base,
            "pipeline": [{"id": "d", "step": "detect_yolo", "model": "clip"}],
            "models": {"clip": {"alias": "a/b@current", "task": "detect"}},
            "verdict": verdict,
        }
        if legacy:
            raw["legacy"] = legacy
        return Recipe.model_validate(raw)

    ok = compile_recipe(recipe([{"when": "empty(d)", "reason": "PART_NOT_FOUND"}]), cat)
    assert ok.rules[0].message == {
        "ja": "製品認識不良",
        "en": "Part not found",
        "id": "Part tidak terdeteksi",
    }
    assert cat.text("STEP_ERROR")["id"] == "Langkah inspeksi gagal"
    # Indonesian falls back to English, then Japanese (part names, prompts without an id text)
    assert LocalizedText(ja="名前", en="Name").get("id") == "Name"
    assert LocalizedText(ja="名前").get("id") == "名前"
    assert LocalizedText(ja="名前", en="Name", id="Nama").get("id") == "Nama"
    cases = {
        "KATABU_CLIP_FLIP_NG": "did you mean KATABU_CLIP_FLIPPED",  # the old YA6A spelling
        "STEP_ERROR": "set by the engine",
    }
    for code, needle in cases.items():
        with pytest.raises(RecipeError, match=needle):
            compile_recipe(recipe([{"when": "empty(d)", "reason": code}]), cat)
    with pytest.raises(RecipeError, match="remove msg"):
        compile_recipe(recipe([{"when": "empty(d)", "reason": "PART_NOT_FOUND", "msg": {"ja": "別名"}}]), cat)
    with pytest.raises(RecipeError, match=r"legacy.reasons"):
        compile_recipe(
            recipe([{"when": "empty(d)", "reason": "PART_NOT_FOUND"}], {"reasons": {"OLD TEXT": "NOPE"}}), cat
        )
    # every shipped recipe uses catalogue codes only (no per-part spelling or text)
    for f in PARTS.rglob("*.yaml"):
        text = f.read_text(encoding="utf-8")
        assert "msg:" not in text, f"{f.name}: texts belong in config/reasons.yaml"


# -- parts recovered from the 23GO git branches (5902A509/510, 5819A107, 8462284S00) ---------------
def end_poses(left: tuple[float, float], right: tuple[float, float]) -> Any:
    ends = iter([left, right] * 4)  # the left strip is inspected first, then the right one

    def pose(img: np.ndarray, **kw: Any) -> list[PoseInstance]:
        x, y = next(ends)
        return [PoseInstance(det(x, y, 0, "TIP"), np.array([[x, y, 0.9]]))]

    return pose


def spec_scene(r: Recipe, strip: int, cls: int) -> tuple[list[Detection], Any]:
    """Clips exactly on the spec, end keypoints exactly at the spec distance (right one in strip coords)."""
    k, w = r.mm_per_px, r.image.size[0] if r.image.size else r.image.rect[2]  # type: ignore[index]
    xs = [400.0]
    for p in r.spec["pitch"][1:-2]:
        xs.append(xs[-1] + p / k)
    clips = [det(x, 200.0, cls, "clip") for x in xs]
    first, last = r.spec["pitch"][0], r.spec["pitch"][-2]
    return clips, end_poses((xs[0] - first / k, 210.0), (xs[-1] + last / k - (w - strip), 190.0))


def test_8462284s00_ok_and_count() -> None:
    r = load_part_file(PARTS / "SUZUKI" / "M_YT3" / "8462284S00.yaml").resolve(None)
    clips, pose = spec_scene(r, 1640, 0)
    img = np.zeros((431, 6528, 3), np.uint8)
    res = run_recipe(r, FakeBackend(detections={"clip": clips}, poses={"end_kp": pose}), img)
    assert res.status == "OK", (res.reason, res.measurements)
    assert res.measurements["values"][-1] == pytest.approx(792, abs=0.5)
    clips, pose = spec_scene(r, 1640, 0)
    res = run_recipe(r, FakeBackend(detections={"clip": clips[:-1]}, poses={"end_kp": pose}), img)
    assert res.reason == "CLIP_COUNT_MISMATCH"


@pytest.mark.parametrize(("variant", "cls"), [("LH", 0), ("RH", 1)])
def test_5902a509_colour_hanire_and_missing_end(variant: str, cls: int) -> None:
    r = load_part_file(PARTS / "MMC" / "M_5A45" / "5902A509.yaml").resolve(variant)
    img = np.zeros((512, 2644, 3), np.uint8)

    def fake(clips: list[Detection], pose: Any, hanire: list[Detection] | None = None) -> FakeBackend:
        poses = {"end_kp": pose} if pose else {}
        return FakeBackend(
            detections={"clip": clips, "hanire": hanire or []}, segments={"end_seg": 1}, poses=poses
        )

    clips, pose = spec_scene(r, 1024, cls)
    assert run_recipe(r, fake(clips, pose), img).status == "OK"
    other = [*clips[:-1], det(clips[-1].cx, clips[-1].cy, 1 - cls, "clip")]
    clips, pose = spec_scene(r, 1024, cls)
    assert run_recipe(r, fake(other, pose), img).reason == "CLIP_COLOR_MISMATCH"
    clips, pose = spec_scene(r, 1024, cls)
    half = [det(clips[2].cx, clips[2].cy, 1, "half")]
    assert run_recipe(r, fake(clips, pose, half), img).reason == "CLIP_HALF_INSERTED"
    # no end model yet (legacy found the ends with a mask scan): the part can never pass
    res = run_recipe(r, fake(clips, None), img)
    assert res.status != "OK"


# ------------------------------------------------------------------------------------------------
# 日常点検: the 100 mm gauge is ONE box; its width is the gauge length
# ------------------------------------------------------------------------------------------------
def test_daily_check_gauge_box_width() -> None:
    pf = load_part_file(PARTS / "DAILY_CHECK" / "GAUGE" / "GAUGE_100MM.yaml")
    assert pf.variants == ["1_LEFT", "2_SEAM", "3_RIGHT"]
    r = pf.resolve("2_SEAM")
    assert r.kind == "daily_check" and r.image.rect is not None
    # one crop shared by the three positions; each position is a window (left / centre / right) of it
    crops = {v: pf.resolve(v).image.rect for v in pf.variants}
    assert len(set(crops.values())) == 1
    wins = [
        next(s for s in pf.resolve(v).pipeline if s.id == "gauge").params["roi"]["rect"] for v in pf.variants
    ]
    assert [w[0] for w in wins] == sorted(w[0] for w in wins) and len({w[0] for w in wins}) == 3
    assert all(w[0] + w[2] <= r.image.rect[2] for w in wins)
    k = r.mm_per_px
    reasons = load_reasons(REPO_ROOT / "config" / "reasons.yaml")
    compile_recipe(r, reasons)  # every reason code is in the catalogue

    x0 = next(s for s in r.pipeline if s.id == "gauge").params["roi"]["rect"][0]  # 2_SEAM's window

    def measure(widths: list[float], at: float = x0 + 300, variant: Any = r) -> Any:
        dets = [det(at + i * 900, 600, 0, "MARKING", w=w, h=80) for i, w in enumerate(widths)]
        img = np.zeros((r.image.rect[3], r.image.rect[2], 3), np.uint8)  # the shared crop
        fb = FakeBackend(detections={"gauge": dets})
        res = run_recipe(variant, fb, img)
        assert [c["shape"][:2] for c in fb.calls] == [img.shape[:2]]  # SAHI: the whole crop, every position
        return res

    ok = measure([100.4 / k])
    assert ok.status == "OK" and ok.measurements["values"] == [100.4]
    assert ok.measurements["labels"] == ["100mm"]
    assert measure([99.0 / k]).status == "OK"  # tolerance inclusive
    ng = measure([101.3 / k])
    assert ng.status == "NG" and ng.reason == "GAUGE_LENGTH_NG" and ng.measurements["values"] == [101.3]
    assert measure([]).reason == "GAUGE_NOT_FOUND"
    two = measure([100 / k, 100 / k])
    assert two.reason == "GAUGE_COUNT_MISMATCH" and two.measurements["values"] == []
    # a gauge in another position's window does not count for this one; it does for its own position
    assert measure([100 / k], at=300).reason == "GAUGE_NOT_FOUND"
    assert measure([100 / k], at=300, variant=pf.resolve("1_LEFT")).status == "OK"


def test_span_modes() -> None:
    r = recipe(
        [
            {"id": "d", "step": "detect_yolo", "model": "clip"},
            {"id": "w", "step": "span", "source": "d", "mode": "outer_edges", "mm_per_px": 0.5},
            {"id": "c", "step": "span", "source": "d", "mode": "centers", "min_count": 2, "mm_per_px": 0.5},
            {"id": "b", "step": "span", "source": "d", "mm_per_px": 0.5},
        ],
        [],
    )
    res = run_recipe(
        r, FakeBackend(detections={"clip": [det(100, 10, 0, "A", w=20), det(40, 10, 0, "A", w=10)]})
    )
    out = {t.id: t.output for t in res.trace}
    assert out["w"]["values"] == [
        (110 - 35) * 0.5
    ]  # left edge of the left box -> right edge of the right box
    assert out["c"]["values"] == [(100 - 40) * 0.5]
    assert out["b"]["values"] == []  # box_width needs exactly one box


def test_asymmetric_tolerance() -> None:
    # spec 20, +1.0 / -0.5: 19.4 NG, 19.5 OK, 21.0 OK, 21.1 NG
    def judge(v: float) -> bool:
        r = recipe(
            [
                {"id": "c", "step": "detect_yolo", "model": "clip"},
                {"id": "p", "step": "pitch_chain", "chain": "c", "inner_center": "float", "mm_per_px": 1.0},
                {"id": "t", "step": "tolerance_check", "source": "p", "spec": [20.0], "tol": [1.0],
                 "tol_minus": [0.5], "display_tol": [0.8]},
            ],
            [],
        )  # fmt: skip
        fake = FakeBackend(detections={"clip": [det(10, 10, 0, "A"), det(10 + v, 10, 0, "A")]})
        res = run_recipe(r, fake, np.zeros((50, 200, 3), np.uint8))
        m = res.measurements
        assert m["judge_tol"] == [1.0] and m["judge_tol_minus"] == [0.5]
        assert m["tol"] == m["tol_minus"] == [0.8]  # display_tol alone is symmetric
        return bool(m["results"][0])

    assert [judge(v) for v in (19.4, 19.5, 21.0, 21.1)] == [False, True, True, False]


def test_keypoint_round_px_and_pitch_spans() -> None:
    from aikensa.engine.runner import pitch_spec
    from aikensa.inference.backend import PoseInstance

    def end_x(**opts: Any) -> float:
        r = recipe(
            [
                {
                    "id": "e",
                    "step": "keypoint_point",
                    "model": "clip",
                    "roi": {"strip": "right", "px": 100},
                    **opts,
                }
            ],
            [],
        )
        kp = PoseInstance(det(10, 10, 0, "WS"), np.array([[12.5, 3.5, 0.9]]))
        res = run_recipe(r, FakeBackend(poses={"clip": [kp]}), np.zeros((50, 200, 3), np.uint8))
        return float({t.id: t.output for t in res.trace}["e"]["point"]["x"])

    assert end_x() == 112.5
    assert end_x(truncate=True) == 112.0
    assert end_x(round_px=True) == 112.0  # half to even, like legacy int(round())
    with pytest.raises(RecipeError):
        end_x(truncate=True, round_px=True)

    # what each pitch column measures: with end points P1 = left end -> clip 1
    r = recipe(
        [
            {"id": "c", "step": "detect_yolo", "model": "clip"},
            {"id": "l", "step": "keypoint_point", "model": "clip"},
            {"id": "p", "step": "pitch_chain", "chain": "c", "start": "l", "total": True},
            {
                "id": "t",
                "step": "tolerance_check",
                "source": "p",
                "spec": [15, 100, 100, 215],
                "tol": [1, 1, 1, 1],
            },
        ],
        [],
    )
    sp = pitch_spec(compile_recipe(r, None))
    assert sp is not None and sp["spans"] == [("L", "C1"), ("C1", "C2"), ("C2", "C3"), ("TOTAL", "")]


def test_clip_height_table_appended_with_chain_total() -> None:
    """658207LE0A: per-clip heights from a pose model on padded crops, appended to the pitch table; the total
    sums only the rounded chain pitches; a clip without a keypoint gives None and only that position fails."""
    from aikensa.engine.runner import pitch_spec

    models = {
        "clip": {"file": "c.pt", "task": "detect"},
        "kp": {"file": "k.pt", "task": "pose"},
        "hgt": {"file": "h.pt", "task": "pose"},
    }
    spec = {"pitch": [25, 20, 35, 2, 0, 80], "tol": [1, 1, 1, 1, 1, 1]}
    kp = {"step": "keypoint_point", "model": "kp", "round_px": True}
    pipeline = [
        {"id": "clips", "step": "detect_yolo", "model": "clip"},
        {"id": "l", **kp, "roi": {"strip": "left", "px": 200}},
        {"id": "r", **kp, "roi": {"strip": "right", "px": 200}},
        {"id": "height", "step": "clip_keypoint_offset", "source": "clips", "model": "hgt", "pad": 84},
        {
            "id": "p", "step": "pitch_chain", "chain": "clips", "start": "l", "end": "r", "distance": "dx",
            "append_tables": ["height"], "total": True, "total_of": "chain", "total_from": "rounded",
        },
        {"id": "t", "step": "tolerance_check", "source": "p", "spec": "pitch", "tol": "tol"},
    ]  # fmt: skip
    verdict = [{"when": "fail(t)", "reason": "CLIP_PITCH_NG"}]
    r = recipe(pipeline, verdict, models=models, spec=spec)
    crops: list[tuple[int, ...]] = []

    def height(image: np.ndarray, **_: Any) -> list[PoseInstance]:
        crops.append(image.shape)
        if len(crops) == 2:
            return []  # second clip: no keypoint
        return [PoseInstance(det(5, 5, 0, "item"), np.array([[10.0, image.shape[0] / 2 + 20, 0.9]]))]

    fake = FakeBackend(
        detections={"clip": [det(300, 100, 0, "CLIPBLACK"), det(500, 100, 0, "CLIPBLACK")]},
        poses={"kp": [PoseInstance(det(5, 5, 0, "WS"), np.array([[50.4, 100.0, 0.9]]))], "hgt": height},
    )
    res = run_recipe(r, fake, np.zeros((200, 1000, 3), np.uint8))
    out = {t.id: t.output for t in res.trace}
    # box y 82..118 + pad 84 -> clipped to 0..200; x 288..312 -> 204..396
    assert crops == [(200, 192, 3), (200, 192, 3)]
    assert out["height"]["values"] == [2.0, None]
    assert out["p"]["values"] == [25.0, 20.0, 35.0, 2.0, None, 80.0]
    assert out["t"]["results"] == [True, True, True, True, False, True] and res.status == "NG"

    sp = pitch_spec(compile_recipe(r, None))
    assert sp is not None and sp["spans"] == [
        ("L", "C1"), ("C1", "C2"), ("C2", "R"), ("height@C1", ""), ("height@C2", ""), ("TOTAL", ""),
    ]  # fmt: skip

    # total of everything with a missing value: no total (never a partial sum)
    pipeline[4] = {**pipeline[4], "total_of": "all"}
    res = run_recipe(recipe(pipeline, [], models=models, spec=spec), FakeBackend(
        detections=fake.detections, poses={**fake.poses, "hgt": lambda image, **_: []},
    ))  # fmt: skip
    assert {t.id: t.output for t in res.trace}["p"]["values"][-1] is None


@pytest.mark.parametrize(
    ("reference", "want"),
    [("crop_centre", 2.0), ("box_centre", 4.1), ("keypoint", 1.0)],
)
def test_clip_height_reference(reference: str, want: float) -> None:
    """The point a clip height is measured from: the middle of the padded crop (legacy: it moves when the crop
    is cut off at the image edge), the middle of the clip box, or a second keypoint. 試す gets the crop, the
    clip box, the keypoint and the reference point per clip; the heights stay out of a ``no_tables`` total."""
    models = {"clip": {"file": "c.pt", "task": "detect"}, "hgt": {"file": "h.pt", "task": "pose"}}
    spec = {"pitch": [20, 2, 2], "tol": [1, 1, 1]}
    pipeline = [
        {"id": "clips", "step": "detect_yolo", "model": "clip"},
        {
            "id": "height", "step": "clip_keypoint_offset", "source": "clips", "model": "hgt", "pad": 84,
            "reference": reference,
        },
        {"id": "p", "step": "pitch_chain", "chain": "clips", "append_tables": ["height"], "total": True,
         "total_of": "no_tables"},
        {"id": "t", "step": "tolerance_check", "source": "p", "spec": "pitch", "tol": "tol"},
    ]  # fmt: skip
    r = recipe(pipeline, [], models=models, spec=spec)

    def height(image: np.ndarray, **_: Any) -> list[PoseInstance]:
        mid = image.shape[0] / 2  # crop y 0..162 (cut off at the top): middle 81, clip box middle 60
        return [PoseInstance(det(5, 5, 0, "item"), np.array([[10.0, mid + 20, 0.9], [10.0, mid + 10, 0.9]]))]

    fake = FakeBackend(
        detections={"clip": [det(300, 60, 0, "CLIPBLACK"), det(500, 60, 0, "CLIPBLACK")]},
        poses={"hgt": height},
    )
    res = run_recipe(r, fake, np.zeros((200, 1000, 3), np.uint8))
    out = {t.id: t.output for t in res.trace}
    assert out["height"]["values"] == [want, want]
    assert out["p"]["values"] == [20.0, want, want, 20.0]  # TOTAL = the clip pitch only
    first = out["height"]["clips"][0]
    assert first["box"] == [204, 0, 396, 162] and first["clip"] == [288.0, 42.0, 312.0, 78.0]
    assert first["kp"] == [214.0, 101.0]
    assert (
        first["ref"]
        == {"crop_centre": [300.0, 81.0], "box_centre": [300.0, 60.0], "keypoint": [214.0, 91.0]}[reference]
    )


def test_clip_height_reference_keypoint_needs_two() -> None:
    """reference: keypoint with a model that found only one keypoint: that clip has no height (NG)."""
    models = {"clip": {"file": "c.pt", "task": "detect"}, "hgt": {"file": "h.pt", "task": "pose"}}
    pipeline = [
        {"id": "clips", "step": "detect_yolo", "model": "clip"},
        {
            "id": "height",
            "step": "clip_keypoint_offset",
            "source": "clips",
            "model": "hgt",
            "reference": "keypoint",
        },
    ]
    fake = FakeBackend(
        detections={"clip": [det(300, 100, 0, "C")]},
        poses={"hgt": [PoseInstance(det(5, 5, 0, "item"), np.array([[10.0, 50.0, 0.9]]))]},
    )
    out = {t.id: t.output for t in run_recipe(recipe(pipeline, [], models=models), fake).trace}
    assert out["height"]["values"] == [None] and out["height"]["clips"][0]["kp"] is None


def test_part_files_are_parsed_again_only_when_changed(tmp_path: Path) -> None:
    """The library reuses a parsed part file while it is unchanged, re-reads it after an edit, and each caller
    gets its own copy (changing one does not change the cache)."""
    from aikensa.engine.library import PartLibrary

    f = tmp_path / "parts" / "P1.yaml"
    f.parent.mkdir()
    f.write_text("part_number: A\nname: {ja: x}\n", encoding="utf-8")
    lib = PartLibrary(tmp_path / "parts")
    a = lib.files()["P1"]
    a.raw["part_number"] = "changed by a caller"
    assert lib.files()["P1"].raw["part_number"] == "A"
    f.write_text("part_number: BB\nname: {ja: x}\n", encoding="utf-8")
    assert lib.files()["P1"].raw["part_number"] == "BB"


def test_inference_values_edit_only_their_line(tmp_path: Path) -> None:
    """Setting a step's confidence in a commented part file (flow + block YAML) changes just that text; a
    value a variant overrides is changed in the variant; trial values apply without a file."""
    from aikensa.core.paths import AppPaths
    from aikensa.engine.inference_settings import apply_values, inference_steps
    from aikensa.engine.part_edit import set_step_values

    src = PARTS / "DAILY_CHECK" / "GAUGE" / "GAUGE_100MM.yaml"
    f = tmp_path / "GAUGE_100MM.yaml"
    f.write_bytes(src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))  # a Windows checkout
    paths = AppPaths(home=tmp_path, data_dir=tmp_path / "data")
    reasons = load_reasons(REPO_ROOT / "config" / "reasons.yaml")
    before = f.read_text(encoding="utf-8").split("\n")
    set_step_values(load_part_file(f), "2_SEAM", "detect", {"conf": 0.35, "image_size": 1280}, reasons, paths)
    after = f.read_text(encoding="utf-8").split("\n")
    changed = [(a, b) for a, b in zip(before, after, strict=False) if a != b]
    assert len(after) == len(before) + 1  # image_size added as one line
    assert any(b.strip() == "conf: 0.35" for _, b in changed)
    pf = load_part_file(f)
    for v in pf.variants:  # the detect step is shared: every position
        p = next(s for s in pf.resolve(v).pipeline if s.id == "detect").params
        assert (p["conf"], p["image_size"]) == (0.35, 1280)
    assert "# the whole shared crop" in "\n".join(after)  # comments kept
    data = f.read_bytes()
    assert data.count(b"\n") == data.count(b"\r\n")  # line endings kept
    # a variant override is edited where it lives
    t = f.read_text(encoding="utf-8").replace(
        "steps: { gauge: { roi: { rect: [0, 0, 1890, 1342] } } }", "steps: { detect: { conf: 0.6 } }", 1
    )
    t = t.replace("    steps: { gauge: { roi: { rect: [2100, 0, 1890, 1342] } } }", "", 1)
    f.write_text(t, encoding="utf-8")
    set_step_values(load_part_file(f), "1_LEFT", "detect", {"conf": 0.7}, reasons, paths)
    pf = load_part_file(f)
    step = {v: next(s for s in pf.resolve(v).pipeline if s.id == "detect") for v in pf.variants}
    confs = {v: s.params["conf"] for v, s in step.items()}
    assert confs == {"1_LEFT": 0.7, "2_SEAM": 0.35, "3_RIGHT": 0.35}
    assert set_step_values(pf, "1_LEFT", "detect", {"conf": 0.7}, reasons, paths) is None  # nothing to change
    # trial values (検出ビューア): a recipe copy, the file is not touched
    r = apply_values(pf.resolve("2_SEAM"), {"detect": {"conf": 0.2, "imgsz": 640}})
    s = next(x for x in inference_steps(compile_recipe(r, reasons)) if x["step"] == "detect")
    assert (s["conf"], s["imgsz"], s["size_key"]) == (0.2, 640, "image_size")
    with pytest.raises(ValueError):
        apply_values(pf.resolve("2_SEAM"), {"detect": {"imgsz": 16}})
