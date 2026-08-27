from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np

from optimizer.constraints import repair
from optimizer.encoding import mutate, sample_portfolio
from optimizer.pareto import named_indices, nondominated, nsga_select
from simulation.corrections import apply_fast_portfolio
from simulation.interventions import TOOLS, Intervention, resource_totals
from simulation.kernels import KernelBundle


@dataclass(frozen=True)
class Candidate:
    portfolio: tuple[Intervention, ...]
    objectives: tuple[float, float, float, float]


@dataclass(frozen=True)
class OptimizationResult:
    plans: dict[str, Candidate]
    pareto: tuple[Candidate, ...]
    generations: int
    seed: int
    objective_scaling: dict[str, tuple[float, float]]


def optimize(
    bundle: KernelBundle,
    simulator,
    constraints: dict[str, int],
    population_size: int = 120,
    generations: int = 80,
    seed: int = 42,
    progress: Callable[[dict], None] | None = None,
    fixed: tuple[Intervention, ...] = (),
) -> OptimizationResult:
    if constraints.get("budget_paise", constraints.get("cost_paise", 0)) < min(
        tool.cost_paise for tool in TOOLS.values()
    ):
        raise ValueError("ERR_INFEASIBLE_BUDGET")
    rng = np.random.default_rng(seed)
    baseline = simulator.baseline
    benefits = {
        (tool, cell): max(0.0, -bundle.exposure[index, cell])
        for index, tool in enumerate(bundle.tools)
        for cell in np.flatnonzero(np.isfinite(bundle.exposure[index]))
    }

    def evaluate(portfolio: tuple[Intervention, ...]) -> Candidate:
        repaired = repair(fixed + portfolio, constraints, benefits)
        _, exposure = apply_fast_portfolio(
            bundle, repaired, baseline.t_air_k, baseline.total_exposure, simulator.grid.cell_size_m
        )
        resources = resource_totals(repaired)
        return Candidate(
            repaired,
            (
                exposure,
                float(resources["cost_paise"]),
                float(resources["water_lpd"]),
                float(resources["land_m2"]),
            ),
        )

    population = [
        evaluate(sample_portfolio(bundle, simulator.grid, rng)) for _ in range(population_size)
    ]
    for generation in range(1, generations + 1):
        objective_array = np.asarray([candidate.objectives for candidate in population])
        front = [population[index] for index in nondominated(objective_array)]
        children = [
            evaluate(
                mutate(front[int(rng.integers(len(front)))].portfolio, bundle, simulator.grid, rng)
            )
            for _ in range(population_size)
        ]
        combined = population + children
        combined_objectives = np.asarray([candidate.objectives for candidate in combined])
        front_indices = list(nondominated(combined_objectives))
        population = [
            combined[index] for index in nsga_select(combined_objectives, population_size)
        ]
        if progress:
            best = min(population, key=lambda candidate: candidate.objectives[0])
            progress(
                {
                    "gen": generation,
                    "best_exposure_pct": (best.objectives[0] / baseline.total_exposure - 1) * 100,
                    "front_size": len(front_indices),
                    "best_portfolio": [
                        [item.cells[0], item.tool, item.magnitude] for item in best.portfolio
                    ],
                }
            )
    objective_array = np.asarray([candidate.objectives for candidate in population])
    pareto = tuple(population[index] for index in nondominated(objective_array))
    indices = named_indices(
        np.asarray([candidate.objectives for candidate in pareto]), baseline.total_exposure
    )
    objective_names = ("exposure", "cost_paise", "water_lpd", "land_m2")
    scaling = {
        name: (float(objective_array[:, index].min()), float(objective_array[:, index].max()))
        for index, name in enumerate(objective_names)
    }
    return OptimizationResult(
        {name: pareto[index] for name, index in indices.items()},
        pareto,
        generations,
        seed,
        scaling,
    )


def optimize_events(*args, **kwargs) -> Iterator[dict]:
    events: list[dict] = []
    kwargs["progress"] = events.append
    result = optimize(*args, **kwargs)
    yield from events
    yield {"complete": result}
