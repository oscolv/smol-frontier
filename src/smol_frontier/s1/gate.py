"""S1 identity gate: a built S1 series against the author's reference.

Every reference pass must be in the series with the same raw hyacinth
hectares, threshold, alternative-regime hectares, official use, flags
(the author's codes mapped to smolf's), granules and content sha256. The
corrected hectares are a measured tolerance (docs/decisions.md 25): the
gate reports their differences and does not fail on them.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from smol_frontier.config import PROJECT_ROOT

__all__ = [
    "FLAG_CODES",
    "REFERENCE_CSV",
    "S1GateResult",
    "compare",
    "load_reference",
    "render",
]

REFERENCE_CSV = (
    PROJECT_ROOT / "tests/reference/s1_serie_sar_2017-01-01_2026-12-14_v2026-12-17.csv"
)

# The author's flag codes (Spanish) and smolf's (AGENTS.md glossary).
FLAG_CODES = {
    "ASC_TARDE": "ASC_LATE",
    "ASC_VASO_LLENO": "ASC_FULL_RESERVOIR",
    "DESC_LECHO_GRANDE": "DESC_DRY_LARGE",
    "DESC_MANTO_ALTO": "DESC_MAT_HIGH",
    "REGIMEN_LIMITE": "REGIME_LIMIT",
    "REGIMEN_SIN_COTA": "REGIME_NO_LEVEL",
    "RATIO_COHERENCIA_BAJA": "RATIO_COHERENCE_LOW",
    "RATIO_LIRIO_ANOMALO": "RATIO_HYACINTH_ANOMALOUS",
    "COBERTURA_PARCIAL": "PARTIAL_COVERAGE",
}


def _float(value: str) -> float | None:
    return float(value) if value not in ("", None) else None


def load_reference(path: Path = REFERENCE_CSV) -> dict[str, dict[str, object]]:
    """The reference passes by item id, in smolf's terms."""
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return {
        r["item_id"]: {
            "date": r["fecha"],
            "orbit": r["orbita"],
            "hyacinth_raw_ha": float(r["area_lirio_ha"]),
            "hyacinth_corrected_ha": _float(r["lirio_corr_ha"]),
            "official_use": r["uso_oficial"] == "True",
            "flags": "|".join(FLAG_CODES[f] for f in r["flags"].split("|") if f),
            "alt_hyacinth_raw_ha": _float(r["area_lirio_alt_ha"]),
            "threshold_db": _float(r["umbral_vh_db"]),
            "granules": r["opera_granulos"],
            "sha256": r["opera_sha256"],
        }
        for r in rows
    }


_EXACT = (
    "hyacinth_raw_ha",
    "threshold_db",
    "alt_hyacinth_raw_ha",
    "official_use",
    "flags",
    "granules",
    "sha256",
)


def _series_value(column: str, text: str) -> object:
    if column == "official_use":
        return text == "true"
    if column in ("flags", "granules", "sha256"):
        return text
    return _float(text)


@dataclass(frozen=True)
class S1GateResult:
    """Per-pass mismatches on the gated columns and the corrected deltas."""

    reference_passes: int
    missing: list[str]
    mismatches: list[tuple[str, str, object, object]]
    corrected_deltas: list[tuple[str, float]]
    corrected_unpaired: list[str]

    @property
    def passed(self) -> bool:
        return not self.missing and not self.mismatches


def compare(series_csv: Path, reference: dict[str, dict[str, object]]) -> S1GateResult:
    """Compare a series_s1.csv with the reference (pure apart from reading it)."""
    with open(series_csv, newline="", encoding="utf-8") as handle:
        rows = {r["item_id"]: r for r in csv.DictReader(handle)}
    missing, mismatches, deltas, unpaired = [], [], [], []
    for item_id, ref in reference.items():
        row = rows.get(item_id)
        if row is None:
            missing.append(item_id)
            continue
        for column in _EXACT:
            ours = _series_value(column, row[column])
            if ours != ref[column]:
                mismatches.append((item_id, column, ours, ref[column]))
        ours_corr = _float(row["hyacinth_corrected_ha"])
        if ours_corr is None or ref["hyacinth_corrected_ha"] is None:
            if ours_corr != ref["hyacinth_corrected_ha"]:
                unpaired.append(item_id)
            continue
        deltas.append((item_id, round(ours_corr - ref["hyacinth_corrected_ha"], 2)))
    return S1GateResult(len(reference), missing, mismatches, deltas, unpaired)


def render(result: S1GateResult, series_csv: Path, series_sha256: str | None) -> str:
    """The gate report (Markdown)."""
    nonzero = [(i, d) for i, d in result.corrected_deltas if d != 0]
    worst = sorted(nonzero, key=lambda x: -abs(x[1]))[:10]
    identical = (
        result.reference_passes
        - len(result.missing)
        - len({m[0] for m in result.mismatches})
    )
    lines = [
        "# S1 identity gate",
        "",
        f"- Series: {series_csv} (sha256 {series_sha256 or '-'})",
        f"- Reference: {REFERENCE_CSV.name} ({result.reference_passes} passes)",
        f"- Verdict: **{'PASS' if result.passed else 'FAIL'}**",
        f"- Identical on the gated columns: {identical} / {result.reference_passes}",
        f"- Missing from the series: {len(result.missing)}",
        f"- Mismatches: {len(result.mismatches)}",
        "",
        "## Corrected hectares (tolerance, not gated)",
        "",
        f"- Compared: {len(result.corrected_deltas)}; different: {len(nonzero)}",
        f"- Max |delta|: {max((abs(d) for _, d in nonzero), default=0.0):.2f} ha",
        f"- Corrected on one side only: {len(result.corrected_unpaired)}",
    ]
    if worst:
        lines += ["", "| item_id | delta ha |", "|---|---|"]
        lines += [f"| {i} | {d:+.2f} |" for i, d in worst]
    if result.mismatches:
        lines += [
            "",
            "## Mismatches",
            "",
            "| item_id | column | smolf | reference |",
            "|---|---|---|---|",
        ]
        lines += [f"| {i} | {c} | {o} | {r} |" for i, c, o, r in result.mismatches[:50]]
    if result.missing:
        lines += ["", "## Missing", "", ", ".join(result.missing[:50])]
    return "\n".join(lines) + "\n"
