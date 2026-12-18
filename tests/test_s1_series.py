"""Tests for the Sentinel-1 series builder and the S1 identity gate."""

import csv
import json
import time
from datetime import date

import pytest

from smol_frontier import paths
from smol_frontier.hydro.levels import StaleLevelsError
from smol_frontier.s1 import gate as s1_gate
from smol_frontier.s1 import series as s1_series
from smol_frontier.sources.opera import S1Pass

_REF = s1_gate.load_reference()
_IDS = [
    "S1A_T078_20170221T004834",
    "S1A_T041_20250212T123421",
    "S1C_T041_20261030T123317",
]


def _passes(ids=_IDS):
    return [S1Pass.from_item_id(i) for i in ids]


def _row(s1_pass, **over):
    """A series row carrying the reference's gated values."""
    ref = _REF[s1_pass.item_id]
    row = {column: None for column in s1_series.COLUMNS}
    row.update(
        date=s1_pass.date.isoformat(),
        datetime_utc=s1_pass.datetime_utc.isoformat(),
        orbit=s1_pass.orbit,
        item_id=s1_pass.item_id,
        hyacinth_raw_ha=ref["hyacinth_raw_ha"],
        threshold_db=ref["threshold_db"],
        alt_hyacinth_raw_ha=ref["alt_hyacinth_raw_ha"],
        hyacinth_corrected_ha=ref["hyacinth_corrected_ha"],
        official_use=ref["official_use"],
        flags=ref["flags"],
        granules=ref["granules"],
        sha256=ref["sha256"],
    )
    row.update(over)
    return row


@pytest.fixture
def s1_env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "s1_dir", lambda: tmp_path / "s1out")
    monkeypatch.setattr(paths, "s1_cache_dir", lambda: tmp_path / "s1")
    monkeypatch.setattr(s1_series, "last_day_with_level", lambda: date(2026, 12, 31))
    return tmp_path / "s1out" / "series"


def test_reference_extract_matches_the_published_profile():
    assert len(_REF) == 911
    assert sum(r["official_use"] for r in _REF.values()) == 460
    assert {r["orbit"] for r in _REF.values() if r["official_use"]} == {"DESC"}


def test_build_writes_a_sorted_csv_and_a_complete_manifest(s1_env):
    run = s1_series.build_s1_run(_passes(_IDS[::-1]), run_id="r1", process_fn=_row)
    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest["status"] == "complete"
    assert manifest["counts"] == {"passes": 3, "official": 2}
    assert manifest["series_sha256"] == s1_series.sha256_file(
        run / s1_series.SERIES_CSV
    )
    with open(run / s1_series.SERIES_CSV, newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        rows = list(reader)
    assert tuple(header) == s1_series.COLUMNS
    assert [r[header.index("item_id")] for r in rows] == _IDS
    assert s1_series.latest_run_dir() == run


def test_a_failing_pass_leaves_the_run_incomplete_and_resume_finishes_it(s1_env):
    calls = []

    def flaky(s1_pass):
        calls.append(s1_pass.item_id)
        if s1_pass.item_id == _IDS[1]:
            raise OSError("read failed")
        return _row(s1_pass)

    run = s1_series.build_s1_run(_passes(), run_id="r1", process_fn=flaky)
    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest["status"] == "incomplete"
    assert not (run / s1_series.SERIES_CSV).exists()
    assert s1_series.latest_run_dir() is None

    calls.clear()
    run = s1_series.build_s1_run(_passes(), run_id="r1", resume=True, process_fn=_row)
    assert calls == []  # _row is not flaky; only the failed pass was redone
    assert json.loads((run / "manifest.json").read_text())["status"] == "complete"


def test_resume_refuses_other_settings_and_a_fresh_run_refuses_an_existing_id(
    s1_env, monkeypatch
):
    s1_series.build_s1_run(_passes(), run_id="r1", process_fn=_row)
    with pytest.raises(s1_series.S1RunRefused, match="already exists"):
        s1_series.build_s1_run(_passes(), run_id="r1", process_fn=_row)
    monkeypatch.setattr(s1_series, "s1_config_hash", lambda: "other")
    with pytest.raises(s1_series.S1RunRefused, match="other settings"):
        s1_series.build_s1_run(_passes(), run_id="r1", resume=True, process_fn=_row)


def test_build_refuses_stale_levels_and_uncached_passes(s1_env, monkeypatch):
    monkeypatch.setattr(s1_series, "last_day_with_level", lambda: date(2025, 1, 1))
    with pytest.raises(StaleLevelsError):
        s1_series.build_s1_run(_passes(), process_fn=_row)
    monkeypatch.setattr(s1_series, "last_day_with_level", lambda: date(2026, 12, 31))
    with pytest.raises(s1_series.S1RunRefused, match="not cached"):
        s1_series.build_s1_run(_passes())


def test_resume_refuses_another_pass_list_or_optical_settings(s1_env, monkeypatch):
    s1_series.build_s1_run(_passes(_IDS[:2]), run_id="r1", process_fn=_row)
    with pytest.raises(s1_series.S1RunRefused, match="passes_sha256"):
        s1_series.build_s1_run(_passes(), run_id="r1", resume=True, process_fn=_row)
    monkeypatch.setattr(s1_series, "config_hash", lambda: "other")
    with pytest.raises(s1_series.S1RunRefused, match="config_hash"):
        s1_series.build_s1_run(
            _passes(_IDS[:2]), run_id="r1", resume=True, process_fn=_row
        )


def test_resume_refuses_another_code_version(s1_env, monkeypatch):
    s1_series.build_s1_run(_passes(), run_id="r1", process_fn=_row)
    real = s1_series.current_fingerprint()
    monkeypatch.setattr(
        s1_series, "current_fingerprint", lambda: {**real, "git_commit": "other"}
    )
    with pytest.raises(s1_series.S1RunRefused, match="git_commit"):
        s1_series.build_s1_run(_passes(), run_id="r1", resume=True, process_fn=_row)


def test_a_resume_that_ends_incomplete_drops_the_previous_csv(s1_env):
    from typer.testing import CliRunner

    from smol_frontier.cli import app

    run = s1_series.build_s1_run(_passes(), run_id="r1", process_fn=_row)
    (run / "passes" / f"{_IDS[1]}.json").unlink()

    def fail(s1_pass):
        raise OSError("read failed")

    s1_series.build_s1_run(_passes(), run_id="r1", resume=True, process_fn=fail)
    assert not (run / s1_series.SERIES_CSV).exists()
    assert not s1_series.is_complete(run)
    result = CliRunner().invoke(app, ["gate", "s1-identity", "--run", str(run)])
    assert result.exit_code == 1
    assert "no complete S1 run" in result.output


def test_an_interrupt_cancels_the_queued_passes(s1_env):
    ids = list(_REF)[:40]
    calls = []

    def interrupted(s1_pass):
        calls.append(s1_pass.item_id)
        if len(calls) == 1:
            raise KeyboardInterrupt
        time.sleep(0.02)
        return _row(s1_pass)

    with pytest.raises(KeyboardInterrupt):
        s1_series.build_s1_run(
            _passes(ids), run_id="r1", workers=1, process_fn=interrupted
        )
    assert len(calls) < len(ids)


def _subset(ids):
    return {i: _REF[i] for i in ids}


def test_gate_passes_identical_rows_and_reports_corrected_deltas(s1_env):
    rows = {p.item_id: _row(p) for p in _passes()}
    rows[_IDS[1]]["hyacinth_corrected_ha"] = (
        _REF[_IDS[1]]["hyacinth_corrected_ha"] + 0.01
    )
    run = s1_series.build_s1_run(
        _passes(), run_id="r1", process_fn=lambda p: rows[p.item_id]
    )
    result = s1_gate.compare(run / s1_series.SERIES_CSV, _subset(_IDS))
    assert result.passed
    assert [(i, d) for i, d in result.corrected_deltas if d] == [(_IDS[1], 0.01)]
    assert "PASS" in s1_gate.render(result, run / s1_series.SERIES_CSV, "x")


def test_gate_fails_on_a_flag_a_raw_area_or_a_missing_pass(s1_env):
    def wrong(p):
        if p.item_id == _IDS[0]:
            return _row(p, flags="ASC_LATE")
        return _row(p, hyacinth_raw_ha=1.0)

    run = s1_series.build_s1_run(_passes(_IDS[:2]), run_id="r1", process_fn=wrong)
    result = s1_gate.compare(run / s1_series.SERIES_CSV, _subset(_IDS))
    assert not result.passed
    assert result.missing == [_IDS[2]]
    assert {(i, c) for i, c, _, _ in result.mismatches} == {
        (_IDS[0], "flags"),
        (_IDS[1], "hyacinth_raw_ha"),
    }
    assert "FAIL" in s1_gate.render(result, run / s1_series.SERIES_CSV, None)


def test_cli_gate_writes_its_report_and_exits_1_on_a_raw_difference(
    s1_env, monkeypatch
):
    from typer.testing import CliRunner

    from smol_frontier.cli import app

    monkeypatch.setattr(paths, "gate_dir", lambda: s1_env.parent / "gate")
    monkeypatch.setattr(s1_gate, "load_reference", lambda: _subset(_IDS))
    good = s1_series.build_s1_run(_passes(), run_id="r1", process_fn=_row)
    bad = s1_series.build_s1_run(
        _passes(),
        run_id="r2",
        process_fn=lambda p: _row(p, official_use=not _REF[p.item_id]["official_use"]),
    )

    result = CliRunner().invoke(app, ["gate", "s1-identity", "--run", str(good)])
    assert result.exit_code == 0
    assert "**PASS**" in result.output
    assert len(list((s1_env.parent / "gate").glob("s1_identity_*.md"))) == 1

    result = CliRunner().invoke(app, ["gate", "s1-identity", "--run", str(bad)])
    assert result.exit_code == 1
    assert "**FAIL**" in result.output
    assert "official_use" in result.output


def test_cli_gate_without_a_run_exits_1(s1_env):
    from typer.testing import CliRunner

    from smol_frontier.cli import app

    result = CliRunner().invoke(app, ["gate", "s1-identity"])
    assert result.exit_code == 1
    assert "no complete S1 run" in result.output


def test_cli_series_build_refuses_stale_levels_with_exit_2(s1_env, monkeypatch):
    from typer.testing import CliRunner

    from smol_frontier.cli import app

    monkeypatch.setattr(s1_series, "last_day_with_level", lambda: date(2017, 1, 1))
    result = CliRunner().invoke(app, ["s1", "series", "build", "--reference"])
    assert result.exit_code == 2
    assert "levels update" in result.output


def test_cli_series_build_refuses_uncached_passes_with_exit_1(s1_env):
    from typer.testing import CliRunner

    from smol_frontier.cli import app

    result = CliRunner().invoke(app, ["s1", "series", "build", "--reference"])
    assert result.exit_code == 1
    assert "not cached" in result.output
