"""Logistic growth fit of the hyacinth area: model, multistart fit, likelihood, AICc.

Model ``A(t) = K / (1 + ((K - A0) / A0) * exp(-r t))`` with t in days. The
fit is a bounded least-squares problem on log residuals
(``ln A_model - ln A_obs``, multiplicative error) or additive residuals
(``A_model - A_obs``). Pure functions only: no I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Literal

import numpy as np
from scipy.optimize import brentq, least_squares
from scipy.stats import f as f_dist

# Parameter bounds (r per day, K and A0 in ha). WHY: wide enough to never bind
# on the hyacinth series (the 2024 fit lands at r 0.044, K 766, A0 22.5), but
# finite so least_squares stays in the physical region: r > 0 is growth, K
# up to 3000 ha is more than twice the 1261.75 ha basin, A0 down to 0.1 ha.
# A fit that ends on a bound is reported as a failure, not a result.
R_BOUNDS = (1e-4, 1.0)
K_BOUNDS = (50.0, 3000.0)
A0_BOUNDS = (0.1, 1000.0)

# Deterministic multistart grid, iterated r, then K, then A0 (27 starts).
# WHY: the log-logistic objective has flat ridges between K and r; a coarse
# grid spanning each parameter's plausible decade reaches the global minimum.
# Calibrated: this grid reproduces the issue #123 control values on run
# 20261119T200232 (r 0.0441180, K 766.476, A0 22.513, SSR 0.473636).
R_STARTS = (0.01, 0.03, 0.1)
K_STARTS = (500.0, 1000.0, 2000.0)
A0_STARTS = (1.0, 10.0, 100.0)

# least_squares tolerances. WHY: the defaults (1e-8) stop on the flat ridge
# before the published 1e-4 relative agreement on r and K; 1e-15 drives every
# start to the optimum, and max_nfev bounds the cost of a bad start.
LSQ_TOL = 1e-15
LSQ_MAX_NFEV = 20000

# A free parameter within this relative distance of a bound sits on it.
# WHY: least_squares returns bound-active values equal to the bound up to
# rounding; 1e-6 catches them without flagging an interior optimum.
ON_BOUND_RTOL = 1e-6

# Profile-likelihood confidence level. WHY: the study reports 95 % intervals;
# the cut-off n ln(1 + F_0.95(1, n - p) / (n - p)) is the small-sample
# (F-based) version of the chi-square cut-off, 4.830 at n = 17, p = 3
# (see docs/provenance.md).
PROFILE_LEVEL = 0.95

# Bracketing step of the profile search, multiplicative from the estimate.
# WHY: r and K are positive and their intervals are asymmetric on a linear
# scale; 10 % steps reach the 2024 bounds (about -17/+22 % on r, -15/+23 %
# on K) in a few refits and keep the bracket narrow for brentq.
PROFILE_STEP = 1.1

# brentq absolute tolerance on an interval bound. WHY: far below the
# published rounding (4 decimals on r, 2 on K), so the bound is stable.
PROFILE_XTOL = 1e-10

# Bootstrap percentile band. WHY: a 95 % pointwise band, matching the level
# of the profile intervals.
BAND_PERCENTILES = (2.5, 97.5)

ErrorModel = Literal["log", "additive"]
ProfileParam = Literal["r", "k"]


class FitFailed(Exception):
    """The fit did not converge or a free parameter sits on its bound."""


def logistic(t: np.ndarray, r: float, k: float, a0: float) -> np.ndarray:
    """Logistic area at days ``t`` from ``a0`` at t = 0 to the ceiling ``k``."""
    t = np.asarray(t, dtype=float)
    return k / (1.0 + ((k - a0) / a0) * np.exp(-r * t))


@dataclass(frozen=True)
class Fit:
    r: float
    k: float
    a0: float
    ssr: float  # plain sum of squared residuals, also for robust losses
    n: int
    error: ErrorModel
    k_fixed: bool
    loss: str
    f_scale: float = 1.0
    # least_squares objective at the optimum (2 * cost); equals ssr for the
    # linear loss. Profiles of robust fits are taken on this objective.
    objective: float | None = None

    def predict(self, t: np.ndarray) -> np.ndarray:
        return logistic(t, self.r, self.k, self.a0)

    @property
    def n_free(self) -> int:
        return 2 if self.k_fixed else 3


def _residuals(pred: np.ndarray, a: np.ndarray, error: ErrorModel) -> np.ndarray:
    if error == "log":
        return np.log(pred) - np.log(a)
    return pred - a


def fit_logistic(
    t: np.ndarray,
    a: np.ndarray,
    *,
    error: ErrorModel = "log",
    k_fixed: float | None = None,
    loss: str = "linear",
    f_scale: float = 1.0,
    start: Fit | None = None,
) -> Fit:
    """Fit the logistic to areas ``a`` at days ``t``.

    With ``start`` the fit runs once from that fit's parameters; otherwise it
    runs from every point of the multistart grid and keeps the lowest robust
    objective (``2 * cost``). Raises ``FitFailed`` when no start converges or
    a free parameter of the best start sits on its bound.
    """
    fixed = {} if k_fixed is None else {"k": float(k_fixed)}
    return _fit(t, a, error=error, fixed=fixed, loss=loss, f_scale=f_scale, start=start)


def _fit(
    t: np.ndarray,
    a: np.ndarray,
    *,
    error: ErrorModel,
    fixed: dict[str, float],
    loss: str,
    f_scale: float,
    start: Fit | None,
) -> Fit:
    """Fit with any subset of (r, k) held at ``fixed`` values.

    The grid runs over the remaining free parameters, in the order r, K, A0.
    Only a fixed K is recorded on the result (``k_fixed``); a fixed r is a
    profile refit and never leaves this module as a model.
    """
    if error not in ("log", "additive"):
        raise ValueError(f"unknown error model {error!r}")
    t = np.asarray(t, dtype=float)
    a = np.asarray(a, dtype=float)

    names = tuple(p for p in ("r", "k", "a0") if p not in fixed)
    all_bounds = {"r": R_BOUNDS, "k": K_BOUNDS, "a0": A0_BOUNDS}
    all_starts = {"r": R_STARTS, "k": K_STARTS, "a0": A0_STARTS}
    lower = np.array([all_bounds[p][0] for p in names])
    upper = np.array([all_bounds[p][1] for p in names])

    def unpack(x: np.ndarray) -> tuple[float, float, float]:
        values = dict(fixed)
        values.update({p: float(v) for p, v in zip(names, x, strict=True)})
        return values["r"], values["k"], values["a0"]

    def fun(x: np.ndarray) -> np.ndarray:
        return _residuals(logistic(t, *unpack(x)), a, error)

    if start is not None:
        starts = [[getattr(start, p) for p in names]]
    else:
        starts = [list(s) for s in product(*(all_starts[p] for p in names))]

    best = None
    for x0 in starts:
        result = least_squares(
            fun,
            np.clip(np.array(x0, dtype=float), lower, upper),
            bounds=(lower, upper),
            loss=loss,
            f_scale=f_scale,
            xtol=LSQ_TOL,
            ftol=LSQ_TOL,
            gtol=LSQ_TOL,
            max_nfev=LSQ_MAX_NFEV,
        )
        if result.status <= 0:
            continue
        if best is None or 2.0 * result.cost < 2.0 * best.cost:
            best = result
    if best is None:
        raise FitFailed("logistic fit did not converge")

    for name, value, lo, hi in zip(names, best.x, lower, upper, strict=True):
        if any(abs(value - b) <= ON_BOUND_RTOL * abs(b) for b in (lo, hi)):
            raise FitFailed(
                f"logistic fit: {name} = {value:g} sits on its bound [{lo:g}, {hi:g}]"
            )

    r, k, a0 = unpack(best.x)
    resid = _residuals(logistic(t, r, k, a0), a, error)
    return Fit(
        r=r,
        k=k,
        a0=a0,
        ssr=float(np.sum(resid**2)),
        n=int(a.size),
        error=error,
        k_fixed="k" in fixed,
        loss=loss,
        f_scale=f_scale,
        objective=float(2.0 * best.cost),
    )


def log_likelihood(fit: Fit, a: np.ndarray) -> float:
    """Gaussian log-likelihood of the observed areas at the profiled variance.

    ``-n/2 (ln(2 pi SSR/n) + 1)``; the log model also carries the Jacobian
    term ``-sum ln A_obs`` so it is comparable with the additive model on the
    scale of ``A``. SSR is floored at the smallest float so a perfect fit
    stays finite.
    """
    a = np.asarray(a, dtype=float)
    n = fit.n
    ssr = max(fit.ssr, np.finfo(float).tiny)
    ll = -n / 2.0 * (np.log(2.0 * np.pi * ssr / n) + 1.0)
    if fit.error == "log":
        ll -= float(np.sum(np.log(a)))
    return float(ll)


def aicc(fit: Fit, a: np.ndarray) -> float:
    """Small-sample AIC with k = free parameters + 1 (the residual variance)."""
    k = fit.n_free + 1
    n = fit.n
    return -2.0 * log_likelihood(fit, a) + 2.0 * k + 2.0 * k * (k + 1) / (n - k - 1)


def _refit_settings(fit: Fit) -> dict:
    """Keyword arguments that refit with ``fit``'s error, loss and fixed K."""
    return {
        "error": fit.error,
        "loss": fit.loss,
        "f_scale": fit.f_scale,
        "k_fixed": fit.k if fit.k_fixed else None,
    }


def _profile_objective(fit: Fit) -> float:
    """SSR for least squares, the robust objective (2 * cost) otherwise."""
    if fit.loss == "linear" or fit.objective is None:
        value = fit.ssr
    else:
        value = fit.objective
    return max(value, np.finfo(float).tiny)


def profile_cutoff(n: int, p: int) -> float:
    """Deviance cut-off ``n ln(1 + F_level(1, n - p) / (n - p))``."""
    q = float(f_dist.ppf(PROFILE_LEVEL, 1, n - p))
    return float(n * np.log1p(q / (n - p)))


def profile_deviance(
    t: np.ndarray, a: np.ndarray, fit: Fit, param: ProfileParam, value: float
) -> float:
    """``n ln(S_fixed / S_min)`` with ``param`` held at ``value``.

    S is the fit's SSR (its own residual kind) or, for a robust loss, the
    robust objective; the other free parameters are refitted with the grid.
    Raises ``FitFailed`` when the refit fails or ends on a bound.
    """
    if param not in ("r", "k"):
        raise ValueError(f"cannot profile {param!r}")
    if param == "k" and fit.k_fixed:
        raise ValueError("cannot profile K on a fit with K fixed")
    fixed = {param: float(value)}
    if fit.k_fixed:
        fixed["k"] = fit.k
    refit = _fit(
        t,
        a,
        error=fit.error,
        fixed=fixed,
        loss=fit.loss,
        f_scale=fit.f_scale,
        start=None,
    )
    return float(fit.n * np.log(_profile_objective(refit) / _profile_objective(fit)))


def profile_curve(
    t: np.ndarray, a: np.ndarray, fit: Fit, param: ProfileParam, values: np.ndarray
) -> np.ndarray:
    """Profile deviance at each of ``values``; a value whose refit fails is NaN."""

    def point(v: float) -> float:
        try:
            return profile_deviance(t, a, fit, param, v)
        except FitFailed:
            return float("nan")

    return np.array([point(v) for v in values])


def profile_interval(
    t: np.ndarray, a: np.ndarray, fit: Fit, param: ProfileParam
) -> tuple[float | None, float | None]:
    """Profile-likelihood interval of ``param`` at ``PROFILE_LEVEL``.

    Each side steps by ``PROFILE_STEP`` from the estimate until the deviance
    exceeds the cut-off, then solves the crossing with ``brentq``. A side
    that reaches the parameter bound, or whose refit fails, without crossing
    is ``None`` (open interval).
    """
    cutoff = profile_cutoff(fit.n, fit.n_free)
    lo_bound, hi_bound = {"r": R_BOUNDS, "k": K_BOUNDS}[param]
    estimate = float(getattr(fit, param))

    def excess(v: float) -> float:
        return profile_deviance(t, a, fit, param, v) - cutoff

    def side(upward: bool) -> float | None:
        inner = estimate
        while True:
            if upward:
                outer = min(inner * PROFILE_STEP, hi_bound)
            else:
                outer = max(inner / PROFILE_STEP, lo_bound)
            try:
                if excess(outer) > 0.0:
                    lo, hi = sorted((inner, outer))
                    return float(brentq(excess, lo, hi, xtol=PROFILE_XTOL))
            except FitFailed:
                return None
            if outer in (lo_bound, hi_bound):
                return None
            inner = outer

    return side(upward=False), side(upward=True)


def log_residuals(fit: Fit, t: np.ndarray, a: np.ndarray) -> np.ndarray:
    """``ln A_model - ln A_obs`` at each scene."""
    return np.log(fit.predict(t)) - np.log(np.asarray(a, dtype=float))


def rmse_ha(fit: Fit, t: np.ndarray, a: np.ndarray) -> float:
    """Root mean square of ``A_model - A_obs`` in hectares."""
    err = fit.predict(t) - np.asarray(a, dtype=float)
    return float(np.sqrt(np.mean(err**2)))


def r_squared(fit: Fit, t: np.ndarray, a: np.ndarray) -> float:
    """Coefficient of determination on the hectare scale."""
    a = np.asarray(a, dtype=float)
    ss_res = float(np.sum((fit.predict(t) - a) ** 2))
    ss_tot = float(np.sum((a - a.mean()) ** 2))
    return 1.0 - ss_res / ss_tot


def durbin_watson(residuals: np.ndarray) -> float:
    """Durbin-Watson statistic ``sum(diff(e)^2) / sum(e^2)``."""
    e = np.asarray(residuals, dtype=float)
    return float(np.sum(np.diff(e) ** 2) / np.sum(e**2))


def loo_rmse(t: np.ndarray, a: np.ndarray, fit: Fit) -> float:
    """Leave-one-out RMSE in hectares, refitting with ``fit``'s settings."""
    t = np.asarray(t, dtype=float)
    a = np.asarray(a, dtype=float)
    settings = _refit_settings(fit)
    errors = np.empty(a.size)
    for i in range(a.size):
        keep = np.arange(a.size) != i
        held = fit_logistic(t[keep], a[keep], **settings)
        errors[i] = float(held.predict(t[i : i + 1])[0]) - a[i]
    return float(np.sqrt(np.mean(errors**2)))


@dataclass(frozen=True)
class ForwardResult:
    n: int  # scenes predicted (t > t_cut)
    bias: float  # mean(pred - obs), ha
    bias_se: float  # std(ddof=1) / sqrt(n), ha
    rmse: float  # ha


def forward_validation(
    t: np.ndarray, a: np.ndarray, fit: Fit, t_cut: float
) -> ForwardResult:
    """Fit to ``t <= t_cut`` with ``fit``'s settings and predict the rest."""
    t = np.asarray(t, dtype=float)
    a = np.asarray(a, dtype=float)
    early = t <= t_cut
    head = fit_logistic(t[early], a[early], **_refit_settings(fit))
    err = head.predict(t[~early]) - a[~early]
    n = int(err.size)
    return ForwardResult(
        n=n,
        bias=float(np.mean(err)),
        bias_se=float(np.std(err, ddof=1) / np.sqrt(n)),
        rmse=float(np.sqrt(np.mean(err**2))),
    )


@dataclass(frozen=True)
class Band:
    low: np.ndarray
    high: np.ndarray
    n_failed: int  # replicates whose refit raised FitFailed (dropped)


def bootstrap_band(
    t: np.ndarray, a: np.ndarray, fit: Fit, grid: np.ndarray, b: int, seed: int
) -> Band:
    """Residual-bootstrap percentile band of the fitted curve on ``grid``.

    Log residuals of ``fit`` are resampled with replacement; a replicate is
    ``A_model * exp(-e*)`` (so its log residual is ``e*``), refitted once
    from ``fit`` with its settings. Failed refits are dropped and counted.
    """
    t = np.asarray(t, dtype=float)
    a = np.asarray(a, dtype=float)
    grid = np.asarray(grid, dtype=float)
    resid = log_residuals(fit, t, a)
    pred = fit.predict(t)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, a.size, size=(b, a.size))
    settings = _refit_settings(fit)
    curves = []
    n_failed = 0
    for idx in draws:
        try:
            rep = fit_logistic(t, pred * np.exp(-resid[idx]), start=fit, **settings)
        except FitFailed:
            n_failed += 1
            continue
        curves.append(rep.predict(grid))
    if not curves:
        return Band(
            low=np.full(grid.shape, np.nan),
            high=np.full(grid.shape, np.nan),
            n_failed=n_failed,
        )
    low, high = np.percentile(np.array(curves), BAND_PERCENTILES, axis=0)
    return Band(low=low, high=high, n_failed=n_failed)
