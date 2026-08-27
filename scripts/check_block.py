from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from pipeline.pack import (
    block_id_hash,
    read_grid,
    read_kernels,
    read_response,
    validate_response_bundle,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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
        "buildings.geojson",
        "roads.geojson",
        "recorded_run.json",
        "preview.png",
    }
    missing = sorted(name for name in required if not (root / name).is_file())
    if missing:
        failures.append(f"missing assets: {', '.join(missing)}")
        return failures
    header, fields = read_grid(root / "grid.bin")
    meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
    if header.width * header.height < 400:
        failures.append("block has fewer than 400 cells")
    if header.block_id_hash != block_id_hash(meta["block_id"]):
        failures.append("grid block hash does not match meta block_id")
    building = fields["building_id"] >= 0
    inferred = fields["height_inferred"] > 0.5
    inferred_pct = 100 * inferred[building].mean() if building.any() else 0.0
    if inferred_pct > 60 and not meta.get("synthetic", False):
        failures.append(f"inferred building-height area is {inferred_pct:.1f}% (>60%)")
    validate_response_bundle(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    source_top = read_response(root / "source.bin", b"HRXS")
    if manifest.get("block_id") != meta.get("block_id"):
        failures.append("manifest and meta block_id disagree")
    if manifest.get("grid") != {
        "w": header.width,
        "h": header.height,
        "cell_size_m": header.cell_size_m,
    }:
        failures.append("manifest grid does not match grid.bin")
    tool_entries = manifest.get("tools", [])
    if tuple(item.get("id") for item in tool_entries) != source_top["tools"]:
        failures.append("manifest tool order does not match response tables")
    if any(int(item.get("min_cells", 0)) < 1 for item in tool_entries):
        failures.append("manifest tools must declare positive min_cells")
    baseline = json.loads((root / "baseline.json").read_text(encoding="utf-8"))
    count = header.width * header.height
    for name in ("surface_k", "air_k", "mrt_k", "utci_k", "population", "land_class"):
        if len(baseline.get("fields", {}).get(name, [])) != count:
            failures.append(f"baseline field {name} has the wrong length")
    if not meta.get("synthetic", False):
        calibration = meta.get("calibration", {})
        if not all(name in calibration for name in ("kappa_h", "tau_v", "beta_soil", "mae_k")):
            failures.append("production meta is missing calibration parameters or residual metrics")
    for name, declared in manifest.get("assets", {}).items():
        filename = declared.get("url", "").rsplit("/", 1)[-1]
        path = root / filename
        if not path.is_file():
            failures.append(f"manifest asset {name} is missing: {filename}")
        elif path.stat().st_size != declared.get("bytes") or _sha256(path) != declared.get(
            "sha256"
        ):
            failures.append(f"manifest asset {name} size/hash is stale")
    wind_sets = manifest.get("uncertainty", {}).get("wind_sets", [])
    if len(wind_sets) != 5:
        failures.append("manifest must declare exactly five UQ wind sets")
    else:
        recorded = int(meta["weather"]["wind_dir_deg"]) % 360
        expected = [(recorded + delta) % 360 for delta in (-30, -15, 0, 15, 30)]
        if [int(item["wind_dir_deg"]) for item in wind_sets] != expected:
            failures.append("UQ wind sets are not in ascending circular order around recorded wind")
        for item in wind_sets:
            direction = int(item["wind_dir_deg"])
            wind_root = root / item["path"]
            try:
                kernel = read_kernels(wind_root / "kernels.bin")
                source = read_response(wind_root / "source.bin", b"HRXS")
                exposure = read_response(wind_root / "exposure.bin", b"HRXE")
                vent = read_response(wind_root / "vent.bin", b"HRXV")
            except (OSError, ValueError) as error:
                failures.append(f"wind-{direction} is invalid: {error}")
                continue
            identities = {
                (value["hash"], value["wind_dir"]) for value in (kernel, source, exposure, vent)
            }
            if identities != {(header.block_id_hash, direction)}:
                failures.append(f"wind-{direction} response headers disagree")
            if (
                source["tools"] != exposure["tools"]
                or not (
                    (source["values"] == source["values"])
                    == (exposure["values"] == exposure["values"])
                ).all()
            ):
                failures.append(f"wind-{direction} tool order or legality masks disagree")
            for name in ("kernels", "source", "exposure", "vent"):
                path = wind_root / f"{name}.bin"
                declared = item.get(name, {})
                if path.stat().st_size != declared.get("bytes") or _sha256(path) != declared.get(
                    "sha256"
                ):
                    failures.append(f"wind-{direction}/{name} manifest hash is stale")
        recorded_root = root / "uq" / f"wind-{recorded}"
        for name in ("kernels.bin", "source.bin", "exposure.bin", "vent.bin"):
            if (root / name).read_bytes() != (recorded_root / name).read_bytes():
                failures.append(f"top-level {name} is not identical to recorded wind set")
    recorded_payload = json.loads((root / "recorded_run.json").read_text(encoding="utf-8"))
    if set(recorded_payload.get("plans", {})) != {
        "maximum_cooling",
        "balanced",
        "low_resource",
    }:
        failures.append("recorded optimizer run does not contain the three named plans")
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
