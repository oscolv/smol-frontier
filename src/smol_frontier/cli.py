"""Typer CLI entry point (`smolf`)."""

import json
import math
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated

import numpy as np
import requests
import typer

from smol_frontier import __version__, paths
from smol_frontier.analysis import outputs as analysis_outputs
from smol_frontier.analysis.outbreak_2024 import AnalysisRefused
from smol_frontier.classify import pipeline
from smol_frontier.classify.geotiff import write_classified_geotiff
from smol_frontier.classify.masks import cloud_fraction, valid_fraction
from smol_frontier.config import settings
from smol_frontier.gate import (
    BASELINE_REFERENCE_CSV,
    REFERENCE_CSV,
    ComparedScene,
    GateTarget,
    RunMeta,
    gate_timestamp,
    ingest_with_fallback,
    load_reference,
    load_sample_targets,
    render_rows_table,
    render_summary,
    render_worst_table,
    run_gate,
    summarize,
    write_csv,
    write_markdown,
)
from smol_frontier.hydro.bed import correct_bed, load_day_masks
from smol_frontier.hydro.curve import build_curve
from smol_frontier.hydro.flood_map import FloodMapError, build_flood_map
from smol_frontier.hydro.levels import (
    LevelsError,
    StaleLevelsError,
    check_days_covered,
    last_day_with_level,
    load_levels,
    update_levels,
)
from smol_frontier.publish import ContractInvalid, PublishRefused, publish_run
from smol_frontier.publish.export import export_publish
from smol_frontier.publish.map_export import export_maps
from smol_frontier.publish.s1_viewer_export import export_s1_viewer
from smol_frontier.publish.viewer_export import export_viewer
from smol_frontier.quality import assess_quality
from smol_frontier.series import (
    EXTEND_START,
    CatalogUnavailable,
    FingerprintMismatch,
    build_run,
    new_run_id,
)
from smol_frontier.sources import opera
from smol_frontier.sources.radiometry import AnomalousProduct
from smol_frontier.sources.stac import (
    AllBackendsFailed,
    SceneMeta,
    UnresolvableTile,
    search_scenes,
)

app = typer.Typer(help="smol-frontier CLI.", no_args_is_help=True)
levels_app = typer.Typer(help="Reservoir water levels from the SIH record.")
app.add_typer(levels_app, name="levels")
hydro_app = typer.Typer(help="Hydrology inputs for the exposed-bed correction.")
app.add_typer(hydro_app, name="hydro")
gate_app = typer.Typer(help="Identity gate against the reference series.")
app.add_typer(gate_app, name="gate")
series_app = typer.Typer(help="Resumable hyacinth time series.")
app.add_typer(series_app, name="series")
export_app = typer.Typer(help="Downloadable files derived from a finished publish.")
app.add_typer(export_app, name="export")
analysis_app = typer.Typer(help="Research analyses of a finished publish.")
app.add_typer(analysis_app, name="analysis")


@app.callback()
def main() -> None:
    """smol-frontier CLI."""
    try:
        paths.check_data_dir()
    except paths.DataDirError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)


def _search_day(day: datetime, max_cloud: float) -> list[SceneMeta]:
    """Search one day; a catalog outage is one error line and exit 2 (retry later).

    An item whose MGRS tile cannot be resolved (UnresolvableTile) is one error line
    and exit 1: a retry would meet the same item.
    """
    try:
        return search_scenes(day.date(), day.date(), max_cloud)
    except AllBackendsFailed as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    except UnresolvableTile as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command()
def fetch(
    day: Annotated[
        datetime, typer.Argument(..., formats=["%Y-%m-%d"], help="Day (YYYY-MM-DD).")
    ],
    max_cloud: Annotated[
        float, typer.Option("--max-cloud", help="Max eo:cloud_cover.")
    ] = 100.0,
) -> None:
    """Download one day's scene into the local cache and print its stats."""
    scenes = _search_day(day, max_cloud)
    if not scenes:
        typer.echo(f"no scenes found for {day.date()}", err=True)
        raise typer.Exit(1)
    try:
        ing, note = ingest_with_fallback(scenes[0])
    except AnomalousProduct as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1)
    scl = ing.bands["SCL"]
    bands = {
        band: ing.reflectance(band)
        for band in ("B02", "B03", "B04", "B05", "B08", "B8A", "B11")
    }
    water = bands["B03"][(scl == 6) & ing.inside]
    median = f"{float(np.median(water)):.4f}" if water.size else "n/a"
    typer.echo(f"scene: {ing.scene.id}")
    if note:
        typer.echo(f"note: {note}")
    typer.echo(f"backend: {ing.scene.source}")
    typer.echo(f"baseline: {ing.scene.processing_baseline or 'unknown'}")
    typer.echo(f"offset: {ing.offset}")
    valid = valid_fraction(scl, bands=bands, inside=ing.inside)
    cloud = cloud_fraction(scl, bands["B02"], bands["B11"], bands["B04"], ing.inside)
    typer.echo(f"valid_fraction: {valid:.4f}")
    typer.echo(f"cloud_fraction: {cloud:.4f}")
    typer.echo(f"median_b03_water: {median}")


@app.command()
def classify(
    day: Annotated[
        datetime, typer.Argument(..., formats=["%Y-%m-%d"], help="Day (YYYY-MM-DD).")
    ],
) -> None:
    """Classify one day's scene, print the summary, write a GeoTIFF.

    Refuses (exit 2, nothing searched or written) a day newer than the last
    day with a level in the local SIH record, or any day when there is no
    local record: run `smolf levels update` first. A missing or NaN level
    inside the record still classifies, with NO CORRECTION.
    """
    try:
        check_days_covered([day.date()], last_day_with_level())
    except StaleLevelsError as exc:
        # Precondition refusal: nothing written, retry later (exit 2).
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    scenes = _search_day(day, 100.0)
    if not scenes:
        typer.echo(f"no scenes found for {day.date()}", err=True)
        raise typer.Exit(1)
    try:
        ing, note = ingest_with_fallback(scenes[0])
    except AnomalousProduct as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1)
    mirror, submerged = load_day_masks(
        day.date(), ing.transform, ing.crs, np.shape(ing.inside)
    )
    result = pipeline.classify(ing, mirror, submerged=submerged)
    ha = result.ha_per_class
    bed = correct_bed(result.class_map, ing.transform, ing.crs, day.date())
    out_dir = paths.outputs_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{ing.scene.id.replace('/', '_')}_classified.tif"
    write_classified_geotiff(path, result.class_map, ing.transform, ing.crs)
    nir_thr = "none" if result.nir_thr_used is None else f"{result.nir_thr_used:.4f}"
    typer.echo(f"scene: {result.scene_id}")
    if note:
        typer.echo(f"note: {note}")
    typer.echo(f"water_ha: {ha[settings.CLASS_WATER]:.2f}")
    typer.echo(f"dense_ha: {ha[settings.CLASS_DENSE_HYACINTH]:.2f}")
    typer.echo(f"interface_ha: {ha[settings.CLASS_INTERFACE]:.2f}")
    typer.echo(f"hyacinth_under_haze_ha: {result.hyacinth_under_haze_ha:.2f}")
    typer.echo(f"soil_ha: {ha[settings.CLASS_BARE_SOIL]:.2f}")
    if bed.applied:
        typer.echo(
            f"hyacinth_total_ha: {bed.hyacinth_corrected_ha:.2f} "
            f"(raw {result.hyacinth_total_ha:.2f})"
        )
        typer.echo(
            f"pct_reservoir: {bed.pct_corrected:.2f} (raw {result.pct_reservoir:.2f})"
        )
    else:
        typer.echo(f"hyacinth_total_ha: {result.hyacinth_total_ha:.2f}")
        typer.echo(f"pct_reservoir: {result.pct_reservoir:.2f}")
    typer.echo(f"reservoir_area_ha: {result.reservoir_area_ha:.2f}")
    typer.echo(f"valid_fraction: {result.valid_fraction:.4f}")
    typer.echo(f"cloud_fraction: {result.cloud_fraction:.4f}")
    typer.echo(f"gmm1_sep: {result.gmm1_sep:.4f}")
    typer.echo(f"gmm2_sep: {result.gmm2_sep:.4f}")
    typer.echo(f"nir_thr_used: {nir_thr}")
    typer.echo(f"nir_water_frac: {result.nir_water_frac:.4f}")
    typer.echo(f"n_rescued: {result.n_rescued}")
    typer.echo(f"n_substrate: {result.n_substrate}")
    quality = assess_quality(result)
    typer.echo(f"light: {quality.light}")
    typer.echo(f"degrading_flags: {','.join(quality.degrading_flags) or 'none'}")
    typer.echo(f"info_flags: {','.join(quality.info_flags) or 'none'}")
    typer.echo(f"regime: {quality.regime or 'clean'}")
    if not quality.publishable_pct:
        typer.echo("PERCENT NOT PUBLISHABLE")
    typer.echo("EXPOSED BED")
    if bed.applied:
        typer.echo(f"bed_level_m: {bed.level_m:.2f}")
        typer.echo(f"bed_margin_m: {bed.margin_m:.2f}")
        typer.echo(f"bed_expected_ha: {bed.expected_bed_ha:.2f}")
        typer.echo(f"bed_removed_ha: {bed.removed_ha:.2f}")
        typer.echo(f"bed_corrected_total_ha: {bed.hyacinth_corrected_ha:.2f}")
        typer.echo(f"bed_corrected_dense_ha: {bed.dense_corrected_ha:.2f}")
        typer.echo(f"bed_corrected_interface_ha: {bed.interface_corrected_ha:.2f}")
        typer.echo(f"bed_corrected_pct: {bed.pct_corrected:.2f}")
    else:
        typer.echo(f"NO CORRECTION: {bed.reason}")
    typer.echo(f"output: {path}")


@levels_app.command("update")
def levels_update(
    check: Annotated[
        bool, typer.Option("--check", help="Download and validate without writing.")
    ] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Accept level revisions over tolerance.")
    ] = False,
) -> None:
    """Refresh the local SIH water-level record."""
    try:
        report = update_levels(check=check, force=force)
    except LevelsError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1)
    typer.echo(f"days: {report.n_days}")
    typer.echo(f"first_day: {report.first_day}")
    typer.echo(f"last_day: {report.last_day}")
    typer.echo(f"last_day_with_level: {report.last_day_with_level or 'none'}")
    typer.echo(f"bytes: {report.n_bytes}")
    typer.echo(f"sha256: {report.sha256}")
    typer.echo(f"level_revisions: {report.level_revisions}")
    typer.echo(f"volume_revisions: {report.volume_revisions}")
    if check:
        typer.echo("check only: not written")
    else:
        typer.echo(f"output: {report.path}")


@levels_app.command("show")
def levels_show(
    day: Annotated[
        datetime, typer.Argument(..., formats=["%Y-%m-%d"], help="Day (YYYY-MM-DD).")
    ],
) -> None:
    """Print the SIH level for one exact day (no interpolation)."""
    if not paths.levels_read_path().exists():
        typer.echo("no local levels file; run `smolf levels update` first", err=True)
        raise typer.Exit(1)
    match = next((row for row in load_levels() if row.date == day.date()), None)
    if match is None or math.isnan(match.level_m):
        typer.echo(f"no level for {day.date()}", err=True)
        raise typer.Exit(1)
    volume = "n/a" if math.isnan(match.volume_hm3) else f"{match.volume_hm3}"
    typer.echo(f"date: {match.date}")
    typer.echo(f"level_m: {match.level_m:.2f}")
    typer.echo(f"volume_hm3: {volume}")


@hydro_app.command("curve")
def hydro_curve() -> None:
    """Build the stage–area curve from the SIH record and write it."""
    if not paths.levels_read_path().exists():
        typer.echo("no local levels file; run `smolf levels update` first", err=True)
        raise typer.Exit(1)
    report = build_curve()
    typer.echo(f"pairs: {report.n_pairs}")
    typer.echo(f"level_min: {report.level_min:.2f}")
    typer.echo(f"level_max: {report.level_max:.2f}")
    typer.echo(f"s_factor: {report.s_factor}")
    typer.echo(f"area_at_2018_km2: {report.area_at_2018_km2:.4f}")
    typer.echo(f"volume_at_2018_hm3: {report.volume_at_2018_hm3:.3f}")
    typer.echo(f"volume_at_2003_16_hm3: {report.volume_at_2003_16_hm3:.3f}")
    for stage, err in report.model_errors_km2.items():
        typer.echo(f"model_error_{stage}_km2: {err:.4f}")
    typer.echo(f"output: {report.csv_path}")


@hydro_app.command("flood-map")
def hydro_flood_map() -> None:
    """Build the per-pixel flood-stage map and write it."""
    try:
        report = build_flood_map()
    except FloodMapError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1)
    typer.echo(f"pixels: {report.n_pixels}")
    typer.echo(f"stage_min: {report.stage_min:.3f}")
    typer.echo(f"stage_max: {report.stage_max:.3f}")
    typer.echo(f"frac_at_h_min: {report.frac_at_h_min:.4f}")
    typer.echo(f"sink_fill_ha: {report.sink_fill_ha:.2f}")
    for stage, (map_ha, curve_ha) in report.controls.items():
        typer.echo(f"area_{stage:g}_map_ha: {map_ha:.2f} curve_ha: {curve_ha:.2f}")
    typer.echo(f"output: {report.tif_path}")


@gate_app.command("identity")
def gate_identity(
    all_: Annotated[
        bool,
        typer.Option("--all", help="Run every reference scene, not the sample."),
    ] = False,
    workers: Annotated[
        int, typer.Option("--workers", help="Concurrent scene fetches.")
    ] = 4,
    baseline: Annotated[
        bool,
        typer.Option(
            "--baseline",
            help="Haze rescue off, against the v2026-10-22 baseline reference.",
        ),
    ] = False,
) -> None:
    """Compare our raw pipeline against the author's reference series.

    Ingests each scene by exact Earth Search item id (falling back to the
    Planetary Computer scene of the same date and tile), runs classify() +
    quality light + regime WITHOUT the exposed-bed correction, and writes
    one CSV row per scene plus a markdown report under outputs/identity_gate/.
    A failed scene is logged and skipped, never fatal. Exits 1 unless the
    gate passes (median |Δ total| ≤ 10 ha AND p95 ≤ 25 ha, no failures).
    By default the haze rescue is on and the reference is v2026-11-19;
    --baseline turns the rescue off and uses the v2026-10-22 reference.
    """
    if workers < 1:
        typer.echo("error: --workers must be >= 1", err=True)
        raise typer.Exit(2)
    reference_path = BASELINE_REFERENCE_CSV if baseline else REFERENCE_CSV
    rescue = not baseline
    reference = load_reference(reference_path)
    targets: list[GateTarget]
    early_errors: list[ComparedScene] = []
    if all_:
        mode = "all"
        targets = [GateTarget(ref=row) for row in reference]
    else:
        mode = "sample"
        targets, early_errors = load_sample_targets(reference)
    total = len(targets) + len(early_errors)
    typer.echo(f"mode: {mode} ({total} scenes, {workers} workers)")
    typer.echo(
        f"reference: {reference_path.name}; haze rescue: {'on' if rescue else 'off'}"
    )
    done = 0

    def on_done(row: ComparedScene) -> None:
        nonlocal done
        done += 1
        if row.error:
            typer.echo(f"[{done}/{total}] {row.date} {row.item_id_requested} ERROR")
        else:
            fb = " fallback" if row.fallback else ""
            typer.echo(
                f"[{done}/{total}] {row.date} {row.item_id_requested}"
                f" {row.backend_used}{fb} Δtotal={row.delta_total_ha:+.2f}ha"
                f" light={row.ref_light}/{row.ours_light}"
                f" regime={row.ref_regime}/{row.ours_regime}"
            )

    start = time.perf_counter()
    rows = run_gate(targets, workers=workers, on_done=on_done, rescue=rescue)
    wall = time.perf_counter() - start
    rows = sorted([*rows, *early_errors], key=lambda r: (r.date, r.item_id_requested))
    summary = summarize(rows)
    stamp = gate_timestamp()
    csv_path = paths.gate_dir() / f"gate_{stamp}.csv"
    md_path = paths.gate_dir() / f"gate_{stamp}.md"
    write_csv(csv_path, rows)
    meta = RunMeta(
        timestamp=stamp,
        mode=mode,
        n_requested=total,
        workers=workers,
        wall_seconds=wall,
        reference=reference_path.name,
        rescue=rescue,
    )
    report = (
        render_summary(summary, meta)
        + "\n"
        + render_worst_table(rows)
        + "\n"
        + render_rows_table(rows)
    )
    write_markdown(md_path, report)
    typer.echo(f"csv: {csv_path}")
    typer.echo(f"report: {md_path}")
    typer.echo(render_summary(summary, meta))
    if all_:
        typer.echo(render_worst_table(rows))
    if not summary.passed:
        raise typer.Exit(1)


@series_app.command("build")
def series_build(
    extend: Annotated[
        bool,
        typer.Option(
            "--extend",
            help=(
                f"Also add Earth Search scenes from {EXTEND_START.isoformat()} "
                "on dates the reference lacks."
            ),
        ),
    ] = False,
    resume: Annotated[
        str | None,
        typer.Option("--resume", help="Resume an interrupted run id."),
    ] = None,
    workers: Annotated[int, typer.Option("--workers", help="Concurrent scenes.")] = 4,
) -> None:
    """Build the hyacinth time series into outputs/series/<run_id>/.

    Each scene runs classify() + quality light + regime + the exposed-bed
    correction. POOR scenes are skipped (kept in the manifest, out of
    series.csv); failed scenes never stop the run. A series is identified
    by the sha256 of its series.csv (in the manifest), not by date.
    """
    if workers < 1:
        typer.echo("error: --workers must be >= 1", err=True)
        raise typer.Exit(2)
    if extend and resume:
        typer.echo("error: --extend cannot be combined with --resume", err=True)
        raise typer.Exit(2)
    run_id = resume if resume else new_run_id()
    started = False

    def on_start(kind: str) -> None:
        # WHY here: the run id is announced only once its directory exists,
        #   so a refusal never names a run that was not created.
        nonlocal started
        started = True
        typer.echo(f"run: {run_id} ({kind})")

    def on_done(record: dict, done: int, total: int) -> None:
        status = record["status"]
        detail = ""
        if status == "ok":
            row = record["row"]
            assert isinstance(row, dict)
            detail = (
                f" raw={row['hyacinth_raw_ha']:.2f}ha"
                f" light={row['light']} regime={row['regime']}"
            )
        elif status == "skipped":
            detail = f" valid_frac={record['valid_frac']:.4f}"
        else:
            detail = f" {record['error']}"
        typer.echo(
            f"[{done}/{total}] {record['date']} {record['item_id_requested']}"
            f" {status}{detail}"
        )

    start = time.perf_counter()
    try:
        manifest = build_run(
            run_id=run_id,
            extend=extend,
            resume=bool(resume),
            workers=workers,
            command=sys.argv,
            on_start=on_start,
            on_done=on_done,
        )
    except (CatalogUnavailable, StaleLevelsError) as exc:
        # Precondition refusal: nothing written, retry later (exit 2).
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2)
    except FingerprintMismatch as exc:
        # WHY exit 1: code, config or the dirty flag changed since the run
        #   started, so retrying later cannot succeed; start a new run.
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1)
    except (FileNotFoundError, FileExistsError, RuntimeError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(1)
    except KeyboardInterrupt:
        if started:
            typer.echo(
                f"interrupted: resume with `smolf series build --resume {run_id}`",
                err=True,
            )
        else:
            typer.echo("interrupted before the run started; nothing written", err=True)
        raise typer.Exit(130)
    wall = time.perf_counter() - start
    counts = manifest["counts"]
    assert isinstance(counts, dict)
    typer.echo(f"run_dir: {paths.series_dir() / run_id}")
    typer.echo(f"series_csv: {paths.series_dir() / run_id / 'series.csv'}")
    typer.echo(f"series_sha256: {manifest['series_sha256']}")
    typer.echo(
        f"counts: requested={counts['requested']} ok={counts['ok']}"
        f" skipped={counts['skipped']} errors={counts['errors']}"
    )
    typer.echo(f"wall: {time.strftime('%H:%M:%S', time.gmtime(wall))}")


def _one_line(exc: Exception) -> str:
    """Collapse whitespace so an exception message prints as one stderr line."""
    return " ".join(str(exc).split())


@app.command("publish")
def publish(
    run: Annotated[
        str | None,
        typer.Option("--run", help="Run id to publish."),
    ] = None,
    latest: Annotated[
        bool,
        typer.Option("--latest", help="Publish the newest complete run instead."),
    ] = False,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Output directory (default: outputs/publish)."),
    ] = None,
) -> None:
    """Publish the versioned data contract (JSON + latest map) from one run.

    Name the run with --run <run_id>, or pass --latest for the newest complete
    run; with neither (or both) it exits 2 before reading anything.
    Refuses (exit 2) incomplete or dirty runs, runs with no scene that has
    figures, and a latest scene whose re-classified map disagrees with the
    run (cache, flood-stage map, hectares), and an --out directory that is
    not a previous publish; an output failing its own schema or the raster
    guard is a bug (exit 1). The output directory is replaced atomically; on
    any failure the previous contract is never lost, though publish's own
    leftovers (stale staging, restorable or superseded previous dirs) may be
    cleaned up first.
    """
    # WHY explicit: the newest complete run is not always the one meant (a
    #   later test or reference-only run wins by id), so the caller names it.
    if run is not None and latest:
        typer.echo("error: pass either --run or --latest, not both", err=True)
        raise typer.Exit(2)
    if run is None and not latest:
        typer.echo("error: pass --run <run_id> or --latest", err=True)
        raise typer.Exit(2)
    try:
        out_dir = publish_run(run_id=run, out_dir=out)
    except PublishRefused as exc:
        # WHY collapsed: a refusal may embed a multi-line exception; stderr gets one line.
        typer.echo(f"refused: {_one_line(exc)}", err=True)
        raise typer.Exit(2)
    except ContractInvalid as exc:
        typer.echo(f"error: {_one_line(exc)}", err=True)
        raise typer.Exit(1)
    typer.echo(f"published: {out_dir / 'latest.json'}")


@export_app.command("series-csv")
def export_series_csv(
    from_dir: Annotated[
        Path | None,
        typer.Option(
            "--from", help="Publish directory to read (default: outputs/publish)."
        ),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Output directory (default: outputs/downloads)."),
    ] = None,
) -> None:
    """Write a finished publish's download bundle into one folder.

    series.csv (one row per series.json scene), series_monthly.csv (the
    monthly medians), README.txt (licence, citation, sources, provenance,
    column dictionary), LEEME.txt (the same in Spanish),
    reservoir_outline.zip (the reservoir polygon as a shapefile),
    hydro_inputs.zip (the committed hydrology inputs and the SIH level
    record as is), series_s1.csv (only when the data directory holds a
    complete Sentinel-1 series run that passes its checks; otherwise it is
    left out with a warning) and SHA256SUMS (for `sha256sum -c`).

    Reads the published contract, the committed AOI polygon (which must
    give latest.json's reservoir area), the committed data/hydro inputs and
    the SIH level record (the refreshed copy when it exists): publish.json
    must validate, series.json and latest.json must hash to their
    publish.json entries, pass their schemas and belong to the same run, and
    the level record must give every published scene its published level.
    Refuses (exit 2) any failure, an --out that is a file or inside the
    publish directory, and an --out holding files the export does not own;
    a refusal writes nothing. The output directory is replaced atomically
    and the same publish gives byte-identical files.
    """
    try:
        out_dir = export_publish(from_dir=from_dir, out_dir=out)
    except PublishRefused as exc:
        typer.echo(f"refused: {_one_line(exc)}", err=True)
        raise typer.Exit(2)
    typer.echo(f"exported: {out_dir}")


@export_app.command("maps")
def export_maps_command(
    from_dir: Annotated[
        Path | None,
        typer.Option(
            "--from", help="Publish directory to read (default: outputs/publish)."
        ),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Output directory (default: outputs/maps)."),
    ] = None,
) -> None:
    """Write one classified GeoTIFF per scene of a finished publish.

    <date>_<item_id>.tif (classes 0-5, the published map's format) for every
    scene with figures in series.json, index.csv (scene, sha256, bytes,
    run_id, series_sha256, series.json sha256, map_key, smolf_version,
    config_hash), README.txt and SHA256SUMS.

    Verifies the publish like `export series-csv`, then keeps each map of
    the previous export whose map_key, smolf version and config hash are
    unchanged (whatever run it came from) and rebuilds the rest from the
    run behind the publish and the scene cache (a missing scene is
    re-ingested by its exact item id). Refuses (exit 2) a missing or
    incomplete run, a run that is not the publish's series, any map that
    disagrees with the run or with series.json, and an --out holding files
    the export does not own; a refusal writes nothing. The output directory
    is replaced atomically.
    """
    try:
        out_dir = export_maps(from_dir=from_dir, out_dir=out)
    except PublishRefused as exc:
        typer.echo(f"refused: {_one_line(exc)}", err=True)
        raise typer.Exit(2)
    typer.echo(f"exported: {out_dir}")


@export_app.command("viewer")
def export_viewer_command(
    from_dir: Annotated[
        Path | None,
        typer.Option(
            "--from", help="Publish directory to read (default: outputs/publish)."
        ),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Output directory (default: outputs/viewer)."),
    ] = None,
) -> None:
    """Write the per-date viewer archive of a finished publish.

    One <date>_<item_id>/ folder per scene with figures in series.json
    (photo.webp, classified.webp, figures.json with per-class hectares and
    wet biomass), index.json (run_id, series_sha256, sha256 of every file),
    README.txt and SHA256SUMS.

    Verifies the publish and rebuilds each scene like `export maps`; the
    photo is read from the item's COGs (network). Folders of the previous
    export (any run, same smolf version and config) that still verify are
    reused: kept when their map key and figures are unchanged, else the map
    is rebuilt and the photo kept when its item, backend, bounds and
    reservoir polygon match.
    Refuses (exit 2) like `export maps`, and on any image that does not
    decode to its classes; a refusal writes nothing. The output directory
    is replaced atomically. Progress goes to stderr, one line per scene.
    """
    try:
        out_dir = export_viewer(
            from_dir=from_dir,
            out_dir=out,
            progress=lambda line: typer.echo(line, err=True),
        )
    except PublishRefused as exc:
        typer.echo(f"refused: {_one_line(exc)}", err=True)
        raise typer.Exit(2)
    typer.echo(f"exported: {out_dir}")


@export_app.command("s1-viewer")
def export_s1_viewer_command(
    run: Annotated[
        Path | None,
        typer.Option(
            "--run",
            help="S1 run directory (default: the newest catalogue run, else reference).",
        ),
    ] = None,
    from_dir: Annotated[
        Path | None,
        typer.Option(
            "--from",
            help="Optical publish directory to read (default: outputs/publish).",
        ),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Output directory (default: outputs/s1/viewer)."),
    ] = None,
    workers: Annotated[int, typer.Option("--workers", min=1)] = 4,
) -> None:
    """Write the Sentinel-1 per-date viewer archive (digital twin only).

    One <date>_<item_id>/ folder per official pass (DESC with data) of the
    S1 run: classified.webp (lossless, EPSG:3857) and figures.json (the
    row's figures and flags, optical_good_same_day from the optical
    publish, effective_resolution_m 30), plus index.json, README.txt and
    SHA256SUMS. ASC passes never get a folder; no backscatter image.
    index.json and figures.json follow the s1_viewer_index and
    s1_viewer_figures schemas. Maps are rebuilt from the S1 cache; a
    previous export's map (same smolf version and configs) is kept when
    its map key matches. Refuses (exit 2) without a complete S1 run or a
    verified optical publish, on a cache or map that disagrees with the
    run, and on an --out holding files the export does not own; a refusal
    writes nothing. Progress goes to stderr, one line per pass.
    """
    from smol_frontier.s1.maps import S1MapRefused
    from smol_frontier.s1.series import S1RunRefused

    try:
        out_dir = export_s1_viewer(
            run_dir=run,
            optical_dir=from_dir,
            out_dir=out,
            workers=workers,
            progress=lambda line: typer.echo(line, err=True),
        )
    except (PublishRefused, S1RunRefused, S1MapRefused) as exc:
        typer.echo(f"refused: {_one_line(exc)}", err=True)
        raise typer.Exit(2)
    typer.echo(f"exported: {out_dir}")


@analysis_app.command("logistic")
def analysis_logistic(
    run: Annotated[
        str | None,
        typer.Option("--run", help="Run id the publish must be (default: any)."),
    ] = None,
    from_dir: Annotated[
        Path | None,
        typer.Option(
            "--from", help="Publish directory to read (default: outputs/publish)."
        ),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            help="Output directory (default: outputs/analysis/logistic_2024).",
        ),
    ] = None,
) -> None:
    """Fit the logistic growth of the 2024 outbreak from a finished publish.

    Fits A(t) = K / (1 + ((K - A0)/A0) exp(-r t)) to hyacinth_corrected_ha
    of the FULL scenes from 2024-07-29 to 2025-01-15, and writes
    logistic.json (r, K, A0, profile intervals, fit quality, forward check,
    diagnostics), models.csv, robustness.csv, profiles.csv, band.csv
    (bootstrap band), the figures as EPS, TIFF and PDF in English and Spanish
    (*_es), README.txt and SHA256SUMS.

    Verifies the publish like `export series-csv`. Exit codes: 0 written;
    2 the publish cannot be verified, --run is not its run, or --out is a
    file, inside the publish directory or holds files the analysis does not
    own; 3 too few scenes (in the window or around the forward cut) or a
    non-positive area; 4 a required fit did not converge or sits on a
    bound; 5 matplotlib missing (uv sync --extra figures). A refusal writes
    nothing. The output directory is replaced atomically. The same publish
    on the same platform with the locked environment (uv.lock) gives
    byte-identical files; on another platform the rounded values are
    expected to match, but figure bytes and band percentiles may differ.
    """
    try:
        out_dir = analysis_outputs.analyse_publish(
            from_dir=from_dir, out_dir=out, run_id=run
        )
    except PublishRefused as exc:
        typer.echo(f"refused: {_one_line(exc)}", err=True)
        raise typer.Exit(2)
    except AnalysisRefused as exc:
        typer.echo(f"refused: {_one_line(exc)}", err=True)
        raise typer.Exit(exc.exit_code)
    typer.echo(f"analysed: {out_dir}")


s1_app = typer.Typer(
    help="Sentinel-1 (OPERA RTC-S1) path for the digital twin; see docs/decisions.md 25."
)
app.add_typer(s1_app, name="s1")


def _s1_catalog_path() -> Path:
    return paths.s1_dir() / "catalog.csv"


@s1_app.command("catalog")
def s1_catalog(
    start: Annotated[datetime, typer.Option("--start", formats=["%Y-%m-%d"])],
    end: Annotated[datetime, typer.Option("--end", formats=["%Y-%m-%d"])],
) -> None:
    """List the OPERA passes over the reservoir from NASA CMR.

    Adds the passes found between --start and --end to
    outputs/s1/catalog.csv (one row per pass: UTC date, time, orbit, track,
    item id, platform and its granules). A pass already catalogued keeps
    its row, so a later or narrower run never drops or re-keys a pass;
    delete the file to rebuild it. Only CMR is contacted. Exit 1 if CMR
    cannot be reached.
    """
    try:
        passes = opera.search_passes(start.date(), end.date())
    except requests.RequestException as exc:
        typer.echo(f"error: CMR unreachable: {_one_line(exc)}", err=True)
        raise typer.Exit(1)
    path = _s1_catalog_path()
    existing = opera.read_catalog(path) if path.exists() else []
    catalogue = opera.merge_catalog(existing, passes)
    opera.write_catalog(catalogue, path)
    by_orbit = {o: sum(p.orbit == o for p in catalogue) for o in ("DESC", "ASC")}
    typer.echo(
        f"catalog: {len(passes)} passes found, {len(catalogue) - len(existing)} "
        f"new; {len(catalogue)} catalogued (DESC {by_orbit['DESC']}, "
        f"ASC {by_orbit['ASC']}) -> {path}"
    )


@s1_app.command("fetch")
def s1_fetch(
    workers: Annotated[
        int, typer.Option("--workers", min=1, help="Parallel pass downloads.")
    ] = 4,
) -> None:
    """Cache every catalogued pass that is not cached yet.

    Reads outputs/s1/catalog.csv (run 's1 catalog' first) and stores one
    npz per pass under cache/s1/passes/ with its granules; needs NASA
    Earthdata credentials in ~/.netrc. A cached pass that lacks a burst the
    catalogue lists, or whose npz is unreadable, is read again; a foreign
    npz is reported, not overwritten. A pass whose bursts CMR no longer
    lists in full is not cached and is reported. Exit 1 if any pass failed.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    catalog = _s1_catalog_path()
    if not catalog.exists():
        typer.echo(
            f"error: no catalogue at {catalog}; run 'smolf s1 catalog'", err=True
        )
        raise typer.Exit(1)
    passes = opera.read_catalog(catalog)
    todo = [p for p in passes if not opera.is_cached(p)]
    typer.echo(f"fetch: {len(passes) - len(todo)} cached, {len(todo)} to read")
    failed = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(opera.ensure_pass, p): p for p in todo}
        try:
            for done, future in enumerate(as_completed(futures), start=1):
                s1_pass = futures[future]
                try:
                    bands = future.result()
                except Exception as exc:  # noqa: BLE001 - report every pass, keep going
                    failed += 1
                    typer.echo(
                        f"[{done}/{len(todo)}] {s1_pass.item_id} "
                        f"FAILED: {_one_line(exc)}"
                    )
                    continue
                typer.echo(
                    f"[{done}/{len(todo)}] {s1_pass.item_id} "
                    f"{opera.content_sha256(bands)[:12]}"
                )
        except BaseException:
            # WHY: on Ctrl-C drop the queued passes; leaving the with-block
            #   would otherwise read every one of them before exiting.
            pool.shutdown(wait=False, cancel_futures=True)
            raise
    if failed:
        typer.echo(f"error: {failed} passes failed", err=True)
        raise typer.Exit(1)


@s1_app.command("classify")
def s1_classify(
    item_id: Annotated[
        str, typer.Argument(help="Pass id, e.g. S1B_T041_20210510T123332.")
    ],
) -> None:
    """Classify one OPERA pass and correct it for exposed bed.

    The pass comes from outputs/s1/catalog.csv, whose granules name the
    bursts it needs: it is read from the S1 cache, or from ASF with the
    Earthdata ~/.netrc when absent or lacking a catalogued burst, then
    cached. A pass not in the catalogue is classified only from the cache.
    Refuses (exit 2, nothing read) a pass after the last day of the local
    SIH record: run 'smolf levels update' first. Exit 1 for an invalid or
    unknown pass id and for a failed read.
    """
    from rasterio.errors import RasterioError

    from smol_frontier.classify import s1 as s1_classify_mod

    try:
        s1_pass = opera.S1Pass.from_item_id(item_id)
    except ValueError as exc:
        typer.echo(f"error: {_one_line(exc)}", err=True)
        raise typer.Exit(1)
    try:
        check_days_covered([s1_pass.date], last_day_with_level())
    except StaleLevelsError as exc:
        # Precondition refusal: nothing read or written, retry later (exit 2).
        typer.echo(f"error: {_one_line(exc)}", err=True)
        raise typer.Exit(2) from exc
    catalog = _s1_catalog_path()
    try:
        catalogued = opera.read_catalog(catalog) if catalog.exists() else []
        known = next((p for p in catalogued if p.item_id == item_id), None)
        if known is not None:
            # WHY: the catalogue's granules let ensure_pass re-read a cache
            #   that lacks a burst and refuse an incomplete read.
            s1_pass = known
            bands = opera.ensure_pass(s1_pass)
        else:
            bands = opera.load_pass(item_id)
        result = (
            None if bands is None else s1_classify_mod.classify_pass(s1_pass, bands)
        )
    except (
        requests.RequestException,
        OSError,
        ValueError,
        RasterioError,
        opera.IncompletePass,
        opera.ForeignCache,
    ) as exc:
        typer.echo(f"error: {item_id}: {_one_line(exc)}", err=True)
        raise typer.Exit(1)
    if bands is None or result is None:  # not catalogued, not cached
        typer.echo(
            f"error: {item_id} is neither in {catalog} nor cached; run "
            "'smolf s1 catalog' over its date",
            err=True,
        )
        raise typer.Exit(1)
    raw, bed = result.raw, result.bed
    typer.echo(f"pass: {s1_pass.item_id} ({s1_pass.orbit}, {s1_pass.date})")
    typer.echo(f"sha256: {opera.content_sha256(bands)}")
    typer.echo(
        f"method: {raw.method}; threshold: {raw.threshold_db} dB; regime: {result.regime}"
    )
    typer.echo(
        f"hyacinth raw: {raw.hyacinth_ha:.2f} ha; valid fraction {raw.valid_frac:.3f}"
    )
    if bed.applied:
        typer.echo(
            f"hyacinth corrected: {bed.hyacinth_corrected_ha:.2f} ha "
            f"(level {bed.level_m:.2f} m, expected bed {bed.expected_bed_ha:.2f} ha)"
        )
    else:
        typer.echo(f"bed correction not applied: {bed.reason}")
    if result.alt_hyacinth_ha is not None:
        typer.echo(
            f"raw with the other regime's threshold: {result.alt_hyacinth_ha:.2f} ha"
        )
    typer.echo(
        f"official_use: {result.official_use}; flags: {'|'.join(result.flags) or '-'}"
    )


s1_series_app = typer.Typer(help="Sentinel-1 series runs (outside the contract).")
s1_app.add_typer(s1_series_app, name="series")


@s1_series_app.command("build")
def s1_series_build(
    reference: Annotated[
        bool,
        typer.Option(
            "--reference",
            help="Build the reference's 911 passes instead of the catalogue.",
        ),
    ] = False,
    resume: Annotated[
        str | None, typer.Option("--resume", help="Run id to continue.")
    ] = None,
    workers: Annotated[int, typer.Option("--workers", min=1)] = 4,
) -> None:
    """Classify the catalogued (or reference) passes from the S1 cache.

    Writes outputs/s1/series/<run_id>/ with series_s1.csv, manifest.json
    and one record per pass. Never downloads: run 's1 fetch' first.
    Refuses with exit 2 when the SIH record is stale and with exit 1 when
    passes are missing from the cache or a resume does not match; exit 1
    when any pass failed (the run stays incomplete and can be resumed).
    """
    from smol_frontier.s1 import gate as s1_gate
    from smol_frontier.s1 import series as s1_series

    if reference:
        passes = [
            opera.S1Pass.from_item_id(i, granules=tuple(r["granules"].split(";")))
            for i, r in s1_gate.load_reference().items()
        ]
    else:
        catalog = _s1_catalog_path()
        if not catalog.exists():
            typer.echo(
                f"error: no catalogue at {catalog}; run 'smolf s1 catalog'", err=True
            )
            raise typer.Exit(1)
        passes = opera.read_catalog(catalog)
    try:
        run_dir = s1_series.build_s1_run(
            passes,
            run_id=resume,
            resume=resume is not None,
            workers=workers,
            progress=typer.echo,
            source=s1_series.SOURCE_REFERENCE
            if reference
            else s1_series.SOURCE_CATALOGUE,
        )
    except StaleLevelsError as exc:
        typer.echo(f"refused: {_one_line(exc)}", err=True)
        raise typer.Exit(2)
    except (s1_series.S1RunRefused, RuntimeError) as exc:
        # RuntimeError: git is unavailable for the code fingerprint.
        typer.echo(f"error: {_one_line(exc)}", err=True)
        raise typer.Exit(1)
    manifest = json.loads((run_dir / s1_series.MANIFEST).read_text())
    typer.echo(f"run: {run_dir} ({manifest['status']})")
    if manifest["status"] != "complete":
        raise typer.Exit(1)
    typer.echo(
        f"series_sha256: {manifest['series_sha256']}; passes {manifest['counts']}"
    )


@s1_app.command("derive")
def s1_derive(
    run: Annotated[
        Path | None,
        typer.Option(
            "--run",
            help="S1 run directory (default: the newest catalogue run, else reference).",
        ),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Output directory (default: outputs/s1/derived)."),
    ] = None,
    workers: Annotated[int, typer.Option("--workers", min=1)] = 4,
) -> None:
    """Write the DESC medians and the presence heatmap of an S1 run.

    Over the official-orbit passes with data, the bed correction applied
    and full coverage: desc_annual.csv and desc_monthly.csv (n, median,
    p25, p75 of the corrected hectares and percent), presence_frequency.tif
    and .png (share of valid passes with hyacinth; 30 m effective
    resolution), README.txt and SHA256SUMS. The maps are rebuilt from the
    S1 cache. Refuses (exit 2) without a complete run or on a cache that
    disagrees with it; a refusal writes nothing.
    """
    from smol_frontier.s1 import derived
    from smol_frontier.s1.maps import S1MapRefused
    from smol_frontier.s1.series import S1RunRefused

    try:
        out_dir = derived.derive(
            run_dir=run,
            out_dir=out,
            workers=workers,
            progress=lambda line: typer.echo(line, err=True),
        )
    except (PublishRefused, S1RunRefused, S1MapRefused) as exc:
        typer.echo(f"refused: {_one_line(exc)}", err=True)
        raise typer.Exit(2)
    typer.echo(f"derived: {out_dir}")


@gate_app.command("s1-identity")
def gate_s1_identity(
    run: Annotated[
        Path | None,
        typer.Option(
            "--run", help="S1 run directory (default: the newest reference build)."
        ),
    ] = None,
) -> None:
    """Compare an S1 series with the author's reference (911 passes).

    Fails (exit 1) on any pass missing or different in raw hectares,
    threshold, alternative-regime hectares, official use, flags, granules
    or sha256; reports the corrected-hectare differences without failing.
    Writes the report to outputs/identity_gate/.
    """
    from smol_frontier.s1 import gate as s1_gate
    from smol_frontier.s1 import series as s1_series

    run_dir = run or s1_series.latest_run_dir(source=s1_series.SOURCE_REFERENCE)
    if run_dir is None or not s1_series.is_complete(run_dir):
        typer.echo(
            "error: no complete S1 run; run 'smolf s1 series build --reference'",
            err=True,
        )
        raise typer.Exit(1)
    csv_path = run_dir / s1_series.SERIES_CSV
    result = s1_gate.compare(csv_path, s1_gate.load_reference())
    report = s1_gate.render(result, csv_path, s1_series.sha256_file(csv_path))
    out = paths.gate_dir() / f"s1_identity_{gate_timestamp()}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    typer.echo(report)
    typer.echo(f"report: {out}")
    if not result.passed:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
