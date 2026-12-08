from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from aikensa.domain.station import StationConfig, list_station_ids, load_station
from tests.conftest import REPO_ROOT

STATIONS = REPO_ROOT / "config" / "stations"


@pytest.mark.parametrize("station_id", list_station_ids(STATIONS))
def test_shipped_station_files_are_valid(station_id: str) -> None:
    cfg = load_station(STATIONS, station_id)
    assert cfg.id == station_id
    assert cfg.cameras


def test_expected_stations_exist() -> None:
    assert {"dev", "7go", "23go"} <= set(list_station_ids(STATIONS))


def _base(**over: Any) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": "x",
        "name": "x",
        "cameras": [{"id": "cam1", "driver": "synthetic"}],
        "io": {"driver": "sim"},
    }
    d.update(over)
    return d


def test_unknown_driver_rejected() -> None:
    with pytest.raises(ValidationError):
        StationConfig.model_validate(_base(cameras=[{"id": "cam1", "driver": "magic"}]))


def test_unknown_field_rejected() -> None:
    with pytest.raises(ValidationError):
        StationConfig.model_validate(_base(cameraz=[]))


def test_duplicate_camera_ids_rejected() -> None:
    cams = [{"id": "cam1", "driver": "synthetic"}, {"id": "cam1", "driver": "synthetic"}]
    with pytest.raises(ValidationError, match="duplicate camera ids"):
        StationConfig.model_validate(_base(cameras=cams))


def test_trigger_bit_must_exist() -> None:
    io = {"driver": "sim", "input_count": 4, "trigger": {"input": 5}}
    with pytest.raises(ValidationError, match="trigger input bit"):
        StationConfig.model_validate(_base(io=io))


def test_id_must_match_file_name(tmp_path: Path) -> None:
    text = "id: b\nname: b\ncameras: [{id: c, driver: synthetic}]\nio: {driver: sim}\n"
    (tmp_path / "a.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="must match"):
        load_station(tmp_path, "a")
