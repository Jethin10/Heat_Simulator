from __future__ import annotations

from time import perf_counter

import numpy as np
import pytest

from optimizer.encoding import placement_for_anchor
from optimizer.nsga import optimize
from optimizer.uncertainty import sensitivity_interval
from simulation.corrections import apply_fast_portfolio
from simulation.grid import synthetic_grid
from simulation.interventions import legal_mask
from simulation.kernels import build_kernels
from simulation.simulator import Simulator


def _fixture(size: int = 20):
    simulator = Simulator(synthetic_grid(size, 500.0 / size))
    return simulator, build_kernels(simulator)


def test_optimizer_is_seeded_and_reproducible() -> None:
    simulator, bundle = _fixture()
    constraints = {"budget_paise": 80_000_000, "water_lpd": 3_000, "land_m2": 500}
    first = optimize(bundle, simulator, constraints, 20, 2, 17)
    second = optimize(bundle, simulator, constraints, 20, 2, 17)
    assert first == second
    assert set(first.plans) == {"maximum_cooling", "balanced", "low_resource"}


def test_uncertainty_uses_all_five_wind_sets_and_is_reproducible() -> None:
    simulator, bundle = _fixture()
    cell = int(np.flatnonzero(legal_mask(simulator.grid, "tree"))[0])
    from simulation.interventions import Intervention

    portfolio = (Intervention("tree", (cell,)),)
    wind_sets = (bundle,) * 5
    first = sensitivity_interval(bundle, simulator, portfolio, seed=9, wind_bundles=wind_sets)
    second = sensitivity_interval(bundle, simulator, portfolio, seed=9, wind_bundles=wind_sets)
    assert first == second
    assert first["draws"] == 200
    assert first["wind_sets_sampled"] == 5


def test_kernel_tool_calibration_preserves_required_exposure_signs() -> None:
    simulator, bundle = _fixture()
    baseline = simulator.baseline
    for tool_index, tool in enumerate(bundle.tools):
        representative = None
        for anchor in np.flatnonzero(np.isfinite(bundle.exposure[tool_index])):
            try:
                representative = placement_for_anchor(simulator.grid, tool, int(anchor))
                break
            except ValueError:
                continue
        assert representative is not None
        portfolio = (representative,)
        accurate_delta = simulator.run(portfolio).total_exposure - baseline.total_exposure
        _, preview_exposure = apply_fast_portfolio(
            bundle,
            portfolio,
            baseline.t_air_k,
            baseline.total_exposure,
            simulator.grid.cell_size_m,
        )
        preview_delta = preview_exposure - baseline.total_exposure
        assert preview_delta == pytest.approx(accurate_delta, rel=1e-5, abs=1e-5)


@pytest.mark.slow
def test_100x100_baseline_and_kernel_build_meet_plan_budgets() -> None:
    simulator = Simulator(synthetic_grid(100, 5.0))
    started = perf_counter()
    _baseline = simulator.baseline
    baseline_seconds = perf_counter() - started
    started = perf_counter()
    bundle = build_kernels(simulator)
    kernel_seconds = perf_counter() - started
    assert baseline_seconds < 15.0
    assert kernel_seconds < 90.0
    captured = np.asarray([patch.captured for patch in bundle.patches.values()])
    assert captured.min() >= 0.95
    assert captured.mean() >= 0.97
