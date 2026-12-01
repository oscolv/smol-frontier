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
    PLOT_END,
    PLOT_START,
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
# 234 mm of height. F1 and F3 carry their legends below the panels and a
# title above each; the heights leave the panels about as tall as they are
# wide. F2 has one row per model with readable labels and a column of values.
F1_SIZE = (6.85, 3.9)
F2_SIZE = (6.85, 3.0)
F3_SIZE = (6.85, 3.5)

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
# The mathtext settings draw the superscripts and subscripts (d^-1, SSR_min)
# with the same vendored font, upright, instead of matplotlib's math fonts;
# every math face is set, so none is looked up among the system's fonts.
RC = {
    "font.family": FONT_FAMILY,
    "font.size": FONT_SIZE,
    "axes.linewidth": 0.6,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "xtick.major.width": 0.6,
    "ytick.major.width": 0.6,
    "legend.frameon": False,
    "mathtext.fontset": "custom",
    "mathtext.default": "regular",
    "mathtext.rm": FONT_FAMILY,
    "mathtext.it": FONT_FAMILY,
    "mathtext.sf": FONT_FAMILY,
    "mathtext.tt": FONT_FAMILY,
    "mathtext.cal": FONT_FAMILY,
    "mathtext.bf": f"{FONT_FAMILY}:bold",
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

# Colours. WHY: the main fit carries the blue; everything computed with K
# fixed (F1's sensitivity curve, F2's rows, F3's lines) carries one ochre,
# and F1's curve is also dashed, so identity never rests on colour alone.
# Observations stay near-black. The fitting window is a warm tint, apart from
# the blue of the band drawn over it; its label is a darker tone of the same.
MAIN = "#1f6fc9"
BAND = "#bcd6f3"
OBSERVED = "#222222"
NEUTRAL = "#6f6f6f"
K_FIXED_COLOUR = "#b5762a"
WINDOW_SHADE = "#f2efe6"
WINDOW_INK = "#7a6f52"
# Tint of F2's band (the main fit's interval behind every row) and of the
# profile interval in F3: lighter than BAND, so the marks on it stay clear.
REFERENCE_SHADE = "#e6eff9"
INTERVAL_SHADE = REFERENCE_SHADE

# Width in points of the main curve (F1's fit, F3's profiles) and of F1's
# sensitivity curve. WHY: the main fit is clearly thicker than the
# alternative, which must not compete with it; 1.2 pt is still thick enough
# for the dash pattern and the colour to survive print.
MAIN_WIDTH = 1.8
SENSITIVITY_WIDTH = 1.2

# The sensitivity models F1 draws next to the main fit. WHY only K fixed at
# the episode maximum: the other K-fixed curve (889.34 ha) lies within a line
# width of it and the additive-error curve between it and the main fit, so
# three more curves add ink, not information; F2 and F3 carry all of them.
F1_SENSITIVITY = (next(iter(K_FIXED)),)

# Top of F1's linear axis as a multiple of the highest value drawn. WHY: the
# window's label sits at the top of the shading; the headroom keeps it clear
# of the band and of the highest scenes.
F1_HEADROOM = 1.12

# Offsets in points of F1's notes. The window's label hangs from the top-left
# corner of the shading. The date of the DIP_DATE scene (the one F2's
# "Without ..." row drops, so the reader has to find it) goes below and to
# the right of its marker, in the empty area under the plateau, joined by a
# line. The note on the exponential phase is anchored on the main curve at
# EXPONENTIAL_LABEL_DAY days into the window (mid-rise on the log axis, where
# the curve is still a straight line of slope r) and sits to its right.
WINDOW_LABEL_OFFSET = (3, -3)
DIP_LABEL_OFFSET = (12, -12)
EXPONENTIAL_LABEL_DAY = 30
EXPONENTIAL_LABEL_OFFSET = (16, -4)

# How far F2's r axis reaches past the main fit's interval, in widths of
# that interval. WHY: one very wide interval (K free, additive error) would
# stretch the axis and squeeze every other row; an end beyond the reach is
# drawn as an arrow at the axis edge with its value written beside it.
F2_REACH = 1.0
# Margin of F2's r axis on each side, as a fraction of the range drawn.
F2_MARGIN = 0.08
# Offset in points of F2's column of r values from the right end of the axis.
F2_VALUE_OFFSET = (12, 0)

# Top of F3's deviance axis in multiples of the cut-off. WHY: the profiles
# are read where they cross the cut-off; their far ends (up to four times
# the cut-off) would squeeze that crossing into the bottom of the panels.
F3_CUTOFFS_SHOWN = 2.5
# Height, as a fraction of the panel, of the labels of F3's K-fixed lines.
# WHY: above the cut-off and its label, where the profile leaves room on
# both sides of the lines.
F3_FIXED_LABEL_HEIGHT = 0.72
# Anchor of the legend under each F3 panel, in axes coordinates: below the
# x-axis label.
F3_LEGEND_ANCHOR = (0.5, -0.15)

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

# Panel letters. WHY: EMAS asks for lower-case letters on multi-part
# figures; each opens its panel's bold title ("a  Linear scale"), which says
# what the panel shows. The letters are the same in every language.
PANEL_LETTERS = ("a", "b")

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
    "date": "{day} {month} {year}",
    "full": "high-quality scene, ≥ 95 % observed",
    "main_fit": (
        "K free: r = {r:.3f} d$^{{-1}}$, K = {k:.0f} ha "
        "(band: {level} residual bootstrap)"
    ),
    "sensitivity": "Sensitivity, {label}: r = {r:.3f} d$^{{-1}}$",
    "area_axis": "Water hyacinth area (ha)",
    "linear_title": "Linear scale",
    "log_title": "Logarithmic scale",
    "window": "fitting window (n = {n})",
    "exponential": "exponential phase:\nsets r",
    "n": ", n = {n}",
    "runs_to": "to {bound:.3f}",
    "f2_axis": "Intrinsic rate r (d$^{{-1}}$), {level} profile CI",
    "r_axis": "r (d$^{-1}$)",
    "k_axis": "K (ha)",
    "k_title": "K: {level} CI {interval} ha",
    "r_title": "r: {level} CI {interval} d$^{{\\mathbf{{-1}}}}$",
    "k_legend": "main window (n = {n}): K = {k:.0f} ({interval})",
    "r_legend": "main window: r = {r:.4f} ({interval})",
    "cutoff": "{level} cut-off,\nF = {cutoff:.2f}",
    "r_fixed": "r with K fixed\nat {low:.0f}–{high:.0f} ha",
    "open": "open",
    "deviance_axis": "Profile deviance, n·ln(SSR/SSR$_{min}$)",
}

# --- BEGIN Spanish (es) figure text: docs/decisions.md §22 ---
# WHY Spanish here: the study's figures are also read by Spanish-speaking
# readers (the article may go to a Spanish-language venue). Numbers keep the
# decimal point (es-MX). A figure carries no gloss, so the scene status is
# said in words ("escena completa") instead of the FULL code.
_K_FIXED_REASONS_ES = ("máximo del episodio", "temporada posterior")
# One date template for F1's note and F2's dropped-scene row, so they agree.
DATE_ES = "{day} {month} {year}"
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
ROW_LABELS_ES = {
    "k_free_log": "K libre, error logarítmico (principal)",
    "k_free_additive": "K libre, error aditivo",
    **{
        name: f"K fija en {k:.2f} ha ({reason})"
        for (name, k), reason in zip(K_FIXED.items(), _K_FIXED_REASONS_ES, strict=True)
    },
    "huber_0_15": f"Pérdida de Huber, escala {ROBUST_F_SCALE:g}",
    "cauchy_0_15": f"Pérdida de Cauchy, escala {ROBUST_F_SCALE:g}",
    _WITHOUT_DIP: "Sin "
    + DATE_ES.format(
        day=DIP_DATE.day, month=MONTHS_ES[DIP_DATE.month - 1], year=DIP_DATE.year
    ),
}
TEXT_ES = {
    "row_labels": ROW_LABELS_ES,
    "approx": " (IC aprox.)",
    "excluded": "excluida (luz dudosa), no ajustada",
    "months": MONTHS_ES,
    "date": DATE_ES,
    "full": "escena de alta calidad, ≥ 95 % observado",
    "main_fit": (
        "K libre: r = {r:.3f} d$^{{-1}}$, K = {k:.0f} ha "
        "(banda: bootstrap de residuos al {level})"
    ),
    "sensitivity": "Sensibilidad, {label}: r = {r:.3f} d$^{{-1}}$",
    "area_axis": "Área de lirio acuático (ha)",
    "linear_title": "Escala lineal",
    "log_title": "Escala logarítmica",
    "window": "ventana de ajuste (n = {n})",
    "exponential": "fase exponencial:\ndetermina r",
    "n": ", n = {n}",
    "runs_to": "hasta {bound:.3f}",
    "f2_axis": "Tasa intrínseca r (d$^{{-1}}$), IC de perfil al {level}",
    "r_axis": "r (d$^{-1}$)",
    "k_axis": "K (ha)",
    "k_title": "K: IC al {level} {interval} ha",
    "r_title": "r: IC al {level} {interval} d$^{{\\mathbf{{-1}}}}$",
    "k_legend": "ventana principal (n = {n}): K = {k:.0f} ({interval})",
    "r_legend": "ventana principal: r = {r:.4f} ({interval})",
    "cutoff": "umbral al {level},\nF = {cutoff:.2f}",
    "r_fixed": "r con K fija\nen {low:.0f}–{high:.0f} ha",
    "open": "abierto",
    "deviance_axis": "Devianza del perfil, n·ln(SCR/SCR$_{mín}$)",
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
    """Date tick formatter: month names from fixed lists, not the locale.

    The year goes under January and under the first tick only.
    """
    import matplotlib.dates as mdates
    from matplotlib.ticker import FuncFormatter

    months = TEXT[lang]["months"]

    def label(x: float, pos: int | None = None) -> str:
        day = mdates.num2date(x)
        month = months[day.month - 1]
        return f"{month}\n{day.year}" if day.month == 1 or pos == 0 else month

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
    _clear_font_cache()
    for weight in ("normal", "bold"):
        prop = font_manager.FontProperties(family=FONT_FAMILY, weight=weight)
        found = Path(font_manager.findfont(prop, fallback_to_default=False))
        if found.parent != FONT_DIR:
            raise RuntimeError(
                f"{FONT_FAMILY} ({weight}) resolves to {found}, not to {FONT_DIR}"
            )


def _clear_font_cache() -> None:
    """Drop findfont's memo after the font list changed.

    WHY guarded: ``_findfont_cached`` is private to matplotlib; without it
    there is no memo to clear, and ``_register_fonts`` still checks what
    the family resolves to.
    """
    from matplotlib import font_manager

    cached = getattr(font_manager.fontManager, "_findfont_cached", None)
    if cached is not None:
        cached.cache_clear()


@contextmanager
def _restored_fonts(saved: list):
    from matplotlib import font_manager

    try:
        yield
    finally:
        font_manager.fontManager.ttflist = saved
        _clear_font_cache()


def _figure(size: tuple[float, float], **kwargs):
    from matplotlib.figure import Figure

    return Figure(figsize=size, layout="constrained", **kwargs)


def _title_panels(axes, titles) -> None:
    for ax, letter, title in zip(axes, PANEL_LETTERS, titles, strict=True):
        ax.set_title(f"{letter}  {title}", loc="left", fontweight="bold")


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


def _day_text(day, lang: str) -> str:
    """A date as the figures write it: "11 Dec 2024"."""
    text = TEXT[lang]
    return text["date"].format(
        day=day.day, month=text["months"][day.month - 1], year=day.year
    )


def _range_text(low: float | None, high: float | None, fmt: str, lang: str) -> str:
    """An interval as "low–high"; an open side is written out."""

    def side(v: float | None) -> str:
        return TEXT[lang]["open"] if v is None else format(v, fmt)

    return f"{side(low)}–{side(high)}"


def _f1(study: Study, lang: str):
    import matplotlib.dates as mdates
    from matplotlib.lines import Line2D
    from matplotlib.ticker import LogLocator, NullLocator, ScalarFormatter

    text = TEXT[lang]
    band_level = _level_text((BAND_PERCENTILES[1] - BAND_PERCENTILES[0]) / 100)
    fig = _figure(F1_SIZE)
    axes = fig.subplots(1, 2)
    grid, band = study.plot_band
    days = _dates(grid)
    main = study.main
    window = study.window
    rows = {row.name: row for row in study.models}
    scenes = sorted([*zip(window.dates, window.a, strict=True), *window.context])
    # WHY finite and with the excluded scenes: a band with no successful
    # refit is all NaN, and a doubtful scene above every FULL one must not
    # fall off the linear panel.
    top = max(
        [a for _, a in scenes]
        + [a for _, a, _ in window.excluded]
        + band.high[np.isfinite(band.high)].tolist()
    )
    for ax, scale in zip(axes, ("linear", "log"), strict=True):
        ax.axvspan(WINDOW_START, WINDOW_END, color=WINDOW_SHADE, lw=0, zorder=0)
        ax.fill_between(days, band.low, band.high, color=BAND, lw=0)
        curves = []
        for name in F1_SENSITIVITY:
            prediction = rows[name].fit.predict(grid)
            top = max(top, prediction.max())
            (curve,) = ax.plot(
                days,
                prediction,
                color=K_FIXED_COLOUR,
                ls="--",
                lw=SENSITIVITY_WIDTH,
                label=text["sensitivity"].format(
                    label=text["row_labels"][name], r=rows[name].fit.r
                ),
            )
            curves.append(curve)
        (fitted,) = ax.plot(
            days,
            main.predict(grid),
            color=MAIN,
            lw=MAIN_WIDTH,
            label=text["main_fit"].format(r=main.r, k=main.k, level=band_level),
        )
        # WHY a white edge: a scene on top of a curve stays a separate mark.
        # Scenes outside the window get the same mark as the fitted ones:
        # the shading says which were fitted.
        # WHY positive only on the log axis: a 0 ha scene outside the window
        # has no place there; the linear panel still draws it.
        shown = scenes if scale == "linear" else [(d, a) for d, a in scenes if a > 0]
        (observed,) = ax.plot(
            [d for d, _ in shown],
            [a for _, a in shown],
            "o",
            color=OBSERVED,
            mec="white",
            mew=0.5,
            ms=4.5,
            label=text["full"],
        )
        excluded = []
        if window.excluded:
            dropped = [(d, a) for d, a, _ in window.excluded]
            if scale == "log":
                dropped = [(d, a) for d, a in dropped if a > 0]
            excluded = ax.plot(
                [d for d, _ in dropped],
                [a for _, a in dropped],
                "^",
                mfc="white",
                mec=OBSERVED,
                mew=0.7,
                ms=4.5,
                label=text["excluded"],
            )
        ax.set_yscale(scale)
        ax.set_xlim(PLOT_START, PLOT_END)
        ax.xaxis.set_major_locator(mdates.MonthLocator())
        ax.xaxis.set_major_formatter(month_formatter(lang))
        ax.set_ylabel(text["area_axis"])
    linear, log = axes
    linear.set_ylim(0, F1_HEADROOM * top)
    linear.annotate(
        text["window"].format(n=window.t.size),
        (mdates.date2num(WINDOW_START), 1),
        xycoords=linear.get_xaxis_transform(),
        xytext=WINDOW_LABEL_OFFSET,
        textcoords="offset points",
        va="top",
        color=WINDOW_INK,
    )
    for day, area in zip(window.dates, window.a, strict=True):
        if day == DIP_DATE:
            linear.annotate(
                _day_text(day, lang),
                (day, area),
                xytext=DIP_LABEL_OFFSET,
                textcoords="offset points",
                va="top",
                arrowprops={
                    "arrowstyle": "-",
                    "lw": 0.6,
                    "color": OBSERVED,
                    "shrinkA": 1,
                    "shrinkB": 3,
                },
            )
    log.annotate(
        text["exponential"],
        (
            WINDOW_START + timedelta(days=EXPONENTIAL_LABEL_DAY),
            float(main.predict(np.array([float(EXPONENTIAL_LABEL_DAY)]))[0]),
        ),
        xytext=EXPONENTIAL_LABEL_OFFSET,
        textcoords="offset points",
        va="top",
    )
    # WHY plain numbers at 1-2-5 steps: the areas span about two decades,
    # where powers of ten leave two or three labels to read values from.
    log.yaxis.set_major_locator(LogLocator(subs=LOG_TICK_STEPS))
    log.yaxis.set_major_formatter(ScalarFormatter())
    log.yaxis.set_minor_locator(NullLocator())
    _title_panels(axes, (text["linear_title"], text["log_title"]))
    # WHY below the panels, in two columns: the legend says in full what each
    # mark is and carries the fitted values, so the figure is read without
    # the text; scenes on the left, curves on the right.
    marks = [observed, *excluded]
    lines = [fitted, *curves]
    rows_n = max(len(marks), len(lines))
    blank = Line2D([], [], ls="none", label="")
    handles = [
        *marks,
        *[blank] * (rows_n - len(marks)),
        *lines,
        *[blank] * (rows_n - len(lines)),
    ]
    fig.legend(handles=handles, loc="outside lower center", ncols=2, fontsize=FONT_SIZE)
    return fig


def _f2(study: Study, lang: str):
    text = TEXT[lang]
    rows = [
        (
            row.name,
            text["row_labels"][row.name]
            + (text["approx"] if is_approximate(row.fit) else "")
            + text["n"].format(n=row.fit.n),
            row.fit.r,
            row.r_ci,
            is_approximate(row.fit),
        )
        for row in [*study.models, *study.robustness]
    ]
    fig = _figure(F2_SIZE)
    ax = fig.subplots()
    points = [r for _, _, r, _, _ in rows]
    bounds = [b for _, _, _, ci, _ in rows for b in ci if b is not None]
    main_low, main_high = rows[0][3]
    # The axis covers every estimate and every interval end within F2_REACH
    # of the main interval; an open main bound counts as the estimate.
    ref_low = study.main.r if main_low is None else main_low
    ref_high = study.main.r if main_high is None else main_high
    reach = F2_REACH * (ref_high - ref_low)
    drawn = points + [b for b in bounds if ref_low - reach <= b <= ref_high + reach]
    span = max(drawn) - min(drawn)
    left = min(drawn) - F2_MARGIN * span
    right = max(drawn) + F2_MARGIN * span
    # WHY a band: every row is read against the main fit's interval.
    ax.axvspan(
        left if main_low is None else main_low,
        right if main_high is None else main_high,
        color=REFERENCE_SHADE,
        lw=0,
    )
    colours = []
    for i, (name, _, r, (low, high), approx) in enumerate(rows):
        y = len(rows) - 1 - i
        if i == 0:
            colour = MAIN
        elif name in K_FIXED:
            colour = K_FIXED_COLOUR
        else:
            colour = NEUTRAL if approx else OBSERVED
        colours.append(colour)
        # An end off the axis (open, or beyond the reach) stops at the edge
        # with an arrow; one beyond the reach also states its value, above
        # the line and inside the axis (the column of r values is outside).
        ends = []
        for bound, edge, marker, offset, ha in (
            (low, left, "<", (6, 3), "left"),
            (high, right, ">", (-6, 3), "right"),
        ):
            inside = bound is not None and left <= bound <= right
            ends.append(bound if inside else edge)
            if inside:
                continue
            ax.plot(edge, y, marker, color=colour, ms=4, clip_on=False)
            if bound is not None:
                ax.annotate(
                    text["runs_to"].format(bound=bound),
                    (edge, y),
                    xytext=offset,
                    textcoords="offset points",
                    ha=ha,
                    va="bottom",
                    color=colour,
                )
        ax.plot(ends, [y, y], color=colour, lw=MAIN_WIDTH if i == 0 else 1.2)
        ax.plot(
            r,
            y,
            "o" if not approx else "s",
            color=colour,
            mfc=colour if not approx else "white",
            mec="white" if not approx else colour,
            mew=0.6 if not approx else 1.0,
            ms=6.5 if i == 0 else 5,
        )
        # The column of r values, right of the axis.
        ax.annotate(
            f"{r:.3f}",
            (1, y),
            xycoords=ax.get_yaxis_transform(),
            xytext=F2_VALUE_OFFSET,
            textcoords="offset points",
            va="center",
            annotation_clip=False,
        )
    ax.set_xlim(left, right)
    ax.set_ylim(-0.6, len(rows) - 0.4)
    ax.set_yticks(range(len(rows)))
    labels = ax.set_yticklabels([label for _, label, _, _, _ in reversed(rows)])
    for label, colour in zip(labels, reversed(colours), strict=True):
        label.set_color(colour)
    labels[-1].set_fontweight("bold")
    ax.set_xlabel(text["f2_axis"].format(level=_level_text(PROFILE_LEVEL)))
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    return fig


def _f3(study: Study, lang: str):
    text = TEXT[lang]
    level = _level_text(PROFILE_LEVEL)
    fig = _figure(F3_SIZE)
    # WHY a shared y axis: both panels plot the same deviance against the
    # same cut-off, so one scale shows which parameter is better determined.
    # WHY K first: its wide interval is the finding; r is the contrast.
    axes = fig.subplots(1, 2, sharey=True)
    n = study.window.t.size
    cutoff = profile_cutoff(n, study.main.n_free)
    k_range = _range_text(*study.k_ci, ".0f", lang)
    r_range = _range_text(*study.r_ci, ".4f", lang)
    panels = (
        (
            "k",
            text["k_axis"],
            study.main.k,
            study.k_ci,
            text["k_legend"].format(n=n, k=study.main.k, interval=k_range),
        ),
        (
            "r",
            text["r_axis"],
            study.main.r,
            study.r_ci,
            text["r_legend"].format(r=study.main.r, interval=r_range),
        ),
    )
    for ax, (key, xlabel, estimate, (low, high), label) in zip(
        axes, panels, strict=True
    ):
        values, deviance = study.profiles[key]
        # An open side runs to the end of the profiled range.
        ax.axvspan(
            values[0] if low is None else low,
            values[-1] if high is None else high,
            color=INTERVAL_SHADE,
            lw=0,
        )
        ax.axvline(estimate, color=MAIN, lw=0.6, ls=":")
        ax.plot(values, deviance, color=MAIN, lw=MAIN_WIDTH, label=label)
        ax.axhline(cutoff, color=OBSERVED, lw=0.7, ls="--")
        ax.set_xlabel(xlabel)
        ax.set_xlim(*_profile_xlim(key, values, study))
        ax.set_ylim(0, F3_CUTOFFS_SHOWN * cutoff)
        # WHY a legend under each panel: it carries that panel's estimate
        # and interval, as the reader needs them next to the curve.
        ax.legend(
            loc="upper center",
            bbox_to_anchor=F3_LEGEND_ANCHOR,
            fontsize=FONT_SIZE,
        )
    k_ax, r_ax = axes
    # The cut-off is named once, under its line at the right of the K
    # panel, where the profile has already risen above it.
    k_ax.annotate(
        text["cutoff"].format(level=level, cutoff=cutoff),
        (1, cutoff),
        xycoords=k_ax.get_yaxis_transform(),
        xytext=(-3, -3),
        textcoords="offset points",
        ha="right",
        va="top",
    )
    # The K-fixed values on the K profile, each with its value beside it,
    # and the r each one gives on the r profile.
    fixed_r = {row.name: row.fit.r for row in study.models if row.name in K_FIXED}
    sides = (((-3, 0), "right"), ((3, 0), "left"))
    for (name, k), (offset, ha) in zip(K_FIXED.items(), sides, strict=True):
        k_ax.axvline(k, color=K_FIXED_COLOUR, lw=0.8)
        k_ax.annotate(
            f"{k:.0f}",
            (k, F3_FIXED_LABEL_HEIGHT),
            xycoords=k_ax.get_xaxis_transform(),
            xytext=offset,
            textcoords="offset points",
            ha=ha,
            va="center",
            color=K_FIXED_COLOUR,
        )
        r_ax.axvline(fixed_r[name], color=K_FIXED_COLOUR, lw=0.8)
    r_ax.annotate(
        text["r_fixed"].format(low=min(K_FIXED.values()), high=max(K_FIXED.values())),
        (max(fixed_r.values()), F3_FIXED_LABEL_HEIGHT),
        xycoords=r_ax.get_xaxis_transform(),
        xytext=(4, 0),
        textcoords="offset points",
        va="center",
        color=K_FIXED_COLOUR,
        # The estimate's dotted line runs behind the label.
        bbox={"facecolor": INTERVAL_SHADE, "edgecolor": "none", "pad": 1.5},
    )
    k_ax.set_ylabel(text["deviance_axis"])
    _title_panels(
        axes,
        (
            text["k_title"].format(level=level, interval=k_range),
            text["r_title"].format(level=level, interval=r_range),
        ),
    )
    return fig


def _profile_xlim(key: str, values: np.ndarray, study: Study) -> tuple[float, float]:
    """F3's x range: the profiled range, widened on the r panel to the r of
    every K-fixed fit, whose lines and label must stay on the panel."""
    low, high = float(values[0]), float(values[-1])
    if key == "r":
        fixed = [row.fit.r for row in study.models if row.name in K_FIXED]
        span = high - low
        low = min(low, min(fixed) - 0.05 * span)
        high = max(high, max(fixed) + 0.05 * span)
    return low, high


def render_figures(study: Study) -> dict[str, bytes]:
    """Every file of ``figure_files()``: ``F1_fit.eps``, ..., ``F3_profiles_es.pdf``.

    Raises ``ImportError`` when matplotlib is not installed and
    ``FileNotFoundError`` when a vendored font file is missing.
    """
    import matplotlib

    builders = {"F1_fit": _f1, "F2_robustness_r": _f2, "F3_profiles": _f3}
    files: dict[str, bytes] = {}
    from matplotlib import font_manager

    # WHY saved and restored: _register_fonts reorders matplotlib's
    # process-wide font list, which must not outlive the rendering.
    saved_fonts = list(font_manager.fontManager.ttflist)
    with (
        matplotlib.rc_context(),
        _fixed_creation_date(),
        _restored_fonts(saved_fonts),
    ):
        matplotlib.rcdefaults()
        matplotlib.rcParams.update(RC)
        _register_fonts()
        for lang in LANGUAGES:
            for name in FIGURES:
                stem = f"{name}{_SUFFIX[lang]}"
                for ext, data in _save(builders[name](study, lang)).items():
                    files[f"{stem}.{ext}"] = data
    return files
