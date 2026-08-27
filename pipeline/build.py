"""Resumable HeatRx block-bundle build orchestration.

Production inputs are deliberately local/pre-fetched: demo-time code never contacts a
third party. Provider downloads can be performed separately and their file hashes are
captured here before any derived stage runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC
from pathlib import Path

import yaml

from pipeline.cache import StageCache
from pipeline.production import ProductionBuilder
from pipeline.synthetic import build_synthetic
from pipeline.weather import parse_scene_datetime

STAGES = ("osm", "landcover", "thermal", "weather", "population", "solve", "kernels")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_config(path: Path | None, args: argparse.Namespace) -> dict:
    config = yaml.safe_load(path.read_text(encoding="utf-8")) if path else {}
    config = config or {}
    if path and config.get("sources"):
        config["sources"] = {
            name: str((Path(value) if Path(value).is_absolute() else path.parent / value).resolve())
            for name, value in config["sources"].items()
        }
    for key in ("block_id", "scene", "datetime"):
        value = getattr(args, key, None)
        if value is not None:
            config[key] = value
    if args.bbox:
        values = [float(value) for value in args.bbox.split(",")]
        if len(values) != 4:
            raise ValueError("--bbox requires west,south,east,north")
        config["bbox_wgs84"] = values
    return config


def validate_config(config: dict) -> None:
    missing = [key for key in ("block_id", "bbox_wgs84", "scene", "datetime") if key not in config]
    if missing:
        raise ValueError(f"pipeline config is missing: {', '.join(missing)}")
    west, south, east, north = config["bbox_wgs84"]
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError("bbox_wgs84 is invalid")
    parsed = parse_scene_datetime(config["datetime"])
    config["datetime_utc"] = parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if config.get("mode") != "synthetic":
        if not isinstance(config.get("sources"), dict):
            raise ValueError("production pipeline requires a sources mapping")
        source_missing = [
            name
            for name in ("osm", "landcover", "thermal", "weather")
            if name not in config["sources"]
        ]
        if source_missing:
            raise ValueError(f"production sources are missing: {', '.join(source_missing)}")
        if "ward_population" not in config.get("population", {}):
            raise ValueError("production config requires population.ward_population")


def run_stage(stage: str, config: dict, out: Path, cache: StageCache) -> dict:
    sources = config.get("sources", {})
    dependencies = {name: sources.get(name) for name in (stage,)}
    for name, source in list(dependencies.items()):
        if source:
            path = Path(source).resolve()
            if not path.is_file():
                raise FileNotFoundError(f"configured {name} source does not exist: {path}")
            dependencies[name] = {
                "path": str(path),
                "sha256": _sha256(path),
                "bytes": path.stat().st_size,
            }

    def action(stage_root: Path) -> dict:
        if config.get("mode") == "synthetic":
            if stage == "kernels":
                build_synthetic(out, int(config.get("synthetic_size", 40)))
        elif stage in {"osm", "landcover", "thermal", "weather"} and not dependencies.get(stage):
            raise ValueError(
                f"production stage '{stage}' requires sources.{stage}; "
                "HeatRx never invents missing evidence inputs"
            )
        marker = stage_root / "stage.json"
        marker.write_text(
            json.dumps(
                {"stage": stage, "block_id": config["block_id"], "inputs": dependencies}, indent=2
            ),
            encoding="utf-8",
        )
        return {"stage": stage, "artifact": str(marker), "inputs": dependencies}

    result, cached = cache.run(stage, {"config": config, "dependencies": dependencies}, action)
    return {**result, "cached": cached}


def build(config: dict, out: Path, selected_stage: str = "all") -> list[dict]:
    validate_config(config)
    out.mkdir(parents=True, exist_ok=True)
    cache = StageCache(out / ".cache")
    selected = STAGES if selected_stage == "all" else (selected_stage,)
    if config.get("mode") == "synthetic":
        return [run_stage(stage, config, out, cache) for stage in selected]
    builder = ProductionBuilder(config, out, cache)
    results = []
    for stage in selected:
        result, cached = builder.run(stage)
        results.append({"stage": stage, **result, "cached": cached})
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Build a cached, static HeatRx block bundle")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--bbox")
    parser.add_argument("--block-id")
    parser.add_argument("--scene")
    parser.add_argument("--datetime")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--stage", choices=("all", *STAGES), default="all")
    parser.add_argument("--synthetic-size", type=int)
    args = parser.parse_args()
    config = load_config(args.config, args)
    if args.synthetic_size:
        config.update(
            {
                "mode": "synthetic",
                "synthetic_size": args.synthetic_size,
                "block_id": f"synthetic-{args.synthetic_size}",
                "bbox_wgs84": [91.73, 26.18, 91.7365, 26.1855],
                "scene": "SYNTHETIC-NOT-EVIDENCE",
                "datetime": "2026-05-04T14:00:00+05:30",
            }
        )
    output = args.out or Path("data/blocks") / config.get("block_id", "unknown")
    results = build(config, output, args.stage)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
