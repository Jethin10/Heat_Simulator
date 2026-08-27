from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from apps.api.services import block_path, kernels_for
from simulation.corrections import apply_fast_portfolio, correction_scales
from simulation.interventions import Intervention


def generate(block_id: str, output: Path, count: int = 200, seed: int = 1729) -> None:
    root = block_path(block_id)
    baseline = json.loads((root / "baseline.json").read_text(encoding="utf-8"))
    field = np.asarray(baseline["fields"]["surface_k"], dtype=np.float64)
    baseline_exposure = float(baseline["summary"]["exposure_person_k_h"])
    bundle = kernels_for(block_id)
    rng = np.random.default_rng(seed)
    legal = [
        (tool, int(cell))
        for tool_index, tool in enumerate(bundle.tools)
        for cell in np.flatnonzero(np.isfinite(bundle.source[tool_index]))
    ]
    cases = []
    probes = np.linspace(0, bundle.width * bundle.height - 1, 12, dtype=int)
    for _ in range(count):
        size = int(rng.integers(1, 21))
        selected: list[tuple[str, int]] = []
        occupied: set[int] = set()
        for index in rng.permutation(len(legal)):
            tool, cell = legal[int(index)]
            if cell in occupied:
                continue
            selected.append((tool, cell))
            occupied.add(cell)
            if len(selected) == size:
                break
        portfolio = tuple(Intervention(tool, (cell,)) for tool, cell in selected)
        ordered = tuple(sorted(portfolio, key=lambda item: (item.tool, item.cells)))
        scales = correction_scales(ordered, bundle.width, bundle.height, 12.5)
        result_field, result_exposure = apply_fast_portfolio(
            bundle, portfolio, field, baseline_exposure, 12.5
        )
        cases.append(
            {
                "portfolio": [{"tool": item.tool, "cell": item.cells[0]} for item in portfolio],
                "scales": scales.round(10).tolist(),
                "exposure": round(result_exposure, 6),
                "probes": result_field[probes].round(6).tolist(),
            }
        )
    payload = {
        "block_id": block_id,
        "seed": seed,
        "cell_size_m": 12.5,
        "probe_cells": probes.tolist(),
        "cases": cases,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate the Python/TypeScript portfolio parity gate"
    )
    parser.add_argument("--block-id", default="synthetic-40")
    parser.add_argument(
        "--out", type=Path, default=Path("apps/web/worker/portfolio.fixture.json")
    )
    args = parser.parse_args()
    generate(args.block_id, args.out)


if __name__ == "__main__":
    main()
