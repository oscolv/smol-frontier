# Changelog

Notable changes to `smolf`, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Every release says
what happened to the published data contract (`schema_version`, see
`docs/contract.md`), because that is what consumers check before upgrading.
Exports outside the contract are described in `docs/downloads.md`, design
rules in `docs/decisions.md`.

## [Unreleased]

### Fixed

- `smolf export maps --help` lists all 11 `index.csv` columns and says that
  unchanged maps are kept across runs; `smolf export series-csv --help`
  mentions `series_s1.csv`. The README lists `smolf analysis logistic`, the
  Sentinel-1 commands and their folders under `SMOLF_DATA_DIR`.

## [0.18.0] - 2026-12-17

Contract: schema 3.7.0, changed (new S1 viewer schemas; series.json and
latest.json unchanged).

### Added

- `smolf s1 catalog` and `smolf s1 fetch`: the OPERA RTC-S1 passes over the
  reservoir from NASA CMR, read from ASF and cached with their granules and
  a content sha256 (#149; first stage of the Sentinel-1 path, #147).
- `smolf s1 classify <pass>`: Sentinel-1 water/hyacinth classification of
  one OPERA pass (Lee 3×3 at 30 m, VH threshold by orbit and level regime,
  0.25 ha MMU) with the exposed-bed correction, `official_use` and quality
  flags (#150).
- `smolf s1 series build` (resumable run, `series_s1.csv` + manifest, from
  the S1 cache only) and `smolf gate s1-identity` against the author's
  911-pass Sentinel-1 reference, added to `tests/reference/` under CC BY
  4.0 (#151).
- `smolf s1 derive`: DESC-only annual and monthly n, median, p25 and p75 of
  the corrected hectares and percent, and the presence-frequency heatmap
  (GeoTIFF + PNG, 30 m effective resolution), from the newest complete S1
  run, to `outputs/s1/derived/` (#152).
- `smolf export s1-viewer`: the per-date Sentinel-1 viewer archive for
  endho's digital twin (signed-in specialists only, never the homepage),
  one folder per official DESC pass with a lossless `classified.webp` and
  `figures.json` (the row's figures and flags, `optical_good_same_day`,
  `effective_resolution_m` 30), `index.json`, `README.txt` and
  `SHA256SUMS`; incremental across runs. Described by the new schemas
  `s1_viewer_index` and `s1_viewer_figures` (contract 3.7.0) (#152).
- `smolf export series-csv` adds `series_s1.csv` from the newest complete
  S1 run, listed in `SHA256SUMS`, with a README/LEEME section: a proof of
  concept for specialists that neither improves nor replaces the
  Sentinel-2 figures. Without an S1 run the bundle is unchanged (#152).

### Changed

- `schema_version` 3.7.0 in `series.json`, `latest.json`, `publish.json`
  and the download CSVs; no field changes, so no re-publish is needed
  before exporting.

## [0.17.2] - 2026-12-17

Contract: schema 3.6.0, unchanged (published maps show less soil and more
water, and `regime` changes on 34 scenes).

### Fixed

- Dark shore water is no longer labelled bare soil (#141). After the
  substrate test and the haze pass, soil at or below the day's level with
  B11 < 0.10 and B08 < 0.12 becomes water. On 2026-12-16 soil falls from
  125.75 to 3.05 ha. Hyacinth and the quality light do not change on any
  scene. Water, soil and regime can: 34 of 472 scenes leave EXPOSED_BED,
  seven of them with more than 50 ha of expected bed. See
  `docs/decisions.md` 24.
- After upgrading, run a full `smolf series build --extend` before
  `publish` and the exports. `publish` refuses a run built before this
  change when its re-classified scenes differ, and `--resume` refuses to
  continue one.

## [0.17.1] - 2026-12-07

Contract: schema 3.6.0, unchanged (`series.json` now states one entry
per date, a guarantee smolf already meant to keep).

### Fixed

- Two Sentinel-2 items of one date (the two datastrips Earth Search
  lists for one datatake) no longer enter the series twice.
  `deduplicate()` keyed Earth Search items by a Planetary Computer-only
  property and fell back to the item id, so on Earth Search, the catalog
  `series build --extend` uses, it never collapsed anything. It now reads
  the MGRS tile on both catalogs, refuses an item without one (`classify`
  and `fetch` print one `error:` line, exit 1), skips items missing a
  required band before choosing, and keeps the item whose footprint
  covers most of the reservoir, then the highest processing baseline, the
  latest product generation time and `s2:sequence`, whatever the result
  order (`docs/method.md` §1). The 2026-12-06 pair keeps
  `S2C_14QMH_20261206_1_L2A`, so the published 2026-12 monthly median, which counted that acquisition twice
  (799.64 ha over 3 scenes), is recomputed over the 2 dates.
- `series build` (exit 1: before any scene runs when two targets share
  a date, on a fresh build or a resume, else before `series.csv`) and
  `publish` (exit 2) refuse a run with two scenes on one date, naming
  the date and both item ids; `export series-csv`, `export maps`,
  `export viewer` and `analysis logistic` (exit 2) refuse a
  `series.json` written before this check that has two entries on one
  date. `series.json` states the guarantee: one entry per date
  (`docs/contract.md`); the schema version is unchanged.

### Changed

- The Spanish figures of `smolf analysis logistic` follow the author's
  review: F2 names the dropped scene «Sin 11 dic 2024», as F1 does, and
  the robust rows say «escala 0.15» instead of `f_scale`; F3 reads
  «umbral al 95 %» and SCR for the sum of squared residuals. The English
  figures and every value are unchanged. See `docs/decisions.md` 22.

## [0.17.0] - 2026-11-30

Contract: schema 3.6.0, changed (minor: `series.json` gains `growth_curve`).

### Added

- `series.json` carries `growth_curve` (contract 3.6.0, issue #131): the
  main fit of `growth_fit` evaluated on every day of its window, its 95 %
  bootstrap band, the 95 % profile interval of K (`k_ci95`) and the
  fitted `FULL` scenes, so endho-web draws the linear panel of the
  growth figure from the publish. It is `null` exactly when `growth_fit`
  is. A publish takes about 4 s longer. See
  `docs/contract.md` and `docs/decisions.md` 23.

### Changed

- The study figures of `smolf analysis logistic` follow the artwork rules
  of *Environmental Monitoring and Assessment*: EPS, 600 dpi RGB TIFF and
  PDF replace the PNG and PDF, in Liberation Sans (vendored, SIL OFL 1.1)
  at 8-12 pt, 174 mm wide, with a titled panel letter (a, b) on F1 and
  F3. The folder now holds 25 files (`SHA256SUMS` covers the other 24). The scenes
  F1 leaves out are labelled "excluded (doubtful light), not fitted"
  instead of "lower bound", because they are `HIDDEN`, not `LOWER_BOUND`.
  The figures now explain what they plot. F1 runs from 2024-06-25 to
  2025-03-15: the fitting window is shaded and labelled with its n, the
  scenes outside it are drawn (not fitted), the curve and its band
  continue to the end of the plot, the 2024-12-11 scene is named and the
  legend states r and K of the main fit and of the K-fixed sensitivity
  curve (the only one drawn; the others stay in F2 and F3). F2 labels
  every row with its n, lists r in a column at the right, colours the
  K-fixed rows as in F1 and clips its axis around the main interval, the
  one longer interval ending in an arrow with its bound. F3 shows K
  first, then r, on one deviance axis up to 2.5 times the cut-off, with
  the interval in each panel's title, the cut-off labelled with its F
  value and the K-fixed values marked on both profiles. Rates are
  written in d⁻¹. No fitted value changes. See `docs/method.md` 12 and
  `docs/decisions.md` 22.

### Fixed

- `smolf export series-csv --help` lists `hydro_inputs.zip` and says the
  export also reads the hydrology inputs and the SIH level record, and
  refuses a level that no longer matches a published scene (issue #129).

## [0.16.0] - 2026-11-30

Contract: schema 3.5.0, changed (minor: `series.json` gains `growth_fit`).

### Added

- `smolf analysis logistic`, the logistic growth study of the 2024
  outbreak (issue #123). From a verified publish it writes
  `logistic.json` (r, K, A0 with profile-likelihood intervals, fit
  quality, forward check, diagnostics), `models.csv`, `robustness.csv`,
  `profiles.csv`, `band.csv`, the article figures F1–F3 (PNG and PDF)
  in English and in Spanish (`F1_fit_es.png`, …), `README.txt` and
  `SHA256SUMS` to `outputs/analysis/logistic_2024/`, outside the
  contract. The same publish on the same platform with the locked
  environment (`uv.lock`) gives byte-identical files; on another
  platform the rounded values are expected to match, but figure bytes
  and band percentiles may differ (`logistic.json` records the
  environment). The figures of the reference run are committed under
  `docs/figures/logistic_2024/en/` and `es/`. The figures need the
  optional `figures` extra (`uv sync --extra figures`); without it the
  command exits 5. Method in `docs/method.md` §12,
  decisions in `docs/decisions.md` §21.
- Contract 3.5.0: `series.json` gains `growth_fit`, required and
  nullable: the logistic growth rate r of the 2024 outbreak with its
  95 % interval, the doubling time, n, the window, the RMSE and K (for
  reference only) (issue #121). A 3.4 schema ignores it. Consumers that
  validate must bump their schema copy; `smolf export` and `smolf
  analysis logistic` refuse a 3.4.0 publish, so re-run `smolf publish`
  after upgrading.

## [0.15.0] - 2026-11-28

Contract: schema 3.4.0, unchanged.

### Added

- `smolf export series-csv` also writes `hydro_inputs.zip`: the
  flood-stage map, stage–area curve, SIH level record and JRC GSW
  occurrence the exposed-bed correction uses, byte for byte with their
  provenance sidecars, plus a README with sources, licences and the
  removal rule. The export refuses a level record that disagrees with a
  published `level_m`. `SHA256SUMS`, `README.txt` and `LEEME.txt` cover
  the new file.

## [0.14.0] - 2026-11-27

Contract: schema 3.4.0, unchanged.

### Changed

- `smolf export maps` reuses the previous export's maps across runs (same
  smolf version and config): a scene whose map key is unchanged and whose
  file still hashes to its row is kept and re-checked against
  `series.json`; only new or changed scenes are built (#111). `index.csv`
  gains `map_key`, `smolf_version` and `config_hash` after its eight
  columns. The first export after upgrading rebuilds every map once.

## [0.13.0] - 2026-11-25

Contract: schema 3.4.0, unchanged.

### Changed

- `smolf export viewer` reuses the previous export's folders across runs
  (same smolf version and config): a scene whose map key and figures are
  unchanged is kept, and a rebuilt map keeps its photo when its photo key
  (item, backend, bounds, reservoir polygon) matches. A daily export after
  a new run reads only the new photos (#109). `index.json` gains
  `config_hash` and, per scene, `map_key` and `photo_key`. The first
  export after upgrading rebuilds every folder once.
- The committed SIH level record runs through 2026-11-24 (#106).

## [0.12.0] - 2026-11-25

Contract: schema 3.4.0, unchanged.

### Added

- `smolf export viewer`, the per-date viewer archive, outside the contract
  (#104, issue #102). It writes one folder per scene with figures:
  - `photo.webp`, built like `latest.image`;
  - `classified.webp`, lossless, decoded and checked against its classes;
  - `figures.json`, with the `series.json` fields, hectares and percent per
    class, and wet biomass.

  It also writes `index.json`, `README.txt` and `SHA256SUMS` into
  `outputs/viewer/`, and is incremental within a run.
- Wet biomass: corrected hyacinth hectares × 18.32 kg/m², with a range of
  11.67–23.84. The density is the UAM-A 2025 field measurement, and the
  figure appears in the viewer archive only (decision 20).

## [0.11.0] - 2026-11-23

Contract: schema 3.4.0, unchanged.

### Added

- `smolf export maps`: one published-format class map (classes 0–5) per
  scene with figures, checked against the run and `series.json`, with
  `index.csv` and `SHA256SUMS`, into `outputs/maps/` (#100, issue #96).
- `reservoir_outline.zip` in the `series-csv` bundle: the reservoir polygon
  as a shapefile (EPSG:4326, `area_ha` 1261.75, CC BY 4.0) (#100).

### Changed

- The repository is public: read-only CI token, local agent state ignored,
  README with author, citation and issue link (#92, #94).

## [0.10.0] - 2026-11-21

Contract: schema 3.4.0, additive.

### Added

- `series.json` `stage_area_curve`: the committed stage–area curve in
  hectares with bootstrap bounds, the SRH V(h) anchors and its sha256. Every
  publish checks it against the run (#88, issue #85).
- `series.json` `exposed_bed_example`: the 2024-06-09 dry-season control,
  with its raw, removed and corrected hectares, level, margin and expected
  bed, plus raw and corrected PNG maps (#89).

### Fixed

- `--extend` help names `EXTEND_START`; the bundle docs list `LEEME.txt`
  (#82).

## [0.9.0] - 2026-11-20

Contract: schema 3.3.0, unchanged.

### Added

- `smolf export series-csv`, the download bundle, outside the contract
  (#80, issue #76). It writes `series.csv`, `series_monthly.csv`,
  `README.txt` and `LEEME.txt` (CC BY 4.0, English and Spanish) and
  `SHA256SUMS`.

### Changed

- README rewritten for the public GitHub page; prior-work provenance moved
  to `docs/provenance.md` (#74, #75).

## [0.8.1] - 2026-11-19

Contract: schema 3.3.0, unchanged.

### Fixed

- `series build --extend` searches new scenes from the fixed
  `EXTEND_START` (2026-10-13), not from the reference's last day. This
  restores 2026-10-19 and 2026-11-06, which 0.8.0 runs missed (#72).

## [0.8.0] - 2026-11-19

Contract: schema 3.3.0, additive.

### Added

- Haze rescue: a frozen second pass recovers water hyacinth under thin haze
  inside the day's water mirror (#71, issue #70; decision 17).
- `hyacinth_under_haze_ha` in `series.json` and `latest.json`.
- `smolf gate identity --baseline` compares against the rescue-off
  reference.

### Changed

- **Control values moved.** The identity gate's reference is now the
  author's v2026-11-19 series (2026-10-12: 818.34 → 824.63 ha). See
  AGENTS.md, Control values.
- The committed SIH level record runs through 2026-11-18 (#68).

## [0.7.1] - 2026-11-18

Contract: schema 3.2.0, unchanged.

### Fixed

- `smolf classify` refuses (exit 2, before any catalog search) a day newer
  than the local SIH level record: run `smolf levels update` first (#66,
  issue #65).

## [0.7.0] - 2026-11-18

Contract: schema 3.2.0.

### Changed

- Every published Sentinel-2 photo is RGBA, clipped to the reservoir and
  transparent on no-data pixels, with gamma 1.6 after the fixed 0–0.30
  window (#62, issue #60; experiment in #61).

## [0.6.0] - 2026-11-18

Contract: schema 3.1.0, additive.

### Added

- `same_month.years[].featured` marks up to four representative years for
  the homepage (#58).

## [0.5.0] - 2026-11-18

Contract: schema 3.0.0, **breaking**.

### Added

- Homepage data (spec #44):
  - every scene carries `display_status` (#50);
  - `display_ha` and hectare cut-offs (#51);
  - `latest.json` carries a Sentinel-2 true-colour image (#52);
  - `series.json` carries monthly medians (#53);
  - `latest.json` carries the same-month block (#54).

## [0.4.0] - 2026-11-17

Contract: schema 2.1.0, additive.

### Added

- `latest.json` carries the reservoir outline (`reservoir_outline`) (#43,
  issue #42).

## [0.3.0] - 2026-11-16

Contract: schema 2.0.0, **breaking**.

### Changed

- `removed_ha` follows `bed_applied`: it is `null` when the correction did
  not apply (#40, issue #38).
- `publish` is a `publish/` package with hardened `--out` handling (#39).

### Added

- `SMOLF_DATA_DIR` relocates every write, and an unattended daily job gets
  exit-2 refusals that mean "retry later" (#21).

### Fixed

- `smolf publish` needs an explicit run; a resume fingerprint mismatch is a
  non-retryable exit; errors go to stderr (#23).
- A catalog outage in `classify` and `fetch` is one error line with exit 2
  (#27).
- `AOI_PATH` is excluded from `config_hash`, so a moved checkout can resume
  a run (#28).

## [0.2.0] - 2026-11-16

Contract: schema 1.0.0, first release.

### Added

- The classification pipeline: validity masks and indices, two-stage GMM
  with rescue and substrate test, quality light and regime, and the
  exposed-bed correction from the SIH level record, stage–area curve and
  flood-stage map.
- The resumable series builder with a per-run manifest, and the identity
  gate against the author's reference series (CC BY 4.0).
- `smolf publish`, the versioned data contract (#11).

[Unreleased]: https://github.com/oscolv/smol-frontier/compare/v0.18.0...HEAD
[0.18.0]: https://github.com/oscolv/smol-frontier/compare/v0.17.2...v0.18.0
[0.17.2]: https://github.com/oscolv/smol-frontier/compare/v0.17.1...v0.17.2
[0.17.1]: https://github.com/oscolv/smol-frontier/compare/v0.17.0...v0.17.1
[0.17.0]: https://github.com/oscolv/smol-frontier/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/oscolv/smol-frontier/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/oscolv/smol-frontier/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/oscolv/smol-frontier/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/oscolv/smol-frontier/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/oscolv/smol-frontier/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/oscolv/smol-frontier/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/oscolv/smol-frontier/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/oscolv/smol-frontier/compare/v0.8.1...v0.9.0
[0.8.1]: https://github.com/oscolv/smol-frontier/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/oscolv/smol-frontier/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/oscolv/smol-frontier/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/oscolv/smol-frontier/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/oscolv/smol-frontier/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/oscolv/smol-frontier/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/oscolv/smol-frontier/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/oscolv/smol-frontier/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/oscolv/smol-frontier/releases/tag/v0.2.0
