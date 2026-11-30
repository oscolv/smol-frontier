# Logistic growth study of the 2024 outbreak Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `smolf analysis logistic` fits the logistic growth model to the
2024 outbreak from a verified publish and writes the fit, its intervals,
the model comparison, the robustness checks and the article figures,
byte-identical for the same `series_sha256`; `series.json` gains the
`growth_fit` block (contract 3.5.0), which closes #121.

**Architecture:** A new `smol_frontier/analysis/` package. `logistic.py`
is the pure math (model, multistart fit, likelihood, AICc, profile
intervals, LOO, forward validation, diagnostics, bootstrap band) and knows
nothing about scenes. `outbreak_2024.py` holds the study's fixed choices
(window, column, models, robustness cases) as named constants, selects the
window from `series.json` scenes and assembles a `Study`; it also exposes
`growth_fit(scenes)`, the only thing publish calls. `outputs.py` turns a
`Study` into file bytes and writes them with `publish.export.write_export`;
`figures.py` renders F1–F3 with matplotlib (optional extra), imported
lazily.

**Tech Stack:** Python 3.11, numpy, scipy (`least_squares`, `brentq`,
`stats.f`, `stats.shapiro`), matplotlib (extra `figures`), typer, pytest.

**Spec:** GitHub issue #123 (`gh issue view 123`), builds on #121.

## Global Constraints

- Everything in English. Run with `uv run`. No network in tests.
- Input is the verified publish, read with
  `publish.export.read_publish(from_dir)` (its `series.json` scenes carry
  every field the spec reads from `series.csv`: `display_status`,
  `valid_frac`, `hyacinth_corrected_ha`, `hyacinth_raw_ha`).
- Selection: `display_status == "FULL"`, `2024-07-29 <= date <= 2025-01-15`,
  column `hyacinth_corrected_ha`; t in days, t = 0 at 2024-07-29.
  2024-12-11 stays in.
- Model `A(t) = K / (1 + ((K − A0)/A0)·exp(−r t))`; bounds
  r ∈ [1e-4, 1], K ∈ [50, 3000], A0 ∈ [0.1, 1000].
- Multistart grid (deterministic, all 27 combinations, kept in this order):
  r ∈ (0.01, 0.03, 0.1), K ∈ (500, 1000, 2000), A0 ∈ (1, 10, 100); a free
  parameter's start is skipped when it is fixed. `least_squares` with
  `xtol = ftol = gtol = 1e-15`, `max_nfev = 20000`; keep the lowest cost.
  This grid reproduces every control value below (checked against run
  `20261119T200232` while writing this plan).
- Residuals: log model `ln A_model − ln A_obs`; additive `A_model − A_obs`.
  Forward bias is `mean(pred − obs)`, its SE `std(ddof=1)/√n`.
- `ℓ = −n/2·(ln(2π·SSR/n) + 1)`, minus `Σ ln A_obs` for the log model.
  AICc with k = free parameters + 1.
- Profile cut-off `n·ln(1 + F₀.₉₅(1, n−p)/(n−p))`, p = free parameters of
  the model profiled (p = 3 → 4.830 at n = 17). Bounds by `brentq`; no
  crossing on a side → `None` (JSON `null`).
- Bootstrap: B = 2000, `numpy.random.default_rng(20241216)`, residual
  resampling in log space, each refit started from the main fit only.
- Every threshold/choice is a named module constant with a WHY comment
  (AGENTS.md); provenance in `docs/provenance.md`.
- Determinism: fixed rounding in every written number; matplotlib PNG
  `metadata={"Software": None}`, PDF `metadata={"CreationDate": None,
  "Producer": None}`, `svg.hashsalt` irrelevant (no SVG).
- matplotlib pinned `==` in `[project.optional-dependencies] figures` and
  in the `dev` group (same pin, newest release supporting Python 3.11).
- Exit codes of `smolf analysis logistic`: 0 written; 2 publish cannot be
  verified, `--run` mismatch, bad `--out`; 3 fewer than 8 scenes in the
  window; 4 a required fit did not converge or sits on a bound;
  5 matplotlib missing. Refusals write nothing.
- Commits: conventional messages, no trailers, only when the user asks;
  branch `feat/logistic-study-123`. Commit steps below apply only once the
  user has said to commit.

## Control values (golden; reproduced while planning)

Main (K free, log): n 17, r 0.04412 (CI 0.03641–0.05382), K 766.48
(CI 650.24–946.54), A0 22.513, RMSE 92.46 ha, R² 0.8912, LOO-RMSE 105.6,
AICc 198.672, doubling 15.71 d (12.88–19.04). Raw column: r 0.04408,
K 767.6.

| model | r | K | ΔAICc | LOO | fwd bias ± SE / RMSE |
|---|---|---|---|---|---|
| `k_free_log` | 0.04412 | 766.48 | 1.47 | 105.6 | −44.9 ± 47.3 / 133.0 |
| `k_free_additive` | 0.04303 | 792.88 | 16.02 | 106.7 | +190.3 ± 67.5 / 261.0 |
| `k_fixed_866_42` | 0.04040 | 866.42 | 0.00 | 101.1 | +40.4 ± 48.9 / 135.6 |
| `k_fixed_889_34` | 0.03968 | 889.34 | 0.78 | 103.9 | +53.6 ± 49.4 / 141.1 |

Robustness: `huber_0_15` 0.04203 / 826.0; `cauchy_0_15` 0.04121 / 847.1;
`without_2024_12_11` 0.04304 / 825.4. Durbin–Watson 2.66; Shapiro–Wilk
p 0.041 (0.623 without 2024-12-11). Forward: fit to ≤ 2024-11-21, 8
scenes predicted.

Tolerances: point estimates 1e-4 relative (ΔAICc, LOO, forward ±0.05
absolute); interval bounds ±0.0003 (r), ±3 ha (K).

## Review Focus

- Publishes without enough 2024 scenes (every synthetic publish test, any
  future AOI): `growth_fit` must be `null`, publish must not fail — test
  in Task 6.
- A publish written by 0.15.0 (schema 3.4.0, no `growth_fit`): `analysis
  logistic` refuses with exit 2 naming the schema, not a traceback — test
  in Task 5. (The reference publish must be re-published before the
  acceptance run; see Task 7.)
- Noiseless data (SSR = 0): no `log(0)`/division crash in AICc, profile or
  diagnostics — test in Task 1.
- matplotlib not installed: exit 5 with the `uv sync --extra figures`
  hint, nothing written — test in Task 5.
- `--out` inside the publish directory or holding foreign files: refused
  like the exports — test in Task 5.

---

### Task 1: Logistic fit core

**Files:**
- Create: `src/smol_frontier/analysis/__init__.py` (empty docstring module)
- Create: `src/smol_frontier/analysis/logistic.py`
- Test: `tests/test_logistic.py`

**Interfaces:**
- Produces:
  - `logistic(t: np.ndarray, r: float, k: float, a0: float) -> np.ndarray`
  - `class FitFailed(Exception)` — non-convergence or a parameter on a bound
  - `@dataclass(frozen=True) class Fit: r: float; k: float; a0: float;
    ssr: float; n: int; error: Literal["log", "additive"];
    k_fixed: bool; loss: str` with `.predict(t) -> np.ndarray` and
    `.n_free -> int` (2 or 3)
  - `fit_logistic(t, a, *, error="log", k_fixed: float | None = None,
    loss="linear", f_scale=1.0, start: Fit | None = None) -> Fit`
    (`start` given → single start from it, else the 27-point grid)
  - `log_likelihood(fit: Fit, a: np.ndarray) -> float`, `aicc(fit, a) -> float`

- [ ] **Step 1: Write the failing tests**

```python
def test_recovers_synthetic_lognormal():
    t = np.arange(0, 170, 10.0)
    rng = np.random.default_rng(1)
    a = logistic(t, 0.045, 780.0, 20.0) * np.exp(rng.normal(0, 0.1, t.size))
    fit = fit_logistic(t, a)
    assert fit.r == pytest.approx(0.045, rel=0.15)
    assert fit.k == pytest.approx(780.0, rel=0.15)


def test_noiseless_fit_does_not_crash():
    t = np.arange(0, 170, 10.0)
    fit = fit_logistic(t, logistic(t, 0.045, 780.0, 20.0))
    assert fit.r == pytest.approx(0.045, rel=1e-6)
    assert np.isfinite(aicc(fit, logistic(t, 0.045, 780.0, 20.0)))


def test_fit_on_bound_raises():
    t = np.arange(0, 170, 10.0)
    with pytest.raises(FitFailed, match="bound"):
        fit_logistic(t, np.full(t.size, 5000.0))  # K pinned at 3000


def test_jacobian_term_makes_log_model_win_on_lognormal_data():
    # same synthetic data, sigma 0.3: aicc(log) < aicc(additive)
    ...
    assert aicc(log_fit, a) < aicc(add_fit, a)


def test_k_fixed_fit_has_two_free_parameters():
    ...
    assert fit.k == 866.42 and fit.n_free == 2
```

- [ ] **Step 2: Run** `uv run pytest tests/test_logistic.py -q` — FAIL (module missing).

- [ ] **Step 3: Implement `logistic.py`**

  Bounds, grid and tolerances as module constants (Global Constraints).
  On-bound: any free parameter within `1e-6` relative of its bound →
  `FitFailed("… sits on its bound …")`; `result.status <= 0` →
  `FitFailed("did not converge")`. `ssr` is the plain sum of squared
  residuals (also for robust losses); selection among starts uses
  `2·result.cost` (the robust objective). Floor SSR at
  `np.finfo(float).tiny` inside `log_likelihood` so SSR = 0 stays finite.

- [ ] **Step 4: Run** `uv run pytest tests/test_logistic.py -q` — PASS.

- [ ] **Step 5: Commit** `feat(analysis): logistic fit with multistart and AICc`

### Task 2: Profile intervals, validation, diagnostics, bootstrap

**Files:**
- Modify: `src/smol_frontier/analysis/logistic.py`
- Test: `tests/test_logistic.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `profile_cutoff(n: int, p: int) -> float`
  - `profile_deviance(t, a, fit: Fit, param: Literal["r", "k"], value: float) -> float`
    — `n·ln(SSR_fixed/SSR_min)`, refitting the other free parameters with
    the grid (same error/loss as `fit`)
  - `profile_interval(t, a, fit, param) -> tuple[float | None, float | None]`
    — bracket by stepping ×/÷1.1 from the estimate until the deviance
    exceeds the cut-off or the bound is reached (→ `None`), then `brentq`
    (`xtol=1e-10`)
  - `profile_curve(t, a, fit, param, values: np.ndarray) -> np.ndarray`
  - `loo_rmse(t, a, fit) -> float` (refits with `fit`'s settings, ha)
  - `forward_validation(t, a, fit, t_cut: float) -> ForwardResult(n, bias, bias_se, rmse)`
  - `rmse_ha(fit, t, a) -> float`, `r_squared(fit, t, a) -> float`
  - `durbin_watson(residuals) -> float`, `log_residuals(fit, t, a) -> np.ndarray`
  - `bootstrap_band(t, a, fit, grid: np.ndarray, b: int, seed: int) -> Band(low, high, n_failed)`
    — failed refits (`FitFailed`) are dropped and counted; percentiles 2.5/97.5

- [ ] **Step 1: Write the failing tests**

```python
def test_cutoff_for_17_scenes():
    assert profile_cutoff(17, 3) == pytest.approx(4.830, abs=5e-4)


def test_deviance_at_bounds_equals_cutoff():  # synthetic, sigma 0.1
    low, high = profile_interval(t, a, fit, "r")
    for bound in (low, high):
        assert profile_deviance(t, a, fit, "r", bound) == pytest.approx(
            profile_cutoff(t.size, 3), abs=1e-3
        )


def test_one_sided_null_when_profile_never_crosses():
    # data still rising at the last scene: K's upper bound is None
    _, high = profile_interval(t_early, a_early, fit_early, "k")
    assert high is None


def test_durbin_watson_of_alternating_residuals_is_near_4(): ...
def test_bootstrap_band_is_deterministic_and_brackets_fit(): ...
def test_forward_validation_sign_is_pred_minus_obs(): ...
```

- [ ] **Step 2: Run** `uv run pytest tests/test_logistic.py -q` — new tests FAIL.
- [ ] **Step 3: Implement** the functions above.
- [ ] **Step 4: Run** `uv run pytest tests/test_logistic.py -q` — PASS.
- [ ] **Step 5: Commit** `feat(analysis): profile intervals, validation and bootstrap band`

### Task 3: The 2024 outbreak study and its golden test

**Files:**
- Create: `src/smol_frontier/analysis/outbreak_2024.py`
- Create: `tests/fixtures/logistic_2024_window.csv` — the 21 rows of the
  window from run `20261119T200232` (columns `date, display_status,
  quality_light, valid_frac, hyacinth_corrected_ha, hyacinth_raw_ha`),
  written from `outputs/publish/series.json` with a one-off command, not
  committed code
- Test: `tests/test_outbreak_2024.py`

**Interfaces:**
- Consumes: Tasks 1–2.
- Produces:
  - constants: `WINDOW_START = date(2024, 7, 29)`, `WINDOW_END =
    date(2025, 1, 15)`, `FORWARD_CUT = date(2024, 11, 21)`, `COLUMN =
    "hyacinth_corrected_ha"`, `MIN_SCENES = 8`, `BOOTSTRAP_B = 2000`,
    `BOOTSTRAP_SEED = 20241216`, `ROBUST_F_SCALE = 0.15`,
    `K_FIXED = {"k_fixed_866_42": 866.42, "k_fixed_889_34": 889.34}`,
    `DIP_DATE = date(2024, 12, 11)`
  - `class AnalysisRefused(Exception)` with `.exit_code: int`
  - `@dataclass(frozen=True) class Window: t: np.ndarray; a: np.ndarray;
    dates: tuple[date, ...]; excluded: tuple[tuple[date, float, str], ...]`
    (`excluded` = non-FULL scenes in the window, for F1's triangles)
  - `select_window(scenes: list[dict], column: str = COLUMN) -> Window`
    (raises `AnalysisRefused(exit_code=3)` below `MIN_SCENES`)
  - `ModelRow(name, fit, aicc, delta_aicc, loo_rmse, forward, r_ci)`,
    `RobustRow(name, fit, r_ci)`
  - `Study(window, main: Fit, r_ci, k_ci, rmse, r2, loo, forward,
    durbin_watson, shapiro_p, shapiro_p_without_dip, models: list[ModelRow],
    robustness: list[RobustRow], profiles: dict[str, tuple[np.ndarray, np.ndarray]],
    band: tuple[np.ndarray, Band], raw_fit: Fit)`
  - `run_study(scenes: list[dict], bootstrap_b: int = BOOTSTRAP_B) -> Study`
    — `FitFailed` from any required fit → `AnalysisRefused(exit_code=4)`
  - `growth_fit(scenes: list[dict]) -> dict | None` — main fit only (no
    bootstrap, no models), `None` when the window has fewer than
    `MIN_SCENES` or the fit fails; keys and rounding as Task 6's schema

  WHY comments on each constant carry the spec's justifications (window
  ends, dip kept, 908 excluded, K-fixed values' sources).
  Robust rows' and K-fixed rows' r CIs use `profile_interval` on each
  row's own objective with `profile_cutoff(n, fit.n_free)`; F2 labels the
  robust ones as approximate.

- [ ] **Step 1: Write the failing golden test** (module-scoped fixture
  runs `run_study(scenes_from_fixture, bootstrap_b=200)` once)

```python
def test_main_fit_matches_control_values(study):
    assert study.window.t.size == 17
    assert study.main.r == pytest.approx(0.04412, rel=1e-4)
    assert study.main.k == pytest.approx(766.48, rel=1e-4)
    assert study.main.a0 == pytest.approx(22.513, rel=1e-4)
    assert study.r_ci == pytest.approx((0.0364, 0.0538), abs=3e-4)
    assert study.k_ci == pytest.approx((650, 947), abs=3)
    assert study.rmse == pytest.approx(92.46, rel=1e-4)
    assert study.r2 == pytest.approx(0.8912, rel=1e-3)
    assert study.loo == pytest.approx(105.6, abs=0.05)
    assert aicc_of_main == pytest.approx(198.672, rel=1e-4)

@pytest.mark.parametrize("name, r, k, delta, loo, bias, rmse", MODEL_TABLE)
def test_model_comparison(study, name, r, k, delta, loo, bias, rmse): ...

@pytest.mark.parametrize("name, r, k", ROBUSTNESS_TABLE)
def test_robustness(study, name, r, k): ...

def test_diagnostics(study):  # DW 2.66, SW p 0.041 / 0.623
def test_raw_column_barely_moves():  # r 0.04408, K 767.6
def test_fewer_than_8_scenes_refuses_with_exit_3():
def test_growth_fit_is_none_without_the_2024_window():
def test_growth_fit_matches_study_main(study):
```

- [ ] **Step 2: Run** `uv run pytest tests/test_outbreak_2024.py -q` — FAIL.
- [ ] **Step 3: Implement** `outbreak_2024.py`.
- [ ] **Step 4: Run** `uv run pytest tests/test_outbreak_2024.py -q` — PASS.
- [ ] **Step 5: Commit** `feat(analysis): 2024 outbreak study with golden control values`

### Task 4: Output files and figures

**Files:**
- Create: `src/smol_frontier/analysis/outputs.py`
- Create: `src/smol_frontier/analysis/figures.py`
- Modify: `pyproject.toml` (+ `uv.lock`): matplotlib in
  `[project.optional-dependencies] figures` and in the `dev` group,
  same `==` pin (`uv add --optional figures matplotlib` then `uv add
  --dev`, then pin exactly)
- Test: `tests/test_analysis_outputs.py`

**Interfaces:**
- Consumes: `Study` (Task 3).
- Produces:
  - `FIGURES = ("F1_fit", "F2_robustness_r", "F3_profiles")`
  - `render_figures(study: Study) -> dict[str, bytes]` — keys
    `F1_fit.png`, `F1_fit.pdf`, … (300 dpi); raises `ImportError` only
    through the lazy `import matplotlib` at call time (`matplotlib.use("Agg")`)
  - `ANALYSIS_FILES: frozenset[str]` — `logistic.json, models.csv,
    robustness.csv, profiles.csv, band.csv, README.txt, SHA256SUMS` + the
    six figure files
  - `study_files(study, series_doc: dict, series_json_sha256: str) -> dict[str, bytes]`

  `logistic.json` keys: `run_id, series_sha256, series_json_sha256,
  smolf_version, column, window {start, end}, t0, n, error_model,
  r_per_day, r_ci95 {low, high}, doubling_days, doubling_ci95 {low, high},
  k_ha, k_ci95 {low, high}, a0_ha, rmse_ha, r_squared, loo_rmse_ha, aicc,
  profile_cutoff, forward {cut, n, bias_ha, bias_se_ha, rmse_ha},
  diagnostics {durbin_watson, shapiro_p, shapiro_p_without_2024_12_11},
  bootstrap {b, seed, n_failed}`. Rounding: r 6 decimals, ha 2, AICc and
  cut-off 3, p-values and R² 4; `json.dumps(sort_keys=True, indent=2)` +
  newline. CSVs: `\n` line ends, fixed decimals as above; `profiles.csv`
  columns `parameter,value,deviance` (81 points each: r over
  [0.6·r̂, 1.5·r̂], K over [0.75·K̂, min(1.5·K̂, 3000)]); `band.csv`
  `day,date,fit_ha,low_ha,high_ha` for day 0..170. README.txt: what the
  folder is, provenance (run_id, both sha256s, smolf version), the files,
  licence CC BY 4.0, how to rerun. Every figure label/value is read from
  `study` (no literals), legend of F1 states r, K, RMSE, n; F1 draws
  `window.excluded` as open triangles labelled "lower bound, not fitted".

- [ ] **Step 1: Write the failing tests**

```python
def test_study_files_are_deterministic(small_study):
    assert study_files(small_study, DOC, SHA) == study_files(small_study, DOC, SHA)

def test_logistic_json_has_null_bound_when_profile_does_not_cross(...):
    assert json.loads(files["logistic.json"])["k_ci95"]["high"] is None

def test_sha256sums_lists_every_other_file(...):
def test_figures_are_written_and_readable(small_study):
    files = render_figures(small_study)
    assert set(files) == {f"{n}.{e}" for n in FIGURES for e in ("png", "pdf")}
    assert files["F1_fit.png"].startswith(b"\x89PNG")
    assert files["F1_fit.pdf"].startswith(b"%PDF")
    assert render_figures(small_study) == files   # byte-identical
```

  `small_study`: `run_study` on the fixture with `bootstrap_b=50`.

- [ ] **Step 2: Run** `uv run pytest tests/test_analysis_outputs.py -q` — FAIL.
- [ ] **Step 3: Implement** `outputs.py` and `figures.py`; `study_files`
  includes `render_figures(study)`.
- [ ] **Step 4: Run** the tests — PASS.
- [ ] **Step 5: Commit** `feat(analysis): logistic study outputs and article figures`

### Task 5: `smolf analysis logistic`

**Files:**
- Modify: `src/smol_frontier/paths.py` — `analysis_dir() -> Path`
  (`outputs/analysis/logistic_2024`, under `SMOLF_DATA_DIR` when set)
- Modify: `src/smol_frontier/analysis/outputs.py` —
  `analyse_publish(from_dir: Path | None, out_dir: Path | None, run_id: str | None, bootstrap_b: int = BOOTSTRAP_B) -> Path`
- Modify: `src/smol_frontier/cli.py` — `analysis_app` + `logistic` command
  with `--run`, `--from`, `--out`
- Test: `tests/test_analysis_cli.py`, `tests/test_paths.py`

**Interfaces:**
- Consumes: `read_publish`, `resolve_export_dir`, `write_export(out_dir,
  files, given, owns=ANALYSIS_FILES.__contains__)` from
  `publish/export.py`; `run_study`, `study_files`.
- Produces: `analyse_publish` (all checks before any write);
  `PublishRefused` → exit 2; `--run` ≠ publish `run_id` → exit 2;
  `AnalysisRefused` → its `exit_code`; `ImportError` of matplotlib →
  exit 5 with `install the figures extra: uv sync --extra figures`.
  stderr one line `refused: <reason>`.

- [ ] **Step 1: Write the failing tests** (a minimal verified publish
  built in `tmp_path` from the fixture scenes, hashed into a valid
  `publish.json`; reuse the helpers `tests/test_export.py` already uses
  to build publishes, `bootstrap_b` patched to 50)

```python
def test_writes_outputs_and_reruns_byte_identical(publish_dir, tmp_path): ...
def test_unverifiable_publish_exits_2(...):       # tampered series.json
def test_schema_3_4_publish_exits_2(...):         # no growth_fit
def test_run_mismatch_exits_2(...):
def test_too_few_scenes_exits_3(...):
def test_fit_failure_exits_4(monkeypatch, ...):    # run_study raises FitFailed
def test_missing_matplotlib_exits_5(monkeypatch, ...):
def test_out_inside_publish_dir_exits_2(...):
def test_refusal_writes_nothing(...):
def test_analysis_dir_follows_smolf_data_dir(monkeypatch, tmp_path):
```

- [ ] **Step 2: Run** `uv run pytest tests/test_analysis_cli.py tests/test_paths.py -q` — FAIL.
- [ ] **Step 3: Implement**; the command docstring lists the outputs and
  every exit code.
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(cli): smolf analysis logistic`

### Task 6: `growth_fit` in the contract (schema 3.5.0)

**Files:**
- Modify: `src/smol_frontier/publish/documents.py` — `SCHEMA_VERSION =
  "3.5.0"`; `series_document` adds `"growth_fit": growth_fit(scenes)`
- Modify: `src/smol_frontier/schemas/series.schema.json` — required
  `growth_fit`: `null` or object, `additionalProperties: false`, all
  required: `column` (const `hyacinth_corrected_ha`), `error_model`
  (const `lognormal`), `window {start, end}` (dates), `t0` (date), `n`
  (integer ≥ 8), `r_per_day` (> 0), `r_ci95 {low, high}` (number or
  null), `doubling_days`, `doubling_ci95 {low, high}`, `k_ha`,
  `rmse_ha`
- Modify: `docs/contract.md` — header and every "writes exactly" to 3.5.0;
  a `growth_fit` table and subsection (K is for reference only; bounds
  null when the profile does not cross; values match `smolf analysis
  logistic`'s `logistic.json`); Versioning entry for 3.5.0 (minor,
  issue #121/#123, new required nullable field older 3.x schemas ignore)
- Modify: `tests/test_publish.py`, `tests/test_publish_regression.py`
  (3.4.0 → `publish.SCHEMA_VERSION` / "3.5.0")
- Test: `tests/test_publish.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_series_json_growth_fit_null_without_2024_window(...):
    assert doc["growth_fit"] is None    # synthetic publish

def test_series_json_growth_fit_from_fixture_scenes():
    doc = series_document(records_from_fixture, manifest, committed)
    assert doc["growth_fit"]["r_per_day"] == pytest.approx(0.04412, rel=1e-4)
    validate("series", doc)
```

- [ ] **Step 2: Run** `uv run pytest tests/test_publish.py tests/test_contract_doc.py -q` — FAIL.
- [ ] **Step 3: Implement** schema, document and contract doc.
- [ ] **Step 4: Run** `uv run pytest -q` — PASS (contract-doc test
  covers every new property name).
- [ ] **Step 5: Commit** `feat(publish): growth_fit in series.json (contract 3.5.0)`

### Task 7: Docs, changelog and end-to-end verification

**Files:**
- Modify: `docs/method.md` — Methods section (model, error, estimation,
  intervals, validation, diagnostics, band), adaptable for the article
- Modify: `docs/decisions.md` — entry 21 covering K free, log error, the
  F cut-off, window ends, 2024-12-11 kept, 908 excluded, no PlanetScope
  prior, robust/K-fixed CIs approximate, plus the "How to read" bullets
- Modify: `docs/provenance.md` — window dates and cut-off sources
- Modify: `AGENTS.md` — architecture map line for `analysis/`
  (`smolf analysis logistic`), control values for the logistic study
- Modify: `CHANGELOG.md` — `## [Unreleased]`: `smolf analysis logistic`
  and contract 3.5.0 `growth_fit`

- [ ] **Step 1:** Write the docs above.
- [ ] **Step 2:** `uv run ruff check . && uv run ruff format --check . && uv run pytest -q` — all pass.
- [ ] **Step 3:** Acceptance run in a scratch `SMOLF_DATA_DIR` (never
  overwriting `outputs/publish`): `uv sync --extra figures`; `uv run
  smolf publish --run 20261119T200232 --out <scratch>/publish`
  (network for the true-colour photos); `uv run smolf analysis logistic
  --from <scratch>/publish --out <scratch>/a1` and again to `a2`;
  `diff -r a1 a2` empty; `logistic.json` matches the control values;
  open F1–F3 and look at them.
- [ ] **Step 4:** `uv run smolf classify 2026-10-12` matches AGENTS.md
  control values (unchanged pipeline).
- [ ] **Step 5: Commit** `docs: logistic growth study method and decisions`

Release (smolf 0.16.0, tag) is a separate `chore(release)` PR after
merge; it is what makes `growth_fit` part of a tagged schema and closes
#121.
