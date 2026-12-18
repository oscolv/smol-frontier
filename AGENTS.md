# smol-frontier — agent conventions

## Language

- Everything in the repository is in English — code, comments, docs, CLI
  output, column and file names.
- Exceptions: third-party data kept byte-for-byte (the SIH CSV headers stay
  as published), proper nouns (Endhó, SIH), and the Spanish text of
  published deliverables for Spanish readers: only `LEEME.txt` of the
  download bundle, confined to the marked block in `publish/export.py`
  (`docs/decisions.md` 19), and the Spanish labels of the logistic-study
  figures, confined to the marked block in `analysis/figures.py`
  (`docs/decisions.md` 22). CSV column names, JSON keys and codes stay
  English.

## Layout and toolchain

- Run everything with `uv run` (`uv run pytest`, `uv run ruff check .`,
  `uv run smolf ...`). The environment lives in `.venv/` at the repo root.

## Architecture map

The pipeline in order, one line per stage:

- STAC search — `sources/stac.py`
- Ingest + cache — `ingest.py` (`smolf fetch`)
- Radiometry — `sources/radiometry.py`
- Validity masks + indices — `classify/masks.py`, `classify/indices.py`
- Pre-masks + GMM Stage 1/2 + rescue + substrate — `classify/gmm.py`
  (plus `haze_pass`, the frozen second pass over haze-over-vegetation
  pixels)
- `classify()` — `classify/pipeline.py` (`smolf classify`; loads the day's
  water masks, `hydro.bed.load_day_masks`, and rescues hyacinth under
  thin haze inside the mirror with the haze second pass; last, dark soil at
  or below the day's level becomes water; reports
  `hyacinth_under_haze_ha`)
- Quality light + regime — `quality.py`
- Exposed-bed correction — `hydro/bed.py`, using levels (`hydro/levels.py`,
  `smolf levels`), stage–area curve (`hydro/curve.py`, `smolf hydro curve`)
  and flood-stage map (`hydro/flood_map.py`, `smolf hydro flood-map`)
- Series builder + manifest — `series.py` (`smolf series build`, resumable;
  a series is identified by its `series.csv` sha256, not by date)
- Publish contract — `publish/` (`select`, `documents`, `aggregates`,
  `map`, `truecolour`, `writer`) + `schemas/` (`smolf publish`; neutral,
  versioned JSON + latest map + its Sentinel-2 true-colour photo and
  reservoir-clipped same-month photos, read from the items' COGs at
  publish time, from one complete run; `series.json` also carries the
  committed `stage_area_curve`, the 2024-06-09 `exposed_bed_example`
  with its raw and corrected PNGs, and the 2024 logistic `growth_fit`
  with its `growth_curve` (the fitted curve, band, K interval and
  scenes); see `docs/contract.md`)
- Download bundle — `publish/export.py` (`smolf export series-csv`;
  `series.csv`, `series_monthly.csv`, `README.txt`, `LEEME.txt`,
  `reservoir_outline.zip` (`publish/outline.py`, the AOI as a shapefile),
  `hydro_inputs.zip` (`publish/hydro_inputs.py`, the committed hydrology
  inputs and the SIH level record as is) and `SHA256SUMS` from a verified
  publish; outside the contract, see `docs/downloads.md`)
- Per-scene maps — `publish/map_export.py` (`smolf export maps`; one
  published-format class map per scene with figures, built with
  `build_map` or kept from the previous export when its `map_key`, smolf
  version and config hash match, checked against `series.json`, plus
  `index.csv`, `README.txt`, `SHA256SUMS`; incremental across runs, keyed
  by `map_key`; outside the contract, see `docs/downloads.md`)
- Per-date viewer archive — `publish/viewer_export.py` (`smolf export
  viewer`; one folder per scene with `photo.webp`, lossless
  `classified.webp` and `figures.json` with per-class hectares and wet
  biomass from `biomass.py`, plus `index.json`, `README.txt`,
  `SHA256SUMS`; incremental across runs, keyed by `map_key` and
  `photo_key`; outside the contract, see
  `docs/downloads.md`)
- Default write paths — `paths.py` (`SMOLF_DATA_DIR` relocates cache, outputs
  and the refreshed SIH level record)
- Experiments — `experiments/` (re-verification scripts + notes; per-scene
  outputs under `outputs/`)
- Logistic growth study — `analysis/` (`logistic.py` the pure fit,
  profile intervals and diagnostics; `outbreak_2024.py` the 2024 window
  and study, and `growth_fit` for `series.json`; `outputs.py`;
  `figures.py`, matplotlib from the `figures` extra, with the vendored
  Liberation Sans in `analysis/fonts/`) (`smolf analysis
  logistic`; reads a verified publish and writes `logistic.json`, the
  CSVs, F1–F3 as EPS, TIFF and PDF, in English and Spanish (`*_es`),
  `README.txt`, `SHA256SUMS` to
  `outputs/analysis/logistic_2024/`; outside the contract except
  `growth_fit`, see `docs/method.md` §12)
- Sentinel-1 path — OPERA RTC-S1 read directly (CMR + ASF), a separate
  series, DESC medians and heatmap, a per-date viewer archive for endho's
  digital twin (signed-in only, never the homepage) and `series_s1.csv` in
  the download bundle; never feeds the optical path, `series.json` or
  `latest.json`; catalogue + read + cache (`sources/opera.py`, `smolf s1
  catalog`, `smolf s1 fetch`), classifier (`classify/s1.py`, `smolf s1
  classify`), series and identity gate (`s1/series.py`, `s1/gate.py`,
  `smolf s1 series build`, `smolf gate s1-identity`), class maps rebuilt
  from the cache (`s1/maps.py`), DESC medians + heatmap (`s1/derived.py`,
  `smolf s1 derive`, to `outputs/s1/derived/`), viewer archive
  (`publish/s1_viewer_export.py`, `smolf export s1-viewer`, to
  `outputs/s1/viewer/`; schemas `s1_viewer_index` and
  `s1_viewer_figures`, contract 3.7.0) and `series_s1.csv` in `export
  series-csv` (#147, `docs/decisions.md` 25)
- Frontier verification layer + agent — plugs in after the corrected
  figures (change comparison, seasonal baseline, claim levels);
  NOT BUILT YET.

Method and design rules live in `docs/method.md` and `docs/decisions.md`.

## Data layout

- `data/aoi/` — reservoir polygon (committed).
- `data/hydro/` — committed hydrology inputs, each with a provenance JSON
  sidecar: `ENDHD.csv[.json]`, `stage_area_curve.csv[.json]`,
  `flood_stage.tif[.json]`, `gsw_occurrence_endho_v1_4_2021.tif`. The
  `*.tif` there are force-added on purpose (`*.tif` is gitignored for
  cache/outputs).
- `SMOLF_DATA_DIR` (optional) relocates `data/cache/`, `outputs/` and the
  refreshed level record to a writable folder; it must be an absolute path
  outside the checkout (otherwise every command exits 1).
- `tests/reference/` — the author's reference series (CC BY 4.0):
  `…_v2026-11-19.csv` (468 scenes, with the haze rescue; the identity
  gate's reference) and `…_v2026-10-22.csv` (465 scenes, the rescue-off
  baseline for `smolf gate identity --baseline`), plus `gate_scenes.csv`;
  and `s1_serie_sar_…_v2026-12-17.csv` (911 Sentinel-1 passes, the
  `smolf gate s1-identity` reference).
- `$SMOLF_DATA_DIR/` — when set (read at call time by `paths.py`), holds
  every write instead: `cache/`, `outputs/…` (same subfolders as above,
  `outputs/downloads/`, `outputs/maps/`, `outputs/viewer/`,
  `outputs/analysis/` and `outputs/s1/` included) and
  `hydro/ENDHD.csv[.json]` (the refreshed SIH record; readers fall back to
  the committed copy until it exists). Other inputs stay in the checkout.

## Parameters and provenance

- Every threshold lives in `config.py` (or as a named module constant) with a
  comment explaining WHY it exists and HOW it was calibrated.
- Provenance from prior research points to `docs/provenance.md`.
- Never hard-code the reservoir area; it comes from `aoi.py` (computed from
  the polygon).

## Pipeline invariants

- Every default write path (and the level record's read path) is resolved by
  `paths.py`; no other module derives a write path from the repo root.
- Radiometry only in `sources/radiometry.py`; the BOA offset is computed once
  per scene from B02 and applied to every band.
- Re-implement the documented methodology (see docs/provenance.md); correctness
  is validated by an identity gate against the author's reference series.
  When the brief and your instincts disagree, the brief wins — flag the
  discrepancy instead of "fixing" it.
- Core principle for the verification layer and the agent: models never
  compute a number. Every quantity comes from a deterministic, tested
  function; the model selects tools, explains results, and abstains when
  data or quality are insufficient.

## Control values (golden numbers)

Any change that moves these must be flagged, not silently accepted
(`tests/test_regression_scenes.py` guards them when the scenes are cached):

Moved by #69 (haze rescue, v0.8.0; author's reference v2026-11-19). The
regression helper passes the day's water mirror, as `smolf classify` does:

- 2026-10-12: hyacinth 824.63 ha (dense 350.24, interface 474.39), of which
  6.29 under haze; water 415.96, soil 0.01 (415.86 / 0.11 before #141),
  65.36 % of 1261.75 ha; light
  GOOD; regime clean; exposed bed: applied, nothing removed. (Author:
  824.63 = dense 347.49 + interface 477.14, haze 6.29; same total, the
  dense/interface split gap predates #69.)
- 2024-06-09 (deep dry season, level 2004.60 m): raw 434.21 ha (1.96
  under haze) → corrected 15.70 ha (margin 2005.54 m, expected bed
  696.80 ha, removed 418.51 ha); light GOOD; regime EXPOSED_BED. (Earth
  Search copy: 434.35 → 15.66, haze 1.90; author: 434.28 → 15.63, haze
  1.90; the ~0.1 ha gap is the STAC backend.)
- 2023-01-21 (Earth Search): 158.18 ha, 86.91 under haze (author 86.88);
  light GOOD; regime TURBIDITY.
- 2026-11-08 (Earth Search): 780.95 ha, 61.89 %, 49.96 under haze; light
  GOOD.
- 2026-12-16 (level 2017.94 m; needs the refreshed level record):
  hyacinth 817.38 ha; water 440.05, soil 3.05 (317.35 / 125.75 before
  #141); light GOOD; regime clean.
- With `mirror=None` (rescue off) the v2026-10-22 values still hold:
  2026-10-12 818.34 ha (dense 350.24, interface 468.10, 64.86 %);
  2024-06-09 raw 432.25 → corrected 13.74 ha (author 432.38 → 13.73).
- `data/hydro/ENDHD.csv` sha256 `0bcfb0f0…` (committed refresh through
  2026-11-24; `tests/test_levels.py` checks this prefix and day); `stage_area_curve.csv` and
  `flood_stage.tif` are guarded by golden tests.

Logistic study (2024 outbreak, run `20261119T200232`;
`tests/test_outbreak_2024.py` guards them on the committed window,
`tests/fixtures/logistic_2024_window.csv`):

- n 17; r 0.04412 d⁻¹ (95 % CI 0.0364–0.0538); K 766.5 ha (650–947);
  `series.json`'s `growth_fit` carries the same n, r, r interval and K.

## Glossary

The author's prior research and the SIH data are in Spanish:

- lirio = water hyacinth; manto = floating mat; denso = dense hyacinth;
  interfase = interface (mat edge / sparse cover); vaso = reservoir basin
  (the AOI polygon); espejo de agua = open-water surface at the day's
  level; lecho expuesto = exposed bed; cota = water-surface stage
  (m a.s.l.); estiaje = dry season; curva cota–área = stage–area curve;
  azolve = sedimentation; semáforo = traffic light;
  BUENA/DUDOSA/MALA = GOOD/DOUBTFUL/POOR; régimen LECHO/TURBIDEZ =
  EXPOSED_BED/TURBIDITY; pasada = Sentinel-1 pass; órbita ASC/DESC =
  ascending/descending orbit; uso_oficial = official_use; vaso lleno =
  full reservoir; SIN_COTA = no level that day; S1 flags (author →
  smolf): ASC_TARDE = ASC_LATE, ASC_VASO_LLENO = ASC_FULL_RESERVOIR,
  DESC_LECHO_GRANDE = DESC_DRY_LARGE, DESC_MANTO_ALTO = DESC_MAT_HIGH,
  REGIMEN_LIMITE = REGIME_LIMIT, REGIMEN_SIN_COTA = REGIME_NO_LEVEL,
  RATIO_COHERENCIA_BAJA = RATIO_COHERENCE_LOW, RATIO_LIRIO_ANOMALO =
  RATIO_HYACINTH_ANOMALOUS, COBERTURA_PARCIAL = PARTIAL_COVERAGE;
  SIH = Sistema de Información Hidrológica
  (CONAGUA), Mexico's national hydrometric information system.

## Dependencies

- Pin dependencies exactly (`==` in `pyproject.toml`, resolved in `uv.lock`).
- Keep Python >= 3.11 compatibility: if the newest release of a dependency
  requires >= 3.12, pin the newest release that still supports 3.11.

## Tests

- No network in CI: mock HTTP (or the client boundary); live tests are
  opt-in, gated by `SMOLF_LIVE=1`.
- For rare code paths, test the pure function directly or monkeypatch —
  don't build fragile synthetic scenes for paths that are nearly
  impossible to trigger naturally.

## How to verify a change

- Run `ruff check .`, `ruff format --check .`, and `pytest -q`, then
  `smolf classify 2026-10-12` and compare with the control values above.

## Before finishing

- Run `ruff check .`, `ruff format --check .`, and `pytest -q`.
- Commits: create a commit only when the user asks; conventional commit
  messages; no trailers.
- Changelog: a PR that changes what users or consumers observe adds a line
  under `## [Unreleased]` in `CHANGELOG.md`. A release bump turns that
  section into `## [x.y.z] - <date>`, opened by a `Contract:` line (the
  schema version and whether it changed).

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues of `oscolv/smol-frontier` (via `gh`). See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: glossary in this file's `## Glossary` (until a root `GLOSSARY.md` exists), decisions in `docs/decisions.md` and `docs/adr/`. See `docs/agents/domain.md`.
