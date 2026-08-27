from __future__ import annotations

import numpy as np

from simulation.corrections import apply_fast_portfolio


def sensitivity_interval(
    bundle,
    simulator,
    portfolio,
    draws: int = 200,
    seed: int = 42,
    wind_bundles: tuple = (),
) -> dict[str, float | str]:
    rng = np.random.default_rng(seed)
    baseline = simulator.baseline
    reductions = np.empty(draws)
    response_sets = wind_bundles or (bundle,)
    angles = np.linspace(-30.0, 30.0, len(response_sets))
    weights = np.exp(2.0 * np.cos(np.radians(angles)))
    weights /= weights.sum()
    for index in range(draws):
        wind_factor = rng.lognormal(mean=-0.5 * 0.35**2, sigma=0.35)
        solar_factor = np.clip(rng.normal(1.0, 0.06), 0.75, 1.25)
        soil_factor = rng.uniform(0.25, 0.75) / max(simulator.calibration.beta_soil, 1e-9)
        selected = response_sets[int(rng.choice(len(response_sets), p=weights))]
        _, exposure = apply_fast_portfolio(
            selected,
            portfolio,
            baseline.t_air_k,
            baseline.total_exposure,
            simulator.grid.cell_size_m,
        )
        delta = exposure - baseline.total_exposure
        adjusted = baseline.total_exposure + delta * (
            0.45 * wind_factor + 0.35 * solar_factor + 0.20 * soil_factor
        )
        reductions[index] = (adjusted / baseline.total_exposure - 1) * 100
    p05, p95 = np.percentile(reductions, [5, 95])
    width = abs(p95 - p05)
    return {
        "exposure_pct_p05": float(p05),
        "exposure_pct_p95": float(p95),
        "confidence": "HIGH" if width < 5 else "MEDIUM" if width <= 10 else "LOW",
        "draws": draws,
        "interpretation": "sensitivity to declared input uncertainty; not a prediction interval",
    }
