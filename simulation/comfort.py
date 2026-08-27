from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from simulation.grid import Grid, Weather
from simulation.radiation import SIGMA, sky_longwave


def mean_radiant_temperature(
    grid: Grid,
    weather: Weather,
    surface_k: NDArray[np.float64],
    incident: NDArray[np.float64],
    f_sun: NDArray[np.float64],
) -> NDArray[np.float64]:
    shortwave = 0.70 * (
        0.22 * weather.sw_direct_wm2 * f_sun
        + grid.sky_view_ped * weather.sw_diffuse_wm2
        + 0.5 * (1.0 - grid.sky_view_ped) * grid.albedo * incident
    )
    longwave = 0.97 * (
        grid.sky_view_ped * sky_longwave(weather)
        + 0.5 * (1.0 - grid.sky_view_ped) * grid.emissivity * SIGMA * surface_k**4
    )
    return np.clip(((shortwave + longwave) / (0.97 * SIGMA)) ** 0.25, 250.0, 380.0)


def utci_field(
    air_k: NDArray[np.float64],
    mrt_k: NDArray[np.float64],
    speed_ms: NDArray[np.float64],
    rh_pct: float,
) -> NDArray[np.float64]:
    try:
        from pythermalcomfort.models import utci

        result = utci(
            tdb=air_k - 273.15,
            tr=mrt_k - 273.15,
            v=np.clip(speed_ms, 0.5, 17.0),
            rh=rh_pct,
            limit_inputs=False,
        )
        values = np.asarray(getattr(result, "utci", result), dtype=np.float64)
    except (ImportError, TypeError, AttributeError):
        values = (
            air_k
            - 273.15
            + 0.22 * (mrt_k - air_k)
            - 0.35 * np.clip(speed_ms - 0.5, 0, None)
            + 0.012 * (rh_pct - 50)
        )
    return values + 273.15


def stress_excess(utci_k: NDArray[np.float64]) -> NDArray[np.float64]:
    return np.maximum(0.0, utci_k - 299.15)
