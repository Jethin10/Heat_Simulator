from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter

from simulation.interventions import TOOLS, Intervention
from simulation.kernels import KernelBundle, scatter


def apply_fast_portfolio(
    bundle: KernelBundle,
    portfolio: tuple[Intervention, ...],
    baseline_field: np.ndarray,
    baseline_exposure: float,
    cell_size_m: float,
) -> tuple[np.ndarray, float]:
    """Apply the fixed §6.4 order from the complete portfolio."""
    ordered = tuple(sorted(portfolio, key=lambda item: (item.tool, item.cells)))
    humidity = np.zeros(bundle.width * bundle.height, dtype=np.float64)
    for item in ordered:
        if item.tool == "water":
            humidity[list(item.cells)] += item.magnitude
    humidity = gaussian_filter(
        humidity.reshape(bundle.height, bundle.width), sigma=max(0.5, 25.0 / cell_size_m)
    ).ravel()
    shade_occupancy = np.zeros_like(humidity)
    adjusted: list[Intervention] = []
    for item in ordered:
        magnitude = item.magnitude
        if item.tool in {"tree", "green"}:
            magnitude *= max(0.5, 1.0 - 0.4 * float(np.mean(humidity[list(item.cells)])))
        if item.tool == "tree":
            marginal = float(np.mean(1.0 - shade_occupancy[list(item.cells)]))
            magnitude *= marginal
            shade_occupancy[list(item.cells)] = 1.0 - (1.0 - shade_occupancy[list(item.cells)]) * (
                1.0 - 0.78
            )
        adjusted.append(Intervention(item.tool, item.cells, magnitude, item.building_id))
    field = scatter(bundle, tuple(adjusted), baseline_field)
    exposure = baseline_exposure
    tool_index = {tool: index for index, tool in enumerate(bundle.tools)}
    for item in adjusted:
        definition = TOOLS[item.tool]
        for cell in item.cells:
            exposure += bundle.exposure[tool_index[item.tool], cell] * item.magnitude
            exposure += bundle.vent[cell] * (definition.porosity_factor - 1.0) * item.magnitude
    return field, float(exposure)
