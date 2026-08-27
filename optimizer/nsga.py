from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np

from optimizer.constraints import repair
from optimizer.encoding import crossover, greedy_portfolio, mutate, sample_portfolio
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


def _hypervolume(objectives: np.ndarray, baseline_exposure: float, constraints: dict) -> float:
    low = np.asarray([objectives[:, 0].min(), 0.0, 0.0, 0.0])
    high = np.asarray(
        [
            baseline_exposure,
            constraints.get("budget_paise", constraints.get("cost_paise", 1)),
            constraints["water_lpd"],
            constraints["land_m2"],
        ],
        dtype=np.float64,
    )
    normalized = np.clip((objectives - low) / np.maximum(high - low, 1e-12), 0.0, 1.1)
    try:
        from pymoo.indicators.hv import HV

        return float(HV(ref_point=np.full(4, 1.1))(normalized))
    except ImportError:  # pragma: no cover - pymoo is a runtime dependency
        return float(np.mean(np.prod(np.maximum(0.0, 1.1 - normalized), axis=1)))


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
    legal_tools = [
        tool for index, tool in enumerate(bundle.tools) if np.any(np.isfinite(bundle.source[index]))
    ]
    if not legal_tools:
        raise ValueError("ERR_NO_LEGAL_PLACEMENT")
    minimum_cost = min(TOOLS[tool].cost_paise for tool in legal_tools)
    if constraints.get("budget_paise", constraints.get("cost_paise", 0)) < minimum_cost:
        raise ValueError("ERR_INFEASIBLE_BUDGET")
    rng = np.random.default_rng(seed)
    baseline = simulator.baseline
    benefits = {
        (tool, cell): max(0.0, -bundle.exposure[index, cell])
        for index, tool in enumerate(bundle.tools)
        for cell in np.flatnonzero(np.isfinite(bundle.exposure[index]))
    }

    def evaluate(portfolio: tuple[Intervention, ...]) -> Candidate:
        repaired = repair(fixed + portfolio, constraints, benefits, protected_count=len(fixed))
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

    greedy_candidate = evaluate(greedy_portfolio(bundle, simulator.grid, constraints))
    population = [greedy_candidate]
    population.extend(
        evaluate(sample_portfolio(bundle, simulator.grid, rng))
        for _ in range(population_size - 1)
    )
    for generation in range(1, generations + 1):
        objective_array = np.asarray([candidate.objectives for candidate in population])
        front = [population[index] for index in nondominated(objective_array)]
        children = []
        for _ in range(population_size):
            first = front[int(rng.integers(len(front)))].portfolio[len(fixed) :]
            second = front[int(rng.integers(len(front)))].portfolio[len(fixed) :]
            child = crossover(first, second, simulator.grid, rng)
            children.append(evaluate(mutate(child, bundle, simulator.grid, rng)))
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
                    "hypervolume": _hypervolume(
                        combined_objectives[front_indices], baseline.total_exposure, constraints
                    ),
                    "front_size": len(front_indices),
                    "best_portfolio": [
                        [item.cells[0], item.tool, item.magnitude] for item in best.portfolio
                    ],
                }
            )
    # Preview kernels make thousands of candidate evaluations inexpensive, but
    # user-visible plans must be certified by the accurate solver. Re-rank the
    # final unique population with full physics so API metrics cannot drift from
    # a subsequent /simulate call.
    preview_objectives = np.asarray([candidate.objectives for candidate in population])
    # Forty full solves keep the 120x80 production configuration within the
    # live-response budget while retaining the complete preview Pareto spread.
    shortlist = [
        population[index]
        for index in nsga_select(preview_objectives, min(40, len(population)))
    ]
    shortlist.append(greedy_candidate)
    accurate: list[Candidate] = []
    seen: set[tuple[Intervention, ...]] = set()
    for candidate in shortlist:
        if candidate.portfolio in seen:
            continue
        seen.add(candidate.portfolio)
        result = simulator.run(candidate.portfolio)
        accurate.append(
            Candidate(candidate.portfolio, (result.total_exposure, *candidate.objectives[1:]))
        )
    population = accurate
    objective_array = np.asarray([candidate.objectives for candidate in population])
    pareto = tuple(population[index] for index in nondominated(objective_array))
    indices = named_indices(
        np.asarray([candidate.objectives for candidate in pareto]), baseline.total_exposure
    )
    objective_names = ("exposure", "cost_paise", "water_lpd", "land_m2")
    maxima = (
        baseline.total_exposure,
        constraints.get("budget_paise", constraints.get("cost_paise", 0)),
        constraints["water_lpd"],
        constraints["land_m2"],
    )
    scaling = {
        name: (float(objective_array[:, index].min()) if index == 0 else 0.0, float(maxima[index]))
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
