"""`smolf analysis logistic`: the 2024 study from a verified publish.

The seam is the CLI end to end over a minimal publish directory in tmp_path
whose series.json scenes are the committed logistic window (no network, no
scenes). The bootstrap is cut to 50 resamples for speed.
"""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from test_export import (
    RUN_ID,
    _latest_doc,
    _manifest,
    _records,
    _rewrite,
    _write_index,
)
from typer.testing import CliRunner

from smol_frontier import paths, publish
from smol_frontier.analysis import outbreak_2024, outputs
from smol_frontier.analysis.logistic import FitFailed
from smol_frontier.analysis.outputs import ANALYSIS_FILES
from smol_frontier.cli import app

FAST_B = 50

# The fixture fields that the study reads; every other scene field comes
# from a FULL scene of the synthetic series.
_FIXTURE_FIELDS = (
    "date",
    "display_status",
    "quality_light",
    "valid_frac",
    "hyacinth_corrected_ha",
    "hyacinth_raw_ha",
)


def build_publish(pub: Path, scenes: list[dict], levels: Path) -> Path:
    """A minimal verified publish whose series.json scenes are ``scenes``.

    WHY one builder: the publish schema moves (growth_fit, growth_curve); every
    test here builds its publish through this function.
    """
    pub.mkdir(parents=True)
    manifest = _manifest()
    series_doc = publish.series_document(
        _records(), manifest, publish.committed_curve(manifest)
    )
    template = next(s for s in series_doc["scenes"] if s["display_status"] == "FULL")
    series_doc["scenes"] = []
    for scene in scenes:
        entry = copy.deepcopy(template)
        entry.update({key: scene[key] for key in _FIXTURE_FIELDS})
        entry["item_id"] = f"S2A_14QMH_{scene['date'].replace('-', '')}_0_L2A"
        series_doc["scenes"].append(entry)
    series_doc["growth_fit"] = outbreak_2024.growth_fit(series_doc["scenes"])
    # A small B keeps the builder fast; the study never reads this block.
    series_doc["growth_curve"] = outbreak_2024.growth_curve(
        series_doc["scenes"], bootstrap_b=20
    )
    publish.validate("series", series_doc)
    for name, document in (
        ("series.json", series_doc),
        ("latest.json", _latest_doc(levels)),
    ):
        (pub / name).write_text(publish.canonical_json(document), encoding="utf-8")
    _write_index(pub)
    return pub


@pytest.fixture
def levels(tmp_path: Path) -> Path:
    path = tmp_path / "ENDHD.csv"
    path.write_text(
        "Header line\r\n\r\n"
        "Estacion,Fecha,Nivel(m),Precipitacion(mm),VolumenAlm(Mm3),"
        "ObraToma(m3/s),Vertedor(m3/s),Derrame(m3/s),Evaporacion(mm)\r\n"
        "ENDHD,2024-01-09,2010.126,,,,,,\r\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def publish_dir(tmp_path: Path, levels: Path, logistic_scenes: list[dict]) -> Path:
    return build_publish(tmp_path / "publish", logistic_scenes, levels)


@pytest.fixture(autouse=True)
def fast_bootstrap(monkeypatch: pytest.MonkeyPatch) -> None:
    """The CLI runs the default bootstrap; cut it to FAST_B resamples."""
    real = outputs.analyse_publish

    def fast(*args, **kwargs):
        kwargs["bootstrap_b"] = FAST_B
        return real(*args, **kwargs)

    monkeypatch.setattr(outputs, "analyse_publish", fast)


@pytest.fixture(scope="module")
def window_study(logistic_scenes: list[dict]) -> outbreak_2024.Study:
    return outbreak_2024.run_study(logistic_scenes, bootstrap_b=FAST_B)


@pytest.fixture
def cached_study(
    monkeypatch: pytest.MonkeyPatch, window_study: outbreak_2024.Study
) -> None:
    """Serve the window's study computed once (the publish holds the same scenes).

    WHY: one study takes ~10 s; tests about writing and refusing do not need
    a fresh one. The determinism test runs the real study.
    """
    monkeypatch.setattr(outputs, "run_study", lambda scenes, bootstrap_b: window_study)


def _analyse(*args: str):
    return CliRunner().invoke(app, ["analysis", "logistic", *args])


def _run(pub: Path, out: Path, *extra: str):
    return _analyse("--from", str(pub), "--out", str(out), *extra)


def _refused(result, code: int) -> None:
    assert result.exit_code == code, result.output
    assert result.stderr.startswith("refused: ")
    assert result.stderr.count("\n") == 1
    assert result.stdout == ""


def test_writes_outputs_and_reruns_byte_identical(
    publish_dir: Path, tmp_path: Path
) -> None:
    first, second = tmp_path / "a1", tmp_path / "a2"
    result = _run(publish_dir, first, "--run", RUN_ID)
    assert result.exit_code == 0, result.output
    assert result.stdout == f"analysed: {first}\n"
    assert {p.name for p in first.iterdir()} == ANALYSIS_FILES
    assert _run(publish_dir, second).exit_code == 0
    for name in ANALYSIS_FILES:
        assert (first / name).read_bytes() == (second / name).read_bytes(), name
    doc = json.loads((first / "logistic.json").read_text(encoding="utf-8"))
    assert doc["run_id"] == RUN_ID
    assert doc["n"] == 17
    assert doc["r_per_day"] == pytest.approx(0.04412, rel=1e-3)
    assert doc["bootstrap"]["b"] == FAST_B


@pytest.mark.usefixtures("cached_study")
def test_rerun_into_same_out_replaces_it(publish_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "a1"
    assert _run(publish_dir, out).exit_code == 0
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    assert _run(publish_dir, out).exit_code == 0
    assert {p.name: p.read_bytes() for p in out.iterdir()} == before


def test_unverifiable_publish_exits_2(publish_dir: Path, tmp_path: Path) -> None:
    series = publish_dir / "series.json"
    series.write_text(series.read_text(encoding="utf-8") + " ", encoding="utf-8")
    out = tmp_path / "a1"
    result = _run(publish_dir, out)
    _refused(result, 2)
    assert "series.json" in result.stderr
    assert not out.exists()


def test_schema_3_4_publish_exits_2(publish_dir: Path, tmp_path: Path) -> None:
    """A publish written by smolf 0.15.0 (schema 3.4.0, no growth_fit)."""
    series = json.loads((publish_dir / "series.json").read_text(encoding="utf-8"))
    del series["growth_fit"]
    series.update(schema_version="3.4.0", smolf_version="0.15.0")
    _rewrite(publish_dir, "series.json", series)
    out = tmp_path / "a1"
    result = _run(publish_dir, out)
    _refused(result, 2)
    assert "growth_fit" in result.stderr
    assert "series" in result.stderr
    assert not out.exists()


def test_run_mismatch_exits_2(publish_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "a1"
    result = _run(publish_dir, out, "--run", "20991231T000000")
    _refused(result, 2)
    assert "20991231T000000" in result.stderr
    assert RUN_ID in result.stderr
    assert not out.exists()


def test_too_few_scenes_exits_3(
    tmp_path: Path, levels: Path, logistic_scenes: list[dict]
) -> None:
    full = [s for s in logistic_scenes if s["display_status"] == "FULL"]
    pub = build_publish(tmp_path / "publish", full[:7], levels)
    out = tmp_path / "a1"
    _refused(_run(pub, out), 3)
    assert not out.exists()


def test_fit_failure_exits_4(
    monkeypatch: pytest.MonkeyPatch, publish_dir: Path, tmp_path: Path
) -> None:
    def fail(scenes, bootstrap_b):
        raise FitFailed("main fit sits on the K bound")

    monkeypatch.setattr(outbreak_2024, "_study", fail)
    out = tmp_path / "a1"
    result = _run(publish_dir, out)
    _refused(result, 4)
    assert "K bound" in result.stderr
    assert not out.exists()


def test_missing_matplotlib_exits_5(
    monkeypatch: pytest.MonkeyPatch, publish_dir: Path, tmp_path: Path
) -> None:
    def study_must_not_run(*args, **kwargs):
        raise AssertionError("the study ran before the matplotlib check")

    monkeypatch.setattr(outputs, "_matplotlib_installed", lambda: False)
    monkeypatch.setattr(outbreak_2024, "_study", study_must_not_run)
    out = tmp_path / "a1"
    result = _run(publish_dir, out)
    _refused(result, 5)
    assert result.stderr == (
        "refused: install the figures extra: uv sync --extra figures\n"
    )
    assert not out.exists()


def test_out_inside_publish_dir_exits_2(publish_dir: Path) -> None:
    out = publish_dir / "analysis"
    result = _run(publish_dir, out)
    _refused(result, 2)
    assert "inside the publish directory" in result.stderr
    assert not out.exists()


@pytest.mark.usefixtures("cached_study")
def test_refusal_writes_nothing(publish_dir: Path, tmp_path: Path) -> None:
    """A refusal after a good run leaves the earlier output untouched."""
    out = tmp_path / "a1"
    assert _run(publish_dir, out).exit_code == 0
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    _refused(_run(publish_dir, out, "--run", "20991231T000000"), 2)
    series = publish_dir / "series.json"
    series.write_text(series.read_text(encoding="utf-8") + " ", encoding="utf-8")
    _refused(_run(publish_dir, out), 2)
    assert {p.name: p.read_bytes() for p in out.iterdir()} == before
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        ["a1", "publish", "ENDHD.csv"]
    )


@pytest.mark.usefixtures("cached_study")
def test_out_with_foreign_file_exits_2(publish_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "a1"
    out.mkdir()
    (out / "notes.txt").write_text("mine", encoding="utf-8")
    _refused(_run(publish_dir, out), 2)
    assert [p.name for p in out.iterdir()] == ["notes.txt"]


@pytest.mark.usefixtures("cached_study")
def test_defaults_follow_smolf_data_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, publish_dir: Path
) -> None:
    data = tmp_path / "data"
    monkeypatch.setenv(paths.DATA_DIR_ENV, str(data))
    target = data / "outputs/publish"
    target.parent.mkdir(parents=True)
    publish_dir.rename(target)
    result = _analyse()
    assert result.exit_code == 0, result.output
    out = data / "outputs/analysis/logistic_2024"
    assert result.stdout == f"analysed: {out}\n"
    assert {p.name for p in out.iterdir()} == ANALYSIS_FILES


def test_analysis_dir_follows_smolf_data_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(paths.DATA_DIR_ENV, str(tmp_path))
    assert paths.analysis_dir() == tmp_path / "outputs/analysis/logistic_2024"


def test_command_is_registered_when_run_as_module() -> None:
    """``python -m smol_frontier.cli`` registers the command before ``app()``."""
    result = subprocess.run(
        [sys.executable, "-m", "smol_frontier.cli", "analysis", "logistic", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    # WHY: Typer forces a styled terminal under GITHUB_ACTIONS (and
    #   FORCE_COLOR), splitting "--run" with ANSI codes; read it as plain text.
    assert "--run" in re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
