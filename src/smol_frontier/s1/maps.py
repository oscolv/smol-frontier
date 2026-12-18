"""The published class map of one S1 pass, rebuilt from the S1 cache.

A series row keeps figures, not maps. ``pass_map`` re-classifies the
cached pass with ``classify_pass`` (deterministic), overlays the pixels the
exposed-bed correction removed (class 5, the optical published code) and
refuses unless the cache and the result match the row: content sha256,
raw hyacinth hectares and removed hectares. Classes: 0 no data, 1 water,
2 hyacinth, 5 removed by the exposed-bed correction, on the flood map's
10 m grid (S1 effective resolution 30 m).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np
from rasterio.transform import Affine

from smol_frontier.classify import s1 as s1c
from smol_frontier.config import settings
from smol_frontier.hydro.bed import bed_margin, exposed_bed_mask
from smol_frontier.hydro.curve import load_curve
from smol_frontier.hydro.flood_map import PIXEL_HA
from smol_frontier.sources import opera
from smol_frontier.sources.opera import WINDOW_TRANSFORM, S1Pass

__all__ = [
    "EFFECTIVE_RESOLUTION_M",
    "PassMap",
    "S1MapRefused",
    "map_passes",
    "pass_map",
]

# WHY: the S1 maps are drawn on the flood map's 10 m grid, but every 10 m
#   pixel copies the OPERA 30 m pixel it falls in; every S1 product states
#   this resolution so a 10 m pixel is never over-read.
# HOW: OPERA RTC-S1's native pixel, the window the passes are read on.
EFFECTIVE_RESOLUTION_M = round(abs(WINDOW_TRANSFORM.a))


class S1MapRefused(Exception):
    """A pass map cannot be rebuilt or does not match its series row."""


@dataclass(frozen=True, eq=False)
class PassMap:
    """One pass's published class map (0, 1, 2, 5) on its grid."""

    class_map: np.ndarray
    transform: Affine
    crs: str


def pass_map(row: dict[str, object]) -> PassMap:
    """The pass's corrected class map, checked against its series row."""
    item_id = str(row["item_id"])
    s1_pass = S1Pass.from_item_id(item_id, tuple(str(row["granules"]).split(";")))
    try:
        bands = opera.load_pass(item_id)
    except (opera.ForeignCache, OSError) as exc:
        raise S1MapRefused(f"cached {item_id} cannot be read: {exc}") from exc
    if bands is None:
        raise S1MapRefused(f"{item_id} is not in the S1 cache; run 'smolf s1 fetch'")
    if opera.content_sha256(bands) != row["sha256"]:
        raise S1MapRefused(f"cached {item_id} does not hash to its series row")
    result = s1c.classify_pass(s1_pass, bands)
    # WHY first: the re-classification reads today's SIH record and hydrology
    #   inputs; a bed correction the row does not have (or lacks) would
    #   otherwise give a map without its class 5, or a puzzling mismatch.
    if result.bed.applied != row["bed_applied"]:
        state = "applied" if result.bed.applied else result.bed.reason
        raise S1MapRefused(
            f"re-classified {item_id} has the exposed-bed correction {state!r}, "
            f"the row bed_applied {row['bed_applied']}; rebuild the S1 run"
        )
    raw_ha = round(result.raw.hyacinth_ha, 2)
    if raw_ha != row["hyacinth_raw_ha"]:
        raise S1MapRefused(
            f"re-classified {item_id} gives {raw_ha} ha, the row "
            f"{row['hyacinth_raw_ha']} ha"
        )
    grid = s1c.s1_grid()
    published = np.array(result.raw.class_map, copy=True)
    if result.bed.applied:
        assert result.level_m is not None  # an applied correction had a level
        curve = load_curve()
        margin = bed_margin(
            result.level_m,
            curve.stage_m,
            curve.area_km2,
            curve.area_p2_5,
            curve.area_p97_5,
        )
        removed = exposed_bed_mask(published, grid.flood, result.level_m, margin)
        removed_ha = round(float(removed.sum()) * PIXEL_HA, 2)
        if removed_ha != row["removed_ha"]:
            raise S1MapRefused(
                f"class-5 area of {item_id} {removed_ha} ha differs from the row "
                f"removed_ha {row['removed_ha']}"
            )
        published[removed] = settings.CLASS_BED_REMOVED
    return PassMap(published, grid.transform, grid.crs)


def map_passes(
    rows: Iterable[dict[str, object]], workers: int
) -> Iterator[tuple[dict[str, object], PassMap]]:
    """(row, map) for every row, in order, rebuilt on ``workers`` threads.

    WHY threads: the Lee filter, the reprojection and the GMM release the
    GIL in numpy/GDAL/scikit-learn, so 4 workers cut the ~0.45 s per pass.
    """
    rows = list(rows)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        try:
            yield from zip(rows, pool.map(pass_map, rows), strict=True)
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
