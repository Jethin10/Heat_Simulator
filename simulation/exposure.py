from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from simulation.comfort import stress_excess
from simulation.grid import Grid


def exposure_field(grid: Grid, utci_k: NDArray[np.float64]) -> NDArray[np.float64]:
    return grid.population * grid.duration_h * stress_excess(utci_k)


def total_exposure(grid: Grid, utci_k: NDArray[np.float64]) -> float:
    return float(np.sum(exposure_field(grid, utci_k)))


def calibrate_population(
    raw: NDArray[np.float64],
    ward_population: float,
    outdoor_fraction: float = 0.15,
    hours: float = 1.0,
) -> NDArray[np.float64]:
    raw = np.maximum(np.asarray(raw, dtype=np.float64), 0.0)
    target = ward_population * outdoor_fraction * hours
    return raw * target / max(float(raw.sum()), 1e-12)
