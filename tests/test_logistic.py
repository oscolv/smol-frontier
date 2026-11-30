"""Tests for the logistic fit core (`analysis/logistic.py`)."""

import numpy as np
import pytest

from smol_frontier.analysis.logistic import (
    Fit,
    FitFailed,
    aicc,
    fit_logistic,
    log_likelihood,
    logistic,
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
