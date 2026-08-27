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
    weights = np.exp(8.0 * np.cos(np.radians(angles)))
    weights /= weights.sum()
    grouped = {
        tool: tuple(item for item in portfolio if item.tool == tool)
        for tool in {item.tool for item in portfolio}
    }
    contributions: list[dict[str, float]] = []
    for response in response_sets:
        per_tool = {}
        for tool, items in grouped.items():
            _, exposure = apply_fast_portfolio(
                response,
                items,
                baseline.t_air_k,
                baseline.total_exposure,
                simulator.grid.cell_size_m,
            )
            per_tool[tool] = exposure - baseline.total_exposure
        contributions.append(per_tool)
    for index in range(draws):
        wind_factor = rng.lognormal(mean=-0.5 * 0.35**2, sigma=0.35)
        solar_factor = np.clip(rng.normal(1.0, 0.06), 0.75, 1.25)
        soil_factor = rng.uniform(0.25, 0.75) / max(simulator.calibration.beta_soil, 1e-9)
        crown_factor = np.clip(rng.normal(4.0, 0.8), 1.5, 7.0) ** 2 / 16.0
        roof_albedo = np.clip(rng.normal(0.65, 0.07), 0.35, 0.85)
        roof_factor = (roof_albedo - 0.15) / 0.50
        kappa_factor = rng.lognormal(mean=-0.5 * 0.25**2, sigma=0.25)
        selected_index = int(rng.choice(len(response_sets), p=weights))
        delta = 0.0
        for tool, contribution in contributions[selected_index].items():
            tool_factor = 1.0
            if tool == "tree":
                tool_factor *= crown_factor * soil_factor
            elif tool in {"green", "water"}:
                tool_factor *= soil_factor
            elif tool == "roof":
                tool_factor *= roof_factor
            delta += contribution * tool_factor
        transport_factor = 0.55 * wind_factor + 0.45 * kappa_factor
        adjusted = baseline.total_exposure + delta * solar_factor * transport_factor
        reductions[index] = (adjusted / baseline.total_exposure - 1) * 100
    p05, p95 = np.percentile(reductions, [5, 95])
    width = abs(p95 - p05)
    return {
        "exposure_pct_p05": float(p05),
        "exposure_pct_p95": float(p95),
        "confidence": "HIGH" if width < 5 else "MEDIUM" if width <= 10 else "LOW",
        "draws": draws,
        "wind_sets_sampled": len(response_sets),
        "interpretation": "sensitivity to declared input uncertainty; not a prediction interval",
    }
