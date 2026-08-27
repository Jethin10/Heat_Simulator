from __future__ import annotations

from pathlib import Path

import numpy as np


def sanitize_temperature(values: np.ndarray, maximum_clamped_fraction: float = 0.005) -> np.ndarray:
    values = np.asarray(values, dtype=np.float64)
    invalid = ~np.isfinite(values) | (values < 250.0) | (values > 340.0)
    if invalid.mean() > maximum_clamped_fraction:
        raise ValueError(f"{invalid.mean():.2%} of thermal cells need clamping; limit is 0.50%")
    result = np.nan_to_num(values, nan=295.0, posinf=340.0, neginf=250.0)
    return np.clip(result, 250.0, 340.0)


def landsat_valid_mask(qa_pixel: np.ndarray, st_qa_k: np.ndarray) -> np.ndarray:
    qa = np.asarray(qa_pixel, dtype=np.uint16)
    cloud_or_shadow = ((qa >> 3) & 1).astype(bool) | ((qa >> 4) & 1).astype(bool)
    try:
        from scipy.ndimage import binary_dilation

        cloud_or_shadow = binary_dilation(cloud_or_shadow, iterations=2)
    except ImportError:  # pragma: no cover - scipy is a runtime dependency
        pass
    return ~cloud_or_shadow & np.isfinite(st_qa_k) & (np.asarray(st_qa_k) < 2.0)


def aggregate_area_weighted(
    values: np.ndarray, source_cell_m: float, target_cell_m: float
) -> np.ndarray:
    values = np.asarray(values, dtype=np.float64)
    ratio = target_cell_m / source_cell_m
    integer_ratio = int(round(ratio))
    if integer_ratio <= 0 or not np.isclose(ratio, integer_ratio):
        raise ValueError("target cell size must be an integer multiple of source cell size")
    height = values.shape[0] // integer_ratio
    width = values.shape[1] // integer_ratio
    cropped = values[: height * integer_ratio, : width * integer_ratio]
    return np.nanmean(cropped.reshape(height, integer_ratio, width, integer_ratio), axis=(1, 3))


def load_thermal(path: Path) -> dict[str, np.ndarray | float]:
    """Load a prepared Landsat footprint without inventing missing QA evidence."""
    if path.suffix.lower() != ".npz":
        raise ValueError("thermal evidence must be an NPZ with surface_k, qa_pixel and st_qa_k")
    with np.load(path) as values:
        missing = {"surface_k", "qa_pixel", "st_qa_k"} - set(values.files)
        if missing:
            raise ValueError(f"thermal NPZ is missing: {', '.join(sorted(missing))}")
        surface = np.asarray(values["surface_k"], dtype=np.float64)
        qa_pixel = np.asarray(values["qa_pixel"], dtype=np.uint16)
        st_qa = np.asarray(values["st_qa_k"], dtype=np.float64)
        source_cell_m = float(values["cell_size_m"]) if "cell_size_m" in values else 30.0
    if surface.shape != qa_pixel.shape or surface.shape != st_qa.shape:
        raise ValueError("thermal evidence arrays must have identical shapes")
    valid = landsat_valid_mask(qa_pixel, st_qa)
    cloud_pct = 100.0 * (1.0 - valid.mean())
    qa_coverage = float(np.mean(np.isfinite(st_qa) & (st_qa < 2.0)))
    if cloud_pct >= 5.0:
        raise ValueError(f"thermal scene has {cloud_pct:.2f}% invalid/cloud cells; limit is <5%")
    if qa_coverage < 0.90:
        raise ValueError(f"ST_QA <2 K coverage is {qa_coverage:.2%}; minimum is 90%")
    sanitized = surface.copy()
    if valid.any():
        sanitized[valid] = sanitize_temperature(surface[valid])
    sanitized[~valid] = np.nan
    return {
        "surface_k": sanitized,
        "valid": valid,
        "st_qa_k": st_qa,
        "cell_size_m": source_cell_m,
        "cloud_pct": cloud_pct,
        "st_qa_mean_k": float(np.mean(st_qa[valid])),
    }
