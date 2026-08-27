from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csr_matrix
from scipy.sparse.linalg import SuperLU, splu

from simulation.grid import Calibration, Grid, Weather
from simulation.ventilation import WindField


@dataclass(frozen=True)
class AirOperator:
    matrix: csr_matrix
    lu: SuperLU
    tau_c: NDArray[np.float64]


def vertical_coupling(grid: Grid) -> NDArray[np.float64]:
    """Couple elevated roof sources into the pedestrian canopy slab."""
    building = grid.building_height_m > 0
    mean_height = float(np.mean(grid.building_height_m[building])) if np.any(building) else 8.0
    mixing_depth = 10.0 + max(mean_height, 1.0) / 2.0
    return np.where(
        grid.land_class == 3,
        np.exp(-grid.building_height_m / mixing_depth),
        1.0,
    )


def assemble_air_operator(
    grid: Grid, calibration: Calibration, wind: WindField, resistance: NDArray[np.float64]
) -> AirOperator:
    rows: list[int] = []
    cols: list[int] = []
    data: list[float] = []
    delta = grid.cell_size_m
    diffusion = calibration.kappa_h / delta**2
    tau_c = resistance * 10.0
    for y in range(grid.height):
        for x in range(grid.width):
            index = y * grid.width + x
            u = wind.u[index]
            v = wind.v[index]
            diag = (
                (abs(u) + abs(v)) / delta + 4 * diffusion + 1 / tau_c[index] + 1 / calibration.tau_v
            )
            neighbours = [
                (x - 1, y, -max(u, 0.0) / delta - diffusion),
                (x + 1, y, -max(-u, 0.0) / delta - diffusion),
                (x, y - 1, -max(v, 0.0) / delta - diffusion),
                (x, y + 1, -max(-v, 0.0) / delta - diffusion),
            ]
            for nx, ny, coefficient in neighbours:
                if 0 <= nx < grid.width and 0 <= ny < grid.height:
                    rows.append(index)
                    cols.append(ny * grid.width + nx)
                    data.append(coefficient)
                else:
                    diag += coefficient
            rows.append(index)
            cols.append(index)
            data.append(diag)
    matrix = csr_matrix((data, (rows, cols)), shape=(grid.count, grid.count))
    return AirOperator(matrix, splu(matrix.tocsc()), tau_c)


def solve_air(
    operator: AirOperator,
    grid: Grid,
    surface_k: NDArray[np.float64],
    weather: Weather,
    calibration: Calibration,
) -> NDArray[np.float64]:
    effective_surface = weather.t_air_k + (surface_k - weather.t_air_k) * vertical_coupling(grid)
    rhs = effective_surface / operator.tau_c + weather.t_air_k / calibration.tau_v
    solved = operator.lu.solve(rhs)
    low = min(float(effective_surface.min()), weather.t_air_k) - 1e-6
    high = max(float(effective_surface.max()), weather.t_air_k) + 1e-6
    if not np.all(np.isfinite(solved)) or np.any((solved < low) | (solved > high)):
        raise ValueError("air solver violated the discrete maximum principle")
    return solved
