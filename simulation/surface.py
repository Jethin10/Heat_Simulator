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
    iterations: int = 2,
    fixed_surrounding_k: NDArray[np.float64] | None = None,
) -> tuple[NDArray[np.float64], dict[str, NDArray[np.float64]]]:
    if iterations < 1 or iterations > 3:
        raise ValueError("surface solve supports one to three diagnostic Picard iterations")
    incident = shortwave_incident(grid, weather, f_sun)
    short_abs = absorbed_shortwave(grid, incident)
    surface = np.full(grid.count, weather.t_air_k, dtype=np.float64)
    terms: dict[str, NDArray[np.float64]] = {}
    for _ in range(iterations):
        # Hold the surrounding longwave field fixed for this radiative pass,
        # while converging the local nonlinear energy balance.  The plan's
        # two-pass contract refers to these surrounding-field updates, not to
        # stopping Newton's method after one step.
        incoming_lw = longwave_in(
            grid,
            weather,
            surface if fixed_surrounding_k is None else fixed_surrounding_k,
        )
        sensible_coefficient = 1.164 * 1005.0 / resistance
        for _newton_step in range(64):
            net = (
                short_abs
                + grid.emissivity * incoming_lw
                - grid.emissivity * SIGMA * surface**4
                + grid.q_anth_wm2
            )
            storage = storage_flux(grid, net)
            latent = latent_flux(grid, calibration, net - storage, weather.t_air_k)
            residual = (
                short_abs
                + grid.emissivity * incoming_lw
                - grid.emissivity * SIGMA * surface**4
                - sensible_coefficient * (surface - weather.t_air_k)
                - latent
                - storage
                + grid.q_anth_wm2
            )
            derivative = 4 * grid.emissivity * SIGMA * surface**3 + sensible_coefficient
            # Damping prevents oscillation at the piecewise latent-heat gate
            # for saturated vegetation and water cells.
            updated = np.clip(surface + 0.70 * residual / derivative, 270.0, 349.9)
            movement = float(np.max(np.abs(updated - surface)))
            surface = updated
            if movement < 1e-4:
                break
        else:
            raise ValueError("surface energy balance did not converge")
        terms = {
            "shortwave_absorbed": short_abs,
            "longwave_in": incoming_lw,
            "net_radiation": net,
            "storage": storage,
            "latent": latent,
            "incident": incident,
        }
    return surface, terms
