from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from simulation.grid import Grid


@dataclass(frozen=True)
class Tool:
    id: str
    cost_paise: int
    water_lpd: int
    land_m2: int
    legal_classes: tuple[int, ...]
    porosity_factor: float = 1.0
    albedo_target: float | None = None
    albedo_delta: float = 0.0
    emissivity_target: float | None = None
    f_veg_delta: float = 0.0
    land_target: int | None = None
    min_cells: int = 1


TOOLS: dict[str, Tool] = {
    "tree": Tool(
        "tree",
        4_000_000,
        200,
        20,
        (0, 2, 6, 7),
        0.70,
        albedo_delta=-0.02,
        f_veg_delta=0.55,
        land_target=5,
    ),
    "water": Tool(
        "water",
        50_000_000,
        1800,
        100,
        (0, 7),
        albedo_target=0.06,
        emissivity_target=0.96,
        land_target=4,
        min_cells=4,
    ),
    "roof": Tool("roof", 20_000_000, 0, 0, (3,), albedo_target=0.65, emissivity_target=0.90),
    "pavement": Tool(
        "pavement",
        10_000_000,
        0,
        0,
        (1, 2, 6),
        albedo_target=0.40,
        emissivity_target=0.93,
        min_cells=4,
    ),
    "green": Tool("green", 15_000_000, 600, 10, (0, 2, 3), 0.90, f_veg_delta=0.35, min_cells=2),
}


@dataclass(frozen=True)
class Intervention:
    tool: str
    cells: tuple[int, ...]
    magnitude: float = 1.0
    building_id: int | None = None


def legal_mask(grid: Grid, tool_id: str) -> np.ndarray:
    if tool_id not in TOOLS:
        raise KeyError(f"unknown tool {tool_id}")
    return np.isin(grid.land_class, TOOLS[tool_id].legal_classes)


def validate_intervention(grid: Grid, item: Intervention) -> None:
    if item.tool not in TOOLS:
        raise ValueError(f"unknown tool {item.tool}")
    if not item.cells or len(item.cells) > grid.count:
        raise ValueError("intervention cells are invalid")
    if len(item.cells) < TOOLS[item.tool].min_cells:
        raise ValueError(f"{item.tool} requires at least {TOOLS[item.tool].min_cells} cells")
    if len(set(item.cells)) != len(item.cells):
        raise ValueError("intervention cells must be unique")
    cells = np.asarray(item.cells, dtype=int)
    if np.any((cells < 0) | (cells >= grid.count)) or not np.all(
        legal_mask(grid, item.tool)[cells]
    ):
        raise ValueError(f"{item.tool} is illegal at one or more cells")
    if item.tool == "roof":
        building_id = int(grid.building_id[cells[0]])
        expected = set(np.flatnonzero(grid.building_id == building_id).tolist())
        if set(item.cells) != expected:
            raise ValueError("roof intervention must include every cell of one building")
    elif len(item.cells) > 1:
        remaining = set(item.cells)
        visited = {remaining.pop()}
        while remaining:
            neighbours = {
                target
                for cell in visited
                for target in (
                    cell - 1,
                    cell + 1,
                    cell - grid.width,
                    cell + grid.width,
                )
                if target in remaining
                and (
                    target // grid.width == cell // grid.width
                    or target % grid.width == cell % grid.width
                )
            }
            if not neighbours:
                raise ValueError(f"{item.tool} footprint must be contiguous")
            visited |= neighbours
            remaining -= neighbours


def validate_portfolio(grid: Grid, portfolio: tuple[Intervention, ...]) -> None:
    occupied: dict[int, str] = {}
    tree_cells: list[int] = []
    roof_buildings: set[int] = set()
    for item in portfolio:
        validate_intervention(grid, item)
        for cell in item.cells:
            if cell in occupied:
                raise ValueError(f"cell {cell} already contains {occupied[cell]}")
            occupied[cell] = item.tool
        if item.tool == "tree":
            tree_cells.extend(item.cells)
        if item.tool == "roof":
            building_id = int(grid.building_id[item.cells[0]])
            if building_id in roof_buildings:
                raise ValueError("roof intervention is already applied to this building")
            roof_buildings.add(building_id)
    minimum_cells = 3.0 / grid.cell_size_m
    for index, first in enumerate(tree_cells):
        fx, fy = first % grid.width, first // grid.width
        for second in tree_cells[index + 1 :]:
            sx, sy = second % grid.width, second // grid.width
            if np.hypot(fx - sx, fy - sy) < minimum_cells:
                raise ValueError("trees must be spaced at least 3 m apart")


def apply_properties(
    grid: Grid, portfolio: tuple[Intervention, ...], *, validate: bool = True
) -> Grid:
    albedo = grid.albedo.copy()
    emissivity = grid.emissivity.copy()
    porosity = grid.porosity.copy()
    f_veg = grid.f_veg.copy()
    land = grid.land_class.copy()
    if validate:
        validate_portfolio(grid, portfolio)
    for item in portfolio:
        cells = np.asarray(item.cells)
        tool = TOOLS[item.tool]
        if tool.albedo_target is not None:
            albedo[cells] = tool.albedo_target
        albedo[cells] = np.clip(albedo[cells] + tool.albedo_delta, 0.0, 1.0)
        if tool.emissivity_target is not None:
            emissivity[cells] = tool.emissivity_target
        porosity[cells] = np.clip(porosity[cells] * tool.porosity_factor, 0.02, 1.0)
        f_veg[cells] = np.clip(f_veg[cells] + tool.f_veg_delta, 0, 1)
        if tool.land_target is not None:
            land[cells] = tool.land_target
    return grid.with_updates(
        albedo=albedo, emissivity=emissivity, porosity=porosity, f_veg=f_veg, land_class=land
    )


def resource_totals(portfolio: tuple[Intervention, ...]) -> dict[str, int]:
    totals = {"cost_paise": 0, "water_lpd": 0, "land_m2": 0}
    for item in portfolio:
        tool = TOOLS[item.tool]
        units = max(1, len(item.cells) // tool.min_cells)
        totals["cost_paise"] += tool.cost_paise * units
        totals["water_lpd"] += tool.water_lpd * units
        totals["land_m2"] += tool.land_m2 * units
    return totals
