"""Tests for the Sentinel-1 classifier (pure functions + cached golden passes)."""

from datetime import date

import numpy as np
import pytest
import requests

from smol_frontier import paths
from smol_frontier.classify import s1
from smol_frontier.config import s1_settings
from smol_frontier.hydro.bed import BedCorrection
from smol_frontier.sources import opera
from smol_frontier.sources.opera import PassBands, S1Pass


def _db(value):
    return np.float32(10 ** (value / 10))


def _scene(shape=(40, 40), water=-25.0):
    vv = np.full(shape, _db(-18.0), np.float32)
    vh = np.full(shape, _db(water), np.float32)
    return vv, vh


def test_lee_filter_keeps_no_data_and_smooths_flat_areas():
    rng = np.random.default_rng(0)
    img = rng.gamma(4.0, 0.25, (30, 30)).astype(np.float32)
    img[:, :5] = 0
    out = s1.lee_filter(img, 3, 3.74)
    assert np.all(out[:, :5] == 0)
    assert out[:, 6:].std() < img[:, 6:].std()


def test_threshold_and_minimum_mapping_unit():
    vv, vh = _scene()
    vh[5:15, 5:15] = _db(-12.0)  # 100 px mat: kept
    vh[30:33, 30:33] = _db(-12.0)  # 9 px: below 25 px, removed
    result = s1.classify_bands(vv, vh, -18.0)
    assert result.method == "threshold_regime"
    assert result.hyacinth_ha == pytest.approx(1.0)
    assert result.mmu_removed_px == 9
    assert s1.hyacinth_ha_at(vv, vh, -18.0) == pytest.approx(result.hyacinth_ha)
    assert s1.hyacinth_ha_at(vv, vh, -26.0) == pytest.approx(16.0)


def test_no_data_below_twenty_valid_pixels():
    vv = np.zeros((10, 10), np.float32)
    vh = np.zeros((10, 10), np.float32)
    vv[0, :19] = vh[0, :19] = 1.0
    result = s1.classify_bands(vv, vh, -18.0)
    assert result.method == "no_data"
    assert result.hyacinth_ha == 0.0


def test_level_regime_and_thresholds():
    assert s1.level_regime(None) == "NO_LEVEL"
    assert s1.level_regime(50.0) == "FULL"
    assert s1.level_regime(50.01) == "EXPOSED_BED"
    assert s1_settings.vh_threshold_db("DESC", "FULL") == -15.5
    assert s1_settings.vh_threshold_db("ASC", "FULL") == -22.0
    assert s1_settings.vh_threshold_db("DESC", "EXPOSED_BED") == -18.0
    assert s1_settings.vh_threshold_db("ASC", "NO_LEVEL") == -21.0


def _bed(corrected, expected):
    return BedCorrection(
        True, "", 2010.0, 2010.5, expected, 0.0, corrected, corrected, 0.0, 0.0
    )


def test_official_marks():
    assert s1.official_marks("ASC", "threshold_regime", _bed(800.0, 0.0)) == (
        False,
        ["ASC_LATE"],
    )
    assert s1.official_marks("DESC", "no_data", _bed(0.0, 0.0)) == (False, [])
    assert s1.official_marks("DESC", "threshold_regime", _bed(700.01, 10.0)) == (
        True,
        ["DESC_MAT_HIGH"],
    )
    assert s1.official_marks("DESC", "threshold_regime", _bed(700.0, 10.0)) == (
        True,
        [],
    )
    assert s1.official_marks("DESC", "threshold_regime", _bed(301.0, 80.0)) == (
        True,
        ["DESC_DRY_LARGE"],
    )


# The author's series v2026-12-17 for three passes: DESC with exposed bed
# and a large mat, DESC with a full reservoir over 700 ha, ASC in the
# 30-70 ha limit band: (raw ha, corrected ha, official, flags, alt ha, sha).
_GOLDEN = {
    "S1A_T041_20250212T123421": (
        638.54, 622.07, True, ("REGIME_LIMIT", "DESC_DRY_LARGE"), 576.31,
        "e0c4814aef5d5725e10b069e2bce954d551512c691f02db33baa038a2f1597d8",
    ),
    "S1C_T041_20261030T123317": (
        701.70, 701.70, True, ("DESC_MAT_HIGH",), None,
        "18afb726e82a735cc20d279c2468a06e5d14465361e680eb6cbd527f9e990993",
    ),
    "S1A_T078_20170221T004834": (
        3.31, 2.81, False, ("RATIO_COHERENCE_LOW", "REGIME_LIMIT", "ASC_LATE"), 66.71,
        "e72dfdd2100724975f3fd6fe3a728c2e341caab48032e4cc975ddba230e0d233",
    ),
}  # fmt: skip


@pytest.mark.parametrize("item_id", sorted(_GOLDEN))
def test_golden_passes_match_the_reference(item_id):
    bands = opera.load_pass(item_id)
    if bands is None:
        pytest.skip(f"{item_id} not in the S1 cache (smolf s1 fetch)")
    raw, corrected, official, flags, alt, sha = _GOLDEN[item_id]
    assert opera.content_sha256(bands) == sha
    result = s1.classify_pass(S1Pass.from_item_id(item_id), bands)
    assert round(result.raw.hyacinth_ha, 2) == raw
    assert result.official_use is official
    assert result.flags == flags
    assert (
        None if result.alt_hyacinth_ha is None else round(result.alt_hyacinth_ha, 2)
    ) == alt
    # The corrected figure is a measured tolerance (docs/decisions.md 25):
    # at most 0.02 ha on the 911 reference passes.
    assert result.bed.hyacinth_corrected_ha == pytest.approx(corrected, abs=0.02)


def _cli(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from smol_frontier.cli import app

    monkeypatch.setattr(paths, "s1_dir", lambda: tmp_path / "s1out")
    monkeypatch.setattr(paths, "s1_cache_dir", lambda: tmp_path / "s1")
    return CliRunner(), app


_PASS_ID = "S1A_T041_20250212T123421"


def test_cli_classify_refuses_a_stale_level_record_with_exit_2(tmp_path, monkeypatch):
    runner, app = _cli(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "smol_frontier.cli.last_day_with_level", lambda: date(2020, 1, 1)
    )
    result = runner.invoke(app, ["s1", "classify", _PASS_ID])
    assert result.exit_code == 2
    assert "smolf levels update" in result.output


def test_cli_classify_never_reads_a_pass_off_the_catalogue(tmp_path, monkeypatch):
    runner, app = _cli(tmp_path, monkeypatch)

    def read_pass(s1_pass, session=None):
        pytest.fail("an uncatalogued pass id must not be read from ASF")

    monkeypatch.setattr(opera, "read_pass", read_pass)
    result = runner.invoke(app, ["s1", "classify", _PASS_ID])
    assert result.exit_code == 1
    assert "nor cached" in result.output


def test_cli_classify_rereads_a_catalogued_pass_missing_a_burst(tmp_path, monkeypatch):
    runner, app = _cli(tmp_path, monkeypatch)
    ur = "OPERA_L2_RTC-S1_T041-{}-IW1_20250212T123421Z_20250213T000000Z_S1A_30_v1.0"
    full = S1Pass.from_item_id(
        _PASS_ID, granules=(ur.format("087000"), ur.format("087001"))
    )
    opera.write_catalog([full], tmp_path / "s1out" / "catalog.csv")
    vv = np.ones(opera.WINDOW_SHAPE, np.float32)
    opera.save_pass(
        _PASS_ID, PassBands(vv, vv / 10, full.granules[:1], ("20250213T000000",))
    )
    seen = []

    def read_pass(s1_pass, session=None):
        seen.append(s1_pass.granules)
        raise requests.ConnectionError("CMR down")

    monkeypatch.setattr(opera, "read_pass", read_pass)
    result = runner.invoke(app, ["s1", "classify", _PASS_ID])
    assert seen == [full.granules]
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert f"error: {_PASS_ID}: CMR down" in result.output
