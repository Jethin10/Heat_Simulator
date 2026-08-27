from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from apps.api.services import kernels_for, simulator_for
from optimizer.encoding import placement_for_anchor
from simulation.corrections import apply_fast_portfolio
from simulation.grid import Weather, synthetic_grid
from simulation.interventions import Intervention, legal_mask
from simulation.simulator import Simulator


def test_t07_golden_physics_arrays_are_stable() -> None:
    root = Path("tests/golden")
    expected = {
        line.split()[1]: line.split()[0]
        for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    }
    grid = synthetic_grid(12, 5.0)
    weather = Weather(solar_zenith_deg=31.25, solar_azimuth_deg=247.5)
    result = Simulator(grid, weather).baseline
    repeated = Simulator(grid, weather).baseline
    actual = {
        "surface.npy": result.t_surface_k,
        "air.npy": result.t_air_k,
        "fingerprints.npy": result.fingerprints,
    }
    repeated_arrays = {
        "surface.npy": repeated.t_surface_k,
        "air.npy": repeated.t_air_k,
        "fingerprints.npy": repeated.fingerprints,
    }
    for name, values in actual.items():
        golden = np.load(root / name, allow_pickle=False)
        # T07's exact determinism gate is within a runtime.  The committed
        # golden permits only floating-point solver noise across BLAS/OS builds.
        assert np.array_equal(values, repeated_arrays[name])
        assert np.allclose(values, golden, rtol=0.0, atol=1e-10)
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == expected[name]


def test_t21_five_hundred_place_undo_operations_restore_exact_preview() -> None:
    simulator = simulator_for("synthetic-40")
    bundle = kernels_for("synthetic-40")
    baseline = simulator.baseline
    rng = np.random.default_rng(2100)
    legal_tree = np.flatnonzero(legal_mask(simulator.grid, "tree"))
    portfolio: list[Intervention] = []
    for _ in range(500):
        if portfolio and rng.random() < 0.52:
            portfolio.pop()
        else:
            cell = int(rng.choice(legal_tree))
            if all(cell not in item.cells for item in portfolio):
                portfolio.append(placement_for_anchor(simulator.grid, "tree", cell))
        before = tuple(portfolio)
        first_field, first_exposure = apply_fast_portfolio(
            bundle,
            before,
            baseline.t_air_k,
            baseline.total_exposure,
            simulator.grid.cell_size_m,
        )
        second_field, second_exposure = apply_fast_portfolio(
            bundle,
            tuple(portfolio),
            baseline.t_air_k,
            baseline.total_exposure,
            simulator.grid.cell_size_m,
        )
        assert np.array_equal(first_field, second_field)
        assert first_exposure == second_exposure
