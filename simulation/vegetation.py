from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from simulation.grid import Calibration, Grid


def saturation_slope_pa_k(t_air_k: float) -> float:
    t_c = float(np.clip(t_air_k, 250.0, 340.0) - 273.15)
    saturation = 610.8 * np.exp(17.27 * t_c / (t_c + 237.3))
    return float(4098.0 * saturation / (t_c + 237.3) ** 2)


def latent_flux(
    grid: Grid, calibration: Calibration, available: NDArray[np.float64], t_air_k: float
) -> NDArray[np.float64]:
    slope = saturation_slope_pa_k(t_air_k)
    omega = 1.26 * grid.f_veg * calibration.beta_soil
    omega = np.where(grid.land_class == 4, 1.26, omega)
    return np.maximum(0.0, omega * slope / (slope + 66.0) * available)
