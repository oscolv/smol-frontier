# Logistic study (`smolf analysis logistic`)

`smolf analysis logistic` (since v0.16.0) fits the logistic growth A(t) = K / (1 + ((K − A0)/A0) e^(−rt)) to `hyacinth_corrected_ha` of the `FULL` scenes of a finished publish from 2024-07-29 to 2025-01-15. It writes 25 files since v0.17.0 (19 at v0.16.0: PNG and PDF figures) into `outputs/analysis/logistic_2024/`: `logistic.json` (r, K, A0, profile intervals, fit quality, forward check, diagnostics, the environment), `models.csv`, `robustness.csv`, `profiles.csv`, `band.csv` (bootstrap band), the figures `F1_fit`, `F2_robustness_r` and `F3_profiles` as EPS, 600 dpi TIFF and PDF since v0.17.0 (PNG and PDF at v0.16.0) in English and Spanish (`*_es`), `README.txt` (ASCII) and `SHA256SUMS` (over the other 24; the other 18 at v0.16.0). It checks the publish the way `export series-csv` does and never touches the network. The output directory is replaced atomically. Exit codes: 0 written (stdout `analysed: <out>`); 2 the publish cannot be verified, `--run` is not its run, or `--out` is a file, inside the publish dir or holds a file the analysis does not own; 3 too few scenes; 4 a required fit did not converge or sits on a bound; 5 matplotlib missing. A refusal prints one `refused: …` line on stderr, nothing on stdout, and writes nothing. The study is outside the data contract, but `series.json` `growth_fit` (contract 3.5.0) carries the same r, and `growth_curve` (3.6.0, since v0.17.0) the curve, band and fitted scenes of F1.

## Sub-features

- `analysis-default` writes the study from the default publish dir into `$SMOLF_DATA_DIR/outputs/analysis/logistic_2024/`.
- `analysis-again` rewrites it byte for byte.
- `analysis-run-mismatch` refuses a `--run` that is not the publish's run.
- `analysis-inside`, `analysis-tamper` and `analysis-old-contract` refuse an `--out` inside the publish dir, a tampered publish, and a 3.5.0 publish without `growth_curve`.
- `analysis-foreign` refuses an `--out` that holds a file the analysis does not own.
- `analysis-out-file` refuses an `--out` that is a regular file.
- `analysis-few` exits 3 when the window has fewer than 8 `FULL` scenes.
- `analysis-bound` exits 4 when the fit sits on a parameter bound.

## How to get to it (user POV)

- Run `smolf analysis logistic [--run <run_id>] [--from <publish dir>] [--out <dir>]` after `smolf publish`.

## Driving it with smolf-verify

Preconditions:

- A successful default publish in this run, written by the same smolf release (see publish.md). No network. Each run takes about 25 s (2000 bootstrap fits).
- The `tampered` and `old` publish copies from export.md, and `P=$RUN/data/outputs/publish`, `A=$RUN/data/outputs/analysis/logistic_2024` below.

- **Default.** Run `$V run "$RUN" analysis-default -- analysis logistic`. `.rc` `0`, `.out` `analysed: $A`, `.err` empty, 26 s on 2026-12-02 at v0.17.0 (26 s on 2026-11-30 at v0.16.0). `ls $A` shows the 25 files above (19 at v0.16.0), `(cd $A && sha256sum -c SHA256SUMS)` gives 24 `OK` (18 at v0.16.0), and `README.txt` is ASCII. `jq -c '[.n,.r_per_day,.r_ci95,.doubling_days,.k_ha,.k_ci95,.a0_ha,.rmse_ha,.r_squared,.loo_rmse_ha,.aicc,.profile_cutoff,.t0]' $A/logistic.json` gives `[17,0.044118,{"high":0.053821,"low":0.036413},15.71,766.48,{"high":946.54,"low":650.24},22.513,92.46,0.8912,105.6,198.672,4.83,"2024-07-29"]` and `jq -c .forward` gives `{"bias_ha":-44.91,"bias_se_ha":47.32,"cut":"2024-11-21","n":8,"rmse_ha":133.02}` (run `20261202T211939`, v0.17.0, 2026-12-02, as for run `20261130T152041` at v0.16.0; the values of `docs/method.md`). `models.csv` has 4 rows and `robustness.csv` 3. `run_id` and `smolf_version` name the publish's run and the running release. The contract carries the same fit: `diff <(jq -S .growth_fit $P/series.json) <(jq -S '{column,error_model,window,n,r_per_day,r_ci95,doubling_days,doubling_ci95,k_ha,rmse_ha}' $A/logistic.json)` is empty. Save `(cd $A && sha256sum *)`.
- **Again.** Run `$V run "$RUN" analysis-again -- analysis logistic`. `.rc` `0`, and every saved hash matches, figures included.
- **Run mismatch.** Run `$V run "$RUN" analysis-run-mismatch -- analysis logistic --run 19990101T000000 --out "$RUN/data/a-r"`. `.rc` `2`, `.err` `refused: --run 19990101T000000 is not the run of the publish in $P (<run_id>)`.
- **Inside the publish dir.** Run `$V run "$RUN" analysis-inside -- analysis logistic --out "$P/a"`. `.rc` `2`, `.err` `refused: --out $P/a is inside the publish directory $P`.
- **Tampered publish.** Run `$V run "$RUN" analysis-tamper -- analysis logistic --from "$RUN/data/tampered" --out "$RUN/data/a-t"`. `.rc` `2`, the same `does not match its publish.json entry` line as `export-tamper`.
- **Older contract.** Run `$V run "$RUN" analysis-old-contract -- analysis logistic --from "$RUN/data/old" --out "$RUN/data/a-o"`. `.rc` `2`, `.err` `refused: series.json fails its schema: <root>: 'growth_curve' is a required property` (measured 2026-12-02; the 3.4.0 copy of export.md's note gives the same line with `'growth_fit'`).
- **Foreign file.** `echo x > $A/notes.txt`, then run `$V run "$RUN" analysis-foreign -- analysis logistic`. `.rc` `2`, `.err` `refused: --out $A holds a file the export does not own: notes.txt`, after the whole study (26 s on 2026-12-02, 23 s on 2026-11-30). Every saved hash still matches. Remove `notes.txt` afterwards.
- **File as out.** `touch "$RUN/data/afile2"`, then run `$V run "$RUN" analysis-out-file -- analysis logistic --out "$RUN/data/afile2"`. `.rc` `2`, `.err` `refused: --out $RUN/data/afile2 exists and is not a directory`, also after the whole study (26 s on 2026-12-03).
- **Too few scenes.** Make a consistent copy with every `FULL` scene of the window set to `LOWER_BOUND`, re-hashed into its `publish.json` as in export.md's Older contract: `cp -r "$P" "$RUN/data/few"; jq '(.scenes[]|select(.date>="2024-07-29" and .date<="2025-01-15" and .display_status=="FULL")|.display_status)="LOWER_BOUND"' "$P/series.json" > "$RUN/data/few/series.json"`, then the `H=…; jq --arg h "$H" …` re-hash. Run `$V run "$RUN" analysis-few -- analysis logistic --from "$RUN/data/few" --out "$RUN/data/a-f"`. `.rc` `3`, `.err` `refused: 0 FULL scenes in 2024-07-29..2025-01-15, need at least 8`.
- **Fit on a bound.** The same copy-and-re-hash into `$RUN/data/bound`, multiplying those scenes' `hyacinth_corrected_ha` by 10 instead (`|= (.*10*100|round/100)`). Run `$V run "$RUN" analysis-bound -- analysis logistic --from "$RUN/data/bound" --out "$RUN/data/a-b"`. `.rc` `4`, `.err` `refused: logistic fit: k = 3000 sits on its bound [50, 3000]`.
- None of the refusals creates its `--out` (`$RUN/data/a-*`, `$P/a`) or leaves a staging entry.

## Gotchas

- Exit 5 (`refused: install the figures extra: uv sync --extra figures`) cannot be driven here: matplotlib is in the `figures` extra and in the default `dev` group, so the `uv sync --frozen` of `new --ref` installs it. The test suite covers it. It is checked first, before the publish is read.
- The order of checks is matplotlib, the publish (hashes, schemas, one run), `--run`, `--out` inside the publish or a broken link, then the study, and only then the `--out` directory checks (a regular file, a foreign file), so `analysis-out-file` and `analysis-foreign` refuse after the full study.
- After upgrading smolf, re-run `smolf publish` first: a 3.5.0 publish (before v0.17.0) has no `growth_curve` and a 3.4.0 one no `growth_fit`, so both are refused (exit 2), like `export`.
- Exit 3 also covers a non-positive area in the window and too few scenes around the forward cut; read the `refused:` line.
- The expected values hold only while the window's `FULL` scenes match the run above; check `n` first. The same publish on the same platform with the locked environment gives byte-identical files; on another platform the rounded values should match but the figure bytes and band percentiles may differ (`logistic.json` `environment` records the platform and versions).
- matplotlib keeps its font cache in `~/.cache/matplotlib`, outside the checkout and the data dir.
- The daily job does not run it (see daily-job.md).
