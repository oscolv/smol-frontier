"""Golden test of the 2024 outbreak logistic study (issue #123).

``fixtures/logistic_2024_window.csv`` holds the 21 scenes dated 2024-07-29 to
2025-01-15 of run 20261119T200232 (``series_sha256``
a4f0473ffec7e28e63a9ab9a71c7a2b172511fbd3d0f0a2c91715a211a91dad5), copied
from its ``series.json``. They are the author's data, licensed CC BY 4.0.
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta

import numpy as np
import pytest

from smol_frontier.analysis import outbreak_2024
from smol_frontier.analysis.logistic import Band, aicc, fit_logistic
from smol_frontier.analysis.outbreak_2024 import (
    PLOT_END,
    WINDOW_START,
    AnalysisRefused,
    growth_curve,
    growth_fit,
    main_band,
    run_study,
    select_window,
)

# The comparison and robustness tables publish r to 5 decimals, so rel 1e-4
# (about 4e-6) is tighter than their rounding; they are checked to half a unit
# of the last published digit. The main r has a 7-digit reference (0.0441180).
R_TABLE_ABS = 5e-6


@pytest.fixture(scope="module")
def scenes(logistic_scenes) -> list[dict]:
    return logistic_scenes


@pytest.fixture(scope="module")
def study(scenes):
    return run_study(scenes, bootstrap_b=200)


def test_main_fit_matches_control_values(study):
    assert study.window.t.size == 17
    assert study.main.r == pytest.approx(0.04412, rel=1e-4)
    assert study.main.k == pytest.approx(766.48, rel=1e-4)
    assert study.main.a0 == pytest.approx(22.513, rel=1e-4)
    assert study.r_ci == pytest.approx((0.0364, 0.0538), abs=3e-4)
    assert study.k_ci == pytest.approx((650, 947), abs=3)
    assert study.rmse == pytest.approx(92.46, rel=1e-4)
    assert study.r2 == pytest.approx(0.8912, rel=1e-3)
    assert study.loo == pytest.approx(105.6, abs=0.05)
    main_row = study.models[0]
    assert main_row.name == "k_free_log"
    assert main_row.aicc == pytest.approx(198.672, rel=1e-4)
    assert main_row.aicc == pytest.approx(aicc(study.main, study.window.a))


def test_window_keeps_the_dip_and_lists_excluded_scenes(study):
    window = study.window
    assert window.dates[0] == date(2024, 7, 29)
    assert window.dates[-1] == date(2025, 1, 15)
    assert date(2024, 12, 11) in window.dates
    assert window.t[0] == 0.0
    assert [e[0] for e in window.excluded] == [
        date(2024, 8, 3),
        date(2024, 8, 13),
        date(2024, 8, 18),
        date(2024, 9, 12),
    ]
    assert window.excluded[0] == (date(2024, 8, 3), 14.85, "HIDDEN")


MODEL_TABLE = [
    ("k_free_log", 0.04412, 766.48, 1.47, 105.6, -44.9, 47.3, 133.0),
    ("k_free_additive", 0.04303, 792.88, 16.02, 106.7, 190.3, 67.5, 261.0),
    ("k_fixed_866_42", 0.04040, 866.42, 0.00, 101.1, 40.4, 48.9, 135.6),
    ("k_fixed_889_34", 0.03968, 889.34, 0.78, 103.9, 53.6, 49.4, 141.1),
]


@pytest.mark.parametrize("name, r, k, delta, loo, bias, bias_se, rmse", MODEL_TABLE)
def test_model_comparison(study, name, r, k, delta, loo, bias, bias_se, rmse):
    rows = {row.name: row for row in study.models}
    assert [row.name for row in study.models] == [m[0] for m in MODEL_TABLE]
    row = rows[name]
    assert row.fit.r == pytest.approx(r, abs=R_TABLE_ABS)
    assert row.fit.k == pytest.approx(k, rel=1e-4)
    assert row.delta_aicc == pytest.approx(delta, abs=0.05)
    assert row.loo_rmse == pytest.approx(loo, abs=0.05)
    assert row.forward.n == 8
    assert row.forward.bias == pytest.approx(bias, abs=0.05)
    assert row.forward.bias_se == pytest.approx(bias_se, abs=0.05)
    assert row.forward.rmse == pytest.approx(rmse, abs=0.05)
    low, high = row.r_ci
    assert low is not None and high is not None
    assert low < row.fit.r < high


ROBUSTNESS_TABLE = [
    ("huber_0_15", 0.04203, 826.0),
    ("cauchy_0_15", 0.04121, 847.1),
    ("without_2024_12_11", 0.04304, 825.4),
]


@pytest.mark.parametrize("name, r, k", ROBUSTNESS_TABLE)
def test_robustness(study, name, r, k):
    assert [row.name for row in study.robustness] == [m[0] for m in ROBUSTNESS_TABLE]
    row = {row.name: row for row in study.robustness}[name]
    assert row.fit.r == pytest.approx(r, abs=R_TABLE_ABS)
    assert row.fit.k == pytest.approx(k, rel=1e-4)
    low, high = row.r_ci
    assert low is not None and high is not None
    assert low < row.fit.r < high


def test_diagnostics(study):
    assert study.durbin_watson == pytest.approx(2.66, abs=0.005)
    assert study.shapiro_p == pytest.approx(0.041, abs=0.0005)
    assert study.shapiro_p_without_dip == pytest.approx(0.623, abs=0.0005)
    assert study.forward == study.models[0].forward


def test_profiles_and_band(study):
    for param in ("r", "k"):
        values, deviance = study.profiles[param]
        assert values.shape == deviance.shape == (81,)
        assert deviance.min() >= -1e-9
    grid, band = study.band
    assert grid[0] == 0.0
    assert grid[-1] == float((date(2025, 1, 15) - date(2024, 7, 29)).days)
    assert band.low.shape == band.high.shape == grid.shape
    assert (band.low <= band.high).all()


def test_raw_column_barely_moves(scenes):
    w = select_window(scenes, column="hyacinth_raw_ha")
    fit = fit_logistic(w.t, w.a, error="log")
    assert fit.r == pytest.approx(0.04408, rel=1e-4)
    assert fit.k == pytest.approx(767.6, rel=1e-4)


def test_study_has_no_raw_fit(study):
    assert not hasattr(study, "raw_fit")


def test_fewer_than_8_scenes_refuses_with_exit_3(scenes):
    full = [s for s in scenes if s["display_status"] == "FULL"][:7]
    with pytest.raises(AnalysisRefused) as excinfo:
        select_window(full)
    assert excinfo.value.exit_code == 3


def test_none_valued_scenes_are_left_out(scenes):
    edited = [dict(s) for s in scenes]
    edited[1]["hyacinth_corrected_ha"] = None  # 2024-08-03, HIDDEN
    window = select_window(edited)
    assert date(2024, 8, 3) not in [e[0] for e in window.excluded]
    assert window.t.size == 17


def test_growth_fit_is_none_without_the_2024_window(scenes):
    outside = [dict(s, date="2023-" + s["date"][5:]) for s in scenes]
    assert growth_fit(outside) is None


def test_growth_fit_matches_study_main(scenes, study):
    block = growth_fit(scenes)
    assert block == {
        "column": "hyacinth_corrected_ha",
        "error_model": "lognormal",
        "window": {"start": "2024-07-29", "end": "2025-01-15"},
        "n": 17,
        "r_per_day": round(study.main.r, 6),
        "r_ci95": {"low": round(study.r_ci[0], 6), "high": round(study.r_ci[1], 6)},
        "doubling_days": round(math.log(2) / study.main.r, 2),
        "doubling_ci95": {
            "low": round(math.log(2) / study.r_ci[1], 2),
            "high": round(math.log(2) / study.r_ci[0], 2),
        },
        "k_ha": round(study.main.k, 2),
        "rmse_ha": round(study.rmse, 2),
    }
    assert block["doubling_days"] == pytest.approx(15.71, abs=0.005)
    assert block["doubling_ci95"]["low"] == pytest.approx(12.88, abs=0.1)
    assert block["doubling_ci95"]["high"] == pytest.approx(19.04, abs=0.1)


def test_non_positive_full_area_refuses_with_exit_3(scenes):
    edited = [dict(s) for s in scenes]
    first_full = next(s for s in edited if s["display_status"] == "FULL")
    first_full["hyacinth_corrected_ha"] = 0.0
    with pytest.raises(AnalysisRefused) as excinfo:
        select_window(edited)
    assert excinfo.value.exit_code == 3


def test_growth_fit_is_none_on_non_positive_area(scenes):
    edited = [dict(s) for s in scenes]
    first_full = next(s for s in edited if s["display_status"] == "FULL")
    first_full["hyacinth_corrected_ha"] = 0.0
    assert growth_fit(edited) is None


def test_thin_forward_split_refuses_with_exit_3_but_growth_fit_runs(scenes):
    edited = [dict(s) for s in scenes]
    after = [
        s for s in edited if s["display_status"] == "FULL" and s["date"] > "2024-11-21"
    ]
    for scene in after[1:]:
        scene["display_status"] = "LOWER_BOUND"
    with pytest.raises(AnalysisRefused) as excinfo:
        run_study(edited, bootstrap_b=10)
    assert excinfo.value.exit_code == 3
    block = growth_fit(edited)
    assert block is not None
    assert block["n"] == 10


def test_scenes_outside_the_window_are_drawn_not_fitted(scenes):
    edited = [dict(s) for s in scenes]
    edited.append(
        {
            **edited[0],
            "date": "2025-01-20",
            "display_status": "LOWER_BOUND",
            "hyacinth_corrected_ha": 700.0,
        }
    )
    edited.append({**edited[0], "date": "2024-07-24", "hyacinth_corrected_ha": 30.0})
    # Outside the plotting range: neither fitted nor drawn.
    edited.append({**edited[0], "date": "2024-06-24", "hyacinth_corrected_ha": 40.0})
    edited.append({**edited[0], "date": "2025-03-16", "hyacinth_corrected_ha": 488.17})
    window = select_window(edited)
    assert date(2025, 1, 20) in [e[0] for e in window.excluded]
    assert date(2024, 7, 24) not in [e[0] for e in window.excluded]
    assert date(2024, 7, 24) not in window.dates
    assert window.context == ((date(2024, 7, 24), 30.0),)
    assert window.t.size == 17
    assert select_window(scenes).context == ()


def test_plot_band_extends_the_window_band(scenes, study):
    grid, band = study.band
    plot_grid, plot = study.plot_band
    assert WINDOW_START + timedelta(days=int(plot_grid[-1])) == PLOT_END
    assert np.array_equal(plot_grid[: grid.size], grid)
    assert np.array_equal(plot.low[: grid.size], band.low)
    assert np.array_equal(plot.high[: grid.size], band.high)
    # The same values as a band drawn on the window alone.
    alone_grid, alone = main_band(study.window, study.main, study.bootstrap_b)
    assert np.array_equal(alone_grid, grid)
    assert np.array_equal(alone.low, band.low)
    assert np.array_equal(alone.high, band.high)


def test_growth_curve_matches_the_study(scenes, study):
    # The study fixture draws study.bootstrap_b replicates; the same B and
    # the committed seed give the same band.
    block = growth_curve(scenes, bootstrap_b=study.bootstrap_b)
    grid, band = study.band
    assert block["a0_ha"] == round(study.main.a0, 2) == pytest.approx(22.51, abs=0.01)
    assert block["k_ci95"] == {
        "low": round(study.k_ci[0], 2),
        "high": round(study.k_ci[1], 2),
    }
    assert block["k_ci95"]["low"] == pytest.approx(650.24, abs=0.01)
    assert block["k_ci95"]["high"] == pytest.approx(946.54, abs=0.01)
    assert block["band_level"] == 0.95
    assert block["band_replicates"] == study.bootstrap_b - band.n_failed
    assert [p["date"] for p in block["points"]] == [
        d.isoformat() for d in study.window.dates
    ]
    assert [p["ha"] for p in block["points"]] == [round(v, 2) for v in study.window.a]
    assert len(block["points"]) == 17
    assert len(block["curve"]) == grid.size == 171
    assert (
        block["curve"][0]["date"] == "2024-07-29"
        and block["curve"][-1]["date"] == "2025-01-15"
    )
    assert [c["ha"] for c in block["curve"]] == [
        round(v, 2) for v in study.main.predict(grid)
    ]
    assert [c["band_low_ha"] for c in block["curve"]] == [round(v, 2) for v in band.low]
    assert [c["band_high_ha"] for c in block["curve"]] == [
        round(v, 2) for v in band.high
    ]
    json.dumps(block, allow_nan=False)


def test_growth_curve_leaves_out_hidden_scenes(scenes):
    dates = {p["date"] for p in growth_curve(scenes, bootstrap_b=5)["points"]}
    assert "2024-08-03" not in dates  # HIDDEN, drawn in the article F1 only


def test_growth_curve_is_none_with_growth_fit(scenes):
    outside = [dict(s, date="2023-" + s["date"][5:]) for s in scenes]
    assert growth_curve(outside) is None and growth_fit(outside) is None


def test_growth_curve_band_is_null_when_every_refit_fails(scenes, monkeypatch):
    def all_fail(t, a, fit, grid, b, seed):
        nan = np.full(np.shape(grid), np.nan)
        return Band(low=nan, high=nan.copy(), n_failed=b)

    monkeypatch.setattr(outbreak_2024, "bootstrap_band", all_fail)
    block = growth_curve(scenes, bootstrap_b=5)
    assert block["band_replicates"] == 0
    assert all(
        c["band_low_ha"] is None and c["band_high_ha"] is None for c in block["curve"]
    )
    assert all(c["ha"] is not None for c in block["curve"])
    json.dumps(block, allow_nan=False)


def test_growth_curve_k_bound_is_null_when_the_profile_does_not_cross(
    scenes, monkeypatch
):
    real = outbreak_2024.profile_interval

    def open_above(t, a, fit, param):
        low, high = real(t, a, fit, param)
        return (low, None) if param == "k" else (low, high)

    monkeypatch.setattr(outbreak_2024, "profile_interval", open_above)
    block = growth_curve(scenes, bootstrap_b=5)
    assert block["k_ci95"]["high"] is None
    assert block["k_ci95"]["low"] == pytest.approx(650.24, abs=0.01)
    assert growth_fit(scenes)["r_ci95"]["high"] is not None


def test_growth_blocks_fit_once_and_match_the_builders(logistic_scenes, monkeypatch):
    from smol_frontier.analysis import outbreak_2024

    calls = []
    real = outbreak_2024._published_fit
    monkeypatch.setattr(
        outbreak_2024,
        "_published_fit",
        lambda scenes: calls.append(1) or real(scenes),
    )
    fit_block, curve_block = outbreak_2024.growth_blocks(logistic_scenes, bootstrap_b=5)
    assert len(calls) == 1
    assert fit_block == outbreak_2024.growth_fit(logistic_scenes)
    assert curve_block == outbreak_2024.growth_curve(logistic_scenes, bootstrap_b=5)
