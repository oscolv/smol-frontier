# Logistic figures (EMAS) and growth_curve (contract 3.6.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make F1–F3 meet EMAS artwork rules (en + es) and publish the data endho-web needs to draw F1's linear panel as a new `growth_curve` field of `series.json` (contract 3.6.0).

**Architecture:** `analysis/figures.py` gets a vendored Liberation Sans, EMAS sizes, EPS/TIFF/PDF exports, panel labels and the corrected "excluded" label. `analysis/outbreak_2024.py` gets one shared helper for the main curve + bootstrap band, used by `run_study` and by a new `growth_curve(scenes)` that `publish/documents.py` writes next to `growth_fit`.

**Tech Stack:** Python 3.11+, matplotlib 3.11.2 (`figures` extra; Pillow comes with it for TIFF), JSON Schema, pytest, uv.

**Spec:** `docs/superpowers/specs/2026-11-30-logistic-figures-design.md`

## Global Constraints

- Golden values do not move: n 17, r 0.04412 d⁻¹ (95 % CI 0.0364–0.0538), K 766.5 ha (650–947); `tests/test_outbreak_2024.py` passes unchanged except where a task says so.
- EMAS: widths 84 or 174 mm, height ≤ 234 mm; Arial-metric font (Liberation Sans) 8–12 pt; lines ≥ 0.3 pt; RGB; combination art ≥ 600 dpi; EPS for vector, fonts embedded; panels (a), (b); no titles inside figures.
- Every threshold/constant gets a WHY comment (AGENTS.md). Spanish text only inside the marked block of `analysis/figures.py`.
- Run with `uv run`; no network in tests; pin nothing new (no new dependency).
- Figures stay byte-identical across two renders on the same machine.
- `SCHEMA_VERSION` becomes `"3.6.0"` in this branch; smolf version bump and the release are a separate PR (not in this plan).
- Commits: conventional messages, no trailers (AGENTS.md overrides the default attribution).
- Before finishing: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q`.

## Review Focus

1. **Font missing at render time** (fresh checkout, CI): rendering must raise, never fall back to DejaVu Sans. Test in Task 1.
2. **Bootstrap with every refit failing**: `growth_curve` keeps `ha`, band fields null, `band_replicates` 0, publish succeeds; no NaN reaches JSON. Test in Task 3.
3. **A 3.5.0 validator reading a 3.6.0 `series.json`** (endho-web's pinned copy): must still validate. Test in Task 3.
4. **`growth_fit` null** (no 2024 window, non-positive area): `growth_curve` null too, never one without the other. Test in Task 3.
5. **EPS/TIFF non-determinism** (creation date stamps): two renders byte-identical. Test in Task 2.

---

### Task 1: Vendored Liberation Sans and EMAS text/line sizes

**Files:**
- Create: `src/smol_frontier/analysis/fonts/LiberationSans-Regular.ttf`, `LiberationSans-Bold.ttf`, `LICENSE` (copy from `/usr/share/fonts/truetype/liberation/` and the OFL 1.1 text from `/usr/share/doc/fonts-liberation/copyright`; package `fonts-liberation` 2.1.5)
- Modify: `src/smol_frontier/analysis/figures.py` (`RC`, sizes, new `_register_fonts`)
- Test: `tests/test_analysis_outputs.py`

**Interfaces:**
- Produces: `FONT_DIR: Path`, `FONT_FAMILY = "Liberation Sans"`, `_register_fonts() -> None` (idempotent; raises `FileNotFoundError` naming the path if a TTF is missing, and `RuntimeError` if `font_manager.findfont(FONT_FAMILY, fallback_to_default=False)` does not resolve to a file under `FONT_DIR`). `render_figures` calls it inside its `rc_context`.

- [ ] **Step 1: Write the failing tests**

```python
def test_figures_embed_liberation_sans(small_study):
    files = render_figures(small_study)
    assert b"LiberationSans" in files["F1_fit.pdf"]
    assert b"DejaVu" not in files["F1_fit.pdf"]


def test_missing_font_refuses_to_render(small_study, monkeypatch, tmp_path):
    monkeypatch.setattr(figures, "FONT_DIR", tmp_path)
    with pytest.raises(FileNotFoundError, match="LiberationSans-Regular.ttf"):
        render_figures(small_study)


def test_text_and_lines_meet_emas_minimums(small_study):
    # build each figure via the private builders inside the same rc context
    for fig in _built_figures(small_study):  # helper in the test module
        for text in fig.findobj(matplotlib.text.Text):
            if text.get_text():
                assert 8 <= text.get_fontsize() <= 12
        for line in fig.findobj(matplotlib.lines.Line2D):
            if line.get_visible() and line.get_linestyle() != "None":
                assert line.get_linewidth() >= 0.3
        w, h = fig.get_size_inches()
        assert w * 25.4 == pytest.approx(174, abs=0.5)
        assert h * 25.4 <= 234
```

`_built_figures` calls `figures._register_fonts()`, applies `figures.RC` in an `rc_context`, and returns `[builder(study, lang) for lang in LANGUAGES for builder in (_f1, _f2, _f3)]`.

- [ ] **Step 2: Run, expect FAIL** — `uv run pytest tests/test_analysis_outputs.py -k "liberation or missing_font or emas" -v` (DejaVu in PDF; no `FONT_DIR`; font sizes 6.5/7.5).

- [ ] **Step 3: Implement**
  - `RC["font.family"] = FONT_FAMILY`, `"font.size": 8`, `"ps.fonttype": 42` (with the existing `pdf.fonttype` 42), WHY comments citing EMAS (8–12 pt, embedded fonts) and reproducibility (vendored file, not the system's).
  - Every explicit `fontsize=6.5` becomes 8. Sizes stay 174 mm wide; raise heights (F1, F3) as needed for the 8 pt legends, ≤ 234 mm; update the size WHY comment.
  - `_register_fonts` uses `matplotlib.font_manager.fontManager.addfont(path)` for both TTFs.
  - Check `pyproject.toml`'s hatch wheel target ships non-`.py` files under `src/smol_frontier` (schemas already ship); if not, add the fonts dir.

- [ ] **Step 4: Run, expect PASS** — same command, then `uv run pytest tests/test_analysis_outputs.py -q`.

- [ ] **Step 5: Commit** — `feat(analysis): vendored Liberation Sans and EMAS text sizes for the study figures (#131)`

---

### Task 2: EMAS exports (EPS, TIFF 600 dpi, PDF), panel labels, excluded label

**Files:**
- Modify: `src/smol_frontier/analysis/figures.py` (`DPI`, `_save`, `figure_files`, `render_figures`, `_f1`, `_f3`, `EXCLUDED_LABEL`, Spanish block)
- Modify: `src/smol_frontier/analysis/outputs.py:151-153, 320-340` (README notes name `.eps`/`.tif`/`.pdf`), `src/smol_frontier/cli.py` help text of `analysis logistic` ("PNG and PDF" → "EPS, TIFF and PDF")
- Test: `tests/test_analysis_outputs.py`

**Interfaces:**
- Consumes: Task 1's `_register_fonts`.
- Produces: `FORMATS = ("eps", "tif", "pdf")`; `figure_files()` returns `f"{name}{suffix}.{ext}"` for every language × figure × format (18 names); `render_figures(study) -> dict[str, bytes]` keyed by those names. File stems unchanged (`F1_fit`, …); renaming to `Fig1.eps` is done at submission, not here.

- [ ] **Step 1: Write / update the failing tests**

```python
def test_figures_are_written_and_readable(small_study):   # replaces the PNG version
    files = render_figures(small_study)
    assert len(files) == 18 and set(files) == set(figure_files())
    for name in FIGURES:
        for stem in (name, f"{name}_es"):
            assert files[f"{stem}.eps"].startswith(b"%!PS-Adobe")
            assert files[f"{stem}.pdf"].startswith(b"%PDF")
            with PIL.Image.open(io.BytesIO(files[f"{stem}.tif"])) as im:
                assert im.mode == "RGB"
                assert im.info["dpi"] == pytest.approx((600, 600))
    assert render_figures(small_study) == files  # byte-identical, EPS and TIFF included

def test_panels_are_labelled(small_study):
    for fig in (f1, f3 built for "en" and "es"):
        labels = sorted(t.get_text() for ax in fig.axes for t in ax.texts)
        assert labels[:2] == ["(a)", "(b)"]

def test_excluded_scenes_are_not_called_lower_bounds():
    assert TEXT_EN["excluded"] == "excluded (doubtful light), not fitted"
    assert TEXT_ES["excluded"] == "excluida (luz dudosa), no ajustada"
```

Also update `test_figures_draw_open_bounds` to compare the EPS bytes of the two cases with the baseline (they must differ from `render_figures(small_study)` for F2/F3), closing the "checks only file names" gap noted in #126.

- [ ] **Step 2: Run, expect FAIL** — `uv run pytest tests/test_analysis_outputs.py -q`.

- [ ] **Step 3: Implement**
  - `DPI = 600` (WHY: EMAS combination art ≥ 600 dpi). `_save(fig) -> dict[str, bytes]` writes `eps`, `tif` (`pil_kwargs={"compression": "tiff_lzw"}`, RGB, no alpha: `facecolor="white"`), `pdf` (existing metadata).
  - EPS determinism: pass `metadata={"Creator": None}` if accepted; if two renders still differ (`%%CreationDate`), set `SOURCE_DATE_EPOCH="0"` inside `render_figures` with a scoped env restore. WHY comment either way.
  - Panel labels: `ax.text(-0.12, 1.02, "(a)", transform=ax.transAxes, fontweight="bold", va="bottom")` style, on both panels of F1 and F3; not inside the Spanish block (language-neutral).
  - `EXCLUDED_LABEL` and the Spanish `excluded` string as in the test; WHY: the window's non-FULL scenes are HIDDEN (DOUBTFUL), not LOWER_BOUND (author, 2026-11-30).
  - Update module docstring ("300 dpi PNG" → EPS, 600 dpi TIFF, PDF).

- [ ] **Step 4: Run, expect PASS** — `uv run pytest tests/test_analysis_outputs.py tests/test_analysis_cli.py -q`.

- [ ] **Step 5: Commit** — `feat(analysis): EMAS exports, panel labels and the excluded-scene label (#131)`

---

### Task 3: `growth_curve` in series.json (contract 3.6.0)

**Files:**
- Modify: `src/smol_frontier/analysis/outbreak_2024.py` (new `main_band`, `growth_curve`; `_study` uses `main_band`)
- Modify: `src/smol_frontier/publish/documents.py` (`SCHEMA_VERSION = "3.6.0"` with its 3.6.0 history comment; `"growth_curve": growth_curve(scenes)` after `growth_fit`)
- Modify: `src/smol_frontier/schemas/series.schema.json` (required `growth_curve`, `anyOf` object | null, `additionalProperties: false`, descriptions ending "Since 3.6.0.")
- Create: `tests/fixtures/schemas_3_5_0/series.schema.json` (copy of the current 3.5.0 schema, before editing)
- Modify: `docs/contract.md` (title, `schema_version` row, `growth_curve` rows, null rule, platform note: band values may differ in the last digit across platforms)
- Test: `tests/test_outbreak_2024.py`, `tests/test_publish.py` (3.5.0 asserts → 3.6.0), `tests/test_publish_regression.py:144`

**Interfaces:**
- Produces:
  - `main_band(window: Window, main: Fit, bootstrap_b: int = BOOTSTRAP_B) -> tuple[np.ndarray, Band]` — the day grid `0..(WINDOW_END-WINDOW_START).days` and `bootstrap_band(..., BOOTSTRAP_SEED)`; `_study` calls it instead of building the grid inline (no change to `Study`).
  - `growth_curve(scenes: list[dict], bootstrap_b: int = BOOTSTRAP_B) -> dict | None` — `None` exactly when `growth_fit(scenes)` is `None`; otherwise:

```json
{
  "a0_ha": 22.51,
  "band_level": 0.95,
  "band_replicates": 2000,
  "points": [{"date": "2024-07-29", "ha": 23.05}, ...],
  "curve": [{"date": "2024-07-29", "ha": 22.51, "band_low_ha": 17.9, "band_high_ha": 27.4}, ...]
}
```

    Hectares rounded to 2 decimals (`HA_DAYS_DECIMALS`); `band_replicates = bootstrap_b - band.n_failed`; a NaN band value is `null` (all refits failed ⇒ both band fields null on every day). `points` are the fitted FULL scenes only (`window.dates`, `window.a`).

- [ ] **Step 1: Write the failing tests** (`tests/test_outbreak_2024.py`, using the module's `scenes`/`study` fixtures; the `study` fixture already runs the default B)

```python
def test_growth_curve_matches_the_study(scenes, study):
    block = growth_curve(scenes)
    grid, band = study.band
    assert block["a0_ha"] == round(study.main.a0, 2) == pytest.approx(22.51, abs=0.01)
    assert block["band_level"] == 0.95
    assert block["band_replicates"] == BOOTSTRAP_B - band.n_failed
    assert [p["date"] for p in block["points"]] == [
        d.isoformat() for d in study.window.dates
    ]
    assert len(block["points"]) == 17
    assert len(block["curve"]) == 171
    assert (
        block["curve"][0]["date"] == "2024-07-29"
        and block["curve"][-1]["date"] == "2025-01-15"
    )
    assert [c["band_low_ha"] for c in block["curve"]] == [round(v, 2) for v in band.low]


def test_growth_curve_leaves_out_hidden_scenes(scenes):
    dates = {p["date"] for p in growth_curve(scenes)["points"]}
    assert "2024-08-03" not in dates  # HIDDEN, drawn in the article F1 only


def test_growth_curve_is_none_with_growth_fit(scenes):
    outside = [dict(s, date="2023-" + s["date"][5:]) for s in scenes]
    assert growth_curve(outside) is None and growth_fit(outside) is None


def test_growth_curve_band_is_null_when_every_refit_fails(scenes, monkeypatch):
    # monkeypatch outbreak_2024.bootstrap_band to return Band(nan, nan, n_failed=B)
    block = growth_curve(scenes, bootstrap_b=5)
    assert block["band_replicates"] == 0
    assert all(
        c["band_low_ha"] is None and c["band_high_ha"] is None for c in block["curve"]
    )
    assert all(c["ha"] is not None for c in block["curve"])
    json.dumps(block, allow_nan=False)
```

And in `tests/test_publish.py` (growth_fit section): the logistic publish document validates against the 3.6.0 schema; `doc["growth_curve"] == growth_curve(published scenes)`; the same document validates against `fixtures/schemas_3_5_0/series.schema.json`; a document with `growth_fit: null` has `growth_curve: null`; the schema rejects `growth_curve` with an unknown key.

- [ ] **Step 2: Run, expect FAIL** — `uv run pytest tests/test_outbreak_2024.py tests/test_publish.py -q -k "growth"`.

- [ ] **Step 3: Implement** as in Interfaces; copy the 3.5.0 schema to the fixture first; then edit schema, `documents.py`, `docs/contract.md`; bump every `"3.5.0"` assertion in tests to `"3.6.0"`.

- [ ] **Step 4: Run, expect PASS** — `uv run pytest -q` (full suite; golden values unchanged).

- [ ] **Step 5: Commit** — `feat(publish): growth_curve with the main fit, its band and the fitted scenes (contract 3.6.0, #131)`

---

### Task 4: Docs and changelog

**Files:**
- Modify: `docs/method.md` §12 (figure formats, font, sizes, excluded label, `growth_curve`), `docs/decisions.md` (§22 note on the relabel; new §23 "The web draws F1 from the contract: growth_curve, not an image", with the A/B and in/out-of-`growth_fit` reasoning from the spec), `docs/downloads.md:~560` (formats), `AGENTS.md` architecture line for `analysis/` ("F1–F3 as EPS, TIFF and PDF") and the publish line (`growth_curve`), `CHANGELOG.md` `## [Unreleased]` (contract 3.6.0 `growth_curve`; figures EMAS formats, PNG dropped)

- [ ] **Step 1:** Edit the docs; every number quoted is read from Task 3's test fixture output, not retyped from memory.
- [ ] **Step 2:** `uv run pytest -q tests/test_docs*.py` (if present) and `uv run ruff check . && uv run ruff format --check .` — expect clean.
- [ ] **Step 3: Commit** — `docs: EMAS figures and growth_curve (#131)`

---

### Task 5: Regenerate the committed figures (Spanish review checkpoint)

**Files:**
- Replace: `docs/figures/logistic_2024/en/*`, `docs/figures/logistic_2024/es/*` — commit EPS and PDF only (TIFF is regenerable and ~10× larger); remove the old PNGs.

- [ ] **Step 1:** Scratch data dir outside the checkout: `export SMOLF_DATA_DIR=<scratchpad>/smolf-131`; symlink `cache/` and `outputs/series/` from the main checkout's data; run `uv run smolf publish` then `uv run smolf analysis logistic`. Expected: exit 0, `growth_fit` n 17, r 0.04412.
- [ ] **Step 2:** Render PNG previews of the Spanish PDFs into the scratchpad (not committed) and list the strings of the Spanish block.
- [ ] **Step 3: STOP — author review.** Show the previews and strings; apply wording changes in the marked Spanish block; re-run Step 1 until approved.
- [ ] **Step 4:** Copy EPS + PDF (en, es) into `docs/figures/logistic_2024/{en,es}/`, delete the PNGs there, update any doc that names them.
- [ ] **Step 5: Commit** — `docs(figures): EMAS versions of F1–F3 (#131)`

---

After merge (not part of this plan, needs the author's OK): open an endho-web issue describing `growth_curve` for the Modelo logístico figure (linear panel: points, main curve, 95 % band, shaded window; no alternative curves, no HIDDEN scenes).
