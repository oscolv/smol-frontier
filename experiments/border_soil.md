# Shoreline soil on dark water (#141)

## Finding

The owner identified a band of open water on 2026-12-16. The cached
Planetary Computer scene reproduces 125.75 ha of soil. Median B04, B08
and B11 are 0.0044, −0.0005 and 0.0090. The medians of BSI, NDVI and
NDRE are 0.942, −1 and −1. Clipping negative bands before division
explains the endpoints. True zero denominators already produce NaN and
fail Stage 0. NSD is an absolute difference but low NSD alone accepts
both dark water and sediment.

There are two populations in the 12,575 pixels. Exactly 12,275 satisfy
the five spectral soil tests, with B11 p05/50/95 of
0.0049/0.0089/0.0215. The other 300 agree with the substrate count.
Their minimum B08 is 0.1501, minimum NDVI 0.303 and median NDVI 0.571.
Extending the owner's label to every one of these vegetated pixels
would be a strong assumption. Their actual substrate is unknown.
The dry 2024-06-09 Planetary Computer soil distribution has B11
p05/50/95 of 0.1230/0.2506/0.3508.

2024-01-11 is just outside the full cohort (5.03 ha expected bed).
Its 353.44 ha soil includes 349.88 ha mapped at or below level. The
median B11 is 0.0629, B08 0.0554, BSI 0.094 and NDVI 0.130.
Well-defined ratios also pass this rule. There is no independent
field label for this scene.

## Design

Use the 469 unique dates of run 20261125T005618 (series SHA-256
`a4f0473ffec7e28e63a9ab9a71c7a2b172511fbd3d0f0a2c91715a211a91dad5`)
and the refreshed SIH record through 2026-12-16 (SHA-256
`9d044837578879d1875980602af42dd7345c5403976ac0e9240a91b512c40ee9`).
Keep the issue scene and two Planetary Computer controls outside the
series aggregates. All area sums over dates are hectare-scenes.
Full means expected bed <5 ha. Low means ≥300 ha, a round cutoff near
the upper quartile of expected exposure. Retention is the intersection
with baseline soil above level divided by that baseline area, pooled
over low scenes. Below includes equality. Nodata flood cells are excluded.

Use SIH stage and the GSW/curve flood map to partition baseline soil
without using its brightness. Wet proxy pixels are below level in full
scenes. Dry proxy pixels are above the **margin** in low scenes.
This tests brightness conditional on a soil call. The labels are noisy
and cannot independently validate the hydrological gate itself. The
owner's inspection is the only direct scene label. Marginal mud, mixed
pixels, shoreline registration and vegetation on floating mats remain
ambiguous. No accuracy or generalization estimate is implied.

## Alternatives

A, B, C, D and E restrict the 150 m provisional soil strip in both
passes. Each reruns the entire classifier, including both GMMs.
A rejects B11 <0.08 when B08 <0.12. A06 and A10 move the SWIR cutoff.
The NIR guard ensures every rejected Stage 0 pixel qualifies for fixed
water because both NSD limits equal 0.15. B removes the submerged
portion of the strip. C uses 50 m. D applies A10 only at or below
level. E requires positive B08, B8A, B02 and B03 to suppress clipped
ratios. E is a sensitivity test for clipping, not a denominator check.

S10 applies the same spectral and level conditions as D to final soil
after substrate and haze processing. P10 uses the larger haze mirror
(level plus margin). U10 drops hydrology. F moves all final submerged
soil to water irrespective of brightness. These are exact pixel edits
on saved baseline soil. The implementation mask is checked against
the independent S10 calculation on each scene. First-pass diagnostics,
including substrate count and NIR water fraction, keep their original
meaning. Regime uses the revised final soil area. The corrected mat
area is the count of dense and interface pixels inside the full-precision
margin mirror, at 0.01 ha per pixel.

## Reproduction

Run offline with the supplied data root and the repository interpreter.

```sh
export SMOLF_DATA_DIR=/absolute/path/to/data
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
.venv/bin/python experiments/border_soil.py outputs/series/20261125T005618/series.csv
```

The initial sweep used the supplied common.py cache-hit and feature
helpers. The script includes their equivalent with a read-only loader
that fails on missing or stale inputs. It writes compare.csv and soil
pixel NPZs under SMOLF_DATA_DIR. Append `--report` to reuse them.
The report writes all.csv (all classes, original soil destinations,
diagnostics and hydrological partitions), controls.csv, full.csv and
summary.csv. The sweep requires complete level and grid coverage.

## Results and decision

The counts here cover the 469 dates of that run. The final series build
adds three scenes (472 in all, 155 full), so it reports 34 regime changes
and 606.85 ha of soil left in full scenes.

**Use S10.** The baseline reproduced all 469 rows at CSV precision for
expected bed, raw and corrected mat, soil, light and regime. S10 moved
5,387.94 hectare-scenes of soil to water across 466 dates. No pixels
moved to mat or nodata. The 33 regime changes were all from EXPOSED_BED,
27 to TURBIDITY and six to clean. No light changes. Raw and corrected
hyacinth, haze, dense/interface, all fit inputs, substrate counts and
NIR fractions remain identical by construction. This preserves the
earlier influence of some spurious anchors. The 3.05 ha left on the
issue scene include 3.00 ha of probable vegetation and 0.05 ha of
other bright pixels. A field or higher-resolution check would help
decide their class. F would send the entire band to water but would
also relabel 1,801.85 hectare-scenes satisfying both vegetation rescue
cutoffs, and would leave no room for map error or real shallow mud.

Across 152 full scenes, 96 originally exceed 5 ha soil. S10 leaves 49,
with a maximum of 20.05 ha on 2017-12-08. The 2026 peaks on January 30,
September 27 and March 1 fall from 155.01, 99.13 and 93.19 ha to 6.22,
6.57 and 10.87 ha. On 2024-01-11 soil falls to 20.11 ha, water rises to
1,102.33 ha and the regime becomes TURBIDITY. S10 keeps all 3.56 ha
above level there.

### Threshold sensitivity

The wet and dry proxies comprise 199,853 and 1,314,856 soil pixels.
B11 p05/50/95 are 0.0082/0.0539/0.2277 and 0.0913/0.2590/0.3629.
Giving each cohort equal weight, the B11 histogram has peaks near
0.01–0.02 and 0.27–0.28, with a broad valley near 0.16–0.17. The tails
overlap. A cutoff at that minimum alone would sweep up substantial
dry sediment. With the fixed B08 guard, the difference between wet
and dry rejection rates peaks near 0.11. Choose 0.10 on the lower
shoulder, sacrificing 0.10 percentage points of separation to reduce
exposure to map error. Percentages below apply the spectral check
alone to both proxies. S uses the additional strict hydrological gate.

| B11 cutoff | Wet % | Dry % | Full soil sum | Full >5 | Jan 11 soil |
|---|---:|---:|---:|---:|---:|
| 0.08 | 65.54 | 3.50 | 694.59 | 52 | 39.08 |
| 0.09 | 68.34 | 4.68 | 638.75 | 51 | 26.47 |
| 0.10 | 70.23 | 5.91 | 600.95 | 49 | 20.11 |
| 0.11 | 71.52 | 7.10 | 575.17 | 47 | 15.74 |
| 0.12 | 72.40 | 8.21 | 557.65 | 46 | 13.57 |

### Issue scene

Areas in ha. Edge means interface. Haze is a subset of mat. Destination
columns describe the original 125.75 ha. No candidate moved any to
nodata. Substrate is the first-pass pixel count.

|Rule|water|dense|edge|soil|haze|to_water|to_dense|to_edge|to_soil|substrate|nir|
|---|---|---|---|---|---|---|---|---|---|---|---|
|base|317.35|425.24|392.14|125.75|0.15|0.00|0.00|0.00|125.75|300.00|0.26|
|A06|439.86|425.24|394.34|1.04|0.15|122.51|0.00|2.20|1.04|80.00|0.33|
|A|440.03|425.24|394.53|0.68|0.15|122.68|0.00|2.39|0.68|61.00|0.33|
|A10|440.05|425.24|394.64|0.55|0.15|122.70|0.00|2.50|0.55|50.00|0.33|
|B|440.10|418.36|402.02|0.00|0.15|122.75|0.00|3.00|0.00|0.00|0.33|
|C|386.77|418.36|400.48|54.87|0.15|69.42|0.00|1.46|54.87|154.00|0.31|
|D|440.05|425.24|394.64|0.55|0.15|122.70|0.00|2.50|0.55|50.00|0.33|
|E|409.68|425.24|392.34|33.22|0.15|92.33|0.00|0.20|33.22|280.00|0.32|
|P10|440.05|425.24|392.14|3.05|0.15|122.70|0.00|0.00|3.05|300.00|0.26|
|U10|440.05|425.24|392.14|3.05|0.15|122.70|0.00|0.00|3.05|300.00|0.26|
|F|443.10|425.24|392.14|0.00|0.15|125.75|0.00|0.00|0.00|300.00|0.26|
|S10|440.05|425.24|392.14|3.05|0.15|122.70|0.00|0.00|3.05|300.00|0.26|

### Low control, Planetary Computer 2024-06-09

Kept is the intersection in ha with the original 91.81 ha above level.

|Rule|soil|kept|below|raw|corrected|haze|
|---|---|---|---|---|---|---|
|base|98.67|91.81|6.86|434.21|15.70|1.96|
|A06|98.55|91.69|6.86|434.25|15.70|1.96|
|A|97.48|90.68|6.80|434.58|15.70|1.96|
|A10|95.05|88.30|6.75|435.89|15.70|1.96|
|B|91.18|90.52|0.65|436.36|16.56|1.97|
|C|31.35|31.11|0.21|464.44|17.61|1.98|
|D|98.55|91.80|6.75|434.22|15.70|1.96|
|E|98.67|91.81|6.86|434.21|15.70|1.96|
|P10|98.56|91.81|6.75|434.21|15.70|1.96|
|U10|96.73|89.98|6.75|434.21|15.70|1.96|
|F|91.81|91.81|0.00|434.21|15.70|1.96|
|S10|98.56|91.81|6.75|434.21|15.70|1.96|

### Series

Full soil sum, median and count over 5 ha. Low retention uses 14,198.48
ha above level across 104 low scenes. Low below is remaining soil area
at or below level. Regime and light are change counts across all 469
scenes. G1/G2 count changed separations (NumPy isclose, equal NaNs),
a diagnostic for fit changes. Sub counts changes in substrate count.
NIR is the largest absolute water fraction change.

| Rule | Full sum | Median | >5 | Low kept % | Low below | Regime | Light | G1/G2 | Sub | NIR |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| base | 2004.52 | 7.63 | 96 | 100.00 | 1994.41 | 0 | 0 | 0/0 | 0 | 0.0 |
| A06 | 800.12 | 3.155 | 56 | 98.09 | 1725.63 | 24 | 0 | 0/0 | 406 | 0.0554 |
| A | 509.5 | 2.02 | 44 | 95.16 | 1513.31 | 38 | 0 | 0/0 | 449 | 0.0641 |
| A10 | 359.49 | 1.075 | 24 | 91.44 | 1320.46 | 47 | 0 | 0/0 | 461 | 0.0669 |
| B | 4.45 | 0.0 | 0 | 98.25 | 143.7 | 80 | 1 | 439/437 | 463 | 0.0672 |
| C | 1327.38 | 5.32 | 80 | 38.80 | 172.07 | 82 | 2 | 415/410 | 452 | 0.1227 |
| D | 361.52 | 1.075 | 25 | 99.64 | 1325.48 | 39 | 0 | 0/0 | 446 | 0.0669 |
| E | 2004.52 | 7.63 | 96 | 100.00 | 1994.41 | 0 | 0 | 0/0 | 0 | 0.0 |
| P10 | 599.12 | 2.745 | 49 | 98.98 | 1369.72 | 36 | 0 | 0/0 | 0 | 0.0 |
| U10 | 599.12 | 2.745 | 49 | 93.51 | 1369.72 | 39 | 0 | 0/0 | 0 | 0.0 |
| F | 5.99 | 0.0 | 0 | 100.00 | 0.0 | 83 | 0 | 0/0 | 0 | 0.0 |
| S10 | 600.95 | 2.745 | 49 | 100.00 | 1369.72 | 33 | 0 | 0/0 | 0 | 0.0 |

Absolute hyacinth changes in ha. The last two columns give cumulative
destinations of former soil. No candidate routed soil to nodata.

| Rule | Raw p50/p95/max | Max date | Corrected p50/p95/max | Max date | Water | Mat |
|---|---:|---|---:|---|---:|---:|
| base | 0.00 / 0.00 / 0.00 | - | 0.00 / 0.00 / 0.00 | - | 0.0 | 0.0 |
| A06 | 0.48 / 3.51 / 11.06 | 2023-10-18 | 0.27 / 2.84 / 8.43 | 2023-11-12 | 3731.45 | 451.48 |
| A | 1.31 / 6.64 / 19.74 | 2023-10-18 | 0.84 / 5.28 / 13.90 | 2023-11-17 | 5665.64 | 990.94 |
| A10 | 2.32 / 9.98 / 28.89 | 2023-10-13 | 1.35 / 7.22 / 18.38 | 2023-10-18 | 7231.05 | 1634.0 |
| B | 6.32 / 25.67 / 49.51 | 2023-10-18 | 5.20 / 20.58 / 41.16 | 2023-10-18 | 9674.93 | 3767.42 |
| C | 4.89 / 47.40 / 151.41 | 2023-07-20 | 2.95 / 19.45 / 32.39 | 2023-03-07 | 12094.33 | 5907.93 |
| D | 1.45 / 8.42 / 23.73 | 2023-10-18 | 1.28 / 6.81 / 17.44 | 2023-10-18 | 5387.94 | 1163.02 |
| E | 0.00 / 0.00 / 0.00 | - | 0.00 / 0.00 / 0.00 | - | 0.4 | 0.0 |
| P10 | 0.00 / 0.00 / 0.00 | - | 0.00 / 0.00 / 0.00 | - | 5891.93 | 0.0 |
| U10 | 0.00 / 0.00 / 0.00 | - | 0.00 / 0.00 / 0.00 | - | 7231.05 | 0.0 |
| F | 0.00 / 0.00 / 0.00 | - | 0.00 / 0.00 / 0.00 | - | 13349.1 | 0.0 |
| S10 | 0.00 / 0.00 / 0.00 | - | 0.00 / 0.00 / 0.00 | - | 5387.94 | 0.0 |

### Controls and release impact

S10 shifts only soil to water on the controls. 2026-10-12 moves
0.10 ha (415.96 water, 0.01 soil). Both 2024-06-09 copies move
0.11 ha (Planetary Computer 701.09/98.56, Earth Search 701.54/98.48).
2023-01-21 moves 7.76 ha (1,047.98/30.35) and 2026-11-08 moves 0.17
ha (478.68/0). Light and regime stay fixed on all four dates, as do
bed removal and the golden mat totals. The historical rescue-off path
supplies neither mask and stays unchanged. No logistic inputs measured
in hectares change. The hydrology inputs and reference series remain
untouched. The three publish fixtures update only water and soil.

Missing level, curve, flood map or a grid mismatch disables both masks.
Direct Python callers must pass the strict submerged mask separately
from the haze mirror. The CLI, series, default gate and map publisher
do so. The classifier config hash changes. Rebuild older series before
publishing or re-exporting maps because the per-class checks can reject
old records. The identity gate's historical regime comparisons will
also differ. No live STAC, network or independent field validation was
performed.

## Verification

Ruff lint and formatting passed. The offline suite passed 1,044 tests
with five skipped and 288 warnings. The CLI ran on the October and
December 2026 controls with catalog and ingest replaced by cached
scenes. The self-contained experiment reproduced the original eight
December comparison rows. The initial sweep logged 12 existing BOA
offset guard warnings. The baseline checks above include those scenes.
