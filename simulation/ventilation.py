from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csr_matrix
from scipy.sparse.linalg import splu

from simulation.grid import Grid, Weather


@dataclass(frozen=True)
class WindField:
    pressure: NDArray[np.float64]
    u: NDArray[np.float64]
    v: NDArray[np.float64]
    speed: NDArray[np.float64]
    restriction: NDArray[np.float64]


def _edges_for_direction(direction_deg: float) -> tuple[str, str]:
    radians = math.radians(direction_deg)
    vx, vy = -math.sin(radians), math.cos(radians)
    if abs(vx) >= abs(vy):
        return ("west", "east") if vx > 0 else ("east", "west")
    return ("north", "south") if vy > 0 else ("south", "north")


def solve_wind(
    grid: Grid, weather: Weather, porosity: NDArray[np.float64] | None = None
) -> WindField:
    phi = np.clip(grid.porosity if porosity is None else porosity, 0.02, 1.0).reshape(
        grid.height, grid.width
    )
    count = grid.count
    inlet, outlet = _edges_for_direction(weather.wind_dir_deg)
    rows: list[int] = []
    cols: list[int] = []
    data: list[float] = []
    rhs = np.zeros(count, dtype=np.float64)

    def is_edge(x: int, y: int, edge: str) -> bool:
        return (
            (edge == "west" and x == 0)
            or (edge == "east" and x == grid.width - 1)
            or (edge == "north" and y == 0)
            or (edge == "south" and y == grid.height - 1)
        )

    for y in range(grid.height):
        for x in range(grid.width):
            index = y * grid.width + x
            if is_edge(x, y, inlet) or is_edge(x, y, outlet):
                rows.append(index)
                cols.append(index)
                data.append(1.0)
                rhs[index] = 1.0 if is_edge(x, y, inlet) else 0.0
                continue
            diagonal = 1e-9
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if not (0 <= nx < grid.width and 0 <= ny < grid.height):
                    continue
                conductance = 2 * phi[y, x] * phi[ny, nx] / max(1e-9, phi[y, x] + phi[ny, nx])
                rows.append(index)
                cols.append(ny * grid.width + nx)
                data.append(-conductance)
                diagonal += conductance
            rows.append(index)
            cols.append(index)
            data.append(diagonal)
    matrix = csr_matrix((data, (rows, cols)), shape=(count, count))
    pressure = splu(matrix.tocsc()).solve(rhs).reshape(grid.height, grid.width)
    dp_dy, dp_dx = np.gradient(pressure, grid.cell_size_m)
    u = -phi * dp_dx
    v = -phi * dp_dy
    speed = np.hypot(u, v) / np.maximum(phi, 0.02)
    open_mask = phi > 0.8
    unit_mean = float(np.mean(speed[open_mask])) if np.any(open_mask) else float(np.mean(speed))
    scale = weather.wind_ms / max(unit_mean, 1e-9)
    pressure *= scale
    u *= scale
    v *= scale
    speed *= scale
    restriction = np.clip(1.0 - speed / max(weather.wind_ms, 0.3), 0.0, 1.0)
    return WindField(pressure.ravel(), u.ravel(), v.ravel(), speed.ravel(), restriction.ravel())


def aerodynamic_resistance(grid: Grid, speed: NDArray[np.float64]) -> NDArray[np.float64]:
    land = grid.land_class
    z0m = np.select(
        [land == 4, np.isin(land, [1, 2, 6]), land == 3, land == 5],
        [0.0002, 0.005, 0.5, 0.8],
        default=0.03,
    )
    displacement = np.select(
        [land == 3, land == 5],
        [0.7 * grid.building_height_m, 5.0],
        default=0.0,
    )
    z_rel = np.maximum(2.0, 10.0 * z0m)
    z_ref = displacement + z_rel
    if np.any(z_ref - displacement <= 0) or np.any(z_rel / z0m < 10.0 - 1e-9):
        raise ValueError("aerodynamic reference height violates the roughness-layer contract")
    u_ref = np.maximum(np.asarray(speed), 0.30)
    resistance = np.log(z_rel / z0m) * np.log(z_rel / (0.1 * z0m)) / (0.41**2 * u_ref)
    if not np.all(np.isfinite(resistance) & (resistance > 0)):
        raise ValueError("aerodynamic resistance must be finite and positive")
    return resistance
