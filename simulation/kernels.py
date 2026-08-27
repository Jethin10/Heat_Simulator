from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from simulation.air import assemble_air_operator, vertical_coupling
from simulation.comfort import mean_radiant_temperature, stress_excess, utci_field
from simulation.geometry import shadow_fraction
from simulation.interventions import TOOLS, Intervention, apply_properties, legal_mask
from simulation.radiation import shortwave_incident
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
    mrt_delta = np.full_like(source, np.nan)
    f_sun = shadow_fraction(
        grid.building_height_m.reshape(grid.height, grid.width),
        grid.canopy_frac.reshape(grid.height, grid.width),
        weather.solar_zenith_deg,
        weather.solar_azimuth_deg,
        grid.cell_size_m,
    ).ravel()
    representative_results = {}
    for tool_index, tool in enumerate(tools):
        legal_cells = np.flatnonzero(legal_mask(grid, tool))
        if not legal_cells.size:
            continue
        # Vectorize the local source-table solve. This avoids one full-grid
        # surface solve per legal cell on a 100x100 production block.
        modified = apply_properties(
            grid,
            (Intervention(tool, tuple(int(cell) for cell in legal_cells)),),
            validate=False,
        )
        modified_resistance = aerodynamic_resistance(modified, wind.speed)
        modified_surface, _ = solve_surface(
            modified,
            weather,
            calibration,
            modified_resistance,
            f_sun,
            fixed_surrounding_k=baseline.t_surface_k,
        )
        baseline_effective = weather.t_air_k + (
            baseline.t_surface_k - weather.t_air_k
        ) * vertical_coupling(grid)
        modified_effective = weather.t_air_k + (
            modified_surface - weather.t_air_k
        ) * vertical_coupling(modified)
        # Express a changed local exchange coefficient as an equivalent source
        # for the frozen baseline operator.  This materially improves water and
        # canopy parity without rebuilding a sparse operator per placement.
        strengths = (resistance / modified_resistance) * (modified_effective - baseline.t_air_k) - (
            baseline_effective - baseline.t_air_k
        )
        source[tool_index, legal_cells] = strengths[legal_cells]
        modified_mrt = mean_radiant_temperature(
            modified, weather, modified_surface, shortwave_incident(modified, weather, f_sun), f_sun
        )
        mrt_delta[tool_index, legal_cells] = modified_mrt[legal_cells] - baseline.mrt_k[legal_cells]

    # Calibrate each frozen-operator tool scale against one legal intervention
    # unit. This is five accurate solves per block, rather than one per cell,
    # and captures the first-order operator change from roughness and porosity.
    from optimizer.encoding import placement_for_anchor

    for tool_index, tool in enumerate(tools):
        representative = None
        for anchor in np.flatnonzero(np.isfinite(source[tool_index])):
            try:
                representative = placement_for_anchor(grid, tool, int(anchor))
                break
            except ValueError:
                continue
        if representative is None:
            continue
        accurate_result = simulator.run((representative,))
        representative_results[tool] = (representative, accurate_result)
        accurate_delta = accurate_result.t_air_k - baseline.t_air_k
        predicted_delta = np.zeros(grid.count, dtype=np.float64)
        shaped = predicted_delta.reshape(grid.height, grid.width)
        for cell in representative.cells:
            patch = patches[cell]
            shaped[
                patch.y0 : patch.y0 + patch.height,
                patch.x0 : patch.x0 + patch.width,
            ] += patch.values * source[tool_index, cell]
        denominator = float(np.dot(predicted_delta, predicted_delta))
        if denominator > 1e-12:
            factor = float(np.dot(predicted_delta, accurate_delta) / denominator)
            if not np.isfinite(factor) or abs(factor) > 100.0:
                raise ValueError(f"unstable {tool} air-kernel calibration factor: {factor}")
            source[tool_index] *= factor

    exposure = np.full_like(source, np.nan)
    step_k = 0.1
    d_utci_air = (
        utci_field(
            baseline.t_air_k + step_k,
            baseline.mrt_k,
            wind.speed,
            weather.rh_pct,
        )
        - baseline.utci_k
    ) / step_k
    d_utci_mrt = (
        utci_field(
            baseline.t_air_k,
            baseline.mrt_k + step_k,
            wind.speed,
            weather.rh_pct,
        )
        - baseline.utci_k
    ) / step_k
    baseline_stress = stress_excess(baseline.utci_k)
    population_hours = grid.population * grid.duration_h
    for tool_index, _tool in enumerate(tools):
        for cell in np.flatnonzero(np.isfinite(source[tool_index])):
            patch = patches[int(cell)]
            air_delta = patch.values * source[tool_index, cell]
            region = np.s_[patch.y0 : patch.y0 + patch.height, patch.x0 : patch.x0 + patch.width]
            predicted_utci = baseline.utci_k.reshape(grid.height, grid.width)[region] + (
                d_utci_air.reshape(grid.height, grid.width)[region] * air_delta
            )
            stress_delta = (
                np.maximum(0.0, predicted_utci - 299.15)
                - baseline_stress.reshape(grid.height, grid.width)[region]
            )
            delta = float(
                np.sum(population_hours.reshape(grid.height, grid.width)[region] * stress_delta)
            )
            local_y, local_x = cell // grid.width - patch.y0, cell % grid.width - patch.x0
            air_only = stress_delta[local_y, local_x]
            combined_utci = (
                baseline.utci_k[cell]
                + d_utci_air[cell] * air_delta[local_y, local_x]
                + d_utci_mrt[cell] * mrt_delta[tool_index, cell]
            )
            combined = max(0.0, combined_utci - 299.15) - baseline_stress[cell]
            delta += population_hours[cell] * (combined - air_only)
            exposure[tool_index, cell] = delta
    vent = -(grid.population * grid.duration_h * (0.2 + 0.8 * (1.0 - wind.restriction)))
    for tool_index, tool in enumerate(tools):
        if tool not in representative_results:
            continue
        representative, accurate_result = representative_results[tool]
        cells = np.asarray(representative.cells, dtype=int)
        vent_delta = float(np.sum(vent[cells]) * (TOOLS[tool].porosity_factor - 1.0))
        predicted_direct = float(np.sum(exposure[tool_index, cells]))
        accurate_delta = accurate_result.total_exposure - baseline.total_exposure
        if abs(predicted_direct) > 1e-9:
            factor = (accurate_delta - vent_delta) / predicted_direct
            # The factor is deliberately allowed to change sign. Cool pavement
            # can lower surface temperature while increasing pedestrian MRT;
            # forcing a positive scale silently erases that required paradox.
            if not np.isfinite(factor) or abs(factor) > 100.0:
                raise ValueError(f"unstable {tool} exposure calibration factor: {factor}")
            exposure[tool_index] *= factor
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
