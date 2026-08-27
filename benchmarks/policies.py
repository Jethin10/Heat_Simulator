from __future__ import annotations

from collections.abc import Callable

import numpy as np

from optimizer.encoding import placement_for_anchor
from optimizer.nsga import optimize
from simulation.interventions import TOOLS, Intervention, legal_mask, resource_totals


def _fits(portfolio: tuple[Intervention, ...], constraints: dict[str, int]) -> bool:
    totals = resource_totals(portfolio)
    return (
        totals["cost_paise"] <= constraints["budget_paise"]
        and totals["water_lpd"] <= constraints["water_lpd"]
        and totals["land_m2"] <= constraints["land_m2"]
    )


def random_policy(
    bundle, simulator, constraints: dict[str, int], seed: int
) -> tuple[Intervention, ...]:
    rng = np.random.default_rng(seed)
    candidates = [
        (tool, int(cell))
        for tool in bundle.tools
        for cell in np.flatnonzero(legal_mask(simulator.grid, tool))
    ]
    rng.shuffle(candidates)
    portfolio: tuple[Intervention, ...] = ()
    occupied: set[tuple[str, int]] = set()
    for tool, cell in candidates:
        try:
            item = placement_for_anchor(simulator.grid, tool, cell)
        except ValueError:
            continue
        signature = {(tool, target) for target in item.cells}
        if signature & occupied or not _fits(portfolio + (item,), constraints):
            continue
        portfolio += (item,)
        occupied |= signature
    return portfolio


def hotspot_policy(
    bundle, simulator, constraints: dict[str, int], _seed: int
) -> tuple[Intervention, ...]:
    cheapest = min(bundle.tools, key=lambda tool: TOOLS[tool].cost_paise)
    order = np.argsort(-simulator.baseline.t_surface_k)
    portfolio: tuple[Intervention, ...] = ()
    occupied: set[int] = set()
    mask = legal_mask(simulator.grid, cheapest)
    for cell in order:
        if not mask[cell]:
            continue
        try:
            item = placement_for_anchor(simulator.grid, cheapest, int(cell))
        except ValueError:
            continue
        if occupied.intersection(item.cells) or not _fits(portfolio + (item,), constraints):
            continue
        portfolio += (item,)
        occupied.update(item.cells)
    return portfolio


def greedy_policy(
    bundle, simulator, constraints: dict[str, int], _seed: int
) -> tuple[Intervention, ...]:
    candidates = []
    for tool_index, tool in enumerate(bundle.tools):
        for cell in np.flatnonzero(np.isfinite(bundle.exposure[tool_index])):
            benefit = -float(bundle.exposure[tool_index, cell])
            candidates.append((benefit / max(TOOLS[tool].cost_paise, 1), tool, int(cell)))
    candidates.sort(reverse=True)
    portfolio: tuple[Intervention, ...] = ()
    occupied: set[tuple[str, int]] = set()
    for _score, tool, cell in candidates:
        try:
            item = placement_for_anchor(simulator.grid, tool, cell)
        except ValueError:
            continue
        signature = {(tool, target) for target in item.cells}
        if signature & occupied or not _fits(portfolio + (item,), constraints):
            continue
        portfolio += (item,)
        occupied |= signature
    return portfolio


def heatrx_policy(
    bundle, simulator, constraints: dict[str, int], seed: int
) -> tuple[Intervention, ...]:
    result = optimize(bundle, simulator, constraints, population_size=60, generations=40, seed=seed)
    return result.plans["balanced"].portfolio


POLICIES: dict[str, Callable] = {
    "baseline": lambda *_args, **_kwargs: (),
    "random": random_policy,
    "hotspot": hotspot_policy,
    "greedy": greedy_policy,
    "heatrx": heatrx_policy,
}
