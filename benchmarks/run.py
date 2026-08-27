from __future__ import annotations

import argparse
import csv
from pathlib import Path

from apps.api.services import kernels_for, manifest, simulator_for
from benchmarks.policies import POLICIES


def run(block_id: str, seeds: int, output: Path) -> list[dict]:
    simulator = simulator_for(block_id)
    bundle = kernels_for(block_id)
    constraints = manifest(block_id)["defaults"]
    baseline = simulator.baseline
    rows = []
    for seed in range(seeds):
        for name, policy in POLICIES.items():
            portfolio = policy(bundle, simulator, constraints, seed)
            result = simulator.run(portfolio)
            rows.append(
                {
                    "policy": name,
                    "seed": seed,
                    "exposure_reduction_pct": (result.total_exposure / baseline.total_exposure - 1)
                    * 100,
                    "peak_surface_reduction_k": baseline.t_surface_k.max()
                    - result.t_surface_k.max(),
                    "mean_mrt_reduction_k": baseline.mrt_k.mean() - result.mrt_k.mean(),
                    **result.resources,
                    "cooling_roi": (baseline.total_exposure - result.total_exposure)
                    / max(result.resources["cost_paise"] / 10_000_000, 1e-9),
                }
            )
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the five-policy HeatRx benchmark")
    parser.add_argument("--block-id", default="synthetic-40")
    parser.add_argument("--seeds", type=int, default=30)
    parser.add_argument("--out", type=Path, default=Path("benchmarks/results/policies.csv"))
    args = parser.parse_args()
    if args.seeds < 1:
        parser.error("--seeds must be positive")
    run(args.block_id, args.seeds, args.out)


if __name__ == "__main__":
    main()
