"""Offline #141 comparison. See border_soil.md for inputs and invocation."""

import csv
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt

from smol_frontier import aoi, ingest
from smol_frontier.classify import indices, pipeline
from smol_frontier.config import settings as s
from smol_frontier.hydro.bed import (
    FLOOD_NODATA,
    _load_day_inputs,
    bed_margin,
    day_mirror,
)
from smol_frontier.quality import assess_quality

ROOT = Path(os.environ["SMOLF_DATA_DIR"])


def load(sid):
    """Use only the cache-hit branch of ingest, fail closed on stale files."""
    scene, bands, transform, crs = ingest._read_cache(
        ingest.cache_path(ROOT / "cache", sid)
    )
    inside = ingest._inside_mask(aoi.utm_geometry(), crs, transform, bands["B04"].shape)
    ingest._check_product(scene, bands, inside)
    return ingest.IngestedScene(
        scene,
        bands,
        inside,
        transform,
        str(crs),
        ingest._scene_offset(scene, bands["B02"]),
    )


def feats(ing):
    """Same clipping and indices as classify, retaining the original bands."""
    bands = {
        k: ing.reflectance(k) for k in ("B02", "B03", "B04", "B05", "B08", "B8A", "B11")
    }
    blue, green, red, re, nir, narrow, swir = (np.maximum(v, 0) for v in bands.values())
    return {
        **bands,
        "ndvi": indices.ndvi(nir, red),
        "ndre": indices.ndre(narrow, re),
        "mndwi": indices.mndwi(green, swir),
        "bsi": indices.bsi(swir, red, nir, blue),
        "nsd": indices.nsd(nir, swir),
        "fai": indices.fai(nir, red, swir),
    }


def run(row):
    day, sid, group = row
    assert (ROOT / "cache" / f"{sid}.tif").is_file()
    ing = load(sid)
    args = (date.fromisoformat(day), ing.transform, ing.crs, ing.inside.shape)
    inputs, _, level = _load_day_inputs(*args)
    flood, c = inputs
    margin = bed_margin(level, c.stage_m, c.area_km2, c.area_p2_5, c.area_p97_5)
    mirror = day_mirror(flood, margin)
    above = (flood != FLOOD_NODATA) & (flood.astype(float) > level)
    below = day_mirror(flood, level)
    f = feats(ing)
    sw = f["B11"].astype(float)
    nir = f["B08"].astype(float)
    dist = distance_transform_edt(ing.inside)
    border = ing.inside & (dist <= s.BORDER_ZONE_M / 10)
    # Only restrict Stage 0. Both passes receive the same effective border.
    options = {
        "base": True,
        "A": (sw >= 0.08) | (nir >= 0.12),
        "B": ~below,
        "C": dist <= 5,
        "D": ~below | (sw >= 0.10) | (nir >= 0.12),
        "E": (nir > 0) & (f["B8A"] > 0) & (f["B02"] > 0) & (f["B03"] > 0),
        "A06": (sw >= 0.06) | (nir >= 0.12),
        "A10": (sw >= 0.10) | (nir >= 0.12),
    }
    original = pipeline.border_strip
    out = []
    for name, mask in options.items():
        pipeline.border_strip = lambda _, m=border & mask: m
        try:
            r = pipeline.classify(ing, mirror)
        finally:
            pipeline.border_strip = original
        q = assess_quality(r)
        a = r.class_map
        soil = a == 4
        if name == "base":
            old = soil
            np.savez(
                ROOT / f"{group}{day}.npz",
                above=above[old],
                below=below[old],
                safe=(above & ~mirror)[old],
                **{k: v[old] for k, v in f.items()},
            )
        counts = np.bincount(a[old], minlength=5) / 100
        out.append(
            dict(
                day=day,
                group=group,
                rule=name,
                level=level,
                bed=above.sum() / 100,
                water=r.ha_per_class[1],
                dense=r.ha_per_class[2],
                edge=r.ha_per_class[3],
                soil=soil.sum() / 100,
                raw=r.hyacinth_total_ha,
                corrected=(((a == 2) | (a == 3)) & mirror).sum() / 100,
                haze=r.hyacinth_under_haze_ha,
                above=(soil & above).sum() / 100,
                kept=(soil & above & old).sum() / 100,
                below=(soil & below).sum() / 100,
                substrate=r.n_substrate,
                nir=r.nir_water_frac,
                g1=r.gmm1_sep,
                g2=r.gmm2_sep,
                light=q.light,
                regime=q.regime or "clean",
                **dict(
                    zip(
                        ["to_null", "to_water", "to_dense", "to_edge", "to_soil"],
                        counts,
                        strict=True,
                    )
                ),
            )
        )
    return out


def compare():
    with open(sys.argv[1]) as file:
        rows = [(r["date"], r["item_id_used"], "series") for r in csv.DictReader(file)]
    extra = [
        (
            "2026-12-16",
            "S2C_MSIL2A_20261216T170721_R069_T14QMH_20261216T203757",
            "extra",
        ),
        (
            "2024-06-09",
            "S2A_MSIL2A_20240609T165901_R069_T14QMH_20240610T011221",
            "extra",
        ),
        (
            "2026-10-12",
            "S2B_MSIL2A_20261012T170239_R069_T14QMH_20261012T223155",
            "extra",
        ),
    ]
    with ProcessPoolExecutor(3) as pool, (ROOT / "compare.csv").open("w") as file:
        for i, batch in enumerate(pool.map(run, extra + rows)):
            if not i:
                writer = csv.DictWriter(file, fieldnames=batch[0])
                writer.writeheader()
            writer.writerows(batch)
            file.flush()


def report(source):
    import pandas as pd

    from smol_frontier.quality import regime

    data = pd.read_csv(ROOT / "compare.csv")
    ref = pd.read_csv(source).set_index("date")
    extra = []
    dist = {"wet": [], "dry": []}
    vegetated = 0
    for row in data[data.rule == "base"].to_dict("records"):
        with np.load(ROOT / f"{row['group']}{row['day']}.npz") as f:
            sw, nir = f["B11"].astype(float), f["B08"].astype(float)
            above, below, safe = f["above"], f["below"], f["safe"]
            assert (above | below).all()
            if row["group"] == "series":
                vegetated += (
                    below
                    & (nir > s.NIR_RESCUE_WATER)
                    & (f["ndvi"] > s.NDVI_RESCUE_WATER)
                ).sum()
                for key, subset, mask in [
                    ("wet", row["bed"] < 5, below),
                    ("dry", row["bed"] >= 300, safe),
                ]:
                    if subset:
                        dist[key].append(np.column_stack([sw[mask], nir[mask]]))
            # Final soil-to-water edits are exactly recoverable from baseline
            # soil pixels. No fitting, anchoring or other classes change.
            for threshold in [6, 8, 9, 10, 11, 12, None]:
                for prefix, zone in [("P", ~safe), ("S", below), ("U", True)]:
                    if threshold is None:
                        if prefix != "S":
                            continue
                        hit = below
                    else:
                        hit = zone & (sw < threshold / 100) & (nir < s.NIR_WATER_MAX)
                    if prefix == "S" and threshold == 10:
                        assert np.array_equal(
                            hit,
                            pipeline._submerged_dark_soil(
                                np.full(below.shape, s.CLASS_BARE_SOIL), below, nir, sw
                            ),
                        )
                    removed = hit.sum() / 100
                    left = round(row["soil"] - removed, 2)
                    keep = (above & ~hit).sum() / 100
                    extra.append(
                        dict(
                            row,
                            rule=f"{prefix}{threshold}" if threshold else "F",
                            water=row["water"] + removed,
                            soil=left,
                            above=keep,
                            kept=keep,
                            below=(below & ~hit).sum() / 100,
                            to_water=removed,
                            to_soil=left,
                            regime=regime(left, row["nir"]) or "clean",
                        )
                    )
    all_rows = pd.concat([data, pd.DataFrame(extra)], ignore_index=True)
    all_rows.to_csv(ROOT / "all.csv", index=False)
    print("F area passing vegetation rescue tests", vegetated / 100)
    hist = []
    for key, values in dist.items():
        v = np.concatenate(values)
        print(
            key,
            len(v),
            np.percentile(v, [1, 5, 25, 50, 75, 95, 99], axis=0).round(5).tolist(),
        )
        hist.append(np.histogram(v[:, 0], bins=np.arange(31) / 100)[0] / len(v))
        for cutoff in np.arange(5, 16) / 100:
            print(
                key, cutoff, ((v[:, 0] < cutoff) & (v[:, 1] < s.NIR_WATER_MAX)).mean()
            )
    print("Equal-weight B11 histogram, 0.01 bins", np.mean(hist, axis=0))
    data = all_rows[all_rows.group == "series"]
    b = data[data.rule == "base"].set_index("day")
    for col, field in [
        ("bed", "expected_bed_ha"),
        ("raw", "hyacinth_raw_ha"),
        ("corrected", "hyacinth_corrected_ha"),
        ("soil", "soil_ha"),
        ("regime", "regime"),
        ("light", "light"),
    ]:
        print(
            col,
            "mismatches",
            (
                (b[col] != ref.loc[b.index, field])
                if col in ["light", "regime"]
                else (b[col].round(2) != ref.loc[b.index, field])
            ).sum(),
        )
    assert set(b.index) == set(ref.index)
    full = b.bed < 5
    data[data.bed < 5].pivot(index="day", columns="rule", values="soil").to_csv(
        ROOT / "full.csv"
    )
    dry = b.bed >= 300
    print(len(b), full.sum(), dry.sum(), b.above[dry].sum())
    controls = all_rows[
        (all_rows.group == "extra")
        | all_rows.day.isin(
            [
                "2023-01-21",
                "2024-06-09",
                "2026-11-08",
                "2026-10-12",
                "2024-01-11",
                "2026-01-30",
                "2026-03-01",
                "2026-09-27",
            ]
        )
    ]
    controls.to_csv(ROOT / "controls.csv", index=False)
    summary = []
    for name, df in data.groupby("rule"):
        a = df.set_index("day")
        soil = a.soil[full]
        line = {
            "rule": name,
            "full": soil.sum(),
            "median": soil.median(),
            "over": (soil > 5).sum(),
            "worst": soil.max(),
            "kept": 100 * a.kept[dry].sum() / b.above[dry].sum(),
            "below": a.below[dry].sum(),
            "regime": (a.regime != b.regime).sum(),
            "light": (a.light != b.light).sum(),
            "g1": (~np.isclose(a.g1, b.g1, equal_nan=True)).sum(),
            "g2": (~np.isclose(a.g2, b.g2, equal_nan=True)).sum(),
            "substrate": (a.substrate != b.substrate).sum(),
            "nir": (a.nir - b.nir).abs().max(),
            "water": a.to_water.sum(),
            "mat": (a.to_dense + a.to_edge).sum(),
            "null": a.to_null.sum(),
        }
        for k in ["raw", "corrected"]:
            delta = (a[k] - b[k]).abs().round(2)
            line.update(
                {
                    k + suffix: x
                    for suffix, x in [
                        ("50", delta.median()),
                        ("95", delta.quantile(0.95)),
                        ("max", delta.max()),
                        ("day", delta.idxmax() if delta.max() else "-"),
                    ]
                }
            )
        summary.append(line)
    table = pd.DataFrame(summary).round(4)
    table.to_csv(ROOT / "summary.csv", index=False)
    print(table.to_string(index=False))


if __name__ == "__main__":
    if "--report" not in sys.argv:
        compare()
    report(sys.argv[1])
