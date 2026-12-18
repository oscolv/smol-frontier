"""OPERA RTC-S1 passes over the reservoir: catalogue, read and cache.

The Sentinel-1 path (docs/decisions.md 25) reads OPERA L2 RTC-S1
(NASA/JPL, distributed by ASF) directly: the catalogue comes from NASA CMR
and the VV/VH bursts from ASF over /vsicurl with the Earthdata
credentials in ~/.netrc. No Planetary Computer request is ever made.

A pass is one platform's acquisition along one track: the bursts that CMR
lists within PASS_WINDOW_MIN of the first one. Each pass is read onto a
fixed 30 m window on OPERA's native lattice and cached as one npz with its
granule list and a content sha256 of the VV/VH arrays, which is what the
S1 identity gate freezes. Method re-implemented from the author's research
(docs/provenance.md).
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import zipfile
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import requests
from rasterio.transform import Affine, from_origin

from smol_frontier import paths

logger = logging.getLogger(__name__)

__all__ = [
    "CATALOG_COLUMNS",
    "CMR_BBOX",
    "CMR_URL",
    "COLLECTION",
    "NO_PRODUCT",
    "TRACK_ORBIT",
    "WINDOW_CRS",
    "WINDOW_SHAPE",
    "WINDOW_TRANSFORM",
    "ForeignCache",
    "Granule",
    "IncompletePass",
    "PassBands",
    "S1Pass",
    "cache_path",
    "content_sha256",
    "ensure_pass",
    "group_passes",
    "is_cached",
    "load_pass",
    "merge_catalog",
    "missing_bursts",
    "pass_granules",
    "read_catalog",
    "read_pass",
    "save_pass",
    "search_passes",
    "write_catalog",
]

CMR_URL = "https://cmr.earthdata.nasa.gov/search/granules.umm_json"
COLLECTION = "OPERA_L2_RTC-S1_V1"

# WHY: CMR returns the bursts that intersect the search box, and which
#   bursts form a pass decides its granule list, which burst wins where two
#   overlap and therefore the content sha256 the identity gate compares.
# HOW: the author's fixed box, not the reservoir's bounding box (which
#   drops burst T078-165505-IW3 of the 2017-01-04 pass); every burst that
#   touches it covers the read window (docs/decisions.md 25).
CMR_BBOX = "-99.40,20.08,-99.30,20.18"

# WHY: one pass is the bursts of one platform and track acquired together;
#   consecutive acquisitions of a track are days apart.
# HOW: the author's window around the first burst of the pass.
PASS_WINDOW_MIN = 10

# WHY: only two relative orbits cover the reservoir; their direction
#   decides the official figure (DESC) and the threshold table.
# HOW: track 41 descends at 12:33 UTC (06:33 local), track 78 ascends at
#   00:48 UTC (18:48 local the day before); the author's catalogue.
TRACK_ORBIT: dict[int, str] = {41: "DESC", 78: "ASC"}

# WHY: the 30 m read window. Reading with nearest neighbour on OPERA's own
#   lattice copies pixels without resampling, and its shape is part of the
#   content sha256, so it must be the author's window exactly.
# HOW: the author's 10 m S1 reservoir grid (881x576 from (458370, 2229360))
#   plus 3000 m on each side, at 30 m: 494x392 from (455370, 2232360).
WINDOW_CRS = "EPSG:32614"
WINDOW_TRANSFORM: Affine = from_origin(455370.0, 2232360.0, 30.0, 30.0)
WINDOW_SHAPE = (494, 392)

CMR_PAGE_SIZE = 2000

# WHY: bound every CMR request and every ASF range read so a stalled
#   connection fails the pass (reported, re-read on the next fetch) instead
#   of hanging `smolf s1 fetch` forever; GDAL sets no HTTP timeout by default.
# HOW: the author's CMR timeout; a 30 m burst window is a few MB, far
#   under it on any working link.
_HTTP_TIMEOUT_S = 120

_GRANULE_UR = re.compile(
    r"OPERA_L2_RTC-S1_(T(\d{3})-\d+-IW\d)_(\d{8}T\d{6})Z_(\d{8}T\d{6})Z_(S1[A-D])"
)
_PASS_ID = re.compile(r"^(S1[A-D])_T(\d{3})_(\d{8}T\d{6})$")
_PLATFORM = {
    "S1A": "sentinel-1a",
    "S1B": "sentinel-1b",
    "S1C": "sentinel-1c",
    "S1D": "sentinel-1d",
}


class IncompletePass(Exception):
    """A read lacks bursts the catalogue listed; it must not be cached."""


class ForeignCache(Exception):
    """A readable npz at a pass's cache path that this module did not write."""


@dataclass(frozen=True)
class Granule:
    """One OPERA burst product with HTTPS links to its VV and VH rasters."""

    ur: str
    burst: str
    track: int
    acquired: str
    produced: str
    platform: str
    vv_url: str
    vh_url: str


@dataclass(frozen=True)
class S1Pass:
    """One catalogued pass; date is the UTC acquisition day."""

    item_id: str
    date: date
    datetime_utc: datetime
    orbit: str
    track: int
    platform: str
    granules: tuple[str, ...]

    @classmethod
    def from_item_id(cls, item_id: str, granules: tuple[str, ...] = ()) -> S1Pass:
        """The pass an item id names (platform, track, first-burst time)."""
        match = _PASS_ID.match(item_id)
        if match is None or int(match.group(2)) not in TRACK_ORBIT:
            raise ValueError(
                f"{item_id!r} is not an OPERA pass id (S1X_T041_YYYYMMDDTHHMMSS)"
            )
        when = datetime.strptime(match.group(3), "%Y%m%dT%H%M%S").replace(tzinfo=UTC)
        track = int(match.group(2))
        return cls(
            item_id=item_id,
            date=when.date(),
            datetime_utc=when,
            orbit=TRACK_ORBIT[track],
            track=track,
            platform=_PLATFORM[match.group(1)],
            granules=granules,
        )


@dataclass(frozen=True)
class PassBands:
    """VV/VH linear power on the 30 m window (NaN = no data), or no product."""

    vv30: np.ndarray | None
    vh30: np.ndarray | None
    granules: tuple[str, ...]
    produced: tuple[str, ...]

    @property
    def no_product(self) -> bool:
        return self.vv30 is None


NO_PRODUCT = PassBands(vv30=None, vh30=None, granules=(), produced=())


def pass_id(platform: str, track: int, acquired: str) -> str:
    """Item id of a pass: S1A_T041_20210510T123332 (first burst's start)."""
    return f"{platform}_T{int(track):03d}_{acquired}"


def parse_granule(item: dict) -> Granule | None:
    """A CMR UMM item as a Granule; None off the two tracks or without VV and VH.

    Early-2017 S1A DESC passes carry VV only; without both polarisations
    there is no usable product.
    """
    umm = item["umm"]
    match = _GRANULE_UR.match(umm["GranuleUR"])
    if match is None or int(match.group(2)) not in TRACK_ORBIT:
        return None
    urls = [u.get("URL", "") for u in umm.get("RelatedUrls", [])]
    vv = next(
        (u for u in urls if u.startswith("https") and u.endswith("_VV.tif")), None
    )
    vh = next(
        (u for u in urls if u.startswith("https") and u.endswith("_VH.tif")), None
    )
    if vv is None or vh is None:
        return None
    return Granule(
        ur=umm["GranuleUR"],
        burst=match.group(1),
        track=int(match.group(2)),
        acquired=match.group(3),
        produced=match.group(4),
        platform=match.group(5),
        vv_url=vv,
        vh_url=vh,
    )


def _latest_production(
    granules: Iterable[Granule], key: Callable[[Granule], object]
) -> list[Granule]:
    """One granule per key, the most recently produced (OPERA reprocesses)."""
    best: dict[object, Granule] = {}
    for granule in granules:
        k = key(granule)
        if k not in best or granule.produced > best[k].produced:
            best[k] = granule
    return list(best.values())


def _when(stamp: str) -> datetime:
    return datetime.strptime(stamp, "%Y%m%dT%H%M%S")


def group_passes(items: Iterable[dict]) -> list[S1Pass]:
    """Catalogue passes from CMR items, sorted by acquisition time (pure).

    One granule per burst and acquisition (the latest production); bursts of
    the same platform and track within PASS_WINDOW_MIN of the pass's first
    burst join it.
    """
    parsed = (g for g in map(parse_granule, items) if g is not None)
    bursts = _latest_production(parsed, key=lambda g: (g.burst, g.acquired))
    window = timedelta(minutes=PASS_WINDOW_MIN)
    groups: list[list[Granule]] = []
    for granule in sorted(bursts, key=lambda g: (g.platform, g.track, g.acquired)):
        last = groups[-1] if groups else None
        if (
            last is not None
            and last[0].platform == granule.platform
            and last[0].track == granule.track
            and _when(granule.acquired) - _when(last[0].acquired) <= window
        ):
            last.append(granule)
        else:
            groups.append([granule])
    passes = []
    for group in groups:
        group.sort(key=lambda g: g.burst)
        first = min(g.acquired for g in group)
        passes.append(
            S1Pass.from_item_id(
                pass_id(group[0].platform, group[0].track, first),
                granules=tuple(g.ur for g in group),
            )
        )
    return sorted(passes, key=lambda p: p.datetime_utc)


def _cmr_items(params: dict, session: requests.Session) -> list[dict]:
    """Every CMR item for the query, paged with CMR-Search-After."""
    items: list[dict] = []
    headers: dict[str, str] = {}
    while True:
        response = session.get(
            CMR_URL, params=params, headers=headers, timeout=_HTTP_TIMEOUT_S
        )
        response.raise_for_status()
        page = response.json()["items"]
        items += page
        after = response.headers.get("CMR-Search-After")
        if len(page) < params["page_size"] or not after:
            return items
        headers = {"CMR-Search-After": after}


def search_passes(
    start: date, end: date, session: requests.Session | None = None
) -> list[S1Pass]:
    """OPERA passes over the reservoir between two UTC days, both included."""
    params = {
        "short_name": COLLECTION,
        "bounding_box": CMR_BBOX,
        "page_size": CMR_PAGE_SIZE,
        "temporal": f"{start.isoformat()}T00:00:00Z,{end.isoformat()}T23:59:59Z",
        "sort_key": "start_date",
    }
    return group_passes(_cmr_items(params, session or requests.Session()))


def pass_granules(
    s1_pass: S1Pass, session: requests.Session | None = None
) -> list[Granule]:
    """The pass's current bursts in CMR, latest production each, by burst."""
    window = timedelta(minutes=PASS_WINDOW_MIN)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    start = (s1_pass.datetime_utc - window).strftime(fmt)
    end = (s1_pass.datetime_utc + window).strftime(fmt)
    params = {
        "short_name": COLLECTION,
        "bounding_box": CMR_BBOX,
        "page_size": 100,
        "temporal": f"{start},{end}",
    }
    items = _cmr_items(params, session or requests.Session())
    on_track = (
        g
        for g in map(parse_granule, items)
        if g is not None and g.track == s1_pass.track
    )
    latest = _latest_production(on_track, key=lambda g: g.burst)
    return sorted(latest, key=lambda g: g.burst)


def missing_bursts(bands: PassBands, catalogue_granules: Iterable[str]) -> list[str]:
    """Bursts the catalogue lists that the read lacks.

    Compared by burst, not by granule UR: a reprocess changes the
    production date, not the burst.
    """

    return sorted(_burst_ids(catalogue_granules) - _burst_ids(bands.granules))


def _burst_ids(urs: Iterable[str]) -> set[str]:
    return {m.group(1) for u in urs if (m := _GRANULE_UR.match(u))}


def _gdal_env() -> dict[str, str]:
    """GDAL options to read ASF's COGs with the Earthdata ~/.netrc."""
    cookies = paths.s1_cache_dir() / ".cookies"
    cookies.parent.mkdir(parents=True, exist_ok=True)
    # WHY: the jar holds the Earthdata session cookies, and curl keeps the
    #   mode of an existing jar when it rewrites it; owner-only from the start.
    cookies.touch(mode=0o600, exist_ok=True)
    cookies.chmod(0o600)
    return {
        "GDAL_HTTP_NETRC": "YES",
        "GDAL_HTTP_COOKIEFILE": str(cookies),
        "GDAL_HTTP_COOKIEJAR": str(cookies),
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
        "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif",
        "GDAL_HTTP_MAX_RETRY": "5",
        "GDAL_HTTP_RETRY_DELAY": "5",
        "GDAL_HTTP_TIMEOUT": str(_HTTP_TIMEOUT_S),
        # WHY: ASF's signed CloudFront answers 403 to HEAD on reprocessed
        #   products.
        "CPL_VSIL_CURL_USE_HEAD": "NO",
    }


def read_band(url: str) -> np.ndarray:
    """One burst raster on the 30 m window, nearest neighbour, NaN outside."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    with (
        rasterio.open("/vsicurl/" + url) as src,
        WarpedVRT(
            src,
            crs=WINDOW_CRS,
            transform=WINDOW_TRANSFORM,
            width=WINDOW_SHAPE[1],
            height=WINDOW_SHAPE[0],
            resampling=Resampling.nearest,
            nodata=np.nan,
        ) as vrt,
    ):
        return vrt.read(1).astype("float32")


def read_pass(
    s1_pass: S1Pass,
    session: requests.Session | None = None,
    reader: Callable[[str], np.ndarray] = read_band,
) -> PassBands:
    """Mosaic the pass's bursts onto the 30 m window.

    The first burst (by burst id) wins where two overlap. NO_PRODUCT when
    CMR has none. Raises IncompletePass when CMR lacks a burst the
    catalogue listed (not published yet, or withdrawn): such a read must
    not be cached.
    """
    import rasterio

    granules = pass_granules(s1_pass, session)
    if not granules:
        bands = NO_PRODUCT
    else:
        mosaic = {
            b: np.full(WINDOW_SHAPE, np.nan, dtype="float32") for b in ("VV", "VH")
        }
        with rasterio.Env(**_gdal_env()):
            for granule in granules:
                for band, url in (("VV", granule.vv_url), ("VH", granule.vh_url)):
                    values = reader(url)
                    fill = np.isnan(mosaic[band]) & np.isfinite(values) & (values > 0)
                    mosaic[band][fill] = values[fill]
        if not np.isfinite(mosaic["VV"]).any():
            raise ValueError(
                f"{s1_pass.item_id}: its {len(granules)} bursts do not cover the window"
            )
        bands = PassBands(
            vv30=mosaic["VV"],
            vh30=mosaic["VH"],
            granules=tuple(g.ur for g in granules),
            produced=tuple(g.produced for g in granules),
        )
    missing = missing_bursts(bands, s1_pass.granules)
    if missing:
        raise IncompletePass(
            f"{s1_pass.item_id}: CMR lacks bursts {', '.join(missing)} "
            "that the catalogue lists"
        )
    return bands


def content_sha256(bands: PassBands) -> str:
    """sha256 of the 30 m VV/VH content; "no_product" for a pass without one.

    Per array, in order vv30, vh30: a header "name|dtype|shape" with an
    explicit byte order, then its C-order bytes. The author's construction,
    so the sha matches the reference's frozen value.
    """
    if bands.no_product:
        return "no_product"
    digest = hashlib.sha256()
    for name, array in (("vv30", bands.vv30), ("vh30", bands.vh30)):
        array = np.ascontiguousarray(array)
        digest.update(f"{name}|{array.dtype.str}|{array.shape}\n".encode())
        digest.update(array.tobytes())
    return digest.hexdigest()


def cache_path(item_id: str) -> Path:
    """The pass's npz in the S1 cache."""
    return paths.s1_cache_dir() / "passes" / f"{item_id}.npz"


_PASS_ARRAYS = frozenset({"vv30", "vh30", "granules", "produced"})


def load_pass(item_id: str) -> PassBands | None:
    """The cached pass, or None when absent.

    A corrupt npz (cut short, not an npz) is deleted with a warning and
    counts as absent. A readable npz without this module's arrays (another
    tool's cache, such as the author's) raises ForeignCache and is kept; an
    I/O error propagates and deletes nothing.
    """
    path = cache_path(item_id)
    if not path.exists():
        return None
    try:
        with np.load(path) as npz:
            arrays = set(npz.files)
            if "no_product" in arrays:
                return NO_PRODUCT
            if _PASS_ARRAYS <= arrays:
                return PassBands(
                    vv30=npz["vv30"],
                    vh30=npz["vh30"],
                    granules=tuple(str(g) for g in npz["granules"]),
                    produced=tuple(str(p) for p in npz["produced"]),
                )
    except (ValueError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
        logger.warning(
            "unreadable S1 cache %s (%s: %s): deleted", path, type(exc).__name__, exc
        )
        path.unlink(missing_ok=True)
        return None
    raise ForeignCache(
        f"{path} holds arrays {sorted(arrays)}, not an S1 pass of this cache; "
        "move it aside (it is not deleted)"
    )


def is_cached(s1_pass: S1Pass) -> bool:
    """True when the cache holds the pass with every burst the catalogue lists.

    Reads only the npz's granule list. An absent, unreadable or foreign npz,
    or one that lacks a catalogued burst, is not cached: ensure_pass re-reads
    it, deletes a corrupt one or raises ForeignCache.
    """
    path = cache_path(s1_pass.item_id)
    if not path.exists():
        return False
    try:
        with np.load(path) as npz:
            arrays = set(npz.files)
            if "no_product" in arrays:
                granules: tuple[str, ...] = ()
            elif _PASS_ARRAYS <= arrays:
                granules = tuple(str(g) for g in npz["granules"])
            else:
                return False
    except (OSError, ValueError, EOFError, zipfile.BadZipFile, zlib.error):
        return False
    return not _burst_ids(s1_pass.granules) - _burst_ids(granules)


def save_pass(item_id: str, bands: PassBands) -> Path:
    """Write the pass's npz atomically (per-process temp file, fsync, rename)."""
    path = cache_path(item_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if bands.no_product:
        arrays: dict[str, np.ndarray] = {"no_product": np.array(True)}
    else:
        arrays = {
            "vv30": bands.vv30,
            "vh30": bands.vh30,
            "granules": np.array(bands.granules),
            "produced": np.array(bands.produced),
        }
    tmp = path.with_suffix(f".{os.getpid()}.tmp.npz")
    with open(tmp, "wb") as handle:
        np.savez_compressed(handle, **arrays)
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(path)
    return path


CATALOG_COLUMNS = (
    "date",
    "datetime_utc",
    "orbit",
    "track",
    "item_id",
    "platform",
    "granules",
)


def write_catalog(passes: Iterable[S1Pass], path: Path) -> Path:
    """Write the catalogue CSV atomically, one row per pass."""
    import csv

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CATALOG_COLUMNS)
        for p in passes:
            writer.writerow(
                [
                    p.date.isoformat(),
                    p.datetime_utc.isoformat(),
                    p.orbit,
                    p.track,
                    p.item_id,
                    p.platform,
                    ";".join(p.granules),
                ]
            )
    tmp.replace(path)
    return path


def _burst(ur: str) -> str:
    match = _GRANULE_UR.match(ur)
    return match.group(1) if match else ur


def merge_catalog(existing: Iterable[S1Pass], found: Iterable[S1Pass]) -> list[S1Pass]:
    """The catalogue plus the found passes it lacks, by acquisition time (pure).

    A catalogued pass keeps its item id and its granules, and gains the
    bursts CMR lists for it that it lacks (published after the first scan),
    so fetch reads it again; a reprocessed burst keeps its catalogued granule.
    A found pass of the same platform and
    track within PASS_WINDOW_MIN of a catalogued one is the same pass: when
    CMR publishes an earlier burst after the first scan, the first-burst
    time and so the item id move, and adding it again would cache the pass
    twice under two ids.
    """
    window = timedelta(minutes=PASS_WINDOW_MIN)
    passes = list(existing)
    by_track: dict[tuple[str, int], list[S1Pass]] = {}
    for p in passes:
        by_track.setdefault((p.platform, p.track), []).append(p)
    for p in found:
        same = by_track.setdefault((p.platform, p.track), [])
        known = next(
            (q for q in same if abs(q.datetime_utc - p.datetime_utc) <= window), None
        )
        if known is not None:
            have = {_burst(u) for u in known.granules}
            new = tuple(u for u in p.granules if _burst(u) not in have)
            if new:
                grown = replace(
                    known, granules=tuple(sorted(known.granules + new, key=_burst))
                )
                passes[passes.index(known)] = grown
                same[same.index(known)] = grown
                logger.warning(
                    "%s gains bursts %s", known.item_id, ", ".join(map(_burst, new))
                )
            if known.item_id != p.item_id:
                logger.warning(
                    "%s is catalogued as %s (its first burst moved in CMR); kept",
                    p.item_id,
                    known.item_id,
                )
            continue
        passes.append(p)
        same.append(p)
    return sorted(passes, key=lambda p: p.datetime_utc)


def read_catalog(path: Path) -> list[S1Pass]:
    """The passes of a catalogue CSV written by write_catalog."""
    import csv

    with open(path, newline="", encoding="utf-8") as handle:
        return [
            S1Pass.from_item_id(
                row["item_id"],
                granules=tuple(g for g in row["granules"].split(";") if g),
            )
            for row in csv.DictReader(handle)
        ]


def ensure_pass(s1_pass: S1Pass, session: requests.Session | None = None) -> PassBands:
    """The pass from the cache, or read from ASF and cached.

    A cached read that lacks a burst the catalogue lists is read again, as
    read_pass refuses to cache one.
    """
    cached = load_pass(s1_pass.item_id)
    if cached is not None and not missing_bursts(cached, s1_pass.granules):
        return cached
    bands = read_pass(s1_pass, session)
    save_pass(s1_pass.item_id, bands)
    return bands
