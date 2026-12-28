"""Tables and figures of the article draft (docs/article/), from committed data.

    uv run python experiments/article_series.py

Reads only files committed in this repository: no network, no scene cache,
no classification. See experiments/article_series.md for the method. Nothing
here feeds the pipeline, the series or the contract.
"""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict
from datetime import date
from pathlib import Path

import numpy as np
import rasterio

from smol_frontier.analysis import figures as style
from smol_frontier.analysis.outbreak_2024 import run_study
from smol_frontier.aoi import reservoir_area_ha, utm_geometry
from smol_frontier.config import PROJECT_ROOT, settings
from smol_frontier.hydro.bed import bed_margin
from smol_frontier.hydro.curve import load_curve
from smol_frontier.hydro.levels import load_levels

REFERENCE = PROJECT_ROOT / "tests/reference"
S2_CSV = REFERENCE / "serie_2017-01-01_2026-12-31_v2026-11-19.csv"
S1_CSV = REFERENCE / "s1_serie_sar_2017-01-01_2026-12-14_v2026-12-17.csv"
WINDOW_CSV = PROJECT_ROOT / "tests/fixtures/logistic_2024_window.csv"
FLOOD_TIF = PROJECT_ROOT / "data/hydro/flood_stage.tif"
OUT = PROJECT_ROOT / "docs/article"

# WHY: split of the cross-sensor pairs between a small and a large mat.
# HOW: 100 ha lies in the empty gap of the pairs (56 to 203 ha).
LARGE_MAT_HA = 100.0


def read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write(name: str, rows: list[dict[str, object]]) -> None:
    path = OUT / "tables" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def optical_scenes() -> list[dict[str, object]]:
    """Every S2 scene with its level and whether the bed correction can act.

    The correction only removes hyacinth on pixels whose flood stage is above
    the level plus margin. When that margin reaches the highest flood stage of
    the map there is no such pixel, so raw and corrected hectares are equal.
    """
    levels = {row.date: row.level_m for row in load_levels()}
    curve = load_curve()
    with rasterio.open(FLOOD_TIF) as src:
        flood = src.read(1, masked=True).compressed().astype(np.float64)
    scenes = []
    for row in read(S2_CSV):
        level = levels[date.fromisoformat(row["fecha"])]
        margin = bed_margin(
            level, curve.stage_m, curve.area_km2, curve.area_p2_5, curve.area_p97_5
        )
        full = (
            row["quality"] == "BUENA"
            and float(row["valid_frac"]) >= settings.FRAC_PUBLISHABLE
        )
        scenes.append(
            {
                "date": row["fecha"],
                "raw_ha": float(row["lirio_total_ha"]),
                "level_m": level,
                "full": full,
                "bed_free": bool(margin >= flood.max()),
            }
        )
    return scenes


def radar_passes() -> list[dict[str, object]]:
    """The official (descending) S1 passes, bed-corrected by the author."""
    return [
        {"date": r["fecha"], "ha": float(r["lirio_corr_ha"]), "flags": r["flags"]}
        for r in read(S1_CSV)
        if r["uso_oficial"] == "True"
    ]


def quartiles(values: list[float]) -> tuple[float, float, float]:
    low, high = np.percentile(values, [25, 75])
    return round(statistics.median(values), 2), round(low, 2), round(high, 2)


def annual(scenes: list[dict], passes: list[dict]) -> list[dict[str, object]]:
    s2, s1 = defaultdict(list), defaultdict(list)
    for s in scenes:
        s2[s["date"][:4]].append(s)
    for p in passes:
        s1[p["date"][:4]].append(p["ha"])
    out = []
    for year in sorted(s2):
        full = [s for s in s2[year] if s["full"]]
        free = [s["raw_ha"] for s in full if s["bed_free"]]
        med, low, high = quartiles(s1[year])
        out.append(
            {
                "year": year,
                "s2_scenes": len(s2[year]),
                "s2_full": len(full),
                "s2_bed_free": len(free),
                "s2_bed_free_median_ha": round(statistics.median(free), 2),
                "s2_bed_free_max_ha": max(free),
                "s1_passes": len(s1[year]),
                "s1_median_ha": med,
                "s1_p25_ha": low,
                "s1_p75_ha": high,
                "s1_max_ha": max(s1[year]),
                "s1_median_pct": round(med / reservoir_area_ha() * 100, 2),
            }
        )
    return out


def pair_sensors(scenes: list[dict], passes: list[dict]) -> list[dict[str, object]]:
    by_date = {p["date"]: p["ha"] for p in passes}
    return [
        {
            "date": s["date"],
            "s2_ha": s["raw_ha"],
            "s1_ha": by_date[s["date"]],
            "s1_minus_s2_ha": round(by_date[s["date"]] - s["raw_ha"], 2),
        }
        for s in scenes
        if s["full"] and s["bed_free"] and s["date"] in by_date
    ]


def pair_summary(pairs: list[dict]) -> list[dict[str, object]]:
    groups = {
        "all": pairs,
        f"s2_below_{LARGE_MAT_HA:.0f}_ha": [
            p for p in pairs if p["s2_ha"] < LARGE_MAT_HA
        ],
        f"s2_from_{LARGE_MAT_HA:.0f}_ha": [
            p for p in pairs if p["s2_ha"] >= LARGE_MAT_HA
        ],
    }
    out = []
    for name, group in groups.items():
        x = np.array([p["s2_ha"] for p in group])
        d = np.array([p["s1_minus_s2_ha"] for p in group])
        out.append(
            {
                "group": name,
                "n": len(group),
                "pearson_r": round(float(np.corrcoef(x, x + d)[0, 1]), 3),
                "median_diff_ha": round(float(np.median(d)), 2),
                "mean_diff_ha": round(float(d.mean()), 2),
                "rmse_ha": round(float(np.sqrt((d**2).mean())), 2),
                "min_diff_ha": round(float(d.min()), 2),
                "max_diff_ha": round(float(d.max()), 2),
            }
        )
    return out


def growth_models() -> list[dict[str, object]]:
    scenes = [
        {
            "date": r["date"],
            "display_status": r["display_status"],
            "quality_light": r["quality_light"],
            "valid_frac": float(r["valid_frac"]),
            "hyacinth_corrected_ha": float(r["hyacinth_corrected_ha"]),
            "hyacinth_raw_ha": float(r["hyacinth_raw_ha"]),
        }
        for r in read(WINDOW_CSV)
    ]
    study = run_study(scenes)
    rows = []
    for item in [*study.models, *study.robustness]:
        low, high = item.r_ci
        rows.append(
            {
                "case": item.name,
                "r_per_day": round(item.fit.r, 5),
                "r_low": None if low is None else round(low, 5),
                "r_high": None if high is None else round(high, 5),
                "doubling_days": round(float(np.log(2)) / item.fit.r, 2),
                "k_ha": round(item.fit.k, 2),
            }
        )
    return rows


def day(text: str) -> date:
    return date.fromisoformat(text)


def draw(scenes: list[dict], passes: list[dict], pairs: list[dict]) -> None:
    import matplotlib as mpl
    from matplotlib.colors import LinearSegmentedColormap

    style._register_fonts()
    mpl.rcdefaults()
    mpl.rcParams.update(style.RC)
    folder = OUT / "figures"
    folder.mkdir(parents=True, exist_ok=True)

    def save(fig, name: str) -> None:
        fig.savefig(
            folder / f"{name}.png",
            dpi=300,
            facecolor="white",
            metadata={"Software": None},
        )
        fig.savefig(folder / f"{name}.pdf", metadata=style.PDF_METADATA)

    # Study area: polygon and flood stage.
    fig = style._figure((4.6, 4.9))
    ax = fig.subplots()
    with rasterio.open(FLOOD_TIF) as src:
        stage = src.read(1, masked=True)
        b = src.bounds
    ramp = LinearSegmentedColormap.from_list("stage", ["#0b3c75", "#1f6fc9", "#dbe9fa"])
    im = ax.imshow(
        stage,
        extent=[v / 1000 for v in (b.left, b.right, b.bottom, b.top)],
        cmap=ramp,
        interpolation="nearest",
    )
    geometry = utm_geometry()
    for part in getattr(geometry, "geoms", [geometry]):
        for ring in (part.exterior, *part.interiors):
            x, y = np.array(ring.coords)[:, :2].T / 1000
            ax.plot(x, y, color=style.OBSERVED, linewidth=0.6)
    ax.set_xlabel("Easting (km, UTM 14N, EPSG:32614)")
    ax.set_ylabel("Northing (km)")
    ax.set_aspect("equal")
    left, bottom = b.left / 1000 + 0.3, b.bottom / 1000 + 0.35
    ax.plot([left, left + 1], [bottom, bottom], color=style.OBSERVED, linewidth=2)
    ax.text(left + 0.5, bottom + 0.1, "1 km", ha="center")
    fig.colorbar(im, ax=ax, shrink=0.7, label="Flood stage (m a.s.l.)")
    save(fig, "fig1_study_area")

    # Series: optical, radar, level.
    fig = style._figure((6.85, 6.4))
    axes = fig.subplots(3, 1, sharex=True, height_ratios=(1.25, 1.25, 0.8))
    shown = [s for s in scenes if s["full"]]
    for free, colour, face, label in (
        (
            False,
            style.K_FIXED_COLOUR,
            "none",
            "Bed correction may apply (raw may include exposed bed)",
        ),
        (True, style.MAIN, style.MAIN, "Bed correction cannot apply (raw = corrected)"),
    ):
        part = [s for s in shown if s["bed_free"] is free]
        axes[0].scatter(
            [day(s["date"]) for s in part],
            [s["raw_ha"] for s in part],
            s=11,
            marker="o" if free else "^",
            facecolors=face,
            edgecolors=colour,
            linewidths=0.7,
            label=f"{label}, n = {len(part)}",
        )
    axes[0].legend(loc="upper left")
    axes[1].scatter(
        [day(p["date"]) for p in passes],
        [p["ha"] for p in passes],
        s=9,
        color=style.MAIN,
        linewidths=0,
    )
    start, end = day(shown[0]["date"]), day(passes[-1]["date"])
    level = [r for r in load_levels() if start <= r.date <= end]
    axes[2].plot(
        [r.date for r in level],
        [r.level_m for r in level],
        color=style.OBSERVED,
        linewidth=0.9,
    )
    titles = (
        f"Sentinel-2, raw hyacinth, FULL scenes (n = {len(shown)})",
        f"Sentinel-1, bed-corrected hyacinth, descending passes (n = {len(passes)})",
        "Reservoir level (SIH)",
    )
    for ax, letter, title in zip(axes, "abc", titles, strict=True):
        ax.set_title(f"{letter}  {title}", loc="left", fontweight="bold")
    for ax in axes[:2]:
        ax.set_ylabel("Hyacinth (ha)")
        ax.set_ylim(0, 1300)
        ax.axhline(
            reservoir_area_ha(), color=style.NEUTRAL, linewidth=0.6, linestyle=":"
        )
    axes[1].text(
        start,
        reservoir_area_ha() - 20,
        "reservoir polygon area",
        va="top",
        color=style.NEUTRAL,
    )
    axes[2].set_ylabel("Level (m a.s.l.)")
    save(fig, "fig2_series")

    # Same-day pairs.
    fig = style._figure((3.4, 3.4))
    ax = fig.subplots()
    ax.plot([0, 1000], [0, 1000], color=style.NEUTRAL, linewidth=0.7, linestyle="--")
    ax.text(930, 985, "1:1", color=style.NEUTRAL, ha="right", va="top")
    ax.scatter(
        [p["s2_ha"] for p in pairs],
        [p["s1_ha"] for p in pairs],
        s=16,
        color=style.MAIN,
        edgecolors="white",
        linewidths=0.4,
    )
    ax.set_xlabel("Sentinel-2 hyacinth (ha)")
    ax.set_ylabel("Sentinel-1 hyacinth (ha)")
    ax.set_xlim(-20, 1000)
    ax.set_ylim(-20, 1000)
    ax.set_aspect("equal")
    save(fig, "fig3_sensor_pairs")


def main() -> None:
    scenes, passes = optical_scenes(), radar_passes()
    pairs = pair_sensors(scenes, passes)
    write("table2_annual.csv", annual(scenes, passes))
    write("table4_growth_models.csv", growth_models())
    write("table3_sensor_pairs.csv", pairs)
    write("table3_sensor_pairs_summary.csv", pair_summary(pairs))
    # The rule must agree with the window's own raw and corrected columns.
    free = {s["date"]: s["bed_free"] for s in scenes}
    for row in read(WINDOW_CSV):
        if free[row["date"]]:
            assert row["hyacinth_raw_ha"] == row["hyacinth_corrected_ha"], row
    draw(scenes, passes, pairs)
    full = [s for s in scenes if s["full"]]
    print(
        f"S2 {len(scenes)} scenes, {len(full)} FULL, "
        f"{sum(s['bed_free'] for s in full)} bed-free; S1 {len(passes)} passes; "
        f"{len(pairs)} pairs; S2 ends {scenes[-1]['date']}, S1 ends {passes[-1]['date']}"
    )


if __name__ == "__main__":
    main()
