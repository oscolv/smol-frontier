"""Article figures of the 2024 logistic study (issue #123): F1, F2, F3.

Every label and value is read from the ``Study``; nothing is typed in. Each
figure is returned, in English and in Spanish, as the bytes of an EPS, a
600 dpi TIFF and a PDF. The same study on the same platform with the locked
environment (uv.lock) gives byte-identical files; on another platform figure
bytes may differ. matplotlib is an optional dependency (the ``figures``
extra): it is imported only when ``render_figures`` runs, so the rest of the
package works without it.
"""

from __future__ import annotations

import io
import os
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import numpy as np

from smol_frontier.analysis.logistic import (
    BAND_PERCENTILES,
    PROFILE_LEVEL,
    Fit,
    profile_cutoff,
)
from smol_frontier.analysis.outbreak_2024 import (
    DIP_DATE,
    K_FIXED,
    PLOT_MARGIN_DAYS,
    ROBUST_F_SCALE,
    WINDOW_END,
    WINDOW_START,
    Study,
)

FIGURES = ("F1_fit", "F2_robustness_r", "F3_profiles")

# Languages of the figures and the file-name suffix of each. WHY: the English
# figures keep the base names; the Spanish ones add "_es" (docs/decisions.md
# §22).
LANGUAGES = ("en", "es")
_SUFFIX = {"en": "", "es": "_es"}

# File formats of every figure. WHY: Environmental Monitoring and Assessment
# (EMAS) takes vector art as EPS or PDF and raster art as TIFF; the EPS and
# the PDF are the vector versions, the TIFF the raster one.
FORMATS = ("eps", "tif", "pdf")

# Raster resolution of the TIFF. WHY: the figures mix lines and text with
# shaded areas, "combination art" in EMAS's terms, which needs at least
# 600 dpi at final size.
DPI = 600

# Compression of the TIFF. WHY: LZW is lossless and every TIFF reader
# decodes it; uncompressed, a 600 dpi full-width figure weighs ~30 MB.
TIFF_COMPRESSION = "tiff_lzw"

# Figure sizes in inches. WHY: 6.85 in (174 mm) is the full-width figure of
# Environmental Monitoring and Assessment (EMAS), whose page allows at most
# 234 mm of height. F1 and F3 carry their legends below the panels, so the
# panels keep the full width; their heights leave room for those legends at
# 8 pt, EMAS's minimum text size. F2 has one row per model with readable
# labels and needs the full width too.
F1_SIZE = (6.85, 4.6)
F2_SIZE = (6.85, 3.0)
F3_SIZE = (6.85, 4.0)

# The sans-serif typeface of the figures and where its files live. WHY
# Liberation Sans: EMAS asks for Helvetica or Arial; Liberation Sans is
# metric-compatible with Arial and free (SIL OFL 1.1, see fonts/LICENSE).
# WHY vendored: the TTFs ship inside the package, so every machine draws the
# figures with the same file (fonts-liberation 2.1.5), not whichever copy, if
# any, the system has.
FONT_DIR = Path(__file__).parent / "fonts"
FONT_FAMILY = "Liberation Sans"
FONT_FILES = ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf")

# Text size in points. WHY: EMAS asks for 8-12 pt lettering at final size;
# the figures are drawn at their printed size, so 8 pt is the smallest
# readable text the journal accepts.
FONT_SIZE = 8

# rc settings applied on top of matplotlib's built-in defaults. WHY: the
# built-in defaults (not the user's matplotlibrc) and the vendored font keep
# the bytes independent of the machine; Type 42 fonts embed the TrueType
# outlines and keep the PDF (and PostScript) text editable, as EMAS asks
# (embedded fonts). Line widths stay at or above EMAS's 0.3 pt minimum.
RC = {
    "font.family": FONT_FAMILY,
    "font.size": FONT_SIZE,
    "axes.linewidth": 0.6,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "xtick.major.width": 0.6,
    "ytick.major.width": 0.6,
    "legend.frameon": False,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
}

# Metadata written into the files. WHY: matplotlib stamps its version and the
# wall-clock date by default; dropping them makes the bytes reproducible.
# The PostScript backend cannot drop its %%Creator line (None is written as
# "None"), so the EPS names smolf without a version. PNG_METADATA covers the
# intermediate PNG the TIFF is made from (see _tiff).
PNG_METADATA = {"Software": None}
PDF_METADATA = {"CreationDate": None, "Producer": None, "Creator": None}
EPS_METADATA = {"Creator": "smolf"}

# Fixed epoch for the EPS %%CreationDate. WHY: matplotlib's PostScript
# backend stamps the wall-clock time unless SOURCE_DATE_EPOCH is set
# (reproducible-builds.org); 0 is the conventional reproducible value.
SOURCE_DATE_EPOCH = "0"

# Colours (light-mode categorical slots of a colour-blind-checked palette).
# WHY: the main fit carries the blue; sensitivity curves also differ by line
# style, so identity never rests on colour alone. Observations stay
# near-black; scenes drawn but not fitted are grey, not data the fit uses.
MAIN = "#257de0"
BAND = "#b6d5f8"
OBSERVED = "#222222"
NEUTRAL = "#6f6f6f"
EXCLUDED = NEUTRAL
SENSITIVITY = ("#f47230", "#00a888", "#d28e05")
SENSITIVITY_STYLES = ("--", ":", "-.")
WINDOW_SHADE = "#efefef"

# Width in points of the sensitivity curves and of the K-fixed lines. WHY:
# thinner than the main fit (1.6), which they must not compete with, and thick
# enough for the dash patterns and the colours to survive print.
SENSITIVITY_WIDTH = 1.0

# Multiples of each power of ten that get a tick on F1's log axis.
LOG_TICK_STEPS = (1, 2, 5)

# Label of the scenes drawn but not fitted (issue #123, F1). WHY not "lower
# bound": the window's non-FULL scenes are HIDDEN (DOUBTFUL light), not
# LOWER_BOUND (author, 2026-11-30).
EXCLUDED_LABEL = "excluded (doubtful light), not fitted"
# Suffix of F2 rows fitted with a robust loss. WHY: their r interval profiles
# the robust objective, not a likelihood, so its coverage is approximate; a
# least-squares fit (even on fewer scenes) has an exact profile interval.
APPROX_SUFFIX = " (approx. CI)"

# Panel labels and where they sit, in axes coordinates. WHY: EMAS asks for
# lower-case letters in parentheses on multi-part figures; just above the
# top-left corner of each panel, clear of the y-axis label. The letters are
# the same in every language.
PANEL_LABELS = ("(a)", "(b)")
PANEL_LABEL_XY = (-0.12, 1.02)

# Why each K-fixed value was chosen, in K_FIXED order (see outbreak_2024).
_K_FIXED_REASONS = ("episode maximum", "later season")

_WITHOUT_DIP = f"without_{DIP_DATE.isoformat().replace('-', '_')}"

# Readable labels of the study's model and robustness rows, keyed by their
# ids (the CSVs keep the ids). WHY: article figures are read by people who
# never see the ids; every number comes from the study's constants.
ROW_LABELS = {
    "k_free_log": "K free, log error (main)",
    "k_free_additive": "K free, additive error",
    **{
        name: f"K fixed at {k:.2f} ha ({reason})"
        for (name, k), reason in zip(K_FIXED.items(), _K_FIXED_REASONS, strict=True)
    },
    "huber_0_15": f"Huber loss, f_scale {ROBUST_F_SCALE:g}",
    "cauchy_0_15": f"Cauchy loss, f_scale {ROBUST_F_SCALE:g}",
    _WITHOUT_DIP: f"Without {DIP_DATE.isoformat()}",
}

# Every user-visible text of the figures; TEXT_ES has the same keys. WHY fixed
# month names: strftime's %b follows the process locale, so the tick labels
# would change with the machine.
TEXT_EN = {
    "row_labels": ROW_LABELS,
    "approx": APPROX_SUFFIX,
    "excluded": EXCLUDED_LABEL,
    "months": (
        "Jan",
        "Feb",
        "Mar",
        "Apr",
        "May",
        "Jun",
        "Jul",
        "Aug",
        "Sep",
        "Oct",
        "Nov",
        "Dec",
    ),
    "window": "fitted window",
    "band": "{level} bootstrap band",
    "fitted": "FULL scene (fitted)",
    "per_day": "/day",
    "area_axis": "hyacinth area (ha, {scale} scale)",
    "linear": "linear",
    "log": "log",
    "f2_axis": "r (per day), point estimate and {level} profile interval",
    "r_axis": "r (per day)",
    "k_axis": "K (ha)",
    "deviance": "profile deviance",
    "cutoff": "cut-off {cutoff}",
    "interval": "{level} interval {bounds}",
    "open": "open",
    "deviance_axis": "deviance  n ln(S / S_min)",
}

# --- BEGIN Spanish (es) figure text: docs/decisions.md §22 ---
# WHY Spanish here: the study's figures are also read by Spanish-speaking
# readers (the article may go to a Spanish-language venue). Numbers keep the
# decimal point (es-MX). A figure carries no gloss, so the scene status is
# said in words ("escena completa") instead of the FULL code.
_K_FIXED_REASONS_ES = ("máximo del episodio", "temporada posterior")
ROW_LABELS_ES = {
    "k_free_log": "K libre, error logarítmico (principal)",
    "k_free_additive": "K libre, error aditivo",
    **{
        name: f"K fija en {k:.2f} ha ({reason})"
        for (name, k), reason in zip(K_FIXED.items(), _K_FIXED_REASONS_ES, strict=True)
    },
    "huber_0_15": f"Pérdida de Huber, f_scale {ROBUST_F_SCALE:g}",
    "cauchy_0_15": f"Pérdida de Cauchy, f_scale {ROBUST_F_SCALE:g}",
    _WITHOUT_DIP: f"Sin {DIP_DATE.isoformat()}",
}
MONTHS_ES = (
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sep",
    "oct",
    "nov",
    "dic",
)
TEXT_ES = {
    "row_labels": ROW_LABELS_ES,
    "approx": " (IC aprox.)",
    "excluded": "excluida (luz dudosa), no ajustada",
    "months": MONTHS_ES,
    "window": "ventana ajustada",
    "band": "banda bootstrap al {level}",
    "fitted": "escena completa (ajustada)",
    "per_day": "/día",
    "area_axis": "área de lirio (ha, escala {scale})",
    "linear": "lineal",
    "log": "logarítmica",
    "f2_axis": "r (por día), estimación puntual e intervalo de perfil al {level}",
    "r_axis": "r (por día)",
    "k_axis": "K (ha)",
    "deviance": "devianza de perfil",
    "cutoff": "umbral {cutoff}",
    "interval": "intervalo al {level} {bounds}",
    "open": "abierto",
    "deviance_axis": "devianza  n ln(S / S_mín)",
}
# --- END Spanish (es) figure text ---

TEXT = {"en": TEXT_EN, "es": TEXT_ES}


def figure_files() -> tuple[str, ...]:
    """Every figure file name: each of FIGURES per language, in each of FORMATS."""
    return tuple(
        f"{name}{_SUFFIX[lang]}.{ext}"
        for lang in LANGUAGES
        for name in FIGURES
        for ext in FORMATS
    )


def is_approximate(fit: Fit) -> bool:
    """Whether ``fit``'s profile interval is approximate (a robust loss)."""
    return fit.loss != "linear"


def _level_text(level: float) -> str:
    """A confidence level as the figures write it: 0.95 is "95 %"."""
    return f"{level * 100:g} %"


def month_formatter(lang: str):
    """Date tick formatter: month name and year from fixed names, not the locale."""
    import matplotlib.dates as mdates
    from matplotlib.ticker import FuncFormatter

    months = TEXT[lang]["months"]

    def label(x: float, pos: int | None = None) -> str:
        day = mdates.num2date(x)
        return f"{months[day.month - 1]}\n{day.year}"

    return FuncFormatter(label)


def _register_fonts() -> None:
    """Make the vendored Liberation Sans the one matplotlib draws with.

    Safe to call repeatedly. Raises ``FileNotFoundError`` when a vendored TTF
    is missing and ``RuntimeError`` when ``FONT_FAMILY`` still resolves to
    another file.
    """
    from matplotlib import font_manager

    paths = [FONT_DIR / name for name in FONT_FILES]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"vendored font missing: {path}")
    manager = font_manager.fontManager
    known = {Path(entry.fname) for entry in manager.ttflist}
    for path in paths:
        if path not in known:
            manager.addfont(path)
    # WHY to the front: findfont keeps the first entry with the lowest score,
    # so a system copy of the same family listed earlier would win the tie.
    vendored = [e for e in manager.ttflist if Path(e.fname).parent == FONT_DIR]
    others = [e for e in manager.ttflist if Path(e.fname).parent != FONT_DIR]
    manager.ttflist = vendored + others
    manager._findfont_cached.cache_clear()
    for weight in ("normal", "bold"):
        prop = font_manager.FontProperties(family=FONT_FAMILY, weight=weight)
        found = Path(font_manager.findfont(prop, fallback_to_default=False))
        if found.parent != FONT_DIR:
            raise RuntimeError(
                f"{FONT_FAMILY} ({weight}) resolves to {found}, not to {FONT_DIR}"
            )


def _figure(size: tuple[float, float], **kwargs):
    from matplotlib.figure import Figure

    return Figure(figsize=size, layout="constrained", **kwargs)


def _label_panels(axes) -> None:
    for ax, label in zip(axes, PANEL_LABELS, strict=True):
        ax.text(
            *PANEL_LABEL_XY,
            label,
            transform=ax.transAxes,
            fontweight="bold",
            va="bottom",
        )


@contextmanager
def _fixed_creation_date():
    """Set SOURCE_DATE_EPOCH for the block and restore the caller's value."""
    before = os.environ.get("SOURCE_DATE_EPOCH")
    os.environ["SOURCE_DATE_EPOCH"] = SOURCE_DATE_EPOCH
    try:
        yield
    finally:
        if before is None:
            del os.environ["SOURCE_DATE_EPOCH"]
        else:
            os.environ["SOURCE_DATE_EPOCH"] = before


def _tiff(fig) -> bytes:
    """The figure as an RGB, LZW-compressed TIFF at DPI.

    WHY through a PNG: matplotlib writes TIFF as RGBA; EMAS wants no alpha
    channel, so the white-faced (opaque) render is converted to RGB.
    """
    from PIL import Image

    png = io.BytesIO()
    fig.savefig(png, format="png", dpi=DPI, facecolor="white", metadata=PNG_METADATA)
    png.seek(0)
    tif = io.BytesIO()
    with Image.open(png) as im:
        im.convert("RGB").save(
            tif, format="TIFF", dpi=(DPI, DPI), compression=TIFF_COMPRESSION
        )
    return tif.getvalue()


def _save(fig) -> dict[str, bytes]:
    """The figure's bytes in each of FORMATS, keyed by extension."""
    eps, pdf = io.BytesIO(), io.BytesIO()
    fig.savefig(eps, format="eps", metadata=EPS_METADATA)
    fig.savefig(pdf, format="pdf", dpi=DPI, metadata=PDF_METADATA)
    return {"eps": eps.getvalue(), "tif": _tiff(fig), "pdf": pdf.getvalue()}


def _dates(days: np.ndarray) -> list:
    return [WINDOW_START + timedelta(days=int(d)) for d in days]


def _f1(study: Study, lang: str):
    import matplotlib.dates as mdates
    from matplotlib.ticker import LogLocator, NullLocator, ScalarFormatter

    text = TEXT[lang]
    labels = text["row_labels"]
    band_level = (BAND_PERCENTILES[1] - BAND_PERCENTILES[0]) / 100
    fig = _figure(F1_SIZE)
    axes = fig.subplots(1, 2)
    grid, band = study.band
    days = _dates(grid)
    main = study.main
    fit_label = (
        f"{labels[study.models[0].name]}:\n"
        f"r = {main.r:.4f} {text['per_day']}, K = {main.k:.0f} ha, "
        f"RMSE = {study.rmse:.1f} ha, n = {study.window.t.size}"
    )
    sensitivity = study.models[1:]
    for ax, scale in zip(axes, ("linear", "log"), strict=True):
        window = ax.axvspan(
            WINDOW_START, WINDOW_END, color=WINDOW_SHADE, lw=0, label=text["window"]
        )
        shade = ax.fill_between(
            days,
            band.low,
            band.high,
            color=BAND,
            lw=0,
            label=text["band"].format(level=_level_text(band_level)),
        )
        curves = []
        for row, colour, style in zip(
            sensitivity, SENSITIVITY, SENSITIVITY_STYLES, strict=True
        ):
            (curve,) = ax.plot(
                days,
                row.fit.predict(grid),
                color=colour,
                ls=style,
                lw=SENSITIVITY_WIDTH,
                label=f"{labels[row.name]}, r = {row.fit.r:.4f}",
            )
            curves.append(curve)
        (fitted,) = ax.plot(
            days, main.predict(grid), color=MAIN, lw=1.6, label=fit_label
        )
        (observed,) = ax.plot(
            study.window.dates,
            study.window.a,
            "o",
            color=OBSERVED,
            ms=3.5,
            label=text["fitted"],
        )
        excluded = []
        if study.window.excluded:
            excluded = ax.plot(
                [d for d, _, _ in study.window.excluded],
                [a for _, a, _ in study.window.excluded],
                "^",
                mfc="none",
                mec=EXCLUDED,
                mew=0.9,
                ms=4.5,
                label=text["excluded"],
            )
        if ax is axes[0]:
            # WHY this order: the main fit first, then its band and the data,
            # then the sensitivity curves; the window last.
            handles = [fitted, shade, observed, *excluded, *curves, window]
        ax.set_yscale(scale)
        ax.set_xlim(
            WINDOW_START - timedelta(days=PLOT_MARGIN_DAYS),
            WINDOW_END + timedelta(days=PLOT_MARGIN_DAYS),
        )
        ax.xaxis.set_major_locator(mdates.MonthLocator())
        ax.xaxis.set_major_formatter(month_formatter(lang))
        ax.set_ylabel(text["area_axis"].format(scale=text[scale]))
    axes[0].set_ylim(bottom=0)
    # WHY plain numbers at 1-2-5 steps: the fitted areas span under two
    # decades, where powers of ten leave two labels to read values from.
    axes[1].yaxis.set_major_locator(LogLocator(subs=LOG_TICK_STEPS))
    axes[1].yaxis.set_major_formatter(ScalarFormatter())
    axes[1].yaxis.set_minor_locator(NullLocator())
    _label_panels(axes)
    fig.legend(
        handles,
        [h.get_label() for h in handles],
        loc="outside lower center",
        ncols=2,
        fontsize=FONT_SIZE,
    )
    return fig


def _interval_text(low: float | None, high: float | None, fmt: str, lang: str) -> str:
    def side(v: float | None) -> str:
        return TEXT[lang]["open"] if v is None else format(v, fmt)

    return f"[{side(low)}, {side(high)}]"


def _f2(study: Study, lang: str):
    text = TEXT[lang]
    rows = [
        (
            text["row_labels"][row.name]
            + (text["approx"] if is_approximate(row.fit) else ""),
            row.fit.r,
            row.r_ci,
            is_approximate(row.fit),
        )
        for row in [*study.models, *study.robustness]
    ]
    fig = _figure(F2_SIZE)
    ax = fig.subplots()
    points = [r for _, r, _, _ in rows]
    bounds = [b for _, _, ci, _ in rows for b in ci if b is not None]
    span = max(bounds + points) - min(bounds + points)
    left = min(bounds + points) - 0.08 * span
    right = max(bounds + points) + 0.08 * span
    # WHY a band: every row is read against the main fit's interval. Grey,
    # so the main row stays the only blue mark.
    main_low, main_high = rows[0][2]
    ax.axvspan(
        left if main_low is None else main_low,
        right if main_high is None else main_high,
        color=WINDOW_SHADE,
        lw=0,
    )
    ax.axvline(study.main.r, color=MAIN, lw=0.6, ls=":")
    for i, (_, r, (low, high), approx) in enumerate(rows):
        y = len(rows) - 1 - i
        colour = MAIN if i == 0 else (NEUTRAL if approx else OBSERVED)
        ax.plot(
            [left if low is None else low, right if high is None else high],
            [y, y],
            color=colour,
            lw=1.6 if i == 0 else 0.9,
        )
        for bound, edge, marker in ((low, left, "<"), (high, right, ">")):
            if bound is None:
                ax.plot(edge, y, marker, color=colour, ms=4)
        ax.plot(
            r,
            y,
            "o" if not approx else "s",
            color=colour,
            mfc=colour if not approx else "white",
            ms=5 if i == 0 else 4,
        )
    ax.set_xlim(left, right)
    ax.set_yticks(range(len(rows)))
    labels = ax.set_yticklabels([name for name, _, _, _ in reversed(rows)])
    labels[-1].set_fontweight("bold")
    ax.set_xlabel(text["f2_axis"].format(level=_level_text(PROFILE_LEVEL)))
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    return fig


def _f3(study: Study, lang: str):
    text = TEXT[lang]
    fig = _figure(F3_SIZE)
    # WHY a shared y axis: both panels plot the same deviance against the
    # same cut-off, so one scale shows which parameter is better determined.
    axes = fig.subplots(1, 2, sharey=True)
    cutoff = profile_cutoff(study.window.t.size, study.main.n_free)
    panels = (
        ("r", text["r_axis"], study.main.r, study.r_ci, ".4f"),
        ("k", text["k_axis"], study.main.k, study.k_ci, ".0f"),
    )
    intervals = []
    for ax, panel, (key, xlabel, estimate, (low, high), fmt) in zip(
        axes, PANEL_LABELS, panels, strict=True
    ):
        values, deviance = study.profiles[key]
        (curve,) = ax.plot(values, deviance, color=MAIN, lw=1.4, label=text["deviance"])
        threshold = ax.axhline(
            cutoff,
            color=OBSERVED,
            lw=0.7,
            ls="--",
            label=text["cutoff"].format(cutoff=f"{cutoff:.3f}"),
        )
        # An open side runs to the end of the profiled range. The panel's
        # letter tells the two intervals apart in the shared legend.
        interval = text["interval"].format(
            level=_level_text(PROFILE_LEVEL),
            bounds=_interval_text(low, high, fmt, lang),
        )
        intervals.append(
            ax.axvspan(
                values[0] if low is None else low,
                values[-1] if high is None else high,
                color=BAND,
                lw=0,
                label=f"{panel} {interval}",
            )
        )
        ax.axvline(estimate, color=MAIN, lw=0.6, ls=":")
        if key == "k":
            fixed = []
            for (name, k), colour, style in zip(
                K_FIXED.items(), SENSITIVITY[1:], SENSITIVITY_STYLES[1:], strict=True
            ):
                fixed.append(
                    ax.axvline(
                        k,
                        color=colour,
                        lw=SENSITIVITY_WIDTH,
                        ls=style,
                        label=text["row_labels"][name],
                    )
                )
                ax.plot(k, np.interp(k, values, deviance), "o", color=colour, ms=3.5)
        ax.set_xlabel(xlabel)
        ax.set_ylim(bottom=0)
    axes[0].set_ylabel(text["deviance_axis"])
    _label_panels(axes)
    # WHY one legend below both panels: inside, a legend hides the curve's
    # high ends and sits on the shaded interval, which hides that patch; one
    # per panel repeats the curve and the cut-off.
    handles = [curve, threshold, *intervals, *fixed]
    fig.legend(
        handles,
        [h.get_label() for h in handles],
        loc="outside lower center",
        ncols=3,
        fontsize=FONT_SIZE,
    )
    return fig


def render_figures(study: Study) -> dict[str, bytes]:
    """Every file of ``figure_files()``: ``F1_fit.eps``, ..., ``F3_profiles_es.pdf``.

    Raises ``ImportError`` when matplotlib is not installed and
    ``FileNotFoundError`` when a vendored font file is missing.
    """
    import matplotlib

    builders = {"F1_fit": _f1, "F2_robustness_r": _f2, "F3_profiles": _f3}
    files: dict[str, bytes] = {}
    with matplotlib.rc_context(), _fixed_creation_date():
        matplotlib.rcdefaults()
        matplotlib.rcParams.update(RC)
        _register_fonts()
        for lang in LANGUAGES:
            for name in FIGURES:
                stem = f"{name}{_SUFFIX[lang]}"
                for ext, data in _save(builders[name](study, lang)).items():
                    files[f"{stem}.{ext}"] = data
    return files
