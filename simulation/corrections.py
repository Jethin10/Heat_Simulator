from __future__ import annotations

import math

import numpy as np

from simulation.interventions import TOOLS, Intervention
from simulation.kernels import KernelBundle, scatter


def correction_scales(
    portfolio: tuple[Intervention, ...], width: int, height: int, cell_size_m: float
) -> np.ndarray:
    """Return §6 humidity then shade marginal scales in stable portfolio order."""
    humidity = np.zeros(width * height, dtype=np.float64)
    coordinates = np.arange(width * height)
    xs, ys = coordinates % width, coordinates // width
    for item in portfolio:
        if item.tool != "water":
            continue
        for cell in item.cells:
            cx, cy = cell % width, cell // width
            distance_m = np.hypot(xs - cx, ys - cy) * cell_size_m
            humidity += np.exp(-distance_m / 25.0) * item.magnitude

    shade = np.zeros(width * height, dtype=np.float64)
    scales = np.ones(len(portfolio), dtype=np.float64)
    crown_sigma_cells = max(0.5, 5.0 / cell_size_m)
    crown_radius = max(1, int(math.ceil(3.0 * crown_sigma_cells)))
    for index, item in enumerate(portfolio):
        scale = 1.0
        if item.tool in {"tree", "green"}:
            scale *= max(0.5, 1.0 - 0.4 * float(np.mean(humidity[list(item.cells)])))
        if item.tool == "tree":
            lone_total = 0.0
            marginal_total = 0.0
            contributions: list[tuple[int, float]] = []
            for cell in item.cells:
                cx, cy = cell % width, cell // width
                for y in range(max(0, cy - crown_radius), min(height, cy + crown_radius + 1)):
                    for x in range(max(0, cx - crown_radius), min(width, cx + crown_radius + 1)):
                        target = y * width + x
                        distance_sq = (x - cx) ** 2 + (y - cy) ** 2
                        fraction = 0.78 * math.exp(
                            -0.5 * distance_sq / (crown_sigma_cells**2)
                        )
                        contributions.append((target, fraction))
                        lone_total += fraction
                        marginal_total += (1.0 - shade[target]) * fraction
            scale *= marginal_total / max(lone_total, 1e-12)
            for target, fraction in contributions:
                shade[target] = 1.0 - (1.0 - shade[target]) * (1.0 - fraction)
        scales[index] = scale
    return scales


def apply_fast_portfolio(
    bundle: KernelBundle,
    portfolio: tuple[Intervention, ...],
    baseline_field: np.ndarray,
    baseline_exposure: float,
    cell_size_m: float,
) -> tuple[np.ndarray, float]:
    """Apply the fixed §6.4 order from the complete portfolio."""
    ordered = tuple(sorted(portfolio, key=lambda item: (item.tool, item.cells)))
    scales = correction_scales(ordered, bundle.width, bundle.height, cell_size_m)
    adjusted = tuple(
        Intervention(item.tool, item.cells, item.magnitude * scales[index], item.building_id)
        for index, item in enumerate(ordered)
    )
    field = scatter(bundle, tuple(adjusted), baseline_field)
    exposure = baseline_exposure
    tool_index = {tool: index for index, tool in enumerate(bundle.tools)}
    for item in adjusted:
        definition = TOOLS[item.tool]
        for cell in item.cells:
            exposure += bundle.exposure[tool_index[item.tool], cell] * item.magnitude
            exposure += bundle.vent[cell] * (definition.porosity_factor - 1.0) * item.magnitude
    return field, float(exposure)
