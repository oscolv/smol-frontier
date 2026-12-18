# Method

How smol-frontier turns Sentinel-2 scenes into an auditable water-hyacinth
time series for Endhó Reservoir. One section per pipeline stage, in order;
each names the thresholds it uses by config name and value, and why.
Every number below comes from `config.py`, a test, or a gate/series output
in this repo (cited in each section). Prior research is referenced through
`docs/provenance.md` only. The water-level source is the SIH public record.

## 1. STAC search (`sources/stac.py`)

One interface, two catalogs: each search tries Planetary Computer first and
falls back to Earth Search on timeout or HTTP error, logging which catalog
served the result. Reference scenes are re-ingested by exact Earth Search
item id; the series `--extend` mode searches Earth Search from 2026-10-13
(`EXTEND_START`) for dates the reference lacks (decisions §18).

Same-date items collapse to one per date and MGRS tile (`deduplicate()`),
chosen among the items that carry every required band, so a newer product
missing a band never hides a usable older one. The tile comes from
`s2:mgrs_tile` (Planetary Computer), else from `mgrs:utm_zone` +
`mgrs:latitude_band` + `mgrs:grid_square` (Earth Search v1: 14 + Q + MH
is 14QMH), else from the `T14QMH` token of `s2:product_uri` or the item
id. An item with no resolvable tile stops the search with an error rather
than counting as its own tile (`smolf classify` and `smolf fetch` print
one `error: …` line and exit 1). Within a date and tile the kept item is
the maximum of, in order: the share of the reservoir polygon inside the
item footprint (2 decimals), `s2:processing_baseline`, the product
generation time (the last `YYYYMMDDTHHMMSS` of `s2:product_uri`),
`s2:sequence`, and the item id, so the pick never depends on the
catalog's result order. Coverage comes first because Earth Search splits
one datatake into datastrips with different footprints: on 2026-12-06 it
lists `S2C_14QMH_20261206_0_L2A` (datastrip sensed from 17:18:10,
generated 19:51, 53 % of the tile without data) and `…_1_L2A` (from
17:07:06, generated 20:25, 29 % without data). Both cover the whole
reservoir and share the baseline, so the later product, `_1`, is kept;
on a date where a strip boundary crosses the reservoir, the strip covering
more of it wins. Every reference scene is tile 14QMH, so this is one scene
per date.

When every catalog fails, `smolf classify` and `smolf fetch` print one
`error: …` line on stderr and exit 2 (retry later, nothing written), the
same contract as `series build --extend` (§9).

- `MAX_CLOUD_COVER_CATALOG = 50.0` (config.py): catalog cloud-cover ceiling
  for newly searched scenes. Generous on purpose — the per-pixel SCL mask
  and the spectral cloud test filter clouds later anyway.
- Whole-tile `eo:cloud_cover` is recorded per scene (`tile_cloud_pct`) but
  never gates a scene: the reservoir's own cloud fraction decides quality.

Sources: config.py; `tests/test_stac.py`; `tests/reference/`.

## 2. Ingest and cache (`ingest.py`, `smolf fetch`)

Reads only the reservoir window from each band COG (never the full tile),
resamples the 20 m bands onto the 10 m B04 grid (bilinear for reflectance,
nearest neighbour for SCL), and zeroes pixels outside the reservoir
polygon. The cache stores raw DN plus SCL and metadata tags; the
radiometric offset is re-derived at read time, so a radiometry fix never
requires re-downloading. One offset per scene, applied to every band.

No thresholds. Cache hit and miss are asserted equivalent in
`tests/test_ingest.py`.

## 3. Radiometry (`sources/radiometry.py`)

The only place DN becomes reflectance: `reflectance = DN / 10000 + offset`.
The offset undoes the +0.1 step that processing baseline 04.00 (Jan 2022)
added to the bands.

- `DN_SCALE = 10000.0`: fixed L2A quantification.
- `BOA_OFFSET_VALUE = -0.1`, applied only when the baseline is at least
  `BASELINE_WITH_OFFSET = (4, 0)` and the scene flag says the offset is
  still present. The rule never trusts embedded raster offsets (one catalog
  returns none there) and never corrects unknown or pre-04.00 baselines.
- `NEGATIVE_FRAC_LIMIT = 0.5`: data-driven guard — if the offset would push
  more than half of valid B02 pixels negative, the flag is judged wrong and
  0.0 is used with a warning.
- Nodata (DN ≤ 0) stays nodata (NaN).

Sources: `sources/radiometry.py` constants; `tests/test_radiometry.py`.

## 4. Validity masks and indices (`classify/masks.py`, `classify/indices.py`)

A pixel is valid when it is inside the reservoir, its SCL class is not
disqualifying, and it is not spectral cloud:

- `SCL_INVALID = {0, 1, 3, 8, 9, 10}` (nodata, saturated, cloud shadow,
  medium/high-probability cloud, thin cirrus). Snow (11) is kept — never
  observed over Endhó — and unclassified (7) is kept because the spectral
  test covers that gap.
- Spectral cloud test, independent of SCL: B02 above `CLOUD_B02_MIN = 0.07`
  and B11 above `CLOUD_B11_MIN = 0.10` and B02 above
  `CLOUD_WHITENESS = 0.85` times B04. Why: since baseline 04.00 the SCL
  misses low clouds and haze; the B11 guard protects turbid water (which
  absorbs SWIR) and the whiteness guard protects reddish sediment.
  Regression scene: 2025-07-29, where missed haze once passed as valid
  with a fully false hyacinth cover (prior case documented in
  `classify/masks.py`) — now light POOR (measured: valid 0.5462, cloud
  0.4538, `tests/test_regression_scenes.py`).
- The cloud fraction counts SCL classes 3/8/9/10 (shadow counts as cloud)
  plus spectral cloud.
- Haze over vegetation (`haze_vegetation()`): the spectral test also
  catches water hyacinth seen through thin haze (haze lifts B02 just past
  0.07, the mat reflects in B11, vegetation has B02 ≈ B04). A pixel is
  haze over vegetation when its bands pass the same range check as the
  valid mask, its SCL is valid, `spectral_cloud` flags it, and its NDVI
  (raw B08/B04) is above `CLOUD_NDVI_MAX = 0.5` (strictly). The mask is
  disjoint from the valid mask by construction; these pixels are never
  valid and keep counting as cloud, so `valid_fraction`, `cloud_fraction`,
  rejection and the quality light do not move. §5 classifies them.

Indices (safe division, NaN-propagating): NDVI, NDRE, MNDWI, BSI,
NSD = B08 − B11 (canopy-over-water annihilates SWIR, so high NSD means
water under vegetation), and FAI after Hu (2009) with B08 (833 nm) as the
NIR band.

Sources: `classify/masks.py` constants; `tests/test_masks.py`;
`tests/test_regression_scenes.py` (2025-07-29).

## 5. Pre-masks, two-stage GMM, rescue, substrate (`classify/gmm.py`)

- Stage 0, provisional soil inside the `BORDER_ZONE_M = 150.0` m shore strip.
  BSI above `SOIL_BSI_MIN = 0.02`, MNDWI
  below `SOIL_MNDWI_MAX = -0.12`, NDVI below `SOIL_NDVI_MAX = 0.25`, NDRE
  below `SOIL_NDRE_MAX = 0.25`, NSD below `SOIL_NSD_MAX = 0.15`.
- Stage 0b, water — whole scene, no GMM needed: B08 below
  `NIR_WATER_MAX = 0.12` with NSD below `NSD_VEG_MIN = 0.15` (the NSD guard
  keeps low-NIR vegetation out of water).
- Turbidity pre-screen: when the GMM set has no dark mode, the NIR water
  threshold widens to the B08 histogram valley (and past it, only when that
  moves at least one pixel to water), recording `nir_water_frac`.
- Stage 1: two-component full-covariance GMM on FAI × NDVI (seed 42, up to
  50 000 sampled pixels). Water is the lower-mean-FAI component; a pixel is
  water at posterior `TAU_WATER = 0.80` or above, else mat-pending. Scenes
  with no mat short-circuit to all water. On poor separation the stage
  retries once with an adaptive NIR threshold — the same `SEP_DOUBTFUL`
  cutoff that flags the scene doubtful (§7), so the retry rule and the
  quality flag cannot drift apart.
- Stage 2: two-component GMM on NDVI × NDRE over the mat pixels; dense is
  the higher-mean-NDVI component at posterior `TAU_HYACINTH = 0.55` or
  above, else interface (mat edge / sparse cover).
- Rescue (water → interface): water pixels with NDVI above
  `NDVI_RESCUE_WATER = 0.30` and B08 above `NIR_RESCUE_WATER = 0.15` are mat
  edge the GMM misplaced — turbid water cannot produce both. This recovers
  12–35 % of hyacinth at high coverage and 0 ha in clean water.
- Substrate test before the final water correction: hyacinth pixels with NSD below
  `NSD_SUBSTRATE_SOIL = 0.10` within `NSD_SEDIMENT_DIST_PX = 5` px (~50 m)
  of bare sediment (soil with NDVI below `NDVI_BARE_SEDIMENT = 0.20`) are
  dry-season shoreline vegetation on exposed sediment, not floating
  hyacinth, and become soil. Without a sediment anchor the test
  changes nothing.
- Class codes `CLASS_NODATA/WATER/DENSE_HYACINTH/INTERFACE/BARE_SOIL` =
  0/1/2/3/4 (config.py).
- Haze second pass (`haze_pass()`), after the first-pass map is final:
  haze-over-vegetation pixels (§4) inside the reservoir and inside the
  day's water mirror (§8) are classified with everything from the first
  pass frozen — nothing is refitted. In order: soil pre-mask (border strip
  only); fixed NIR water rule; the NIR threshold the scene used, with the
  guards of the widening that produced it (pre-screen: FAI below
  `FAI_FLOAT_MIN` and NSD below `NSD_VEG_MIN`; adaptive: FAI only); the
  fitted Stage 1 model at `TAU_WATER`; FAI rescue of the ambiguous NIR band
  when widened; the fitted Stage 2 model at `TAU_HYACINTH` (interface when
  Stage 2 had no model); water → interface rescue; NSD substrate test
  anchored on the first-pass map's bare sediment only, so rescued pixels
  never extend the anchor. Every other pixel keeps its class bit-for-bit,
  and `gmm1_sep`, `gmm2_sep`, `nir_thr_used`, `nir_water_frac`,
  `n_rescued` and `n_substrate` stay first-pass values. On the early exits
  (no mat, fewer than `GMM_MIN_PIXELS`) rescued pixels stay nodata. The
  dense/interface split of rescued pixels is not interpreted: haze lowers
  NDVI and NDRE. Mirrors the author's `classifier._asignar_neblina`
  (smol PR #45; docs/provenance.md).
- After both passes, change soil to water where the flood stage is at or
  below the measured level, B08 < `NIR_WATER_MAX = 0.12` and B11 <
  `SOIL_WATER_SWIR_MAX = 0.10`. The mask excludes flood nodata and uses
  no margin. Missing hydrology or a grid mismatch disables this correction.
  Stage 0 ratios can identify very dark water as soil. Delaying the change
  preserves the substrate anchors, both GMM fits and the first-pass
  diagnostics. Regime uses the final soil area. See
  [the border experiment](../experiments/border_soil.md).

Sources: config.py; `classify/gmm.py` budget constants (seed 42, 50 000
pixel cap); `tests/test_gmm_stage1.py`; `tests/test_classify_stage2.py`;
`tests/test_haze_pass.py`, `tests/test_classify_haze.py`.

## 6. `classify()` (`classify/pipeline.py`, `smolf classify`)

Runs §4–§5 in fixed order and converts pixels to hectares at
`PIXEL_AREA_M2 = 100.0` (the 10 m grid). The public percentage divides by
the reservoir area computed from the polygon in `aoi.py` — 1261.75 ha,
checked by `tests/test_aoi.py` and `tests/test_regression_scenes.py` — and
is the only percentage with that denominator. A classified GeoTIFF is
written with the fixed `COLOR_*` palette (config.py).

`classify(scene, mirror=None, *, submerged=None)` takes the day's water
mirror (§8) as a boolean mask, and `submerged` as the same mask at the level
itself, without the margin, for the dark-soil correction. It does no file I/O, so callers
load both: `smolf classify`, the series builder and the gate with
`hydro.bed.load_day_masks()`; the publish map rebuilds them with
`hydro.bed.day_mirror()` from the run row's `level_m` (full-precision
margin recomputed from that level, never a fresh level lookup), and only
when the run applied the correction. A `None` or all-false mirror turns the
haze second pass off and the result is identical to the first pass alone.
`hyacinth_under_haze_ha` is the rescued area whose final class is dense
or interface (raw, not bed-corrected); it is included in `ha_per_class`,
`hyacinth_total_ha` and `pct_reservoir`, and the map carries the rescued
pixels with their class.

## 7. Quality light and regime (`quality.py`)

Three degrading criteria make a scene DOUBTFUL: valid fraction below
`FRAC_DOUBTFUL = 0.85` (PARTIAL_CLOUDS), cloud fraction above
`CLOUD_FRAC_DOUBTFUL = 0.10` (HIGH_CLOUD), Stage-1 separability below
`SEP_DOUBTFUL = 1.5` or NaN (GMM_WATER_OVERLAP; +inf means cleanly
mat-free). Only the valid fraction can make a scene POOR: below
`MIN_VALID_FRACTION = 0.80`. The percentage is publishable only at valid
fraction `FRAC_PUBLISHABLE = 0.95` or above. Informational flags (never
degrading): NO_MAT, ADAPTIVE_NIR, HIGH_TURBIDITY (above
`TURBIDITY_HIGH_FRAC = 0.70`), INTERFACE_DOMINANT.

The regime is reported in its own field and never degrades quality:
EXPOSED_BED when soil exceeds `REGIME_SOIL_MAX_HA = 50.0` ha (strictly
greater), else TURBIDITY when `nir_water_frac` reaches
`REGIME_NIR_WATER_MIN = 0.60`, else clean. Management bands on the public
percentage: green below `GREEN_MAX_PCT = 30.0`, yellow to
`RED_MIN_PCT = 50.0`, red at or above.

Sources: config.py; `tests/test_quality.py`.

## 8. Exposed-bed correction (`hydro/`, `smolf levels`, `smolf hydro`)

In the dry season, vegetation on the exposed bed classifies as hyacinth.
The correction crosses the class map with a per-pixel flood-stage map and
the day's SIH level: hyacinth above the level plus an uncertainty margin is
removed; hyacinth in the mirror or the margin band keeps counting. The
class map itself is never changed — only the reported figures.

- Levels: the committed SIH copy (`data/hydro/ENDHD.csv`), or the refreshed
  copy under `SMOLF_DATA_DIR` once it exists, exact-day lookup, never
  interpolated. Refreshes rejecting level revisions above
  `LEVEL_REVISION_TOL_M = 0.05` m unless forced; the first refresh into a
  data folder is validated against the committed copy.
- Stage–area curve (`data/hydro/stage_area_curve.csv`): SIH pairs up to
  `CURVE_DATA_END = 2026-09-20`, `CURVE_BIN_M = 0.10` m bins with at least
  `CURVE_BIN_MIN_N = 5` days, fit up to `CURVE_FIT_H_MAX = 2017.5` m,
  official anchors `CURVE_ANCHORS = (2003.16, 52.1), (2018.0, 182.0),
  (2020.0, 208.0)` (m, hm³: dead storage, spillway crest/NAMO, and
  NAME = 182.0 + 26.0 surcharge; from "Características del
  almacenamiento" of SRH, *Memoria descriptiva de la presa Endó
  (Endhó)*, ID 1583, n.d., latest cited figure 1969) weighted
  `CURVE_W_ANCHOR = 50.0`, bootstrap
  `CURVE_BOOTSTRAP_B = 300` at seed `CURVE_BOOTSTRAP_SEED = 42`, grid top
  `CURVE_GRID_TOP = 2018.5` m.
- Flood-stage map (`data/hydro/flood_stage.tif`): JRC surface-water
  occurrence matched to the curve on the 2026-10-12 classifier grid
  (`PIXEL_HA = 0.01`).
- Cushion: the margin adds the larger of the model-error leg
  (`BED_CUSHION_MODEL_HA`: 29/41/25/66 ha at 2005/2010/2015/2018 m) and the
  bootstrap half-width, so shoreline hyacinth survives curve error. Missing
  level, missing files, or a grid mismatch leave the raw figures standing
  with a recorded reason. A day after the record's last level is not a
  missing level: `classify` and `series build` refuse it (exit 2, §9).
- Day mirror (`day_mirror()`, `load_day_masks()`): staged pixels (flood
  stage not nodata) whose flood stage is at or below the margin stage —
  the same full-precision `bed_margin()` the correction applies, through
  the same input checks, so the two cannot disagree about where the water
  ends. It is the haze second pass's only spatial limit (§5). Missing or
  NaN level, missing flood map or curve, or a grid mismatch → `None`, and
  nothing is rescued.

Sources: config.py; `hydro/flood_map.py` (`PIXEL_HA = 0.01`);
`tests/test_levels.py`, `tests/test_curve.py`, `tests/test_flood_map.py`,
`tests/test_bed.py`; `tests/test_regression_scenes.py`, which guards
the Planetary Computer copy of 2024-06-09 (raw 434.21 ha → 15.70 ha);
the Earth Search figures below come from the production run (see the
AGENTS.md control values). The dry-season
control 2024-06-09 (level 2004.60 m, margin 2005.54 m), Earth Search copy
in the production run 20261119T200232: raw 434.35 ha (1.90 ha under
haze) → 15.66 ha corrected, 418.69 ha removed. It is the
`exposed_bed_example` of `series.json` (§11).

## 9. Series builder and manifest (`series.py`, `smolf series build`)

Runs §6–§8 per scene over the 468 reference rows (v2026-11-19) by exact
item id
(Planetary Computer fallback per scene, shared with the gate), or
additionally, with `--extend`, every Earth Search scene from 2026-10-13
on a date the reference lacks (decisions §18). POOR scenes are
recorded as skipped and never enter `series.csv`; failed scenes are
recorded as errors and never stop the run. Each run writes
`outputs/series/<run_id>/` with one JSON per finished scene (written at
once), `series.csv` (sorted, fixed formatting), and `manifest.json`: code
fingerprint (git commit, dirty flag, config hash), package and Python
versions, `uv.lock` hash, input-file hashes, per-scene entries, counts, and
the `series.csv` sha256 — a series is identified by that hash, not by
date. A run holds one scene per date. A fresh build or a resume whose
targets put two scenes on one date stops with exit 1 before any scene
runs; two ok or skipped scene records on one date stop the build with
exit 1 before `series.csv` is written (the error names the date and both
item ids; the manifest stays `running`, so `publish` never picks the
run). `publish` refuses such a run with exit 2, and `export series-csv`,
`export maps`, `export viewer` and `analysis logistic` refuse a
`series.json` with two entries on one date (a publish written before this
check). `--resume` reuses finished scenes only when the fingerprint matches,
else it refuses with exit 1 (not retryable: start a new run).

The config hash is the sha256 of the canonical settings dump (every
threshold and parameter in `config.py`), excluding input-file locations
(`AOI_PATH`). Input contents are pinned separately by sha256 in the
manifest's `inputs`, so moving the checkout does not block `--resume`.

`series build` exit codes:

- 0: the run completed.
- 2: precondition refusal, nothing written, retry later. One `error: …` line
  on stderr. Today: stale SIH level record (a target day is newer than the
  last level day, or there is no local record: last day `none`) and new-scene catalog unavailable (`--extend` and Earth
  Search is unreachable). Its own argument checks (`--workers < 1`,
  `--extend` with `--resume`) and Click/Typer usage errors also exit 2.
- 1: anything else, including a resume fingerprint mismatch (the code,
  config or dirty flag changed since the run started, so a retry cannot
  succeed) and an unknown or existing run id.
- 130: interrupted. Once the run directory exists, stderr names the
  `--resume` command; before that, nothing was written.

`smolf classify` uses the same codes:

- 0: the day was classified (with or without the exposed-bed correction; a
  missing or NaN level inside the record prints `NO CORRECTION: <reason>`).
- 2: precondition refusal, nothing searched or written, retry later. One
  `error: …` line on stderr. Checked first: stale SIH level record (the day
  is newer than the last level day, or there is no local record: last day
  `none`), with the same check and message as `series build`. Then every
  STAC catalog unavailable (§1). Click/Typer usage errors also exit 2.
- 1: anything else, including no scene for the day and an anomalous product
  with no usable fallback.

Errors and refusals go to stderr; stdout carries only results. The run id
(`run: <id> (new|resume)`) is printed once its directory exists, so a
refusal never names a run.

Each scene row and `series.csv` carry `hyacinth_under_haze_ha`, so the
pre-rescue series is the raw total minus that column. `CLOUD_NDVI_MAX` is a
setting, so a run started before the rescue has another config hash and
refuses to resume.

Measured (before the haze rescue, v2026-10-22): run `20261028T221314` —
465 requested, 465 ok, 0 skipped,
0 errors, wall 1:35, `series.csv` sha256
`87514b60…` (full hash in the run manifest).

Sources: `tests/test_series.py`; `outputs/series/20261028T221314/`.

## 10. Identity gate (`gate.py`, `smolf gate identity`)

Re-ingests the reference scenes and compares raw classifier output (no bed
correction) against the author's prior series. Pass needs median |Δ total|
at most `PASS_MEDIAN_HA = 10.0` ha and p95 at most `PASS_P95_HA = 25.0` ha
on same-item scenes, with zero failures.

By default the gate passes the day's mirror (haze rescue on) and compares
against v2026-11-19 (`REFERENCE_CSV`, 468 scenes); `--baseline` passes no
mirror and compares against v2026-10-22 (`BASELINE_REFERENCE_CSV`, 465
scenes), proving the rescue only adds. The report names the reference and
the mode.

Measured with the rescue and the dark-soil correction (§5, #141),
`--all` (`gate_20261217T042555`): 468 scenes, the same hyacinth
statistics as before the correction (next paragraph), light agreement
468/468, regime agreement 435/468, 0 errors — PASS. The 33 regime
differences are EXPOSED_BED in the reference and TURBIDITY (27) or clean
(6) here: the reference has no such correction, and the verdict does not
read the regime (`docs/decisions.md` §24). `--baseline` passes neither
mask, so it is unaffected.

Measured with the rescue, before the dark-soil correction, `--all`
(`outputs/identity_gate/gate_20261119T183458.md`, `.csv`): 468 scenes,
median |Δ| 0.01 ha, p95 0.11 ha, max 0.43 ha (2023-10-28
`S2B_14QMH_20231028_0_L2A`), light and regime agreement 468/468, 0
fallback, 0 errors — PASS. `--all --baseline`
(`gate_20261119T183717`): 465 scenes, the same statistics, 465/465 — PASS.
The fixed 30-scene sample passes in both modes (median 0.01, p95 0.14, max
0.32 ha, 30/30).

Measured before the rescue
(`outputs/identity_gate/gate_20261028T212616.md`, `.csv`): 465
scenes, median |Δ| 0.01 ha, p95 0.11 ha, max 0.43 ha (2023-10-28
`S2B_14QMH_20231028_0_L2A`), light and regime agreement 465/465, 0
fallback, 0 errors — verdict PASS. 206 scenes sit at Δ 0.00 ha. The series
builder reproduces the gate's raw figures exactly (max |Δ| 0.00 ha, light
and regime 465/465 against that gate CSV).

## 11. Publish contract (`publish/`, `smolf publish`)

Derives a versioned data contract from one series run, named with `--run
<id>` or chosen with `--latest` (the newest run, by run id, whose manifest
is readable and whose status is complete; unreadable manifests are skipped;
neither or both exits 2) into `outputs/publish/` (or
`$SMOLF_DATA_DIR/outputs/publish/`; `--out` overrides): `latest.json` (the
last `ok` scene plus run context, constants, the reservoir outline as an
RFC 7946 MultiPolygon and the current SIH level),
`series.json` (every `ok` and POOR scene; errors excluded; the committed
stage–area curve; the `exposed_bed_example`, the run's first `ok` record
of `EXPOSED_BED_EXAMPLE_DATE = 2024-06-09` with its raw and corrected
maps, or null when the run has none or its correction did not apply),
`map/<date>_<item_id>.tif` and `.png` for the
latest scene, `map/<date>_<item_id>.raw.png` and `.png` for the example
scene (PNG only, on the latest `map.png` grid, re-classified with the
latest map's checks), and the integrity index `publish.json`. Field by field:
`docs/contract.md`; schemas: `src/smol_frontier/schemas/`
(`SCHEMA_VERSION = "3.6.0"`, written exactly; each schema accepts any
`3.x.y`, and only a new optional field, a change in how a photo is
rendered, or a required field older minor schemas ignore (3.3.0, 3.4.0,
3.5.0, 3.6.0) is a minor change — see the
versioning rules in `docs/contract.md`). Scene records are sorted by date,
then requested item id. Figures are copied from the run rows and rounded
like `series.csv` (2 decimals; fractions 4); nothing is filtered. Each
scene also carries `display_status` (`publish.aggregates.display_status()`
on the rounded entry): `HIDDEN` when not GOOD or without a corrected
figure, `LOWER_BOUND` when `valid_frac` < `FRAC_PUBLISHABLE`, else `FULL`.
`cover_band` is `settings.traffic_light()` (`GREEN_MAX_PCT = 30.0`,
`RED_MIN_PCT = 50.0`) on the 2-decimal `pct_reservoir_corrected`, and
`null` with every corrected figure when the bed correction was not
applied. `display_ha` (`publish.aggregates.display_ha()`) gives the
corrected figures as whole hectares: the total rounded half up, the dense
and interface parts apportioned by largest remainder (ties to dense) so
they sum to it. `constants.green_max_ha` and `red_min_ha` are the two
bands in hectares of the published reservoir area, rounded half up
(`publish.aggregates.hectare_cutoff()`). `series.json`'s `monthly`
(`publish.aggregates.monthly_medians()`) gives, for every calendar month
from the first scene to the last, the median of the published corrected
hectares of its non-HIDDEN scenes (mean of the two middle values when
even, rounded half up to 2 decimals) and their count; a month with none
is `null`/0. `latest.json`'s `same_month`
(`publish.aggregates.same_month()`) takes the calendar month of the
latest `FULL` scene and, for every year from the first scene's to that
scene's, the lower median of the month's non-HIDDEN scenes
(`lower_median()`: the ⌈n/2⌉-th by corrected hectares, ties by date then
item id), so each year's figure is a real scene. Each year carries `featured`
(`_featured_indices()`: the current year plus the first, middle and last
prior years, chosen by scene count only, never hectares; ADR 0002); its photo is clipped to
the reservoir polygon on the `map.png` grid. `series.json`'s
`stage_area_curve` (`publish.documents.stage_area_curve()`) is the
committed curve as `hydro.curve.load_curve()` reads it, never refitted:
parallel `stage_m` (3 decimals) and `area_ha`, `area_ha_p2_5`,
`area_ha_p97_5` arrays (km² × 100, 2 decimals), the grid's first and last
stage, the `CURVE_ANCHORS` level–volume points with their source, and the
file's sha256. `series.json`'s `growth_fit`
(`analysis.outbreak_2024.growth_fit()`) is the main fit of §12 computed
from the same file's `scenes`: r with its profile interval, the doubling
time, K, the RMSE, n and the window, or `null` when the window holds
fewer than 8 `FULL` scenes or the fit fails. `growth_curve`
(`analysis.outbreak_2024.growth_curve()`, contract 3.6.0) is that same
main fit drawn day by day over its window, with the 95 % residual-
bootstrap band of F1 (2000 replicates, fixed seed; 2 decimals), the
95 % profile interval of K and the fitted `FULL` scenes, so the web
draws the linear panel of F1 from the publish without computing a
curve; it is `null` exactly when `growth_fit` is.

Runs do not persist class maps, so the latest scene is re-classified from
the scene cache after its sha256 matches the record's `cache_sha256` (a
missing scene is re-ingested by exact item id), and its per-class hectares
must equal the run row to the hundredth. The published map adds class
`CLASS_BED_REMOVED = 5` (`COLOR_BED_REMOVED`) through the pure
`exposed_bed_mask()` in `hydro/bed.py`, using the row's `level_m` (no fresh
level lookup) and the margin **recomputed** from that level with the
committed stage–area curve — the run's own code path (`bed_margin()`).
The row's `margin_m` is rounded to 2 decimals and cannot reproduce the
run's removal: pixels whose stage lies between the rounded and the
full-precision margin would flip. Publish therefore refuses (exit 2) when
the curve's sha256 differs from the run manifest's input (on every
publish, since `series.json` publishes the curve), when the flood-stage
map's does (verified only when the correction was applied to the latest
scene: without it no class 5 exists and the map touches no published
figure), when the recomputed margin does not round to the row's
`margin_m`, or when class-5 pixels × `PIXEL_HA = 0.01` differ from
`removed_ha` at the hundredth. Other refusals (exit 2): incomplete or dirty
run, unreadable manifest of an explicit `--run` (`--latest` selection skips
it), no `ok` scene, cache hash mismatch, hectare mismatch, and an `--out`
directory that is non-empty but not a previous publish (refused without
walking its tree), a broken symlink in the `--out` path (unless it is the
final component and a lone `.<target>.previous-*` can be restored), or several
leftover `.previous-*` directories. A schema or raster-guard failure of
smolf's own output is a bug (exit 1). Rasters go only through the guarded
writers (uint8, values 0–5), files only through the allowlist, and the
directory is swapped in by rename after validation. `--out` is resolved
to its real path first; at the start of a publish stale
`.<name>.staging-*` directories holding only allowlisted files are
removed, a lone `.<name>.previous-*` is restored when `--out` is
missing, and old previous directories are removed once `--out` is a
valid contract, each only if it is itself a valid contract.

Measured: `smolf publish --run 20261030T031055` → exit 0, `latest.json`
2026-10-12, `hyacinth_corrected_ha` 818.34, `pct_reservoir_corrected`
64.86, GOOD, CLEAN, RED, `smolf_version` 0.3.0, `schema_version` 2.0.0.
The 2024-06-09 control of the production run 20261119T200232 (Earth
Search copy) publishes as `exposed_bed_example`: raw 434.35 ha (1.90 ha
under haze) → corrected 15.66 ha, `removed_ha` 418.69, EXPOSED_BED, level
2004.60 m, margin 2005.54 m, with 41 869 class-5 pixels (418.69 ha) in
the re-classified 10 m map (41 768 in the warped corrected PNG).

Sources: `tests/test_publish.py` (fixture run end to end, refusals,
schema negatives, guard, class-5 mask); `tests/test_publish_regression.py`
(cache-gated control scenes); `tests/test_contract_doc.py`.

## 12. Logistic growth study (`analysis/`, `smolf analysis logistic`)

How fast the 2024 water-hyacinth outbreak grew, as a reproducible fit
with its uncertainty, the alternatives it was compared with, robustness
checks and the article figures (issue #123). The study reads a verified
publish and computes nothing the publish does not hold. The same
publish on the same platform with the locked environment (`uv.lock`)
gives byte-identical files; on another platform the rounded values are
expected to match, but figure bytes and band percentiles may differ.
Written so the article's Methods can be adapted from it; the choices
are argued in `docs/decisions.md` §21.

**Data and selection** (`analysis/outbreak_2024.py`). The fitted figure
is `hyacinth_corrected_ha` (`COLUMN`), the public one. Only `FULL`
scenes enter (`display_status`, §11: quality GOOD and `valid_frac` ≥
0.95); `LOWER_BOUND` and `HIDDEN` scenes undercount the mat under cloud
and are drawn in F1, never fitted. The window runs from
`WINDOW_START = 2024-07-29` to `WINDOW_END = 2025-01-15`, both
inclusive, with t in days and t = 0 at the start:

- Start: the first scene after the reservoir refilled in the 2024 rainy
  season. The level rose from 2004.60 m (2024-06-09, EXPOSED_BED) to
  2018.20 m, and 2024-07-29 is the first scene of the season whose raw
  and corrected hyacinth agree (23.05 ha): the exposed-bed correction
  removes nothing from then on.
- End: the last scene of the first plateau (740.70 ha), before the
  late-January 2025 drop (595.44 ha on 2025-01-25, 568.19 ha on
  2025-01-30). It closes the first growth cycle; the drop is not
  modelled as an intervention, the window just ends.

On run `20261119T200232` this gives n = 17 FULL scenes (4 HIDDEN scenes
in the window are left out). In the window the corrected and raw figures
differ only on 2024-12-26 (−6.68 ha); the raw column gives r 0.04408,
K 767.6. The 2024-12-11 scene (428.97 ha, FULL, `valid_frac` 0.9988), a
one-day dip, stays in: PlanetScope confirms it independently on the
same day (452.62 ha). Dropping it is a robustness case. Fewer than
`MIN_SCENES = 8` FULL scenes in the window refuse the study (exit 3).

**Model** (`analysis/logistic.py`). A(t) = K / (1 + ((K − A0)/A0)·e^(−r t)),
with the intrinsic growth rate r (d⁻¹), the plateau K (ha) and the
area A0 at t = 0 (ha) all free. Errors are multiplicative (log-normal):
the residual is ln A_model − ln A_obs and the fit minimises their sum of
squares (SSR). Additive errors (A_model − A_obs) are fitted only for
comparison.

**Estimation.** `scipy.optimize.least_squares` within the bounds
r ∈ [1e-4, 1], K ∈ [50, 3000], A0 ∈ [0.1, 1000] (`R_BOUNDS`,
`K_BOUNDS`, `A0_BOUNDS`), from each of the 27 points of a deterministic
multistart grid (`R_STARTS` 0.01, 0.03, 0.1 × `K_STARTS` 500, 1000,
2000 × `A0_STARTS` 1, 10, 100, in that order; a fixed parameter's starts
are dropped), with `xtol = ftol = gtol = 1e-15` and `max_nfev = 20000`.
The lowest objective wins. A start that does not converge is skipped;
the fit fails (exit 4) when no start converges or when the best fit
sits on a bound of a free parameter (within 1e-6 relative). The fit is
never reported from a bound.

**Likelihood and AICc.** ℓ = −n/2·(ln(2π·SSR/n) + 1), the Gaussian
log-likelihood at the profiled variance. For log errors the Jacobian
term −Σ ln A_obs is added, so log and additive likelihoods are on the
same scale (the hectares) and their AICc compare. AICc =
−2ℓ + 2k + 2k(k + 1)/(n − k − 1), with k = free parameters + 1 (σ).

**Profile-likelihood intervals.** For r (and K on the main fit) the
parameter is held at each trial value and the others refitted from the
grid. The deviance n·ln(SSR_fixed / SSR_min) is compared with the
F-based cut-off n·ln(1 + F₀.₉₅(1, n − p)/(n − p)), p the free
parameters of the profiled model: 4.830 for n = 17, p = 3. Each bound
is bracketed by multiplicative steps of 10 % from the estimate
(`PROFILE_STEP`) and solved with `brentq` (`xtol` 1e-10), not
interpolated on a grid. A side whose profile reaches the parameter bound
without crossing, or whose refit fails, is reported `null`: the interval
is open on that side, never a number. The doubling time is ln 2 / r, and
its interval is ln 2 over the r interval, swapped. For the K-fixed
models the r interval is conditional on that K (p = 2, cut-off for
n − 2); for the robust losses it profiles the robust objective instead
of the SSR, so it is approximate.

**Goodness of fit, in hectares.** RMSE of A_model − A_obs; R² = 1 −
SSR/SST on the hectares; leave-one-out RMSE, each scene predicted by a
refit (same grid and settings) without it.

**Forward validation.** The model is refitted to the scenes up to
`FORWARD_CUT = 2024-11-21` and predicts the 8 later ones; reported as
the bias mean(pred − obs), its standard error std(ddof = 1)/√8 and the
RMSE. It asks whether the rise alone foresees the plateau.

**Residual diagnostics** (log scale): Durbin–Watson (autocorrelation of
successive residuals) and Shapiro–Wilk (normality), the latter also
without 2024-12-11.

**Bootstrap band (F1).** Residual bootstrap in log space: B = 2000
replicates (`BOOTSTRAP_B`) drawn with `numpy.random.default_rng(20241216)`
(`BOOTSTRAP_SEED`), each A_model·exp(−e*) refitted once from the main
fit; the band is the pointwise 2.5–97.5 percentiles of the refitted
curves on every day of the window. Failed refits are dropped and
counted in `logistic.json`.

**Results on run `20261119T200232`** (guarded by
`tests/test_outbreak_2024.py` on the committed 21-scene window,
`tests/fixtures/logistic_2024_window.csv`):

| Quantity | Value |
|---|---|
| n | 17 |
| r | 0.04412 d⁻¹ (95 % CI 0.03641–0.05382) |
| Doubling time | 15.71 d (12.88–19.04) |
| K | 766.48 ha (650.24–946.54) |
| A0 | 22.513 ha |
| RMSE | 92.46 ha |
| R² | 0.8912 |
| LOO-RMSE | 105.6 ha |
| AICc | 198.672 |

Model comparison (sensitivity only; the main specification does not
change):

| Model | r | K (ha) | ΔAICc | LOO-RMSE (ha) | Forward bias ± SE / RMSE (ha, n = 8) |
|---|---|---|---|---|---|
| `k_free_log` (main) | 0.04412 | 766.48 | 1.47 | 105.6 | −44.9 ± 47.3 / 133.0 |
| `k_free_additive` | 0.04303 | 792.88 | 16.02 | 106.7 | +190.3 ± 67.5 / 261.0 |
| `k_fixed_866_42` (episode maximum, 2024-12-16) | 0.04040 | 866.42 | 0.00 | 101.1 | +40.4 ± 48.9 / 135.6 |
| `k_fixed_889_34` (2025-12-21, a later season) | 0.03968 | 889.34 | 0.78 | 103.9 | +53.6 ± 49.4 / 141.1 |

Robustness (`ROBUST_F_SCALE = 0.15` in ln A, about the scatter of a
normal scene):

| Case | r | K (ha) |
|---|---|---|
| `huber_0_15` (Huber loss) | 0.04203 | 826.0 |
| `cauchy_0_15` (Cauchy loss) | 0.04121 | 847.1 |
| `without_2024_12_11` | 0.04304 | 825.4 |

Durbin–Watson 2.66; Shapiro–Wilk p 0.041, 0.623 without 2024-12-11, so
the non-normality comes from that one scene.

Reading them: log errors beat additive errors by ΔAICc ≈ 16. Neither
AICc (all K choices in 650–950 ha within ΔAICc < 2) nor the forward
check (biases of opposite sign, overlapping errors) separates K free
from K fixed. r is robust, 0.039–0.044 d⁻¹ across every specification,
while K is weakly identified: 766–889 ha across the alternatives above
(the error model, the fixed K and the scenes kept). K is the plateau the
curve tends to, not the highest scene; single scenes scatter about
±90 ha around it (the RMSE), so peaks of 806–866 ha above a fitted
766 ha are expected. That is why the contract publishes r and carries K
for reference only (`docs/contract.md`, `growth_fit`).

**Figures** (`analysis/figures.py`, the `figures` extra: `uv sync
--extra figures`; without matplotlib the command exits 5). They follow
the artwork rules of *Environmental Monitoring and Assessment* (EMAS):
each is an EPS (vector, fonts embedded), a 600 dpi RGB TIFF (LZW) and a
PDF for review, 174 mm wide, in Liberation Sans (vendored in
`analysis/fonts/`, SIL OFL 1.1, metric-compatible with Arial) at 8–12 pt
at final size, with lines of at least 0.3 pt, series told apart by line
style as well as colour, no figure title or caption inside the figure
and a bold panel title after each letter (a, b) on F1 and F3; rates
are in d⁻¹. Every label and value is read from the study, in English
and in Spanish (`*_es`, the same study and numbers; the Spanish text
lives in a marked block of `figures.py`, `docs/decisions.md` §22). The figures of the reference run are
committed under `docs/figures/logistic_2024/en/` and `es/` as EPS and
PDF (the TIFFs are not committed):

- F1, the fit on a linear (a) and a logarithmic (b) axis, drawn from
  `PLOT_START = 2024-06-25` to `PLOT_END = 2025-03-15` so the figure
  shows what the window leaves out: the window shaded and labelled with
  its n, `FULL` scenes as filled dots (those outside the shading are
  drawn, not fitted), non-`FULL` scenes as open triangles ("excluded
  (doubtful light), not fitted"; they are `HIDDEN`, not `LOWER_BOUND`),
  the main curve and its bootstrap band continued to the end of the
  plot (the same replicates on more days, no new fit), the K-fixed
  curve at the episode maximum as sensitivity (the 889.34 ha and
  additive-error curves lie on top of it and stay in F2 and F3), the
  2024-12-11 scene (the one a robustness case drops) named, and the
  exponential phase marked on the log panel. The legend below states r
  and K of both curves. The linear axis reaches past every drawn scene,
  excluded ones included; a scene of 0 ha is drawn on the linear panel
  only, as the log axis has no place for it.
- F2, robustness of r: a forest plot of r with its 95 % interval for
  every model and robustness case, each labelled with its n and with
  its r (3 decimals) in a column at the right; the main fit in bold
  blue with its interval shaded behind every row, the K-fixed rows in
  the ochre they have in F1 and F3. The axis reaches one width of the
  main interval past it on each side; an interval that runs further
  (K free, additive error) ends in an arrow at the axis edge with its
  bound written above it.
- F3, the profiles of K (a) and r (b) on one deviance axis, drawn up to
  2.5 times the cut-off: each panel's title states its 95 % interval,
  which is shaded, and its legend the estimate and the interval; the
  cut-off is labelled with its F value, 866.42 and 889.34 ha are marked
  on the K profile and the r each gives on the r profile.

**Outputs.** `smolf analysis logistic [--run <id>] [--from <publish>]
[--out <dir>]` writes `outputs/analysis/logistic_2024/` (or
`$SMOLF_DATA_DIR/outputs/analysis/logistic_2024/`): `logistic.json`
(the main fit, intervals, cut-off, goodness of fit, forward check,
diagnostics, bootstrap settings, the publish's `series.json` sha256,
the smolf version and the `environment`: Python, numpy, scipy,
matplotlib and platform), `models.csv`, `robustness.csv`,
`profiles.csv` (81 values of each profile; a point whose refit fails is
an empty cell), `band.csv` (fit and band per day of the window),
`F1_fit`, `F2_robustness_r`, `F3_profiles` and their Spanish
`F1_fit_es`, `F2_robustness_r_es`, `F3_profiles_es` (`.eps`, `.tif`,
`.pdf`: 25 files in the folder, 24 under `SHA256SUMS`),
`README.txt` and `SHA256SUMS`. Numbers are written with fixed rounding
and the figures without timestamps, so the same publish on the same
platform with the locked environment (`uv.lock`) gives byte-identical
files; on another platform the rounded values are expected to match,
but figure bytes and band percentiles may differ. The publish is
verified like `smolf export series-csv` (exit 2 when it cannot be, when
`--run` is not its run or `--out` is unusable); exit 3 too few scenes
(in the window or around the forward cut) or a non-positive area, 4 a
required fit failed, 5 matplotlib missing; a refusal writes nothing.
The outputs are research material outside the contract
(`docs/downloads.md`); only `growth_fit` and `growth_curve` in
`series.json` are contract (§11).

Sources: `tests/test_logistic.py` (synthetic recovery, noiseless fit,
profile crossings and open sides, the Jacobian term),
`tests/test_outbreak_2024.py` (golden control values),
`tests/test_analysis_outputs.py` (determinism, figures),
`tests/test_analysis_cli.py` (exit codes); `tests/test_publish.py`
(`growth_fit`, `growth_curve`).

## 13. Sentinel-1 path (`sources/opera.py`, `classify/s1.py`, `s1/`)

A separate path for endho's digital twin (docs/decisions.md 25). It never
feeds `classify()`, the optical series, `series.json` or `latest.json`.
It is a proof of concept for specialists: its figures neither improve
nor replace the Sentinel-2 figures, and on a date with a GOOD optical
scene the optical figure takes precedence. The effective resolution is
OPERA RTC-S1's 30 m throughout, although maps are drawn on 10 m pixels.

- **Catalogue and cache** (`smolf s1 catalog`, `smolf s1 fetch`): NASA
  CMR lists the OPERA RTC-S1 bursts over a fixed box; bursts of one
  platform and track within 10 min form a pass (track 41 DESC, 78 ASC).
  VV and VH are read from ASF onto a fixed 30 m window and cached as one
  npz per pass with its granules and a content sha256; a pass missing a
  catalogued burst is never cached.
- **Classifier** (`smolf s1 classify`): Lee 3×3 at 30 m (ENL 3.74),
  nearest neighbour onto the flood map's 10 m grid, the reservoir mask,
  hyacinth where VH (dB) exceeds the threshold of the pass's orbit and
  level regime (EXPOSED_BED when the day's expected bed exceeds 50 ha,
  FULL otherwise, NO_LEVEL without a level), a 25-pixel MMU, then
  `correct_bed` unchanged. Every threshold is in `S1Settings`
  (`config.py`). Flags: `PARTIAL_COVERAGE` (valid fraction below 0.95),
  `RATIO_COHERENCE_LOW` and `RATIO_HYACINTH_ANOMALOUS` (VV−VH checks),
  `ASC_FULL_RESERVOIR`, `REGIME_LIMIT` (expected bed 30–70 ha, with the
  other regime's raw hectares in `alt_hyacinth_raw_ha`),
  `REGIME_NO_LEVEL`, `ASC_LATE` (every ASC pass), `DESC_DRY_LARGE`
  (corrected over 300 ha in EXPOSED_BED) and `DESC_MAT_HIGH` (corrected
  over 700 ha with a full reservoir). `official_use` is true for DESC
  passes with data.
- **Series and gate** (`smolf s1 series build`, `smolf gate
  s1-identity`): one row per pass in `series_s1.csv` (columns in
  `s1/series.py` `COLUMNS`: the raw and corrected hectares and percent,
  the classifier's diagnostics, the bed fields of the optical series,
  regime, flags, `official_use`, granules and sha256), resumable and
  identified by the CSV's sha256; the gate requires the author's 911
  passes raw figure for raw figure.
- **DESC medians and heatmap** (`smolf s1 derive`, `s1/derived.py`):
  over DESC passes with data, the bed correction applied and full
  coverage, `desc_annual.csv` and `desc_monthly.csv` give n, the
  median and the 25th and 75th percentiles (linear interpolation) of the
  corrected hectares and percent per year and per calendar month (months
  with passes only). `presence_frequency.tif` (and its PNG) gives, per
  10 m pixel, the share of those passes with data that show hyacinth
  after the correction (removed bed counts as data, not hyacinth), and
  the number of passes with data. The class maps are re-classified from
  the cache and must reproduce each row's raw and removed hectares
  (`s1/maps.py`). Written to `outputs/s1/derived/` with `README.txt`
  and `SHA256SUMS`; outside the contract.
- **Viewer archive** (`smolf export s1-viewer`): one folder per
  official pass with `classified.webp` and `figures.json`; inside the
  contract since 3.7.0 (docs/contract.md, "S1 viewer archive").
- **Download bundle**: `smolf export series-csv` ships the newest
  complete run's `series_s1.csv` as built, with a README/LEEME section
  (docs/downloads.md).
