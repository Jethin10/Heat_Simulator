from __future__ import annotations

import numpy as np

from simulation.geometry import solar_position
from simulation.grid import Weather, synthetic_grid
from simulation.interventions import TOOLS, Intervention, Tool, apply_properties, legal_mask
from simulation.kernels import truncate_response
from simulation.simulator import Simulator
from simulation.ventilation import aerodynamic_resistance, solve_wind


def test_enclosed_and_rough_grid_has_finite_wind_and_resistance() -> None:
    grid = synthetic_grid(20)
    wind = solve_wind(grid, Weather())
    resistance = aerodynamic_resistance(grid, wind.speed)
    assert np.all(np.isfinite(wind.speed))
    assert np.all(np.isfinite(resistance) & (resistance > 0))


def test_noaa_solar_position_uses_longitude_and_timezone() -> None:
    # NOAA equation-of-time correction places solar noon near 11:20 IST.
    zenith, azimuth = solar_position(26.18, 91.73, 124, 11.33, 5.5)
    assert zenith < 12
    assert abs(azimuth - 180) < 3


def test_baseline_obeys_temperature_and_maximum_principle_contracts() -> None:
    result = Simulator(synthetic_grid(20)).run()
    assert np.all((result.t_surface_k > 270) & (result.t_surface_k < 350))
    assert result.t_air_k.min() >= min(result.t_surface_k.min(), 304.0) - 1e-6
    assert result.t_air_k.max() <= max(result.t_surface_k.max(), 304.0) + 1e-6
    assert np.all(np.isfinite(result.fingerprints))
    assert np.all((result.fingerprints >= 0) & (result.fingerprints <= 1))


def test_legal_tree_changes_accurate_solution_and_resources() -> None:
    grid = synthetic_grid(20)
    cell = int(np.flatnonzero(legal_mask(grid, "tree"))[0])
    simulator = Simulator(grid)
    baseline = simulator.baseline
    changed = simulator.run((Intervention("tree", (cell,)),))
    assert not np.array_equal(changed.t_surface_k, baseline.t_surface_k)
    assert changed.resources == {
        "cost_paise": 4_000_000,
        "water_lpd": 200,
        "land_m2": 20,
    }


def test_synthetic_sixth_tool_uses_generic_property_contract() -> None:
    grid = synthetic_grid(20)
    TOOLS["white_paint"] = Tool("white_paint", 1_000_000, 0, 0, (1, 2, 3, 6), albedo_target=0.80)
    try:
        cell = int(np.flatnonzero(legal_mask(grid, "white_paint"))[0])
        changed = apply_properties(grid, (Intervention("white_paint", (cell,)),))
        assert changed.albedo[cell] == 0.80
    finally:
        TOOLS.pop("white_paint")


def test_adaptive_truncation_captures_requested_mass() -> None:
    y, x = np.indices((20, 20))
    field = np.exp(-((x - 5) ** 2 / 30 + (y - 10) ** 2 / 8)).ravel()
    patch = truncate_response(field, 205, 20, 0.97)
    assert patch.captured >= 0.97
    assert patch.x0 >= 0 and patch.y0 >= 0
