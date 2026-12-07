"""Scene search over STAC.

One interface, two interchangeable backends (Microsoft Planetary Computer and
Element84 Earth Search). On timeout or HTTP error the search automatically
falls back to the other backend — the free Planetary Computer tier is often
degraded — and logs which backend served the result.
"""

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime

import planetary_computer as pc
import pystac
from pystac_client import Client
from pystac_client.exceptions import APIError
from requests.exceptions import RequestException
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from smol_frontier.aoi import wgs84_bbox, wgs84_geometry

logger = logging.getLogger(__name__)

__all__ = [
    "BAND_ALIASES",
    "EARTH_SEARCH",
    "PLANETARY_COMPUTER",
    "REQUIRED_BANDS",
    "AllBackendsFailed",
    "SceneMeta",
    "UnresolvableTile",
    "deduplicate",
    "get_scene",
    "item_to_scene",
    "mgrs_tile",
    "search_scenes",
]

PLANETARY_COMPUTER = "planetary-computer"
EARTH_SEARCH = "earth-search"

_BACKENDS = {
    PLANETARY_COMPUTER: {
        "url": "https://planetarycomputer.microsoft.com/api/stac/v1",
        "collection": "sentinel-2-l2a",
        "signed": True,
    },
    EARTH_SEARCH: {
        "url": "https://earth-search.aws.element84.com/v1",
        "collection": "sentinel-2-l2a",
        "signed": False,
    },
}

# WHY: the two backends name the same Sentinel-2 bands differently
#   (PC uses "B02", Earth Search uses "blue"), so every lookup tries the
#   aliases in order and scenes always expose canonical band names.
BAND_ALIASES: dict[str, tuple[str, ...]] = {
    "B02": ("B02", "blue"),
    "B03": ("B03", "green"),
    "B04": ("B04", "red"),
    "B05": ("B05", "rededge1"),
    "B08": ("B08", "nir"),
    "B8A": ("B8A", "nir08"),
    "B11": ("B11", "swir16"),
    "SCL": ("SCL", "scl"),
}

REQUIRED_BANDS = tuple(BAND_ALIASES)

# WHY: bound the worst-case wait on a degraded backend so the search fails
#   over to the other backend instead of hanging.
_REQUEST_TIMEOUT_S = 60.0

# pystac-client surfaces timeouts and HTTP errors as APIError; the Planetary
# Computer signing calls use requests directly, hence RequestException.
_FALLBACK_ERRORS = (APIError, RequestException)


class AllBackendsFailed(RuntimeError):
    """Every requested STAC backend failed (timeout or HTTP error)."""


class UnresolvableTile(ValueError):
    """A STAC item names no MGRS tile, so it cannot be deduplicated."""


@dataclass(frozen=True)
class SceneMeta:
    """Lightweight scene metadata with canonical band asset hrefs."""

    id: str
    datetime: datetime
    source: str
    processing_baseline: str | None
    boa_offset_applied: bool
    assets: dict[str, str]
    # WHY: whole-tile eo:cloud_cover from the catalog — the series builder
    #   records it per scene (tile_cloud_pct). None when the catalog omits it
    #   or the scene was rebuilt from an old cache file without the tag.
    cloud_cover: float | None = None
    # WHY: the STAC collection the item came from, so the published
    #   true-colour guard can refuse anything but Sentinel-2 L2A. None when
    #   the scene was rebuilt from a cache file (the cache does not keep it).
    collection: str | None = None


def _baseline_key(value: str | None) -> tuple[int, tuple[int, ...]]:
    """Sort key for s2:processing_baseline ("05.11" > "04.00")."""
    try:
        return (1, tuple(int(part) for part in str(value).split(".")))
    except (TypeError, ValueError):
        return (0, ())


# An MGRS tile id ("14QMH") as it appears in product URIs ("_T14QMH_") and
# Earth Search item ids ("S2C_14QMH_20261206_1_L2A").
_TILE_TOKEN = re.compile(r"_T?(\d{2}[C-X][A-Z]{2})(?=_)")
# The product generation time closes the SAFE name:
# "..._N0513_R069_T14QMH_20261206T202532.SAFE".
_TIMESTAMP = re.compile(r"\d{8}T\d{6}")


def mgrs_tile(item: pystac.Item) -> str:
    """The item's MGRS tile ("14QMH") on either catalog; UnresolvableTile if none.

    WHY three sources: Planetary Computer carries s2:mgrs_tile, Earth Search
    v1 carries only the mgrs:* parts, and both name the tile in the product
    URI. Falling back to the item id instead would make every item its own
    key and silently turn deduplication off.
    """
    props = item.properties
    if props.get("s2:mgrs_tile"):
        return str(props["s2:mgrs_tile"])
    zone, band, square = (
        props.get(f"mgrs:{name}")
        for name in ("utm_zone", "latitude_band", "grid_square")
    )
    if zone is not None and band and square:
        try:
            return f"{int(zone):02d}{band}{square}"
        except (TypeError, ValueError):
            pass  # a malformed zone: try the product URI and the item id
    for text in (str(props.get("s2:product_uri") or ""), item.id):
        match = _TILE_TOKEN.search(text)
        if match:
            return match.group(1)
    msg = f"cannot resolve the MGRS tile of STAC item {item.id}"
    raise UnresolvableTile(msg)


def _coverage(item: pystac.Item, area: BaseGeometry) -> float:
    """Share of ``area`` inside the item's footprint, to 2 decimals.

    WHY rounded: catalog footprints are simplified outlines, so two items
    that both cover the reservoir can differ in the third decimal.
    """
    if not item.geometry or area.is_empty:
        return 0.0
    covered = shape(item.geometry).intersection(area).area / area.area
    return round(covered, 2)


def _pick_key(item: pystac.Item, area: BaseGeometry) -> tuple[object, ...]:
    """Total order of same-date, same-tile items; deduplicate keeps the max.

    Share of the reservoir inside the footprint first: Earth Search splits
    one datatake into datastrips (_0, _1) with different footprints, so the
    later product can cover less of the reservoir. Then processing baseline,
    product generation time (the last timestamp of s2:product_uri, present
    on both catalogs), s2:sequence and the item id, so the pick never
    depends on the catalog's result order.
    """
    props = item.properties
    stamps = _TIMESTAMP.findall(str(props.get("s2:product_uri") or ""))
    try:
        sequence = int(props["s2:sequence"])
    except (KeyError, TypeError, ValueError):
        sequence = -1
    return (
        _coverage(item, area),
        _baseline_key(props.get("s2:processing_baseline")),
        stamps[-1] if stamps else "",
        sequence,
        item.id,
    )


def deduplicate(
    items: list[pystac.Item], area: BaseGeometry | None = None
) -> list[pystac.Item]:
    """One item per date and MGRS tile, the max of _pick_key.

    ``area`` (WGS84) defaults to the reservoir polygon from aoi.py. Raises
    UnresolvableTile for an item whose tile cannot be resolved.
    """
    if area is None:
        area = wgs84_geometry()
    best: dict[tuple[str, str], pystac.Item] = {}
    for item in items:
        day = item.datetime.date().isoformat() if item.datetime else ""
        key = (day, mgrs_tile(item))
        current = best.get(key)
        if current is None or _pick_key(item, area) > _pick_key(current, area):
            best[key] = item
    return sorted(
        best.values(),
        key=lambda i: (i.datetime.isoformat() if i.datetime else "", i.id),
    )


def item_to_scene(item: pystac.Item, source: str) -> SceneMeta | None:
    """Convert an item to scene metadata, or None when bands are missing."""
    hrefs: dict[str, str] = {}
    for canonical, aliases in BAND_ALIASES.items():
        for alias in aliases:
            if alias in item.assets:
                hrefs[canonical] = item.assets[alias].href
                break
        else:
            logger.warning(
                "Skipping scene %s: missing asset for %s", item.id, canonical
            )
            return None
    if item.datetime is None:
        logger.warning("Skipping scene %s: missing datetime", item.id)
        return None
    cloud = item.properties.get("eo:cloud_cover")
    try:
        cloud_cover = None if cloud is None else float(cloud)
    except (TypeError, ValueError):
        cloud_cover = None
    return SceneMeta(
        id=item.id,
        datetime=item.datetime,
        source=source,
        processing_baseline=item.properties.get("s2:processing_baseline"),
        boa_offset_applied=bool(
            item.properties.get("earthsearch:boa_offset_applied", False)
        ),
        assets=hrefs,
        cloud_cover=cloud_cover,
        collection=item.collection_id,
    )


def _sign_item(item: pystac.Item) -> pystac.Item:
    """Sign Planetary Computer asset URLs (seam for tests to stub)."""
    return pc.sign(item)


def _search_backend(
    backend: str,
    start: date,
    end: date,
    bbox: tuple[float, float, float, float],
    max_cloud_cover: float,
) -> list[SceneMeta]:
    """Run the search against a single backend (may raise, caller falls back)."""
    config = _BACKENDS[backend]
    client = Client.open(str(config["url"]), timeout=_REQUEST_TIMEOUT_S)
    search = client.search(
        collections=[str(config["collection"])],
        bbox=list(bbox),
        datetime=f"{start.isoformat()}T00:00:00Z/{end.isoformat()}T23:59:59Z",
        query={"eo:cloud_cover": {"lt": max_cloud_cover}},
    )
    # WHY filter first: a newer product missing a band would win the dedup
    #   and then be dropped, losing the date's usable older product.
    usable = [
        item
        for item in search.items()
        if item_to_scene(item, source=backend) is not None
    ]
    scenes: list[SceneMeta] = []
    for item in deduplicate(usable):
        if config["signed"]:
            item = _sign_item(item)
        scene = item_to_scene(item, source=backend)
        if scene is not None:
            scenes.append(scene)
    return scenes


def get_scene(backend: str, item_id: str) -> SceneMeta:
    """Fetch one scene by exact backend + item id (no date search).

    Used by the identity gate, which re-ingests the reference series'
    Earth Search items one by one. Raises ValueError for an unknown
    backend, RuntimeError when the item is missing or lacks bands.
    """
    if backend not in _BACKENDS:
        msg = f"unknown STAC backend(s): {backend}"
        raise ValueError(msg)
    config = _BACKENDS[backend]
    client = Client.open(str(config["url"]), timeout=_REQUEST_TIMEOUT_S)
    item = client.get_collection(str(config["collection"])).get_item(item_id)
    if item is None:
        msg = f"item {item_id} not found on {backend}"
        raise RuntimeError(msg)
    if config["signed"]:
        item = _sign_item(item)
    scene = item_to_scene(item, source=backend)
    if scene is None:
        msg = f"item {item_id} on {backend} is missing required bands"
        raise RuntimeError(msg)
    logger.info("STAC item %s served by %s", item_id, backend)
    return scene


def search_scenes(
    start_date: date,
    end_date: date,
    max_cloud_cover: float,
    bbox: tuple[float, float, float, float] | None = None,
    backends: tuple[str, ...] = (PLANETARY_COMPUTER, EARTH_SEARCH),
) -> list[SceneMeta]:
    """Search scenes, falling back to the next backend on timeout/HTTP error.

    Dates are inclusive; bbox defaults to the AOI WGS84 bbox from aoi.py.
    """
    if end_date < start_date:
        msg = f"end_date {end_date} is before start_date {start_date}"
        raise ValueError(msg)
    unknown = [name for name in backends if name not in _BACKENDS]
    if unknown:
        msg = f"unknown STAC backend(s): {', '.join(unknown)}"
        raise ValueError(msg)
    if bbox is None:
        bbox = wgs84_bbox()
    last_error: Exception | None = None
    for index, backend in enumerate(backends):
        try:
            scenes = _search_backend(
                backend, start_date, end_date, bbox, max_cloud_cover
            )
        except _FALLBACK_ERRORS as exc:
            following = backends[index + 1 :]
            then = f"trying {following[0]}" if following else "no other backend"
            logger.warning("STAC backend %s failed (%r); %s", backend, exc, then)
            last_error = exc
            continue
        logger.info("STAC search served by %s: %d scene(s)", backend, len(scenes))
        return scenes
    msg = f"all STAC backends failed: {', '.join(backends)}"
    raise AllBackendsFailed(msg) from last_error
