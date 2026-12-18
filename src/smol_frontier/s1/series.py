"""Sentinel-1 series: one row per OPERA pass, built from the S1 cache.

smolf s1 series build classifies every requested pass (the catalogue, or
the reference's pass list) from the cache, never from the network, and
writes a run directory: one JSON record per pass (so a run can resume),
series_s1.csv and manifest.json. A series is identified by its CSV
sha256, as the optical one. Outside the public contract
(docs/decisions.md 25).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

from smol_frontier import __version__, paths
from smol_frontier.aoi import reservoir_area_ha
from smol_frontier.classify import s1 as s1c
from smol_frontier.config import s1_settings
from smol_frontier.hydro.levels import check_days_covered, last_day_with_level
from smol_frontier.series import (
    config_hash,
    current_fingerprint,
    input_hashes,
    new_run_id,
    sha256_file,
    utc_now,
)
from smol_frontier.sources import opera
from smol_frontier.sources.opera import S1Pass

__all__ = [
    "COLUMNS",
    "SERIES_CSV",
    "S1RunRefused",
    "build_s1_run",
    "is_complete",
    "latest_run_dir",
    "pass_row",
    "product_run_dir",
    "read_run",
    "run_source",
    "s1_config_hash",
]

SERIES_CSV = "series_s1.csv"
SOURCE_CATALOGUE = "catalogue"
SOURCE_REFERENCE = "reference"
MANIFEST = "manifest.json"

COLUMNS = (
    "date",
    "datetime_utc",
    "orbit",
    "item_id",
    "hyacinth_raw_ha",
    "pct_valid_raw",
    "pct_reservoir_raw",
    "n_valid",
    "valid_frac",
    "method",
    "rule",
    "threshold_db",
    "gmm_separability",
    "mmu_removed_px",
    "mean_vh_db",
    "mean_vv_db",
    "ratio_sep",
    "ratio_hyacinth_p50",
    "ratio_water_p90",
    "level_regime",
    "alt_hyacinth_raw_ha",
    "bed_applied",
    "bed_reason",
    "level_m",
    "margin_m",
    "expected_bed_ha",
    "removed_ha",
    "hyacinth_corrected_ha",
    "pct_reservoir_corrected",
    "bed_regime",
    "flags",
    "official_use",
    "granules",
    "sha256",
)


class S1RunRefused(Exception):
    """The run cannot start or resume (missing passes, other settings)."""


def s1_config_hash() -> str:
    """sha256 of the S1 settings and the rule label (canonical JSON)."""
    dump = {"rule": s1c.RULE, **asdict(s1_settings)}
    text = json.dumps(dump, sort_keys=True, separators=(",", ":"), default=list)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _passes_sha256(passes: Iterable[S1Pass]) -> str:
    """sha256 of the requested passes (item id and granules), order-free."""
    text = "\n".join(sorted(f"{p.item_id}|{';'.join(p.granules)}" for p in passes))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _num(value: float | None, digits: int) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


def pass_row(result: s1c.S1PassResult, bands: opera.PassBands) -> dict[str, object]:
    """The series row of one classified pass (pure)."""
    p, raw, bed = result.s1_pass, result.raw, result.bed
    reservoir = reservoir_area_ha()
    corrected = bed.hyacinth_corrected_ha if bed.applied else None
    return {
        "date": p.date.isoformat(),
        "datetime_utc": p.datetime_utc.isoformat(),
        "orbit": p.orbit,
        "item_id": p.item_id,
        "hyacinth_raw_ha": round(raw.hyacinth_ha, 2),
        "pct_valid_raw": round(raw.pct_valid, 1),
        "pct_reservoir_raw": round(raw.hyacinth_ha / reservoir * 100.0, 2),
        "n_valid": raw.n_valid,
        "valid_frac": _num(raw.valid_frac, 3),
        "method": raw.method,
        "rule": s1c.RULE,
        "threshold_db": raw.threshold_db,
        "gmm_separability": _num(raw.gmm_separability, 3),
        "mmu_removed_px": raw.mmu_removed_px,
        "mean_vh_db": _num(raw.mean_vh_db, 2),
        "mean_vv_db": _num(raw.mean_vv_db, 2),
        "ratio_sep": _num(raw.ratio_sep, 3),
        "ratio_hyacinth_p50": _num(raw.ratio_hyacinth_p50, 2),
        "ratio_water_p90": _num(raw.ratio_water_p90, 2),
        "level_regime": result.regime,
        "alt_hyacinth_raw_ha": _num(result.alt_hyacinth_ha, 2),
        "bed_applied": bed.applied,
        "bed_reason": bed.reason,
        "level_m": _num(bed.level_m, 2),
        "margin_m": _num(bed.margin_m, 2),
        "expected_bed_ha": _num(bed.expected_bed_ha, 2),
        "removed_ha": _num(bed.removed_ha, 2),
        "hyacinth_corrected_ha": _num(corrected, 2),
        "pct_reservoir_corrected": None
        if corrected is None
        else round(corrected / reservoir * 100.0, 2),
        "bed_regime": result.bed_regime,
        "flags": "|".join(result.flags),
        "official_use": result.official_use,
        "granules": ";".join(bands.granules),
        "sha256": opera.content_sha256(bands),
    }


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _csv_bytes(rows: Iterable[dict[str, object]]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in rows:
        writer.writerow([_cell(row[c]) for c in COLUMNS])
    return out.getvalue().encode("utf-8")


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _process(s1_pass: S1Pass) -> dict[str, object]:
    bands = opera.load_pass(s1_pass.item_id)
    if bands is None:
        raise S1RunRefused(f"{s1_pass.item_id} is not in the S1 cache")
    missing = opera.missing_bursts(bands, s1_pass.granules)
    if missing:
        raise S1RunRefused(
            f"{s1_pass.item_id}: cached pass lacks bursts {', '.join(missing)}"
        )
    return pass_row(s1c.classify_pass(s1_pass, bands), bands)


def is_complete(run_dir: Path) -> bool:
    """True when the run's manifest says complete and its series CSV exists.

    WHY False on a missing or unreadable manifest: latest_run_dir scans
    every run, so one damaged run must not hide the others (or crash the
    products and the bundle that look for the newest).
    """
    try:
        manifest = json.loads((run_dir / MANIFEST).read_text())
        return manifest["status"] == "complete" and (run_dir / SERIES_CSV).exists()
    except (OSError, ValueError, KeyError, TypeError):
        return False


def read_run(run_dir: Path) -> tuple[dict[str, object], list[dict[str, object]]]:
    """(manifest, rows) of a complete run, rows typed and in CSV order.

    Refuses an incomplete run and a series_s1.csv that no longer hashes to
    its manifest, so every reader works on the identified series.
    """
    csv_path = run_dir / SERIES_CSV
    # WHY: a damaged run, or one copied without its pass records, is a
    #   refusal for every reader (exit 2), never a traceback.
    try:
        if not is_complete(run_dir):
            raise S1RunRefused(f"{run_dir} is not a complete S1 run")
        manifest = json.loads((run_dir / MANIFEST).read_text())
        if sha256_file(csv_path) != manifest["series_sha256"]:
            raise S1RunRefused(f"{csv_path} does not hash to its manifest")
        with csv_path.open(newline="", encoding="utf-8") as handle:
            ids = [line["item_id"] for line in csv.DictReader(handle)]
        records = run_dir / "passes"
        rows = [
            json.loads((records / f"{item_id}.json").read_text()) for item_id in ids
        ]
        data = csv_path.read_bytes()
        if _csv_bytes(rows) != data:
            raise S1RunRefused(f"the pass records of {run_dir} differ from its CSV")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise S1RunRefused(f"{run_dir} cannot be read: {exc}") from exc
    return manifest, rows


def run_source(run_dir: Path) -> str:
    """ "catalogue" or "reference": what the run was built from.

    Runs written before the field existed were reference builds.
    """
    manifest = json.loads((run_dir / MANIFEST).read_text())
    return str(manifest.get("source", SOURCE_REFERENCE))


def latest_run_dir(root: Path | None = None, source: str | None = None) -> Path | None:
    """The newest complete S1 run directory (of one source), or None."""
    base = root or paths.s1_dir() / "series"
    if not base.exists():
        return None
    done = [
        d
        for d in sorted(base.iterdir())
        if is_complete(d) and (source is None or run_source(d) == source)
    ]
    return done[-1] if done else None


def product_run_dir(root: Path | None = None) -> Path | None:
    """The run the products (derive, viewer, downloads) read by default.

    WHY: a reference build exists to re-gate; rebuilding it must not swap
    the served series for the frozen 911 passes. The newest catalogue run
    wins; the newest reference run serves only while no catalogue run
    exists (the catalogue cannot be fetched).
    """
    return latest_run_dir(root, SOURCE_CATALOGUE) or latest_run_dir(
        root, SOURCE_REFERENCE
    )


def build_s1_run(
    passes: list[S1Pass],
    *,
    run_id: str | None = None,
    resume: bool = False,
    workers: int = 4,
    output_root: Path | None = None,
    progress: Callable[[str], None] | None = None,
    process_fn: Callable[[S1Pass], dict[str, object]] = _process,
    source: str = SOURCE_CATALOGUE,
) -> Path:
    """Classify every pass into a run directory; returns it.

    Refuses before any work: days after the local SIH record
    (StaleLevelsError), passes missing from the S1 cache, and a resume
    whose code (git commit, dirty flag), settings (S1 and the optical ones
    the bed correction reads), hydrology inputs or requested passes differ
    from the run's. A pass
    that fails mid-run is recorded as an error and leaves the run
    "incomplete" (no CSV).
    """
    check_days_covered([p.date for p in passes], last_day_with_level())
    absent = [p.item_id for p in passes if not opera.cache_path(p.item_id).exists()]
    if absent and process_fn is _process:
        shown = ", ".join(absent[:5]) + (" ..." if len(absent) > 5 else "")
        raise S1RunRefused(
            f"{len(absent)} passes are not cached ({shown}); run 'smolf s1 fetch'"
        )
    root = output_root or paths.s1_dir() / "series"
    run_id = run_id or new_run_id()
    run_dir = root / run_id
    records_dir = run_dir / "passes"
    # WHY git_commit and dirty: the classifier's code (classify/s1.py,
    #   sources/opera.py, hydro/bed.py) moves the rows between releases too; a
    #   resume across a code change would mix records of two classifiers, as
    #   the optical series refuses (current_fingerprint).
    # WHY config_hash: correct_bed reads optical Settings (the cushion model,
    #   the class codes), so they shape the corrected hectares and flags too.
    # WHY passes_sha256: records are keyed by item id only; a resume over
    #   another pass list (catalogue vs reference, grown bursts) would mix.
    code = current_fingerprint()
    fingerprint = {
        "smolf_version": __version__,
        "git_commit": code["git_commit"],
        "dirty": code["dirty"],
        "s1_config_hash": s1_config_hash(),
        "config_hash": config_hash(),
        "inputs": input_hashes(),
        "passes_sha256": _passes_sha256(passes),
    }
    manifest_path = run_dir / MANIFEST
    if resume:
        if not manifest_path.exists():
            raise S1RunRefused(f"no run {run_id} to resume under {root}")
        previous = json.loads(manifest_path.read_text())
        differ = sorted(
            k for k in fingerprint if previous["fingerprint"].get(k) != fingerprint[k]
        )
        if differ:
            raise S1RunRefused(
                f"run {run_id} was built with other settings or inputs "
                f"({', '.join(differ)} differ)"
            )
    elif run_dir.exists():
        raise S1RunRefused(f"run {run_id} already exists; pass --resume")
    records_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, object] = {
        "run_id": run_id,
        "status": "running",
        "started_utc": utc_now(),
        "finished_utc": None,
        "fingerprint": fingerprint,
        "requested": len(passes),
        "source": source,
        "series_csv": SERIES_CSV,
        "series_sha256": None,
    }
    _atomic_write(
        manifest_path, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    )
    # WHY: a resume that ends incomplete must not leave the previous
    #   completion's CSV beside a manifest that no longer vouches for it.
    (run_dir / SERIES_CSV).unlink(missing_ok=True)

    todo = [p for p in passes if not (records_dir / f"{p.item_id}.json").exists()]
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(process_fn, p): p for p in todo}
        try:
            for done, future in enumerate(as_completed(futures), start=1):
                s1_pass = futures[future]
                try:
                    row = future.result()
                except Exception as exc:  # noqa: BLE001 - one pass never stops the run
                    errors.append(f"{s1_pass.item_id}: {exc}")
                    if progress:
                        progress(f"[{done}/{len(todo)}] {s1_pass.item_id} ERROR {exc}")
                    continue
                _atomic_write(
                    records_dir / f"{s1_pass.item_id}.json",
                    json.dumps(row, sort_keys=True).encode(),
                )
                if progress:
                    raw_ha = row["hyacinth_raw_ha"]
                    progress(f"[{done}/{len(todo)}] {s1_pass.item_id} {raw_ha} ha")
        except BaseException:
            # WHY: on Ctrl-C drop the queued passes; leaving the with-block
            #   would otherwise classify every one of them before exiting.
            pool.shutdown(wait=False, cancel_futures=True)
            raise

    manifest["finished_utc"] = utc_now()
    manifest["errors"] = errors
    if errors:
        manifest["status"] = "incomplete"
    else:
        rows = [
            json.loads((records_dir / f"{p.item_id}.json").read_text())
            for p in sorted(passes, key=lambda p: p.datetime_utc)
        ]
        csv_path = run_dir / SERIES_CSV
        _atomic_write(csv_path, _csv_bytes(rows))
        manifest["status"] = "complete"
        manifest["series_sha256"] = sha256_file(csv_path)
        manifest["counts"] = {
            "passes": len(rows),
            "official": sum(bool(r["official_use"]) for r in rows),
        }
    _atomic_write(
        manifest_path, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    )
    return run_dir
