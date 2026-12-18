"""Tests for the S1 derived products, the S1 viewer archive and the
S1 series in the download bundle (#152).

The S1 run is built with a fake row function and the pass maps are faked
on the real 10 m grid (``s1.maps.pass_map`` monkeypatched), so no cache
and no network are needed. The optical publish is test_export's.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from test_export import data_dir, levels, pub  # noqa: F401  (fixtures)
from typer.testing import CliRunner

from smol_frontier import paths
from smol_frontier.classify import s1 as s1c
from smol_frontier.classify.display import decode_display_classes
from smol_frontier.cli import app
from smol_frontier.config import settings
from smol_frontier.publish import s1_viewer_export as sve
from smol_frontier.publish.documents import SCHEMA_VERSION, validate
from smol_frontier.s1 import derived, maps
from smol_frontier.s1 import series as s1_series
from smol_frontier.sources import opera
from smol_frontier.sources.opera import S1Pass

A = "S1A_T041_20240101T123400"  # optical GOOD that day
B = "S1A_T041_20240102T123400"  # optical DOUBTFUL that day
C = "S1A_T041_20240206T123400"  # after the optical publish's last date
D = "S1A_T078_20240102T004800"  # ASC: never in the viewer or the medians
E = "S1A_T041_20240218T123400"  # partial coverage: viewer only
F = "S1A_T041_20250105T123400"  # bed correction not applied: viewer only

_CORRECTED = {A: 10.0, B: 20.0, C: 30.0, D: 99.0, E: 500.0, F: None}
# WHY: pass A alone shows hyacinth on these pixels, and loses some of them
#   to the exposed-bed correction (class 5).
_HYACINTH_PX = 60
_REMOVED_PX = 10


def _row(item_id: str) -> dict[str, object]:
    s1_pass = S1Pass.from_item_id(item_id)
    corrected = _CORRECTED[item_id]
    row = {column: None for column in s1_series.COLUMNS}
    row.update(
        date=s1_pass.date.isoformat(),
        datetime_utc=s1_pass.datetime_utc.isoformat(),
        orbit=s1_pass.orbit,
        item_id=item_id,
        hyacinth_raw_ha=corrected if corrected is not None else 5.0,
        pct_reservoir_raw=1.0,
        valid_frac=0.9 if item_id == E else 1.0,
        method="threshold_regime",
        rule=s1c.RULE,
        threshold_db=-15.5,
        level_regime="FULL",
        bed_applied=corrected is not None,
        bed_reason="" if corrected is not None else "no SIH level for 2025-01-05",
        level_m=2015.0 if corrected is not None else None,
        margin_m=2015.1 if corrected is not None else None,
        expected_bed_ha=0.0 if corrected is not None else None,
        removed_ha=0.0 if corrected is not None else None,
        hyacinth_corrected_ha=corrected,
        pct_reservoir_corrected=None if corrected is None else corrected / 10,
        bed_regime="FULL" if corrected is not None else "NO_LEVEL",
        flags={D: "ASC_LATE", E: "PARTIAL_COVERAGE"}.get(item_id, ""),
        official_use=s1_pass.orbit == "DESC",
        granules="g1",
        sha256=hashlib.sha256(item_id.encode()).hexdigest(),
    )
    return row


def _fake_map(calls: list[str]):
    grid = s1c.s1_grid()
    inside = np.argwhere(grid.inside)

    def fake(row: dict[str, object]) -> maps.PassMap:
        calls.append(str(row["item_id"]))
        class_map = np.where(grid.inside, s1c.CLASS_WATER, 0).astype(np.uint8)
        if row["item_id"] == A:
            rows, cols = inside[:_HYACINTH_PX].T
            class_map[rows, cols] = s1c.CLASS_HYACINTH
            rows, cols = inside[:_REMOVED_PX].T
            class_map[rows, cols] = settings.CLASS_BED_REMOVED
        return maps.PassMap(class_map, grid.transform, grid.crs)

    return fake


@pytest.fixture
def optical(pub: Path) -> Path:  # noqa: F811
    """The optical publish read for optical_good_same_day."""
    return pub


@pytest.fixture
def s1_run(monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(s1_series, "last_day_with_level", lambda: date(2026, 12, 31))
    passes = [S1Pass.from_item_id(i) for i in (A, B, C, D, E, F)]
    return s1_series.build_s1_run(
        passes, run_id="r1", process_fn=lambda p: _row(p.item_id)
    )


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(maps, "pass_map", _fake_map(seen))
    return seen


def _invoke(*args: str):
    return CliRunner().invoke(app, list(args))


def _sums_verify(out: Path) -> None:
    for line in (out / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest, name


# --- s1 derive ----------------------------------------------------------------


def test_derived_rows_keep_desc_with_data_bed_and_full_coverage(s1_run) -> None:
    _, rows = s1_series.read_run(s1_run)
    assert [r["item_id"] for r in derived.derived_rows(rows)] == [A, B, C]


def test_derive_writes_desc_quartiles_per_year_and_month(s1_run, calls) -> None:
    result = _invoke("s1", "derive")
    assert result.exit_code == 0, result.output
    out = paths.s1_derived_dir()
    assert sorted(p.name for p in out.iterdir()) == sorted(derived.DERIVED_FILES)
    annual = (out / "desc_annual.csv").read_text().splitlines()
    assert annual[0].split(",") == list(derived.STAT_COLUMNS)
    sha = json.loads((s1_run / "manifest.json").read_text())["series_sha256"]
    assert annual[1:] == [f"r1,{sha},2024,3,20.0,15.0,25.0,2.0,1.5,2.5"]
    monthly = (out / "desc_monthly.csv").read_text().splitlines()[1:]
    assert [line.split(",")[2:] for line in monthly] == [
        ["2024-01", "2", "15.0", "12.5", "17.5", "1.5", "1.25", "1.75"],
        ["2024-02", "1", "30.0", "30.0", "30.0", "3.0", "3.0", "3.0"],
    ]
    assert sorted(calls) == [A, B, C]
    _sums_verify(out)


def test_heatmap_is_the_share_of_valid_passes_with_hyacinth(s1_run, calls) -> None:
    assert _invoke("s1", "derive").exit_code == 0
    out = paths.s1_derived_dir()
    grid = s1c.s1_grid()
    inside = np.argwhere(grid.inside)
    with rasterio.open(out / "presence_frequency.tif") as src:
        frequency, valid = src.read(1), src.read(2)
        assert src.tags()["effective_resolution_m"] == "30"
        assert src.transform == grid.transform
    hit = tuple(inside[_REMOVED_PX:_HYACINTH_PX].T)
    removed = tuple(inside[:_REMOVED_PX].T)
    assert np.allclose(frequency[hit], 1 / 3)
    assert np.all(frequency[removed] == 0)  # removed bed is valid, not hyacinth
    assert np.all(valid[grid.inside] == 3)
    assert np.all(np.isnan(frequency[~grid.inside]))
    with rasterio.open(out / "presence_frequency.png") as src:
        alpha = src.read(4)
    assert np.array_equal(alpha > 0, grid.inside)
    assert "30 m" in (out / "README.txt").read_text()


def test_presence_and_ramp_are_pure() -> None:
    maps_ = [np.array([[0, 1, 2]], np.uint8), np.array([[0, 2, 5]], np.uint8)]
    frequency, valid = derived.presence(maps_)
    assert np.isnan(frequency[0, 0])
    assert frequency[0, 1:].tolist() == [0.5, 0.5]
    assert valid.tolist() == [[0, 2, 2]]
    rgba = derived.heatmap_rgba(np.array([[np.nan, 0.0, 1.0]], np.float32))
    assert rgba[3].tolist() == [[0, 255, 255]]
    assert tuple(rgba[:3, 0, 2]) == (37, 52, 148)


def test_derive_refuses_without_a_complete_run(calls) -> None:
    result = _invoke("s1", "derive")
    assert result.exit_code == 2
    assert "no complete S1 run" in result.output
    assert not paths.s1_derived_dir().exists()


# --- export s1-viewer ---------------------------------------------------------


def _viewer(pub_dir: Path, *extra: str):
    return _invoke("export", "s1-viewer", "--from", str(pub_dir), *extra)


def _tree(out: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(out)): p.read_bytes() for p in out.rglob("*") if p.is_file()
    }


def test_viewer_has_one_folder_per_official_pass(s1_run, calls, optical) -> None:
    result = _viewer(optical)
    assert result.exit_code == 0, result.output
    out = paths.s1_viewer_dir()
    folders = sorted(p.name for p in out.iterdir() if p.is_dir())
    expected = [f"{_row(i)['date']}_{i}" for i in (A, B, C, E, F)]
    assert folders == expected  # never the ASC pass D
    for folder in folders:
        assert sorted(p.name for p in (out / folder).iterdir()) == sorted(
            sve.PASS_FILES
        )
    _sums_verify(out)


def test_viewer_files_validate_and_carry_the_precedence(s1_run, calls, optical) -> None:
    assert _viewer(optical).exit_code == 0
    out = paths.s1_viewer_dir()
    index = json.loads((out / "index.json").read_text())
    validate("s1_viewer_index", index)
    assert index["schema_version"] == SCHEMA_VERSION == "3.7.0"
    assert index["effective_resolution_m"] == 30
    assert index["precedence"] == sve.PRECEDENCE
    assert index["optical"]["last_date"] == "2024-01-05"
    good = {e["item_id"]: e["optical_good_same_day"] for e in index["passes"]}
    assert good == {A: True, B: False, C: None, E: None, F: None}
    for entry in index["passes"]:
        figures = json.loads((out / entry["folder"] / "figures.json").read_text())
        validate("s1_viewer_figures", figures)
        row = _row(entry["item_id"])
        assert figures["hyacinth_corrected_ha"] == row["hyacinth_corrected_ha"]
        assert figures["optical_good_same_day"] == good[entry["item_id"]]
        assert figures["effective_resolution_m"] == 30
        assert figures["run_id"] == "r1"
    figures_e = json.loads((out / f"2024-02-18_{E}" / "figures.json").read_text())
    assert figures_e["flags"] == ["PARTIAL_COVERAGE"]
    readme = (out / "README.txt").read_text()
    assert "never the" in readme and "takes precedence" in readme
    assert "ASC" in readme and "30 m" in readme


def test_classified_webp_decodes_to_the_pass_classes(s1_run, calls, optical) -> None:
    assert _viewer(optical).exit_code == 0
    path = paths.s1_viewer_dir() / f"2024-01-01_{A}" / "classified.webp"
    with rasterio.open(path) as src:
        classes = decode_display_classes(src.read())
    counts = np.bincount(classes.ravel(), minlength=6)
    assert counts[s1c.CLASS_HYACINTH] > 0
    assert counts[settings.CLASS_BED_REMOVED] > 0


def test_second_export_rebuilds_nothing_and_is_byte_identical(
    s1_run, calls, optical
) -> None:
    assert _viewer(optical).exit_code == 0
    first = _tree(paths.s1_viewer_dir())
    calls.clear()
    assert _viewer(optical).exit_code == 0
    assert calls == []
    assert _tree(paths.s1_viewer_dir()) == first


def test_a_tampered_map_or_other_config_is_rebuilt(
    s1_run, calls, optical, monkeypatch
) -> None:
    assert _viewer(optical).exit_code == 0
    out = paths.s1_viewer_dir()
    (out / f"2024-01-02_{B}" / "classified.webp").write_bytes(b"tampered")
    calls.clear()
    assert _viewer(optical).exit_code == 0
    assert calls == [B]
    monkeypatch.setattr(s1_series, "s1_config_hash", lambda: "0" * 64)
    calls.clear()
    assert _viewer(optical).exit_code == 0
    assert sorted(calls) == sorted([A, B, C, E, F])


def test_map_key_follows_the_content_inputs_and_bed_figures() -> None:
    row = _row(A)
    key = sve.map_key(row, {"flood_stage_tif": "x"})
    assert sve.map_key({**row, "run_id": "other"}, {"flood_stage_tif": "x"}) == key
    assert sve.map_key(row, {"flood_stage_tif": "y"}) != key
    assert sve.map_key({**row, "sha256": "1" * 64}, {"flood_stage_tif": "x"}) != key
    assert sve.map_key({**row, "removed_ha": 1.0}, {"flood_stage_tif": "x"}) != key


def test_viewer_refuses_without_an_optical_publish_and_keeps_the_previous(
    s1_run, calls, optical, tmp_path
) -> None:
    assert _viewer(optical).exit_code == 0
    before = _tree(paths.s1_viewer_dir())
    result = _viewer(tmp_path / "nowhere")
    assert result.exit_code == 2
    assert result.output.startswith("refused:")
    assert _tree(paths.s1_viewer_dir()) == before


def test_viewer_owns_its_layout_only() -> None:
    assert sve.owns(f"2024-01-01_{A}")
    assert sve.owns(f"2024-01-01_{A}/classified.webp")
    assert sve.owns("index.json")
    assert not sve.owns(f"2024-01-01_{A}/photo.webp")
    assert not sve.owns("2024-01-01_S2A_14QMH_20240101_0_L2A")


# --- pass_map refusals --------------------------------------------------------


def test_pass_map_refuses_an_uncached_or_changed_pass(monkeypatch) -> None:
    monkeypatch.setattr(opera, "load_pass", lambda item_id: None)
    with pytest.raises(maps.S1MapRefused, match="not in the S1 cache"):
        maps.pass_map(_row(A))
    monkeypatch.setattr(opera, "load_pass", lambda item_id: opera.NO_PRODUCT)
    with pytest.raises(maps.S1MapRefused, match="does not hash"):
        maps.pass_map(_row(A))


def test_pass_map_refuses_a_bed_correction_the_row_does_not_have(monkeypatch) -> None:
    row = _row(A)  # bed_applied true
    monkeypatch.setattr(opera, "load_pass", lambda item_id: opera.NO_PRODUCT)
    monkeypatch.setattr(opera, "content_sha256", lambda bands: row["sha256"])
    result = SimpleNamespace(
        raw=SimpleNamespace(hyacinth_ha=row["hyacinth_raw_ha"]),
        bed=SimpleNamespace(applied=False, reason="no SIH level for 2024-01-01"),
        level_m=None,
    )
    monkeypatch.setattr(s1c, "classify_pass", lambda s1_pass, bands: result)
    with pytest.raises(maps.S1MapRefused, match="no SIH level"):
        maps.pass_map(row)


def test_pass_map_refuses_a_foreign_cache(monkeypatch) -> None:
    def foreign(item_id: str) -> None:
        raise opera.ForeignCache("not an S1 pass of this cache")

    monkeypatch.setattr(opera, "load_pass", foreign)
    with pytest.raises(maps.S1MapRefused, match="cannot be read"):
        maps.pass_map(_row(A))


def test_a_pass_record_that_is_not_an_object_is_refused(s1_run, calls) -> None:
    (s1_run / "passes" / f"{A}.json").write_text("[]")
    result = _invoke("s1", "derive")
    assert result.exit_code == 2, result.output
    assert result.output.startswith("refused:")


def test_a_damaged_other_run_does_not_hide_the_newest(s1_run, calls) -> None:
    other = s1_run.parent / "r0"
    other.mkdir()
    (other / s1_series.SERIES_CSV).write_text("x\n")
    (other / s1_series.MANIFEST).write_text("{trunc")
    assert s1_series.product_run_dir() == s1_run
    assert _invoke("s1", "derive").exit_code == 0


def test_a_malformed_s1_manifest_never_blocks_the_optical_bundle(
    s1_run, optical, tmp_path
) -> None:
    (s1_run / s1_series.MANIFEST).write_text("null")
    out = tmp_path / "downloads"
    result = _bundle(optical, out)
    assert result.exit_code == 0, result.output
    assert not (out / "series_s1.csv").exists()


def test_a_run_missing_a_pass_record_is_refused_not_a_traceback(s1_run, calls) -> None:
    (s1_run / "passes" / f"{A}.json").unlink()
    result = _invoke("s1", "derive")
    assert result.exit_code == 2, result.output
    assert result.output.startswith("refused:")


def test_a_damaged_s1_run_never_blocks_the_optical_bundle(
    s1_run, optical, tmp_path, caplog
) -> None:
    (s1_run / "passes" / f"{A}.json").unlink()
    out = tmp_path / "downloads"
    result = _bundle(optical, out)
    assert result.exit_code == 0, result.output
    assert not (out / "series_s1.csv").exists()
    _sums_verify(out)
    assert "series_s1.csv left out of the bundle" in caplog.text


def test_products_prefer_the_catalogue_run_and_the_gate_the_reference(tmp_path) -> None:
    root = tmp_path / "series"
    for run_id, source in (("r1", "catalogue"), ("r2", "reference")):
        run = root / run_id
        run.mkdir(parents=True)
        (run / s1_series.SERIES_CSV).write_text("x\n")
        manifest = {"status": "complete", "source": source, "series_sha256": "-"}
        (run / s1_series.MANIFEST).write_text(json.dumps(manifest))
    assert s1_series.product_run_dir(root) == root / "r1"
    assert s1_series.latest_run_dir(root, s1_series.SOURCE_REFERENCE) == root / "r2"
    assert s1_series.latest_run_dir(root) == root / "r2"


# --- series_s1.csv in the download bundle ---------------------------------------


def _bundle(pub_dir: Path, out: Path):
    return _invoke("export", "series-csv", "--from", str(pub_dir), "--out", str(out))


def test_bundle_ships_the_s1_series_with_its_section(s1_run, optical, tmp_path) -> None:
    out = tmp_path / "downloads"
    assert _bundle(optical, out).exit_code == 0
    shipped = (out / "series_s1.csv").read_bytes()
    assert shipped == (s1_run / s1_series.SERIES_CSV).read_bytes()
    sums = (out / "SHA256SUMS").read_text()
    assert f"{hashlib.sha256(shipped).hexdigest()}  series_s1.csv" in sums
    _sums_verify(out)
    readme = (out / "README.txt").read_text()
    leeme = (out / "LEEME.txt").read_text(encoding="utf-8")
    assert "Sentinel-1 series (proof of concept)" in readme
    assert "neither improve nor replace" in readme and "30 m" in readme
    assert "Serie Sentinel-1 (prueba de concepto)" in leeme
    assert "no mejoran ni sustituyen" in leeme and "30 m" in leeme


def test_bundle_without_an_s1_run_is_unchanged(optical, tmp_path) -> None:
    out = tmp_path / "downloads"
    assert _bundle(optical, out).exit_code == 0
    assert not (out / "series_s1.csv").exists()
    assert "series_s1" not in (out / "SHA256SUMS").read_text()
    assert "Sentinel-1" not in (out / "README.txt").read_text()
