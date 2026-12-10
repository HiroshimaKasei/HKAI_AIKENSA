"""Part files live per PC in data/parts (not in git): a new PC starts empty; config/parts is adopted once."""

from __future__ import annotations

from pathlib import Path

from aikensa.core.paths import AppPaths
from aikensa.engine.library import Inspector, adopt_legacy_parts

PART = "schema: 1\npart_number: TP1\nname: {ja: テスト, en: Test}\n"


def _paths(tmp_path: Path) -> AppPaths:
    (tmp_path / "config").mkdir()
    return AppPaths(tmp_path, tmp_path / "data")


def test_parts_folder_is_per_pc_data(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    assert paths.parts_dir == tmp_path / "data" / "parts"
    assert paths.legacy_parts_dir == tmp_path / "config" / "parts"
    assert paths.part_history_dir == tmp_path / "data" / "part_history"  # never scanned as part files


def test_new_pc_has_no_parts(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    insp = Inspector(paths)
    assert insp.library.infos() == []
    assert not paths.parts_dir.exists()  # nothing invented; the first import creates it


def test_legacy_parts_are_adopted_once(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    old = paths.legacy_parts_dir / "TEST" / "M_T1"
    old.mkdir(parents=True)
    (old / "TP1.yaml").write_text(PART, encoding="utf-8")
    (old / "TP1.jpg").write_bytes(b"jpg")
    (paths.legacy_parts_dir / "README.md").write_text("old notes", encoding="utf-8")

    assert adopt_legacy_parts(paths) == 2
    new = paths.parts_dir / "TEST" / "M_T1"
    assert (new / "TP1.yaml").read_text(encoding="utf-8") == PART
    assert (new / "TP1.jpg").is_file()
    assert not (paths.parts_dir / "README.md").exists()
    assert not paths.parts_dir.with_name("parts.adopting").exists()

    # once data/parts exists it is the only source: deleting a part there must not bring it back
    (new / "TP1.yaml").unlink()
    (new / "TP1.jpg").unlink()
    assert adopt_legacy_parts(paths) == 0
    assert Inspector(paths).library.infos() == []


def test_adopted_by_the_inspector(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    old = paths.legacy_parts_dir / "TEST"
    old.mkdir(parents=True)
    (old / "TP1.yaml").write_text(PART, encoding="utf-8")
    assert [f for f in Inspector(paths).library.files()] == ["TP1"]


def test_nothing_adopted_without_part_files(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    paths.legacy_parts_dir.mkdir()
    (paths.legacy_parts_dir / "README.md").write_text("only notes", encoding="utf-8")
    assert adopt_legacy_parts(paths) == 0
    assert not paths.parts_dir.exists()
