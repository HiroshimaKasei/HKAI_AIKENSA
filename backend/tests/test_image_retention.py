"""Inspection image retention: old day folders of images are deleted, nothing else (temp dirs only)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from aikensa.core.events import EventBus
from aikensa.core.paths import AppPaths
from aikensa.results.images import delete_old_images, image_usage
from aikensa.runtime.image_retention import ImageRetention


def _write(p: Path, size: int = 10) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)
    return p


def _tree(root: Path) -> dict[str, Path]:
    return {
        "old_nama": _write(root / "20261101" / "PART_A" / "080000_000_OK_nama.jpg", 100),
        "old_kekka": _write(root / "20261101" / "PART_A" / "080000_000_OK_kekka.jpg", 50),
        "old_note": _write(root / "20261101" / "PART_A" / "notes.txt"),  # not an image: kept
        "edge": _write(root / "20261110" / "PART_A" / "090000_000_NG_nama.jpg"),  # exactly 30 days: kept
        "new": _write(root / "20261209" / "PART_B" / "100000_000_NG_kekka.jpg"),
        "other": _write(root / "keep_me" / "x.jpg"),  # not a day folder: never touched
        "bad_day": _write(root / "20261399" / "x.jpg"),  # not a date: never touched
    }


def test_delete_old_images_only_touches_old_day_folders(tmp_path: Path) -> None:
    root = tmp_path / "images"
    f = _tree(root)
    db = _write(tmp_path / "db" / "aikensa.sqlite3")  # next to the images dir: never touched

    res = delete_old_images(root, 30, today=date(2026, 12, 10))

    assert res.deleted_files == 2 and res.freed_bytes == 150 and res.failed == 0
    assert not f["old_nama"].exists() and not f["old_kekka"].exists()
    assert f["old_note"].exists()  # only image files go; the folder stays because it is not empty
    assert res.days == []
    for k in ("edge", "new", "other", "bad_day"):
        assert f[k].exists(), k
    assert db.exists()

    f["old_note"].unlink()
    _write(root / "20261020" / "P" / "a_nama.jpg")
    res = delete_old_images(root, 30, today=date(2026, 12, 10))
    assert res.deleted_files == 1 and res.days == ["20261020", "20261101"]  # emptied folders are removed
    assert not (root / "20261101").exists() and not (root / "20261020").exists()


def test_keep_zero_means_keep_forever(tmp_path: Path) -> None:
    root = tmp_path / "images"
    f = _tree(root)
    assert delete_old_images(root, 0, today=date(2030, 1, 1)).deleted_files == 0
    assert all(p.exists() for p in f.values())
    assert delete_old_images(tmp_path / "missing", 30).deleted_files == 0  # no images dir yet


def test_image_usage(tmp_path: Path) -> None:
    root = tmp_path / "images"
    _tree(root)
    u = image_usage(root)
    assert u.files == 4 and u.bytes == 100 + 50 + 10 + 10  # images in day folders only
    assert (u.oldest_day, u.newest_day) == ("2026-11-01", "2026-12-09")
    assert image_usage(tmp_path / "missing").files == 0


def test_retention_setting_per_pc(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path, tmp_path / "data")
    root = paths.data_dir / "images"
    _write(root / "20200101" / "P" / "a_nama.jpg")
    ret = ImageRetention(paths, "dev", 30, root, EventBus())
    s = ret.settings()
    assert (s["keep_images_days"], s["station_keep_images_days"], s["local"]) == (30, 30, False)
    assert s["usage"]["files"] == 1 and s["last_cleanup"] is None

    s = ret.set_keep_days(0)  # keep forever on this PC
    assert s["keep_images_days"] == 0 and s["local"]
    assert (paths.settings_dir / "dev" / "storage.yaml").is_file()
    assert ret.run_once()["deleted_files"] == 0

    ret.set_keep_days(None)  # back to the station file: 30 days
    out = ret.run_once()
    assert out["deleted_files"] == 1 and out["keep_images_days"] == 30
    assert ret.settings()["last_cleanup"]["days"] == ["20200101"]
