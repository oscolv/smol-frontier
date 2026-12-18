"""Sentinel-1 water/hyacinth classification of one OPERA pass.

The author's threshold rule (docs/decisions.md 25), re-implemented: Lee
filter on OPERA's native 30 m grid, nearest neighbour onto the flood map's
10 m grid, reservoir mask, hyacinth where VH (dB) exceeds the threshold for
the pass's orbit and the day's level regime, minimum mapping unit, then the
exposed-bed correction of hydro/bed.py. The two-Gaussian fit on VH only
reports its separability. Classes: 0 no data, 1 water, 2 hyacinth (the
optical dense-hyacinth code, so correct_bed counts it).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from functools import lru_cache

import numpy as np
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import Affine
from rasterio.warp import reproject
from scipy.ndimage import label, uniform_filter
from shapely.geometry import mapping

from smol_frontier.aoi import reservoir_area_ha, utm_geometry
from smol_frontier.config import s1_settings, settings
from smol_frontier.hydro.bed import BedCorrection, correct_bed
from smol_frontier.hydro.flood_map import FLOOD_NODATA, PIXEL_HA, load_flood_map
from smol_frontier.hydro.levels import level_on
from smol_frontier.sources.opera import WINDOW_CRS, WINDOW_TRANSFORM, PassBands, S1Pass

__all__ = [
    "FLAG_ASC_FULL_RESERVOIR",
    "FLAG_ASC_LATE",
    "FLAG_DESC_DRY_LARGE",
    "FLAG_DESC_MAT_HIGH",
    "FLAG_PARTIAL_COVERAGE",
    "FLAG_RATIO_COHERENCE_LOW",
    "FLAG_RATIO_HYACINTH_ANOMALOUS",
    "FLAG_REGIME_LIMIT",
    "FLAG_REGIME_NO_LEVEL",
    "RULE",
    "S1Classification",
    "S1Grid",
    "S1PassResult",
    "classify_bands",
    "classify_pass",
    "expected_bed_ha",
    "hyacinth_ha_at",
    "lee_filter",
    "level_regime",
    "official_marks",
    "s1_grid",
    "to_reservoir_grid",
]

CLASS_NODATA = settings.CLASS_NODATA
CLASS_WATER = settings.CLASS_WATER
CLASS_HYACINTH = settings.CLASS_DENSE_HYACINTH

# The rule label each series row carries (the author's
# umbral_regimen_v2_opera): a series never mixes rules.
RULE = "threshold_regime_v2_opera"

FLAG_PARTIAL_COVERAGE = "PARTIAL_COVERAGE"
FLAG_RATIO_COHERENCE_LOW = "RATIO_COHERENCE_LOW"
FLAG_RATIO_HYACINTH_ANOMALOUS = "RATIO_HYACINTH_ANOMALOUS"
FLAG_ASC_FULL_RESERVOIR = "ASC_FULL_RESERVOIR"
FLAG_REGIME_LIMIT = "REGIME_LIMIT"
FLAG_REGIME_NO_LEVEL = "REGIME_NO_LEVEL"
FLAG_ASC_LATE = "ASC_LATE"
FLAG_DESC_DRY_LARGE = "DESC_DRY_LARGE"
FLAG_DESC_MAT_HIGH = "DESC_MAT_HIGH"

_MIN_VALID_PX = 20


@dataclass(frozen=True, eq=False)
class S1Grid:
    """The 10 m classification grid: the flood map's, with the reservoir mask."""

    transform: Affine
    shape: tuple[int, int]
    crs: str
    inside: np.ndarray
    flood: np.ndarray


@lru_cache(maxsize=1)
def s1_grid() -> S1Grid:
    """The flood map's grid and the reservoir polygon rasterised on it
    (pixel centre inside, as the author's mask)."""
    flood, transform, crs = load_flood_map()
    geom = mapping(utm_geometry())
    inside = rasterize(
        [(geom, 1)], out_shape=flood.shape, transform=transform, fill=0, dtype="uint8"
    ).astype(bool)
    return S1Grid(transform, tuple(flood.shape), crs, inside, flood)


def lee_filter(img: np.ndarray, size: int, enl: float) -> np.ndarray:
    """Adaptive Lee filter on linear power; 0 = no data, kept as 0.

    Local statistics are normalised over valid pixels only, so the
    reservoir edge is not darkened by the zeros outside it.
    """
    valid = (img > 0).astype(np.float64)
    values = np.where(img > 0, img, 0.0).astype(np.float64)
    count = uniform_filter(valid, size=size, mode="constant", cval=0.0)
    count = np.where(count > 0, count, 1.0)
    mean = uniform_filter(values, size=size, mode="constant", cval=0.0) / count
    square = uniform_filter(values**2, size=size, mode="constant", cval=0.0) / count
    var = np.maximum(square - mean**2, 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        weight = 1.0 - (mean**2 / enl) / var
    weight = np.clip(np.nan_to_num(weight, nan=0.0), 0.0, 1.0)
    out = mean + weight * (values - mean)
    return np.where(img > 0, out, 0.0).astype(np.float32)


def _clean(array: np.ndarray) -> np.ndarray:
    return np.nan_to_num(
        np.asarray(array, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0
    )


def to_reservoir_grid(bands: PassBands, grid: S1Grid) -> tuple[np.ndarray, np.ndarray]:
    """(VV, VH) of a pass on the 10 m grid, masked to the reservoir; 0 = no data.

    Filtered at 30 m, then nearest neighbour: each 10 m pixel copies the
    30 m pixel it falls in. A pass without product gives zeros.
    """
    if bands.no_product:
        zeros = np.zeros(grid.shape, np.float32)
        return zeros, zeros.copy()
    out = []
    for array in (bands.vv30, bands.vh30):
        filtered = lee_filter(
            _clean(array), s1_settings.LEE_WINDOW, s1_settings.LEE_ENL
        )
        dst = np.full(grid.shape, np.nan, np.float32)
        reproject(
            np.where(filtered > 0, filtered, np.nan).astype(np.float32),
            dst,
            src_transform=WINDOW_TRANSFORM,
            src_crs=WINDOW_CRS,
            dst_transform=grid.transform,
            dst_crs=grid.crs,
            src_nodata=np.nan,
            dst_nodata=np.nan,
            resampling=Resampling.nearest,
        )
        out.append(np.where(grid.inside, _clean(dst), 0).astype(np.float32))
    return out[0], out[1]


@dataclass(frozen=True, eq=False)
class S1Classification:
    """The raw classification of one pass (before the bed correction)."""

    class_map: np.ndarray
    method: str  # "threshold_regime" | "no_data"
    threshold_db: float | None
    hyacinth_ha: float
    pct_valid: float
    n_valid: int
    valid_frac: float
    mmu_removed_px: int
    gmm_separability: float
    mean_vh_db: float
    mean_vv_db: float
    ratio_sep: float
    ratio_hyacinth_p50: float
    ratio_water_p90: float


def _mmu(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """Drop 8-connected patches smaller than MMU_PX; (mask, pixels removed)."""
    labels, n = label(mask, structure=np.ones((3, 3), dtype=bool))
    if n == 0:
        return mask, 0
    sizes = np.bincount(labels.ravel())
    sizes[0] = s1_settings.MMU_PX
    small = np.where(sizes < s1_settings.MMU_PX)[0]
    if small.size == 0:
        return mask, 0
    drop = np.isin(labels, small)
    return mask & ~drop, int(drop.sum())


def _gmm_separability(vh_db: np.ndarray) -> float:
    """Separability of a two-Gaussian fit on VH (dB): diagnostic only."""
    from sklearn.mixture import GaussianMixture

    x = vh_db[:, None]
    if x.shape[0] > s1_settings.GMM_MAX_SAMPLES:
        rng = np.random.default_rng(s1_settings.GMM_SEED)
        x = x[rng.choice(x.shape[0], s1_settings.GMM_MAX_SAMPLES, replace=False)]
    gmm = GaussianMixture(
        n_components=2,
        covariance_type="full",
        random_state=s1_settings.GMM_SEED,
        max_iter=200,
        tol=1e-3,
        n_init=3,
    ).fit(x)
    means = gmm.means_
    var = [np.trace(c) / means.shape[1] for c in gmm.covariances_]
    pooled = float(np.sqrt((var[0] + var[1]) / 2.0))
    if pooled < 1e-9:
        return float("inf")
    return float(np.linalg.norm(means[0] - means[1]) / pooled)


def _valid_frac(n_valid: int) -> float:
    return n_valid * PIXEL_HA / reservoir_area_ha()


def classify_bands(
    vv: np.ndarray, vh: np.ndarray, threshold_db: float
) -> S1Classification:
    """Hyacinth where VH (dB) > threshold_db, then the MMU (pure)."""
    class_map = np.zeros(vh.shape, dtype=np.uint8)
    valid = (vv > 0) & (vh > 0)
    n_valid = int(valid.sum())
    if n_valid < _MIN_VALID_PX:
        nan = float("nan")
        return S1Classification(
            class_map, "no_data", None, 0.0, 0.0, n_valid, _valid_frac(n_valid),
            0, nan, nan, nan, nan, nan, nan,
        )  # fmt: skip
    vh_db = 10.0 * np.log10(vh[valid])
    vv_db = 10.0 * np.log10(vv[valid])
    hyacinth = np.zeros(vh.shape, dtype=bool)
    hyacinth[valid] = vh_db > threshold_db
    hyacinth, removed = _mmu(hyacinth)
    class_map[valid] = CLASS_WATER
    class_map[hyacinth] = CLASS_HYACINTH
    n_hyacinth = int(hyacinth.sum())

    ratio = vv_db - vh_db
    final = class_map[valid]
    r_water = ratio[final == CLASS_WATER]
    r_hyacinth = ratio[final == CLASS_HYACINTH]
    nan = float("nan")
    ratio_water_p90 = float(np.percentile(r_water, 90)) if r_water.size > 10 else nan
    ratio_hyacinth_p50 = (
        float(np.percentile(r_hyacinth, 50)) if r_hyacinth.size > 10 else nan
    )
    ratio_sep = nan
    if r_water.size > 10 and r_hyacinth.size > 10:
        pooled = np.sqrt((r_water.std() ** 2 + r_hyacinth.std() ** 2) / 2.0)
        if pooled > 1e-9:
            ratio_sep = float(abs(r_hyacinth.mean() - r_water.mean()) / pooled)
    return S1Classification(
        class_map=class_map,
        method="threshold_regime",
        threshold_db=float(threshold_db),
        hyacinth_ha=n_hyacinth * PIXEL_HA,
        pct_valid=100.0 * n_hyacinth / n_valid,
        n_valid=n_valid,
        valid_frac=_valid_frac(n_valid),
        mmu_removed_px=removed,
        gmm_separability=_gmm_separability(vh_db),
        mean_vh_db=float(vh_db.mean()),
        mean_vv_db=float(vv_db.mean()),
        ratio_sep=ratio_sep,
        ratio_hyacinth_p50=ratio_hyacinth_p50,
        ratio_water_p90=ratio_water_p90,
    )


def hyacinth_ha_at(vv: np.ndarray, vh: np.ndarray, threshold_db: float) -> float:
    """Raw hyacinth hectares (after the MMU) at another threshold, without
    the GMM: the REGIME_LIMIT alternative (pure)."""
    valid = (vv > 0) & (vh > 0)
    if int(valid.sum()) < _MIN_VALID_PX:
        return 0.0
    hyacinth = np.zeros(vh.shape, dtype=bool)
    hyacinth[valid] = 10.0 * np.log10(vh[valid]) > threshold_db
    hyacinth, _ = _mmu(hyacinth)
    return int(hyacinth.sum()) * PIXEL_HA


def expected_bed_ha(flood: np.ndarray, level_m: float) -> float:
    """Hectares of staged bed above the day's level (correct_bed's rule)."""
    staged = flood != FLOOD_NODATA
    bed = staged & (np.asarray(flood, dtype=np.float64) > level_m)
    return round(float(bed.sum()) * PIXEL_HA, 2)


def level_regime(expected_bed: float | None) -> str:
    """EXPOSED_BED above REGIME_BED_MIN_HA, FULL below, NO_LEVEL without a level."""
    if expected_bed is None:
        return "NO_LEVEL"
    return "EXPOSED_BED" if expected_bed > s1_settings.REGIME_BED_MIN_HA else "FULL"


def official_marks(
    orbit: str, method: str, bed: BedCorrection
) -> tuple[bool, list[str]]:
    """(official_use, the official-method flags) of one pass (pure).

    official_use: the official orbit (DESC) with data. ASC_LATE on every
    ASC pass. DESC_DRY_LARGE / DESC_MAT_HIGH read the corrected hectares,
    so they need the bed correction.
    """
    if orbit == "ASC":
        return False, [FLAG_ASC_LATE]
    official = orbit == s1_settings.OFFICIAL_ORBIT and method != "no_data"
    corrected = bed.hyacinth_corrected_ha
    if not official or not bed.applied or corrected is None:
        return official, []
    if level_regime(bed.expected_bed_ha) == "EXPOSED_BED":
        return official, [
            FLAG_DESC_DRY_LARGE
        ] if corrected > s1_settings.DESC_DRY_LARGE_HA else []
    return official, [
        FLAG_DESC_MAT_HIGH
    ] if corrected > s1_settings.DESC_MAT_HIGH_HA else []


@dataclass(frozen=True, eq=False)
class S1PassResult:
    """Everything a series row needs from one pass."""

    s1_pass: S1Pass
    raw: S1Classification
    level_m: float | None
    regime: str
    expected_bed_ha: float | None
    alt_hyacinth_ha: float | None
    bed: BedCorrection
    bed_regime: str
    flags: tuple[str, ...]
    official_use: bool


def _level(day: date) -> float | None:
    level = level_on(day)
    return None if level is None or math.isnan(level) else level


def classify_pass(s1_pass: S1Pass, bands: PassBands) -> S1PassResult:
    """Classify one pass on its UTC day and correct it for exposed bed.

    The day's level picks the regime and the threshold; without a level the
    single per-orbit threshold is used (REGIME_NO_LEVEL). Callers refuse
    days after the local SIH record first (check_days_covered).
    """
    grid = s1_grid()
    vv, vh = to_reservoir_grid(bands, grid)
    level = _level(s1_pass.date)
    bed_ha = None if level is None else expected_bed_ha(grid.flood, level)
    regime = level_regime(bed_ha)
    raw = classify_bands(vv, vh, s1_settings.vh_threshold_db(s1_pass.orbit, regime))
    alt = None
    low, high = s1_settings.REGIME_LIMIT_HA
    if raw.method != "no_data" and bed_ha is not None and low <= bed_ha <= high:
        other = "FULL" if regime == "EXPOSED_BED" else "EXPOSED_BED"
        alt = hyacinth_ha_at(vv, vh, s1_settings.vh_threshold_db(s1_pass.orbit, other))
    bed = correct_bed(raw.class_map, grid.transform, grid.crs, s1_pass.date)
    bed_regime = level_regime(bed.expected_bed_ha if bed.applied else None)

    flags: list[str] = []
    if np.isfinite(raw.valid_frac) and raw.valid_frac < s1_settings.VALID_FRAC_MIN:
        flags.append(FLAG_PARTIAL_COVERAGE)
    if np.isfinite(raw.ratio_sep) and raw.ratio_sep < s1_settings.RATIO_SEP_MIN:
        flags.append(FLAG_RATIO_COHERENCE_LOW)
    if (
        np.isfinite(raw.ratio_hyacinth_p50)
        and raw.ratio_hyacinth_p50 < s1_settings.RATIO_HYACINTH_MIN_DB
    ):
        flags.append(FLAG_RATIO_HYACINTH_ANOMALOUS)
    if bed.applied and s1_pass.orbit == "ASC" and bed_regime != "EXPOSED_BED":
        flags.append(FLAG_ASC_FULL_RESERVOIR)
    if alt is not None:
        flags.append(FLAG_REGIME_LIMIT)
    if raw.method != "no_data" and regime == "NO_LEVEL":
        flags.append(FLAG_REGIME_NO_LEVEL)
    official, official_flags = official_marks(s1_pass.orbit, raw.method, bed)
    flags += official_flags
    return S1PassResult(
        s1_pass=s1_pass,
        raw=raw,
        level_m=level,
        regime=regime,
        expected_bed_ha=bed_ha,
        alt_hyacinth_ha=alt,
        bed=bed,
        bed_regime=bed_regime,
        flags=tuple(flags),
        official_use=official,
    )
