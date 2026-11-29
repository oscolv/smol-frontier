# Hydrology inputs in the download bundle — design

## Intent

A researcher who downloads the series from endho.mx/datos should also get
every hydrology input the exposed-bed correction uses, so they can rerun
or check it without cloning the repo. The author wants all of them
downloadable, even the ones only needed to rebuild the flood-stage map.

## Goals

- `smolf export series-csv` writes one more file, `hydro_inputs.zip`, next
  to `reservoir_outline.zip`.
- The zip holds, byte for byte:
  - `flood_stage.tif`, `flood_stage.tif.json`
  - `stage_area_curve.csv`, `stage_area_curve.csv.json`
  - `ENDHD.csv`, `ENDHD.csv.json` (the level record smolf reads,
    `paths.levels_read_path()`: the refreshed copy under
    `$SMOLF_DATA_DIR` when present, else the committed one)
  - `gsw_occurrence_endho_v1_4_2021.tif`
  - a short English `README.txt`: what each file is, its source and
    licence (SIH/CONAGUA; JRC Global Surface Water v1.4, CC BY 4.0,
    Pekel et al., 2016; the derived curve and map CC BY 4.0, same holder
    as the bundle), and the removal rule in a few lines (cushion =
    max(model error, half the bootstrap CI width); margin = stage whose
    area exceeds the day's area by the cushion, never below the level;
    hyacinth is removed where flood stage > level and > margin).
- `SHA256SUMS`, `README.txt` and `LEEME.txt` list and describe the zip;
  `docs/downloads.md` documents it and amends "computes nothing new":
  the bundle now also carries the committed hydrology inputs as is.
- Changelog line under `## [Unreleased]`; release as smolf 0.15.0,
  contract unchanged.

## Non-goals

- No contract or schema change; nothing new in `publish.json`.
- No new per-scene column (e.g. `margin_m`) and no vectorised flood map.
- No change to the correction itself.

## Approaches

- **A (chosen): one `hydro_inputs.zip` inside the existing bundle** —
  same pattern as `reservoir_outline.zip`, one checksum, endho-web already
  serves `outputs/downloads/`.
- B: the seven files loose in `outputs/downloads/` — 13 files, loose
  `.json` files confusable with the contract's.
- C: a new `smolf export hydro` into `outputs/hydro/` — endho-web would
  need a new folder and bump automation changes, for no gain.

## Builder's calls (Claude's proposals)

- Guard, like the outline's area check: the export refuses if any
  non-null `level_m` in `series.json` differs from the level record at
  that date (rounded to 2 decimals), so the zip never ships a record
  that disagrees with the published series. A record that only grew
  newer days passes.
- Deterministic zip: fixed member order, timestamps = `latest.json`'s
  date, regular file mode 0644 (the committed GSW tif is 0600 on disk).
- Zip helper lives next to `publish/outline.py` (e.g.
  `publish/hydro_inputs.py`); paths come from the existing module
  constants (`DEFAULT_FLOOD_PATH`, `DEFAULT_CURVE_CSV_PATH`,
  `DEFAULT_GSW_PATH`, `paths.levels_read_path()`).
- Size: about 1.5 MB uncompressed.
