import io
import math
import zipfile
from datetime import date
from pathlib import Path

import pytest

from smol_frontier.hydro.curve import DEFAULT_CURVE_CSV_PATH
from smol_frontier.hydro.flood_map import DEFAULT_FLOOD_PATH, DEFAULT_GSW_PATH
from smol_frontier.hydro.levels import LevelRow
from smol_frontier.publish import export
from smol_frontier.publish.errors import PublishRefused
from smol_frontier.publish.hydro_inputs import (
    HYDRO_ZIP,
    hydro_inputs_zip,
    require_levels_match,
)

_DAY = date(2024, 6, 9)
# WHY the real holder: the longest name the README must fit in 79 columns.
_HOLDER = export._HOLDER
_LICENCE = "https://creativecommons.org/licenses/by/4.0/"
_MEMBERS = [
    "flood_stage.tif",
    "flood_stage.tif.json",
    "stage_area_curve.csv",
    "stage_area_curve.csv.json",
    "ENDHD.csv",
    "ENDHD.csv.json",
    "gsw_occurrence_endho_v1_4_2021.tif",
    "README.txt",
]


@pytest.fixture
def levels(tmp_path: Path) -> Path:
    path = tmp_path / "ENDHD.csv"
    path.write_bytes(b"level record bytes\r\n")
    path.with_name("ENDHD.csv.json").write_bytes(b'{"sidecar": true}\n')
    return path


def _zip(levels: Path) -> zipfile.ZipFile:
    return zipfile.ZipFile(
        io.BytesIO(hydro_inputs_zip(_DAY, _HOLDER, _LICENCE, levels))
    )


def _sidecar(path: Path) -> Path:
    return path.with_name(f"{path.name}.json")


def test_zip_name() -> None:
    assert HYDRO_ZIP == "hydro_inputs.zip"


def test_zip_members_in_order(levels: Path) -> None:
    assert _zip(levels).namelist() == _MEMBERS


def test_data_members_are_byte_identical(levels: Path) -> None:
    sources = {
        "flood_stage.tif": DEFAULT_FLOOD_PATH,
        "flood_stage.tif.json": _sidecar(DEFAULT_FLOOD_PATH),
        "stage_area_curve.csv": DEFAULT_CURVE_CSV_PATH,
        "stage_area_curve.csv.json": _sidecar(DEFAULT_CURVE_CSV_PATH),
        "ENDHD.csv": levels,
        "ENDHD.csv.json": _sidecar(levels),
        "gsw_occurrence_endho_v1_4_2021.tif": DEFAULT_GSW_PATH,
    }
    archive = _zip(levels)
    for name, source in sources.items():
        assert archive.read(name) == source.read_bytes(), name


def test_zip_is_deterministic_and_dated(levels: Path) -> None:
    first = hydro_inputs_zip(_DAY, _HOLDER, _LICENCE, levels)
    assert first == hydro_inputs_zip(_DAY, _HOLDER, _LICENCE, levels)
    for info in _zip(levels).infolist():
        assert info.date_time == (2024, 6, 9, 0, 0, 0)


def test_members_are_world_readable(levels: Path) -> None:
    for info in _zip(levels).infolist():
        assert (info.external_attr >> 16) & 0o777 == 0o644


def test_readme_states_rule_and_licences(levels: Path) -> None:
    text = _zip(levels).read("README.txt").decode("ascii")
    assert all(len(line) <= 79 for line in text.splitlines())
    for needle in ("CC BY 4.0", "Pekel", "29", "66", "margin", "-9999", _HOLDER):
        assert needle in text, needle


def test_readme_states_units_and_curve_range(levels: Path) -> None:
    text = _zip(levels).read("README.txt").decode("ascii")
    for needle in (
        "area_km2_p97_5",
        "area_km2_p2_5",
        "x 100",
        "model_error_km2",
        "2003.99 to 2018.50 m",
        "above 2018.50 m the margin equals h",
    ):
        assert needle in text, needle


def _row(day: date, level: float) -> LevelRow:
    return LevelRow(date=day, level_m=level, volume_hm3=60.0)


def test_levels_match_passes_with_newer_days() -> None:
    rows = [_row(_DAY, 2004.601), _row(date(2026, 11, 24), 2010.0)]
    require_levels_match([{"date": "2024-06-09", "level_m": 2004.60}], rows)


def test_levels_match_skips_null_level() -> None:
    require_levels_match([{"date": "2024-06-09", "level_m": None}], [])


def test_levels_match_refuses_mismatch() -> None:
    with pytest.raises(PublishRefused, match="2024-06-09"):
        require_levels_match(
            [{"date": "2024-06-09", "level_m": 2004.60}], [_row(_DAY, 2004.70)]
        )


def test_levels_match_refuses_missing_day() -> None:
    with pytest.raises(PublishRefused, match="2024-06-09"):
        require_levels_match([{"date": "2024-06-09", "level_m": 2004.60}], [])


def test_levels_match_refuses_nan_level() -> None:
    with pytest.raises(PublishRefused, match="2024-06-09"):
        require_levels_match(
            [{"date": "2024-06-09", "level_m": 2004.60}], [_row(_DAY, math.nan)]
        )
