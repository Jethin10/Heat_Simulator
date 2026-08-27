from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pipeline.pack import read_grid, validate_response_bundle


def check(root: Path) -> list[str]:
    failures: list[str] = []
    required = {
        "meta.json",
        "manifest.json",
        "grid.bin",
        "kernels.bin",
        "source.bin",
        "exposure.bin",
        "vent.bin",
        "legality.bin",
        "baseline.json",
    }
    missing = sorted(name for name in required if not (root / name).is_file())
    if missing:
        failures.append(f"missing assets: {', '.join(missing)}")
        return failures
    header, fields = read_grid(root / "grid.bin")
    meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
    if header.width * header.height < 400:
        failures.append("block has fewer than 400 cells")
    building = fields["building_id"] >= 0
    inferred = fields["height_inferred"] > 0.5
    inferred_pct = 100 * inferred[building].mean() if building.any() else 0.0
    if inferred_pct > 60 and not meta.get("synthetic", False):
        failures.append(f"inferred building-height area is {inferred_pct:.1f}% (>60%)")
    validate_response_bundle(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if len(manifest.get("uncertainty", {}).get("wind_sets", [])) != 5:
        failures.append("manifest must declare exactly five UQ wind sets")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate a deployable HeatRx block bundle")
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    failures = check(args.root)
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        raise SystemExit(1)
    print(f"OK: {args.root}")


if __name__ == "__main__":
    main()
