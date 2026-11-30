"""Shared fixtures of the test suite."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

# The 21 scenes dated 2024-07-29 to 2025-01-15 of run 20261119T200232
# (``series_sha256``
# a4f0473ffec7e28e63a9ab9a71c7a2b172511fbd3d0f0a2c91715a211a91dad5), copied
# from its ``series.json``. They are the author's data, licensed CC BY 4.0.
LOGISTIC_FIXTURE = Path(__file__).parent / "fixtures" / "logistic_2024_window.csv"


@pytest.fixture(scope="session")
def logistic_scenes() -> list[dict]:
    """The logistic fixture rows as ``series.json`` scene dicts."""
    scenes = []
    with LOGISTIC_FIXTURE.open(newline="") as fh:
        for row in csv.DictReader(fh):
            scene: dict = {"date": row["date"], "display_status": row["display_status"]}
            scene["quality_light"] = row["quality_light"]
            for key in ("valid_frac", "hyacinth_corrected_ha", "hyacinth_raw_ha"):
                scene[key] = float(row[key]) if row[key] else None
            scenes.append(scene)
    return scenes
