"""Tests for the logistic fit core (`analysis/logistic.py`)."""

import numpy as np
import pytest

from smol_frontier.analysis.logistic import (
    Band,
    Fit,
    FitFailed,
    ForwardResult,
    aicc,
    bootstrap_band,
    durbin_watson,
    fit_logistic,
    forward_validation,
    log_likelihood,
    log_residuals,
    logistic,
    loo_rmse,
    profile_curve,
    profile_cutoff,
    profile_deviance,
    profile_interval,
    r_squared,
    rmse_ha,
)

T = np.arange(0, 170, 10.0)


def _lognormal(sigma: float, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return logistic(T, 0.045, 780.0, 20.0) * np.exp(rng.normal(0, sigma, T.size))


def test_logistic_starts_at_a0_and_tends_to_k():
    out = logistic(np.array([0.0, 1e4]), 0.045, 780.0, 20.0)
    assert out[0] == pytest.approx(20.0)
    assert out[1] == pytest.approx(780.0)


def test_recovers_synthetic_lognormal():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a)
    assert fit.r == pytest.approx(0.045, rel=0.15)
    assert fit.k == pytest.approx(780.0, rel=0.15)
    assert fit.n == T.size
    assert fit.n_free == 3
    assert fit.error == "log"
    assert fit.loss == "linear"
    assert not fit.k_fixed


def test_ssr_is_the_plain_sum_of_squared_log_residuals():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a)
    expected = float(np.sum((np.log(fit.predict(T)) - np.log(a)) ** 2))
    assert fit.ssr == pytest.approx(expected, rel=1e-12)


def test_noiseless_fit_does_not_crash():
    a = logistic(T, 0.045, 780.0, 20.0)
    fit = fit_logistic(T, a)
    assert fit.r == pytest.approx(0.045, rel=1e-6)
    assert np.isfinite(aicc(fit, a))
    assert np.isfinite(log_likelihood(fit, a))


def test_fit_on_bound_raises():
    with pytest.raises(FitFailed, match="bound"):
        fit_logistic(T, np.full(T.size, 5000.0))  # K pinned at 3000


def test_jacobian_term_makes_log_model_win_on_lognormal_data():
    a = _lognormal(0.3)
    log_fit = fit_logistic(T, a, error="log")
    add_fit = fit_logistic(T, a, error="additive")
    assert add_fit.error == "additive"
    assert aicc(log_fit, a) < aicc(add_fit, a)


def test_log_likelihood_matches_the_formula():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a)
    n = T.size
    expected = -n / 2 * (np.log(2 * np.pi * fit.ssr / n) + 1) - np.sum(np.log(a))
    assert log_likelihood(fit, a) == pytest.approx(expected, rel=1e-12)
    k = fit.n_free + 1
    expected_aicc = -2 * expected + 2 * k + 2 * k * (k + 1) / (n - k - 1)
    assert aicc(fit, a) == pytest.approx(expected_aicc, rel=1e-12)


def test_k_fixed_fit_has_two_free_parameters():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a, k_fixed=866.42)
    assert fit.k == 866.42 and fit.n_free == 2
    assert fit.k_fixed


def test_start_from_a_fit_reaches_the_same_optimum():
    a = _lognormal(0.1)
    main = fit_logistic(T, a)
    again = fit_logistic(T, a, start=main)
    assert again.r == pytest.approx(main.r, rel=1e-6)
    assert again.k == pytest.approx(main.k, rel=1e-6)


def test_robust_loss_is_recorded_and_ssr_stays_plain():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a, loss="huber", f_scale=0.15)
    assert fit.loss == "huber"
    expected = float(np.sum((np.log(fit.predict(T)) - np.log(a)) ** 2))
    assert fit.ssr == pytest.approx(expected, rel=1e-12)


def test_fit_is_frozen():
    fit = Fit(
        r=0.04,
        k=800.0,
        a0=20.0,
        ssr=1.0,
        n=17,
        error="log",
        k_fixed=False,
        loss="linear",
    )
    with pytest.raises(AttributeError):
        fit.r = 0.05  # type: ignore[misc]


# --- Task 2: profile intervals, validation, diagnostics, bootstrap ---------


def test_cutoff_for_17_scenes():
    assert profile_cutoff(17, 3) == pytest.approx(4.830, abs=5e-4)


def test_deviance_is_zero_at_the_estimate():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a)
    assert profile_deviance(T, a, fit, "r", fit.r) == pytest.approx(0.0, abs=1e-6)
    assert profile_deviance(T, a, fit, "k", fit.k) == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize("param", ["r", "k"])
def test_deviance_at_bounds_equals_cutoff(param):
    a = _lognormal(0.1)
    fit = fit_logistic(T, a)
    low, high = profile_interval(T, a, fit, param)
    assert low is not None and high is not None
    estimate = getattr(fit, param)
    assert low < estimate < high
    for bound in (low, high):
        assert profile_deviance(T, a, fit, param, bound) == pytest.approx(
            profile_cutoff(T.size, 3), abs=1e-3
        )


def test_profile_r_on_k_fixed_fit_uses_two_parameters():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a, k_fixed=780.0)
    low, high = profile_interval(T, a, fit, "r")
    assert low < fit.r < high
    assert profile_deviance(T, a, fit, "r", high) == pytest.approx(
        profile_cutoff(T.size, 2), abs=1e-3
    )


def test_profile_k_on_k_fixed_fit_is_an_error():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a, k_fixed=780.0)
    with pytest.raises(ValueError):
        profile_deviance(T, a, fit, "k", 800.0)


def test_one_sided_null_when_profile_never_crosses():
    # data still rising at the last scene: K's upper bound is None
    t_early = np.arange(0, 70, 5.0)
    rng = np.random.default_rng(3)
    a_early = logistic(t_early, 0.045, 780.0, 20.0) * np.exp(
        rng.normal(0, 0.1, t_early.size)
    )
    fit_early = fit_logistic(t_early, a_early)
    _, high = profile_interval(t_early, a_early, fit_early, "k")
    assert high is None


def test_profile_curve_matches_pointwise_deviance():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a)
    values = np.array([0.04, fit.r, 0.05])
    curve = profile_curve(T, a, fit, "r", values)
    assert curve.shape == values.shape
    for v, d in zip(values, curve, strict=True):
        assert d == pytest.approx(profile_deviance(T, a, fit, "r", v), abs=1e-9)


def test_robust_fit_profile_uses_its_own_objective():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a, loss="huber", f_scale=0.15)
    assert fit.f_scale == 0.15
    assert profile_deviance(T, a, fit, "r", fit.r) == pytest.approx(0.0, abs=1e-6)
    low, high = profile_interval(T, a, fit, "r")
    assert low < fit.r < high


def test_durbin_watson_of_alternating_residuals_is_near_4():
    e = np.array([1.0, -1.0] * 10)
    assert durbin_watson(e) == pytest.approx(4.0 * 19 / 20)
    assert durbin_watson(np.ones(10)) == pytest.approx(0.0)


def test_log_residuals_are_model_minus_obs():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a)
    np.testing.assert_allclose(
        log_residuals(fit, T, a), np.log(fit.predict(T)) - np.log(a)
    )


def test_rmse_and_r_squared_in_hectares():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a)
    err = fit.predict(T) - a
    assert rmse_ha(fit, T, a) == pytest.approx(np.sqrt(np.mean(err**2)))
    expected = 1 - np.sum(err**2) / np.sum((a - a.mean()) ** 2)
    assert r_squared(fit, T, a) == pytest.approx(expected)


def test_loo_rmse_is_at_least_the_in_sample_rmse():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a)
    assert loo_rmse(T, a, fit) > rmse_ha(fit, T, a)


def test_loo_rmse_keeps_k_fixed():
    a = logistic(T, 0.045, 780.0, 20.0)
    fit = fit_logistic(T, a, k_fixed=780.0)
    assert loo_rmse(T, a, fit) == pytest.approx(0.0, abs=1e-6)


def test_forward_validation_sign_is_pred_minus_obs():
    a = logistic(T, 0.045, 780.0, 20.0)
    fit = fit_logistic(T, a)
    a_late = a.copy()
    a_late[T > 100] -= 50.0  # observed below the curve -> positive bias
    result = forward_validation(T, a_late, fit, 100.0)
    assert isinstance(result, ForwardResult)
    assert result.n == int(np.sum(T > 100))
    assert result.bias == pytest.approx(50.0, abs=1e-3)
    assert result.bias_se == pytest.approx(0.0, abs=1e-3)
    assert result.rmse == pytest.approx(50.0, abs=1e-3)


def test_bootstrap_band_is_deterministic_and_brackets_fit():
    a = _lognormal(0.1)
    fit = fit_logistic(T, a)
    grid = np.linspace(0, 160, 9)
    one = bootstrap_band(T, a, fit, grid, b=30, seed=20241216)
    two = bootstrap_band(T, a, fit, grid, b=30, seed=20241216)
    assert isinstance(one, Band)
    np.testing.assert_array_equal(one.low, two.low)
    np.testing.assert_array_equal(one.high, two.high)
    assert one.n_failed == two.n_failed == 0
    curve = fit.predict(grid)
    assert np.all(one.low <= curve) and np.all(curve <= one.high)
    assert np.all(one.low < one.high)


def test_profile_curve_marks_failed_refits_nan(monkeypatch):
    values = np.array([0.03, 0.04, 0.05])

    def deviance(t, a, fit, param, v):
        if v == values[0]:
            raise FitFailed("on a bound")
        return 1.0

    monkeypatch.setattr("smol_frontier.analysis.logistic.profile_deviance", deviance)
    fit = fit_logistic(T, _lognormal(0.1))
    out = profile_curve(T, _lognormal(0.1), fit, "r", values)
    assert np.isnan(out[0])
    assert (out[1:] == 1.0).all()
