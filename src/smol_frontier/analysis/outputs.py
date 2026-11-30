"""The files of the 2024 logistic study (issue #123), as bytes.

``study_files`` turns a ``Study`` into ``logistic.json``, the CSV tables, the
figures, ``README.txt`` and ``SHA256SUMS``. Research outputs outside the
publish contract; the caller writes them. Every number is rounded to a fixed
number of decimals and nothing reads the wall clock, so the same publish on
the same platform with the locked environment (uv.lock) gives byte-identical
files; on another platform the rounded values are expected to match, but
figure bytes and band percentiles may differ. ``logistic.json`` records the
environment.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import json
import math
import platform
import sys
from datetime import timedelta
from pathlib import Path

from smol_frontier import __version__, paths
from smol_frontier.analysis.figures import figure_files, render_figures
from smol_frontier.analysis.logistic import Fit, profile_cutoff
from smol_frontier.analysis.outbreak_2024 import (
    BOOTSTRAP_B,
    BOOTSTRAP_SEED,
    COLUMN,
    DIP_DATE,
    ERROR_NAMES,
    FORWARD_CUT,
    HA_DAYS_DECIMALS,
    R_DECIMALS,
    WINDOW_END,
    WINDOW_START,
    AnalysisRefused,
    Study,
    fit_summary,
    round_or_none,
    run_study,
)
from smol_frontier.publish.errors import PublishRefused
from smol_frontier.publish.export import (
    _HOLDER,
    _LICENCE_URL,
    _REPOSITORY,
    _section,
    _wrap,
    read_publish,
    resolve_export_dir,
    write_export,
)

__all__ = ["ANALYSIS_FILES", "analyse_publish", "study_files"]

# Exit status when the figures extra (matplotlib) is missing.
# WHY 5: 2-4 already mean publish, window and fit refusals.
MISSING_FIGURES_EXIT = 5

ANALYSIS_FILES = frozenset(
    {
        "logistic.json",
        "models.csv",
        "robustness.csv",
        "profiles.csv",
        "band.csv",
        "README.txt",
        "SHA256SUMS",
        *figure_files(),
    }
)

# Decimals of the written numbers beyond r and hectares/days (outbreak_2024).
# WHY: AICc and the deviance cut-off are compared in differences of ~0.1, so
# 3 decimals; p-values, R^2 and Durbin-Watson are read to 2-3 significant
# digits, so 4.
AICC_DECIMALS = 3
STAT_DECIMALS = 4
# Decimals of A0. WHY: A0 is about 22 ha, so 2 decimals (rel 2e-4) are looser
# than the 1e-4 relative tolerance of its control value (22.513); 3 keep it.
A0_DECIMALS = 3

MODEL_COLUMNS = (
    "model",
    "error",
    "k_fixed",
    "r_per_day",
    "r_ci95_low",
    "r_ci95_high",
    "k_ha",
    "a0_ha",
    "aicc",
    "delta_aicc",
    "loo_rmse_ha",
    "forward_n",
    "forward_bias_ha",
    "forward_bias_se_ha",
    "forward_rmse_ha",
)
ROBUSTNESS_COLUMNS = (
    "case",
    "loss",
    "f_scale",
    "r_per_day",
    "r_ci95_low",
    "r_ci95_high",
    "k_ha",
    "a0_ha",
)
PROFILE_COLUMNS = ("parameter", "value", "deviance")
BAND_COLUMNS = ("day", "date", "fit_ha", "low_ha", "high_ha")

# Decimals of a profile's parameter value. WHY: as r and K everywhere else.
_PROFILE_VALUE_DECIMALS = {"r": R_DECIMALS, "k": HA_DAYS_DECIMALS}

# The README's fixed texts. WHY ASCII and 79 columns: like the other exports'
# READMEs, plain text read anywhere without wrapping.
_TITLE = "Logistic growth of the 2024 water hyacinth outbreak, Endho Reservoir"
# WHY two lines joined by a shell continuation: on one line, with a run id,
# the command is wider than the README's 79 columns.
_RERUN = (
    "    uv sync --extra figures && \\\n"
    "      uv run smolf analysis logistic --run {run_id}"
)
_FILE_NOTES = {
    "logistic.json": (
        "The main fit (K free, lognormal error): r, K, A0 with 95 % profile "
        "intervals, doubling time, RMSE, R^2, leave-one-out RMSE, AICc, the "
        "profile cut-off, the forward check, residual diagnostics and the "
        "bootstrap settings."
    ),
    "models.csv": (
        "One row per compared model (K free lognormal, K free additive, K "
        "fixed): estimates, r interval, AICc and its difference to the best, "
        "leave-one-out RMSE and the forward check."
    ),
    "robustness.csv": (
        "One row per robustness case (robust losses, the fit without the "
        "one-day dip): estimates and the approximate r interval."
    ),
    "profiles.csv": (
        "The likelihood profiles of r and K: deviance at 81 values of each."
    ),
    "band.csv": (
        "The main fitted curve and its 95 % residual-bootstrap band, one row "
        "per day of the window (day 0 is the window start)."
    ),
    "F1_fit.eps": "F1: the fit on linear and log axes (EPS vector).",
    "F2_robustness_r.eps": "F2: r with its 95 % interval for every model and case.",
    "F3_profiles.eps": "F3: the profile deviance of r and K with the cut-off.",
    "SHA256SUMS": "Checksums of every other file: run `sha256sum -c SHA256SUMS`.",
}


def _cell(value: float | None, decimals: int) -> str:
    if value is None or math.isnan(value):  # NaN: every bootstrap refit failed
        return ""
    return f"{float(value) + 0.0:.{decimals}f}"


def _csv(header: tuple[str, ...], rows: list[list[str]]) -> bytes:
    lines = [",".join(header), *(",".join(row) for row in rows)]
    return ("\n".join(lines) + "\n").encode("ascii")


def _interval(ci: tuple[float | None, float | None], decimals: int) -> dict:
    return {
        "low": round_or_none(ci[0], decimals),
        "high": round_or_none(ci[1], decimals),
    }


def _environment() -> dict[str, str]:
    """The interpreter, numeric libraries and platform the files were made on.

    WHY: byte identity holds on the same platform with the locked
    environment; this records which one.
    """
    versions = {
        name: importlib.metadata.version(name)
        for name in ("numpy", "scipy", "matplotlib")
    }
    return {
        "python": platform.python_version(),
        **versions,
        "platform": f"{sys.platform}-{platform.machine()}",
    }


def _logistic_json(
    study: Study, series_doc: dict, series_json_sha256: str, environment: dict
) -> bytes:
    main, forward = study.main, study.forward
    document = {
        "environment": environment,
        **fit_summary(study.window.t.size, main, study.r_ci, study.rmse),
        "run_id": series_doc["run_id"],
        "series_sha256": series_doc["series_sha256"],
        "series_json_sha256": series_json_sha256,
        "smolf_version": __version__,
        "t0": WINDOW_START.isoformat(),
        "k_ci95": _interval(study.k_ci, HA_DAYS_DECIMALS),
        "a0_ha": round_or_none(main.a0, A0_DECIMALS),
        "r_squared": round_or_none(study.r2, STAT_DECIMALS),
        "loo_rmse_ha": round_or_none(study.loo, HA_DAYS_DECIMALS),
        "aicc": round_or_none(study.models[0].aicc, AICC_DECIMALS),
        "profile_cutoff": round_or_none(
            profile_cutoff(study.window.t.size, main.n_free), AICC_DECIMALS
        ),
        "forward": {
            "cut": FORWARD_CUT.isoformat(),
            "n": forward.n,
            "bias_ha": round_or_none(forward.bias, HA_DAYS_DECIMALS),
            "bias_se_ha": round_or_none(forward.bias_se, HA_DAYS_DECIMALS),
            "rmse_ha": round_or_none(forward.rmse, HA_DAYS_DECIMALS),
        },
        "diagnostics": {
            "durbin_watson": round_or_none(study.durbin_watson, STAT_DECIMALS),
            "shapiro_p": round_or_none(study.shapiro_p, STAT_DECIMALS),
            f"shapiro_p_without_{DIP_DATE.isoformat().replace('-', '_')}": round_or_none(
                study.shapiro_p_without_dip, STAT_DECIMALS
            ),
        },
        "bootstrap": {
            "b": study.bootstrap_b,
            "seed": BOOTSTRAP_SEED,
            "n_failed": study.band[1].n_failed,
        },
    }
    # WHY allow_nan=False: a bare NaN is not JSON; fail rather than ship it.
    text = json.dumps(document, sort_keys=True, indent=2, allow_nan=False)
    return (text + "\n").encode("ascii")


def _estimates(fit: Fit, r_ci: tuple[float | None, float | None]) -> list[str]:
    return [
        _cell(fit.r, R_DECIMALS),
        _cell(r_ci[0], R_DECIMALS),
        _cell(r_ci[1], R_DECIMALS),
        _cell(fit.k, HA_DAYS_DECIMALS),
        _cell(fit.a0, A0_DECIMALS),
    ]


def _models_csv(study: Study) -> bytes:
    rows = []
    for m in study.models:
        rows.append(
            [
                m.name,
                ERROR_NAMES[m.fit.error],
                "true" if m.fit.k_fixed else "false",
                *_estimates(m.fit, m.r_ci),
                _cell(m.aicc, AICC_DECIMALS),
                _cell(m.delta_aicc, AICC_DECIMALS),
                _cell(m.loo_rmse, HA_DAYS_DECIMALS),
                str(m.forward.n),
                _cell(m.forward.bias, HA_DAYS_DECIMALS),
                _cell(m.forward.bias_se, HA_DAYS_DECIMALS),
                _cell(m.forward.rmse, HA_DAYS_DECIMALS),
            ]
        )
    return _csv(MODEL_COLUMNS, rows)


def _robustness_csv(study: Study) -> bytes:
    rows = []
    for case in study.robustness:
        fit = case.fit
        # WHY empty for the linear loss: f_scale only scales a robust loss.
        f_scale = "" if fit.loss == "linear" else _cell(fit.f_scale, HA_DAYS_DECIMALS)
        rows.append([case.name, fit.loss, f_scale, *_estimates(fit, case.r_ci)])
    return _csv(ROBUSTNESS_COLUMNS, rows)


def _profiles_csv(study: Study) -> bytes:
    rows = []
    for param in ("r", "k"):
        values, deviance = study.profiles[param]
        decimals = _PROFILE_VALUE_DECIMALS[param]
        rows += [
            [param, _cell(v, decimals), _cell(d, AICC_DECIMALS)]
            for v, d in zip(values, deviance, strict=True)
        ]
    return _csv(PROFILE_COLUMNS, rows)


def _band_csv(study: Study) -> bytes:
    grid, band = study.band
    fit = study.main.predict(grid)
    rows = [
        [
            str(int(day)),
            (WINDOW_START + timedelta(days=int(day))).isoformat(),
            _cell(fit[i], HA_DAYS_DECIMALS),
            _cell(band.low[i], HA_DAYS_DECIMALS),
            _cell(band.high[i], HA_DAYS_DECIMALS),
        ]
        for i, day in enumerate(grid)
    ]
    return _csv(BAND_COLUMNS, rows)


def _readme(
    study: Study, series_doc: dict, series_json_sha256: str, environment: dict
) -> bytes:
    """README.txt. WHY the year from the last scene: no wall clock."""
    run_id = series_doc["run_id"]
    year = max(scene["date"] for scene in series_doc["scenes"])[:4]
    description = _wrap(
        "A logistic growth model A(t) = K / (1 + ((K - A0) / A0) exp(-r t)) "
        f"fitted to the FULL scenes of {COLUMN} from {WINDOW_START} to "
        f"{WINDOW_END} (t = 0 at {WINDOW_START}; n = {study.window.t.size}) of "
        "one published smolf series. These are research outputs computed from "
        "the published series; they are outside the publish contract and may "
        "change between smolf versions. The method is in issue #123 of the "
        f"smolf repository ({_REPOSITORY})."
    )
    notes = []
    for name in sorted(ANALYSIS_FILES - {"README.txt"}):
        if name.endswith((".tif", ".pdf", "_es.eps")):
            continue
        notes.append(_wrap(f"{name}: {_FILE_NOTES[name]}", "- ", "  "))
    spanish = sorted(n for n in ANALYSIS_FILES if n.endswith("_es.eps"))
    notes.append(
        _wrap(
            f"{', '.join(spanish)}: the same figures with Spanish labels.",
            "- ",
            "  ",
        )
    )
    tifs = sorted(n for n in ANALYSIS_FILES if n.endswith(".tif"))
    notes.append(_wrap(f"{', '.join(tifs)}: the figures as 600 dpi TIFF.", "- ", "  "))
    pdfs = sorted(n for n in ANALYSIS_FILES if n.endswith(".pdf"))
    notes.append(_wrap(f"{', '.join(pdfs)}: the figures as PDF.", "- ", "  "))
    provenance = "\n".join(
        [
            f"run_id: {run_id}",
            f"series_sha256: {series_doc['series_sha256']}",
            "  The hash of the run's internal series.csv (the series id).",
            # WHY on its own line: with the label the hash is 84 columns.
            "series.json sha256:",
            f"  {series_json_sha256}",
            f"analysed by smolf: {__version__}",
            f"bootstrap: B = {study.bootstrap_b}, seed {BOOTSTRAP_SEED}",
            _wrap(
                f"environment: Python {environment['python']}, numpy "
                f"{environment['numpy']}, scipy {environment['scipy']}, "
                f"matplotlib {environment['matplotlib']} on "
                f"{environment['platform']}"
            ),
        ]
    )
    rerun = "\n\n".join(
        [
            _wrap(
                "From a checkout of the smolf repository at the version above, "
                "with the publish of this run in place:"
            ),
            _RERUN.format(run_id=run_id),
        ]
    )
    licence = "\n\n".join(
        [
            _wrap(
                f"(C) {year} {_HOLDER}. Released under the Creative Commons "
                "Attribution 4.0 International license (CC BY 4.0):"
            ),
            f"    {_LICENCE_URL}",
            _wrap(
                "This license covers only the data and figures in this folder. "
                "The smolf code that produced them stays under the MIT License."
            ),
        ]
    )
    sections = [
        _section(_TITLE, description),
        _section("Files", "\n".join(notes)),
        _section("Provenance", provenance),
        _section("How to rerun", rerun),
        _section("Licence", licence),
    ]
    return "\n".join(sections).encode("ascii")


def _sha256sums(files: dict[str, bytes]) -> bytes:
    """``sha256sum -c`` lines for every file but itself, sorted by name.

    WHY not publish.export's helper: it sums a fixed list of bundle files;
    this is the format of the maps and viewer exports.
    """
    return "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n"
        for name, data in sorted(files.items())
    ).encode("ascii")


def study_files(
    study: Study, series_doc: dict, series_json_sha256: str
) -> dict[str, bytes]:
    """Every file of ``ANALYSIS_FILES`` as bytes.

    ``series_doc`` is the verified ``series.json`` the study was run on;
    ``series_json_sha256`` the hash of its bytes. Raises ``ImportError``
    when matplotlib (the ``figures`` extra) is not installed.
    """
    environment = _environment()
    files = {
        "logistic.json": _logistic_json(
            study, series_doc, series_json_sha256, environment
        ),
        "models.csv": _models_csv(study),
        "robustness.csv": _robustness_csv(study),
        "profiles.csv": _profiles_csv(study),
        "band.csv": _band_csv(study),
        **render_figures(study),
        "README.txt": _readme(study, series_doc, series_json_sha256, environment),
    }
    files["SHA256SUMS"] = _sha256sums(files)
    return files


def _matplotlib_installed() -> bool:
    """Whether the ``figures`` extra (matplotlib) is importable."""
    return importlib.util.find_spec("matplotlib") is not None


def analyse_publish(
    from_dir: Path | None = None,
    out_dir: Path | None = None,
    run_id: str | None = None,
    bootstrap_b: int = BOOTSTRAP_B,
) -> Path:
    """Run the 2024 study on a verified publish into ``out_dir``; return it as given.

    Defaults resolve at call time: ``paths.publish_dir()`` and
    ``paths.analysis_dir()``. ``run_id``, when given, must be the publish's
    run. Every check runs before anything is written, so a refusal leaves
    ``out_dir`` as it was: ``AnalysisRefused`` (exit 5 without matplotlib,
    3 too few scenes, 4 fit failure) or ``PublishRefused`` (exit 2).
    """
    # WHY first: the study takes a while; fail before it without matplotlib.
    if not _matplotlib_installed():
        msg = "install the figures extra: uv sync --extra figures"
        raise AnalysisRefused(msg, exit_code=MISSING_FIGURES_EXIT)
    source = paths.publish_dir() if from_dir is None else Path(from_dir)
    target = paths.analysis_dir() if out_dir is None else Path(out_dir)
    series_doc, _, series_json_sha256 = read_publish(source)
    if run_id is not None and run_id != series_doc["run_id"]:
        msg = (
            f"--run {run_id} is not the run of the publish in {source} "
            f"({series_doc['run_id']})"
        )
        raise PublishRefused(msg)
    real = resolve_export_dir(source, target)
    study = run_study(series_doc["scenes"], bootstrap_b=bootstrap_b)
    files = study_files(study, series_doc, series_json_sha256)
    write_export(real, files, target, owns=ANALYSIS_FILES.__contains__)
    return target
