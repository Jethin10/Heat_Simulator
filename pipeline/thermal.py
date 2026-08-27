from __future__ import annotations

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
