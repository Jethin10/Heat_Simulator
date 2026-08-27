from __future__ import annotations

from collections import deque

import numpy as np

from simulation.interventions import TOOLS, Intervention, legal_mask, resource_totals
from simulation.kernels import KernelBundle


def placement_for_anchor(grid, tool: str, anchor: int) -> Intervention:
    """Construct one legal, connected intervention unit around an anchor cell."""
    mask = legal_mask(grid, tool)
    if not mask[anchor]:
        raise ValueError(f"illegal anchor {tool}@{anchor}")
    if tool == "roof":
        building_id = int(grid.building_id[anchor])
        cells = tuple(int(cell) for cell in np.flatnonzero(grid.building_id == building_id))
        return Intervention(tool, cells, building_id=building_id)

    needed = TOOLS[tool].min_cells
    selected: list[int] = []
    queue = deque([anchor])
    visited = {anchor}
    while queue and len(selected) < needed:
        cell = queue.popleft()
        if mask[cell]:
            selected.append(cell)
        x, y = cell % grid.width, cell // grid.width
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            neighbour = ny * grid.width + nx
            if (
                0 <= nx < grid.width
                and 0 <= ny < grid.height
                and neighbour not in visited
                and mask[neighbour]
            ):
                visited.add(neighbour)
                queue.append(neighbour)
    if len(selected) < needed:
        raise ValueError(f"no connected footprint available for {tool}@{anchor}")
    return Intervention(tool, tuple(selected))


def sample_portfolio(
    bundle: KernelBundle, grid, rng: np.random.Generator, minimum: int = 5, maximum: int = 60
) -> tuple[Intervention, ...]:
    count = int(rng.integers(minimum, maximum + 1))
    items: list[Intervention] = []
    tool_lookup = {tool: index for index, tool in enumerate(bundle.tools)}
    for _ in range(count):
        tool = str(rng.choice(bundle.tools))
        cells = np.flatnonzero(
            legal_mask(grid, tool) & np.isfinite(bundle.exposure[tool_lookup[tool]])
        )
        if cells.size == 0:
            continue
        benefits = np.maximum(0.0, -bundle.exposure[tool_lookup[tool], cells])
        probabilities = benefits + benefits.mean() * 0.1 + 1e-9
        probabilities /= probabilities.sum()
        anchor = int(rng.choice(cells, p=probabilities))
        try:
            items.append(placement_for_anchor(grid, tool, anchor))
        except ValueError:
            continue
    return tuple(items)


def greedy_portfolio(
    bundle: KernelBundle, grid, constraints: dict[str, int]
) -> tuple[Intervention, ...]:
    """Build the deterministic exposure-per-cost comparator used by search and benchmarks."""
    candidates: list[tuple[float, str, int]] = []
    for tool_index, tool in enumerate(bundle.tools):
        for cell in np.flatnonzero(np.isfinite(bundle.exposure[tool_index])):
            benefit = -float(bundle.exposure[tool_index, cell])
            candidates.append((benefit / max(TOOLS[tool].cost_paise, 1), tool, int(cell)))
    candidates.sort(reverse=True)
    portfolio: tuple[Intervention, ...] = ()
    occupied: set[int] = set()
    limits = {
        "cost_paise": constraints.get("budget_paise", constraints.get("cost_paise", 0)),
        "water_lpd": constraints["water_lpd"],
        "land_m2": constraints["land_m2"],
    }
    for _score, tool, cell in candidates:
        try:
            item = placement_for_anchor(grid, tool, cell)
        except ValueError:
            continue
        if occupied.intersection(item.cells):
            continue
        proposed = portfolio + (item,)
        totals = resource_totals(proposed)
        if any(totals[key] > limits[key] for key in limits):
            continue
        portfolio = proposed
        occupied.update(item.cells)
    return portfolio


def mutate(
    portfolio: tuple[Intervention, ...], bundle: KernelBundle, grid, rng: np.random.Generator
) -> tuple[Intervention, ...]:
    items = list(portfolio)
    tool_lookup = {name: index for index, name in enumerate(bundle.tools)}
    for index in range(len(items) - 1, -1, -1):
        if rng.random() >= 0.15:
            continue
        if rng.random() < 0.25 and len(items) > 1:
            items.pop(index)
            continue
        tool = items[index].tool if rng.random() < 0.7 else str(rng.choice(bundle.tools))
        legal = np.flatnonzero(
            legal_mask(grid, tool) & np.isfinite(bundle.exposure[tool_lookup[tool]])
        )
        if legal.size == 0:
            continue
        anchor = items[index].cells[0]
        anchor_x, anchor_y = anchor % grid.width, anchor // grid.width
        radius_cells = 25.0 / grid.cell_size_m
        nearby = legal[
            np.hypot(legal % grid.width - anchor_x, legal // grid.width - anchor_y) <= radius_cells
        ]
        choices = nearby if nearby.size else legal
        try:
            items[index] = placement_for_anchor(grid, tool, int(rng.choice(choices)))
        except ValueError:
            continue
    if rng.random() < 0.10:
        tool = str(rng.choice(bundle.tools))
        legal = np.flatnonzero(
            legal_mask(grid, tool) & np.isfinite(bundle.exposure[tool_lookup[tool]])
        )
        if legal.size == 0:
            return tuple(items[:120])
        try:
            items.append(placement_for_anchor(grid, tool, int(rng.choice(legal))))
        except ValueError:
            pass
    return tuple(items[:120])


def crossover(
    first: tuple[Intervention, ...],
    second: tuple[Intervention, ...],
    grid,
    rng: np.random.Generator,
) -> tuple[Intervention, ...]:
    """Spatial one-point crossover that preserves coherent placement clusters."""
    vertical = bool(rng.integers(2))
    extent = grid.width if vertical else grid.height
    split = int(rng.integers(1, max(2, extent)))

    def side(item: Intervention) -> int:
        anchor = item.cells[0]
        return anchor % grid.width if vertical else anchor // grid.width

    child = [item for item in first if side(item) < split]
    child.extend(item for item in second if side(item) >= split)
    return tuple(child[:120])
