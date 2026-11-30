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
from scipy.optimize import least_squares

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

ErrorModel = Literal["log", "additive"]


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
    if error not in ("log", "additive"):
        raise ValueError(f"unknown error model {error!r}")
    t = np.asarray(t, dtype=float)
    a = np.asarray(a, dtype=float)

    names = ("r", "a0") if k_fixed is not None else ("r", "k", "a0")
    all_bounds = {"r": R_BOUNDS, "k": K_BOUNDS, "a0": A0_BOUNDS}
    lower = np.array([all_bounds[p][0] for p in names])
    upper = np.array([all_bounds[p][1] for p in names])

    def unpack(x: np.ndarray) -> tuple[float, float, float]:
        if k_fixed is not None:
            return float(x[0]), float(k_fixed), float(x[1])
        return float(x[0]), float(x[1]), float(x[2])

    def fun(x: np.ndarray) -> np.ndarray:
        return _residuals(logistic(t, *unpack(x)), a, error)

    if start is not None:
        starts = [
            [start.r, start.a0] if k_fixed is not None else [start.r, start.k, start.a0]
        ]
    elif k_fixed is not None:
        starts = [[r, a0] for r, a0 in product(R_STARTS, A0_STARTS)]
    else:
        starts = [list(s) for s in product(R_STARTS, K_STARTS, A0_STARTS)]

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
        k_fixed=k_fixed is not None,
        loss=loss,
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
