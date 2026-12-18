"""DESC medians and presence heatmap of a complete S1 run (``smolf s1 derive``).

Reads the newest complete S1 series run and keeps the passes the official
figure comes from: the official orbit (DESC), with data, the exposed-bed
correction applied and full coverage (no PARTIAL_COVERAGE). From them:

- ``desc_annual.csv`` and ``desc_monthly.csv``: per year and per
  calendar month (YYYY-MM, months with passes only) the number of passes
  and the median, 25th and 75th percentiles (linear interpolation) of the
  corrected hectares and of the corrected percent of the reservoir;
- ``presence_frequency.tif`` (float32, the flood map's 10 m grid,
  EPSG:32614): band 1 the share of valid passes that show hyacinth at the
  pixel after the correction, band 2 the number of valid passes; NaN
  outside the reservoir or where no pass had data;
- ``presence_frequency.png``: band 1 coloured (RGBA, transparent on NaN);
- ``README.txt`` and ``SHA256SUMS``.

The class maps are rebuilt from the S1 cache (``s1.maps.pass_map``), so
the heatmap needs the cache; the medians read only the run. Outside the
contract; never feeds the optical path (docs/decisions.md 25).
"""

from __future__ import annotations

import csv
import hashlib
import io
import statistics
import warnings
from collections.abc import Callable, Iterable
from pathlib import Path

import numpy as np
import rasterio
import rasterio.shutil
from rasterio.errors import NotGeoreferencedWarning
from rasterio.io import MemoryFile

from smol_frontier import __version__, paths
from smol_frontier.classify.s1 import (
    CLASS_HYACINTH,
    CLASS_NODATA,
    FLAG_PARTIAL_COVERAGE,
)
from smol_frontier.config import s1_settings
from smol_frontier.publish.export import write_export
from smol_frontier.publish.writer import _resolve_out_dir
from smol_frontier.s1 import series as s1_series
from smol_frontier.s1.maps import EFFECTIVE_RESOLUTION_M, PassMap, map_passes

__all__ = [
    "DERIVED_FILES",
    "STAT_COLUMNS",
    "derive",
    "derived_rows",
    "heatmap_rgba",
    "presence",
    "summaries",
]

ANNUAL_CSV = "desc_annual.csv"
MONTHLY_CSV = "desc_monthly.csv"
HEATMAP_TIF = "presence_frequency.tif"
HEATMAP_PNG = "presence_frequency.png"
DERIVED_FILES = frozenset(
    {ANNUAL_CSV, MONTHLY_CSV, HEATMAP_TIF, HEATMAP_PNG, "README.txt", "SHA256SUMS"}
)

STAT_COLUMNS = (
    "run_id",
    "series_sha256",
    "period",
    "n_passes",
    "median_ha",
    "p25_ha",
    "p75_ha",
    "median_pct",
    "p25_pct",
    "p75_pct",
)

# WHY: a sequential ramp from rare (light) to always (dark) presence, the
#   ColorBrewer YlGnBu 5-class scheme, readable for colour-blind viewers;
#   linear between the stops.
_RAMP = (
    (0.0, (255, 255, 204)),
    (0.25, (161, 218, 180)),
    (0.5, (65, 182, 196)),
    (0.75, (44, 127, 184)),
    (1.0, (37, 52, 148)),
)


def derived_rows(rows: Iterable[dict[str, object]]) -> list[dict[str, object]]:
    """The passes the DESC figures come from: official orbit, data, bed
    correction applied, full coverage (pure)."""
    return [
        row
        for row in rows
        if row["orbit"] == s1_settings.OFFICIAL_ORBIT
        and row["method"] != "no_data"
        and row["bed_applied"]
        and FLAG_PARTIAL_COVERAGE not in str(row["flags"]).split("|")
    ]


def _quartiles(values: list[float]) -> tuple[float, float, float]:
    """(median, p25, p75), percentiles interpolated linearly, 2 decimals."""
    p25, p75 = np.percentile(values, [25, 75])
    return (
        round(statistics.median(values), 2),
        round(float(p25), 2),
        round(float(p75), 2),
    )


def summaries(
    rows: Iterable[dict[str, object]], period: Callable[[str], str]
) -> list[dict[str, object]]:
    """One entry per period (sorted) with n and the quartiles (pure).

    ``period`` maps a row's date (YYYY-MM-DD) to its period label.
    """
    groups: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        groups.setdefault(period(str(row["date"])), []).append(row)
    out = []
    for label in sorted(groups):
        members = groups[label]
        ha = _quartiles([float(r["hyacinth_corrected_ha"]) for r in members])
        pct = _quartiles([float(r["pct_reservoir_corrected"]) for r in members])
        out.append(
            {
                "period": label,
                "n_passes": len(members),
                "median_ha": ha[0],
                "p25_ha": ha[1],
                "p75_ha": ha[2],
                "median_pct": pct[0],
                "p25_pct": pct[1],
                "p75_pct": pct[2],
            }
        )
    return out


def presence(maps: Iterable[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """(frequency, valid passes) per pixel over class maps (pure).

    A pixel is valid in a pass when it has data (class != 0); hyacinth is
    class 2 after the correction (class 5, removed bed, is valid and not
    hyacinth). Frequency is NaN where no pass was valid.
    """
    hits: np.ndarray | None = None
    valid: np.ndarray | None = None
    for class_map in maps:
        if hits is None:
            hits = np.zeros(class_map.shape, np.int32)
            valid = np.zeros(class_map.shape, np.int32)
        hits += class_map == CLASS_HYACINTH
        valid += class_map != CLASS_NODATA
    if hits is None or valid is None:
        raise ValueError("no pass to build the presence frequency from")
    with np.errstate(divide="ignore", invalid="ignore"):
        frequency = np.where(valid > 0, hits / valid, np.nan).astype(np.float32)
    return frequency, valid


def heatmap_rgba(frequency: np.ndarray) -> np.ndarray:
    """(4, h, w) uint8 colours of a frequency grid; NaN transparent (pure)."""
    stops = np.array([s for s, _ in _RAMP])
    colours = np.array([c for _, c in _RAMP], dtype=np.float64)
    known = np.isfinite(frequency)
    f = np.clip(np.where(known, frequency, 0.0), 0.0, 1.0)
    rgba = np.zeros((4, *frequency.shape), np.uint8)
    for band in range(3):
        rgba[band] = np.round(np.interp(f, stops, colours[:, band])).astype(np.uint8)
    rgba[3] = np.where(known, 255, 0)
    return rgba


def _png(rgba: np.ndarray) -> bytes:
    _, height, width = rgba.shape
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with (
            rasterio.Env(GDAL_PAM_ENABLED="NO"),
            MemoryFile() as mem,
            mem.open(
                driver="GTiff",
                height=height,
                width=width,
                count=4,
                dtype="uint8",
                photometric="RGB",
                alpha="YES",
            ) as src,
            MemoryFile() as out,
        ):
            src.write(rgba)
            rasterio.shutil.copy(src, out.name, driver="PNG")
            return out.read()


def _geotiff(
    frequency: np.ndarray, valid: np.ndarray, layer: PassMap, tags: dict
) -> bytes:
    height, width = frequency.shape
    with (
        rasterio.Env(GDAL_PAM_ENABLED="NO"),
        MemoryFile() as mem,
    ):
        with mem.open(
            driver="GTiff",
            height=height,
            width=width,
            count=2,
            dtype="float32",
            crs=layer.crs,
            transform=layer.transform,
            nodata=np.nan,
            compress="deflate",
        ) as dst:
            dst.write(frequency, 1)
            dst.write(np.where(valid > 0, valid, np.nan).astype(np.float32), 2)
            dst.set_band_description(1, "presence_frequency")
            dst.set_band_description(2, "valid_passes")
            dst.update_tags(**tags)
        return mem.read()


def _csv(entries: list[dict[str, object]], run_id: str, series_sha256: str) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(STAT_COLUMNS)
    for entry in entries:
        values = {"run_id": run_id, "series_sha256": series_sha256, **entry}
        writer.writerow([values[column] for column in STAT_COLUMNS])
    return out.getvalue().encode("utf-8")


def _readme(run_id: str, series_sha256: str, n_passes: int) -> bytes:
    lines = [
        "Water hyacinth on Endho Reservoir: Sentinel-1 DESC medians and heatmap",
        "=====================================================================",
        "",
        "A proof of concept for specialists. These figures neither improve nor",
        "replace the Sentinel-2 figures; on a date with a GOOD optical scene the",
        "optical figure takes precedence.",
        "",
        f"From S1 series run {run_id}",
        f"(series_s1.csv sha256 {series_sha256}),",
        f"{n_passes} passes: the official orbit (DESC), with data, the",
        "exposed-bed correction applied and full coverage (no PARTIAL_COVERAGE).",
        "ASC passes never enter these figures.",
        "",
        f"  {ANNUAL_CSV}   per year: n_passes, median, p25, p75 of the",
        "                    corrected hectares (_ha) and of the corrected",
        "                    percent of the reservoir (_pct); percentiles",
        "                    interpolated linearly",
        f"  {MONTHLY_CSV}  the same per calendar month (YYYY-MM), months",
        "                    with passes only",
        f"  {HEATMAP_TIF}  band 1: share of valid passes showing",
        "                    hyacinth after the correction (0-1); band 2:",
        "                    number of valid passes; NaN outside the",
        "                    reservoir or with no data (EPSG:32614)",
        f"  {HEATMAP_PNG}  band 1 coloured, light (rare) to dark (always)",
        "",
        f"Effective resolution: {EFFECTIVE_RESOLUTION_M} m (OPERA RTC-S1). The grids",
        "have 10 m pixels, each a copy of the 30 m pixel it falls in.",
        "",
        "To check the files, run `sha256sum -c SHA256SUMS` in this folder.",
        "Contains modified Copernicus Sentinel data (Sentinel-1), processed by",
        "ESA and NASA/JPL (OPERA RTC-S1, distributed by ASF).",
        "These figures are remote-sensing estimates, not an official measurement.",
        "",
    ]
    return "\n".join(lines).encode("ascii")


def _sha256sums(files: dict[str, bytes]) -> bytes:
    return "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n"
        for name, data in sorted(files.items())
    ).encode("ascii")


def derive(
    run_dir: Path | None = None,
    out_dir: Path | None = None,
    workers: int = 4,
    progress: Callable[[str], None] | None = None,
) -> Path:
    """Write the DESC medians and the presence heatmap; returns ``out_dir``.

    Defaults: the newest complete S1 run and ``paths.s1_derived_dir()``.
    Every map is rebuilt and checked before anything is written; a refusal
    (S1RunRefused, S1MapRefused) leaves ``out_dir`` as it was.
    """
    run = run_dir or s1_series.product_run_dir()
    if run is None:
        raise s1_series.S1RunRefused(
            "no complete S1 run; run 'smolf s1 series build' first"
        )
    target = paths.s1_derived_dir() if out_dir is None else Path(out_dir)
    manifest, rows = s1_series.read_run(run)
    run_id, series_sha256 = str(manifest["run_id"]), str(manifest["series_sha256"])
    chosen = derived_rows(rows)
    if not chosen:
        raise s1_series.S1RunRefused(f"run {run_id} has no DESC pass to derive from")
    first: list[PassMap] = []

    def maps() -> Iterable[np.ndarray]:
        for done, (row, layer) in enumerate(map_passes(chosen, workers), start=1):
            if not first:
                first.append(layer)
            if progress is not None:
                progress(f"[{done}/{len(chosen)}] {row['item_id']}")
            yield layer.class_map

    frequency, valid = presence(maps())
    tags = {
        "effective_resolution_m": str(EFFECTIVE_RESOLUTION_M),
        "run_id": run_id,
        "series_sha256": series_sha256,
        "n_passes": str(len(chosen)),
        "smolf_version": __version__,
    }
    files = {
        ANNUAL_CSV: _csv(summaries(chosen, lambda d: d[:4]), run_id, series_sha256),
        MONTHLY_CSV: _csv(summaries(chosen, lambda d: d[:7]), run_id, series_sha256),
        HEATMAP_TIF: _geotiff(frequency, valid, first[0], tags),
        HEATMAP_PNG: _png(heatmap_rgba(frequency)),
        "README.txt": _readme(run_id, series_sha256, len(chosen)),
    }
    files["SHA256SUMS"] = _sha256sums(files)
    write_export(_resolve_out_dir(target), files, target, DERIVED_FILES.__contains__)
    return target
