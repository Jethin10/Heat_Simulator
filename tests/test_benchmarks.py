from __future__ import annotations

import pytest

from benchmarks.policies import greedy_policy, random_policy
from optimizer.constraints import repair
from simulation.grid import synthetic_grid
from simulation.interventions import resource_totals, validate_portfolio
from simulation.kernels import build_kernels
from simulation.simulator import Simulator


@pytest.fixture(scope="module")
def benchmark_fixture():
    simulator = Simulator(synthetic_grid(16, 5.0))
    return simulator, build_kernels(simulator)


@pytest.mark.parametrize("policy", [random_policy, greedy_policy])
@pytest.mark.parametrize("seed", range(5))
def test_constructive_benchmark_policies_never_overlap(
    benchmark_fixture, policy, seed: int
) -> None:
    simulator, bundle = benchmark_fixture
    constraints = {"budget_paise": 120_000_000, "water_lpd": 4_000, "land_m2": 600}
    portfolio = policy(bundle, simulator, constraints, seed)

    validate_portfolio(simulator.grid, portfolio)
    totals = resource_totals(portfolio)
    assert totals["cost_paise"] <= constraints["budget_paise"]
    assert totals["water_lpd"] <= constraints["water_lpd"]
    assert totals["land_m2"] <= constraints["land_m2"]


def test_repair_removes_cross_tool_cell_overlap() -> None:
    """Keep the benchmark's overlap rule aligned with optimizer repair."""
    simulator = Simulator(synthetic_grid(8, 5.0))
    from simulation.interventions import Intervention

    portfolio = (
        Intervention("tree", (0,)),
        Intervention("green", (0, 1)),
    )
    repaired = repair(
        portfolio,
        {"budget_paise": 100_000_000, "water_lpd": 10_000, "land_m2": 1_000},
        {},
    )
    validate_portfolio(simulator.grid, repaired)
    assert repaired == portfolio[:1]
