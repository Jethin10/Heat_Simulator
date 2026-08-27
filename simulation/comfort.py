from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from pythermalcomfort.models import utci

from simulation.grid import Grid, Weather
from simulation.radiation import SIGMA, sky_longwave


def mean_radiant_temperature(
    grid: Grid,
    weather: Weather,
    surface_k: NDArray[np.float64],
    incident: NDArray[np.float64],
    f_sun: NDArray[np.float64],
) -> NDArray[np.float64]:
    # A standing person sees the ground over the lower hemisphere regardless
    # of how open the sky is.  SVF partitions only the upper hemisphere
    # between sky and surrounding walls.  Keeping the 0.5 ground view factor
    # is essential to reproduce the measured cool-pavement MRT trade-off.
    ground_view = 0.5
    sky_view = 0.5 * grid.sky_view_ped
    shortwave = 0.70 * (
        0.22 * weather.sw_direct_wm2 * f_sun
        + sky_view * weather.sw_diffuse_wm2
        + ground_view * grid.albedo * incident
    )
    longwave = 0.97 * (
        sky_view * sky_longwave(weather) + ground_view * grid.emissivity * SIGMA * surface_k**4
    )
    return np.clip(((shortwave + longwave) / (0.97 * SIGMA)) ** 0.25, 250.0, 380.0)


def utci_field(
    air_k: NDArray[np.float64],
    mrt_k: NDArray[np.float64],
    speed_ms: NDArray[np.float64],
    rh_pct: float,
) -> NDArray[np.float64]:
    result = utci(
        tdb=air_k - 273.15,
        tr=mrt_k - 273.15,
        v=np.clip(speed_ms, 0.5, 17.0),
        rh=rh_pct,
        limit_inputs=False,
    )
    values = np.asarray(getattr(result, "utci", result), dtype=np.float64)
    return values + 273.15


def stress_excess(utci_k: NDArray[np.float64]) -> NDArray[np.float64]:
    return np.maximum(0.0, utci_k - 299.15)
