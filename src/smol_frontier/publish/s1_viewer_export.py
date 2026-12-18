"""S1 viewer export: one folder per official Sentinel-1 pass for endho's
digital twin (signed-in specialists only, never the homepage; #147).

``export_s1_viewer`` reads the newest complete S1 series run and the
latest verified optical publish, and for every official pass (DESC with
data) writes ``<date>_<item_id>/`` with:

- ``classified.webp``: the pass's class map (0 no data, 1 water,
  2 hyacinth, 5 removed by the exposed-bed correction), rebuilt from the
  S1 cache (``s1.maps.pass_map``), warped to EPSG:3857 like
  ``export viewer``, lossless, decoded back and checked against its
  classes;
- ``figures.json``: the series row's figures and flags,
  ``optical_good_same_day`` (a GOOD Sentinel-2 scene on the pass's UTC
  date in the optical publish) and ``effective_resolution_m`` (30).

plus ``index.json``, ``README.txt`` and ``SHA256SUMS``. No radar
backscatter image. ASC passes never get a folder. Inside the contract
since 3.7.0: ``index.json`` and every ``figures.json`` validate against
``s1_viewer_index`` and ``s1_viewer_figures`` before anything is
written. Incremental: a ``classified.webp`` of the previous export (same
smolf version and configs, still hashing to its index) is kept when its
map key (pass content sha256, hydrology inputs and bed figures) matches;
``figures.json`` is always rebuilt from the row. The output directory is
swapped in whole.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import warnings
from collections.abc import Callable
from pathlib import Path

import numpy as np
import rasterio
from rasterio.errors import NotGeoreferencedWarning

from smol_frontier import __version__, aoi, paths, series
from smol_frontier.classify.display import (
    decode_display_classes,
    render_display_image,
    write_display_webp,
)
from smol_frontier.publish.documents import SCHEMA_VERSION, canonical_json, validate
from smol_frontier.publish.errors import ContractInvalid, PublishRefused
from smol_frontier.publish.export import (
    _HOLDER,
    _LICENCE_URL,
    read_publish,
    resolve_export_dir,
    write_export,
)
from smol_frontier.s1 import series as s1_series
from smol_frontier.s1.maps import EFFECTIVE_RESOLUTION_M, PassMap, map_passes

__all__ = [
    "PASS_FILES",
    "PRECEDENCE",
    "export_s1_viewer",
    "map_key",
    "owns",
    "pass_figures",
]

PASS_FILES = ("classified.webp", "figures.json")
# WHY: the run inputs a pass map is drawn from besides its own row: the
#   reservoir mask, the flood-stage map and the curve behind the margin.
_MAP_INPUTS = ("aoi_polygon", "flood_stage_tif", "stage_area_curve_csv")
_FIXED_FILES = frozenset({"index.json", "README.txt", "SHA256SUMS"})
_FOLDER = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}_S1[A-D]_T[0-9]{3}_[0-9]{8}T[0-9]{6}")

# WHY: the reading rule endho shows next to every S1 date (spec #147): the
#   radar figure never overrides a GOOD optical figure, and ASC is never
#   shown. Written into index.json and README.txt.
PRECEDENCE = (
    "Sentinel-1 is a proof of concept for specialists; its figures neither "
    "improve nor replace the Sentinel-2 figures. Precedence: a GOOD "
    "Sentinel-2 scene (optical_good_same_day) over Sentinel-1 DESC; ASC "
    "passes are never shown."
)

# WHY: the series-row fields figures.json repeats verbatim, so the viewer's
#   figures are series_s1.csv's to the digit (flags become a list).
COPIED_FIELDS = (
    "date",
    "datetime_utc",
    "orbit",
    "item_id",
    "hyacinth_raw_ha",
    "pct_reservoir_raw",
    "valid_frac",
    "threshold_db",
    "level_regime",
    "bed_applied",
    "bed_reason",
    "level_m",
    "margin_m",
    "expected_bed_ha",
    "removed_ha",
    "hyacinth_corrected_ha",
    "pct_reservoir_corrected",
    "bed_regime",
    "official_use",
    "sha256",
)


def owns(name: str) -> bool:
    """True for the names the S1 viewer export writes (its out-dir allowlist)."""
    if name in _FIXED_FILES or _FOLDER.fullmatch(name):
        return True
    folder, _, file = name.partition("/")
    return _FOLDER.fullmatch(folder) is not None and file in PASS_FILES


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(document: dict[str, object]) -> bytes:
    return canonical_json(document).encode("utf-8")


def map_key(row: dict[str, object], inputs: object) -> str:
    """Fingerprint of what a pass's class map is built from (pure).

    The cached content (sha256), the hydrology inputs of the run and the
    bed figures the overlay must reproduce; never the run id.
    """
    document = {
        "sha256": row["sha256"],
        "inputs": inputs,
        **{
            field: row[field]
            for field in (
                "hyacinth_raw_ha",
                "bed_applied",
                "level_m",
                "margin_m",
                "removed_ha",
            )
        },
    }
    return _sha(_json_bytes(document))


def pass_figures(
    row: dict[str, object],
    bounds: list[list[float]],
    run_id: str,
    series_sha256: str,
    optical_good_same_day: bool | None,
) -> dict[str, object]:
    """The figures.json document of one pass (pure)."""
    return {
        "schema_version": SCHEMA_VERSION,
        **{field: row[field] for field in COPIED_FIELDS},
        "flags": [flag for flag in str(row["flags"]).split("|") if flag],
        "run_id": run_id,
        "series_sha256": series_sha256,
        "bounds": bounds,
        "effective_resolution_m": EFFECTIVE_RESOLUTION_M,
        "optical_good_same_day": optical_good_same_day,
        "reservoir_ha": round(aoi.reservoir_area_ha(), 2),
    }


def _decoded_rgba(data: bytes) -> np.ndarray:
    # WHY the filter: the WebP carries no georeference by design.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rasterio.MemoryFile(data) as mem, mem.open() as src:
            return src.read()


def _classified(layer: PassMap, item_id: str) -> tuple[bytes, list[list[float]]]:
    """(classified.webp, bounds) of a pass map, checked to decode back."""
    display = render_display_image(layer.class_map, layer.transform, layer.crs)
    with tempfile.TemporaryDirectory() as tmp:
        data = write_display_webp(Path(tmp) / "classified.webp", display).read_bytes()
    if not np.array_equal(decode_display_classes(_decoded_rgba(data)), display.classes):
        msg = f"classified.webp of {item_id} does not decode to its classes"
        raise PublishRefused(msg)
    return data, display.bounds


def _reusable(
    real: Path, versions: dict[str, str]
) -> dict[str, tuple[str, bytes, list[list[float]]]]:
    """{folder: (map key, classified.webp, bounds)} of the previous export
    whose files still hash to its index.json (else nothing).

    WHY version and both config hashes must match: the classifier, the bed
    correction and the rendering are smolf's code and settings.
    """
    try:
        index = json.loads((real / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(index, dict) or any(
        index.get(key) != value for key, value in versions.items()
    ):
        return {}
    found = {}
    for entry in index.get("passes", []):
        folder = entry.get("folder") if isinstance(entry, dict) else None
        if not isinstance(folder, str) or not _FOLDER.fullmatch(folder):
            continue
        try:
            files = {name: (real / folder / name).read_bytes() for name in PASS_FILES}
            bounds = json.loads(files["figures.json"])["bounds"]
            hashed = all(_sha(files[n]) == entry["files"][n] for n in PASS_FILES)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if hashed:
            found[folder] = (entry.get("map_key"), files["classified.webp"], bounds)
    return found


def _readme(run_id: str, series_sha256: str, count: int, year: str) -> bytes:
    lines = [
        "Water hyacinth on Endho Reservoir: Sentinel-1 per-date viewer archive",
        "=====================================================================",
        "",
        "For endho's digital twin (signed-in specialists only), never the",
        "public homepage. Sentinel-1 is a proof of concept for specialists: its",
        "figures neither improve nor replace the Sentinel-2 figures.",
        "",
        "Precedence: where optical_good_same_day is true, a GOOD Sentinel-2",
        "scene exists on that UTC date in the latest verified optical publish",
        "and its figure takes precedence over Sentinel-1 DESC. Only official",
        "passes (descending orbit, 06:33 local, with data) have a folder; ASC",
        "passes (18:48 local) are never shown.",
        "",
        f"One folder per official pass of S1 run {run_id} ({count} passes),",
        "named <date>_<item_id>/. Each folder holds:",
        "",
        "  classified.webp  the class map, EPSG:3857, lossless: transparent no",
        "                   data, water, hyacinth, and hyacinth removed by the",
        "                   exposed-bed correction (the optical map's colours)",
        "  figures.json     the pass's series_s1.csv figures and flags,",
        "                   optical_good_same_day and effective_resolution_m",
        "",
        f"Effective resolution: {EFFECTIVE_RESOLUTION_M} m (OPERA RTC-S1); the map's",
        "10 m pixels copy the 30 m pixel they fall in. bounds are",
        "[[south, west], [north, east]] in EPSG:4326. No radar backscatter image",
        "is included.",
        "",
        "optical_good_same_day is null after the last date of that publish",
        "(index.json optical.last_date): no optical scene was looked at.",
        "",
        "index.json ties every folder to the S1 run (run_id, and series_sha256,",
        "the sha256 of its series_s1.csv) and to the optical publish read for",
        "the precedence (optical.run_id, optical.series_json_sha256):",
        f"    series_sha256 {series_sha256}",
        "index.json and figures.json validate against the schemas",
        f"s1_viewer_index and s1_viewer_figures of smolf (schema {SCHEMA_VERSION}).",
        "To check the files, run `sha256sum -c SHA256SUMS` in this folder.",
        "",
        f"Licence: (C) {year} {_HOLDER}. Released under",
        "the Creative Commons Attribution 4.0 International license",
        f"(CC BY 4.0): {_LICENCE_URL}",
        "Contains modified Copernicus Sentinel data (Sentinel-1), processed by",
        "ESA and NASA/JPL (OPERA RTC-S1, distributed by ASF).",
        "These figures are remote-sensing estimates, not an official measurement.",
        "",
    ]
    return "\n".join(lines).encode("ascii")


def _sha256sums(files: dict[str, bytes]) -> bytes:
    return "".join(
        f"{_sha(data)}  {name}\n" for name, data in sorted(files.items())
    ).encode("ascii")


def _validated(name: str, document: dict[str, object]) -> dict[str, object]:
    try:
        validate(name, document)
    except ContractInvalid as exc:
        raise PublishRefused(str(exc)) from exc
    return document


def export_s1_viewer(
    run_dir: Path | None = None,
    optical_dir: Path | None = None,
    out_dir: Path | None = None,
    workers: int = 4,
    progress: Callable[[str], None] | None = None,
) -> Path:
    """Export the S1 per-date viewer archive; returns ``out_dir`` as given.

    Defaults resolve at call time: the newest complete S1 run,
    ``paths.publish_dir()`` (the optical publish, verified like
    ``export series-csv``) and ``paths.s1_viewer_dir()``. Every pass is
    built and checked before anything is written; a refusal
    (PublishRefused, S1RunRefused, S1MapRefused) leaves ``out_dir`` as it
    was. ``progress`` receives one line per pass.
    """
    run = run_dir or s1_series.product_run_dir()
    if run is None:
        raise s1_series.S1RunRefused(
            "no complete S1 run; run 'smolf s1 series build' first"
        )
    source = paths.publish_dir() if optical_dir is None else Path(optical_dir)
    target = paths.s1_viewer_dir() if out_dir is None else Path(out_dir)
    optical_doc, _, optical_json_sha256 = read_publish(source)
    real = resolve_export_dir(source, target)
    manifest, rows = s1_series.read_run(run)
    run_id, series_sha256 = str(manifest["run_id"]), str(manifest["series_sha256"])
    # WHY not every input: the SIH record's hash moves with each daily
    #   refresh; the day's level reaches the key through the row's level_m.
    inputs = {k: manifest["fingerprint"]["inputs"].get(k) for k in _MAP_INPUTS}
    good_days = {
        scene["date"]
        for scene in optical_doc["scenes"]
        if scene["quality_light"] == "GOOD"
    }
    last_date = max(str(scene["date"]) for scene in optical_doc["scenes"])
    versions = {
        "smolf_version": __version__,
        "s1_config_hash": s1_series.s1_config_hash(),
        "config_hash": series.config_hash(),
    }
    reusable = _reusable(real, versions)
    official = [row for row in rows if row["official_use"]]
    keys = {row["item_id"]: map_key(row, inputs) for row in official}
    folder_of = {row["item_id"]: f"{row['date']}_{row['item_id']}" for row in official}
    kept = {
        item_id: reusable[folder_of[item_id]]
        for item_id in keys
        if folder_of[item_id] in reusable
        and reusable[folder_of[item_id]][0] == keys[item_id]
    }
    images: dict[str, tuple[bytes, list[list[float]]]] = {
        item_id: (webp, bounds) for item_id, (_, webp, bounds) in kept.items()
    }
    for item_id in kept:
        if progress is not None:
            progress(f"kept {folder_of[item_id]}")
    rebuild = [row for row in official if row["item_id"] not in kept]
    for done, (row, layer) in enumerate(map_passes(rebuild, workers), start=1):
        images[str(row["item_id"])] = _classified(layer, str(row["item_id"]))
        if progress is not None:
            progress(f"[{done}/{len(rebuild)}] built {folder_of[row['item_id']]}")

    files: dict[str, bytes] = {}
    entries = []
    for row in official:
        item_id = str(row["item_id"])
        folder = folder_of[item_id]
        webp, bounds = images[item_id]
        # WHY null past the optical series: no optical scene was looked at.
        optical_good = None if row["date"] > last_date else row["date"] in good_days
        figures = _validated(
            "s1_viewer_figures",
            pass_figures(row, bounds, run_id, series_sha256, optical_good),
        )
        pass_files = {"classified.webp": webp, "figures.json": _json_bytes(figures)}
        for name, data in pass_files.items():
            files[f"{folder}/{name}"] = data
        entries.append(
            {
                "date": row["date"],
                "item_id": item_id,
                "folder": folder,
                "map_key": keys[item_id],
                "optical_good_same_day": optical_good,
                "files": {name: _sha(data) for name, data in pass_files.items()},
            }
        )
    index = _validated(
        "s1_viewer_index",
        {
            "schema_version": SCHEMA_VERSION,
            **versions,
            "run_id": run_id,
            "series_sha256": series_sha256,
            "effective_resolution_m": EFFECTIVE_RESOLUTION_M,
            "precedence": PRECEDENCE,
            "optical": {
                "run_id": optical_doc["run_id"],
                "series_json_sha256": optical_json_sha256,
                "last_date": last_date,
            },
            "passes": entries,
        },
    )
    files["index.json"] = _json_bytes(index)
    year = max(str(row["date"]) for row in official)[:4] if official else run_id[:4]
    files["README.txt"] = _readme(run_id, series_sha256, len(entries), year)
    files["SHA256SUMS"] = _sha256sums(files)
    write_export(real, files, target, owns)
    return target
