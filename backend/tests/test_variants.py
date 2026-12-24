"""バリエーション editor: add / edit / remove / reorder / 基本に戻す / 分ける, through the API
(docs/WORKFLOW_DESIGN.md §3.4.1)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import load_part_file
from aikensa.engine import variants as V
from aikensa.results.mysql_legacy import legacy_part_name
from tests.conftest import REPO_ROOT
from tests.test_part_transfer import PART, app_client, info, make_home, png

URL = "/api/part-files/TP1/variants"
LIBRARY = REPO_ROOT / "backend" / "tests" / "fixtures" / "library"


def _file(home: Path) -> Path:
    return home / "data" / "parts" / "TEST" / "M_T1" / "TP1.yaml"


def _ids(r: Any) -> list[str]:
    assert r.status_code == 200, r.text
    return [v["id"] for v in r.json()["variants"]]


def test_add_edit_reorder_reset_remove_and_undo(tmp_path: Path) -> None:
    part = copy.deepcopy(PART)
    part["variants"]["LH"]["spec"] = {"pitch": [21.0, 20.0, 41.0]}
    home = make_home(tmp_path, part=part)
    with app_client(home) as c:
        r = c.get(URL).json()
        # (the test file is written with sorted keys: LH first)
        assert [(v["id"], v["part_number"]) for v in r["variants"]] == [("LH", "TP-LH"), ("RH", "TP-RH")]
        assert r["variants"][0]["overrides"] == [{"path": ["spec", "pitch"], "text": "[21.0, 20.0, 41.0]"}]

        # 追加: a copy of LH's own values with its own identity
        body = {
            "id": "LH2",
            "part_number": "TP-LH2",
            "name_ja": "二",
            "name_en": "Two",
            "side": "LH",
            "copy_from": "LH",
        }
        assert _ids(c.post(URL, json=body)) == ["LH", "RH", "LH2"]
        lh2 = info(c, "TP1/LH2")
        assert lh2["part_number"] == "TP-LH2" and lh2["side"] == "LH"
        assert c.get("/api/parts/TP1/LH2/pitch").json()["table"]["spec"] == [21.0, 20.0, 41.0]
        assert c.post(URL, json={**body, "part_number": "TP-RH"}).status_code == 422  # number in use
        assert c.post(URL, json={**body, "id": "bad id"}).status_code == 422

        # 編集: rename + identity; its picture follows the new id
        assert c.put("/api/parts/TP1/LH2/thumbnail", content=png((0, 0, 255))).status_code == 200
        edit = {"id": "LH9", "part_number": "TP-LH9", "name_ja": "九", "name_en": "Nine", "side": "LH"}
        assert _ids(c.put(f"{URL}/LH2", json=edit)) == ["LH", "RH", "LH9"]
        assert (_file(home).parent / "TP1.LH9.jpg").is_file()
        assert info(c, "TP1/LH9")["thumbnail_source"] == "variant"
        assert c.get("/api/parts/TP1/RH/pitch").json()["table"]["spec"] == [20.0, 20.0, 40.0]  # others same

        # 並べ替え
        assert _ids(c.put(f"{URL}-order", json={"order": ["LH9", "RH", "LH"]})) == ["LH9", "RH", "LH"]
        assert [p["id"] for p in c.get("/api/parts").json()] == ["TP1/LH9", "TP1/RH", "TP1/LH"]
        assert c.put(f"{URL}-order", json={"order": ["RH"]}).status_code == 422

        # 基本に戻す: LH uses the base pitch again
        r = c.delete(f"{URL}/LH/override", params={"path": "spec.pitch"})
        assert (
            r.status_code == 200
            and next(v for v in r.json()["variants"] if v["id"] == "LH")["overrides"] == []
        )
        assert c.get("/api/parts/TP1/LH/pitch").json()["table"]["spec"] == [20.0, 20.0, 40.0]
        assert "LH: {" in _file(home).read_text(encoding="utf-8") or "LH:" in _file(home).read_text(
            encoding="utf-8"
        )

        # 削除, then 元に戻す brings it back (the usual undo of the part file)
        assert _ids(c.delete(f"{URL}/LH9")) == ["RH", "LH"]  # (in the order set above)
        assert c.post("/api/parts/TP1/RH/nominal/undo").status_code == 200
        assert _ids(c.get(URL)) == ["LH9", "RH", "LH"]


def test_selected_part_is_protected(tmp_path: Path) -> None:
    home = make_home(tmp_path, part=PART)
    with app_client(home) as c:
        assert c.put("/api/production/part", json={"recipe_id": "TP1/LH"}).status_code == 200
        assert c.get(URL).json()["selected"] == "TP1/LH"
        assert c.delete(f"{URL}/LH").status_code == 409
        edit = {"id": "LHX", "part_number": "TP-LH", "name_ja": "テスト部品", "name_en": "Test part"}
        assert c.put(f"{URL}/LH", json=edit).status_code == 200  # renamed: the inspection follows it
        assert c.get("/api/production").json()["part"]["id"] == "TP1/LHX"
        assert c.get(URL).json()["selected"] == "TP1/LHX"
        assert c.delete(f"{URL}/LHX").status_code == 409
        assert c.delete(f"{URL}/RH").status_code == 200  # another variant is fine
        assert c.delete(f"{URL}/LHX").status_code in (409, 422)  # the last one stays anyway


def test_first_variant_added_to_the_inspected_part(tmp_path: Path) -> None:
    part = {k: v for k, v in copy.deepcopy(PART).items() if k != "variants"}
    home = make_home(tmp_path, part=part)
    with app_client(home) as c:
        assert c.put("/api/production/part", json={"recipe_id": "TP1"}).status_code == 200
        body = {"id": "LH", "part_number": "TP-LH", "name_ja": "左", "side": "LH", "base_id": "RH"}
        assert _ids(c.post(URL, json=body)) == ["RH", "LH"]
        assert c.get("/api/production").json()["part"]["id"] == "TP1/RH"  # same part, new id
        assert c.get(URL).json()["selected"] == "TP1/RH"


def test_first_variant_names_the_current_part(tmp_path: Path) -> None:
    part = {k: v for k, v in copy.deepcopy(PART).items() if k != "variants"}
    home = make_home(tmp_path, part=part)
    with app_client(home) as c:
        body = {"id": "LH", "part_number": "TP-LH", "name_ja": "左", "side": "LH"}
        assert c.post(URL, json=body).status_code == 422  # the current part needs an id first
        assert _ids(c.post(URL, json={**body, "base_id": "RH"})) == ["RH", "LH"]
        assert c.post(URL, json={**body, "id": "LH3", "base_id": "RH"}).status_code == 422  # TP-LH is taken
        assert {p["id"]: p["part_number"] for p in c.get("/api/parts").json()} == {
            "TP1/RH": "TP-RH",
            "TP1/LH": "TP-LH",
        }


def test_split_into_its_own_file(tmp_path: Path) -> None:
    home = make_home(tmp_path, part=PART)
    with app_client(home) as c:
        assert c.put("/api/parts/TP1/LH/thumbnail", content=png((0, 255, 0))).status_code == 200
        r = c.post(f"{URL}/LH/split", json={"file_id": "TP1_LH"})
        assert _ids(r) == ["RH"]
        new = _file(home).parent / "TP1_LH.yaml"
        raw = yaml.safe_load(new.read_text(encoding="utf-8"))
        assert raw["part_number"] == "TP-LH" and "variants" not in raw
        assert (new.parent / "TP1_LH.jpg").is_file()
        ids = {p["id"]: p for p in c.get("/api/parts").json()}
        assert set(ids) == {"TP1/RH", "TP1_LH"} and ids["TP1_LH"]["valid"]
        assert c.post(f"{URL}/RH/split", json={"file_id": "TP1_LH"}).status_code == 422  # name taken


def test_a_variant_reports_under_its_own_part_number(tmp_path: Path) -> None:
    """658207UJ0A: LH was added to the file of RH and took over its MySQL name (legacy.result_dir): the rows
    of both sides were stored as RH."""
    part = {**copy.deepcopy(PART), "legacy": {"result_dir": "TP-RH", "widget": 12}}
    part["variants"] = {
        "RH": {},
        "OLD": {"part_number": "TP-OLD", "legacy": {"result_dir": "OLD_NAME"}},
        "SAME": {"part_number": "TP-S", "legacy": {"result_dir": "TP-S"}},
    }
    home = make_home(tmp_path, part=part)

    def names() -> dict[str, str]:
        pf = load_part_file(_file(home))
        return {v: legacy_part_name(pf.resolve(v)) for v in pf.variants}

    first = {"RH": "TP-RH", "OLD": "OLD_NAME", "SAME": "TP-S"}  # a name written for the variant stays
    assert names() == first
    with app_client(home) as c:
        lh = {"id": "LH", "part_number": "TP-LH", "name_ja": "L", "name_en": "L", "side": "LH"}
        assert c.post(URL, json=lh).status_code == 200
        assert names() == {**first, "LH": "TP-LH"}
        assert c.put(f"{URL}/LH", json={**lh, "part_number": "TP-LH2"}).status_code == 200
        assert names()["LH"] == "TP-LH2"
        # a name written for the variant follows its number when it is that number; another name stays
        old = {"id": "OLD", "part_number": "TP-OLD2", "name_ja": "O", "name_en": "O", "side": None}
        assert c.put(f"{URL}/OLD", json=old).status_code == 200
        assert c.put(f"{URL}/SAME", json={**old, "id": "SAME", "part_number": "TP-S2"}).status_code == 200
        assert (names()["OLD"], names()["SAME"]) == ("OLD_NAME", "TP-S2")
        # a copy of a variant with a name of its own
        copied = {**lh, "id": "COPY", "part_number": "TP-COPY", "copy_from": "OLD"}
        assert c.post(URL, json=copied).status_code == 200
        assert names()["COPY"] == "TP-COPY"
        recipe = load_part_file(_file(home)).resolve("LH")
        assert recipe.legacy is not None and recipe.legacy.widget == 12  # the rest of the block still counts
        assert c.post(f"{URL}/LH/split", json={"file_id": "TP1_LH"}).status_code == 200
        alone = load_part_file(_file(home).parent / "TP1_LH.yaml")
        assert legacy_part_name(alone.resolve(None)) == "TP-LH2"


def test_no_two_parts_share_a_database_name() -> None:
    names: dict[str, str] = {}
    for path in sorted(LIBRARY.rglob("*.yaml")):
        pf = load_part_file(path)
        for v in pf.variants or [None]:
            r = pf.resolve(v)
            assert names.setdefault(legacy_part_name(r), r.id) == r.id


def test_every_library_file_round_trips() -> None:
    """On the real part files: removing an added variant gives the file back byte for byte, and a reorder
    there and back too (comments and layout kept)."""
    reasons = load_reasons(REPO_ROOT / "config" / "reasons.yaml")
    for path in sorted(LIBRARY.rglob("*.yaml")):
        pf = load_part_file(path)
        if not pf.variants:
            continue
        text = path.read_text(encoding="utf-8")
        added = V.add(pf, text, "ZZ_NEW", "ZZ-0001", "新", "New", None, copy_from=pf.variants[-1])
        new = V.check(pf, added, reasons, {})
        assert new.variants == [*pf.variants, "ZZ_NEW"], path
        assert V.remove(new, added, "ZZ_NEW") == text, path
        back = list(reversed(pf.variants))
        flipped = V.reorder(pf, text, back)
        assert V.check(pf, flipped, reasons, {}).variants == back, path
        pf2 = V.check(pf, flipped, reasons, {})
        assert V.reorder(pf2, flipped, pf.variants).rstrip("\n") == text.rstrip("\n"), path


def test_part_of_another_file_moves_in(tmp_path: Path) -> None:
    """他の品番から入力: the picked part leaves its own file (one part number = one part)."""
    home = make_home(tmp_path, part=PART)
    folder = _file(home).parent
    alone = {k: v for k, v in copy.deepcopy(PART).items() if k != "variants"}
    (folder / "TP2.yaml").write_text(yaml.safe_dump({**alone, "part_number": "TP-X"}), encoding="utf-8")
    (folder / "TP2.png").write_bytes(png((0, 0, 200)))
    two = {**copy.deepcopy(PART), "variants": {"A": {"part_number": "TP-A"}, "B": {"part_number": "TP-B"}}}
    (folder / "TP3.yaml").write_text(yaml.safe_dump(two), encoding="utf-8")
    with app_client(home) as c:
        x = {"id": "X", "part_number": "TP-X", "name_ja": "X", "side": None}
        assert c.post(URL, json=x).status_code == 422  # TP-X is TP2's: only a move may take it
        assert c.post(URL, json={**x, "move_from": "TP3/A"}).status_code == 422  # another part number
        assert c.put("/api/production/part", json={"recipe_id": "TP2"}).status_code == 200
        assert c.post(URL, json={**x, "move_from": "TP2"}).status_code == 409  # being inspected
        assert c.put("/api/production/part", json={"recipe_id": "TP1/RH"}).status_code == 200

        assert _ids(c.post(URL, json={**x, "move_from": "TP2"})) == ["LH", "RH", "X"]
        assert not (folder / "TP2.yaml").exists()  # a file that held only this part goes to the history
        assert len(list((home / "data" / "part_history" / "TP2" / "moved").glob("*-TP2.yaml"))) == 1
        assert (folder / "TP1.X.png").is_file() and not (folder / "TP2.png").exists()  # its picture

        b = {"id": "B", "part_number": "TP-B", "name_ja": "B", "side": None, "move_from": "TP3/B"}
        assert _ids(c.post(URL, json=b)) == ["LH", "RH", "X", "B"]
        assert _ids(c.get("/api/part-files/TP3/variants")) == ["A"]  # the file keeps its other variant
        numbers = {p["id"]: p["part_number"] for p in c.get("/api/parts").json()}
        assert numbers == {
            "TP1/RH": "TP-RH", "TP1/LH": "TP-LH", "TP1/X": "TP-X", "TP1/B": "TP-B", "TP3/A": "TP-A",
        }  # fmt: skip


def test_undo_keeps_the_inspected_part(tmp_path: Path) -> None:
    """元に戻す of a rename / of the first variant: the part being inspected follows (same part number), the
    answer is not an error although the variant it was asked for is gone."""
    part = {k: v for k, v in copy.deepcopy(PART).items() if k != "variants"}
    home = make_home(tmp_path, part=part)
    with app_client(home) as c:
        assert c.put("/api/production/part", json={"recipe_id": "TP1"}).status_code == 200
        body = {"id": "LH", "part_number": "TP-LH", "name_ja": "左", "side": "LH", "base_id": "RH"}
        assert _ids(c.post(URL, json=body)) == ["RH", "LH"]
        edit = {"id": "R", "part_number": "TP-RH", "name_ja": "右", "name_en": "Right", "side": "RH"}
        assert _ids(c.put(f"{URL}/RH", json=edit)) == ["R", "LH"]
        assert c.get("/api/production").json()["part"]["id"] == "TP1/R"

        # the part page's undo, asked for the variant that the undo takes away
        r = c.post("/api/parts/TP1/R/nominal/undo")
        assert r.status_code == 200, r.text
        assert r.json()["recipe_id"] == "TP1/RH"
        prod = c.get("/api/production").json()
        assert prod["part"]["id"] == "TP1/RH" and not prod["part"].get("error")

        # the variants card's undo: no variants any more, the part is TP1 again
        assert _ids(c.post(f"{URL[: -len('/variants')]}/undo")) == []
        prod = c.get("/api/production").json()
        assert prod["part"]["id"] == "TP1" and not prod["part"].get("error")
        assert c.post(f"{URL[: -len('/variants')]}/undo").status_code == 422  # nothing left to undo


def test_undo_without_the_part_unselects_it(tmp_path: Path) -> None:
    """The inspected part's number is gone after the undo: no part is selected (never a missing recipe id)."""
    home = make_home(tmp_path, part=PART)
    with app_client(home) as c:
        assert c.put("/api/production/part", json={"recipe_id": "TP1/LH"}).status_code == 200
        edit = {"id": "LH2", "part_number": "TP-LH2", "name_ja": "左", "name_en": "", "side": None}
        assert _ids(c.put(f"{URL}/LH", json=edit)) == ["LH2", "RH"]
        assert c.get("/api/production").json()["part"]["id"] == "TP1/LH2"
        assert _ids(c.post("/api/part-files/TP1/undo")) == ["LH", "RH"]
        # TP-LH2 is not in the file any more, TP-LH is another part number: the operator chooses again
        prod = c.get("/api/production").json()
        assert prod["part"] is None and prod["state"] == "no_part"


def test_pictures_follow_remove_rename_and_undo(tmp_path: Path) -> None:
    home = make_home(tmp_path, part=PART)
    folder = _file(home).parent
    with app_client(home) as c:
        assert c.put("/api/parts/TP1/LH/thumbnail", content=png((0, 0, 255))).status_code == 200
        assert (folder / "TP1.LH.jpg").is_file()

        # 削除: its picture goes to the history; a new LH does not get the old picture
        assert _ids(c.delete(f"{URL}/LH")) == ["RH"]
        assert not (folder / "TP1.LH.jpg").exists()
        body = {"id": "LH", "part_number": "TP-LH-NEW", "name_ja": "新", "side": "LH"}
        assert _ids(c.post(URL, json=body)) == ["RH", "LH"]
        assert info(c, "TP1/LH")["thumbnail_source"] != "variant"

        # 元に戻す twice: the new LH goes, the old one comes back with its picture
        assert _ids(c.post("/api/part-files/TP1/undo")) == ["RH"]
        assert _ids(c.post("/api/part-files/TP1/undo")) == ["LH", "RH"]
        assert (folder / "TP1.LH.jpg").is_file()
        assert info(c, "TP1/LH")["part_number"] == "TP-LH"

        # rename and undo: the picture follows there and back
        edit = {"id": "LH9", "part_number": "TP-LH", "name_ja": "部品", "name_en": "Part", "side": None}
        assert _ids(c.put(f"{URL}/LH", json=edit)) == ["LH9", "RH"]
        assert (folder / "TP1.LH9.jpg").is_file() and not (folder / "TP1.LH.jpg").exists()
        assert _ids(c.post("/api/part-files/TP1/undo")) == ["LH", "RH"]
        assert (folder / "TP1.LH.jpg").is_file() and not (folder / "TP1.LH9.jpg").exists()


def test_side_from_the_base_cannot_be_emptied(tmp_path: Path) -> None:
    part = copy.deepcopy(PART)
    part["side"] = "RH"
    part["variants"]["LH"]["side"] = "LH"
    home = make_home(tmp_path, part=part)
    with app_client(home) as c:
        lh = {"id": "LH", "part_number": "TP-LH", "name_ja": "部品", "name_en": "Part", "side": None}
        r = c.put(f"{URL}/LH", json=lh)  # its own LH would go and the base's RH come back
        assert r.status_code == 422, r.text
        assert next(v for v in c.get(URL).json()["variants"] if v["id"] == "LH")["side"] == "LH"
        assert c.put(f"{URL}/RH", json={**lh, "id": "RH", "part_number": "TP-RH"}).status_code == 422
        assert _ids(c.put(f"{URL}/LH", json={**lh, "side": "RH"})) == ["LH", "RH"]  # a side is fine
