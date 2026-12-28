# Tables and figures of the article draft

    uv run python experiments/article_series.py

Writes Tables 2–4 (`docs/article/tables/`) and Figs. 1–3
(`docs/article/figures/`) of `docs/article/manuscript.md` in about 20 s. It reads
only committed files: the two reference series, the hydrology inputs and the
logistic window. It has no network access, classifies nothing and changes no
series.

**Bed-free scenes.** The committed optical series is raw. The exposed-bed
correction removes only hyacinth on pixels whose flood stage is above the level
plus margin (`hydro/bed.py`). When that margin reaches the highest flood stage of
the map, nothing can be removed and raw equals corrected. The script keeps those
scenes, and checks the rule against the raw and corrected columns of
`tests/fixtures/logistic_2024_window.csv`.

**Limits.** Exploratory and descriptive. Bed-free scenes are uneven over the year,
and Sentinel-1 thresholds were tuned partly on Sentinel-2, so the same-day
comparison is not a validation.
