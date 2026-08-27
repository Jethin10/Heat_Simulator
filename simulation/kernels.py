from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from simulation.air import assemble_air_operator
from simulation.geometry import shadow_fraction
from simulation.interventions import TOOLS, Intervention, apply_properties, legal_mask
from simulation.simulator import Simulator
from simulation.surface import solve_surface
from simulation.ventilation import aerodynamic_resistance


@dataclass(frozen=True)
class KernelPatch:
    cell: int
    x0: int
    y0: int
    width: int
    height: int
    values: NDArray[np.float64]
    captured: float


@dataclass(frozen=True)
class KernelBundle:
    width: int
    height: int
    patches: dict[int, KernelPatch]
    source: NDArray[np.float64]
    exposure: NDArray[np.float64]
    vent: NDArray[np.float64]
    tools: tuple[str, ...]


def truncate_response(
    values: NDArray[np.float64], cell: int, width: int, fraction: float = 0.97
) -> KernelPatch:
    field = np.abs(values.reshape(-1))
    total = float(field.sum())
    if total <= 1e-15:
        x, y = cell % width, cell // width
        return KernelPatch(cell, x, y, 1, 1, np.zeros((1, 1)), 1.0)
    order = np.argsort(field)[::-1]
    cumulative = np.cumsum(field[order])
    keep = order[: int(np.searchsorted(cumulative, total * fraction)) + 1]
    keep = np.append(keep, cell)
    xs = keep % width
    ys = keep // width
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    shaped = values.reshape(-1, width)
    patch = shaped[y0:y1, x0:x1].copy()
    captured = float(np.abs(patch).sum() / total)
    return KernelPatch(cell, x0, y0, x1 - x0, y1 - y0, patch, captured)


def build_kernels(simulator: Simulator, target_mass: float = 0.97) -> KernelBundle:
    grid = simulator.grid
    weather = simulator.weather
    calibration = simulator.calibration
    baseline = simulator.baseline
    wind = baseline.wind
    resistance = aerodynamic_resistance(grid, wind.speed)
    operator = assemble_air_operator(grid, calibration, wind, resistance)
    placeable = np.zeros(grid.count, dtype=bool)
    tools = tuple(TOOLS)
    for tool in tools:
        placeable |= legal_mask(grid, tool)
    patches: dict[int, KernelPatch] = {}
    for cell in np.flatnonzero(placeable):
        unit = np.zeros(grid.count)
        unit[cell] = 1.0
        response = operator.lu.solve(unit) / operator.tau_c[cell]
        patches[int(cell)] = truncate_response(response, int(cell), grid.width, target_mass)
    source = np.full((len(tools), grid.count), np.nan, dtype=np.float64)
    f_sun = shadow_fraction(
        grid.building_height_m.reshape(grid.height, grid.width),
        grid.canopy_frac.reshape(grid.height, grid.width),
        25.0,
        255.0,
        grid.cell_size_m,
    ).ravel()
    for tool_index, tool in enumerate(tools):
        for cell in np.flatnonzero(legal_mask(grid, tool)):
            # Kernels are cell-local derivatives. Multi-cell footprint legality is
            # enforced on real portfolios, not on this internal unit perturbation.
            modified = apply_properties(grid, (Intervention(tool, (int(cell),)),), validate=False)
            modified_surface, _ = solve_surface(modified, weather, calibration, resistance, f_sun)
            strength = modified_surface[cell] - baseline.t_surface_k[cell]
            if tool == "roof":
                mix_depth = (
                    10.0
                    + max(
                        float(np.mean(grid.building_height_m[grid.building_height_m > 0]))
                        if np.any(grid.building_height_m > 0)
                        else 8.0,
                        1.0,
                    )
                    / 2
                )
                strength *= np.exp(-grid.building_height_m[cell] / mix_depth)
            source[tool_index, cell] = strength
    exposure = np.full_like(source, np.nan)
    weights = grid.population * grid.duration_h * (baseline.utci_k > 299.15)
    for tool_index, _tool in enumerate(tools):
        for cell in np.flatnonzero(np.isfinite(source[tool_index])):
            patch = patches[int(cell)]
            air_delta = patch.values * source[tool_index, cell]
            local_weights = weights.reshape(grid.height, grid.width)[
                patch.y0 : patch.y0 + patch.height, patch.x0 : patch.x0 + patch.width
            ]
            exposure[tool_index, cell] = float(np.sum(local_weights * 0.82 * air_delta))
    vent = -(grid.population * grid.duration_h * (0.2 + 0.8 * (1.0 - wind.restriction)))
    captured = np.array([patch.captured for patch in patches.values()])
    if captured.size and (captured.min() < 0.95 or captured.mean() < 0.97 - 1e-9):
        raise ValueError("kernel truncation mass contract failed")
    return KernelBundle(grid.width, grid.height, patches, source, exposure, vent, tools)


def scatter(
    bundle: KernelBundle, portfolio: tuple[Intervention, ...], baseline_field: NDArray[np.float64]
) -> NDArray[np.float64]:
    field = baseline_field.copy()
    tool_index = {tool: index for index, tool in enumerate(bundle.tools)}
    for item in portfolio:
        for cell in item.cells:
            patch = bundle.patches.get(cell)
            strength = bundle.source[tool_index[item.tool], cell]
            if patch is None or not np.isfinite(strength):
                raise ValueError(f"illegal kernel placement {item.tool}@{cell}")
            target = field.reshape(bundle.height, bundle.width)[
                patch.y0 : patch.y0 + patch.height, patch.x0 : patch.x0 + patch.width
            ]
            target += patch.values * strength * item.magnitude
    return field
