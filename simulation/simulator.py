from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter

import numpy as np
from numpy.typing import NDArray

from simulation.air import AirOperator, assemble_air_operator, solve_air
from simulation.comfort import mean_radiant_temperature, utci_field
from simulation.exposure import exposure_field
from simulation.fingerprint import thermal_fingerprint
from simulation.geometry import shadow_fraction
from simulation.grid import Calibration, Grid, Weather
from simulation.interventions import Intervention, apply_properties, resource_totals
from simulation.surface import solve_surface
from simulation.ventilation import WindField, aerodynamic_resistance, solve_wind


@dataclass(frozen=True)
class SimulationResult:
    t_surface_k: NDArray[np.float64]
    t_air_k: NDArray[np.float64]
    mrt_k: NDArray[np.float64]
    utci_k: NDArray[np.float64]
    exposure: NDArray[np.float64]
    wind: WindField
    fingerprints: NDArray[np.float64]
    resources: dict[str, int]
    compute_ms: float

    @property
    def total_exposure(self) -> float:
        return float(self.exposure.sum())


class Simulator:
    def __init__(
        self, grid: Grid, weather: Weather | None = None, calibration: Calibration | None = None
    ):
        self.grid = grid
        self.weather = weather or Weather()
        self.calibration = calibration or Calibration()
        self.grid.validate()
        self._baseline: SimulationResult | None = None

    def run(self, portfolio: tuple[Intervention, ...] = ()) -> SimulationResult:
        started = perf_counter()
        modified = apply_properties(self.grid, portfolio)
        wind = solve_wind(modified, self.weather)
        resistance = aerodynamic_resistance(modified, wind.speed)
        f_sun = shadow_fraction(
            modified.building_height_m.reshape(modified.height, modified.width),
            modified.canopy_frac.reshape(modified.height, modified.width),
            self.weather.solar_zenith_deg,
            self.weather.solar_azimuth_deg,
            modified.cell_size_m,
        ).ravel()
        surface, terms = solve_surface(modified, self.weather, self.calibration, resistance, f_sun)
        operator: AirOperator = assemble_air_operator(modified, self.calibration, wind, resistance)
        air = solve_air(operator, modified, surface, self.weather, self.calibration)
        mrt = mean_radiant_temperature(modified, self.weather, surface, terms["incident"], f_sun)
        utci = utci_field(air, mrt, wind.speed, self.weather.rh_pct)
        exposure = exposure_field(modified, utci)
        fingerprints = thermal_fingerprint(modified, terms, wind.restriction)
        return SimulationResult(
            surface,
            air,
            mrt,
            utci,
            exposure,
            wind,
            fingerprints,
            resource_totals(portfolio),
            (perf_counter() - started) * 1000,
        )

    @property
    def baseline(self) -> SimulationResult:
        if self._baseline is None:
            self._baseline = self.run()
        return self._baseline
