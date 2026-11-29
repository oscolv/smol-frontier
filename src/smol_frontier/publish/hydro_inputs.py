"""The exposed-bed correction's hydrology inputs, zipped for the download bundle.

``hydro_inputs_zip`` packs the committed flood-stage map, stage-area curve
and JRC GSW occurrence, the SIH level record smolf reads, and their
provenance sidecars, byte for byte, plus a ``README.txt`` with sources,
licences and the removal rule. ``require_levels_match`` refuses a level
record that disagrees with the published series. The bytes are
deterministic: the same inputs and date give the same zip.
"""

import csv
import io
import math
import zipfile
from datetime import date
from pathlib import Path

from smol_frontier.config import settings
from smol_frontier.hydro.curve import DEFAULT_CURVE_CSV_PATH
from smol_frontier.hydro.flood_map import (
    DEFAULT_FLOOD_PATH,
    DEFAULT_GSW_PATH,
    FLOOD_NODATA,
)
from smol_frontier.hydro.levels import LevelRow
from smol_frontier.publish.errors import PublishRefused

__all__ = ["HYDRO_ZIP", "hydro_inputs_zip", "require_levels_match"]

HYDRO_ZIP = "hydro_inputs.zip"
# WHY: published level_m carries two decimals (documents.py rounding).
_DECIMALS_LEVEL = 2


def _sidecar(path: Path) -> Path:
    return path.with_name(f"{path.name}.json")


def _sources(levels_path: Path) -> dict[str, Path]:
    """Data members by name, in zip order: map, curve, levels, GSW."""
    return {
        "flood_stage.tif": DEFAULT_FLOOD_PATH,
        "flood_stage.tif.json": _sidecar(DEFAULT_FLOOD_PATH),
        "stage_area_curve.csv": DEFAULT_CURVE_CSV_PATH,
        "stage_area_curve.csv.json": _sidecar(DEFAULT_CURVE_CSV_PATH),
        "ENDHD.csv": levels_path,
        "ENDHD.csv.json": _sidecar(levels_path),
        "gsw_occurrence_endho_v1_4_2021.tif": DEFAULT_GSW_PATH,
    }


def _stage_range(curve_csv: bytes) -> tuple[float, float]:
    """Lowest and highest ``stage_m`` of the curve CSV's rows."""
    rows = csv.DictReader(io.StringIO(curve_csv.decode("utf-8")))
    stages = [float(row["stage_m"]) for row in rows]
    return min(stages), max(stages)


def _readme(
    year: str, holder: str, licence_url: str, stage_min: float, stage_max: float
) -> bytes:
    """The zip's README: members, sources, licences, removal rule."""
    model = settings.BED_CUSHION_MODEL_HA
    errors = ", ".join(f"{ha:g}" for _, ha in model)
    stages = ", ".join(f"{h:g}" for h, _ in model)
    lines = [
        "Endho Reservoir hydrology inputs (exposed-bed correction)",
        "=========================================================",
        "",
        "The inputs smolf uses to remove hyacinth classified on exposed",
        "reservoir bed, byte for byte: the files committed in the repository,",
        "except ENDHD.csv (+ .json), the level record smolf read at export",
        "time, which may be newer than the committed copy:",
        "",
        "flood_stage.tif            stage (m a.s.l.) at which each 10 m pixel",
        f"                           floods; nodata {FLOOD_NODATA:g}. EPSG:32614.",
        "stage_area_curve.csv       stage-area-volume curve, with the 2.5 and",
        "                           97.5 percentile bootstrap area bands.",
        "ENDHD.csv                  daily SIH level record of the reservoir",
        "                           (station ENDHD), the copy smolf read.",
        "gsw_occurrence_endho_v1_4_2021.tif",
        "                           JRC Global Surface Water occurrence, the",
        "                           source of flood_stage.tif.",
        "*.json                     provenance sidecar of the file it names.",
        "",
        "Sources and licences",
        "--------------------",
        "ENDHD.csv: Sistema de Informacion Hidrologica (SIH), CONAGUA, public",
        "record, https://sih.conagua.gob.mx/ .",
        "gsw_occurrence_endho_v1_4_2021.tif: JRC Global Surface Water v1.4",
        "(European Commission, Joint Research Centre), CC BY 4.0; Pekel et",
        "al., 2016, Nature 540:418-422.",
        "flood_stage.tif and stage_area_curve.csv: derived by the author.",
        f"Copyright (c) {year} {holder}.",
        "Licensed under the Creative Commons Attribution 4.0 International",
        "licence (CC BY 4.0):",
        f"    {licence_url}",
        "",
        "Removal rule",
        "------------",
        "Every area below is in ha. stage_area_curve.csv gives areas in km2:",
        "multiply its area columns by 100. Curve values are read by linear",
        "interpolation between rows.",
        "",
        "For a scene with SIH level h (m) on its date:",
        "",
        "  area(h)    = area_km2(h) x 100",
        "  band(h)    = (area_km2_p97_5(h) - area_km2_p2_5(h)) / 2 x 100",
        "  cushion(h) = max(model error at h, band(h))",
        f"    model error: {errors} ha at {stages} m, linear in",
        "    between, constant outside. These are the rounded values smolf",
        "    uses; stage_area_curve.csv.json keeps them unrounded, in km2",
        "    (model_error_km2).",
        "  margin     = stage whose area is area(h) + cushion(h),",
        "               never below h",
        "  removed    = hyacinth pixels with flood_stage > h and",
        "               flood_stage > margin (nodata pixels are never removed)",
        "",
        f"The curve covers {stage_min:.2f} to {stage_max:.2f} m. Outside that",
        "range, area(h) and band(h) take the value of the nearest end row,",
        f"and a target area beyond the curve gives its top stage, {stage_max:.2f} m.",
        f"So above {stage_max:.2f} m the margin equals h.",
        "",
        "Hyacinth in the open water or the margin band keeps counting.",
        "",
    ]
    return "\n".join(lines).encode("ascii")


def hydro_inputs_zip(
    day: date, holder: str, licence_url: str, levels_path: Path
) -> bytes:
    """The zipped hydrology inputs; ``day`` dates the entries and licence.

    WHY ``day`` from the caller: the bundle takes its date from the latest
    scene (no wall clock), so a publish always exports the same bytes.
    """
    files = {name: path.read_bytes() for name, path in _sources(levels_path).items()}
    stage_min, stage_max = _stage_range(files["stage_area_curve.csv"])
    files["README.txt"] = _readme(
        str(day.year), holder, licence_url, stage_min, stage_max
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, (day.year, day.month, day.day, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            # WHY: downloads are for others; the GSW tif is 0600 on disk.
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return buffer.getvalue()


def require_levels_match(scenes: list[dict[str, object]], rows: list[LevelRow]) -> None:
    """Refuse a level record that disagrees with a published ``level_m``.

    WHY: the zip ships the record smolf reads at export time; a record
    refreshed after the publish may add newer days, but every published
    level must still be the record's value on that date.
    """
    by_day = {row.date: row.level_m for row in rows}
    for scene in scenes:
        published = scene["level_m"]
        if published is None:
            continue
        day = date.fromisoformat(str(scene["date"]))
        level = by_day.get(day)
        if level is None or math.isnan(level):
            msg = f"the SIH level record has no level for {day}, a published scene"
            raise PublishRefused(msg)
        if round(level, _DECIMALS_LEVEL) != published:
            msg = (
                f"the SIH level record gives {level} m on {day}, but series.json "
                f"was published with {published} m"
            )
            raise PublishRefused(msg)
