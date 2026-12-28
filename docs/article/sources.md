# Source of every number in the manuscript

Section numbers are those of [`manuscript.md`](manuscript.md). "Script" is
`experiments/article_series.py`, which reads only committed files and writes
`docs/article/tables/`. S2 series:
`tests/reference/serie_2017-01-01_2026-12-31_v2026-11-19.csv`. S1 series:
`tests/reference/s1_serie_sar_2017-01-01_2026-12-14_v2026-12-17.csv`.

| Section | Number | Source |
|---|---|---|
| 2 | 1261.75 ha polygon, occurrence ≥ 25 % | `data/aoi/`, `src/smol_frontier/aoi.py`, `tests/test_aoi.py`; `docs/provenance.md` |
| 2 | Crest 2018.00 m, 182.0 hm³ | `config.py` `CURVE_ANCHORS` (quoting SRH, n.d.) |
| 2, 6 | Yearly minimum levels 2004.16–2007.31 m (2019–2024); 2017.08 m (2026) | `data/hydro/ENDHD.csv` |
| 2 | Location, 1947–1952, wastewater since the early 1970s | Literature: Pedrozo-Acuña et al. (2026) |
| 3 | 468 scenes, 2017-02-06 to 2026-11-08 | S2 series |
| 3 | 911 passes, 460 descending official, their dates | S1 series (`fecha`, `uso_oficial`) |
| 3 | Orbit 41, 06:33 local time | `docs/decisions.md` 25 |
| 3 | SIH record to 2026-11-24 | `data/hydro/ENDHD.csv.json` |
| 4.2, 4.3 | All thresholds | `src/smol_frontier/config.py`, `classify/masks.py`; `docs/method.md` 3–7 |
| 4.4 | 12 226 pairs; model error 25–66 ha | `data/hydro/stage_area_curve.csv.json`; `config.py` `BED_CUSHION_MODEL_HA` |
| 4.4 | Highest flood stage 2017.41 m | `data/hydro/flood_stage.tif.json` (`stage_max`) |
| 4.5 | VH thresholds, 0.25 ha, regime cut 50 ha | `config.py` `S1Settings` |
| 4.6 | Gate limits 10 and 25 ha | `src/smol_frontier/gate.py` `PASS_MEDIAN_HA`, `PASS_P95_HA` |
| 4.1, 4.7 | About 940 points, preregistered | **Not in the repository**: the author's project brief; to be confirmed with P1 |
| 3 | End date 26 December 2026 | **Not in the repository**: the author's decision of 2026-12-28 |
| 4.8 | Window, cut date, fixed K | `src/smol_frontier/analysis/outbreak_2024.py` |
| 5.1 | S2 gate 0.01 / 0.11 / 0.43 ha, 468/468, 435/468 | `docs/method.md` 10 (the reports in `outputs/` are not committed) |
| 5.1 | S1 gate 911/911 | `docs/decisions.md` 25 |
| 5.1 | Sensitivity 0.00, 6.78, 22.68, 124.54 ha; 465 scenes | `experiments/sensitivity.md` |
| 5.2 | 2024-06-09: 434.35, 418.69, 15.66 ha, 2004.60 m | `docs/method.md` 8 |
| 5.3 | 378 FULL, 178 bed-free; Table 2 | Script, `tables/table2_annual.csv` |
| 5.3 | Areas of 2025-11-03, 2025-11-06, 2026-06-19, 2026-06-24 | S2 series |
| 5.3 | Same-day pairs, Table 3 | Script, `tables/table3_sensor_pairs.csv`, `tables/table3_sensor_pairs_summary.csv` |
| 5.4 | Observed 23.05 and 866.42 ha | `tests/fixtures/logistic_2024_window.csv` |
| 5.4 | r, K, intervals, RMSE, R², leave-one-out, ΔAICc, forward check, residual tests | `docs/method.md` 12, guarded by `tests/test_outbreak_2024.py` |
| 5.4 | Table 4 | Script (`run_study` on the committed window), `tables/table4_growth_models.csv` |
| 1, 6 | 6.4–7.3 % per day, 9.6–10.8 days | Literature: Prasetyo et al. (2021) |
| 6 | 900 and 443 ha | Press: Na'a (2026) |
| 7 | 3.00 ha on 2026-12-16 | `docs/decisions.md` 24, `experiments/border_soil.md` |

The abstract and conclusions repeat numbers from these rows, rounded. 96 % is
418.69 / 434.35 and the factor of 28 is 434.35 / 15.66.

Notes:

- The S2 series holds raw areas of the author's reference software. The
  repository's own code differs from it by at most 0.43 ha per scene.
- `docs/method.md` gives ΔAICc of about 16 between additive and log errors. That
  is the additive model against the best model (16.02). Against the main model
  the difference is 14.55, which the manuscript gives as about 15.
- Figs. 4 and 5 are 300 dpi renders of
  `docs/figures/logistic_2024/en/F1_fit.pdf` and `F2_robustness_r.pdf`
  (`pdftoppm -r 300 -png -singlefile`).
- References were checked against publisher, repository or library pages on
  2026-12-28, except Bates & Watts (1988) and SRH (n.d.), and the DOIs of
  Olofsson et al. and Stehman, which are cited as the repository and issue #135
  give them.
