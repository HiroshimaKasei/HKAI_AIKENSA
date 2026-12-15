"""領域・ウィンドウ: every window can be changed on the part page (whole / strip / rectangle / around)."""

from __future__ import annotations

import copy
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from aikensa.domain.recipe import load_part_file
from aikensa.engine.part_edit import edit_text
from aikensa.engine.part_settings import window_shape_values, window_shapes, window_steps
from tests.test_part_transfer import PART, app_client, make_home

LIBRARY = Path(__file__).parent / "fixtures" / "library"


def _step(pf: Any, variant: str | None, sid: str) -> Any:
    return next(s for s in pf.resolve(variant).pipeline if s.id == sid)


def _reshape(tmp_path: Path, rel: str, variant: str | None, sid: str, kind: str, **kw: Any) -> Any:
    """Apply a shape change to a copy of a fixture part file and load it again."""
    src = tmp_path / Path(rel).name
    if not src.exists():
        shutil.copy(LIBRARY / rel, src)
    pf = load_part_file(src)
    values = window_shape_values(pf.resolve(variant), sid, kind, **kw)
    src.write_text(edit_text(pf, src.read_text("utf-8"), variant, values), "utf-8")
    return load_part_file(src)


def test_which_shapes_each_step_can_have() -> None:
    assert window_shapes("keypoint_point") == ["full", "strip", "rect"]
    assert window_shapes("segment_presence") == ["full", "strip", "rect"]
    assert window_shapes("detect_sahi") == ["full", "strip", "rect"]
    assert window_shapes("region_classify") == ["strip", "rect"]  # its window may not be left out
    assert window_shapes("crop_classify") == ["around"]
    assert window_shapes("clip_keypoint_offset") == ["around"]
    assert window_shapes("pitch_chain") == []


def test_p13c_end_strips_can_be_changed(tmp_path: Path) -> None:
    """658207LE0A (P13C): the end keypoint windows are left / right strips; they become a rectangle, the
    whole image or a narrower strip; the clip-height margin around each clip can be changed too."""
    rel = "NISSAN/M_P13C/658207LE0A.yaml"
    pf = load_part_file(LIBRARY / rel)
    w = {x["step"]: x for x in window_steps(pf.resolve(None))}
    assert (w["end_l"]["kind"], w["end_l"]["strip"], w["end_l"]["px"]) == ("strip", "left", 2200)
    assert w["end_l"]["shapes"] == ["full", "strip", "rect"]
    assert (w["height"]["kind"], w["height"]["around"], w["height"]["px"]) == ("around", "pad", 84)
    assert w["clips_raw"]["kind"] == "full" and "rect" in w["clips_raw"]["shapes"]

    pf = _reshape(tmp_path, rel, None, "end_l", "rect", rect=(0, 0, 1800, 420))
    assert _step(pf, None, "end_l").params["roi"] == {"rect": [0, 0, 1800, 420]}
    pf = _reshape(tmp_path, rel, None, "end_l", "strip", strip="left", px=1500)
    assert _step(pf, None, "end_l").params["roi"] == {"strip": "left", "px": 1500}
    assert "roi: { strip: left, px: 1500 }," in (tmp_path / Path(rel).name).read_text("utf-8")
    pf = _reshape(tmp_path, rel, None, "end_l", "full")
    assert _step(pf, None, "end_l").params.get("roi") is None
    pf = _reshape(tmp_path, rel, None, "clips_raw", "rect", rect=(100, 0, 4000, 420))
    assert _step(pf, None, "clips_raw").params["roi"] == {"rect": [100, 0, 4000, 420]}
    pf = _reshape(tmp_path, rel, None, "height", "around", px=60)
    assert _step(pf, None, "height").params["pad"] == 60
    # the rest of the file is untouched
    assert _step(pf, None, "end_r").params["roi"] == {"strip": "right", "px": 2200}

    recipe = pf.resolve(None)
    with pytest.raises(ValueError, match="outside"):
        window_shape_values(recipe, "end_r", "rect", rect=(4000, 0, 1000, 420))  # image is 4790 wide
    with pytest.raises(ValueError, match="strip width"):
        window_shape_values(recipe, "end_r", "strip", strip="right", px=5000)
    with pytest.raises(ValueError, match="cannot have"):
        window_shape_values(recipe, "pitch", "rect", rect=(0, 0, 10, 10))
    with pytest.raises(KeyError):
        window_shape_values(recipe, "nope", "full")


def test_padded_window_keeps_its_padding(tmp_path: Path) -> None:
    """6582X7UX0A: a padded segmentation window keeps its 512 px padding as a strip or the whole image; the
    crop around each clip (crop_classify, fixed size) can be changed."""
    rel = "NISSAN/M_JC2D/6582X7UX0A.yaml"
    variant = next(iter(load_part_file(LIBRARY / rel).variants))
    pf = _reshape(tmp_path, rel, variant, "seg_l", "strip", strip="left", px=768)
    assert _step(pf, variant, "seg_l").params["roi"] == {"strip": "left", "px": 768, "pad": 512}
    pf = _reshape(tmp_path, rel, variant, "seg_l", "full")
    assert _step(pf, variant, "seg_l").params["roi"] == {"pad": 512}
    w = {x["step"]: x for x in window_steps(pf.resolve(variant))}
    assert (w["seg_l"]["kind"], w["seg_l"]["pad"]) == ("full", 512)
    crop = next(x for x in w.values() if x["step_type"] == "crop_classify")
    assert (crop["kind"], crop["around"], crop["px"]) == ("around", "size", 84)
    pf = _reshape(tmp_path, rel, variant, crop["step"], "around", px=96)
    assert _step(pf, variant, crop["step"]).params["crop"]["size"] == 96


def test_shape_route_saves_into_the_part_file(tmp_path: Path) -> None:
    """PUT …/regions/{step}/shape on a block-style part file: whole image -> strip -> rectangle -> whole."""
    part = copy.deepcopy(PART)
    part["models"]["tip"] = {"alias": "TP1/clip@current", "task": "pose"}
    part["pipeline"][:0] = [{"id": "tip", "step": "keypoint_point", "model": "tip", "conf": 0.6}]
    home = make_home(tmp_path, part=part)

    def saved() -> dict[str, Any]:
        doc = yaml.safe_load(next((home / "data" / "parts").rglob("TP1.yaml")).read_text("utf-8"))
        return next(s for s in doc["pipeline"] if s["id"] == "tip")

    with app_client(home) as c:
        w = {x["step"]: x for x in c.get("/api/parts/TP1/RH/regions").json()["windows"]}
        assert w["tip"]["kind"] == "full" and w["tip"]["shapes"] == ["full", "strip", "rect"]
        assert sorted(w["tip"]["applies_to"]) == ["LH", "RH"]

        url = "/api/parts/TP1/RH/regions/tip/shape"
        r = c.put(url, json={"kind": "strip", "strip": "right", "px": 50})
        assert r.status_code == 200, r.text
        w = {x["step"]: x for x in r.json()["windows"]}
        assert (w["tip"]["kind"], w["tip"]["strip"], w["tip"]["px"]) == ("strip", "right", 50)
        assert saved()["roi"] == {"strip": "right", "px": 50}

        r = c.put(url, json={"kind": "rect", "rect": [10, 5, 60, 40]})
        assert r.status_code == 200, r.text
        assert saved()["roi"] == {"rect": [10, 5, 60, 40]}
        # now an ordinary rectangle window: the rectangle editor sees it
        assert "tip" in {s["step"] for s in r.json()["steps"]}

        assert c.put(url, json={"kind": "rect", "rect": [150, 0, 100, 40]}).status_code == 422  # 200 wide
        assert c.put(url, json={"kind": "around", "px": 10}).status_code == 422
        assert c.put("/api/parts/TP1/RH/regions/nope/shape", json={"kind": "full"}).status_code == 404

        r = c.put(url, json={"kind": "full"})
        assert r.status_code == 200, r.text
        assert "roi" not in saved()


def test_window_test_tries_a_shape_and_full_image_padding(tmp_path: Path) -> None:
    """The window test runs a shape being tried (nothing saved); a whole-image window can be padded."""
    import numpy as np

    from aikensa.imageio import imwrite
    from aikensa.inference.backend import FakeBackend

    part = copy.deepcopy(PART)
    part["models"]["tip"] = {"alias": "TP1/clip@current", "task": "pose"}
    part["pipeline"][:0] = [{"id": "tip", "step": "keypoint_point", "model": "tip", "conf": 0.6}]
    home = make_home(tmp_path, part=part)
    with app_client(home) as c:
        cw, ch = c.get("/api/parts/TP1/RH/geometry").json()["canvas_size"]
        imwrite(home / "data" / "samples" / "merged" / "default" / "s.png", np.zeros((ch, cw, 3), np.uint8))
        fake = FakeBackend(poses={"tip": []}, detections={"clip": []})
        c.app.state.aikensa.runtime.inspector._backend = fake  # type: ignore[attr-defined]

        url = "/api/parts/TP1/RH/regions/tip/test"
        shape = {"kind": "strip", "strip": "left", "px": 70}
        r = c.post(url, params={"sample": "s.png"}, json={"shape": shape})
        assert r.status_code == 200, r.text
        assert r.json()["region"][2:] == [70, 60]
        assert {x["shape"] for x in fake.calls if x["model"] == "tip"} == {(60, 70, 3)}
        assert c.get("/api/parts/TP1/RH/regions").json()["windows"][0]["kind"] == "full"  # not saved

        r = c.put("/api/parts/TP1/RH/regions/tip/padding", json={"pad": 8, "pad_value": 0})
        assert r.status_code == 200, r.text
        w = {x["step"]: x for x in r.json()["windows"]}
        assert (w["tip"]["kind"], w["tip"]["pad"], w["tip"]["pad_value"]) == ("full", 8, 0)
        t = c.post(url, params={"sample": "s.png"}, json={}).json()  # whole image, padded 8 px
        assert t["region"] == [0, 0, 200, 60] and t["model_size"] == [216, 76]
