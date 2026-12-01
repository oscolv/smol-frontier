"""The 2024 water-hyacinth outbreak: logistic growth study (issue #123).

Selects the outbreak window from a published series and assembles the study
from the pure functions of ``analysis.logistic``: the main fit (K free,
log-normal error) with profile intervals and goodness of fit, the model
comparison, the robustness checks, the residual diagnostics, the likelihood
profiles and the bootstrap band. No I/O: callers pass ``series.json`` scene
dicts and write the results.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date, timedelta

import numpy as np
from scipy.stats import shapiro

from smol_frontier.analysis.logistic import (
    BAND_PERCENTILES,
    K_BOUNDS,
    Band,
    Fit,
    FitFailed,
    ForwardResult,
    aicc,
    bootstrap_band,
    durbin_watson,
    fit_logistic,
    forward_validation,
    log_residuals,
    loo_rmse,
    profile_curve,
    profile_interval,
    r_squared,
    rmse_ha,
)

# Window start. WHY: 2024-07-29 is the first scene after the reservoir
# filled at the start of the 2024 rainy season; before it the basin is
# largely exposed bed and the hyacinth count is not a growth stage. t = 0 here
# (see docs/provenance.md).
WINDOW_START = date(2024, 7, 29)

# Window end, inclusive. WHY: 2025-01-15 is the last scene of the first
# plateau, before the late-January 2025 drop. It closes the first growth
# cycle; the drop is not modelled as an intervention, the window just ends
# (see docs/provenance.md).
WINDOW_END = date(2025, 1, 15)

# Range F1 draws, both ends inclusive. WHY: wider than the window on purpose,
# so the figure shows what the window leaves out and why: the July 2024
# scenes before the reservoir filled and the late-January 2025 drop with the
# recovery after it. Scenes in this range outside the window are drawn, never
# fitted; the curves and the band run from WINDOW_START to PLOT_END.
PLOT_START = date(2024, 6, 25)
PLOT_END = date(2025, 3, 15)

# Forward-validation cut, inclusive. WHY: fitting to 2024-11-21 leaves the 8
# plateau scenes after it to predict, testing whether the rise alone foresees
# the ceiling (issue #123's forward bias and RMSE, n = 8; see
# docs/provenance.md).
FORWARD_CUT = date(2024, 11, 21)

# The public figure. WHY: the study models what the site publishes; in the
# window it differs from hyacinth_raw_ha only on 2024-12-26 (-6.68 ha), and
# the raw fit (r 0.04408, K 767.6) barely moves.
COLUMN = "hyacinth_corrected_ha"

# Only FULL scenes are fitted. WHY: FULL means quality GOOD and valid_frac
# >= 0.95; cloudy (DOUBTFUL/HIDDEN) scenes undercount the mat, so they are
# lower bounds, shown in F1 but not fitted.
FULL_STATUS = "FULL"

# Minimum fitted scenes. WHY: a 3-parameter logistic with profile intervals,
# leave-one-out and an 8-scene forward check needs at least this many points;
# below it the study refuses rather than report an unidentified fit.
MIN_SCENES = 8

# Minimum scenes on each side of the forward cut. WHY: the forward bias's
# standard error uses ddof=1, so it needs at least 2 predicted scenes; the
# head fit has 3 free parameters and needs at least one residual degree of
# freedom. Below either the study refuses (growth_fit does not depend on it).
MIN_FORWARD_SCENES = 2
MIN_HEAD_SCENES = 4

# Bootstrap replicates and seed of the F1 band. WHY: B = 2000 stabilises the
# 2.5/97.5 percentiles to well under the plotted resolution; the seed is
# committed so the band is bit-for-bit reproducible (the date of the
# episode maximum, 2024-12-16).
BOOTSTRAP_B = 2000
BOOTSTRAP_SEED = 20241216

# Robust-loss scale on log residuals. WHY: 0.15 in ln A is about the scatter
# of a normal scene (RMSE 92 ha at ~600 ha); residuals beyond it, like the
# 2024-12-11 dip, are down-weighted by the Huber and Cauchy checks.
ROBUST_F_SCALE = 0.15

# K-fixed comparison models. WHY: 866.42 ha is the episode maximum
# (2024-12-16), read from this same window (data-peeking, so sensitivity
# only); 889.34 ha is the 2025-12-21 maximum of a later season. 908.16 ha
# (2025-12-11) is not a candidate: that scene is DOUBTFUL/HIDDEN and not
# publishable. PlanetScope is not used as a prior on K, to avoid circularity.
K_FIXED = {"k_fixed_866_42": 866.42, "k_fixed_889_34": 889.34}

# The one-day dip. WHY: 2024-12-11 (428.97 ha, FULL, valid_frac 0.9988) stays
# in the main fit because PlanetScope independently confirms it on the same
# day (452.62 ha); dropping it is a robustness case only, and it alone makes
# the log residuals non-normal (Shapiro-Wilk p 0.041 with it, 0.623 without;
# see docs/provenance.md).
DIP_DATE = date(2024, 12, 11)

# Profile curve ranges, relative to the estimate, and their resolution.
# WHY: they span both 95 % bounds of the 2024 fit (r -17/+22 %, K -15/+23 %)
# with margin for F3.
PROFILE_POINTS = 81
PROFILE_R_RANGE = (0.6, 1.5)
PROFILE_K_RANGE = (0.75, 1.5)
# K is capped at the K bound.
PROFILE_K_CAP = K_BOUNDS[1]

# Rounding of the growth_fit block. WHY: r to 6 decimals is far below its
# 1e-4 relative tolerance; hectares and days to 2 decimals as everywhere in
# the contract.
R_DECIMALS = 6
HA_DAYS_DECIMALS = 2

# Error-model names as written. WHY: one word per error model, the same in
# growth_fit (series.json) and logistic.json, so the two documents read alike.
ERROR_NAMES = {"log": "lognormal", "additive": "additive"}


class AnalysisRefused(Exception):
    """The study cannot run; ``exit_code`` is the CLI's exit status."""

    def __init__(self, message: str, *, exit_code: int) -> None:
        super().__init__(message)
        self.exit_code = exit_code


@dataclass(frozen=True)
class Window:
    t: np.ndarray  # days since WINDOW_START
    a: np.ndarray  # ha, the fitted column
    dates: tuple[date, ...]
    # Non-FULL scenes in PLOT_START..PLOT_END with a value:
    # (date, ha, display_status). Drawn in F1, never fitted.
    excluded: tuple[tuple[date, float, str], ...]
    # FULL scenes in PLOT_START..PLOT_END outside the window: (date, ha).
    # Drawn in F1 as context, never fitted.
    context: tuple[tuple[date, float], ...]


@dataclass(frozen=True)
class ModelRow:
    name: str
    fit: Fit
    aicc: float
    delta_aicc: float
    loo_rmse: float
    forward: ForwardResult
    r_ci: tuple[float | None, float | None]


@dataclass(frozen=True)
class RobustRow:
    name: str
    fit: Fit
    r_ci: tuple[float | None, float | None]


@dataclass(frozen=True)
class Study:
    window: Window
    main: Fit
    r_ci: tuple[float | None, float | None]
    k_ci: tuple[float | None, float | None]
    rmse: float
    r2: float
    loo: float
    forward: ForwardResult
    durbin_watson: float
    shapiro_p: float
    shapiro_p_without_dip: float
    models: list[ModelRow]
    robustness: list[RobustRow]
    profiles: dict[str, tuple[np.ndarray, np.ndarray]]
    band: tuple[np.ndarray, Band]
    bootstrap_b: int  # replicates drawn for the band (seed BOOTSTRAP_SEED)
    # The same replicates as ``band`` on every day from WINDOW_START to
    # PLOT_END, for F1 only.
    plot_band: tuple[np.ndarray, Band]


def _days(d: date) -> float:
    return float((d - WINDOW_START).days)


def select_window(scenes: list[dict], column: str = COLUMN) -> Window:
    """FULL scenes of ``column`` in the window, sorted by date.

    Scenes without a value are left out. Of the others in
    PLOT_START..PLOT_END, the non-FULL ones go in ``excluded`` and the FULL
    ones outside the window in ``context``; neither is fitted.
    Raises ``AnalysisRefused(exit_code=3)`` below MIN_SCENES or when a FULL
    scene's area is not positive.
    """
    fitted: list[tuple[date, float]] = []
    excluded: list[tuple[date, float, str]] = []
    context: list[tuple[date, float]] = []
    for scene in scenes:
        day = date.fromisoformat(scene["date"])
        value = scene.get(column)
        if value is None:
            continue
        if scene["display_status"] != FULL_STATUS:
            if PLOT_START <= day <= PLOT_END:
                excluded.append((day, float(value), scene["display_status"]))
            continue
        if not WINDOW_START <= day <= WINDOW_END:
            if PLOT_START <= day <= PLOT_END:
                context.append((day, float(value)))
        else:
            if float(value) <= 0.0:
                raise AnalysisRefused(
                    f"{day}: {column} = {value} ha is not positive; "
                    "the log model needs A > 0",
                    exit_code=3,
                )
            fitted.append((day, float(value)))
    if len(fitted) < MIN_SCENES:
        raise AnalysisRefused(
            f"{len(fitted)} FULL scenes in {WINDOW_START}..{WINDOW_END}, "
            f"need at least {MIN_SCENES}",
            exit_code=3,
        )
    fitted.sort()
    excluded.sort()
    context.sort()
    return Window(
        t=np.array([_days(d) for d, _ in fitted]),
        a=np.array([v for _, v in fitted]),
        dates=tuple(d for d, _ in fitted),
        excluded=tuple(excluded),
        context=tuple(context),
    )


def _model_row(name: str, fit: Fit, window: Window, t_cut: float) -> ModelRow:
    t, a = window.t, window.a
    return ModelRow(
        name=name,
        fit=fit,
        aicc=aicc(fit, a),
        delta_aicc=0.0,  # set once every model's AICc is known
        loo_rmse=loo_rmse(t, a, fit),
        forward=forward_validation(t, a, fit, t_cut),
        r_ci=profile_interval(t, a, fit, "r"),
    )


def main_band(
    window: Window, main: Fit, bootstrap_b: int = BOOTSTRAP_B, end: date = WINDOW_END
) -> tuple[np.ndarray, Band]:
    """The band of the main fit: one value per day from WINDOW_START to ``end``.

    Returns the day grid (days since WINDOW_START, both ends inclusive) and
    the residual-bootstrap band on it, drawn with BOOTSTRAP_SEED. A later
    ``end`` evaluates the same replicates on more days: the values on the
    window's days do not change.
    """
    grid = np.arange((end - WINDOW_START).days + 1, dtype=float)
    band = bootstrap_band(window.t, window.a, main, grid, bootstrap_b, BOOTSTRAP_SEED)
    return grid, band


def _study(scenes: list[dict], bootstrap_b: int) -> Study:
    window = select_window(scenes)
    t, a = window.t, window.a
    t_cut = _days(FORWARD_CUT)
    n_after = int(np.count_nonzero(t > t_cut))
    n_head = int(t.size - n_after)
    if n_after < MIN_FORWARD_SCENES or n_head < MIN_HEAD_SCENES:
        raise AnalysisRefused(
            f"{n_after} FULL scenes after {FORWARD_CUT} (need "
            f"{MIN_FORWARD_SCENES}) / {n_head} up to it (need {MIN_HEAD_SCENES})",
            exit_code=3,
        )

    main = fit_logistic(t, a, error="log")
    fits = {
        "k_free_log": main,
        "k_free_additive": fit_logistic(t, a, error="additive"),
    }
    for name, k in K_FIXED.items():
        fits[name] = fit_logistic(t, a, error="log", k_fixed=k)
    rows = [_model_row(name, fit, window, t_cut) for name, fit in fits.items()]
    best = min(row.aicc for row in rows)
    models = [replace(row, delta_aicc=row.aicc - best) for row in rows]
    main_row = models[0]

    robustness = []
    for name, loss in (("huber_0_15", "huber"), ("cauchy_0_15", "cauchy")):
        fit = fit_logistic(t, a, error="log", loss=loss, f_scale=ROBUST_F_SCALE)
        robustness.append(RobustRow(name, fit, profile_interval(t, a, fit, "r")))
    keep = np.array([d != DIP_DATE for d in window.dates])
    no_dip = fit_logistic(t[keep], a[keep], error="log")
    robustness.append(
        RobustRow(
            f"without_{DIP_DATE.isoformat().replace('-', '_')}",
            no_dip,
            profile_interval(t[keep], a[keep], no_dip, "r"),
        )
    )

    resid = log_residuals(main, t, a)
    r_values = np.linspace(
        PROFILE_R_RANGE[0] * main.r, PROFILE_R_RANGE[1] * main.r, PROFILE_POINTS
    )
    k_values = np.linspace(
        PROFILE_K_RANGE[0] * main.k,
        min(PROFILE_K_RANGE[1] * main.k, PROFILE_K_CAP),
        PROFILE_POINTS,
    )
    profiles = {
        "r": (r_values, profile_curve(t, a, main, "r", r_values)),
        "k": (k_values, profile_curve(t, a, main, "k", k_values)),
    }
    # One bootstrap for both bands: the window's days are the head of the
    # plotting grid.
    plot_grid, plot = main_band(window, main, bootstrap_b, end=PLOT_END)
    days = (WINDOW_END - WINDOW_START).days + 1
    grid = plot_grid[:days]
    band = Band(low=plot.low[:days], high=plot.high[:days], n_failed=plot.n_failed)

    return Study(
        window=window,
        main=main,
        r_ci=main_row.r_ci,
        k_ci=profile_interval(t, a, main, "k"),
        rmse=rmse_ha(main, t, a),
        r2=r_squared(main, t, a),
        loo=main_row.loo_rmse,
        forward=main_row.forward,
        durbin_watson=durbin_watson(resid),
        shapiro_p=float(shapiro(resid).pvalue),
        shapiro_p_without_dip=float(shapiro(resid[keep]).pvalue),
        models=models,
        robustness=robustness,
        profiles=profiles,
        band=(grid, band),
        bootstrap_b=bootstrap_b,
        plot_band=(plot_grid, plot),
    )


def run_study(scenes: list[dict], bootstrap_b: int = BOOTSTRAP_B) -> Study:
    """The full 2024 study from ``series.json`` scene dicts.

    Raises ``AnalysisRefused`` with exit code 3 (too few scenes in the
    window or around the forward cut, or a non-positive area) or 4 (a
    required fit did not converge or sits on a bound).
    """
    try:
        return _study(scenes, bootstrap_b)
    except FitFailed as exc:
        raise AnalysisRefused(str(exc), exit_code=4) from exc


def round_or_none(value: float | None, decimals: int) -> float | None:
    """``value`` rounded, ``None`` kept; -0.0 is written as 0.0."""
    return None if value is None else round(float(value), decimals) + 0.0


def doubling_days(r: float | None) -> float | None:
    """Doubling time ln 2 / r in days; ``None`` for an open bound."""
    return None if r is None else math.log(2.0) / r


def fit_summary(
    n: int, main: Fit, r_ci: tuple[float | None, float | None], rmse: float
) -> dict:
    """The fields shared by ``growth_fit`` and ``logistic.json``, rounded."""
    r_low, r_high = r_ci
    return {
        "column": COLUMN,
        "error_model": ERROR_NAMES[main.error],
        "window": {"start": WINDOW_START.isoformat(), "end": WINDOW_END.isoformat()},
        "n": int(n),
        "r_per_day": round_or_none(main.r, R_DECIMALS),
        "r_ci95": {
            "low": round_or_none(r_low, R_DECIMALS),
            "high": round_or_none(r_high, R_DECIMALS),
        },
        "doubling_days": round_or_none(doubling_days(main.r), HA_DAYS_DECIMALS),
        "doubling_ci95": {
            "low": round_or_none(doubling_days(r_high), HA_DAYS_DECIMALS),
            "high": round_or_none(doubling_days(r_low), HA_DAYS_DECIMALS),
        },
        "k_ha": round_or_none(main.k, HA_DAYS_DECIMALS),
        "rmse_ha": round_or_none(rmse, HA_DAYS_DECIMALS),
    }


def _published_fit(
    scenes: list[dict],
) -> tuple[Window, Fit, tuple[float | None, float | None]] | None:
    """Window, main fit and r interval of the published blocks, or ``None``.

    ``None`` when the window has fewer than MIN_SCENES, a FULL scene in it
    has a non-positive area, or the fit fails; ``growth_fit`` and
    ``growth_curve`` share it so they are null together.
    """
    try:
        window = select_window(scenes)
        main = fit_logistic(window.t, window.a, error="log")
        r_ci = profile_interval(window.t, window.a, main, "r")
    except (AnalysisRefused, FitFailed):
        return None
    return window, main, r_ci


def growth_fit(scenes: list[dict]) -> dict | None:
    """The ``growth_fit`` block of series.json: main fit, r interval, RMSE.

    ``None`` when ``_published_fit`` is. Its values equal the matching
    fields of ``logistic.json`` when the study runs on the same scenes.
    """
    return _fit_block(_published_fit(scenes))


def _fit_block(published) -> dict | None:
    if published is None:
        return None
    window, main, r_ci = published
    return fit_summary(window.t.size, main, r_ci, rmse_ha(main, window.t, window.a))


def _ha_or_none(value: float) -> float | None:
    """Hectares rounded; ``None`` for NaN (a band with no successful refit)."""
    return None if math.isnan(value) else round_or_none(value, HA_DAYS_DECIMALS)


def growth_curve(scenes: list[dict], bootstrap_b: int = BOOTSTRAP_B) -> dict | None:
    """The ``growth_curve`` block of series.json: the main fit drawn day by day.

    The fitted FULL scenes, the fitted curve on every day of the window,
    its bootstrap band and the profile interval of K, so a consumer draws
    the fit of F1's linear panel over the window without computing
    anything; F1's curve and band past ``WINDOW_END`` and its scenes
    outside the window are not here. ``None`` exactly when
    ``growth_fit(scenes)`` is.
    A band day is ``None`` on both sides when every refit failed; a
    ``k_ci95`` bound is ``None`` when the K profile does not cross the
    cut-off on that side (as in ``Study.k_ci``).
    """
    return _curve_block(_published_fit(scenes), bootstrap_b)


def growth_blocks(
    scenes: list[dict], bootstrap_b: int = BOOTSTRAP_B
) -> tuple[dict | None, dict | None]:
    """``(growth_fit(scenes), growth_curve(scenes, bootstrap_b))``, fitting once.

    WHY: publish needs both blocks, and each builder alone fits the window
    and profiles r.
    """
    published = _published_fit(scenes)
    return _fit_block(published), _curve_block(published, bootstrap_b)


def _curve_block(published, bootstrap_b: int) -> dict | None:
    if published is None:
        return None
    window, main, _ = published
    k_low, k_high = profile_interval(window.t, window.a, main, "k")
    grid, band = main_band(window, main, bootstrap_b)
    low, high = BAND_PERCENTILES
    return {
        "a0_ha": round_or_none(main.a0, HA_DAYS_DECIMALS),
        "k_ci95": {
            "low": round_or_none(k_low, HA_DAYS_DECIMALS),
            "high": round_or_none(k_high, HA_DAYS_DECIMALS),
        },
        "band_level": round((high - low) / 100.0, 4),
        "band_replicates": int(bootstrap_b - band.n_failed),
        "points": [
            {"date": d.isoformat(), "ha": round_or_none(v, HA_DAYS_DECIMALS)}
            for d, v in zip(window.dates, window.a, strict=True)
        ],
        "curve": [
            {
                "date": (WINDOW_START + timedelta(days=int(day))).isoformat(),
                "ha": round_or_none(ha, HA_DAYS_DECIMALS),
                "band_low_ha": _ha_or_none(lo),
                "band_high_ha": _ha_or_none(hi),
            }
            for day, ha, lo, hi in zip(
                grid, main.predict(grid), band.low, band.high, strict=True
            )
        ],
    }
