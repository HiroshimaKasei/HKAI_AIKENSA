"""画像を書き出す: the saved pictures of a part as one .zip (results/export.py, /api/image-export)."""

from __future__ import annotations

import asyncio
import csv
import io
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from aikensa.imageio import imwrite
from aikensa.results.export import plan_export, safe_name, stream_zip
from aikensa.results.images import image_paths
from aikensa.results.store import InspectionRow, ResultStore

REPO_ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 16, 10, 11, 12, 345000)
PART = "808387YA0A/RH"


def add(
    store: ResultStore, root: Path, status: str, ts: datetime = NOW, recipe: str = PART, **kw: Any
) -> int:
    """An inspection with both pictures on disk (``files`` = the kinds written)."""
    files = kw.pop("files", ("raw", "result"))
    paths = image_paths(ts, recipe, status)
    row: dict[str, Any] = {
        "ts": ts, "station": "test", "recipe_id": recipe, "part_number": "808387YA0A", "status": status,
        "reason": "CLIP_PITCH_NG" if status == "NG" else None, "inspector_id": "山田", "ppms": None,
        "input_status": "no_ppms", "trigger": "ui", "duration_ms": 12.3,
        "measurements": {"labels": ["P1"], "values": [20.123], "results": [status == "OK"]},
        "models": {}, "trace": [], "image_raw": paths.raw, "image_result": paths.result,
    }  # fmt: skip
    for i, kind in enumerate(files):
        imwrite(root / getattr(paths, kind), np.full((8, 8, 3), 40 + 90 * i, np.uint8))
    return store.add_inspection(InspectionRow(**{**row, **kw}))


@pytest.fixture
def station(home: Path) -> Any:
    """(client, runtime) with the reason texts; no part files: a part with results is enough."""
    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings

    (home / "config" / "reasons.yaml").write_bytes((REPO_ROOT / "config" / "reasons.yaml").read_bytes())
    app = create_app(Settings(station="test", home=home), configure_logging=False)
    with TestClient(app) as client:
        yield client, app.state.aikensa.runtime


def open_zip(client: TestClient, **params: Any) -> zipfile.ZipFile:
    r = client.get("/api/image-export.zip", params={"recipe_id": PART, **params})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip", r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    return z


def rows_of(z: zipfile.ZipFile) -> list[dict[str, str]]:
    raw = z.read("results.csv")
    assert raw.startswith(b"\xef\xbb\xbf")  # BOM, like the 検査結果 CSV
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def pictures(z: zipfile.ZipFile) -> list[str]:
    return [n for n in z.namelist() if n != "results.csv"]


def test_defaults_ok_and_ng_raw_only(station: Any) -> None:
    client, rt = station
    root = rt.images_root
    ok = add(rt.results, root, "OK")
    ng = add(rt.results, root, "NG", NOW + timedelta(seconds=1))
    add(rt.results, root, "RECHECK", NOW + timedelta(seconds=2))
    add(rt.results, root, "OK", NOW + timedelta(seconds=3), recipe="OTHER")
    add(rt.results, root, "OK", NOW + timedelta(seconds=4), files=())  # deleted after the retention days

    info = client.get("/api/image-export", params={"recipe_id": PART}).json()
    z = open_zip(client)
    a = f"808387YA0A_RH/OK/nama/20261216_101112_345_{ok}_OK_nama.jpg"
    b = f"808387YA0A_RH/NG/nama/20261216_101113_345_{ng}_NG_nama.jpg"
    assert pictures(z) == [a, b] and z.namelist()[-1] == "results.csv"
    assert z.read(a) == (root / image_paths(NOW, PART, "OK").raw).read_bytes()
    assert z.getinfo(a).compress_type == zipfile.ZIP_STORED and not z.getinfo(a).flag_bits & 0x08
    assert z.getinfo(a).date_time == (2026, 12, 16, 10, 11, 12)

    size = info.pop("bytes")
    assert size == sum(z.getinfo(n).file_size for n in (a, b))
    assert info == {
        "recipes": [PART], "inspections": 2, "pictures": 2, "missing": 1,
        "by_verdict": {"OK": 2, "NG": 1, "RECHECK": 1}, "file_name": "aikensa_test_808387YA0A_RH_all.zip",
    }  # fmt: skip
    # exactly the exported inspections, with the file of each picture
    rows = rows_of(z)
    assert [(r["id"], r["status"], r["image_nama"], r["image_kekka"]) for r in rows] == [
        (str(ok), "OK", a, ""), (str(ng), "NG", b, ""),
    ]  # fmt: skip
    assert rows[1]["reason_text"] and rows[1]["inspector"] == "山田" and rows[1]["values_mm"] == "20.12"
    # the same columns as the 検査結果 CSV, then the pictures
    plain = client.get("/api/results.csv").content.decode("utf-8-sig").splitlines()[0]
    assert z.read("results.csv").decode("utf-8-sig").splitlines()[0] == plain + ",image_nama,image_kekka"


def test_choices(station: Any) -> None:
    client, rt = station
    root = rt.images_root
    for i, status in enumerate(("OK", "NG", "RECHECK")):
        add(rt.results, root, status, NOW + timedelta(days=i))
    add(rt.results, root, "OK", recipe="808387YA0A/LH")
    add(rt.results, root, "NG", NOW + timedelta(seconds=9), files=("raw",))  # its result picture is gone

    def names(**params: Any) -> set[str]:
        return {n.rpartition("/")[0] for n in pictures(open_zip(client, **params))}

    assert names(ok=False) == {"808387YA0A_RH/NG/nama"}
    assert names(ok=False, ng=False, recheck=True) == {"808387YA0A_RH/RECHECK/nama"}
    assert names(ng=False, raw=False, result=True) == {"808387YA0A_RH/OK/kekka"}
    both = open_zip(client, ok=False, result=True)
    assert len(pictures(both)) == 3 and [bool(r["image_kekka"]) for r in rows_of(both)] == [True, False]
    # a period: both days included
    days = {"day_from": "2026-12-17", "day_to": "2026-12-18", "recheck": True}
    assert names(**days) == {"808387YA0A_RH/NG/nama", "808387YA0A_RH/RECHECK/nama"}
    r = client.get("/api/image-export", params={"recipe_id": PART, **days}).json()
    assert r["pictures"] == 2 and r["by_verdict"] == {"OK": 0, "NG": 1, "RECHECK": 1}
    assert r["file_name"] == "aikensa_test_808387YA0A_RH_20261217_20261218.zip"


def test_variants_of_the_same_file(home: Path) -> None:
    import yaml

    from aikensa.api.app import create_app
    from aikensa.core.settings import Settings
    from tests.test_production import TEST_PART

    d = home / "data" / "parts" / "TEST"
    d.mkdir(parents=True)
    part = {**TEST_PART, "variants": {"RH": {}, "LH": {}, "左": {}}}
    for name in ("TP1", "TP10"):
        (d / f"{name}.yaml").write_text(yaml.safe_dump(part, allow_unicode=True), encoding="utf-8")
    (home / "config" / "reasons.yaml").write_bytes((REPO_ROOT / "config" / "reasons.yaml").read_bytes())
    app = create_app(Settings(station="test", home=home), configure_logging=False)
    with TestClient(app) as client:
        rt = app.state.aikensa.runtime
        for i, recipe in enumerate(("TP1/RH", "TP1/LH", "TP1/左", "TP10/RH")):
            add(rt.results, rt.images_root, "OK", NOW + timedelta(seconds=i), recipe=recipe)
        one = client.get("/api/image-export", params={"recipe_id": "TP1/RH"}).json()
        assert one["recipes"] == ["TP1/RH"] and one["pictures"] == 1
        every = client.get("/api/image-export", params={"recipe_id": "TP1/RH", "variants": True}).json()
        assert every["recipes"] == ["TP1/LH", "TP1/RH", "TP1/左"] and every["pictures"] == 3
        assert every["file_name"] == "aikensa_test_TP1_all.zip"
        z = open_zip(client, recipe_id="TP1/RH", variants=True)
        assert {n.split("/")[0] for n in pictures(z)} == {"TP1_RH", "TP1_LH", "TP1_左"}
        # a Japanese name in the download's file name
        r = client.get("/api/image-export.zip", params={"recipe_id": "TP1/左"})
        assert "filename*=UTF-8''aikensa_test_TP1_%E5%B7%A6_all.zip" in r.headers["content-disposition"]


def test_refused(station: Any, tmp_path: Path) -> None:
    client, rt = station

    def get(path: str = "/api/image-export", **params: Any) -> Any:
        return client.get(path, params={"recipe_id": PART, **params})

    assert get().status_code == 404 and get("/api/image-export.zip").status_code == 404  # unknown part
    # a row that points outside the images folder is never followed
    secret = rt.images_root.parent / "secret.jpg"
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_bytes(b"x")
    add(rt.results, rt.images_root, "OK", files=(), image_raw="../secret.jpg", image_result=str(secret))
    r = get(result=True).json()
    assert r["pictures"] == 0 and r["missing"] == 2 and r["inspections"] == 0
    assert get("/api/image-export.zip", result=True).status_code == 404  # nothing to send
    add(rt.results, rt.images_root, "OK")
    empty = get(day_from="2020-01-01", day_to="2020-01-31").json()
    assert empty["pictures"] == 0 and empty["by_verdict"] == {"OK": 0, "NG": 0, "RECHECK": 0}
    assert get(ok=False, ng=False).status_code == 422 and get(raw=False).status_code == 422
    assert get(day_from="16.12.2026").status_code == 422


def test_made_while_sent_and_inspections_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "画像"
    st = ResultStore(tmp_path / "結果" / "r.sqlite3")
    for i in range(4):
        add(st, root, "OK", NOW + timedelta(seconds=i))
    monkeypatch.setattr(zipfile, "ZIP_FILECOUNT_LIMIT", 2)  # as if there were more than 65535 pictures
    monkeypatch.setattr(zipfile, "ZIP64_LIMIT", 1000)  # ... and more than 4 GB
    with st._lock:  # an inspection is writing: planning does not wait for it
        plan = plan_export(st, root, [PART], verdicts=["OK"], kinds=["nama"])
    assert len(plan.pictures) == 4
    running = [True]

    async def work() -> bytes:
        gen = stream_zip(plan.pictures, root, st, busy=lambda: running[0], reasons=None)
        first = asyncio.ensure_future(anext(gen))
        await asyncio.sleep(0.2)
        assert not first.done()  # waits for the inspection
        running[0] = False
        data = [await first]
        assert data[0].startswith(b"PK\x03\x04")  # the first picture is out before the next is read
        (root / plan.pictures[2].rel).unlink()  # deleted by the retention in the meantime
        data += [piece async for piece in gen]
        # a client that goes away: closing is all there is to do
        left = stream_zip(plan.pictures, root, st, busy=lambda: False, reasons=None)
        await anext(left)
        await left.aclose()  # type: ignore[attr-defined]
        return b"".join(data)

    body = asyncio.run(work())
    assert b"PK\x06\x06" in body  # zip64 end record
    z = zipfile.ZipFile(io.BytesIO(body))
    kept = [p.name for p in plan.pictures if p is not plan.pictures[2]]
    assert z.testzip() is None and pictures(z) == kept
    assert [r["image_nama"] for r in rows_of(z)] == kept
    for p in (root / plan.pictures[0].rel, st.file):
        assert p.exists()
    st.close()


def test_safe_names() -> None:
    assert safe_name("808387YA0A/RH") == "808387YA0A_RH"
    assert safe_name('部品:"1"?. ') == "部品__1__"
    assert safe_name("CON") == "_CON" and safe_name("nul.zip") == "_nul.zip" and safe_name("...") == "_"
