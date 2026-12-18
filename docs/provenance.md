# Provenance

This project builds on the author's own prior research, disclosed below. No
code from earlier projects was copied or imported.

## Prior research

| Item | What it is | How it is used here |
|---|---|---|
| **SMOL research codebase** (private) | The author's 2024–2026 research pipeline for monitoring water hyacinth in Endhó Reservoir | **Not used.** Only its methodology (knowledge, not code) informed this implementation |
| **Classification methodology** | Two-stage Gaussian Mixture Model on spectral indices, exposed-bed correction from reservoir level, quality criteria. Manuscript in preparation (O. Olvera Neria et al.) | Re-implemented from scratch; thresholds documented with provenance in `config.py` |
| **Reservoir polygon** (`data/aoi/`) | Created by the author from JRC Global Surface Water v1.4, occurrence ≥ 25 % (Pekel et al., 2016, *Nature* 540:418–422) | Area of interest; reservoir area computed from it |
| **Reference time series v2026-11-19** (`tests/reference/`) | The author's Sentinel-2 series with the haze rescue (468 scenes, 2017–2026; CC BY 4.0 — see `tests/reference/LICENSE`; manuscript in preparation). The gold standard | **Validation only:** the identity gate checks the pipeline against it. Never used as model input |
| **Reference time series v2026-10-22** (`tests/reference/`) | The same series before the haze rescue (465 scenes, 2017–2026; first released in this repository under CC BY 4.0) | **Validation only:** the baseline for `smolf gate identity --baseline` (rescue off). Never used as model input |
| **Haze rescue** (smol PR #45) | The author's rescue of water hyacinth under thin haze: reference functions `mascara.neblina_vegetal` (haze over vegetation), `lecho.espejo_del_dia` (the day's water mirror), `classifier._asignar_neblina` and `classify(..., neblina_mask=)` (the frozen second pass); experiment log `docs/cc/guarda_ndvi_neblina_2026-11-18.md` | Re-implemented from scratch (`classify/masks.py::haze_vegetation`, `hydro/bed.py::load_day_masks`, `classify/gmm.py::haze_pass`); `CLOUD_NDVI_MAX` and its measured sensitivity in `config.py` |
| **Sentinel-1 method** (smol `sar/`, series v2026-12-17) | The author's OPERA RTC-S1 water-hyacinth method: CMR catalogue and pass grouping, Lee 3×3 at 30 m (ENL 3.74), VH threshold by orbit × level regime, MMU 0.25 ha, exposed-bed correction, DESC-only official figure; experiment logs `docs/sar/serie_v2026-12-17.md`, `opera_condiciones_2026-12-17.md`, `opera_directo_2026-12-17.md`, `decision_metodo_oficial_desc_2026-12-16.md`, `decisiones_fuente_regla_sar_2026-12-14.md` | Re-implemented from scratch with smolf's own hydrology (#147: `sources/opera.py`, `classify/s1.py`, `s1/series.py`); thresholds documented in `config.py` (`S1Settings`) |
| **Sentinel-1 reference series v2026-12-17** | The author's S1 series (911 passes of orbits 41/78, 2017-01-01 → 2026-12-14, 460 official DESC; frozen OPERA granules and content sha256 per pass) | **Validation only:** a reduced extract in `tests/reference/` (CC BY 4.0) is the reference of `smolf gate s1-identity` (raw figures, granules and sha256 must match; corrected figures reported). `smolf s1 series build --reference` takes its pass list and granules; it is never a classifier input |

The reference copies used by the identity gate are the author's reduced
validation extracts, with only the columns the gate reads — `fecha,
item_id, quality, regimen, valid_frac, lirio_denso_ha, interfase_ha,
lirio_total_ha, agua_ha, suelo_ha`:
`tests/reference/serie_2017-01-01_2026-12-31_v2026-11-19.csv` (468
scenes, plus `lirio_bajo_neblina_ha`, the hyacinth under haze; the default
reference) and `tests/reference/serie_2017-01-01_2026-12-31_v2026-10-22.csv`
(465 scenes; the `--baseline` reference). Areas are raw classifier output,
without exposed-bed correction. The fixed 30-scene gate sample
(`tests/reference/gate_scenes.csv`: `date, item_id, stratum`) was drawn
from v2026-10-22; all 30 item ids are also in v2026-11-19.

The Sentinel-1 extract
`tests/reference/s1_serie_sar_2017-01-01_2026-12-14_v2026-12-17.csv`
(911 passes) keeps only these columns: `fecha,
item_id, orbita, area_lirio_ha, lirio_corr_ha, uso_oficial, flags,
area_lirio_alt_ha, umbral_vh_db, regimen_cota, opera_granulos,
opera_sha256`. Flags keep the author's Spanish codes; the gate maps them
to smolf's (AGENTS.md glossary).

## Logistic growth study (2024 outbreak)

The study (`docs/method.md` §12, `docs/decisions.md` §21) fixes its
inputs in code; this is where they come from.

- **Window dates** (`analysis/outbreak_2024.py`, `WINDOW_START`,
  `WINDOW_END`, `FORWARD_CUT`): chosen by the author in issue #123 from
  this repository's own published series (run `20261119T200232`,
  `series_sha256` `a4f0473f…a91dad5`), not from prior research. 2024-07-29
  is the first scene after the 2024 refill (SIH level 2018.20 m, raw and
  corrected hectares equal); 2025-01-15 is the last scene before the
  late-January 2025 drop (740.70 → 595.44 ha on 2025-01-25). The 21
  window rows are committed as `tests/fixtures/logistic_2024_window.csv`.
- **The 2024-12-11 cross-check** (452.62 ha): the author's PlanetScope
  estimate for the same day, cited in issue #123. PlanetScope data are
  not in this repository and are not an input to any fit.
- **Profile cut-off** (`analysis/logistic.py`, `profile_cutoff()`): the
  F-based likelihood interval of nonlinear least squares,
  S(θ) ≤ S(θ̂)·(1 + F(1, n − p)/(n − p)), written as a deviance
  (Bates & Watts, 1988, *Nonlinear Regression Analysis and Its
  Applications*, Wiley). The coverage figures (χ²₁ = 3.84 about 0.91 at
  n = 17, the F cut-off 0.95) come from the author's simulation reported
  in issue #123; the simulation is not part of this repository.
- **The preliminary rate** 0.0426 d⁻¹ is the author's estimate in issue
  #121, compared with the study's interval only.

## Third-party data

- Sentinel-2 L2A: Copernicus Sentinel data (ESA), via Microsoft Planetary Computer / Earth Search.
- Sentinel-1 (#147): OPERA L2 RTC-S1 (NASA/JPL-Caltech), from modified Copernicus Sentinel-1 data (ESA), distributed by the Alaska Satellite Facility DAAC; catalogue from NASA CMR.
- Reservoir water level: public records of Mexico's National Hydrometric Information System (SIH).
- JRC Global Surface Water v1.4 occurrence (Pekel et al., 2016), for the reservoir polygon and `data/hydro/gsw_occurrence_endho_v1_4_2021.tif`.
