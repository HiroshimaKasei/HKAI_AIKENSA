"""データ収集 (data acquisition): capture images only, into a folder (runtime/acquisition.py)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from aikensa.runtime import acquisition as acq_mod

from .test_part_transfer import PART, app_client, make_home


def _wait(pred, timeout: float = 5.0) -> bool:  # type: ignore[no-untyped-def]
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_settings_are_checked(tmp_path: Path) -> None:
    home = make_home(tmp_path / "h", part=PART)
    with app_client(home) as c:
        a = c.get("/api/acquisition").json()
        # default: a part's image region (not the whole canvas), the part selected for inspection
        assert a["settings"]["source"] == "part" and a["settings"]["part"] is None and not a["armed"]
        assert a["cameras"] == ["cam1"]
        c.put("/api/production/part", json={"recipe_id": "TP1/RH"})
        assert c.get("/api/acquisition").json()["settings"]["part"] == "TP1/RH"
        assert Path(a["target"]) == home / "data" / "datasets" / "dataset" and a["target_images"] == 0
        base = a["settings"]
        for bad in (
            {"folder": "../escape"},
            {"folder": "C:/x"},
            {"folder": ""},
            {"root": "relative/dir"},
            {"cameras": ["cam9"]},
            {"prefix": "a/b_"},
            {"format": "tiff"},
        ):
            assert c.put("/api/acquisition/settings", json={**base, **bad}).status_code == 422, bad
        root = tmp_path / "ds"
        a = c.put(
            "/api/acquisition/settings",
            json={**base, "root": str(root), "folder": "NEW\\OK", "prefix": "OK_", "format": "jpg"},
        ).json()
        assert a["settings"]["folder"] == "NEW/OK" and Path(a["target"]) == root / "NEW" / "OK"
        a = c.put("/api/acquisition/settings", json={**a["settings"], "root": "  "}).json()
        assert a["settings"]["root"] is None  # blank = back to data/datasets


def test_capture_saves_files_only(tmp_path: Path) -> None:
    home = make_home(tmp_path / "h", part=PART)
    root = tmp_path / "ds"
    with app_client(home) as c:
        base = c.get("/api/acquisition").json()["settings"]
        c.put(
            "/api/acquisition/settings",
            json={**base, "source": "cameras", "root": str(root), "folder": "NEW/OK", "prefix": "OK_"},
        )
        r = c.post("/api/acquisition/capture").json()
        assert (
            len(r["files"]) == 1 and r["files"][0].startswith("OK_") and r["files"][0].endswith("_cam1.png")
        )
        assert r["size"] == [320, 240] and r["total"] == 1
        assert (root / "NEW" / "OK" / r["files"][0]).is_file()
        assert [f["name"] for f in c.get("/api/acquisition/recent").json()] == r["files"]
        img = c.get(f"/api/acquisition/image/{r['files'][0]}?w=100")
        assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
        assert c.get("/api/acquisition/image/nope.png").status_code == 404
        for bad in ("x.txt", "C:x.png", "..%5Cx.png", "%2E%2E"):  # ("../x" never reaches the route)
            assert c.get(f"/api/acquisition/image/{bad}").status_code in (400, 404), bad
        acq = c.app.state.aikensa.runtime.acquisition  # type: ignore[attr-defined]
        for bad in ("..", r"..\x.png", "../x.png", r"C:\x.png"):
            with pytest.raises(acq_mod.AcquisitionError):
                acq.image_path(bad)
        assert c.get("/api/acquisition/folders").json() == [
            {"folder": "NEW", "images": 0},
            {"folder": "NEW/OK", "images": 1},
        ]
        # no inspection: no result rows, no counters
        assert c.get("/api/results").json() == []

        # the part's region of the merged canvas needs calibration: a clear error, nothing saved
        c.put(
            "/api/acquisition/settings", json={**base, "root": str(root), "source": "part", "part": "TP1/RH"}
        )
        r2 = c.post("/api/acquisition/capture")
        assert r2.status_code == 409
        assert c.get("/api/acquisition").json()["count"] == 1


def test_plc_button_captures_only_while_armed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = make_home(tmp_path / "h", part=PART)
    with app_client(home) as c:
        acq = c.app.state.aikensa.runtime.acquisition  # type: ignore[attr-defined]
        base = c.get("/api/acquisition").json()["settings"]
        c.put("/api/acquisition/settings", json={**base, "source": "cameras"})
        assert c.post("/api/acquisition/arm", json={"on": True}).json()["armed"]
        assert c.post("/api/io/sim/inputs/0", json={"pulse_ms": 100}).status_code == 204
        assert _wait(lambda: acq.count == 1), "the armed button should capture"
        assert c.get("/api/acquisition").json()["target_images"] == 1

        assert not c.post("/api/acquisition/arm", json={"on": False}).json()["armed"]
        time.sleep(0.3)  # the first pulse (100 ms) is released: the next press is a new edge
        before = c.app.state.aikensa.runtime._trigger_count  # type: ignore[attr-defined]
        c.post("/api/io/sim/inputs/0", json={"pulse_ms": 100})
        assert _wait(lambda: c.app.state.aikensa.runtime._trigger_count > before)  # type: ignore[attr-defined]
        time.sleep(0.2)
        assert acq.count == 1  # disarmed: the button went to production (no part: rejected), no capture

        # the lease runs out by itself when the page stops renewing it
        monkeypatch.setattr(acq_mod, "ARM_LEASE_S", 0.2)
        acq.arm(True)
        assert acq.armed()
        assert _wait(lambda: not acq.armed(), 2.0)


def test_browse_lists_folders_only(tmp_path: Path) -> None:
    """参照 dialog: the station's folders (names only), the drives without a path, bad paths refused."""
    home = make_home(tmp_path / "home", part=PART)
    d = tmp_path / "pick"
    for name in ("b_dir", "A_dir", ".hidden", "$RECYCLE.BIN"):
        (d / name).mkdir(parents=True)
    (d / "file.png").write_bytes(b"x")
    with app_client(home) as c:
        r = c.get("/api/acquisition/browse", params={"path": str(d)}).json()
        assert r == {"path": str(d), "parent": str(tmp_path), "dirs": ["A_dir", "b_dir"]}
        top = c.get("/api/acquisition/browse").json()
        assert top["path"] is None and top["parent"] is None and top["dirs"]
        assert c.get("/api/acquisition/browse", params={"path": "relative"}).status_code == 400
        missing = c.get("/api/acquisition/browse", params={"path": str(d / "nope" / "deeper")}).json()
        assert missing["path"] == str(d)  # not made yet (the default folder before a capture): its parent
