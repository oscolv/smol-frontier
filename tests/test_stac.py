"""Tests for STAC scene search (HTTP mocked; no network in CI)."""

import json
import logging
import os
from datetime import date

import pystac
import pytest
import responses
from requests.exceptions import ConnectTimeout
from shapely.geometry import box, mapping

from smol_frontier import series
from smol_frontier.sources import stac as stac_mod
from smol_frontier.sources.stac import (
    REQUIRED_BANDS,
    AllBackendsFailed,
    deduplicate,
    get_scene,
    item_to_scene,
    search_scenes,
)

PC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"
ES_URL = "https://earth-search.aws.element84.com/v1"

_MISSING = object()

_PC_ASSETS = {
    name: f"https://pc.example/{name}.tif"
    for name in ("B02", "B03", "B04", "B05", "B08", "B8A", "B11", "SCL")
} | {"visual": "https://pc.example/visual.tif"}

_ES_ASSETS = {
    name: f"https://es.example/{name}.tif"
    for name in ("blue", "green", "red", "rededge1", "nir", "nir08", "swir16", "scl")
} | {"thumbnail": "https://es.example/thumbnail.jpg"}


def _item_dict(
    item_id,
    assets,
    *,
    dt="2026-10-12T17:05:00Z",
    tile="14QMG",
    baseline="05.11",
    cloud=5.0,
    boa=_MISSING,
):
    properties = {
        "datetime": dt,
        "eo:cloud_cover": cloud,
        "s2:mgrs_tile": tile,
        "s2:processing_baseline": baseline,
    }
    if boa is not _MISSING:
        properties["earthsearch:boa_offset_applied"] = boa
    return {
        "id": item_id,
        "type": "Feature",
        "stac_version": "1.0.0",
        "collection": "sentinel-2-l2a",
        "geometry": {"type": "Point", "coordinates": [-99.37, 20.12]},
        "bbox": [-99.37, 20.12, -99.37, 20.12],
        "properties": properties,
        "links": [],
        "assets": {name: {"href": href} for name, href in assets.items()},
        "stac_extensions": [],
    }


def _landing(url):
    return {
        "id": "test",
        "type": "Catalog",
        "stac_version": "1.0.0",
        "description": "test",
        "conformsTo": [
            "https://api.stacspec.org/v1.0.0/core",
            "https://api.stacspec.org/v1.0.0/item-search",
            "https://api.stacspec.org/v1.0.0/item-search#query",
        ],
        "links": [
            {"rel": "self", "href": url, "type": "application/json"},
            {
                "rel": "search",
                "href": f"{url}/search",
                "type": "application/geo+json",
                "method": "POST",
            },
        ],
    }


def _results(items):
    return {"type": "FeatureCollection", "features": items, "links": []}


def _mock_backend(url, items):
    responses.add(responses.GET, url, json=_landing(url))
    responses.add(responses.POST, f"{url}/search", json=_results(items))


def test_band_normalization_planetary_computer() -> None:
    item = pystac.Item.from_dict(_item_dict("pc-item", _PC_ASSETS))
    scene = item_to_scene(item, source="planetary-computer")
    assert scene is not None
    assert set(scene.assets) == set(REQUIRED_BANDS)
    assert scene.assets["B02"] == "https://pc.example/B02.tif"
    assert scene.assets["B05"] == "https://pc.example/B05.tif"
    assert scene.assets["SCL"] == "https://pc.example/SCL.tif"


def test_band_normalization_earth_search() -> None:
    item = pystac.Item.from_dict(_item_dict("es-item", _ES_ASSETS, boa=True))
    scene = item_to_scene(item, source="earth-search")
    assert scene is not None
    assert set(scene.assets) == set(REQUIRED_BANDS)
    assert scene.assets["B02"] == "https://es.example/blue.tif"
    assert scene.assets["B05"] == "https://es.example/rededge1.tif"
    assert scene.assets["B8A"] == "https://es.example/nir08.tif"
    assert scene.assets["B11"] == "https://es.example/swir16.tif"


def test_boa_offset_flag() -> None:
    pc_scene = item_to_scene(
        pystac.Item.from_dict(_item_dict("pc-item", _PC_ASSETS)),
        source="planetary-computer",
    )
    assert pc_scene is not None
    assert pc_scene.boa_offset_applied is False
    es_scene = item_to_scene(
        pystac.Item.from_dict(_item_dict("es-item", _ES_ASSETS, boa=True)),
        source="earth-search",
    )
    assert es_scene is not None
    assert es_scene.boa_offset_applied is True


def test_dedup_keeps_highest_baseline() -> None:
    old = pystac.Item.from_dict(_item_dict("old", _PC_ASSETS, baseline="04.00"))
    new = pystac.Item.from_dict(_item_dict("new", _PC_ASSETS, baseline="05.11"))
    other_tile = pystac.Item.from_dict(
        _item_dict("other", _PC_ASSETS, tile="14QMH", baseline="04.00")
    )
    result = deduplicate([old, new, other_tile])
    assert [item.id for item in result] == ["new", "other"]


def test_dedup_missing_baseline_loses() -> None:
    missing = pystac.Item.from_dict(_item_dict("missing", _PC_ASSETS, baseline=None))
    assert deduplicate([missing]) == [missing]
    known = pystac.Item.from_dict(_item_dict("known", _PC_ASSETS, baseline="04.00"))
    assert [item.id for item in deduplicate([missing, known])] == ["known"]


@responses.activate
def test_search_sends_filters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("smol_frontier.sources.stac._sign_item", lambda item: item)
    _mock_backend(PC_URL, [_item_dict("pc-item", _PC_ASSETS)])
    bbox = (-99.4, 20.0, -99.3, 20.2)
    scenes = search_scenes(date(2026, 10, 12), date(2026, 10, 12), 20.0, bbox=bbox)
    assert [call.request.method for call in responses.calls].count("POST") == 1
    post = next(call for call in responses.calls if call.request.method == "POST")
    assert post.request.url == f"{PC_URL}/search"
    body = json.loads(post.request.body)
    assert body["collections"] == ["sentinel-2-l2a"]
    assert body["bbox"] == list(bbox)
    assert body["datetime"] == "2026-10-12T00:00:00Z/2026-10-12T23:59:59Z"
    assert body["query"] == {"eo:cloud_cover": {"lt": 20.0}}
    assert len(scenes) == 1
    (scene,) = scenes
    assert scene.id == "pc-item"
    assert scene.source == "planetary-computer"
    assert scene.processing_baseline == "05.11"
    assert scene.boa_offset_applied is False
    assert set(scene.assets) == set(REQUIRED_BANDS)


@responses.activate
def test_fallback_on_timeout(caplog: pytest.LogCaptureFixture) -> None:
    responses.add(responses.GET, PC_URL, json=_landing(PC_URL))
    responses.add(responses.POST, f"{PC_URL}/search", body=ConnectTimeout())
    _mock_backend(ES_URL, [_item_dict("es-item", _ES_ASSETS, boa=True)])
    with caplog.at_level(logging.INFO, logger="smol_frontier.sources.stac"):
        scenes = search_scenes(date(2026, 10, 12), date(2026, 10, 12), 20.0)
    assert len(scenes) == 1
    assert scenes[0].source == "earth-search"
    assert scenes[0].boa_offset_applied is True
    assert "served by earth-search" in caplog.text


@responses.activate
def test_fallback_on_http_error(caplog: pytest.LogCaptureFixture) -> None:
    responses.add(responses.GET, PC_URL, json=_landing(PC_URL))
    responses.add(responses.POST, f"{PC_URL}/search", status=500)
    _mock_backend(ES_URL, [_item_dict("es-item", _ES_ASSETS, boa=True)])
    with caplog.at_level(logging.INFO, logger="smol_frontier.sources.stac"):
        scenes = search_scenes(date(2026, 10, 12), date(2026, 10, 12), 20.0)
    assert len(scenes) == 1
    assert scenes[0].source == "earth-search"
    assert "served by earth-search" in caplog.text


@responses.activate
def test_all_backends_fail() -> None:
    for url in (PC_URL, ES_URL):
        responses.add(responses.GET, url, json=_landing(url))
        responses.add(responses.POST, f"{url}/search", status=500)
    with pytest.raises(AllBackendsFailed, match="all STAC backends failed") as info:
        search_scenes(date(2026, 10, 12), date(2026, 10, 12), 20.0)
    assert isinstance(info.value, RuntimeError)


@responses.activate
def test_failed_backend_log_names_the_next_backend_or_none(
    caplog: pytest.LogCaptureFixture,
) -> None:
    for url in (PC_URL, ES_URL):
        responses.add(responses.GET, url, json=_landing(url))
        responses.add(responses.POST, f"{url}/search", status=500)
    with (
        caplog.at_level(logging.WARNING, logger="smol_frontier.sources.stac"),
        pytest.raises(AllBackendsFailed),
    ):
        search_scenes(date(2026, 10, 12), date(2026, 10, 12), 20.0)
    failures = [r.getMessage() for r in caplog.records if "failed" in r.getMessage()]
    assert len(failures) == 2
    assert failures[0].endswith("; trying earth-search")
    assert failures[1].endswith("; no other backend")
    assert not any("trying next" in message for message in failures)


def _stub_client(monkeypatch: pytest.MonkeyPatch, item) -> None:
    """Stub Client.open so get_scene never touches the network."""

    class _Collection:
        def get_item(self, item_id):
            assert item_id == "es-item"
            return item

    class _Client:
        @classmethod
        def open(cls, url, timeout=None):
            return cls()

        def get_collection(self, name):
            assert name == "sentinel-2-l2a"
            return _Collection()

    monkeypatch.setattr(stac_mod, "Client", _Client)


def test_get_scene_by_id(monkeypatch: pytest.MonkeyPatch) -> None:
    item = pystac.Item.from_dict(_item_dict("es-item", _ES_ASSETS, boa=True))
    _stub_client(monkeypatch, item)
    scene = get_scene("earth-search", "es-item")
    assert scene.id == "es-item"
    assert scene.source == "earth-search"
    assert scene.boa_offset_applied is True
    assert set(scene.assets) == set(REQUIRED_BANDS)


def test_get_scene_signs_planetary_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    item = pystac.Item.from_dict(_item_dict("es-item", _PC_ASSETS))
    _stub_client(monkeypatch, item)
    signed = []
    monkeypatch.setattr(stac_mod, "_sign_item", lambda it: signed.append(it) or it)
    scene = get_scene("planetary-computer", "es-item")
    assert scene.source == "planetary-computer"
    assert len(signed) == 1


def test_get_scene_missing_item(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_client(monkeypatch, None)
    with pytest.raises(RuntimeError, match="not found"):
        get_scene("earth-search", "es-item")


def test_get_scene_missing_bands(monkeypatch: pytest.MonkeyPatch) -> None:
    assets = dict(_ES_ASSETS)
    del assets["scl"]
    _stub_client(monkeypatch, pystac.Item.from_dict(_item_dict("es-item", assets)))
    with pytest.raises(RuntimeError, match="missing required bands"):
        get_scene("earth-search", "es-item")


def test_get_scene_unknown_backend() -> None:
    with pytest.raises(ValueError, match="unknown STAC backend"):
        get_scene("nasa", "es-item")


@pytest.mark.skipif(
    os.environ.get("SMOLF_LIVE") != "1",
    reason="opt-in live STAC test (SMOLF_LIVE=1)",
)
def test_live_search_2026_10_12() -> None:
    scenes = search_scenes(date(2026, 10, 12), date(2026, 10, 12), 100.0)
    print(f"\nSMOLF_LIVE: {len(scenes)} scene(s) for 2026-10-12")
    for scene in scenes:
        print(
            f"  {scene.id} | {scene.source} | baseline={scene.processing_baseline}"
            f" | boa={scene.boa_offset_applied}"
        )
    for scene in scenes:
        assert set(scene.assets) == set(REQUIRED_BANDS)
        assert all(href.startswith("https://") for href in scene.assets.values())


# --- deduplication on real catalog shapes -----------------------------------


def _es_item_dict(sequence, generated, *, dt, baseline="05.13", day="20261206"):
    """An Earth Search v1 item as served (properties copied from the live
    S2C_14QMH_20261206_0_L2A, 2026-12-07): no s2:mgrs_tile, only mgrs:*,
    and s2:sequence as a string."""
    item = _item_dict(
        f"S2C_14QMH_{day}_{sequence}_L2A", _ES_ASSETS, dt=dt, baseline=baseline
    )
    props = item["properties"]
    del props["s2:mgrs_tile"]
    props.update(
        {
            "mgrs:utm_zone": 14,
            "mgrs:latitude_band": "Q",
            "mgrs:grid_square": "MH",
            "grid:code": "MGRS-14QMH",
            "s2:product_uri": (
                f"S2C_MSIL2A_{day}T170711_N{baseline.replace('.', '')}_R069"
                f"_T14QMH_{day}T{generated}.SAFE"
            ),
            "s2:sequence": str(sequence),
            "earthsearch:boa_offset_applied": True,
        }
    )
    return item


def _es_pair():
    """The 2026-12-06 pair: two datastrips of one datatake, same baseline,
    _1 generated 34 min after _0 (and with the earlier sensing datetime);
    both cover the whole reservoir."""
    first = _es_item_dict(0, "195119", dt="2026-12-06T17:18:18.033Z")
    second = _es_item_dict(1, "202532", dt="2026-12-06T17:18:11.316Z")
    return first, second


@pytest.mark.parametrize("reverse", [False, True], ids=["0-then-1", "1-then-0"])
def test_dedup_earth_search_pair_keeps_the_latest_product(
    reverse: bool,
) -> None:
    items = [pystac.Item.from_dict(d) for d in _es_pair()]
    if reverse:
        items.reverse()
    assert [item.id for item in deduplicate(items)] == ["S2C_14QMH_20261206_1_L2A"]


def test_dedup_earth_search_keeps_other_tiles_on_the_same_date() -> None:
    first, _ = _es_pair()
    other = _es_item_dict(0, "195119", dt="2026-12-06T17:18:20Z")
    other["id"] = "S2C_14QMG_20261206_0_L2A"
    other["properties"]["mgrs:grid_square"] = "MG"
    items = [pystac.Item.from_dict(d) for d in (first, other)]
    assert sorted(item.id for item in deduplicate(items)) == [
        "S2C_14QMG_20261206_0_L2A",
        "S2C_14QMH_20261206_0_L2A",
    ]


def test_dedup_planetary_computer_pair_still_collapses() -> None:
    def pc(item_id, generated):
        item = _item_dict(item_id, _PC_ASSETS, tile="14QMH", baseline="05.13")
        item["properties"]["s2:product_uri"] = (
            f"S2C_MSIL2A_20261012T170711_N0513_R069_T14QMH_20261012T{generated}.SAFE"
        )
        return pystac.Item.from_dict(item)

    early, late = pc("pc-early", "195119"), pc("pc-late", "202532")
    for items in ([early, late], [late, early]):
        assert [item.id for item in deduplicate(items)] == ["pc-late"]


def test_dedup_higher_baseline_beats_a_later_generation() -> None:
    old = _es_item_dict(1, "235959", dt="2026-12-06T17:18:11Z", baseline="05.11")
    new = _es_item_dict(0, "000001", dt="2026-12-06T17:18:18Z", baseline="05.13")
    items = [pystac.Item.from_dict(d) for d in (old, new)]
    for order in (items, items[::-1]):
        assert [item.id for item in deduplicate(order)] == ["S2C_14QMH_20261206_0_L2A"]


def test_dedup_generation_time_beats_sequence() -> None:
    later = _es_item_dict(0, "202532", dt="2026-12-06T17:18:18Z")
    earlier = _es_item_dict(1, "195119", dt="2026-12-06T17:18:11Z")
    items = [pystac.Item.from_dict(d) for d in (later, earlier)]
    for order in (items, items[::-1]):
        assert [item.id for item in deduplicate(order)] == ["S2C_14QMH_20261206_0_L2A"]


def test_dedup_sequence_breaks_a_generation_tie() -> None:
    a = _es_item_dict(0, "195119", dt="2026-12-06T17:18:18Z")
    b = _es_item_dict(1, "195119", dt="2026-12-06T17:18:11Z")
    items = [pystac.Item.from_dict(d) for d in (a, b)]
    for order in (items, items[::-1]):
        assert [item.id for item in deduplicate(order)] == ["S2C_14QMH_20261206_1_L2A"]


@pytest.mark.parametrize(
    ("drop", "item_id", "expected"),
    [
        ((), "x", "14QMH"),  # mgrs:* parts
        (("mgrs:utm_zone",), "x", "14QMH"),  # product URI token
        (("mgrs:utm_zone", "s2:product_uri"), "S2C_14QMG_20261206_0_L2A", "14QMG"),
    ],
    ids=["mgrs-parts", "product-uri", "item-id"],
)
def test_mgrs_tile_sources(drop: tuple, item_id: str, expected: str) -> None:
    item = _es_item_dict(0, "195119", dt="2026-12-06T17:18:18Z")
    item["id"] = item_id
    for key in drop:
        del item["properties"][key]
    assert stac_mod.mgrs_tile(pystac.Item.from_dict(item)) == expected


def test_mgrs_tile_from_planetary_computer_property() -> None:
    item = pystac.Item.from_dict(_item_dict("pc", _PC_ASSETS, tile="14QMH"))
    assert stac_mod.mgrs_tile(item) == "14QMH"


def test_dedup_refuses_an_item_without_a_tile() -> None:
    item = _es_item_dict(0, "195119", dt="2026-12-06T17:18:18Z")
    item["id"] = "no-tile-here"
    for key in ("mgrs:utm_zone", "s2:product_uri"):
        del item["properties"][key]
    with pytest.raises(ValueError, match="cannot resolve the MGRS tile"):
        deduplicate([pystac.Item.from_dict(item)])


@responses.activate
def test_search_dedups_only_items_with_every_band() -> None:
    first, second = _es_pair()
    del second["assets"]["scl"]
    _mock_backend(ES_URL, [first, second])
    scenes = search_scenes(
        date(2026, 12, 6),
        date(2026, 12, 6),
        100.0,
        backends=(stac_mod.EARTH_SEARCH,),
    )
    assert [scene.id for scene in scenes] == ["S2C_14QMH_20261206_0_L2A"]


@responses.activate
def test_extend_targets_list_one_scene_for_the_shared_date() -> None:
    _mock_backend(ES_URL, list(_es_pair()))
    targets = series.list_extend_targets(set(), date(2026, 12, 7))
    assert targets == [
        series.SeriesTarget(date(2026, 12, 6), "S2C_14QMH_20261206_1_L2A")
    ]


def test_dedup_reservoir_coverage_beats_a_later_generation() -> None:
    reservoir = box(0.0, 0.0, 1.0, 1.0)
    whole = _es_item_dict(0, "195119", dt="2026-12-06T17:18:18Z")
    half = _es_item_dict(1, "202532", dt="2026-12-06T17:18:11Z")
    whole["geometry"] = mapping(box(-1.0, -1.0, 2.0, 2.0))
    half["geometry"] = mapping(box(-1.0, -1.0, 2.0, 0.5))
    items = [pystac.Item.from_dict(d) for d in (whole, half)]
    for order in (items, items[::-1]):
        assert [item.id for item in deduplicate(order, reservoir)] == [
            "S2C_14QMH_20261206_0_L2A"
        ]
