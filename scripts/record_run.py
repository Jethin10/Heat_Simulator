from __future__ import annotations

import argparse
import json
from pathlib import Path

from apps.api.services import kernels_for, manifest, simulator_for
from optimizer.nsga import optimize


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture a deterministic optimizer fallback run")
    parser.add_argument("--block-id", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--population", type=int, default=120)
    parser.add_argument("--generations", type=int, default=80)
    args = parser.parse_args()
    result = optimize(
        kernels_for(args.block_id),
        simulator_for(args.block_id),
        manifest(args.block_id)["defaults"],
        args.population,
        args.generations,
        args.seed,
    )
    payload = {
        "block_id": args.block_id,
        "seed": result.seed,
        "generations": result.generations,
        "objective_scaling": result.objective_scaling,
        "plans": {
            name: {
                "portfolio": [item.__dict__ for item in candidate.portfolio],
                "objectives": candidate.objectives,
            }
            for name, candidate in result.plans.items()
        },
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
