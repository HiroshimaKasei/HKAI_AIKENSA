"""Machine-local crop rectangles (Settings page) layered on the part file, per variant."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from aikensa.core.paths import AppPaths
from aikensa.engine.library import Inspector
from aikensa.engine.part_settings import PartRegions, apply_regions, check_rect, rect_steps, save_regions

REPO = Path(__file__).resolve().parents[2]
YA6A = REPO / "backend" / "tests" / "fixtures" / "library" / "NISSAN" / "M_J42U" / "828387YA6A.yaml"


@pytest.fixture
def paths(tmp_path: Path) -> AppPaths:
    parts = tmp_path / "data" / "parts" / "N"
    parts.mkdir(parents=True)
    shutil.copy(YA6A, parts / YA6A.name)
    (tmp_path / "config").mkdir()
    shutil.copy(REPO / "config" / "reasons.yaml", tmp_path / "config" / "reasons.yaml")
    return AppPaths(tmp_path, tmp_path / "data")


def katabu_rect(insp: Inspector, rid: str) -> list[int]:
    step = next(s for s in insp.compiled(rid).recipe.pipeline if s.id == "katabu_det")
    return list(step.params["roi"]["rect"])


def test_station_crop_overrides_the_part_file(paths: AppPaths) -> None:
    insp = Inspector(paths, station="lab")
    base = insp.library.recipe("828387YA6A/RH")
    assert [s["step"] for s in rect_steps(base)] == ["katabu_det"]
    assert katabu_rect(insp, "828387YA6A/RH") == [5350, 70, 480, 240]
    save_regions(
        paths, "lab", "828387YA6A", PartRegions(regions={"RH": {"katabu_det": (5300, 60, 480, 240)}})
    )
    assert katabu_rect(insp, "828387YA6A/RH") == [5300, 60, 480, 240]  # cache follows the settings file
    assert katabu_rect(insp, "828387YA6A/LH") == [560, 70, 480, 240]  # other variant untouched
    assert katabu_rect(Inspector(paths, station="7go"), "828387YA6A/RH") == [
        5350,
        70,
        480,
        240,
    ]  # per station
    assert katabu_rect(Inspector(paths), "828387YA6A/RH") == [
        5350,
        70,
        480,
        240,
    ]  # no station: part file only
    save_regions(paths, "lab", "828387YA6A", PartRegions(regions={}))
    assert len(list((paths.settings_dir / "lab" / "parts" / "history").glob("*.yaml"))) == 1
    # unknown steps (the part file changed) are ignored, other params of the roi are kept
    assert apply_regions(base, {"gone": (0, 0, 1, 1)}) == base


def test_crop_validation(paths: AppPaths) -> None:
    r = Inspector(paths).library.recipe("828387YA6A/RH")
    check_rect(r, "katabu_det", (0, 0, 6528, 431))
    with pytest.raises(ValueError, match="outside"):
        check_rect(r, "katabu_det", (6400, 0, 480, 240))
    with pytest.raises(ValueError, match="width, height"):
        check_rect(r, "katabu_det", (0, 0, 0, 10))
    with pytest.raises(KeyError):
        check_rect(r, "clips", (0, 0, 10, 10))
