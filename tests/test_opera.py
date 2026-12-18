"""Tests for the OPERA RTC-S1 source (HTTP mocked; no network in CI)."""

import csv
import os
import re
import subprocess
import sys
from datetime import UTC, date, datetime

import numpy as np
import pytest
import responses

from smol_frontier import paths
from smol_frontier.sources import opera
from smol_frontier.sources.opera import (
    CMR_URL,
    NO_PRODUCT,
    WINDOW_SHAPE,
    IncompletePass,
    PassBands,
    S1Pass,
)


def _ur(burst, acquired, produced="20250924T224504", platform="S1A", track=78):
    return f"OPERA_L2_RTC-S1_T{track:03d}-{burst}_{acquired}Z_{produced}Z_{platform}_30_v1.0"


def _item(
    burst,
    acquired,
    produced="20250924T224504",
    platform="S1A",
    track=78,
    pols=("VV", "VH"),
):
    ur = _ur(burst, acquired, produced, platform, track)
    urls = [{"URL": f"https://asf.example/{ur}_{p}.tif"} for p in pols]
    urls.append({"URL": f"s3://asf/{ur}_VV.tif"})
    return {"umm": {"GranuleUR": ur, "RelatedUrls": urls}}


@pytest.fixture
def s1_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "s1_cache_dir", lambda: tmp_path / "s1")
    return tmp_path / "s1"


def test_group_passes_joins_bursts_of_one_acquisition():
    items = [
        _item("165504-IW3", "20170104T004835"),
        _item("165505-IW3", "20170104T004837"),
        _item("165504-IW3", "20170116T004835"),
    ]
    passes = opera.group_passes(items)
    assert [p.item_id for p in passes] == [
        "S1A_T078_20170104T004835",
        "S1A_T078_20170116T004835",
    ]
    first = passes[0]
    assert first.orbit == "ASC"
    assert first.date == date(2017, 1, 4)
    assert first.datetime_utc == datetime(2017, 1, 4, 0, 48, 35, tzinfo=UTC)
    assert first.granules == (
        _ur("165504-IW3", "20170104T004835"),
        _ur("165505-IW3", "20170104T004837"),
    )


def test_group_passes_keeps_latest_production_of_a_burst():
    old = _item("165504-IW3", "20170104T004835", produced="20240101T000000")
    new = _item("165504-IW3", "20170104T004835", produced="20250924T224504")
    (only,) = opera.group_passes([new, old])
    assert only.granules == (_ur("165504-IW3", "20170104T004835", "20250924T224504"),)


def test_group_passes_drops_vv_only_and_other_tracks():
    items = [
        _item("088000-IW1", "20170101T123347", track=41, pols=("VV",)),
        _item("010000-IW1", "20170101T123347", track=5),
    ]
    assert opera.group_passes(items) == []


def test_group_passes_splits_platforms_and_distant_times():
    items = [
        _item("088000-IW1", "20210510T123332", track=41, platform="S1A"),
        _item("088000-IW1", "20210510T123340", track=41, platform="S1B"),
        _item("088001-IW1", "20210510T124400", track=41, platform="S1A"),
    ]
    ids = [p.item_id for p in opera.group_passes(items)]
    assert ids == [
        "S1A_T041_20210510T123332",
        "S1B_T041_20210510T123340",
        "S1A_T041_20210510T124400",
    ]
    assert opera.S1Pass.from_item_id(ids[0]).orbit == "DESC"


def test_from_item_id_rejects_foreign_ids():
    with pytest.raises(ValueError):
        S1Pass.from_item_id("S1A_IW_GRDH_1SDV_20170101")
    with pytest.raises(ValueError):
        S1Pass.from_item_id("S1A_T005_20170101T123347")


@responses.activate
def test_search_passes_pages_with_search_after(monkeypatch):
    monkeypatch.setattr(opera, "CMR_PAGE_SIZE", 2)
    responses.get(
        CMR_URL,
        json={
            "items": [
                _item("165504-IW3", "20170104T004835"),
                _item("165505-IW3", "20170104T004837"),
            ]
        },
        headers={"CMR-Search-After": "token-1"},
    )
    responses.get(CMR_URL, json={"items": [_item("165504-IW3", "20170116T004835")]})
    passes = opera.search_passes(date(2017, 1, 1), date(2017, 1, 31))
    assert len(passes) == 2
    assert responses.calls[1].request.headers["CMR-Search-After"] == "token-1"
    query = responses.calls[0].request.url
    assert "bounding_box=-99.40%2C20.08%2C-99.30%2C20.18" in query
    assert "2017-01-31T23%3A59%3A59Z" in query


def _pass(*bursts):
    return S1Pass.from_item_id(
        "S1A_T078_20170104T004835",
        granules=tuple(_ur(b, "20170104T004835") for b in bursts),
    )


@responses.activate
def test_read_pass_mosaics_first_burst_wins(s1_cache):
    responses.get(
        CMR_URL,
        json={
            "items": [
                _item("165505-IW3", "20170104T004837"),
                _item("165504-IW3", "20170104T004835"),
            ]
        },
    )
    left = np.full(WINDOW_SHAPE, np.nan, dtype="float32")
    left[:, :200] = 1.0
    right = np.full(WINDOW_SHAPE, np.nan, dtype="float32")
    right[:, 100:] = 2.0

    def reader(url):
        return (left if "165504" in url else right).copy()

    bands = opera.read_pass(_pass("165504-IW3", "165505-IW3"), reader=reader)
    assert bands.granules[0].startswith("OPERA_L2_RTC-S1_T078-165504")
    assert np.all(bands.vv30[:, :200] == 1.0)
    assert np.all(bands.vh30[:, 200:] == 2.0)


@responses.activate
def test_read_pass_refuses_missing_burst(s1_cache):
    responses.get(CMR_URL, json={"items": [_item("165504-IW3", "20170104T004835")]})
    with pytest.raises(IncompletePass, match="165505-IW3"):
        opera.read_pass(
            _pass("165504-IW3", "165505-IW3"),
            reader=lambda url: np.ones(WINDOW_SHAPE, dtype="float32"),
        )


@responses.activate
def test_read_pass_without_product(s1_cache):
    responses.get(CMR_URL, json={"items": []})
    assert opera.read_pass(_pass()) is NO_PRODUCT


def _bands(value=1.0):
    vv = np.full(WINDOW_SHAPE, value, dtype="float32")
    return PassBands(
        vv30=vv, vh30=vv / 10, granules=("g1", "g2"), produced=("p1", "p2")
    )


def test_cache_round_trip_keeps_content_sha(s1_cache):
    bands = _bands()
    opera.save_pass("S1A_T041_20170101T123347", bands)
    loaded = opera.load_pass("S1A_T041_20170101T123347")
    assert opera.content_sha256(loaded) == opera.content_sha256(bands)
    assert loaded.granules == ("g1", "g2")
    opera.save_pass("S1A_T041_20170113T123347", NO_PRODUCT)
    assert opera.load_pass("S1A_T041_20170113T123347").no_product
    assert opera.content_sha256(NO_PRODUCT) == "no_product"
    assert not list(s1_cache.rglob("*.tmp.npz"))


def test_unreadable_cache_is_deleted(s1_cache):
    path = opera.cache_path("S1A_T041_20170101T123347")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a zip")
    assert opera.load_pass("S1A_T041_20170101T123347") is None
    assert not path.exists()


def test_foreign_npz_is_refused_and_kept(s1_cache):
    path = opera.cache_path("S1A_T041_20170101T123347")
    path.parent.mkdir(parents=True)
    vv = np.ones(WINDOW_SHAPE, dtype="float32")
    with open(path, "wb") as handle:
        np.savez_compressed(
            handle, vv30=vv, vh30=vv, granulos=np.array(["g"]), prod=np.array(["p"])
        )
    with pytest.raises(opera.ForeignCache, match="granulos"):
        opera.load_pass("S1A_T041_20170101T123347")
    assert path.exists()


def test_ensure_pass_rereads_a_cache_missing_catalogued_bursts(s1_cache, monkeypatch):
    s1_pass = _pass("165504-IW3", "165505-IW3")
    stale = PassBands(
        vv30=np.ones(WINDOW_SHAPE, "float32"),
        vh30=np.ones(WINDOW_SHAPE, "float32"),
        granules=(_ur("165504-IW3", "20170104T004835"),),
        produced=("20250924T224504",),
    )
    opera.save_pass(s1_pass.item_id, stale)
    full = PassBands(
        vv30=np.full(WINDOW_SHAPE, 2.0, "float32"),
        vh30=np.full(WINDOW_SHAPE, 2.0, "float32"),
        granules=s1_pass.granules,
        produced=("20250924T224504", "20250924T224504"),
    )
    monkeypatch.setattr(opera, "read_pass", lambda p, session=None: full)
    assert opera.ensure_pass(s1_pass).granules == s1_pass.granules
    assert opera.load_pass(s1_pass.item_id).granules == s1_pass.granules


def test_content_sha_depends_on_values_and_shape():
    assert opera.content_sha256(_bands(1.0)) != opera.content_sha256(_bands(2.0))
    small = PassBands(
        vv30=np.ones((2, 2), "float32"),
        vh30=np.ones((2, 2), "float32"),
        granules=(),
        produced=(),
    )
    flat = PassBands(
        vv30=np.ones((1, 4), "float32"),
        vh30=np.ones((1, 4), "float32"),
        granules=(),
        produced=(),
    )
    assert opera.content_sha256(small) != opera.content_sha256(flat)


def test_merge_catalog_keeps_rows_and_skips_a_re_keyed_pass():
    old = opera.group_passes([_item("165505-IW3", "20170104T004837")])
    later = opera.group_passes(
        [
            _item("165504-IW3", "20170104T004835"),
            _item("165505-IW3", "20170104T004837"),
            _item("165504-IW3", "20170116T004835"),
        ]
    )
    merged = opera.merge_catalog(old, later)
    assert [p.item_id for p in merged] == [
        "S1A_T078_20170104T004837",
        "S1A_T078_20170116T004835",
    ]
    assert merged[0].granules == later[0].granules
    assert opera.merge_catalog(merged, later) == merged


def test_catalog_round_trip(tmp_path):
    passes = opera.group_passes(
        [_item("165504-IW3", "20170104T004835"), _item("165505-IW3", "20170104T004837")]
    )
    path = opera.write_catalog(passes, tmp_path / "catalog.csv")
    assert opera.read_catalog(path) == passes
    with open(path, newline="") as handle:
        assert tuple(next(csv.reader(handle))) == opera.CATALOG_COLUMNS


# The author's frozen content sha256 of two reference passes (series
# v2026-12-17): one DESC, one two-burst ASC.
_LIVE_SHA = {
    "S1A_T078_20170104T004835": "d4bda73392083963fbe1a9e849ddcffb5df3574f94d7269e93b6b6c570def4fc",
    "S1B_T041_20210510T123332": "565dee1185c050ec9a19b49d91fffc2321dffd93897c614869054583b4deb707",
}


@pytest.mark.skipif(
    os.environ.get("SMOLF_LIVE") != "1", reason="live CMR/ASF read (SMOLF_LIVE=1)"
)
@pytest.mark.parametrize("item_id", sorted(_LIVE_SHA))
def test_live_read_matches_reference_sha(item_id, s1_cache):
    day = S1Pass.from_item_id(item_id).date
    passes = opera.search_passes(day, day)
    s1_pass = next(p for p in passes if p.item_id == item_id)
    assert opera.content_sha256(opera.read_pass(s1_pass)) == _LIVE_SHA[item_id]


def test_cli_catalog_and_fetch(tmp_path, monkeypatch, s1_cache):
    from typer.testing import CliRunner

    from smol_frontier.cli import app

    monkeypatch.setattr(paths, "s1_dir", lambda: tmp_path / "s1out")
    runner = CliRunner()
    missing = runner.invoke(app, ["s1", "fetch"])
    assert missing.exit_code == 1
    assert "run 'smolf s1 catalog'" in missing.output

    passes = opera.group_passes([_item("165504-IW3", "20170104T004835")])
    monkeypatch.setattr(opera, "search_passes", lambda start, end: passes)
    made = runner.invoke(
        app, ["s1", "catalog", "--start", "2017-01-01", "--end", "2017-01-31"]
    )
    assert made.exit_code == 0, made.output
    assert "1 new; 1 catalogued (DESC 0, ASC 1)" in made.output
    monkeypatch.setattr(opera, "search_passes", lambda start, end: [])
    narrower = runner.invoke(
        app, ["s1", "catalog", "--start", "2017-02-01", "--end", "2017-02-02"]
    )
    assert "0 new; 1 catalogued" in narrower.output
    monkeypatch.setattr(opera, "search_passes", lambda start, end: passes)

    monkeypatch.setattr(
        opera, "read_pass", lambda s1_pass, session=None: _full(s1_pass)
    )
    fetched = runner.invoke(app, ["s1", "fetch"])
    assert fetched.exit_code == 0, fetched.output
    assert opera.load_pass(passes[0].item_id) is not None
    again = runner.invoke(app, ["s1", "fetch"])
    assert "1 cached, 0 to read" in again.output


def _full(s1_pass, value=2.0):
    vv = np.full(WINDOW_SHAPE, value, "float32")
    return PassBands(
        vv30=vv,
        vh30=vv / 10,
        granules=s1_pass.granules,
        produced=tuple("20250924T224504" for _ in s1_pass.granules),
    )


def test_is_cached_needs_every_catalogued_burst(s1_cache):
    s1_pass = _pass("165504-IW3", "165505-IW3")
    assert not opera.is_cached(s1_pass)
    opera.save_pass(s1_pass.item_id, _full(_pass("165504-IW3")))
    assert not opera.is_cached(s1_pass)
    opera.save_pass(s1_pass.item_id, _full(s1_pass))
    assert opera.is_cached(s1_pass)
    opera.cache_path(s1_pass.item_id).write_bytes(b"not a zip")
    assert not opera.is_cached(s1_pass)
    opera.save_pass(s1_pass.item_id, NO_PRODUCT)
    assert not opera.is_cached(s1_pass)
    assert opera.is_cached(_pass())


def test_cli_fetch_rereads_a_stale_cache_and_reports_a_foreign_one(
    tmp_path, monkeypatch, s1_cache
):
    from typer.testing import CliRunner

    from smol_frontier.cli import app

    monkeypatch.setattr(paths, "s1_dir", lambda: tmp_path / "s1out")
    stale = _pass("165504-IW3", "165505-IW3")
    foreign = S1Pass.from_item_id(
        "S1A_T078_20170116T004835",
        granules=(_ur("165504-IW3", "20170116T004835"),),
    )
    opera.write_catalog([stale, foreign], tmp_path / "s1out" / "catalog.csv")
    opera.save_pass(stale.item_id, _full(_pass("165504-IW3")))
    path = opera.cache_path(foreign.item_id)
    vv = np.ones(WINDOW_SHAPE, dtype="float32")
    with open(path, "wb") as handle:
        np.savez_compressed(handle, vv30=vv, vh30=vv, granulos=np.array(["g"]))
    monkeypatch.setattr(
        opera, "read_pass", lambda s1_pass, session=None: _full(s1_pass)
    )
    result = CliRunner().invoke(app, ["s1", "fetch"])
    assert result.exit_code == 1
    assert "0 cached, 2 to read" in result.output
    assert f"{foreign.item_id} FAILED" in result.output
    assert opera.load_pass(stale.item_id).granules == stale.granules
    assert path.exists()


def test_cookie_jar_is_owner_only(s1_cache):
    opera._gdal_env()
    assert (s1_cache / ".cookies").stat().st_mode & 0o077 == 0


def test_s1_is_registered_when_run_as_module():
    """``python -m smol_frontier.cli`` registers the s1 commands before ``app()``."""
    result = subprocess.run(
        [sys.executable, "-m", "smol_frontier.cli", "s1", "fetch", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "--workers" in re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)


def test_cli_fetch_interrupt_drops_queued_passes(tmp_path, monkeypatch, s1_cache):
    import threading

    from typer.testing import CliRunner

    from smol_frontier.cli import app

    monkeypatch.setattr(paths, "s1_dir", lambda: tmp_path / "s1out")
    passes = opera.group_passes(
        [
            _item("165504-IW3", "20170104T004835"),
            _item("165504-IW3", "20170116T004835"),
            _item("165504-IW3", "20170128T004835"),
        ]
    )
    opera.write_catalog(passes, tmp_path / "s1out" / "catalog.csv")
    release = threading.Event()
    calls = []

    def read_pass(s1_pass, session=None):
        calls.append(s1_pass.item_id)
        if len(calls) == 1:
            raise KeyboardInterrupt
        release.wait(5)
        return _bands()

    monkeypatch.setattr(opera, "read_pass", read_pass)
    timer = threading.Timer(0.5, release.set)
    timer.start()
    result = CliRunner().invoke(app, ["s1", "fetch", "--workers", "1"])
    timer.cancel()
    assert result.exit_code != 0
    assert len(calls) < len(passes)


def test_merge_catalog_adds_late_bursts_and_keeps_reprocessed_granules():
    first = opera.group_passes(
        [_item("165504-IW3", "20170104T004835", produced="20240101T000000")]
    )
    later = opera.group_passes(
        [
            _item("165504-IW3", "20170104T004835", produced="20250924T224504"),
            _item("165505-IW3", "20170104T004837"),
        ]
    )
    (merged,) = opera.merge_catalog(first, later)
    assert merged.item_id == first[0].item_id
    assert merged.granules == (
        _ur("165504-IW3", "20170104T004835", "20240101T000000"),
        _ur("165505-IW3", "20170104T004837"),
    )
