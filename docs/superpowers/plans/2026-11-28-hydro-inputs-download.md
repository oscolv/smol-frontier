# Hydrology inputs in the download bundle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `smolf export series-csv` also writes `hydro_inputs.zip`, the
committed hydrology inputs of the exposed-bed correction, byte for byte.

**Architecture:** A new `publish/hydro_inputs.py` (sibling of
`publish/outline.py`) builds the deterministic zip and holds the
level-record guard. `publish/export.py` adds it to the allowlist,
`SHA256SUMS` and both READMEs, and passes the level record path from
`paths.levels_read_path()`.

**Tech Stack:** Python 3.11, stdlib `zipfile`, pytest, typer CLI.

**Spec:** `docs/superpowers/specs/2026-11-28-hydro-inputs-download-design.md`

## Global Constraints

- Everything in English; Spanish only inside the marked LEEME block of
  `publish/export.py` (`docs/decisions.md` 19).
- No contract or schema change; nothing in `publish.json`.
- No wall clock: every timestamp is the latest scene's date (`latest_doc["date"]`).
- Paths: flood map `DEFAULT_FLOOD_PATH` (+ `.json`), curve
  `DEFAULT_CURVE_CSV_PATH` (+ `.json`), GSW `DEFAULT_GSW_PATH`, level
  record `paths.levels_read_path()` (+ `.json`). No path derived from
  the repo root anywhere else.
- No network in tests. Run with `uv run`.
- Commits: conventional messages, no trailers, only when the user asks;
  work on branch `feat/hydro-inputs-download`. The commit steps below
  apply only once the user has said to commit.

## Review Focus

- Level record refreshed after the publish (only newer days): export
  must pass — test in Task 1.
- A published scene's date missing from the record, or its level NaN:
  refuse, naming the date — test in Task 1.
- Scenes with `level_m: null` (POOR / no level): skipped by the guard —
  test in Task 1.
- `$SMOLF_DATA_DIR` set but no refreshed record yet: the committed
  `ENDHD.csv` ships (via `levels_read_path()`) — test in Task 2.
- The GSW tif is mode 0600 on disk: zip members are 0644 — test in Task 1.

---

### Task 1: `publish/hydro_inputs.py` — zip builder and level guard

**Files:**
- Create: `src/smol_frontier/publish/hydro_inputs.py`
- Test: `tests/test_hydro_inputs.py`

**Interfaces:**
- Consumes: `LevelRow`, `parse_levels_bytes` (`hydro/levels.py`);
  `PublishRefused` (same import `export.py` uses);
  `DEFAULT_FLOOD_PATH`, `DEFAULT_GSW_PATH` (`hydro/flood_map.py`),
  `DEFAULT_CURVE_CSV_PATH` (`hydro/curve.py`).
- Produces:
  - `HYDRO_ZIP = "hydro_inputs.zip"`
  - `hydro_inputs_zip(day: date, holder: str, licence_url: str, levels_path: Path) -> bytes`
  - `require_levels_match(scenes: list[dict[str, object]], rows: list[LevelRow]) -> None`
    (raises `PublishRefused`)

Members, in this order: `flood_stage.tif`, `flood_stage.tif.json`,
`stage_area_curve.csv`, `stage_area_curve.csv.json`, `ENDHD.csv`,
`ENDHD.csv.json`, `gsw_occurrence_endho_v1_4_2021.tif`, `README.txt`.
Each data member is the source file's bytes unchanged; zip entries are
`ZIP_DEFLATED`, dated `day` at 00:00:00, `external_attr = 0o644 << 16`
(same as `outline_zip`).

README.txt (ASCII, 79 cols), sections: one line per member (what it
is, source); licences (SIH/CONAGUA public record for `ENDHD.csv`; JRC
Global Surface Water v1.4, CC BY 4.0, Pekel et al., 2016, Nature
540:418-422 for the GSW tif; the curve and flood map are derived by the
author, `Copyright (c) {day.year} {holder}`, CC BY 4.0 at `licence_url`);
the removal rule:

```
cushion(h) = max(model error at h, (area_p97_5(h) - area_p2_5(h)) / 2)
  model error: 29, 41, 25, 66 ha at 2005, 2010, 2015, 2018 m,
  linear in between, clipped outside (stage_area_curve.csv.json)
margin = stage whose area is area(level) + cushion(level), never below level
removed = hyacinth pixels with flood_stage > level and flood_stage > margin
  (flood_stage nodata pixels are never removed)
```

Take the four model-error pairs from `settings.BED_CUSHION_MODEL_HA`,
not hard-coded, and the nodata value from `FLOOD_NODATA`.

Guard rule: for each scene with non-null `level_m`, find the row with
that `date`; refuse (`PublishRefused`, message names the date) if no
row, NaN level, or `round(row.level_m, 2) != scene["level_m"]`.

- [ ] **Step 1: Write the failing tests** in `tests/test_hydro_inputs.py`:
  - `test_zip_members_in_order` — namelist equals the 8 names above.
  - `test_data_members_are_byte_identical` — each data member equals
    `read_bytes()` of its source (use a tmp `levels_path` with a sidecar).
  - `test_zip_is_deterministic_and_dated` — two calls give equal bytes;
    every `ZipInfo.date_time == (2024, 6, 9, 0, 0, 0)` for `day=date(2024, 6, 9)`.
  - `test_members_are_world_readable` — `(info.external_attr >> 16) & 0o777 == 0o644`.
  - `test_readme_states_rule_and_licences` — README is ASCII, no line
    > 79, contains `"CC BY 4.0"`, `"Pekel"`, `"29"`, `"66"`, `"margin"`.
  - `test_levels_match_passes_with_newer_days` — rows for 2024-06-09
    (2004.601) and 2026-11-24; scene `{"date": "2024-06-09", "level_m": 2004.60}` passes.
  - `test_levels_match_skips_null_level` — scene with `level_m: None`
    and no row passes.
  - `test_levels_match_refuses_mismatch` / `_missing_day` / `_nan_level`
    — `pytest.raises(PublishRefused, match="2024-06-09")`.
- [ ] **Step 2: Run** `uv run pytest tests/test_hydro_inputs.py -q` — expect ImportError/FAIL.
- [ ] **Step 3: Implement** `hydro_inputs.py` per the interfaces above
  (module docstring like `outline.py`'s; `__all__`).
- [ ] **Step 4: Run** `uv run pytest tests/test_hydro_inputs.py -q` — PASS.
- [ ] **Step 5: Commit** `feat(export): build hydro_inputs.zip and its level guard`.

### Task 2: wire the zip into `smolf export series-csv`

**Files:**
- Modify: `src/smol_frontier/publish/export.py` (`EXPORT_FILES`,
  `_SUMMED_FILES`, `README_EN`/`README_ES` bundle paragraphs near
  lines 479 and 736, `export_files`, `export_publish`)
- Test: `tests/test_export.py`

**Interfaces:**
- Consumes: Task 1's `HYDRO_ZIP`, `hydro_inputs_zip`, `require_levels_match`.
- Produces: `export_files(series_doc, latest_doc, series_json_sha256, levels_path: Path) -> dict[str, bytes]`;
  `export_publish` passes `paths.levels_read_path()`.

`export_files` calls `require_levels_match(series_doc["scenes"],
parse_levels_bytes(levels_path.read_bytes()))` before building any
file, then `files[HYDRO_ZIP] = hydro_inputs_zip(day, _HOLDER,
_LICENCE_URL, levels_path)` with the same `day` as `_outline`.
`_SUMMED_FILES` stays sorted: `LEEME.txt`, `README.txt`,
`hydro_inputs.zip`, `reservoir_outline.zip`, `series.csv`,
`series_monthly.csv`. README_EN adds: "hydro_inputs.zip holds the
hydrology inputs of the exposed-bed correction (flood-stage map,
stage-area curve, SIH level record, JRC GSW occurrence), with its own
README." README_ES (inside the marked Spanish block): "hydro_inputs.zip
contiene los insumos hidrológicos de la corrección de lecho expuesto
(mapa de cota de inundación, curva cota–área, registro de niveles del
SIH, ocurrencia JRC GSW), con su propio README (en inglés)."

Test fixtures: the `levels` fixture's record must match the synthetic
series (published `level_m` 2010.12 on 2024-01-09: write `2010.123`),
and CLI tests need it where `levels_read_path()` looks — set
`SMOLF_DATA_DIR` to a tmp dir holding `hydro/ENDHD.csv` + `.json` in an
autouse fixture (and in `test_export_defaults_follow_data_dir`). Pure
`export_files` calls (lines ~714, ~786) pass `levels_path`.

- [ ] **Step 1: Write/adjust failing tests:**
  - rename `test_export_allowlist_is_the_six_bundle_files` →
    `..._seven_...`, add `"hydro_inputs.zip"`.
  - `test_sha256sums_covers_hydro_zip` — `SHA256SUMS` has 6 lines, one
    ending `  hydro_inputs.zip`, and `sha256sum`-style check passes.
  - `test_export_refuses_level_record_mismatch` — record with
    `2010.200` on 2024-01-09: exit code 2, output names `2024-01-09`,
    `--out` untouched.
  - `test_export_ships_committed_record_without_refresh` — data dir
    without `hydro/ENDHD.csv` and a series whose levels match the
    committed record (or monkeypatch `require_levels_match` to a no-op):
    the zip's `ENDHD.csv` equals `paths.COMMITTED_LEVELS_PATH.read_bytes()`.
  - `test_readmes_mention_hydro_zip` — `"hydro_inputs.zip"` in both.
- [ ] **Step 2: Run** `uv run pytest tests/test_export.py -q` — new tests FAIL.
- [ ] **Step 3: Implement** the changes listed above.
- [ ] **Step 4: Run** `uv run pytest -q`, `uv run ruff check .`,
  `uv run ruff format --check .` — all PASS.
- [ ] **Step 5: Commit** `feat(export): ship hydro_inputs.zip in the download bundle`.

### Task 3: docs, changelog, real CLI check

**Files:**
- Modify: `docs/downloads.md` (Outside the contract paragraph, Files
  block, new `### Hydrology inputs` section after `### Reservoir outline`),
  `CHANGELOG.md` (`## [Unreleased]` → `### Added`),
  `AGENTS.md` (Download bundle line: add `hydro_inputs.zip`
  (`publish/hydro_inputs.py`, the hydrology inputs as is)). AGENTS.md
  already has an unrelated uncommitted change by the user: do not
  overwrite or commit it; ask the user how to handle it before committing
  AGENTS.md.

- [ ] **Step 1:** In `docs/downloads.md`, replace "computes nothing new"
  wording: the bundle re-expresses contract figures and also carries the
  committed hydrology inputs unchanged; the level record is checked
  against `series.json`'s `level_m`. Document members, sources, licences,
  guard, determinism, and "first released in smolf <next minor>".
- [ ] **Step 2:** CHANGELOG line: "`smolf export series-csv` also writes
  `hydro_inputs.zip`: the flood-stage map, stage–area curve, SIH level
  record and JRC GSW occurrence the exposed-bed correction uses, with
  their provenance sidecars and a README with the removal rule."
- [ ] **Step 3:** Real CLI via the `verify-smolf` skill: export from the
  latest real publish into a scratch dir; `sha256sum -c SHA256SUMS`
  passes; `unzip -l hydro_inputs.zip` lists the 8 members; running the
  export twice gives identical `hydro_inputs.zip` sha256.
- [ ] **Step 4:** `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` — PASS.
- [ ] **Step 5: Commit** `docs(downloads): describe hydro_inputs.zip`.
