"""Tests for the resumable series builder (offline, tiny fakes).

No network: every test either monkeypatches the per-scene function or the
seams inside process_scene (resolve/ingest/classify/bed). The live run is
the `smolf series build` CLI, never a pytest test.
"""

import csv
import hashlib
import importlib
import json
import math
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from typer.testing import CliRunner

from smol_frontier import cli, paths, series
from smol_frontier.classify.pipeline import SceneResult
from smol_frontier.cli import app
from smol_frontier.config import settings
from smol_frontier.hydro.bed import BedCorrection
from smol_frontier.series import (
    SERIES_FIELDS,
    FingerprintMismatch,
    SeriesTarget,
    build_run,
    check_fingerprint,
)
from smol_frontier.sources.stac import AllBackendsFailed


def _targets(n: int = 5) -> list[SeriesTarget]:
    base = date(2024, 1, 1)
    return [
        SeriesTarget(
            day=base + timedelta(days=i),
            item_id=f"S2A_14QMH_2024010{i + 1}_0_L2A",
        )
        for i in range(n)
    ]


def _fake_row(target: SeriesTarget, index: int) -> dict:
    dense, interface = 100.0 + index, 50.25 + index
    return {
        "date": target.day.isoformat(),
        "item_id_requested": target.item_id,
        "item_id_used": target.item_id,
        "backend_used": "earth-search",
        "fallback": False,
        "tile_cloud_pct": 5.5 + index,
        "light": "GOOD",
        "regime": "clean",
        "valid_frac": 0.98,
        "cloud_frac": 0.015,
        "dense_ha": dense,
        "interface_ha": interface,
        "hyacinth_raw_ha": dense + interface,
        "hyacinth_under_haze_ha": 0.0,
        "water_ha": 900.0,
        "soil_ha": 10.0,
        "pct_reservoir_raw": 12.345,
        "bed_applied": True,
        "bed_reason": "",
        "level_m": 2010.12,
        "margin_m": 2010.55,
        "expected_bed_ha": 300.0,
        "removed_ha": 20.0,
        "dense_corrected_ha": dense - 5.0,
        "interface_corrected_ha": interface - 15.0,
        "hyacinth_corrected_ha": dense + interface - 20.0,
        "pct_reservoir_corrected": 10.76,
    }


def _fake_record(target: SeriesTarget) -> dict:
    index = int(target.item_id[14:16])
    return {
        "date": target.day.isoformat(),
        "item_id_requested": target.item_id,
        "item_id_used": target.item_id,
        "backend_used": "earth-search",
        "fallback": False,
        "tile_cloud_pct": 5.5 + index,
        "status": "ok",
        "valid_frac": 0.98,
        "error": "",
        "cache_sha256": "deadbeef",
        "row": _fake_row(target, index),
    }


def _make_fake(interrupt_at: int | None = None):
    """Deterministic per-scene fake, optionally raising once to interrupt."""
    calls = {"n": 0}

    def fake(target: SeriesTarget) -> dict:
        calls["n"] += 1
        if interrupt_at is not None and calls["n"] == interrupt_at:
            raise KeyboardInterrupt
        return _fake_record(target)

    return fake


def _read_manifest(run_dir: Path) -> dict:
    return json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))


def test_two_runs_are_byte_identical(tmp_path: Path) -> None:
    targets = _targets()
    first = build_run(
        run_id="run_a",
        targets=targets,
        process_fn=_make_fake(),
        output_dir=tmp_path,
        command=["smolf", "series", "build"],
        workers=2,
    )
    second = build_run(
        run_id="run_b",
        targets=targets,
        process_fn=_make_fake(),
        output_dir=tmp_path,
        command=["smolf", "series", "build"],
        workers=2,
    )
    csv_a = (tmp_path / "run_a" / "series.csv").read_bytes()
    csv_b = (tmp_path / "run_b" / "series.csv").read_bytes()
    assert csv_a == csv_b
    assert first["series_sha256"] == second["series_sha256"]
    assert first["series_sha256"] == hashlib.sha256(csv_a).hexdigest()
    assert list(csv.DictReader(csv_a.decode().splitlines()).fieldnames or []) == list(
        SERIES_FIELDS
    )


def test_interrupt_then_resume_matches_uninterrupted(tmp_path: Path) -> None:
    targets = _targets()
    with pytest.raises(KeyboardInterrupt):
        build_run(
            run_id="run_k",
            targets=targets,
            process_fn=_make_fake(interrupt_at=3),
            output_dir=tmp_path,
            command=["smolf", "series", "build"],
            workers=1,
        )
    assert _read_manifest(tmp_path / "run_k")["status"] == "running"
    resumed = build_run(
        run_id="run_k",
        resume=True,
        process_fn=_make_fake(),
        output_dir=tmp_path,
        workers=1,
    )
    assert resumed["status"] == "complete"
    build_run(
        run_id="run_full",
        targets=targets,
        process_fn=_make_fake(),
        output_dir=tmp_path,
        command=["smolf", "series", "build"],
        workers=1,
    )
    assert (tmp_path / "run_k" / "series.csv").read_bytes() == (
        tmp_path / "run_full" / "series.csv"
    ).read_bytes()


def test_resume_with_other_config_hash_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_run(
        run_id="run_fp",
        targets=_targets(2),
        process_fn=_make_fake(),
        output_dir=tmp_path,
        command=["smolf", "series", "build"],
    )
    monkeypatch.setattr(series, "config_hash", lambda: "0" * 64)
    with pytest.raises(FingerprintMismatch, match="config_hash differs"):
        build_run(run_id="run_fp", resume=True, output_dir=tmp_path)
    # Not retryable (the code changed), so the CLI exits 1, not the
    # retry-later 2, and names no run on stdout.
    monkeypatch.setattr(paths, "series_dir", lambda: tmp_path)
    result = CliRunner().invoke(app, ["series", "build", "--resume", "run_fp"])
    assert result.exit_code == 1
    assert "config_hash differs" in result.stderr
    assert result.stdout == ""


def test_check_fingerprint_names_every_diff() -> None:
    current = {"git_commit": "aaa", "dirty": False, "config_hash": "111"}
    check_fingerprint(dict(current), current, "run_x")  # no raise
    with pytest.raises(FingerprintMismatch) as info:
        check_fingerprint(
            {"git_commit": "bbb", "dirty": True, "config_hash": "111"},
            current,
            "run_x",
        )
    assert "git_commit differs" in str(info.value)
    assert "dirty differs" in str(info.value)
    assert "config_hash" not in str(info.value)


def test_skipped_and_error_scenes_stay_out_of_csv(tmp_path: Path) -> None:
    def fake(target: SeriesTarget) -> dict:
        if "0102" in target.item_id:
            record = _fake_record(target)
            record["status"] = "skipped"
            record["valid_frac"] = 0.5
            record["row"] = None
            return record
        if "0103" in target.item_id:
            raise RuntimeError("boom")
        return _fake_record(target)

    manifest = build_run(
        run_id="run_mix",
        targets=_targets(3),
        process_fn=fake,
        output_dir=tmp_path,
        command=["smolf", "series", "build"],
    )
    rows = list(csv.DictReader((tmp_path / "run_mix" / "series.csv").open()))
    assert len(rows) == 1
    assert manifest["counts"] == {"requested": 3, "ok": 1, "skipped": 1, "errors": 1}
    by_id = {entry["item_id_requested"]: entry for entry in manifest["scenes"]}
    skipped = by_id["S2A_14QMH_20240102_0_L2A"]
    assert skipped["status"] == "skipped"
    assert skipped["valid_frac"] == 0.5
    error = by_id["S2A_14QMH_20240103_0_L2A"]
    assert error["status"] == "error"
    assert error["error"] == "boom"


def test_bed_not_applied_leaves_corrected_columns_empty(tmp_path: Path) -> None:
    def fake(target: SeriesTarget) -> dict:
        record = _fake_record(target)
        assert isinstance(record["row"], dict)
        record["row"].update(
            {
                "bed_applied": False,
                "bed_reason": "no SIH level for 2024-01-01",
                "margin_m": None,
                "expected_bed_ha": None,
                "removed_ha": None,
                "dense_corrected_ha": None,
                "interface_corrected_ha": None,
                "hyacinth_corrected_ha": None,
                "pct_reservoir_corrected": None,
            }
        )
        return record

    build_run(
        run_id="run_bed",
        targets=_targets(1),
        process_fn=fake,
        output_dir=tmp_path,
        command=["smolf", "series", "build"],
    )
    (row,) = list(csv.DictReader((tmp_path / "run_bed" / "series.csv").open()))
    assert row["bed_applied"] == "false"
    assert row["bed_reason"] == "no SIH level for 2024-01-01"
    assert row["level_m"] == "2010.12"
    for column in (
        "margin_m",
        "expected_bed_ha",
        "removed_ha",
        "dense_corrected_ha",
        "interface_corrected_ha",
        "hyacinth_corrected_ha",
        "pct_reservoir_corrected",
    ):
        assert row[column] == "", column


def test_manifest_carries_run_provenance(tmp_path: Path) -> None:
    manifest = build_run(
        run_id="run_prov",
        targets=_targets(2),
        process_fn=_make_fake(),
        output_dir=tmp_path,
        command=["smolf", "series", "build", "--workers", "8"],
    )
    assert manifest["run_id"] == "run_prov"
    assert manifest["status"] == "complete"
    assert manifest["started_utc"] and manifest["finished_utc"]
    assert manifest["command"] == ["smolf", "series", "build", "--workers", "8"]
    assert manifest["mode"] == "reference"
    assert set(manifest["code"]) == {"git_commit", "dirty", "config_hash"}
    assert len(manifest["code"]["git_commit"]) == 40
    assert isinstance(manifest["code"]["dirty"], bool)
    assert set(manifest["environment"]) == {
        "package_version",
        "python_version",
        "uv_lock_sha256",
    }
    assert set(manifest["inputs"]) == {
        "aoi_polygon",
        "ENDHD_csv",
        "stage_area_curve_csv",
        "flood_stage_tif",
        "reference_csv",
    }
    assert len(manifest["requested"]) == 2
    (entry,) = [e for e in manifest["scenes"] if e["status"] == "ok"][:1]
    assert set(entry) >= {
        "item_id_requested",
        "item_id_used",
        "backend_used",
        "status",
        "cache_sha256",
    }


def _scene_result(valid_fraction: float) -> SceneResult:
    ha = {
        settings.CLASS_NODATA: 0.0,
        settings.CLASS_WATER: 900.0,
        settings.CLASS_DENSE_HYACINTH: 100.0,
        settings.CLASS_INTERFACE: 50.0,
        settings.CLASS_BARE_SOIL: 10.0,
    }
    return SceneResult(
        scene_id="fake",
        class_map=np.zeros((2, 2), dtype=np.uint8),
        ha_per_class=ha,
        hyacinth_total_ha=150.0,
        pct_reservoir=12.0,
        reservoir_area_ha=1261.75,
        valid_fraction=valid_fraction,
        cloud_fraction=0.01,
        gmm1_sep=2.0,
        gmm2_sep=2.0,
        nir_thr_used=None,
        nir_water_frac=0.1,
        n_rescued=0,
        n_substrate=0,
    )


_INSIDE = np.zeros((2, 2), dtype=bool)


@pytest.fixture(autouse=True)
def _no_day_mirror(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(series, "load_day_masks", lambda *args: (None, None))


def _fake_scene(item_id: str) -> SimpleNamespace:
    return SimpleNamespace(id=item_id, source="earth-search", cloud_cover=7.5)


def test_process_scene_records_fallback_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A fallback ingest lands in the record and the manifest entry."""
    target = SeriesTarget(day=date(2026, 10, 27), item_id="S2C_14QMH_20261027_0_L2A")
    monkeypatch.setattr(
        series, "resolve_scene", lambda day, item_id: (_fake_scene(item_id), "")
    )
    monkeypatch.setattr(
        series,
        "ingest_with_fallback",
        lambda scene: (
            SimpleNamespace(scene=scene, transform="t", crs="c", inside=_INSIDE),
            "used earth-search: pc anomalous",
        ),
    )
    monkeypatch.setattr(
        series,
        "classify_scene",
        lambda ing, mirror=None, *, submerged=None: _scene_result(0.98),
    )
    bed = BedCorrection(
        applied=False,
        reason="no level",
        level_m=math.nan,
        margin_m=math.nan,
        expected_bed_ha=0.0,
        removed_ha=0.0,
        hyacinth_corrected_ha=150.0,
        dense_corrected_ha=100.0,
        interface_corrected_ha=50.0,
        pct_corrected=11.9,
    )
    monkeypatch.setattr(series, "correct_bed", lambda *args: bed)
    record = series.process_scene(target)
    assert record["status"] == "ok"
    assert record["note"] == "used earth-search: pc anomalous"
    entry = series._manifest_entry(record)
    assert entry["note"] == "used earth-search: pc anomalous"
    assert "row" not in entry


def test_process_scene_skips_poor_before_bed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real skip rule: valid_frac < MIN_VALID_FRACTION → skipped, no bed."""
    target = SeriesTarget(day=date(2025, 7, 29), item_id="S2A_14QMH_20250729_0_L2A")
    monkeypatch.setattr(
        series, "resolve_scene", lambda day, item_id: (_fake_scene(item_id), "")
    )
    monkeypatch.setattr(
        series,
        "ingest_with_fallback",
        lambda scene: (
            SimpleNamespace(scene=scene, transform="t", crs="c", inside=_INSIDE),
            "",
        ),
    )
    monkeypatch.setattr(
        series,
        "classify_scene",
        lambda ing, mirror=None, *, submerged=None: _scene_result(0.5),
    )

    def _forbidden(*args, **kwargs):
        msg = "bed correction must not run for a skipped scene"
        raise AssertionError(msg)

    monkeypatch.setattr(series, "correct_bed", _forbidden)
    record = series.process_scene(target)
    assert record["status"] == "skipped"
    assert record["valid_frac"] == 0.5
    assert record["row"] is None


def test_process_scene_ok_applies_real_quality_and_bed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real ok path: quality light/regime plus the bed verdict in the row."""
    target = SeriesTarget(day=date(2024, 6, 9), item_id="S2A_14QMH_20240609_0_L2A")
    monkeypatch.setattr(
        series, "resolve_scene", lambda day, item_id: (_fake_scene(item_id), "")
    )
    monkeypatch.setattr(
        series,
        "ingest_with_fallback",
        lambda scene: (
            SimpleNamespace(scene=scene, transform="t", crs="c", inside=_INSIDE),
            "",
        ),
    )
    monkeypatch.setattr(
        series,
        "classify_scene",
        lambda ing, mirror=None, *, submerged=None: _scene_result(0.98),
    )
    bed = BedCorrection(
        applied=True,
        reason="",
        level_m=2010.12,
        margin_m=2010.55,
        expected_bed_ha=300.0,
        removed_ha=20.0,
        hyacinth_corrected_ha=130.0,
        dense_corrected_ha=95.0,
        interface_corrected_ha=35.0,
        pct_corrected=10.3,
    )
    monkeypatch.setattr(series, "correct_bed", lambda *args: bed)
    record = series.process_scene(target)
    assert record["status"] == "ok"
    row = record["row"]
    assert isinstance(row, dict)
    assert row["light"] == "GOOD"
    assert row["regime"] == "clean"
    assert row["tile_cloud_pct"] == 7.5
    assert row["bed_applied"] is True
    assert row["hyacinth_corrected_ha"] == 130.0


def test_process_scene_resolve_failure_is_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = SeriesTarget(day=date(2024, 1, 1), item_id="missing-item")
    monkeypatch.setattr(
        series,
        "resolve_scene",
        lambda day, item_id: (_ for _ in ()).throw(RuntimeError("no such item")),
    )
    record = series.process_scene(target)
    assert record["status"] == "error"
    assert record["error"] == "no such item"
    assert record["item_id_used"] == ""


# --- SIH level preflight and the dirty flag ---------------------------------


def test_check_levels_cover_accepts_targets_up_to_last_level_day() -> None:
    targets = _targets(3)
    series.check_levels_cover(targets, targets[-1].day)


def test_check_levels_cover_names_every_uncovered_day() -> None:
    targets = _targets(4)
    with pytest.raises(series.StaleLevelsError) as info:
        series.check_levels_cover(targets, targets[1].day)
    message = str(info.value)
    assert f"ends {targets[1].day.isoformat()}" in message
    assert targets[2].day.isoformat() in message
    assert targets[3].day.isoformat() in message
    assert targets[0].day.isoformat() not in message.split("no level for")[1]
    assert "smolf levels update" in message


def test_check_levels_cover_with_no_level_record_refuses_everything() -> None:
    with pytest.raises(series.StaleLevelsError, match="ends none"):
        series.check_levels_cover(_targets(1), None)


def test_stale_levels_refuse_fresh_build_before_writing(tmp_path: Path) -> None:
    targets = _targets(3)
    with pytest.raises(series.StaleLevelsError):
        build_run(
            run_id="run_stale",
            targets=targets,
            process_fn=_make_fake(),
            output_dir=tmp_path,
            levels_end=lambda: targets[0].day,
        )
    assert not (tmp_path / "run_stale").exists()


def test_cli_announces_the_run_only_once_it_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    targets = _targets(2)
    monkeypatch.setattr(paths, "series_dir", lambda: tmp_path)
    monkeypatch.setattr(series, "list_reference_targets", lambda: targets)
    monkeypatch.setattr(series, "last_day_with_level", lambda: targets[0].day)
    refused = CliRunner().invoke(app, ["series", "build"])
    assert refused.exit_code == 2
    assert "run:" not in refused.output
    assert refused.stdout == ""
    assert refused.stderr.startswith("error: SIH level record ends")

    monkeypatch.setattr(series, "last_day_with_level", lambda: targets[-1].day)
    monkeypatch.setattr(series, "process_scene", _make_fake())
    built = CliRunner().invoke(app, ["series", "build"])
    assert built.exit_code == 0, built.output
    first = built.stdout.splitlines()[0]
    assert first.startswith("run: ") and first.endswith(" (new)")
    run_id = first.split()[1]
    assert (tmp_path / run_id / "manifest.json").is_file()


def test_cli_interrupt_before_the_run_starts_offers_no_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted() -> list[SeriesTarget]:
        raise KeyboardInterrupt

    monkeypatch.setattr(paths, "series_dir", lambda: tmp_path)
    monkeypatch.setattr(series, "list_reference_targets", interrupted)
    result = CliRunner().invoke(app, ["series", "build"])
    assert result.exit_code == 130
    assert "interrupted before the run started; nothing written" in result.stderr
    assert "--resume" not in result.output
    assert not any(tmp_path.iterdir())


def test_cli_maps_stale_levels_to_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    targets = _targets(3)
    monkeypatch.setattr(paths, "series_dir", lambda: tmp_path)
    monkeypatch.setattr(series, "list_reference_targets", lambda: targets)
    monkeypatch.setattr(series, "last_day_with_level", lambda: targets[0].day)
    result = CliRunner().invoke(app, ["series", "build"])
    assert result.exit_code == 2
    assert f"error: SIH level record ends {targets[0].day.isoformat()}" in result.output
    assert targets[1].day.isoformat() in result.output
    assert targets[2].day.isoformat() in result.output
    assert "smolf levels update" in result.output
    assert not any(tmp_path.iterdir())


def test_cli_maps_catalog_outage_on_extend_to_exit_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*args: object, **kwargs: object) -> list:
        raise AllBackendsFailed("all STAC backends failed: earth-search")

    monkeypatch.setattr(paths, "series_dir", lambda: tmp_path)
    monkeypatch.setattr(series, "list_reference_targets", lambda: _targets(3))
    monkeypatch.setattr(series, "search_scenes", down)
    result = CliRunner().invoke(app, ["series", "build", "--extend"])
    assert result.exit_code == 2
    assert result.output.count("error:") == 1
    assert "Earth Search is unreachable" in result.output
    assert "Retry later" in result.output
    assert not any(tmp_path.iterdir())


def test_new_scene_search_queries_earth_search_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []

    def fake_search(start: date, end: date, max_cloud: float, **kwargs: object) -> list:
        calls.append({"start": start, "end": end, **kwargs})
        return [
            SimpleNamespace(
                id="S2C_14QMH_20261111_0_L2A",
                datetime=datetime(2026, 11, 11, 17, 0),
            )
        ]

    monkeypatch.setattr(series, "search_scenes", fake_search)
    targets = series.list_extend_targets({date(2026, 11, 1)}, date(2026, 11, 16))
    # WHY: a Planetary Computer search would hand back PC item ids, which
    #   differ from Earth Search ids and would churn the series identity.
    assert calls == [
        {
            "start": series.EXTEND_START,
            "end": date(2026, 11, 16),
            "backends": ("earth-search",),
        }
    ]
    assert targets == [
        series.SeriesTarget(day=date(2026, 11, 11), item_id="S2C_14QMH_20261111_0_L2A")
    ]


def test_extend_keeps_scenes_inside_a_longer_reference_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: the v2026-11-19 reference runs to 2026-11-08 but lacks
    2026-10-19 and 2026-11-06, which v0.7.x runs had already published."""
    found = [
        ("S2A_14QMH_20261019_1_L2A", date(2026, 10, 19)),
        ("S2C_14QMH_20261027_0_L2A", date(2026, 10, 27)),
        ("S2C_14QMH_20261106_0_L2A", date(2026, 11, 6)),
        ("S2A_14QMH_20261108_1_L2A", date(2026, 11, 8)),
        ("S2B_14QMH_20261111_0_L2A", date(2026, 11, 11)),
    ]

    def fake_search(start: date, end: date, max_cloud: float, **kwargs: object) -> list:
        return [
            SimpleNamespace(id=item_id, datetime=datetime(d.year, d.month, d.day, 17))
            for item_id, d in found
        ]

    monkeypatch.setattr(series, "search_scenes", fake_search)
    reference_days = {date(2026, 10, 12), date(2026, 10, 27), date(2026, 11, 8)}
    targets = series.list_extend_targets(reference_days, date(2026, 11, 19))
    # A reference date keeps its reference item, even when Earth Search now
    # lists another processing for it.
    assert targets == [
        series.SeriesTarget(date(2026, 10, 19), "S2A_14QMH_20261019_1_L2A"),
        series.SeriesTarget(date(2026, 11, 6), "S2C_14QMH_20261106_0_L2A"),
        series.SeriesTarget(date(2026, 11, 11), "S2B_14QMH_20261111_0_L2A"),
    ]


def test_extend_before_its_start_never_searches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: object, **kwargs: object) -> list:
        raise AssertionError("new-scene search must not run")

    monkeypatch.setattr(series, "search_scenes", forbidden)
    today = series.EXTEND_START - timedelta(days=1)
    assert series.list_extend_targets(set(), today) == []


def test_build_without_extend_never_searches_new_scenes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: object, **kwargs: object) -> list:
        raise AssertionError("new-scene search must not run")

    targets = _targets(3)
    monkeypatch.setattr(series, "search_scenes", forbidden)
    monkeypatch.setattr(series, "list_reference_targets", lambda: targets)
    # Stale levels refuse right after target listing: the search was skipped.
    with pytest.raises(series.StaleLevelsError):
        series.build_run(
            run_id="run_noext",
            extend=False,
            output_dir=tmp_path,
            levels_end=lambda: targets[0].day,
        )


def test_cli_unexpected_runtime_error_still_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(**kwargs: object) -> dict:
        raise RuntimeError("boom")

    monkeypatch.setattr(paths, "series_dir", lambda: tmp_path)
    monkeypatch.setattr(cli, "build_run", boom)
    result = CliRunner().invoke(app, ["series", "build"])
    assert result.exit_code == 1
    assert "error: boom" in result.output


def test_level_and_curve_inputs_do_not_mark_the_tree_dirty() -> None:
    porcelain = "".join(f" M {path}\n" for path in series.HASHED_INPUT_PATHS)
    assert "data/hydro/ENDHD.csv" in series.HASHED_INPUT_PATHS
    assert "data/hydro/ENDHD.csv.json" in series.HASHED_INPUT_PATHS
    assert series.is_dirty(porcelain) is False
    assert series.is_dirty("") is False


def test_series_import_ignores_a_data_dir_outside_the_repo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(paths.DATA_DIR_ENV, str(tmp_path))
    copy = tmp_path / "hydro/ENDHD.csv"
    copy.parent.mkdir()
    copy.write_bytes(b"x")
    assert paths.levels_read_path() == copy  # the record resolves outside the repo
    before = series.HASHED_INPUT_PATHS
    snapshot = dict(series.__dict__)
    try:
        reloaded = importlib.reload(series)
        assert reloaded.HASHED_INPUT_PATHS == before
        assert reloaded.is_dirty(" M src/smol_frontier/series.py\n")
        assert reloaded.is_dirty(" M data/hydro/ENDHD.csv\n") is False
    finally:
        # Put back the original objects so classes imported elsewhere still match.
        series.__dict__.clear()
        series.__dict__.update(snapshot)


def test_code_and_other_data_changes_still_mark_the_tree_dirty() -> None:
    assert series.is_dirty(" M data/hydro/ENDHD.csv\n M src/smol_frontier/series.py\n")
    assert series.is_dirty("?? data/hydro/notes.txt\n")
    assert series.is_dirty("R  data/hydro/ENDHD.csv -> data/aoi/endho.gpkg\n")


def test_config_hash_ignores_the_aoi_location(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A moved checkout must still resume (#24): AOI_PATH is a location."""
    hashes = []
    for name in ("a", "b"):
        moved = replace(settings, AOI_PATH=tmp_path / name / "x.shp")
        monkeypatch.setattr(series, "settings", moved)
        hashes.append(series.config_hash())
    assert hashes[0] == hashes[1]


def test_config_hash_changes_with_a_threshold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = series.config_hash()
    monkeypatch.setattr(
        series, "settings", replace(settings, TAU_WATER=settings.TAU_WATER + 0.01)
    )
    assert series.config_hash() != before


def test_process_scene_passes_the_day_mirror_and_records_haze_ha(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = SeriesTarget(day=date(2026, 10, 27), item_id="S2C_14QMH_20261027_0_L2A")
    mirror = np.ones((2, 2), dtype=bool)
    loads: list[tuple] = []

    def fake_mirror(day, transform, crs, shape):
        loads.append((day, transform, crs, shape))
        return mirror, ~mirror

    seen: list[object] = []

    def fake_classify(ing, m=None, *, submerged=None):
        assert np.array_equal(submerged, ~mirror)
        seen.append(m)
        return replace(_scene_result(0.98), hyacinth_under_haze_ha=12.345)

    ing = SimpleNamespace(
        scene=_fake_scene(target.item_id),
        transform="t",
        crs="c",
        inside=_INSIDE,
    )
    monkeypatch.setattr(
        series, "resolve_scene", lambda day, item_id: (_fake_scene(item_id), "")
    )
    monkeypatch.setattr(series, "ingest_with_fallback", lambda scene: (ing, ""))
    monkeypatch.setattr(series, "load_day_masks", fake_mirror)
    monkeypatch.setattr(series, "classify_scene", fake_classify)
    bed = BedCorrection(
        applied=False,
        reason="no level",
        level_m=math.nan,
        margin_m=math.nan,
        expected_bed_ha=0.0,
        removed_ha=0.0,
        hyacinth_corrected_ha=150.0,
        dense_corrected_ha=100.0,
        interface_corrected_ha=50.0,
        pct_corrected=11.9,
    )
    monkeypatch.setattr(series, "correct_bed", lambda *args: bed)
    record = series.process_scene(target)
    assert loads == [(target.day, "t", "c", (2, 2))]
    assert seen == [mirror]
    assert record["row"]["hyacinth_under_haze_ha"] == 12.345


def test_series_fields_put_haze_ha_after_raw_total() -> None:
    fields = list(series.SERIES_FIELDS)
    assert fields.index("hyacinth_under_haze_ha") == (
        fields.index("hyacinth_raw_ha") + 1
    )
    assert series._cell("hyacinth_under_haze_ha", 12.345) == "12.35"


def _same_date_fake(target: SeriesTarget) -> dict:
    """Every target lands on 2024-01-01, as the 2026-12-06 pair did."""
    record = _fake_record(target)
    record["date"] = record["row"]["date"] = "2024-01-01"
    return record


def test_build_refuses_two_scenes_on_one_date(tmp_path: Path) -> None:
    with pytest.raises(series.DuplicateSceneDate) as info:
        build_run(
            run_id="run_dup",
            targets=_targets(2),
            process_fn=_same_date_fake,
            output_dir=tmp_path,
        )
    message = str(info.value)
    assert "2 scenes on 2024-01-01" in message
    assert "S2A_14QMH_20240101_0_L2A" in message
    assert "S2A_14QMH_20240102_0_L2A" in message
    run_dir = tmp_path / "run_dup"
    assert not (run_dir / "series.csv").exists()
    assert _read_manifest(run_dir)["status"] == "running"


def test_build_refuses_two_targets_on_one_date_before_writing(tmp_path: Path) -> None:
    day = date(2026, 12, 6)
    targets = [
        SeriesTarget(day, "S2C_14QMH_20261206_0_L2A"),
        SeriesTarget(day, "S2C_14QMH_20261206_1_L2A"),
    ]

    def must_not_run(target: SeriesTarget) -> dict:
        raise AssertionError(target)

    with pytest.raises(series.DuplicateSceneDate, match="2 scenes on 2026-12-06"):
        build_run(
            run_id="run_dup_targets",
            targets=targets,
            process_fn=must_not_run,
            output_dir=tmp_path,
            levels_end=lambda: day,
        )
    assert not (tmp_path / "run_dup_targets").exists()


def test_resume_refuses_a_run_whose_targets_share_a_date(tmp_path: Path) -> None:
    # A run started before the target check, as 20261207T060011.
    day = date(2026, 12, 6)
    targets = [
        SeriesTarget(day, "S2C_14QMH_20261206_0_L2A"),
        SeriesTarget(day, "S2C_14QMH_20261206_1_L2A"),
    ]
    run_dir = tmp_path / "run_dup_resume"
    (run_dir / "scenes").mkdir(parents=True)
    series._write_manifest(
        run_dir / "manifest.json",
        series._running_manifest(
            "run_dup_resume",
            "reference",
            targets,
            ["smolf", "series", "build"],
            "2026-12-07T06:00:11Z",
            series.current_fingerprint(),
        ),
    )

    def must_not_run(target: SeriesTarget) -> dict:
        raise AssertionError(target)

    with pytest.raises(series.DuplicateSceneDate, match="2 scenes on 2026-12-06"):
        build_run(
            run_id="run_dup_resume",
            resume=True,
            process_fn=must_not_run,
            output_dir=tmp_path,
        )
    assert list((run_dir / "scenes").iterdir()) == []


def test_one_scene_per_date_ignores_error_records() -> None:
    ok = _fake_record(_targets(1)[0])
    error = dict(ok, status="error", item_id_requested="other", row=None)
    series.check_one_scene_per_date([ok, error])
    skipped = dict(error, status="skipped")
    with pytest.raises(series.DuplicateSceneDate):
        series.check_one_scene_per_date([ok, skipped])


def test_cli_build_with_two_scenes_on_one_date_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    targets = _targets(2)
    monkeypatch.setattr(paths, "series_dir", lambda: tmp_path)
    monkeypatch.setattr(series, "list_reference_targets", lambda: targets)
    monkeypatch.setattr(series, "last_day_with_level", lambda: targets[-1].day)
    monkeypatch.setattr(series, "process_scene", _same_date_fake)
    result = CliRunner().invoke(app, ["series", "build"])
    assert result.exit_code == 1
    assert "error: 2 scenes on 2024-01-01" in result.stderr
