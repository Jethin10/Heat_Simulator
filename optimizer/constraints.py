from __future__ import annotations

from simulation.interventions import TOOLS, Intervention, resource_totals


def repair(
    portfolio: tuple[Intervention, ...],
    constraints: dict[str, int],
    benefits: dict[tuple[str, int], float],
    protected_count: int = 0,
) -> tuple[Intervention, ...]:
    limits = {
        "cost_paise": constraints.get("budget_paise", constraints.get("cost_paise", 0)),
        "water_lpd": constraints["water_lpd"],
        "land_m2": constraints["land_m2"],
    }
    items = []
    occupied: set[int] = set()
    for item in portfolio:
        if occupied.intersection(item.cells):
            continue
        items.append(item)
        occupied.update(item.cells)
    while len(items) > protected_count:
        totals = resource_totals(tuple(items))
        if all(totals[key] <= limits[key] for key in ("cost_paise", "water_lpd", "land_m2")):
            break
        worst = min(
            range(protected_count, len(items)),
            key=lambda index: (
                benefits.get((items[index].tool, items[index].cells[0]), 0.0)
                / max(1, TOOLS[items[index].tool].cost_paise)
            ),
        )
        items.pop(worst)
    totals = resource_totals(tuple(items))
    if any(totals[key] > limits[key] for key in ("cost_paise", "water_lpd", "land_m2")):
        raise ValueError("fixed interventions exceed optimizer constraints")
    return tuple(items)
