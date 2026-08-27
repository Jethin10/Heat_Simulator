from __future__ import annotations

import json
import os

import numpy as np
import pytest
from fastapi.testclient import TestClient

from apps.api.main import app, rate_windows
from apps.api.services import block_path, kernels_for, manifest, simulator_for
from benchmarks.policies import greedy_policy, heatrx_policy
from optimizer.constraints import repair
from optimizer.encoding import sample_portfolio
from simulation.corrections import apply_fast_portfolio
from simulation.interventions import validate_portfolio

pytestmark = pytest.mark.evidence


def evidence_block() -> str:
    block_id = os.getenv("HEATRX_EVIDENCE_BLOCK")
    if not block_id:
        pytest.skip("set HEATRX_EVIDENCE_BLOCK to run real-block scientific gates")
    return block_id


def test_t11_t12_two_hundred_portfolio_preview_gate() -> None:
    block_id = evidence_block()
    simulator = simulator_for(block_id)
    bundle = kernels_for(block_id)
    constraints = manifest(block_id)["defaults"]
    baseline = simulator.baseline
    benefits = {
        (tool, cell): max(0.0, -float(bundle.exposure[index, cell]))
        for index, tool in enumerate(bundle.tools)
        for cell in np.flatnonzero(np.isfinite(bundle.exposure[index]))
    }
    rng = np.random.default_rng(1212)
    relative_errors = []
    rms_errors = []
    signs = []
    for _ in range(200):
        sampled = sample_portfolio(bundle, simulator.grid, rng, 5, 60)
        portfolio = repair(sampled, constraints, benefits)
        validate_portfolio(simulator.grid, portfolio)
        accurate = simulator.run(portfolio)
        preview_field, preview_exposure = apply_fast_portfolio(
            bundle,
            portfolio,
            baseline.t_air_k,
            baseline.total_exposure,
            simulator.grid.cell_size_m,
        )
        accurate_delta = accurate.total_exposure - baseline.total_exposure
        preview_delta = preview_exposure - baseline.total_exposure
        relative_errors.append(abs(preview_delta - accurate_delta) / max(abs(accurate_delta), 1.0))
        rms_errors.append(float(np.sqrt(np.mean((preview_field - accurate.t_air_k) ** 2))))
        signs.append(np.signbit(preview_delta) == np.signbit(accurate_delta))
    assert float(np.mean(relative_errors)) < 0.02
    assert float(np.max(relative_errors)) < 0.05
    assert all(signs)
    assert float(np.max(rms_errors)) < 0.05


def test_real_block_landsat_and_search_claim_gates() -> None:
    block_id = evidence_block()
    meta = json.loads((block_path(block_id) / "meta.json").read_text(encoding="utf-8"))
    assert meta["synthetic"] is False
    assert meta["evidence_eligible"] is True
    assert meta["calibration"]["mae_k"] < 2.5
    assert meta["calibration"]["top_decile_spearman"] > 0.70

    simulator = simulator_for(block_id)
    bundle = kernels_for(block_id)
    constraints = manifest(block_id)["defaults"]
    greedy = []
    heatrx = []
    baseline = simulator.baseline.total_exposure
    for seed in range(30):
        greedy_result = simulator.run(greedy_policy(bundle, simulator, constraints, seed))
        heatrx_result = simulator.run(heatrx_policy(bundle, simulator, constraints, seed))
        greedy.append((greedy_result.total_exposure / baseline - 1.0) * 100.0)
        heatrx.append((heatrx_result.total_exposure / baseline - 1.0) * 100.0)
    assert float(np.mean(heatrx)) < float(np.mean(greedy))


def test_t15_population_matches_declared_census_expectation() -> None:
    block_id = evidence_block()
    meta = json.loads((block_path(block_id) / "meta.json").read_text(encoding="utf-8"))
    assumptions = meta["assumptions"]
    expected = assumptions["ward_population"] * assumptions["outdoor_exposure_share"]
    actual = float(simulator_for(block_id).grid.population.sum())
    assert 0.5 * expected <= actual <= 2.0 * expected


def test_t30_api_and_worker_preview_agree_for_fifty_portfolios() -> None:
    block_id = evidence_block()
    simulator = simulator_for(block_id)
    bundle = kernels_for(block_id)
    constraints = manifest(block_id)["defaults"]
    baseline = simulator.baseline.total_exposure
    benefits = {
        (tool, cell): max(0.0, -float(bundle.exposure[index, cell]))
        for index, tool in enumerate(bundle.tools)
        for cell in np.flatnonzero(np.isfinite(bundle.exposure[index]))
    }
    client = TestClient(app)
    rng = np.random.default_rng(3030)
    rate_windows.clear()
    for index in range(50):
        sampled = sample_portfolio(bundle, simulator.grid, rng, 5, 60)
        portfolio = repair(sampled, constraints, benefits)
        _, preview = apply_fast_portfolio(
            bundle,
            portfolio,
            simulator.baseline.t_air_k,
            baseline,
            simulator.grid.cell_size_m,
        )
        response = client.post(
            "/api/simulate",
            headers={"x-forwarded-for": f"198.51.100.{index + 1}"},
            json={
                "block_id": block_id,
                "kernel_version": manifest(block_id)["kernel_version"],
                "interventions": [
                    {
                        "tool": item.tool,
                        "cells": list(item.cells),
                        "magnitude": item.magnitude,
                        "building_id": item.building_id,
                    }
                    for item in portfolio
                ],
                "return_fields": [],
            },
        )
        assert response.status_code == 200, response.text
        accurate = float(response.json()["metrics"]["exposure"]["value"])
        accurate_delta = accurate - baseline
        preview_delta = preview - baseline
        assert np.signbit(preview_delta) == np.signbit(accurate_delta)
        assert abs(preview_delta - accurate_delta) / max(abs(accurate_delta), 1.0) < 0.02
