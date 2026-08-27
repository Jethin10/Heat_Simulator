from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import convolve

from simulation.grid import Grid, Weather

SIGMA = 5.670374419e-8


def vapour_pressure_hpa(t_air_k: float, rh_pct: float) -> float:
    t_c = np.clip(t_air_k, 250.0, 340.0) - 273.15
    saturation_pa = 610.8 * np.exp(17.27 * t_c / (t_c + 237.3))
    return float(saturation_pa * rh_pct / 100.0 / 100.0)


def sky_longwave(weather: Weather) -> float:
    emissivity = 1.24 * (
        vapour_pressure_hpa(weather.t_air_k, weather.rh_pct) / weather.t_air_k
    ) ** (1 / 7)
    return float(np.clip(emissivity, 0.5, 1.0) * SIGMA * weather.t_air_k**4)


def shortwave_incident(
    grid: Grid, weather: Weather, f_sun: NDArray[np.float64]
) -> NDArray[np.float64]:
    sun = weather.sw_direct_wm2 * f_sun + weather.sw_diffuse_wm2 * grid.sky_view_ground
    kernel = np.zeros((7, 7), dtype=np.float64)
    yy, xx = np.indices(kernel.shape)
    distance = np.hypot(xx - 3, yy - 3)
    mask = (distance > 0) & (distance <= 3)
    kernel[mask] = 1.0 / distance[mask]
    kernel /= kernel.sum()
    reflected_neighbours = convolve(
        (grid.albedo * sun).reshape(grid.height, grid.width), kernel, mode="nearest"
    ).ravel()
    return sun + (1.0 - grid.sky_view_ground) * reflected_neighbours


def longwave_in(
    grid: Grid, weather: Weather, surface_k: NDArray[np.float64] | None = None
) -> NDArray[np.float64]:
    if surface_k is None:
        surrounding = np.full(grid.count, weather.t_air_k)
    else:
        kernel = np.ones((3, 3), dtype=np.float64) / 9.0
        surrounding = convolve(
            surface_k.reshape(grid.height, grid.width), kernel, mode="nearest"
        ).ravel()
    l_sky = sky_longwave(weather)
    l_surrounding = grid.emissivity * SIGMA * surrounding**4
    return grid.sky_view_ground * l_sky + (1.0 - grid.sky_view_ground) * l_surrounding


def absorbed_shortwave(grid: Grid, incident: NDArray[np.float64]) -> NDArray[np.float64]:
    return (1.0 - grid.albedo) * incident
