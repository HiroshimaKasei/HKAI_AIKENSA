"""設定 → 領域: copy a crop to other parts, set crops on a saved merged canvas, readable part labels."""

from __future__ import annotations

import base64
import copy
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml

from aikensa.engine.library import display_number, vehicle_code
from aikensa.imageio import imwrite
from tests.test_part_transfer import PART, app_client, info, make_home


def _add_part(home: Path, name: str, part: dict[str, Any]) -> None:
    d = home / "data" / "parts" / "TEST" / "M_T1"
    (d / f"{name}.yaml").write_text(yaml.safe_dump(part, allow_unicode=True), encoding="utf-8")


def test_display_number_and_vehicle_code() -> None:
    assert display_number("82832W080PCLIPSOUNYUUKI", "828XXW0X0P_CLIPSOUNYUUKI") == "82832W080P"
    assert display_number("828387YA6A", "828387YA6A_KATABU_NASHI") == "828387YA6A"  # tag not repeated
    assert display_number("82832W080P", "828XXW0X0P") == "82832W080P"
    assert display_number("CLIP", "X_CLIP") == "CLIP"  # never an empty number
    assert vehicle_code("M_5A45") == "5A45" and vehicle_code("M_JC2D") == "JC2D"
    assert vehicle_code("GAUGE") == "GAUGE" and vehicle_code(None) is None


def test_part_info_has_display_number_and_vehicle(tmp_path: Path) -> None:
    home = make_home(tmp_path, part=PART)
    tagged = copy.deepcopy(PART) | {"part_number": "TP-RHCLIPKI"}
    _add_part(home, "TP1_CLIP_KI", tagged)
    with app_client(home) as c:
        p = info(c, "TP1_CLIP_KI/RH")
        assert p["part_number"] == "TP-RHCLIPKI" and p["display_number"] == "TP-RH"
        assert p["vehicle_code"] == "T1"
        assert info(c, "TP1/LH")["display_number"] == "TP-LH"


def test_copy_crop_to_other_parts(tmp_path: Path) -> None:
    home = make_home(tmp_path, part=PART)
    warped = copy.deepcopy(PART)  # same 200x60 part image, cut with 4 corners
    warped["image"] = {"warp": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "size": [200, 60]}
    small = copy.deepcopy(PART)
    small["image"] = {"rect": [0, 0, 100, 50]}
    _add_part(home, "TP2", copy.deepcopy(PART))
    _add_part(home, "TP3", warped)
    _add_part(home, "TP4", small)
    with app_client(home) as c:
        assert c.put("/api/parts/TP1/RH/geometry", json={"image_rect": [40, 30, 200, 60]}).status_code == 200
        targets = ["TP1/LH", "TP2/RH", "TP3/RH", "TP4/RH", "NOPE/RH", "TP1/RH"]
        r = c.post("/api/parts/TP1/RH/geometry/copy", json={"targets": targets})
        assert r.status_code == 200
        res = {o["recipe_id"]: o for o in r.json()}
        assert "TP1/RH" not in res  # the source itself is skipped
        assert res["TP1/LH"]["ok"] and res["TP2/RH"]["ok"] and res["TP3/RH"]["ok"]
        assert res["TP4/RH"]["ok"]  # another image size: the part image follows the frame (1:1)
        assert not res["NOPE/RH"]["ok"]
        for rid in ("TP1/LH", "TP2/RH"):  # saved in the part files (TP1: RH and LH share the crop)
            g = c.get(f"/api/parts/{rid}/geometry").json()
            assert g["image_rect"] == g["file_image_rect"] == [40, 30, 200, 60] and not g["local_image_rect"]
            assert g["mm_per_px"] == 0.5 and g["storage"] == "part_file"  # only the crop was asked for
        g = c.get("/api/parts/TP3/RH/geometry").json()  # rectangle -> 4 corners
        assert g["warp_quad"] == g["file_warp_quad"] == [[40, 30], [240, 30], [240, 90], [40, 90]]
        # TP2/LH and TP3/LH were not chosen: their shared crop stays, the targets got their own
        assert c.get("/api/parts/TP2/LH/geometry").json()["image_rect"] == [0, 0, 200, 60]
        assert c.get("/api/parts/TP3/LH/geometry").json()["warp_quad"] == [
            [0, 0],
            [200, 0],
            [200, 60],
            [0, 60],
        ]
        assert c.get("/api/parts/TP2/RH/geometry").json()["applies_to"] == ["RH"]
        assert sorted(c.get("/api/parts/TP1/RH/geometry").json()["applies_to"]) == ["LH", "RH"]

        # 4 corners -> rectangle only when they are not tilted
        c.put("/api/parts/TP3/LH/geometry", json={"warp_quad": [[10, 5], [210, 5], [210, 65], [10, 65]]})
        r = c.post("/api/parts/TP3/LH/geometry/copy", json={"targets": ["TP2/LH"]})
        assert r.json()[0]["ok"] and c.get("/api/parts/TP2/LH/geometry").json()["image_rect"] == [
            10,
            5,
            200,
            60,
        ]
        c.put("/api/parts/TP3/LH/geometry", json={"warp_quad": [[10, 5], [210, 9], [208, 69], [8, 65]]})
        r = c.post("/api/parts/TP3/LH/geometry/copy", json={"targets": ["TP2/LH"]})
        assert not r.json()[0]["ok"] and "tilted" in r.json()[0]["error"]
        bad = {"warp_quad": [[0, 0], [200, 60], [200, 0], [0, 60]]}  # crossed corners
        assert c.put("/api/parts/TP3/LH/geometry", json=bad).status_code == 422
        assert (
            c.put(
                "/api/parts/TP1/RH/geometry", json={"warp_quad": [[0, 0], [9, 0], [9, 9], [0, 9]]}
            ).status_code
            == 422
        )
        back = c.put("/api/parts/TP3/LH/geometry", json={"warp_quad": None}).json()
        assert not back["local_warp_quad"] and back["warp_quad"] == back["file_warp_quad"]

        c.put("/api/parts/TP1/RH/geometry", json={"mm_per_px": 0.52})
        r = c.post(
            "/api/parts/TP1/RH/geometry/copy",
            json={"targets": ["TP4/LH"], "area": False, "mm_per_px": True},
        )
        assert r.json() == [{"recipe_id": "TP4/LH", "ok": True, "error": None}]
        g = c.get("/api/parts/TP4/LH/geometry").json()
        assert g["mm_per_px"] == 0.52 and g["image_rect"] == [0, 0, 100, 50]
        assert c.get("/api/parts/TP4/RH/geometry").json()["image_rect"] == [40, 30, 200, 60]
        nothing = {"targets": ["TP2/LH"], "area": False}
        assert c.post("/api/parts/TP1/RH/geometry/copy", json=nothing).status_code == 422
        assert info(c, "TP3/RH")["image_size"] == [200, 60] and info(c, "TP4/LH")["image_size"] == [100, 50]
        assert info(c, "TP4/RH")["image_size"] == [200, 60]


def test_copy_crop_to_parts_of_another_size(tmp_path: Path) -> None:
    """A part of another image size takes the frame and its size at its own mm/px; refused per part when
    one of its windows would fall outside the new size."""
    home = make_home(tmp_path, part=PART)
    big = copy.deepcopy(PART)  # 4 corners, 300 x 80 at 1:1
    big["image"] = {"warp": [[1, 0, -10], [0, 1, -10], [0, 0, 1]], "size": [300, 80]}
    windowed = copy.deepcopy(PART)  # a rectangle with a window at x 250..290: needs >= 290 px
    windowed["image"] = {"rect": [0, 0, 300, 80]}
    windowed["pipeline"][0]["roi"] = {"rect": [250, 10, 40, 40]}
    _add_part(home, "TP5", big)
    _add_part(home, "TP6", windowed)
    with app_client(home) as c:
        assert c.put("/api/parts/TP1/RH/geometry", json={"image_rect": [40, 30, 200, 60]}).status_code == 200
        r = c.post("/api/parts/TP1/RH/geometry/copy", json={"targets": ["TP5/RH", "TP6/RH"]})
        res = {o["recipe_id"]: o for o in r.json()}
        assert res["TP5/RH"]["ok"], res
        g = c.get("/api/parts/TP5/RH/geometry").json()
        assert g["warp_quad"] == [[40, 30], [240, 30], [240, 90], [40, 90]]
        assert g["part_image_size"] == [200, 60]
        assert not res["TP6/RH"]["ok"] and "outside" in res["TP6/RH"]["error"]
        assert c.get("/api/parts/TP6/RH/geometry").json()["image_rect"] == [0, 0, 300, 80]  # unchanged
        # saving a smaller rectangle directly is refused the same way
        small = c.put("/api/parts/TP6/RH/geometry", json={"image_rect": [0, 0, 200, 80]})
        assert small.status_code == 422 and "raw" in small.json()["detail"]


def test_warp_crop_moves_the_part_image(tmp_path: Path) -> None:
    home = make_home(tmp_path, part=PART)
    warped = copy.deepcopy(PART)
    warped["image"] = {"warp": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "size": [200, 60]}
    _add_part(home, "TP3", warped)
    with app_client(home) as c:
        cw, ch = c.get("/api/parts/TP3/RH/geometry").json()["canvas_size"]
        canvas = np.zeros((ch, cw, 3), np.uint8)
        canvas[500:560, 1000:1200] = (0, 255, 0)  # the part now lies at x 1000, y 500
        imwrite(home / "data" / "samples" / "merged" / "default" / "s.png", canvas)
        q = [[1000, 500], [1200, 500], [1200, 560], [1000, 560]]
        assert c.put("/api/parts/TP3/RH/geometry", json={"warp_quad": q}).status_code == 200

        def green(rid: str) -> bool:
            r = c.get(f"/api/parts/{rid}/image.jpg", params={"sample": "s.png"})
            img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
            assert img.shape[:2] == (60, 200)
            return bool(img[30, 100, 1] > 200 and img[30, 100, 2] < 60)

        assert green("TP3/RH") and green("TP3/LH")  # one crop in the part file, shared by RH and LH
        # this variant only: LH back to its old corners, RH keeps the new ones
        back = [[0, 0], [200, 0], [200, 60], [0, 60]]
        g = c.put("/api/parts/TP3/LH/geometry", json={"warp_quad": back, "variant_only": True}).json()
        assert g["applies_to"] == ["LH"] and g["warp_quad"] == back
        assert green("TP3/RH") and not green("TP3/LH")


def test_crops_on_a_saved_merged_canvas(tmp_path: Path) -> None:
    home = make_home(tmp_path, part=PART)
    with app_client(home) as c:
        assert c.get("/api/merge/default/samples").json() == []
        cw, ch = c.get("/api/parts/TP1/RH/geometry").json()["canvas_size"]
        canvas = np.zeros((ch, cw, 3), np.uint8)
        canvas[0:60, 0:200] = (0, 0, 255)  # TP1's crop [0, 0, 200, 60] is red
        folder = home / "data" / "samples" / "merged" / "default"
        imwrite(folder / "20261209-184131-640.png", canvas)
        imwrite(folder / "small.png", canvas[:100, :100])

        names = [s["name"] for s in c.get("/api/merge/default/samples").json()]
        assert set(names) == {"20261209-184131-640.png", "small.png"}

        r = c.get("/api/parts/TP1/RH/image.jpg", params={"sample": "20261209-184131-640.png"})
        assert r.status_code == 200
        img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
        assert img.shape[:2] == (60, 200) and img[30, 100, 2] > 200 and img[30, 100, 0] < 60

        saved = "20261209-184131-640.png"
        r = c.get("/api/merge/default/snapshot.jpg", params={"sample": saved, "scale": 0.1})
        snap = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
        assert r.status_code == 200 and snap.shape[1] == round(cw * 0.1)

        assert c.get("/api/merge/default/snapshot.jpg", params={"sample": "small.png"}).status_code == 422
        assert c.get("/api/merge/default/snapshot.jpg", params={"sample": "../x.png"}).status_code == 422
        assert c.get("/api/parts/TP1/RH/image.jpg", params={"sample": "missing.png"}).status_code == 404


def test_rotated_crop_levels_a_tilted_part(tmp_path: Path) -> None:
    home = make_home(tmp_path, part=PART)
    _add_part(home, "TP2", copy.deepcopy(PART))
    with app_client(home) as c:
        g = c.put(
            "/api/parts/TP1/RH/geometry", json={"image_rect": [1000, 500, 200, 60], "rotation_deg": 10}
        ).json()
        assert (
            g["rotation_deg"] == 10
            and g["image_rect"] == [1000, 500, 200, 60]
            and g["part_image_size"] == [200, 60]
        )
        outline = np.array(g["outline"], np.float64)
        centre = outline.mean(axis=0)
        assert np.allclose(centre, [1100, 530], atol=0.2)
        top = outline[1] - outline[0]  # the top edge turned 10 deg clockwise (y down), same length
        assert np.isclose(np.degrees(np.arctan2(top[1], top[0])), 10, atol=0.1)
        assert np.isclose(np.hypot(*top), 200, atol=0.2)

        # a part lying tilted by 10 deg on the canvas comes out level and whole
        cw, ch = g["canvas_size"]
        canvas = np.zeros((ch, cw, 3), np.uint8)
        cv2.fillPoly(canvas, [np.round(outline).astype(np.int32)], (0, 255, 0))
        imwrite(home / "data" / "samples" / "merged" / "default" / "t.png", canvas)
        r = c.get("/api/parts/TP1/RH/image.jpg", params={"sample": "t.png"})
        img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
        assert img.shape[:2] == (60, 200)
        for y, x in ((4, 4), (4, 195), (55, 4), (55, 195), (30, 100)):
            assert img[y, x, 1] > 200, (y, x, img[y, x])

        r = c.post("/api/parts/TP1/RH/geometry/copy", json={"targets": ["TP2/RH"]})
        assert r.json()[0]["ok"] and c.get("/api/parts/TP2/RH/geometry").json()["rotation_deg"] == 10
        g = c.put("/api/parts/TP1/RH/geometry", json={"rotation_deg": 0}).json()
        assert g["rotation_deg"] == 0 and g["outline"] == [[1000, 500], [1200, 500], [1200, 560], [1000, 560]]
        assert c.put("/api/parts/TP1/RH/geometry", json={"rotation_deg": 60}).status_code == 422


def test_crop_tool_runs_one_window(tmp_path: Path) -> None:
    """切り出しツール: a step with a window (like YA6A's katabu crop) runs on that window only; a window being
    tried is not saved; the steps after it do not run."""
    from aikensa.inference.backend import Detection, FakeBackend

    part = copy.deepcopy(PART)
    part["models"]["mark"] = {"alias": "TP1/clip@current", "task": "detect"}
    part["pipeline"].insert(0, {"id": "mark_det", "step": "detect_yolo", "model": "mark",
                                "roi": {"rect": [100, 10, 60, 40]}})  # fmt: skip
    home = make_home(tmp_path, part=part)
    with app_client(home) as c:
        cw, ch = c.get("/api/parts/TP1/RH/geometry").json()["canvas_size"]
        canvas = np.zeros((ch, cw, 3), np.uint8)
        canvas[10:50, 100:160] = (0, 255, 0)  # the window is green
        imwrite(home / "data" / "samples" / "merged" / "default" / "s.png", canvas)
        fake = FakeBackend(
            detections={
                "mark": [Detection(5, 5, 25, 25, 1, "MARKING", 0.87, 15, 15)],
                "clip": [Detection(0, 0, 10, 10, 0, "c", 0.9, 5, 5)],
            }
        )
        c.app.state.aikensa.runtime.inspector._backend = fake  # type: ignore[attr-defined]

        w = {x["step"]: x for x in c.get("/api/parts/TP1/RH/regions").json()["windows"]}
        assert w["mark_det"]["kind"] == "rect" and w["mark_det"]["rect"] == [100, 10, 60, 40]
        assert w["raw"]["kind"] == "full" and "clips" not in w  # no model, no window

        r = c.post("/api/parts/TP1/RH/regions/mark_det/test", params={"sample": "s.png"}, json={})
        assert r.status_code == 200, r.text
        t = r.json()
        assert t["region"] == [100, 10, 60, 40] and t["image_size"] == [200, 60] and t["error"] is None
        (d,) = t["detections"]
        assert d["name"] == "MARKING" and d["conf"] == 0.87 and d["box"] == [5, 5, 25, 25]  # window coords
        img = cv2.imdecode(np.frombuffer(base64.b64decode(t["image_jpeg_b64"]), np.uint8), cv2.IMREAD_COLOR)
        assert img.shape[:2] == (40, 60) and img[35, 50, 1] > 200  # the green window, boxes drawn on it
        assert [x["model"] for x in fake.calls] == ["mark"] and fake.calls[0]["shape"] == (40, 60, 3)

        # try another window (not saved)
        fake.calls.clear()
        r = c.post("/api/parts/TP1/RH/regions/mark_det/test", params={"sample": "s.png"},
                   json={"rect": [0, 0, 80, 30]})  # fmt: skip
        assert r.json()["region"] == [0, 0, 80, 30] and fake.calls[0]["shape"] == (30, 80, 3)
        assert c.get("/api/parts/TP1/RH/regions").json()["windows"][0]["rect"] == [100, 10, 60, 40]
        bad = c.post("/api/parts/TP1/RH/regions/mark_det/test", params={"sample": "s.png"},
                     json={"rect": [180, 0, 80, 30]})  # fmt: skip
        assert bad.status_code == 422  # outside the 200x60 part image
        assert c.post("/api/parts/TP1/RH/regions/nope/test", json={}).status_code == 404

        # a full-image step: the whole part image; a later step that fails does not matter
        r = c.post("/api/parts/TP1/RH/regions/raw/test", params={"sample": "s.png"}, json={}).json()
        assert r["region"] == [0, 0, 200, 60] and r["detections"][0]["name"] == "c"
        # a model that fails shows the error instead of a blank result
        fake.detections.pop("mark")
        r = c.post("/api/parts/TP1/RH/regions/mark_det/test", params={"sample": "s.png"}, json={}).json()
        assert r["detections"] == [] and "mark_det" in r["error"]


def test_keypoint_window_shows_finds_under_the_confidence_and_padding(tmp_path: Path) -> None:
    """A keypoint window that finds nothing at its confidence still shows what the model sees (grey, with
    its confidence); the padding is tried without saving, then saved into the part file."""
    from aikensa.inference.backend import Detection, FakeBackend, MaskInstance, PoseInstance

    part = copy.deepcopy(PART)
    part["models"]["tip"] = {"alias": "TP1/clip@current", "task": "pose"}
    part["models"]["seg"] = {"alias": "TP1/clip@current", "task": "segment"}
    part["pipeline"][:0] = [
        {"id": "tip", "step": "keypoint_point", "model": "tip", "conf": 0.6, "roi": {"rect": [0, 0, 60, 40]}},
        {
            "id": "seg",
            "step": "segment_presence",
            "model": "seg",
            "conf": 0.5,
            "roi": {"rect": [0, 0, 60, 40]},
        },
    ]
    home = make_home(tmp_path, part=part)
    with app_client(home) as c:
        cw, ch = c.get("/api/parts/TP1/RH/geometry").json()["canvas_size"]
        imwrite(home / "data" / "samples" / "merged" / "default" / "s.png", np.zeros((ch, cw, 3), np.uint8))
        weak = PoseInstance(Detection(10, 10, 30, 30, 0, "TIP", 0.3, 20, 20), np.array([[22.0, 18.0, 0.9]]))
        poly = np.array([[5.0, 5.0], [40.0, 5.0], [40.0, 30.0], [5.0, 30.0]])
        fake = FakeBackend(poses={"tip": [weak]}, segments={"seg": [MaskInstance(poly, 0.2)]},
                           detections={"clip": []})  # fmt: skip
        c.app.state.aikensa.runtime.inspector._backend = fake  # type: ignore[attr-defined]

        t = c.post("/api/parts/TP1/RH/regions/tip/test", params={"sample": "s.png"}, json={}).json()
        (d,) = t["detections"]
        assert d["below"] and d["conf"] == 0.3 and d["point"] == [22.0, 18.0]
        s = c.post("/api/parts/TP1/RH/regions/seg/test", params={"sample": "s.png"}, json={}).json()
        (m,) = s["detections"]
        assert m["below"] and m["polygon"][1] == [40.0, 5.0] and m["box"] == [5.0, 5.0, 40.0, 30.0]

        fake.calls.clear()  # padding tried, not saved
        c.post("/api/parts/TP1/RH/regions/seg/test", params={"sample": "s.png"}, json={"pad": 16})
        assert {x["shape"] for x in fake.calls if x["model"] == "seg"} == {(72, 92, 3)}
        w = {x["step"]: x for x in c.get("/api/parts/TP1/RH/regions").json()["windows"]}
        assert (w["seg"]["pad"], w["seg"]["pad_value"]) == (0, 255)

        r = c.put("/api/parts/TP1/RH/regions/seg/padding", json={"pad": 16, "pad_value": 0})
        assert r.status_code == 200, r.text
        w = {x["step"]: x for x in r.json()["windows"]}
        assert (w["seg"]["pad"], w["seg"]["pad_value"]) == (16, 0)
        saved = yaml.safe_load(next((home / "data" / "parts").rglob("*.yaml")).read_text("utf-8"))
        seg = next(s for s in saved["pipeline"] if s["id"] == "seg")
        assert seg["roi"]["pad"] == 16 and seg["roi"]["pad_value"] == 0
        r = c.put("/api/parts/TP1/RH/regions/seg/padding", json={"pad": 0, "pad_value": 255})
        saved = yaml.safe_load(next((home / "data" / "parts").rglob("*.yaml")).read_text("utf-8"))
        assert "pad" not in next(s for s in saved["pipeline"] if s["id"] == "seg")["roi"]
        assert c.put("/api/parts/TP1/RH/regions/nope/padding", json={"pad": 4}).status_code == 404
