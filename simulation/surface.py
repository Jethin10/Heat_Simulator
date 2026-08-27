from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from simulation.grid import Calibration, Grid, Weather
from simulation.radiation import SIGMA, absorbed_shortwave, longwave_in, shortwave_incident
from simulation.storage import storage_flux
from simulation.vegetation import latent_flux


def solve_surface(
    grid: Grid,
    weather: Weather,
    calibration: Calibration,
    resistance: NDArray[np.float64],
    f_sun: NDArray[np.float64],
) -> tuple[NDArray[np.float64], dict[str, NDArray[np.float64]]]:
    incident = shortwave_incident(grid, weather, f_sun)
    short_abs = absorbed_shortwave(grid, incident)
    surface = np.full(grid.count, weather.t_air_k, dtype=np.float64)
    terms: dict[str, NDArray[np.float64]] = {}
    for _ in range(2):
        incoming_lw = longwave_in(grid, weather, surface)
        net = (
            short_abs
            + grid.emissivity * incoming_lw
            - grid.emissivity * SIGMA * surface**4
            + grid.q_anth_wm2
        )
        storage = storage_flux(grid, net)
        latent = latent_flux(grid, calibration, net - storage, weather.t_air_k)
        numerator = (
            short_abs
            + grid.emissivity * incoming_lw
            - grid.emissivity * SIGMA * weather.t_air_k**4
            - latent
            - storage
            + grid.q_anth_wm2
        )
        denominator = 4 * grid.emissivity * SIGMA * weather.t_air_k**3 + 1.164 * 1005.0 / resistance
        surface = np.clip(weather.t_air_k + numerator / denominator, 270.0, 349.9)
        terms = {
            "shortwave_absorbed": short_abs,
            "longwave_in": incoming_lw,
            "net_radiation": net,
            "storage": storage,
            "latent": latent,
            "incident": incident,
        }
    return surface, terms
