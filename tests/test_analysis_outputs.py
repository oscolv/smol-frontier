"""Output files and figures of the 2024 logistic study (issue #123)."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from smol_frontier import __version__
from smol_frontier.analysis import figures
from smol_frontier.analysis.figures import (
    APPROX_SUFFIX,
    FIGURES,
    FORMATS,
    LANGUAGES,
    ROW_LABELS,
    ROW_LABELS_ES,
    TEXT_EN,
    TEXT_ES,
    figure_files,
    is_approximate,
    month_formatter,
    render_figures,
)
from smol_frontier.analysis.logistic import profile_cutoff
from smol_frontier.analysis.outbreak_2024 import (
    BOOTSTRAP_SEED,
    PLOT_END,
    growth_fit,
    run_study,
)
from smol_frontier.analysis.outputs import ANALYSIS_FILES, study_files

SHA = "f" * 64
RUN_ID = "20261119T200232"
SERIES_SHA = "a4f0473ffec7e28e63a9ab9a71c7a2b172511fbd3d0f0a2c91715a211a91dad5"


@pytest.fixture(scope="module")
def small_study(logistic_scenes):
    return run_study(logistic_scenes, bootstrap_b=50)


@pytest.fixture(scope="module")
def doc(logistic_scenes) -> dict:
    return {
        "run_id": RUN_ID,
        "series_sha256": SERIES_SHA,
        "smolf_version": "0.0.0-not-the-analyser",
        "scenes": logistic_scenes,
    }


@pytest.fixture(scope="module")
def files(small_study, doc) -> dict[str, bytes]:
    return study_files(small_study, doc, SHA)


def _csv(data: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(data.decode("ascii"))))


def test_study_files_are_deterministic(small_study, doc, files):
    assert study_files(small_study, doc, SHA) == files


def test_study_files_are_exactly_the_analysis_files(files):
    assert set(files) == ANALYSIS_FILES
    assert {f"{n}.{e}" for n in FIGURES for e in FORMATS} <= ANALYSIS_FILES


def test_logistic_json_reads_the_study(small_study, files):
    doc = json.loads(files["logistic.json"])
    assert files["logistic.json"].endswith(b"}\n")
    assert doc["run_id"] == RUN_ID
    assert doc["series_sha256"] == SERIES_SHA
    assert doc["series_json_sha256"] == SHA
    assert doc["smolf_version"] == __version__
    assert doc["column"] == "hyacinth_corrected_ha"
    assert doc["window"] == {"start": "2024-07-29", "end": "2025-01-15"}
    assert doc["t0"] == "2024-07-29"
    assert doc["n"] == 17
    assert doc["error_model"] == "lognormal"
    assert doc["r_per_day"] == round(small_study.main.r, 6)
    assert doc["r_ci95"]["low"] == pytest.approx(0.03641, abs=3e-4)
    assert doc["doubling_days"] == pytest.approx(15.71, abs=0.005)
    assert doc["k_ha"] == pytest.approx(766.48, abs=0.005)
    assert doc["a0_ha"] == pytest.approx(22.513, rel=1e-4)
    assert doc["a0_ha"] == round(small_study.main.a0, 3)
    assert doc["aicc"] == round(small_study.models[0].aicc, 3)
    assert doc["profile_cutoff"] == round(profile_cutoff(17, 3), 3) == 4.83
    assert doc["r_squared"] == round(small_study.r2, 4)
    assert doc["forward"]["cut"] == "2024-11-21"
    assert doc["forward"]["n"] == 8
    assert set(doc["diagnostics"]) == {
        "durbin_watson",
        "shapiro_p",
        "shapiro_p_without_2024_12_11",
    }
    assert doc["bootstrap"] == {
        "b": 50,
        "seed": BOOTSTRAP_SEED,
        "n_failed": small_study.band[1].n_failed,
    }


def test_logistic_json_has_null_bound_when_profile_does_not_cross(small_study, doc):
    open_k = replace(small_study, k_ci=(small_study.k_ci[0], None))
    open_r = replace(small_study, r_ci=(None, small_study.r_ci[1]))
    k_doc = json.loads(study_files(open_k, doc, SHA)["logistic.json"])
    r_doc = json.loads(study_files(open_r, doc, SHA)["logistic.json"])
    assert k_doc["k_ci95"]["high"] is None
    assert k_doc["k_ci95"]["low"] is not None
    assert r_doc["r_ci95"]["low"] is None
    # The upper doubling bound comes from the lower r bound.
    assert r_doc["doubling_ci95"]["high"] is None


def test_models_and_robustness_csvs(small_study, files):
    models = _csv(files["models.csv"])
    assert [row["model"] for row in models] == [m.name for m in small_study.models]
    assert list(models[0]) == [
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
    ]
    fixed = {row["model"]: row for row in models}["k_fixed_866_42"]
    assert fixed["k_ha"] == "866.42"
    assert fixed["delta_aicc"] == "0.000"
    assert b"\r" not in files["models.csv"]

    robust = _csv(files["robustness.csv"])
    assert [row["case"] for row in robust] == [r.name for r in small_study.robustness]
    assert list(robust[0]) == [
        "case",
        "loss",
        "f_scale",
        "r_per_day",
        "r_ci95_low",
        "r_ci95_high",
        "k_ha",
        "a0_ha",
    ]
    assert robust[0]["f_scale"] == "0.15"


def test_none_bound_is_an_empty_cell(small_study, doc):
    row = small_study.models[0]
    open_row = replace(row, r_ci=(row.r_ci[0], None))
    study = replace(small_study, models=[open_row, *small_study.models[1:]])
    models = _csv(study_files(study, doc, SHA)["models.csv"])
    assert models[0]["r_ci95_high"] == ""


def test_profiles_and_band_csvs(small_study, files):
    profiles = _csv(files["profiles.csv"])
    assert list(profiles[0]) == ["parameter", "value", "deviance"]
    assert [p["parameter"] for p in profiles] == ["r"] * 81 + ["k"] * 81
    band = _csv(files["band.csv"])
    assert list(band[0]) == ["day", "date", "fit_ha", "low_ha", "high_ha"]
    assert [b["day"] for b in band] == [str(d) for d in range(171)]
    assert band[0]["date"] == "2024-07-29"
    assert band[-1]["date"] == "2025-01-15"
    assert float(band[0]["low_ha"]) <= float(band[0]["fit_ha"])


def test_sha256sums_lists_every_other_file(files):
    lines = files["SHA256SUMS"].decode("ascii").splitlines()
    listed = {}
    for line in lines:
        digest, name = line.split("  ")
        listed[name] = digest
    assert set(listed) == ANALYSIS_FILES - {"SHA256SUMS"}
    assert [line.split("  ")[1] for line in lines] == sorted(listed)
    for name, digest in listed.items():
        assert hashlib.sha256(files[name]).hexdigest() == digest


def test_readme_gives_provenance_and_rerun(files):
    text = files["README.txt"].decode("ascii")
    assert max(len(line) for line in text.splitlines()) <= 79
    for needle in (
        RUN_ID,
        SERIES_SHA,
        SHA,
        __version__,
        "CC BY 4.0",
        "uv sync --extra figures && \\\n",
        "uv run smolf analysis logistic --run " + RUN_ID,
    ):
        assert needle in text
    for name in ANALYSIS_FILES - {"README.txt"}:
        assert name in text


def test_csv_a0_has_three_decimals(files):
    for name in ("models.csv", "robustness.csv"):
        for row in _csv(files[name]):
            assert len(row["a0_ha"].split(".")[1]) == 3


def test_every_row_has_a_readable_label(small_study):
    names = [m.name for m in small_study.models]
    names += [r.name for r in small_study.robustness]
    assert set(names) == set(ROW_LABELS) == set(ROW_LABELS_ES)
    assert ROW_LABELS_ES["without_2024_12_11"] == "Sin 11 dic 2024"
    assert ROW_LABELS_ES["huber_0_15"] == "Pérdida de Huber, escala 0.15"
    assert all("_" not in label for label in ROW_LABELS_ES.values())
    assert ROW_LABELS["k_fixed_866_42"] == "K fixed at 866.42 ha (episode maximum)"
    assert ROW_LABELS["k_fixed_889_34"] == "K fixed at 889.34 ha (later season)"
    assert ROW_LABELS["huber_0_15"] == "Huber loss, f_scale 0.15"
    assert ROW_LABELS["without_2024_12_11"] == "Without 2024-12-11"
    assert all("_" not in label.replace("f_scale", "") for label in ROW_LABELS.values())


def test_only_robust_losses_have_approximate_intervals(small_study):
    approx = {r.name: is_approximate(r.fit) for r in small_study.robustness}
    assert approx == {
        "huber_0_15": True,
        "cauchy_0_15": True,
        "without_2024_12_11": False,
    }
    assert not any(is_approximate(m.fit) for m in small_study.models)
    assert APPROX_SUFFIX == " (approx. CI)"


def test_figures_are_written_and_readable(small_study):
    from PIL import Image

    files = render_figures(small_study)
    assert FORMATS == ("eps", "tif", "pdf")
    assert len(files) == 18
    assert set(files) == set(figure_files())
    assert LANGUAGES == ("en", "es")
    for name in FIGURES:
        for stem in (name, f"{name}_es"):
            assert files[f"{stem}.eps"].startswith(b"%!PS-Adobe")
            assert files[f"{stem}.pdf"].startswith(b"%PDF")
            with Image.open(io.BytesIO(files[f"{stem}.tif"])) as im:
                assert im.format == "TIFF"
                assert im.mode == "RGB"
                assert im.info["dpi"] == pytest.approx((600, 600))
    assert render_figures(small_study) == files  # byte-identical, EPS and TIFF too


def test_figures_draw_open_bounds(small_study):
    open_k = replace(small_study, k_ci=(small_study.k_ci[0], None))
    row = small_study.robustness[0]
    open_r = replace(
        small_study,
        robustness=[replace(row, r_ci=(None, None)), *small_study.robustness[1:]],
    )
    baseline = render_figures(small_study)
    k_files = render_figures(open_k)
    r_files = render_figures(open_r)
    assert set(k_files) == set(r_files) == set(baseline)
    # An open K bound changes F3; an open robustness r interval changes F2.
    assert k_files["F3_profiles.eps"] != baseline["F3_profiles.eps"]
    assert r_files["F2_robustness_r.eps"] != baseline["F2_robustness_r.eps"]


def test_render_figures_needs_matplotlib(small_study, monkeypatch):
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    with pytest.raises(ImportError):
        render_figures(small_study)


def test_logistic_json_refuses_nan(small_study, doc):
    thin = replace(
        small_study, forward=replace(small_study.forward, bias_se=float("nan"))
    )
    with pytest.raises(ValueError):
        study_files(thin, doc, SHA)


def test_nan_profile_point_is_an_empty_cell_and_renders(small_study, doc):
    values, deviance = small_study.profiles["k"]
    holed = deviance.copy()
    holed[0] = float("nan")
    study = replace(
        small_study, profiles={**small_study.profiles, "k": (values, holed)}
    )
    files = study_files(study, doc, SHA)
    k_rows = [p for p in _csv(files["profiles.csv"]) if p["parameter"] == "k"]
    assert k_rows[0]["deviance"] == ""
    assert k_rows[1]["deviance"] != ""
    assert ANALYSIS_FILES <= set(files)


def test_growth_fit_equals_logistic_json(logistic_scenes, files):
    block = growth_fit(logistic_scenes)
    logistic_json = json.loads(files["logistic.json"])
    assert {key: logistic_json[key] for key in block} == block
    assert "t0" in logistic_json
    assert "t0" not in block


def test_render_figures_keeps_the_host_backend(small_study):
    import matplotlib

    before = matplotlib.get_backend()
    try:
        matplotlib.use("svg")
        render_figures(small_study)
        assert matplotlib.get_backend() == "svg"
    finally:
        matplotlib.use(before)


def test_logistic_json_records_the_environment(files):
    import numpy as np

    environment = json.loads(files["logistic.json"])["environment"]
    assert set(environment) == {"python", "numpy", "scipy", "matplotlib", "platform"}
    assert environment["numpy"] == np.__version__
    text = files["README.txt"].decode("ascii")
    assert f"numpy {np.__version__}" in text


def test_spanish_text_covers_every_english_key():
    assert TEXT_ES.keys() == TEXT_EN.keys()
    assert ROW_LABELS_ES.keys() == ROW_LABELS.keys()


def test_spanish_figures_differ_from_english(small_study):
    files = render_figures(small_study)
    assert files["F1_fit_es.eps"] != files["F1_fit.eps"]


def test_month_labels_ignore_the_locale():
    import matplotlib.dates as mdates

    x = mdates.date2num(date(2025, 1, 1))
    assert month_formatter("es")(x) == "ene\n2025"
    assert month_formatter("en")(x) == "Jan\n2025"
    # The year goes under January and under the first tick only.
    x = mdates.date2num(date(2024, 8, 1))
    assert month_formatter("en")(x, 0) == "Aug\n2024"
    assert month_formatter("en")(x, 1) == "Aug"


def _built_figures(study) -> list:
    """Every figure as built by ``render_figures``, before it is saved."""
    import matplotlib

    figures._register_fonts()
    with matplotlib.rc_context():
        matplotlib.rcdefaults()
        matplotlib.rcParams.update(figures.RC)
        return [
            builder(study, lang)
            for lang in LANGUAGES
            for builder in (figures._f1, figures._f2, figures._f3)
        ]


def test_figures_embed_liberation_sans(small_study):
    files = render_figures(small_study)
    assert b"LiberationSans" in files["F1_fit.pdf"]
    assert b"DejaVu" not in files["F1_fit.pdf"]


def test_vendored_font_wins_over_the_system_copy():
    from matplotlib import font_manager

    figures._register_fonts()
    figures._register_fonts()  # safe to repeat
    for weight in ("normal", "bold"):
        prop = font_manager.FontProperties(family=figures.FONT_FAMILY, weight=weight)
        found = font_manager.findfont(prop, fallback_to_default=False)
        assert Path(found).parent == figures.FONT_DIR


def test_missing_font_refuses_to_render(small_study, monkeypatch, tmp_path):
    monkeypatch.setattr(figures, "FONT_DIR", tmp_path)
    with pytest.raises(FileNotFoundError, match="LiberationSans-Regular.ttf"):
        render_figures(small_study)


def test_text_and_lines_meet_emas_minimums(small_study):
    import matplotlib.lines
    import matplotlib.text

    for fig in _built_figures(small_study):
        for text in fig.findobj(matplotlib.text.Text):
            if text.get_text():
                assert 8 <= text.get_fontsize() <= 12
        for line in fig.findobj(matplotlib.lines.Line2D):
            if line.get_visible() and line.get_linestyle() != "None":
                assert line.get_linewidth() >= 0.3
        w, h = fig.get_size_inches()
        assert w * 25.4 == pytest.approx(174, abs=0.5)
        assert h * 25.4 <= 234


def test_panels_are_labelled(small_study):
    import matplotlib

    figures._register_fonts()
    with matplotlib.rc_context():
        matplotlib.rcdefaults()
        matplotlib.rcParams.update(figures.RC)
        built = [
            builder(small_study, lang)
            for lang in LANGUAGES
            for builder in (figures._f1, figures._f3)
        ]
    for fig in built:
        titles = [ax.get_title(loc="left") for ax in fig.axes]
        assert [title[:3] for title in titles] == ["a  ", "b  "]
        assert all(len(title) > 3 for title in titles)


def _texts(ax) -> list[str]:
    return [t.get_text() for t in ax.texts]


def test_f1_explains_the_window_the_dip_and_the_fit(small_study):
    f1, f1_es = (_built_figures(small_study)[i] for i in (0, 3))
    linear, log = f1.axes
    assert linear.get_title(loc="left") == "a  Linear scale"
    assert log.get_title(loc="left") == "b  Logarithmic scale"
    assert _texts(linear) == ["fitting window (n = 17)", "11 Dec 2024"]
    assert _texts(log) == ["exponential phase:\nsets r"]
    assert _texts(f1_es.axes[0]) == ["ventana de ajuste (n = 17)", "11 dic 2024"]
    f2_es = _built_figures(small_study)[4].axes[0]
    rows_es = [t.get_text() for t in f2_es.get_yticklabels()]
    assert "Sin 11 dic 2024, n = 16" in rows_es
    legend = [t.get_text() for t in f1.legends[0].get_texts()]
    assert legend == [
        "high-quality scene, ≥ 95 % observed",
        "excluded (doubtful light), not fitted",
        "K free: r = 0.044 d$^{-1}$, K = 766 ha (band: 95 % residual bootstrap)",
        "Sensitivity, K fixed at 866.42 ha (episode maximum): r = 0.040 d$^{-1}$",
    ]


def test_f1_draws_the_scenes_outside_the_window(logistic_scenes):
    import matplotlib.dates as mdates

    outside = [
        {**logistic_scenes[0], "date": "2024-07-14", "hyacinth_corrected_ha": 111.88},
        {**logistic_scenes[0], "date": "2025-02-04", "hyacinth_corrected_ha": 649.92},
    ]
    study = run_study([*logistic_scenes, *outside], bootstrap_b=20)
    assert study.window.t.size == 17
    linear = _built_figures(study)[0].axes[0]
    drawn = {
        mdates.num2date(x).date()
        for line in linear.lines
        if line.get_marker() == "o"
        for x in line.get_xdata(orig=False)
    }
    assert {date(2024, 7, 14), date(2025, 2, 4)} <= drawn
    # The curve and the band run past the window, to the end of the plot.
    curve = max(linear.lines, key=lambda line: line.get_linewidth())
    assert mdates.num2date(curve.get_xdata(orig=False)[-1]).date() == PLOT_END


def test_f2_clips_the_axis_and_lists_n_and_r(small_study):
    f2 = _built_figures(small_study)[1]
    (ax,) = f2.axes
    high = small_study.models[1].r_ci[1]
    assert ax.get_xlim()[1] < high
    rows = [*small_study.models, *small_study.robustness]
    texts = _texts(ax)
    assert f"to {high:.3f}" in texts
    assert [t for t in texts if not t.startswith("to ")] == [
        f"{row.fit.r:.3f}" for row in rows
    ]
    labels = [t.get_text() for t in ax.get_yticklabels()][::-1]
    assert labels[0] == "K free, log error (main), n = 17"
    assert labels[-1] == "Without 2024-12-11, n = 16"
    colours = {t.get_text(): t.get_color() for t in ax.get_yticklabels()}
    assert colours[labels[0]] == figures.MAIN
    assert colours[labels[2]] == colours[labels[3]] == figures.K_FIXED_COLOUR


def test_f3_puts_k_first_and_names_the_cutoff_and_the_fixed_k(small_study):
    f3 = _built_figures(small_study)[2]
    k_ax, r_ax = f3.axes
    assert k_ax.get_title(loc="left") == "a  K: 95 % CI 650–947 ha"
    assert r_ax.get_title(loc="left").startswith("b  r: 95 % CI 0.0364–0.0538 d")
    assert _texts(k_ax) == ["95 % cut-off,\nF = 4.83", "866", "889"]
    assert _texts(r_ax) == ["r with K fixed\nat 866–889 ha"]
    assert k_ax.get_ylabel() == "Profile deviance, n·ln(SSR/SSR$_{min}$)"
    k_es = _built_figures(small_study)[5].axes[0]
    assert _texts(k_es)[0] == "umbral al 95 %,\nF = 4.83"
    assert k_es.get_ylabel() == "Devianza del perfil, n·ln(SCR/SCR$_{mín}$)"
    assert [t.get_text() for t in k_ax.get_legend().get_texts()] == [
        "main window (n = 17): K = 766 (650–947)"
    ]
    assert [t.get_text() for t in r_ax.get_legend().get_texts()] == [
        "main window: r = 0.0441 (0.0364–0.0538)"
    ]


def test_excluded_scenes_are_not_called_lower_bounds():
    assert TEXT_EN["excluded"] == "excluded (doubtful light), not fitted"
    assert TEXT_ES["excluded"] == "excluida (luz dudosa), no ajustada"


def test_f1_renders_when_every_refit_failed(small_study):
    import numpy as np

    from smol_frontier.analysis.logistic import Band

    grid, band = small_study.plot_band
    empty = np.full(grid.shape, np.nan)
    study = replace(
        small_study, plot_band=(grid, Band(empty, empty.copy(), band.n_failed))
    )
    linear = _built_figures(study)[0].axes[0]
    top = linear.get_ylim()[1]
    assert np.isfinite(top) and top >= max(small_study.window.a)


def test_f1_keeps_a_high_excluded_scene_in_view(small_study):
    window = small_study.window
    high = (date(2025, 2, 10), 2000.0, "HIDDEN")
    study = replace(
        small_study, window=replace(window, excluded=(*window.excluded, high))
    )
    linear = _built_figures(study)[0].axes[0]
    assert linear.get_ylim()[1] > 2000.0


def test_f1_log_panel_skips_a_zero_scene(small_study):
    import matplotlib.dates as mdates

    window = small_study.window
    zero = (date(2024, 7, 5), 0.0)
    study = replace(
        small_study, window=replace(window, context=(zero, *window.context))
    )
    linear, log = _built_figures(study)[0].axes[:2]

    def drawn(ax):
        return {
            mdates.num2date(x).date()
            for line in ax.lines
            if line.get_marker() == "o"
            for x in line.get_xdata(orig=False)
        }

    assert date(2024, 7, 5) in drawn(linear)
    assert date(2024, 7, 5) not in drawn(log)


def test_f3_r_panel_shows_k_fixed_r_outside_the_profile(small_study):
    values, deviance = small_study.profiles["r"]
    fixed = [row.fit.r for row in small_study.models if row.name in figures.K_FIXED]
    narrow = values > min(fixed) + 0.002
    study = replace(
        small_study,
        profiles={**small_study.profiles, "r": (values[narrow], deviance[narrow])},
    )
    r_ax = _built_figures(study)[2].axes[1]
    low, high = r_ax.get_xlim()
    for row in small_study.models:
        if row.name in figures.K_FIXED:
            assert low < row.fit.r < high


def test_render_figures_restores_the_font_list(small_study):
    from matplotlib import font_manager

    before = list(font_manager.fontManager.ttflist)
    render_figures(small_study)
    assert font_manager.fontManager.ttflist == before
