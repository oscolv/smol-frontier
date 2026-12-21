# Sentinel-1 series (`smolf s1`)

The Sentinel-1 path (since v0.18.0) is a separate radar series read from OPERA RTC-S1. It never feeds the optical series, `series.json` or `latest.json`. `smolf s1 catalog` lists the passes from NASA CMR, `s1 fetch` caches them from ASF, `s1 classify` prints one pass, `s1 series build` classifies every catalogued pass into a run, `gate s1-identity` compares a run with the author's 911 reference passes, `s1 derive` writes the DESC medians and the presence heatmap, and `export s1-viewer` writes the per-date archive. `export series-csv` also copies the run's `series_s1.csv` into the download bundle (see export.md).

## Sub-features

- `s1-refusals` covers the refusals that need no pass cache.
- `s1-catalog` lists the passes of a date window; a second run adds nothing.
- `s1-fetch` downloads the catalogued passes; a second run reads nothing.
- `s1-classify` reproduces one reference pass.
- `s1-build` builds a series run from the catalogue.
- `s1-gate-small` fails the gate on a partial run and `s1-gate` passes it on the 911 reference passes.
- `s1-derive` writes the medians and the heatmap.
- `s1-viewer` writes the archive, `s1-viewer-again` keeps every folder, and `s1-viewer-foreign` and `s1-viewer-inside` refuse a bad `--out`.

## How to get to it (user POV)

- Run `smolf s1 catalog --start YYYY-MM-DD --end YYYY-MM-DD`, then `smolf s1 fetch [--workers N]`.
- Run `smolf s1 classify <pass id>`.
- Run `smolf s1 series build [--reference] [--resume <run_id>] [--workers N]`, then `smolf gate s1-identity [--run <dir>]`.
- Run `smolf s1 derive [--run <dir>] [--out <dir>]`.
- Run `smolf export s1-viewer [--run <dir>] [--from <publish dir>] [--out <dir>]` after `smolf publish`.

## Driving it with smolf-verify

Preconditions:

- Use a run of its own, `R1=$($V new --ref HEAD)`, **without** `--shared-cache`: passes are cached in `$SMOLF_DATA_DIR/cache/s1/passes/`, so a shared cache would write them into the real checkout's `data/cache/`, where `cleanup` does not remove them.
- `doctor --net` shows 200 for CMR. `s1 fetch`, and `s1 classify` on a catalogued pass that is not cached, also need a NASA Earthdata login in `~/.netrc` (host `urs.earthdata.nasa.gov`), which doctor does not check. Everything else runs from the cache.
- The small window below downloads 7 passes (about 30 s). The full gate needs all 911 (1.2 GB): copy the `.npz` files of a data dir that already has them into `$R1/data/cache/s1/passes/`, else report `s1-gate` as not driven.

Run the refusals first, before any `levels update`:

- **Refusals.** Each prints one line on stderr and nothing on stdout, and leaves `$R1/data/` empty.
  - `$V run "$R1" s1-badid -- s1 classify foo`: `.rc` `1`, `error: 'foo' is not an OPERA pass id (S1X_T041_YYYYMMDDTHHMMSS)`.
  - `$V run "$R1" s1-stale -- s1 classify S1D_T041_20261211T123329`: `.rc` `2`, `error: SIH level record ends 2026-11-24; no level for 2026-12-11. …`.
  - `$V run "$R1" s1-nocat -- s1 classify S1B_T041_20210510T123332`: `.rc` `1`, `error: … is neither in <catalog.csv> nor cached; run 'smolf s1 catalog' over its date`.
  - `$V run "$R1" s1-fetch-nocat -- s1 fetch` and `$V run "$R1" s1-build-nocat -- s1 series build`: `.rc` `1`, `error: no catalogue at <catalog.csv>; run 'smolf s1 catalog'`.
  - `$V run "$R1" s1-build-stale -- s1 series build --reference`: `.rc` `2`, `refused: SIH level record ends 2026-11-24; no level for 2026-11-26, …` (7 days).
  - `$V run "$R1" s1-gate-norun -- gate s1-identity`: `.rc` `1`, `error: no complete S1 run; run 'smolf s1 series build --reference'`.
  - `$V run "$R1" s1-derive-norun -- s1 derive` and `$V run "$R1" s1-viewer-norun -- export s1-viewer`: `.rc` `2`, `refused: no complete S1 run; run 'smolf s1 series build' first`.
  - `$V run "$R1" s1-catalog-down --block-host cmr.earthdata.nasa.gov -- s1 catalog --start 2021-05-01 --end 2021-05-20`: `.rc` `1`, `error: CMR unreachable: …` ending in `blocked by smolf-verify`.
- **Catalogue.** Run `$V run "$R1" s1-catalog -- s1 catalog --start 2021-05-01 --end 2021-05-20`. `.rc` `0`, `catalog: 7 passes found, 7 new; 7 catalogued (DESC 3, ASC 4) -> $R1/data/outputs/s1/catalog.csv`. Again: `7 passes found, 0 new`. `s1 series build` now exits 1 with `error: 7 passes are not cached (…); run 'smolf s1 fetch'`.
- **Fetch.** Run `$V run "$R1" s1-fetch -- s1 fetch`. `.rc` `0`, `fetch: 0 cached, 7 to read`, then one `[i/7] <pass id> <first 12 hex of its sha256>` line per pass, such as `S1B_T041_20210510T123332 565dee1185c0`. Again: only `fetch: 7 cached, 0 to read`.
- **One pass.** Run `$V run "$R1" s1-classify -- s1 classify S1B_T041_20210510T123332`. `.rc` `0`, and `.out` is `pass: S1B_T041_20210510T123332 (DESC, 2021-05-10)`, `sha256: 565dee11…`, `method: threshold_regime; threshold: -18.0 dB; regime: EXPOSED_BED`, `hyacinth raw: 212.04 ha; valid fraction 1.000`, `hyacinth corrected: 2.47 ha (level 2008.82 m, expected bed 520.02 ha)`, `official_use: True; flags: RATIO_COHERENCE_LOW`. It writes no output file.
- **Build.** Run `$V run "$R1" s1-build -- s1 series build`. `.rc` `0` in seconds, one `[i/7] <pass id> <ha> ha` line per pass, then `run: <run dir> (complete)` and `series_sha256: …; passes {'official': 3, 'passes': 7}`. The run dir under `$R1/data/outputs/s1/series/` holds `series_s1.csv`, `manifest.json` (`status` `complete`, `source` `catalogue`) and `passes/`.
- **Gate on a partial run.** Run `$V run "$R1" s1-gate-small -- gate s1-identity --run <run dir>`. `.rc` `1`, `Verdict: **FAIL**`, `7 / 911`, `Missing from the series: 904`, `Mismatches: 0`, and a last `report: …/outputs/identity_gate/s1_identity_<time>.md` line.
- **Derive.** Run `$V run "$R1" s1-derive -- s1 derive`. `.rc` `0`, `.out` `derived: $R1/data/outputs/s1/derived`, one `[i/3] <pass id>` line on stderr per DESC pass it keeps (DESC with data, bed correction applied, full coverage; all 3 DESC passes here). The directory holds `desc_annual.csv desc_monthly.csv presence_frequency.tif presence_frequency.png README.txt SHA256SUMS`, `sha256sum -c SHA256SUMS` gives 5 `OK`, and the 2021-05 row of `desc_monthly.csv` ends `2021-05,3,11.77,7.12,44.82,0.93,0.57,3.55`.
- **Full gate.** After copying the full cache in, run `levels update`, then `$V run "$R1" s1-build-ref -- s1 series build --reference` (about 3.5 min, `passes {'official': 460, 'passes': 911}`) and `$V run "$R1" s1-gate -- gate s1-identity`. `.rc` `0`, `Verdict: **PASS**`, `911 / 911`, 0 missing, 0 mismatches, 57 corrected-hectare differences of at most 0.02 ha (reported, not gated).
- **Viewer.** It needs a finished publish `$P` (publish.md), which may be another run's. Run `$V run "$R1" s1-viewer -- export s1-viewer --from "$P"`. `.rc` `0`, `.out` `exported: $R1/data/outputs/s1/viewer`, one `[i/n] built <date>_<pass id>` line on stderr per official pass (DESC with data) of the run it reads, and none for ASC. Without `--run` that is the newest complete catalogue run, here the 7-pass window: 3 folders (`2021-05-04`, `2021-05-10`, `2021-05-16`), even after `s1-build-ref`. Each folder holds `classified.webp figures.json`; `index.json` has `schema_version` `3.7.0`, the S1 `run_id`, and the publish's run under `optical`. `sha256sum -c SHA256SUMS` passes with two lines per folder plus two (8 here). A catalogue run over the whole record gave 462 folders in 105 s (2026-12-19).
- **Viewer again.** Save the hashes, run `$V run "$R1" s1-viewer-again -- export s1-viewer --from "$P"`: `.rc` `0` in seconds, only `kept <folder>` lines, every hash unchanged.
- **Viewer refusals.** With `notes.txt` in the archive, `$V run "$R1" s1-viewer-foreign -- export s1-viewer --from "$P"` exits 2 with `refused: --out … holds a file the export does not own: notes.txt` after the `kept` lines; remove it afterwards. `$V run "$R1" s1-viewer-inside -- export s1-viewer --from "$P" --out "$P/s1v"` exits 2 with `refused: --out … is inside the publish directory …`. Without `--from` and without a publish in `$R1`, it exits 2 with `refused: cannot read …/outputs/publish/publish.json: No such file or directory`.

## Gotchas

- `s1 derive`, `export s1-viewer` and `export series-csv` read the newest complete *catalogue* run and fall back to the newest `--reference` run only when there is none. `gate s1-identity` defaults to the newest reference run. Pass `--run` when the data dir holds more than the run you mean.
- `series_sha256` is not a stable golden value: `gmm_separability`, a diagnostic column, can round differently between two builds of the same cache (`1.538` and `1.539` for `S1B_T078_20181207T004807`, 2026-12-19). The gate does not compare that column, so compare runs with the gate.
- A cold fetch takes OPERA's latest production of each pass, and the gate compares granules and sha256. A pass reprocessed since the reference was frozen fails the gate without a smolf bug.
- `s1 catalog` merges: a narrower or later window never drops a pass. Delete `catalog.csv` to rebuild it.
- Run ids use local time, not UTC, as in `smolf series build`.
- `s1 classify` and `s1 series build` refuse a pass newer than the level record with exit 2, so run `levels update` first for recent passes.
- A rasterio `NotGeoreferencedWarning` (`features.py … _rasterize`) on stderr is known noise, as in the optical build.
- The daily job runs none of these commands.
