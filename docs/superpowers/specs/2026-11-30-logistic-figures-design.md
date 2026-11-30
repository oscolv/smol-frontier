# Logistic study figures: EMAS article set and web data (#131)

## Intent

The 2024 outbreak study (#123, `smolf analysis logistic`) produced F1–F3 in
English and Spanish as a first draft. Two readers now need them:

- **The article**, to be submitted to *Environmental Monitoring and
  Assessment* (EMAS, Springer). Its figures must follow EMAS artwork rules.
- **endho-web**, the "Gemelo digital → Modelo logístico" section (an online
  simulator whose r already comes from `growth_fit`). It shows one figure:
  the linear panel of F1, so a visitor sees where the simulator's r comes
  from. endho-web draws it with its own chart component (its look, phone
  width, hover, es/en texts), from numbers smolf publishes. endho-web never
  computes a curve.

## Goals

1. Article figures F1–F3 that meet EMAS artwork rules.
2. `series.json`'s `growth_fit` carries everything endho-web needs to draw
   the linear F1 panel: the fitted points, the excluded (lower-bound)
   points, the main curve and its 95 % band, per day (contract 3.6.0).
3. The Spanish figure labels are reviewed and approved by the author.

## Non-goals

- No web image (SVG/WebP) from smolf, no dark-mode variant, no figure
  manifest for endho-web: endho-web draws from the contract.
- No alternative-model curves (additive, K fixed) in the contract; they stay
  in the article figure and in `logistic.json`/CSVs.
- No change to the fit, the window or any golden value.
- endho-web's chart itself is endho-web's work (a request note for it is in
  scope, the component is not).

## Anti-goals

- The web curve disagreeing with the article or with the simulator's r:
  both must come from the same publish.
- Golden values moving (n 17, r 0.04412, CI 0.0364–0.0538, K 766.5 ha).

## Constraints

### EMAS artwork rules
Source: <https://link.springer.com/journal/10661/submission-guidelines>
(read 2026-11-30).

- Vector: EPS preferred, fonts embedded. Halftone: TIFF. Combination art:
  ≥ 600 dpi.
- Widths 84 mm or 174 mm, height ≤ 234 mm.
- Helvetica or Arial, 8–12 pt at final size, consistent size; contrast
  ≥ 4.5:1.
- Lines ≥ 0.3 pt. RGB. Readable in black and white (line style plus colour).
- Panels labelled a, b, c. No titles or captions inside the figure; captions
  go in the manuscript text.
- File names `Fig1.eps`, `Fig2.eps`, ….

### Project
- Golden values unchanged; `tests/test_outbreak_2024.py` still passes.
- Band percentiles can differ in the last digits across platforms
  (`logistic.json` already records `environment`); the contract rounds them
  to 2 decimals (ha), like other hectare fields.
- Adding fields to `growth_fit` is a minor contract change: schema 3.6.0,
  smolf 0.17.0, CHANGELOG `Contract:` line, `docs/contract.md`.
- Spanish text stays inside the marked block of `analysis/figures.py`
  (`docs/decisions.md` 22).
- Regenerate figures from a 3.6.0 publish in a scratch `SMOLF_DATA_DIR`,
  never into `outputs/`. One commit per figure iteration.

## Approaches considered

For the web figure:

- **A. smolf renders a web image** (SVG per language, manifest, staleness
  check). endho-web only places it. Costs: matplotlib look unlike the site,
  no hover, two files per language, a manifest to keep in sync.
- **B. smolf publishes the data, endho-web draws it.** *Chosen by the
  author.* The chart matches the site and the simulator next to it; the
  site still computes nothing, it plots published numbers.

Where B's data lives:

- **1. In the contract, `growth_fit` (3.6.0).** *Chosen.* The chart, the
  simulator's r and the series come from one publish; ~4 s more per
  publish (2000 bootstrap refits, measured on the committed window).
- **2. A separate file from `smolf analysis logistic`.** Rejected: a second
  source that can fall behind the publish and needs its own staleness check.

## Design (decided)

### Article set (English)
- Font: **Liberation Sans** (metric-compatible with Arial, reproducible on
  Linux), embedded (TrueType, `pdf.fonttype`/`ps.fonttype` 42).
- Exports per figure: EPS and TIFF (600 dpi, RGB); PDF kept for review. PNG
  dropped.
- Width 174 mm; heights within 234 mm.
- Panel labels (a), (b) on F1 and F3; no titles inside.
- The non-FULL scenes in F1 are relabelled "excluded (doubtful light), not
  fitted" (es: «excluida (luz dudosa), no ajustada»), not "lower bound":
  they are HIDDEN, not LOWER_BOUND (author, 2026-11-30). If a future window
  holds LOWER_BOUND scenes, the label must say which status each marker is.
- Text 8–12 pt at final size; lines ≥ 0.3 pt; series distinguishable by
  line style as well as colour.
- File names follow EMAS (`Fig1.eps` …) in the article set.

### Spanish set
Same content and styling as the article set, Spanish labels. The author
reviews the wording (e.g. "Pérdida de Huber" capitalisation, "escena
completa" vs the `FULL` code) before it is committed.

### Contract 3.6.0: `growth_curve`, next to `growth_fit`
Changed while planning (Claude's call): the data goes in a new top-level
`growth_curve` object, not inside `growth_fit`. `growth_fit` is
`additionalProperties: false` in the 3.5.0 schema, so new fields inside it
would make every 3.5 validator (endho-web's copy included) reject a 3.6
`series.json`; the top level accepts unknown fields, so a new field there
keeps the change minor. `growth_curve` is null exactly when `growth_fit`
is null. Fields:

- `a0_ha`: A0 of the main fit (2 decimals). t = 0 is `window.start`.
- `points`: the fitted scenes only (the n FULL scenes in the window),
  sorted by date — `date`, `ha` (`hyacinth_corrected_ha`). The non-FULL
  scenes F1 shows (all HIDDEN in the 2024 window) are not in the contract:
  the site never shows HIDDEN scenes (author, 2026-11-30).
- `curve`: one entry per day from `window.start` to `window.end`
  inclusive (171 days for the 2024 window): `date`, `ha` (main fit),
  `band_low_ha`, `band_high_ha` (95 % residual-bootstrap band, B = 2000,
  seed 20241216, same as `band.csv`).

The values equal the matching rows of `logistic.json` / `band.csv` when the
study runs on the same publish.

### endho-web hand-off
A request note for endho-web: the new fields, what each draws (points
fitted vs lower bound, main curve, band, shaded window), and that the
alternative curves are not part of the web figure.

## Calls made after the builder check (Claude's, for the author to check)

- **Font in the build:** vendor Liberation Sans Regular and Bold (SIL OFL
  1.1, licence file alongside) in the package and register them with
  `matplotlib.font_manager.addfont`; figure rendering fails if the font
  does not resolve, so a silent fallback can never ship.
- **Band failure:** partial failures publish the percentiles of the
  successful refits, plus `band_replicates` (refits used). If none
  succeeds, `curve` keeps `ha` and the two band fields are null; the
  publish does not fail and `growth_fit` is not nulled for it.
- **Spanish set formats:** same exports as the English set (EPS, TIFF,
  PDF).
- **Spanish review:** a blocking checkpoint before the Spanish figures are
  committed; the author reviews rendered PNG previews plus the list of
  strings in the marked block.
- **endho-web note:** a GitHub issue on endho-web, opened after this merges
  and only with the author's OK.
- **Release:** a separate `chore(release)` PR (smolf 0.17.0, contract
  3.6.0), as in previous releases.
- **Platform variation:** nothing compares `series.json` bytes across
  machines; band values are rounded to 2 decimals and the possible
  last-digit difference is documented in `docs/contract.md`.

## Left to the builder

- Exact field names and JSON shape inside `growth_fit` (keep the schema's
  style: `additionalProperties: false`, descriptions, "Since 3.6.0").
- How the publish reuses the study code for the band (share with
  `run_study`, do not duplicate the bootstrap).
- Whether the article file naming (`Fig1.eps`) lives in `smolf analysis
  logistic` output or only in the committed `docs/figures/` copy.
- Figure sizes within the EMAS limits; legend placement.
- Tests: schema validation of the new fields, golden check that `curve`
  and `points` match `band.csv` / the window on the committed fixture,
  figure file names and formats.
