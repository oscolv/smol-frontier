# Design decisions

Thirteen project rules, each with its one-line reason and where it is
enforced in this repo. Anything not implemented yet says **planned**.

## 1. Installable package, real CLI entry point

- **Rule:** installable package with `pyproject.toml` and a CLI entry
  point; no "run from inside the directory" scripts.
- **Why:** one install, one command (`smolf`) — nothing depends on the
  caller's working directory.
- **Where in this repo:** `pyproject.toml` (`[project.scripts]`,
  `smolf = smol_frontier.cli:app`); there are no `.py` files at the repo
  root and no `scripts/` directory.

## 2. One config, computed reservoir area

- **Rule:** one config; the reservoir area is computed from the polygon in
  `aoi.py` and a test checks it against 1261.75 ha.
- **Why:** a single source of truth makes every area comparable across runs.
- **Where in this repo:** `src/smol_frontier/config.py` (all thresholds),
  `src/smol_frontier/aoi.py` (`reservoir_area_ha()`),
  `tests/test_aoi.py`, `tests/test_regression_scenes.py`.

## 3. Single-responsibility modules, thin CLI

- **Rule:** single-responsibility modules; `cli.py` only parses arguments
  and calls.
- **Why:** algorithms stay testable without a command line.
- **Where in this repo:** `src/smol_frontier/cli.py` (parsing, progress
  output, exit codes) delegates to `ingest.py`, `classify/pipeline.py`,
  `quality.py`, `hydro/`, `gate.py`, `series.py`.

## 4. Only validated methods in `src/`

- **Rule:** only methods that survived validation live in `src/` (2-stage
  GMM, 3 quality criteria, regime, exposed bed by stage); anything
  experimental goes to `experiments/`.
- **Why:** the package stays the trusted pipeline, never a notebook graveyard.
- **Where in this repo:** `src/smol_frontier/classify/`, `quality.py`,
  `hydro/` hold only the validated pipeline; `experiments/` holds one
  script plus a note per experiment (`sensitivity`, `truecolour_gamma`).

## 5. One BOA-offset application point, baseline-gated

- **Rule:** the BOA offset is applied in exactly one function in
  `sources/radiometry.py`, gated by the STAC item's processing baseline,
  with tests for both sources.
- **Why:** the +0.1 step once corrupted a whole series; a single gated
  rule cannot drift.
- **Where in this repo:** `sources/radiometry.py` (`boa_offset()` decides,
  `dn_to_reflectance()` is the single place adding it);
  `tests/test_radiometry.py` (baseline × flag branches),
  `tests/test_stac.py::test_boa_offset_flag` (both catalogs' flags).

## 6. Two STAC sources, one contract, equivalent cache

- **Rule:** two STAC sources with one contract; local cache keyed by
  (source, item_id); cache hit == miss enforced in tests.
- **Why:** either catalog can serve a scene without changing the numbers.
- **Where in this repo:** `sources/stac.py` (`SceneMeta` contract,
  automatic fallback); `tests/test_ingest.py` (hit == miss, single offset
  for all bands); the (source, item_id) cache key — **planned** (today the
  key is the item id in `ingest.py`; the two catalogs' id schemes cannot
  collide, so this is a hardening step, not a bug).

## 7. Analyses are CLI subcommands or tracked experiments

- **Rule:** every analysis is a CLI subcommand or lives in `experiments/`
  with its own README and manifest-tracked outputs.
- **Why:** any figure in a report can be re-run from one command.
- **Where in this repo:** `smolf fetch/classify/levels/hydro/gate/series`;
  the `experiments/` half — **planned** (see rule 4).

## 8. Per-run manifest, hash-identified series

- **Rule:** per-run `manifest.json` (code, inputs, parameters, library
  versions); a series is identified by hash, not by date.
- **Why:** a run is reproducible and citable from one file.
- **Where in this repo:** `src/smol_frontier/series.py` (manifest with
  fingerprint, input hashes, per-scene entries, `series.csv` sha256),
  `tests/test_series.py`, `outputs/series/20261028T221314/`.

## 9. Exact pins, locked CI

- **Rule:** exact pins in `pyproject.toml`, resolved in `uv.lock`; CI
  installs from the lock.
- **Why:** the same code plus the same libraries gives the same numbers.
- **Where in this repo:** `pyproject.toml` (`==` pins), `uv.lock`,
  `.github/workflows/ci.yml` (`uv sync`).

## 10. One public percentage, fixed denominator

- **Rule:** one public percentage with a fixed denominator (the reservoir
  polygon); any other ratio carries "diagnostic" in its name.
- **Why:** readers never wonder "percent of what?".
- **Where in this repo:** `pct_reservoir` over `aoi.py` (the only public
  percentage); the "diagnostic" naming for the remaining ratios
  (`valid_fraction`, `cloud_fraction`, `nir_water_frac`) — **planned**.

## 11. Spectral cloud test from the start

- **Rule:** spectral cloud test from the start because SCL misses low haze;
  2025-07-29 is the regression scene. A visual veto with a vision model is
  planned for the agent layer.
- **Why:** missed haze once passed as valid with a fully false cover.
- **Where in this repo:** `classify/masks.py` (`spectral_cloud()`),
  `tests/test_masks.py`, `tests/test_regression_scenes.py`
  (`test_haze_scene_2025_07_29_is_poor`); the visual veto — **planned**
  (the agent layer is not built yet). The test also hides hyacinth under thin
  haze; entry 17 rescues it without changing the test.

## 12. Levels before scenes; hashed inputs are not "dirty"

- **Rule:** a fresh series build refuses any scene newer than the last day in
  the local SIH level record (or every scene when there is no local record)
  and asks for `smolf levels update` first; `smolf classify` refuses such a
  day the same way, with the same check and message, before it searches the
  catalog. A day inside the record whose level is missing or NaN is a
  real SIH gap, not a stale copy: it still classifies, with
  `NO CORRECTION: <reason>`. Edits
  to the hydrology inputs already pinned by sha256 in the manifest
  (`ENDHD.csv`, the stage–area curve, the flood-stage map, and their
  sidecars) do not set the `dirty` flag; any other change does. The refusal
  is a precondition refusal: `series build` exits 0 when complete, 2 when it
  refuses a precondition that a later run can meet (stale level record,
  unreachable new-scene catalog; nothing is written), and 1 for anything
  else, including a resume fingerprint mismatch, which no retry can fix.
  `classify` uses the same codes (2 for the stale or missing record and for
  an unreachable catalog). The full list is in `docs/method.md` §9.
- **Why:** a scene without its day's level gets no exposed-bed correction and
  would enter `series.csv` with empty corrected columns (2026-11-01 did, with
  the SIH copy ending 2026-10-27); `classify` reported 2026-11-08 raw
  (730.99 ha) with the copy ending 2026-11-05. The level record is refreshed
  operationally, and its hash already identifies the exact bytes a run used,
  so flagging those edits as dirty would mark every operational run without
  adding provenance.
- **Where in this repo:** `hydro/levels.py` (`check_days_covered()`, the one
  coverage rule and message; `StaleLevelsError`; `last_day_with_level()`),
  `series.py` (`check_levels_cover()` delegates to it; `HASHED_INPUT_PATHS`,
  `is_dirty()`), `cli.py` (`classify` checks before `_search_day`; exit 2 on
  `StaleLevelsError` in `classify` and `series build`),
  `tests/test_series.py`, `tests/test_levels.py`.

## 13. Neutral, versioned publish contract

- **Rule:** `publish` emits a neutral, versioned contract; the run manifest
  is provenance, not contract. `smolf publish` derives a fixed allowlist of
  files (`latest.json`, `series.json`, `publish.json`, the latest scene's
  map) from one complete, clean run; each JSON file carries
  `schema_version` and is validated against its packaged JSON Schema before
  an atomic swap. A schema accepts any version with its major, so only
  optional fields are additive (minor); any enum change is breaking (major).
  Every figure is published as computed — nothing is hidden, filtered or
  substituted — and display gates belong to the downstream consumer.
- **Why:** a consumer that read the run directory would couple to internal
  layout, recompute percentages or bands (two numbers for one thing), and
  have no way to detect a breaking change. A neutral contract with the
  constants it needs keeps one source for every number; versioned schemas
  make upgrades deliberate; the raster guard and the allowlist make leaking
  source imagery impossible by construction.
- **Where in this repo:** `src/smol_frontier/publish/` (`publish_run()`,
  `SCHEMA_VERSION`, `ALLOWED_FILES`), `src/smol_frontier/schemas/`,
  `classify/geotiff.py` (`write_published_geotiff()` and `guard_published()`,
  the uint8 0–5 guard), `classify/display.py` (`write_display_png()`, which
  passes the same guard),
  `cli.py` (exit 2 on `PublishRefused`, exit 1 on `ContractInvalid`),
  `docs/contract.md`, `tests/test_publish.py`,
  `tests/test_publish_regression.py`, `tests/test_contract_doc.py`.
- **Amended (contract 3.0.0, spec #44):** smolf now owns the
  deterministic quality gate and publishes it per scene as
  `display_status` (`HIDDEN`: not GOOD or no corrected figure;
  `LOWER_BOUND`: published `valid_frac` below `frac_publishable`; `FULL`
  otherwise), computed by `publish.aggregates.display_status()`. The
  consumer asked for figures over "the scenes it shows" (monthly medians,
  same-month comparisons) without doing arithmetic; a second copy of the
  gate on either side would drift. Figures are still published as
  computed, nothing is filtered out, and the consumer's editorial holds and
  withdrawals stay downstream, unknown to smolf.
- **Amended (contract 3.0.0, issue #48):** "leaking source imagery
  impossible by construction" now reads "leaking PlanetScope imagery or
  raw reflectance impossible by construction". The ban existed to protect
  PlanetScope's licence, which does not allow redistributing its imagery;
  Sentinel-2 L2A is free to publish under the Copernicus licence with
  attribution. `latest.json` therefore carries a Sentinel-2 true-colour
  photo of its scene, written only through a separate guard
  (`publish.truecolour.guard_true_colour()`: collection `sentinel-2-l2a`,
  uint8, RGBA since contract 3.2.0); the class-map guard is unchanged. See
  `docs/adr/0001-publish-sentinel-2-true-colour.md`.
- **Amended (contracts 3.3.0, 3.4.0, 3.5.0, 3.6.0):** a new required but
  nullable top-level block is a minor change, not only an optional
  field: an older minor schema allows additional top-level properties
  and ignores it, and smolf is the only writer. The versioning rules
  are in `docs/contract.md` (Versioning).

## 14. A catalog outage on the new-scene search is a retryable refusal

- **Rule:** `series build --extend` lists new scenes from Earth Search only.
  When that search fails because the catalog is unreachable, the build
  refuses with exit 2 (`CatalogUnavailable`) before writing anything. There
  is no Planetary Computer fallback for the new-scene search. Per-scene
  fallbacks (resolve, ingest on an anomalous product) are unchanged.
- **Why:** Planetary Computer item ids differ from Earth Search ids, so a
  series listed from Planetary Computer during an outage would get a
  different `series.csv` sha256 and the series identity would churn with
  outages. Each build rebuilds the whole series, so a refused day loses
  nothing: the next successful run covers it.
- **Where in this repo:** `sources/stac.py` (`AllBackendsFailed`),
  `series.py` (`CatalogUnavailable`, `list_extend_targets()`), `cli.py`
  (exit 2, also for `classify` and `fetch`), `docs/method.md` (exit-code
  list), `tests/test_series.py`, `tests/test_stac.py`, `tests/test_ingest.py`.

## 15. Publisher as a package; `schema_version` and `removed_ha` deferred

- **Rule:** the publisher is the package `src/smol_frontier/publish/`
  (`errors`, `select`, `documents`, `map`, `writer`), one responsibility
  per module under rule 3, and `smol_frontier.publish` keeps re-exporting
  its public names. The `schema_version` pattern `^1\.[0-9]+\.[0-9]+$`
  also accepts a trailing newline; the schema is left as is, smolf always
  writes the constant `1.0.0`, and consumers compare the exact string.
  Nulling `removed_ha` when `bed_applied` is false is deferred as well.
  Both changes wait for the next major contract version (issue #38).
- **Why:** one module had grown to hold run selection, document building,
  map rendering and the directory swap, which made each hard to test and
  to change. Changing a schema is a contract change: fixing the pattern
  or nulling a field that 1.0.0 consumers may read would break files
  that validate today, so both ride with the next major version instead
  of a silent edit.
- **Where in this repo:** `src/smol_frontier/publish/`,
  `src/smol_frontier/schemas/` (unchanged), `docs/contract.md`
  ("Versioning"), `tests/test_publish.py`, `tests/test_contract_doc.py`.

## 16. Contract 2.0.0: `removed_ha` follows `bed_applied`

- **Rule:** `schema_version` 2.0.0 (smolf 0.3.0) publishes `removed_ha` as
  `null` whenever `bed_applied` is false, like every corrected figure, and
  both per-scene schemas require it (`null` when false, a number when
  true). The `schema_version` rule is the pattern `^2\.[0-9]+\.[0-9]+$`
  plus `"not": {"pattern": "\n"}`, so a trailing newline no longer
  validates; no lookahead, which RE2-based validators reject. Supersedes
  the deferral in entry 15.
- **Why:** a removed area only exists when the correction ran; a number
  there without a correction invites a consumer to subtract it from the
  raw figure. The run rows already carry `None` in that case, but 1.0.0
  neither enforced it in the publisher nor in the schema. Both changes
  reject files that validate under 1.x, so they ship together as one
  major bump.
- **Where in this repo:** `src/smol_frontier/publish/documents.py`
  (`SCHEMA_VERSION`, `_CORRECTED_FIELDS`), `src/smol_frontier/schemas/`,
  `docs/contract.md` ("Versioning"), `tests/test_publish.py`.

## 17. Haze rescue: two passes, NDVI, 0.5, the SIH level as the only limit

- **Rule:** hyacinth that the spectral cloud test hides under thin haze is
  rescued by the author's method (smol PR #45, docs/provenance.md): SCL valid,
  spectral cloud, NDVI above `CLOUD_NDVI_MAX = 0.5`, and inside the day's
  water mirror; then classified in a frozen second pass. Four decisions,
  each measured by the author and not re-opened here:
  1. **Two passes, frozen model.** Putting the NDVI guard inside the
     valid mask let the freed pixels into the GMM fits: it moved 287 ha of
     pixels the guard had not freed, lowered 8 scenes and admitted 10
     rejected ones. The second pass refits nothing, so the rest of the map,
     `valid_fraction`, rejection, the quality light and the cloud fraction
     do not move.
  2. **NDVI, not FAI.** With FAI the 2025-07-29 cloud is rescued almost
     whole (547 of 548 ha).
  3. **Threshold 0.5.** The cloud SCL let through on 2025-07-29 has a
     median NDVI of 0.39; lowering the threshold lets cloud in (on that
     scene 0.5 rescues 93 ha, 0.45 137 ha, 0.40 251 ha). Sensitivity of
     the series total: 0.45 → +11 %, 0.55 → −12 %.
  4. **The SIH level is the only spatial limit.** The day's mirror (flood
     stage at or below the margin stage, the same mirror as the exposed-bed
     correction) replaces a fixed 150 m border exclusion; the
     pre-registered rules for rescuing the border strip all failed
     validation.
- **Why:** the rescued pixels counted as "no hyacinth" in the standard
  percentage, biasing it low exactly when a mat sits under light haze
  (2026-11-08: 52 ha of visible hyacinth discarded; 2023-01-21: 71 ha
  between GOOD neighbours of 145–243 ha, now 158.18 ha).
- **Where in this repo:** `config.py` (`CLOUD_NDVI_MAX`),
  `classify/masks.py` (`haze_vegetation()`), `hydro/bed.py`
  (`day_mirror()`, `load_day_masks()`), `classify/gmm.py`
  (`haze_pass()`), `classify/pipeline.py` (`classify(..., mirror=)`,
  `hyacinth_under_haze_ha`); `gate.py` (v2026-11-19 by default,
  `--baseline` for v2026-10-22); `tests/test_haze_pass.py`,
  `tests/test_classify_haze.py`, `tests/test_regression_scenes.py`.

## 18. `--extend` searches from a fixed day, not from the reference's end

- **Rule:** `series build --extend` searches Earth Search from
  `EXTEND_START` (2026-10-13) up to today and adds every scene on a date
  the reference does not hold. A reference date keeps its reference item.
- **Why:** a published scene must not disappear when the reference is
  replaced. The v2026-11-19 reference runs to 2026-11-08 but lacks
  2026-10-19 and 2026-11-06; smolf 0.8.0 searched only after 2026-11-08, so
  its runs dropped both (469 scenes against 471 for the v0.7.x runs).
  2026-10-13 is the day after the v2026-10-22 reference's last date, the
  first day every earlier `--extend` run searched, so the extended set
  matches those runs, including the latest processing per date
  (`S2A_14QMH_20261019_1_L2A`, as before).
- **Where in this repo:** `series.py` (`EXTEND_START`,
  `list_extend_targets()`), `tests/test_series.py`.

## 19. The download bundle speaks Spanish too, but its data does not

- **Rule:** `smolf export series-csv` writes `LEEME.txt`, a Spanish
  counterpart of `README.txt`, in the same bundle and in `SHA256SUMS`.
  The CSVs are identical for both languages: English column names and
  codes, glossed in LEEME.txt. One citation string, the same in both.
  If the two texts differ, LEEME.txt prevails. The licence is linked to
  Creative Commons' official Spanish deed and legal code, never
  translated here.
- **Why:** most readers are Spanish-speaking (residents, authorities,
  Mexican researchers), but translated CSVs would be a second dataset
  with other hashes, so the same figure cited in two languages would
  trace to two files, and scripts would work on only one of them. The
  es-MX locale uses a decimal point, so the CSV dialect needs no
  Spanish variant. Spanish prevails because the data describe a
  Mexican reservoir for a mostly local audience. This was the first
  exception to the English-only rule (AGENTS.md, Language); §22
  extends it to the logistic-study figures.
- **Where in this repo:** `publish/export.py` (`README_EN`, `README_ES`,
  `COLUMN_DICTIONARY_ES`, `_readme()`), `docs/downloads.md`,
  `tests/test_export.py`.

## 20. Wet biomass: corrected hectares × the 2025 field density, viewer only

- **Rule:** wet biomass = corrected hyacinth hectares × 18.32 kg/m²,
  with a range of 11.67–23.84. The density is the UAM-A 2025 field
  measurement. Dense hyacinth and interface count alike, and no
  monthly adjustment is made. The figure appears only in the
  `smolf export viewer` archive (outside the contract), always with its
  range, and is null on lower-bound scenes.
- **Why:** endho's per-date viewer asked for it (#102). The author's
  two earlier implementations use the same density. smol (Python
  pipeline and GEE viewer 0.9.10) applies it to the bed-corrected
  area. smol-gee (GEE viewer 0.9.9) applies it to the raw area, which
  in the dry season inflates the tonnage about 28 times. smol was
  chosen: a Jev-assisted comparison on 6 criteria scored it 6/6 and
  smol-gee 3/6 (corrected area, classifier match, tests). No
  measurement separates interface from dense density, so a factor for
  it would be invented. The samples cover about 6 locations, and Oct
  and Nov are the same site, so the value is an order of magnitude
  that needs its range. It stays out of the contract and `series.csv`
  until the method is published.
- **Where in this repo:** `config.py` (`BIOMASS_WET_*`), `biomass.py`,
  `publish/viewer_export.py`, `tests/test_biomass.py` (cross-check
  against smol and smol-gee), `docs/downloads.md`.

## 21. Logistic growth of the 2024 outbreak: K free, log error, F cut-off

- **Rule:** the growth of the 2024 outbreak is the logistic
  A(t) = K / (1 + ((K − A0)/A0)·e^(−r t)) fitted to the corrected
  hectares of the `FULL` scenes from 2024-07-29 to 2025-01-15 (both
  inclusive), with r, K and A0 free and log-normal errors; 95 % intervals
  are profile-likelihood intervals with an F-based cut-off. The method
  is in `docs/method.md` §12; r reaches the contract as `growth_fit`
  (3.5.0; its curve as `growth_curve`, 3.6.0, §23) and the full study
  stays outside it. The choices, each fixed in code:
  1. **K free.** Fixing K at 866.42 ha uses the episode maximum
     (2024-12-16), read from the same window: data-peeking. 889.34 ha
     comes from a later season (2025-12-21), so it is not this plateau
     either. Both stay as sensitivity models.
  2. **Log error.** The areas span more than an order of magnitude
     (23 ha at the start, ~770 ha on the plateau), and log errors beat
     additive errors by ΔAICc ≈ 16 once the Jacobian term −Σ ln A puts
     both likelihoods on the hectare scale. Additive errors are fitted
     for comparison only.
  3. **F cut-off, not χ²₁.** The deviance cut-off is
     n·ln(1 + F₀.₉₅(1, n − p)/(n − p)), 4.830 at n = 17, p = 3. χ²₁ =
     3.84 covers only about 0.91 at n = 17 in simulation; the F cut-off
     covers 0.95. Bounds are solved with `brentq`, not interpolated.
  4. **Window ends.** The start is the first scene after the reservoir
     refilled in the 2024 rainy season (level 2018.20 m; raw and
     corrected figures agree from then on). The end is the last scene of
     the first plateau, before the late-January 2025 drop: the end of
     the first growth cycle, not an intervention. Result: n = 17.
  5. **2024-12-11 stays in.** The one-day dip (428.97 ha, FULL,
     `valid_frac` 0.9988) is confirmed independently by PlanetScope on
     the same day (452.62 ha), so it is data, not an artefact. Dropping
     it is a robustness case (r 0.04304); it alone makes the residuals
     non-normal (Shapiro–Wilk p 0.041 with it, 0.623 without).
  6. **908.16 ha is not a K candidate.** It is the 2025-12-11 scene,
     DOUBTFUL/HIDDEN and not publishable.
  7. **No PlanetScope prior on K,** to avoid circularity: PlanetScope
     serves as an independent check of the Sentinel-2 figures (it
     confirms 2024-12-11), not as an input to the fit.
  8. **Robust-loss intervals are approximate.** The Huber and Cauchy
     cases (`f_scale` 0.15) profile their own robust objective with the
     same cut-off, which is not a likelihood ratio; their r intervals
     are read as approximate (F2 marks them). The K-fixed models' r
     intervals are conditional on that K (p = 2).
  9. **An open side rather than a doubtful number.** A profile side
     that reaches the parameter bound without crossing the cut-off, or
     whose refit fails (even after the crossing was bracketed), is
     `null`. A fit that sits on a bound is a refusal (exit 4), never a
     result. A profile-curve point whose refit fails is left empty (an
     empty cell in profiles.csv, a gap in F3); only the interval bounds
     are solved. Too few scenes on either side of the forward cut (fewer
     than 2 after 2024-11-21 or 4 up to it), or a non-positive area, is
     a refusal (exit 3).
  10. **Non-converging starts are skipped.** One bad start of the
      27-point grid must not sink a grid whose best start converges; the
      fit fails only when no start converges.
  11. **Table r tolerance 5e-6.** The golden test checks the model and
      robustness r values to 5e-6 absolute, half a unit of the fifth
      decimal the issue publishes; relative 1e-4 would be tighter than
      the source. The main fit keeps 1e-4 relative.
- **How to read the values** (run `20261119T200232`; `docs/method.md`
  §12):
  - Log error is preferred: it beats additive error by ΔAICc ≈ 16.
  - AICc does not discriminate between K free and K fixed in
    650–950 ha (all within ΔAICc < 2), nor does forward validation
    (biases of opposite sign, overlapping errors). r is robust
    (0.039–0.044 d⁻¹ across these specifications); K is only weakly
    identified, which is why the contract carries it for reference only.
  - K is the plateau the curve tends to, not the highest scene. Single
    scenes scatter about ±90 ha around it (the RMSE), so peaks of
    806–866 ha above a fitted K of 766 ha are expected.
  - The preliminary 0.0426 d⁻¹ of #121 lies inside the interval
    (0.0364–0.0538), so it needs no release-note explanation.
- **Why:** the article's growth rate and endho's figure must come from
  one public, deterministic computation that anyone can rerun from the
  same `series.json`, with every choice that can move r argued and
  tested rather than tuned. The same publish on the same platform with
  the locked environment (`uv.lock`) gives byte-identical files; on
  another platform the rounded values are expected to match, but figure
  bytes and band percentiles may differ (`logistic.json` records the
  environment).
- **Where in this repo:** `analysis/logistic.py` (`R_BOUNDS`,
  `K_BOUNDS`, `A0_BOUNDS`, the start grid, `PROFILE_LEVEL`,
  `profile_cutoff()`, `profile_interval()`), `analysis/outbreak_2024.py`
  (`WINDOW_START`, `WINDOW_END`, `FORWARD_CUT`, `K_FIXED`, `DIP_DATE`,
  `ROBUST_F_SCALE`, `growth_fit()`), `analysis/outputs.py`,
  `analysis/figures.py`, `smolf analysis logistic`;
  `tests/test_logistic.py`, `tests/test_outbreak_2024.py`,
  `tests/test_analysis_outputs.py`, `tests/test_analysis_cli.py`.

## 22. The study figures speak Spanish too

- **Rule:** `smolf analysis logistic` writes each figure in English and
  in Spanish (`*_es`), from the same study, with the same numbers. The
  Spanish text is confined to the marked block in `analysis/figures.py`.
  The CSVs, `logistic.json` and `README.txt` stay English. This extends
  the exception of §19.
- **Why:** the article may go to a Spanish-language venue, and endho.mx's
  readers are mostly Spanish-speaking. A translation outside smolf would
  redraw the figure, and the drawn numbers could drift from the study's.
  Numbers keep the decimal point (es-MX, as §19 argues). A figure carries
  no gloss, so the Spanish labels describe the scene status in words
  ("escena completa") instead of showing the `FULL` code; the CSVs and
  JSON keep the English codes. Month names come from fixed lists, not
  the process locale.
- **Where in this repo:** `analysis/figures.py` (`TEXT_EN`, `TEXT_ES`,
  `ROW_LABELS_ES`, `MONTHS_ES`, `render_figures()`),
  `tests/test_analysis_outputs.py`, `docs/method.md` §12,
  `docs/figures/logistic_2024/`.
- **Amended (#131):** the figures follow the EMAS artwork rules (EPS,
  600 dpi TIFF and PDF; PNG dropped; Liberation Sans, 8–12 pt, panel
  labels). The non-`FULL` scenes in F1 are labelled "excluded (doubtful
  light), not fitted" («excluida (luz dudosa), no ajustada»), not
  "lower bound": they are `HIDDEN`, not `LOWER_BOUND`. If a future
  window holds `LOWER_BOUND` scenes, the label must say which status
  each marker has.
- **Amended (author's review of the Spanish labels, 2026-11-30):** the
  dropped scene is written as in F1 («Sin 11 dic 2024»), the robust
  losses say «escala 0.15» instead of the code name `f_scale`, the
  deviance axis uses SCR (suma de cuadrados de los residuos) and the
  cut-off reads «umbral al 95 %». The capitalised «Pérdida de Huber» and
  the decimal point stay.

## 23. The web draws F1 from the contract: `growth_curve`, not an image

- **Rule:** `series.json` carries `growth_curve` (contract 3.6.0), the
  main fit of `growth_fit` evaluated on every day of its window with its
  95 % bootstrap band, the 95 % profile interval of K and the fitted
  scenes. endho-web draws the linear panel of F1 from it with its own
  chart component; smolf renders no web image and endho-web computes no
  curve.
- **Why (A or B):** two ways to give the web the figure were weighed. A,
  smolf renders a web image (an SVG per language plus a manifest and a
  staleness check): it looks like matplotlib, not like the site, has no
  hover, and needs two files per language kept in sync. B, smolf
  publishes the data and the site draws it: the chart matches the
  site and the simulator beside it, and the site still only plots
  published numbers. B was chosen by the author.
- **Why in the contract, not a separate file:** the chart, the
  simulator's r and the series then come from one publish, and cannot
  disagree. A separate file from `smolf analysis logistic` would be a
  second source that can fall behind the publish and need its own
  staleness check. The cost is about 4 s more per publish (2000
  bootstrap refits, measured on the committed window).
- **Why beside `growth_fit`, not inside it:** `growth_fit` is closed
  (`additionalProperties: false`) in the 3.5.0 schema, so a 3.5
  validator would reject new keys there. A required nullable top-level
  block follows the ruling of §13 (amended): older minor schemas ignore
  it. It is `null` exactly when `growth_fit` is.
- **Scope:** only the main fit enters the contract. The additive and
  K-fixed curves stay in the article figure and in
  `logistic.json`/CSVs. The band percentiles are rounded to 2 decimals
  and may differ in the last digits across platforms.
- **Where in this repo:** `analysis/outbreak_2024.py` (`growth_curve()`),
  `publish/documents.py`, `schemas/`, `tests/test_publish.py`,
  `docs/contract.md`, `docs/method.md` §12.

## 24. Dark soil below the day's level is water

- **Rule:** after the substrate test and the haze pass, a soil pixel
  becomes water when its flood stage is at or below the day's SIH level
  (no margin), B11 is below `SOIL_WATER_SWIR_MAX = 0.10` and B08 is below
  `NIR_WATER_MAX = 0.12`. No level, flood map or curve, or a grid
  mismatch: nothing changes.
- **Why:** the Stage 0 soil rule tests ratios and NSD, never brightness.
  Over near-black water the ratios divide by almost zero and look like
  soil: on 2026-12-16 (level 2017.94 m, 0 ha of expected bed) it labelled
  125.75 ha of open shore water as soil (#141).
- **Why both conditions:** the flood map does not place the shoreline to
  the metre, so the level alone would erase bright sediment; brightness
  alone would erase dark sediment above the level.
- **Why last and not in Stage 0:** Stage 0 soil anchors the substrate
  test. Correcting it there returns nearby mat to hyacinth and moves the
  corrected total by up to 17.44 ha in one scene. Applied last, only soil
  → water moves, so no published hyacinth figure changes. The cost:
  vegetated pixels that a false anchor turned into soil stay soil (3.00 ha
  on 2026-12-16). Whether they are floating mat is not verified.
- **Regime moves with soil:** over the 472 scenes of the final run 34 leave
  EXPOSED_BED (27 to TURBIDITY, 7 to clean); against the author's reference
  that is 33 new regime differences, which the identity gate reports but
  does not fail on. Only seven of the 34 had a full reservoir (less than
  5 ha of expected bed). Twenty had 5–47 ha of expected bed, less than the
  soil they reported. The last seven have more than 50 ha (2020-09-03,
  2020-12-12, 2021-05-21, 2021-05-31, 2021-06-20, 2023-01-31, 2025-03-06):
  their soil was 50–59 ha and falls to 37–49 ha, under
  `REGIME_SOIL_MAX_HA = 50`. A regime other than
  EXPOSED_BED therefore does not prove that no bed is exposed. The quality
  light, bed correction and hyacinth do not read the regime.
- **Rejected:** a narrower `BORDER_ZONE_M` (50 m leaves 54.87 ha on
  2026-12-16 and loses most of the real dry-season soil); dropping only
  clipped bands (leaves 33.22 ha).
- **Where in this repo:** `config.py` (`SOIL_WATER_SWIR_MAX`),
  `classify/pipeline.py` (`classify(..., submerged=)`), `hydro/bed.py`
  (`load_day_masks()`), `experiments/border_soil.md`,
  `tests/test_regression_scenes.py`.

## 25. Sentinel-1 from OPERA RTC-S1: a separate path for the digital twin

- **Rule:** smolf builds a Sentinel-1 water-hyacinth series from OPERA
  RTC-S1 (NASA/JPL, distributed by ASF), read directly: catalogue from
  NASA CMR, bands from ASF, no Planetary Computer and no co-registration.
  The path is separate from the optical one: it never feeds `classify()`,
  the optical series, `series.json` or `latest.json`. Its outputs are a
  series, DESC-only medians and heatmap, a per-date viewer archive for
  endho's digital twin (signed-in specialists, never the homepage) and a
  `series_s1.csv` in the download bundle. Built in smolf 0.18.0 (#147,
  stages #148–#152).
- **What it is:** a proof of concept for specialists, and a mature
  product for what it measures. Its figures neither improve nor replace
  the Sentinel-2 figures. On a date with a GOOD optical scene the optical
  figure takes precedence; only DESC passes (relative orbit 41, 06:33
  local) are official; ASC passes (orbit 78, 18:48 local) are kept in the
  series with `ASC_LATE` and never shown.
- **Why OPERA directly:** in the author's research the OPERA series is
  non-inferior to the co-registered Planetary Computer one on DESC
  (RMSE ratio 1.004, 95 % CI 0.987–1.022, margin 1.05) and drops the
  co-registration step and a second provider.
- **Why ASC is never official:** with a full reservoir and a mat above
  300 ha, ASC reads SAR/PlanetScope 0.83 (−110 ha per pass) and places the
  mat ~750 m south-west in 97 % of passes; no threshold fixes it.
- **Exposed bed with smolf's hydrology:** the S1 bed correction and the
  level regime that picks the threshold use `hydro/` (flood-stage map,
  stage–area curve, SIH levels), not the author's copies. Identity with
  the author's series v2026-12-17 (911 passes, 460 official) is required
  on the raw figures; the corrected figures are reported as a measured
  tolerance. Measured on 2026-12-17 on the 904 reference passes up to
  2026-11-24, the end of the committed SIH record (the last 7, through
  2026-12-14, need `smolf levels update`): smolf's inputs give the same
  level and level-plus-margin, and the same expected bed (max |Δ|
  0.00 ha) when the flood map is compared with the level in float32, as
  the author does. `correct_bed` compares in float64 and counts one
  more pixel (+0.01 ha) on 168 of them; none crosses the 50 ha regime
  cut or the 30–70 ha limit band, so no pass changes regime. Two flags
  read the corrected figure, not the raw one: `DESC_DRY_LARGE` (over
  300 ha in LECHO) and `DESC_MAT_HIGH` (over 700 ha with a full
  reservoir), so a corrected difference can move them. The closest
  reference passes sit 0.91 ha under 700 ha (2024-12-26, 699.09 ha) and
  1.70 ha over it (2026-10-30, 701.70 ha), and no LECHO pass is within
  52 ha of 300 ha, so a corrected difference under 0.9 ha moves none.
- **Dates:** a pass is dated by its UTC acquisition day, as in the
  reference, and its SIH level and regime are read on that date. An ASC
  pass at 00:48 UTC is 18:48 local on the day before; reading the level
  of the local day instead changes the regime of 4 of the 447 ASC passes
  up to 2026-11-24 and the 30–70 ha limit band of 7, so their raw
  figures would no longer match.
- **Grid:** S1 is classified on the flood map's 10 m grid (882×578,
  rows × columns), the author's 881×576 S1 grid plus one row north and
  one column on each side, west and east, on the same lattice (no staged
  pixel falls in them), so `correct_bed` runs unchanged. OPERA is still
  read on the author's fixed 30 m window, 494×392 pixels from (455370,
  2232360): the 881×576 grid plus 3000 m on each side, on OPERA's native
  lattice. The content sha256 the identity gate compares hashes `vv30`
  and `vh30` with their shape, so a window derived from the 882×578
  grid, whose corner is off the 30 m lattice, would change every sha.
  The CMR search box is the author's fixed (−99.40, 20.08, −99.30,
  20.18), not the reservoir's bounding box: CMR returns the bursts that
  intersect the box, and the reservoir's box (−99.398, 20.082, −99.343,
  20.161) drops burst `T078-165505-IW3` of the 2017-01-04 pass, which the
  reference lists, so its granules and sha would no longer match.
  The effective resolution is OPERA's 30 m, and maps and derived
  products say so.
- **Contract:** no field of `series.json` or `latest.json` changes;
  only their `schema_version` value moves to 3.7.0, as does that of
  `publish.json` and the `schema_version` column of the download CSVs.
  The S1 viewer archive is the only S1 output inside the contract: it is
  described by its own JSON Schemas in `schemas/`, released as schema
  3.7.0, so endho can validate it (#122). Stage 4 adds this kind of
  minor bump (new schemas, no field change) to the versioning rules of
  `docs/contract.md`, which today allow only an optional field or a
  photo rendering change.
- **Rejected:** S1 figures in `series.json`, `latest.json` or on the
  homepage; filling OPERA gaps with Planetary Computer passes (different
  thresholds); copying the author's hydrology inputs.
- **Measured on the classifier (#150):** on the author's 911 cached
  passes, `classify/s1.py` gives the same raw hectares, threshold,
  alternative-regime hectares, `official_use` and flags on 911 of 911.
  The corrected hectares differ on 57 passes by at most 0.02 ha (the
  float64 bed comparison above): that is the corrected tolerance.
  `smolf gate s1-identity` (#151) gates the first group, plus granules
  and content sha256, on all 911 reference passes and only reports the
  corrected differences; the first frontier series built from the
  reference's passes passed it 911/911 (series sha256 `ce1a21b8…`).
- **Where in this repo:** `sources/opera.py`, `classify/s1.py`
  (`S1Settings` in `config.py`, kept out of `Settings` so the optical
  config hash does not move), the S1 series (`s1/series.py`, `smolf s1
  series build`) and its identity gate (`s1/gate.py`, `smolf gate
  s1-identity`, reference extract in `tests/reference/`), the DESC
  medians and presence heatmap (`s1/derived.py`, `smolf s1 derive`), the
  viewer archive (`publish/s1_viewer_export.py`, `smolf export
  s1-viewer`, schemas `s1_viewer_index` and `s1_viewer_figures`) and
  `series_s1.csv` in the download bundle (`publish/export.py`); the
  class maps both rebuild from the S1 cache live in `s1/maps.py`.
- **Derived products and viewer (#152):** the medians and the heatmap
  use the passes the official figure comes from: DESC, with data, the
  bed correction applied and no `PARTIAL_COVERAGE` (460 of the 911
  reference passes, all official ones). The viewer has one folder per
  official pass; `optical_good_same_day` reads the GOOD scenes of the
  latest verified optical publish and is null after its last date, so
  a pass newer than the publish never claims there was no optical scene.
  A series row keeps figures, not maps: each map is re-classified from
  the cache (deterministic) and refused unless it reproduces the row's
  raw and removed hectares, which keeps the archive from storing a second
  copy of every class map.
