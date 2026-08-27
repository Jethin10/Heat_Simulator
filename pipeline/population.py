from __future__ import annotations

import numpy as np


def build_population_proxy(
    poi_density: np.ndarray,
    way_density: np.ndarray,
    floor_occupancy: np.ndarray,
    ward_population: float,
    outdoor_exposure_share: float = 0.10,
) -> dict[str, np.ndarray | float]:
    layers = [
        np.asarray(value, dtype=np.float64) for value in (poi_density, way_density, floor_occupancy)
    ]
    if len({layer.shape for layer in layers}) != 1:
        raise ValueError("population proxy layers must have identical shapes")
    normalized = []
    for layer in layers:
        span = float(np.nanmax(layer) - np.nanmin(layer))
        normalized.append((layer - np.nanmin(layer)) / span if span > 0 else np.zeros_like(layer))
    raw = 0.45 * normalized[0] + 0.30 * normalized[1] + 0.25 * normalized[2] + 1e-6
    expected = ward_population * outdoor_exposure_share
    population = raw * (expected / raw.sum())
    return {
        "population": population.astype(np.float32),
        "poi_density": layers[0].astype(np.float32),
        "way_density": layers[1].astype(np.float32),
        "floor_occupancy": layers[2].astype(np.float32),
        "calibration_total": float(expected),
    }
