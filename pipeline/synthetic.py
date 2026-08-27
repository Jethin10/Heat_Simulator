"""Build the deterministic synthetic block used by the frontend integration lane.

This is development data, not validation evidence. It exercises the frozen bundle
contracts without waiting for OSM/Sentinel/Landsat ingestion.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from pipeline.pack import GRID_FIELDS, GridHeader, block_id_hash, write_grid

MAGIC_GRID = b"HRXG"
MAGIC_KERNEL = b"HRXK"
MAGIC_SOURCE = b"HRXS"
MAGIC_EXPOSURE = b"HRXE"
MAGIC_LEGALITY = b"HRXL"
VERSION = 1
SPEC_VERSION = "1.1"
WIND_DIRECTION_DEG = 270
KERNEL_SCALE = 1e-4


@dataclass(frozen=True)
class Tool:
    id: str
    label: str
    cost_paise: int
    water_lpd: int
    land_m2: int
    sprite_index: int
    porosity_delta: float
    min_cells: int = 1
    brush: str = "point"


TOOLS = (
    Tool("tree", "Tree", 4_000_000, 200, 20, 0, -0.30),
    Tool("water", "Water", 50_000_000, 1_800, 100, 1, 0.0, 4, "area"),
    Tool("roof", "Cool roof", 20_000_000, 0, 0, 2, 0.0, 1, "building"),
    Tool("pavement", "Cool pavement", 10_000_000, 0, 0, 3, 0.0, 4, "area"),
    Tool("green", "Green", 15_000_000, 600, 10, 4, -0.10, 2, "area"),
)

FINGERPRINT_NAMES = (
    "Solar radiation",
    "Heat storage",
    "ET deficit",
    "Ventilation restriction",
    "Anthropogenic heat",
)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return min(high, max(low, value))


def _gaussian(x: float, y: float, cx: float, cy: float, sx: float, sy: float) -> float:
    return math.exp(-(((x - cx) / sx) ** 2 + ((y - cy) / sy) ** 2) / 2.0)


def _block_hash(block_id: str) -> int:
    return block_id_hash(block_id)


def _land_class(x: int, y: int, size: int) -> int:
    nx = (x + 0.5) / size
    ny = (y + 0.5) / size
    if (nx - 0.18) ** 2 / 0.10**2 + (ny - 0.77) ** 2 / 0.13**2 < 1:
        return 4  # water
    if nx < 0.32 and ny > 0.58:
        return 5  # canopy / park
    if abs(nx - 0.5) < 0.045 or abs(ny - 0.5) < 0.045:
        return 1  # road
    if abs(nx - 0.5) < 0.075:
        return 0  # open-ground ventilation corridor
    if 0.38 < nx < 0.62 and 0.40 < ny < 0.60:
        return 7  # bare plaza
    block_x = x // 6
    block_y = y // 6
    inside = (x % 6 in (1, 2, 3, 4)) and (y % 6 in (1, 2, 3, 4))
    if inside and (block_x + block_y) % 3 != 0:
        return 3  # roof
    return 0


def _cell_state(
    x: int, y: int, size: int
) -> tuple[int, list[float], float, float, float, float, float]:
    nx = (x + 0.5) / size
    ny = (y + 0.5) / size
    land = _land_class(x, y, size)
    park = 1.0 if land == 5 else 0.0
    road = 1.0 if land == 1 else 0.0
    building = 1.0 if land == 3 else 0.0
    corridor = 1.0 if abs(nx - 0.5) < 0.075 and not road else 0.0

    radiation = _clamp(0.42 + 0.38 * nx + 0.12 * math.sin(ny * math.pi) - 0.30 * park)
    storage = _clamp(0.22 + 0.56 * building + 0.48 * road + 0.18 * (land == 6) - 0.24 * park)
    et_deficit = _clamp(0.86 - 0.66 * park - 0.52 * corridor)
    ventilation = _clamp(0.62 + 0.28 * building - 0.50 * corridor - 0.18 * road)
    anthropogenic = _clamp(0.08 + 0.48 * road + 0.20 * _gaussian(nx, ny, 0.70, 0.52, 0.08, 0.06))
    fingerprint = [radiation, storage, et_deficit, ventilation, anthropogenic]

    surface_c = 31.5 + 5.2 * radiation + 4.0 * storage + 2.0 * et_deficit + 1.8 * ventilation
    surface_c += 1.2 * anthropogenic - 3.2 * park
    air_c = 30.8 + 0.32 * (surface_c - 30.8)
    mrt_c = surface_c + 3.4 * radiation - 1.4 * park
    utci_c = air_c + 0.24 * (mrt_c - air_c) + 0.7

    bus_peak = _gaussian(nx, ny, 0.69, 0.52, 0.08, 0.055)
    plaza_peak = _gaussian(nx, ny, 0.50, 0.50, 0.10, 0.10)
    corridor_presence = _gaussian(nx, ny, 0.50, 0.52, 0.05, 0.28)
    population = 0.6 + 23.0 * bus_peak + 12.0 * plaza_peak + 7.0 * corridor_presence
    if land in (3, 4):
        population *= 0.15
    return (
        land,
        fingerprint,
        surface_c + 273.15,
        air_c + 273.15,
        mrt_c + 273.15,
        utci_c + 273.15,
        population,
    )


def _legal(tool: str, land: int) -> bool:
    if tool == "tree":
        return land in (0, 2, 6, 7)
    if tool == "water":
        return land in (0, 7)
    if tool == "roof":
        return land == 3
    if tool == "pavement":
        return land in (1, 2, 6)
    if tool == "green":
        return land in (0, 2, 3)
    return False


def _source_strength(tool: str, fingerprint: list[float]) -> float:
    radiation, storage, et_deficit, ventilation, _ = fingerprint
    if tool == "tree":
        return -(0.55 + 1.55 * radiation + 1.00 * et_deficit - 0.28 * ventilation)
    if tool == "water":
        return -(0.80 + 0.95 * radiation + 1.30 * et_deficit)
    if tool == "roof":
        return -(0.25 + 1.45 * radiation + 1.15 * storage)
    if tool == "pavement":
        return -(0.18 + 0.75 * radiation + 0.95 * storage)
    return -(0.38 + 0.90 * radiation + 0.70 * et_deficit)


def _kernel_patch(cell: int, width: int, height: int) -> tuple[int, int, int, int, np.ndarray]:
    sx = cell % width
    sy = cell // width
    x0 = max(0, sx - 5)
    x1 = min(width, sx + 14)
    y0 = max(0, sy - 7)
    y1 = min(height, sy + 8)
    values = np.empty((y1 - y0, x1 - x0), dtype=np.float64)
    for py, gy in enumerate(range(y0, y1)):
        for px, gx in enumerate(range(x0, x1)):
            dx = gx - sx
            dy = gy - sy
            along = dx / (7.5 if dx >= 0 else 3.0)
            cross = dy / 3.6
            values[py, px] = 0.24 * math.exp(-0.5 * (along * along + cross * cross))
    return x0, y0, x1 - x0, y1 - y0, values


def _write_grid(
    path: Path, block_hash: int, width: int, height: int, arrays: dict[str, np.ndarray]
) -> None:
    land = arrays["land"]
    roof = land == 3
    vegetation = land == 5
    count = width * height
    fields = dict.fromkeys(GRID_FIELDS)
    fields.update(
        {
            "land_class": land,
            "albedo": np.select([land == 1, roof, vegetation], [0.12, 0.15, 0.18], default=0.22),
            "emissivity": np.select([roof, land == 4], [0.92, 0.96], default=0.95),
            "admittance": np.select(
                [land == 1, roof, vegetation], [1800.0, 1600.0, 650.0], default=1100.0
            ),
            "height": np.where(roof, 8.0 + 2.0 * (np.arange(count) % 4), 0.0),
            "sky_view_ground": np.where(roof, 0.55, 0.92),
            "sky_view_ped": np.where(roof, 0.62, 0.94),
            "canopy_frac": np.where(land == 5, 0.65, 0.0),
            "porosity": np.where(roof, 0.02, 1.0),
            "f_veg": np.where(vegetation, 0.8, 0.0),
            "population": arrays["population"],
            "q_anth": np.where(land == 1, 35.0, np.where(roof, 14.0, 2.0)),
            "road_class": np.where(land == 1, 2, 0),
            "building_id": np.where(roof, np.arange(count) // 36, -1),
            "height_inferred": roof.astype(np.uint8),
        }
    )
    write_grid(
        path,
        header=GridHeader(width, height, 12.5, 32646, 0.0, 0.0, 0, block_hash),
        fields=fields,
    )


def _write_kernels(
    path: Path, block_hash: int, width: int, height: int, wind_direction: int = WIND_DIRECTION_DEG
) -> list[tuple[int, int, int, int, np.ndarray]]:
    patches = [_kernel_patch(cell, width, height) for cell in range(width * height)]
    header = struct.pack(
        "<4sIIIIfQIff20s",
        MAGIC_KERNEL,
        VERSION,
        width,
        height,
        len(patches),
        KERNEL_SCALE,
        block_hash,
        wind_direction,
        0.97,
        0.98,
        b"",
    )
    lookup = np.arange(width * height, dtype="<i4")
    index = bytearray()
    blob = bytearray()
    for cell, (x0, y0, patch_w, patch_h, values) in enumerate(patches):
        offset = len(blob)
        quantized = np.rint(values / KERNEL_SCALE).astype("<i2")
        blob.extend(quantized.tobytes())
        index.extend(struct.pack("<IhhHHI", cell, x0, y0, patch_w, patch_h, offset))
    with path.open("wb") as stream:
        stream.write(header)
        stream.write(lookup.tobytes())
        stream.write(index)
        stream.write(blob)
    return patches


def _write_tool_field(
    path: Path,
    magic: bytes,
    block_hash: int,
    width: int,
    height: int,
    data: np.ndarray,
    wind_direction: int = WIND_DIRECTION_DEG,
) -> None:
    header = struct.pack(
        "<4sIIIIQI", magic, VERSION, width, height, len(TOOLS), block_hash, wind_direction
    )
    with path.open("wb") as stream:
        stream.write(header)
        for tool in TOOLS:
            stream.write(tool.id.encode().ljust(16, b"\0"))
        stream.write(data.astype("<f4").tobytes())


def _write_legality(
    path: Path, block_hash: int, width: int, height: int, legal: np.ndarray
) -> None:
    header = struct.pack(
        "<4sIIIIQI", MAGIC_LEGALITY, VERSION, width, height, len(TOOLS), block_hash, 0
    )
    with path.open("wb") as stream:
        stream.write(header)
        for tool_index in range(len(TOOLS)):
            stream.write(np.packbits(legal[tool_index], bitorder="little").tobytes())


def _write_vent(
    path: Path,
    block_hash: int,
    width: int,
    height: int,
    vent: np.ndarray,
    wind_direction: int = WIND_DIRECTION_DEG,
) -> None:
    header = struct.pack(
        "<4sIIIQII", b"HRXV", VERSION, width, height, block_hash, wind_direction, 0
    )
    with path.open("wb") as stream:
        stream.write(header)
        stream.write(vent.astype("<f4").tobytes())


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_synthetic(out_dir: Path, size: int = 40) -> None:
    if size < 20 or size > 100:
        raise ValueError("synthetic size must be between 20 and 100")
    out_dir.mkdir(parents=True, exist_ok=True)
    block_id = f"synthetic-{size}"
    block_hash = _block_hash(block_id)
    count = size * size

    land = np.empty(count, dtype=np.uint8)
    fingerprints = np.empty((count, len(FINGERPRINT_NAMES)), dtype=np.float32)
    surface_k = np.empty(count, dtype=np.float32)
    air_k = np.empty(count, dtype=np.float32)
    mrt_k = np.empty(count, dtype=np.float32)
    utci_k = np.empty(count, dtype=np.float32)
    population = np.empty(count, dtype=np.float32)

    for y in range(size):
        for x in range(size):
            cell = y * size + x
            state = _cell_state(x, y, size)
            (
                land[cell],
                fingerprints[cell],
                surface_k[cell],
                air_k[cell],
                mrt_k[cell],
                utci_k[cell],
                population[cell],
            ) = state

    legal = np.zeros((len(TOOLS), count), dtype=np.uint8)
    sources = np.full((len(TOOLS), count), np.nan, dtype=np.float32)
    for tool_index, tool in enumerate(TOOLS):
        for cell in range(count):
            if _legal(tool.id, int(land[cell])):
                legal[tool_index, cell] = 1
                sources[tool_index, cell] = _source_strength(tool.id, fingerprints[cell].tolist())

    patches = _write_kernels(out_dir / "kernels.bin", block_hash, size, size)
    exposure = np.full_like(sources, np.nan)
    duration = 1.0
    mrt_local = {"tree": -2.2, "water": -1.0, "roof": -0.15, "pavement": 1.35, "green": -0.75}
    for tool_index, tool in enumerate(TOOLS):
        for cell in range(count):
            if not legal[tool_index, cell]:
                continue
            x0, y0, patch_w, patch_h, values = patches[cell]
            src = float(sources[tool_index, cell])
            air_delta = values * src
            affected_population = population.reshape(size, size)[
                y0 : y0 + patch_h, x0 : x0 + patch_w
            ]
            delta_e = float(np.sum(affected_population * duration * 0.82 * air_delta))
            delta_e += float(population[cell] * duration * 0.18 * mrt_local[tool.id])
            exposure[tool_index, cell] = delta_e

    _write_grid(
        out_dir / "grid.bin",
        block_hash,
        size,
        size,
        {"land": land, "surface_k": surface_k, "population": population},
    )
    _write_tool_field(out_dir / "source.bin", MAGIC_SOURCE, block_hash, size, size, sources)
    _write_tool_field(out_dir / "exposure.bin", MAGIC_EXPOSURE, block_hash, size, size, exposure)
    vent_sensitivity = -(population * (0.15 + 0.85 * (1.0 - fingerprints[:, 3]))).astype(np.float32)
    _write_vent(out_dir / "vent.bin", block_hash, size, size, vent_sensitivity)
    _write_legality(out_dir / "legality.bin", block_hash, size, size, legal)

    wind_sets = []
    for wind_direction in (240, 255, 270, 285, 300):
        wind_root = out_dir / "uq" / f"wind-{wind_direction}"
        wind_root.mkdir(parents=True, exist_ok=True)
        _write_kernels(wind_root / "kernels.bin", block_hash, size, size, wind_direction)
        _write_tool_field(
            wind_root / "source.bin",
            MAGIC_SOURCE,
            block_hash,
            size,
            size,
            sources,
            wind_direction,
        )
        _write_tool_field(
            wind_root / "exposure.bin",
            MAGIC_EXPOSURE,
            block_hash,
            size,
            size,
            exposure,
            wind_direction,
        )
        _write_vent(
            wind_root / "vent.bin",
            block_hash,
            size,
            size,
            vent_sensitivity,
            wind_direction,
        )
        wind_sets.append(
            {
                "wind_dir_deg": wind_direction,
                "path": f"uq/wind-{wind_direction}",
                **{
                    name: {
                        "url": f"/blocks/{block_id}/uq/wind-{wind_direction}/{name}.bin",
                        "bytes": (wind_root / f"{name}.bin").stat().st_size,
                        "sha256": _sha256(wind_root / f"{name}.bin"),
                    }
                    for name in ("kernels", "source", "exposure", "vent")
                },
            }
        )

    stress = np.maximum(0.0, utci_k - (26.0 + 273.15))
    baseline_exposure = float(np.sum(population * stress * duration))
    baseline = {
        "block_id": block_id,
        "grid": {"w": size, "h": size, "cell_size_m": 12.5},
        "fields": {
            "surface_k": surface_k.round(4).tolist(),
            "air_k": air_k.round(4).tolist(),
            "mrt_k": mrt_k.round(4).tolist(),
            "utci_k": utci_k.round(4).tolist(),
            "population": population.round(4).tolist(),
            "land_class": land.tolist(),
            "fingerprints": fingerprints.round(5).reshape(-1).tolist(),
            "tool_exposure": [
                round(float(value), 5) if np.isfinite(value) else None
                for value in exposure.reshape(-1)
            ],
            "vent_sensitivity": vent_sensitivity.round(5).tolist(),
        },
        "fingerprint_names": FINGERPRINT_NAMES,
        "summary": {
            "exposure_person_k_h": baseline_exposure,
            "surface_min_k": float(surface_k.min()),
            "surface_max_k": float(surface_k.max()),
        },
    }
    (out_dir / "baseline.json").write_text(
        json.dumps(baseline, separators=(",", ":")), encoding="utf-8"
    )

    meta = {
        "block_id": block_id,
        "spec_version": SPEC_VERSION,
        "kernel_version": VERSION,
        "synthetic": True,
        "evidence_eligible": False,
        "warning": "Development-only deterministic bundle; not satellite validation evidence.",
        "grid": {"w": size, "h": size, "cell_size_m": 12.5},
        "weather": {
            "t_air_k": 304.0,
            "rh_pct": 58,
            "wind_ms": 2.4,
            "wind_dir_deg": WIND_DIRECTION_DEG,
            "wind_measurement_height_m": 10.0,
            "solar_zenith_deg": 25.0,
            "solar_azimuth_deg": 255.0,
        },
        "methods": {
            "surface": "deterministic synthetic fingerprint field",
            "response": "precomputed anisotropic baseline kernels",
            "objective": "person-weighted UTCI excess",
        },
    }
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    def cell_polygon(cell: int) -> list[list[float]]:
        x, y = cell % size, cell // size
        x0, y0 = x * 12.5, -y * 12.5
        return [
            [x0, y0],
            [x0 + 12.5, y0],
            [x0 + 12.5, y0 - 12.5],
            [x0, y0 - 12.5],
            [x0, y0],
        ]

    buildings = [
        {
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [cell_polygon(int(cell))]},
            "properties": {
                "building_id": int(cell) // 36,
                "height_m": 8.0 + 2.0 * (int(cell) % 4),
                "height_inferred": True,
            },
        }
        for cell in np.flatnonzero(land == 3)
    ]
    roads = [
        {
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [cell_polygon(int(cell))]},
            "properties": {"road_class": 2},
        }
        for cell in np.flatnonzero(land == 1)
    ]
    (out_dir / "buildings.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": buildings}, separators=(",", ":")),
        encoding="utf-8",
    )
    (out_dir / "roads.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": roads}, separators=(",", ":")),
        encoding="utf-8",
    )
    from optimizer.nsga import optimize
    from simulation.grid import synthetic_grid
    from simulation.kernels import KernelBundle, KernelPatch
    from simulation.simulator import Simulator

    runtime_patches = {
        cell: KernelPatch(cell, x0, y0, patch_w, patch_h, values, 0.97)
        for cell, (x0, y0, patch_w, patch_h, values) in enumerate(patches)
    }
    runtime_bundle = KernelBundle(
        size,
        size,
        runtime_patches,
        sources.astype(np.float64),
        exposure.astype(np.float64),
        vent_sensitivity.astype(np.float64),
        tuple(tool.id for tool in TOOLS),
    )
    recorded_result = optimize(
        runtime_bundle,
        Simulator(synthetic_grid(size, 500.0 / size)),
        {"budget_paise": 300_000_000, "water_lpd": 8_000, "land_m2": 1_500},
        population_size=40,
        generations=10,
        seed=42,
    )
    recorded = {
        "block_id": block_id,
        "synthetic": True,
        "seed": recorded_result.seed,
        "generations": recorded_result.generations,
        "warning": "Real optimizer run on development-only synthetic evidence.",
        "plans": {
            name: {
                "portfolio": [
                    {
                        "tool": item.tool,
                        "cells": list(item.cells),
                        "magnitude": item.magnitude,
                        "building_id": item.building_id,
                    }
                    for item in candidate.portfolio
                ],
                "objectives": candidate.objectives,
            }
            for name, candidate in recorded_result.plans.items()
        },
    }
    # Compact JSON has no platform-translated newlines, so the committed file
    # retains the same manifest hash on Windows and Linux checkouts.
    (out_dir / "recorded_run.json").write_text(
        json.dumps(recorded, separators=(",", ":")), encoding="utf-8"
    )
    palette = np.asarray(
        [
            [194, 166, 116],
            [70, 68, 64],
            [140, 134, 124],
            [185, 176, 160],
            [54, 119, 155],
            [61, 118, 72],
            [82, 80, 76],
            [178, 151, 105],
        ],
        dtype=np.uint8,
    )
    Image.fromarray(palette[land].reshape(size, size, 3)).resize((size * 4, size * 4)).save(
        out_dir / "preview.png"
    )

    assets = {}
    for name in (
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
    ):
        asset_path = out_dir / name
        assets[Path(name).stem] = {
            "url": f"/blocks/{block_id}/{name}",
            "bytes": asset_path.stat().st_size,
            "sha256": _sha256(asset_path),
        }
    manifest = {
        "block_id": block_id,
        "kernel_version": VERSION,
        "grid": {"w": size, "h": size, "cell_size_m": 12.5},
        "assets": assets,
        "background_url": "/assets/synthetic-city.png",
        "sprite_sheet_url": "/assets/interventions.png",
        "tools": [tool.__dict__ for tool in TOOLS],
        "defaults": {"budget_paise": 300_000_000, "water_lpd": 8_000, "land_m2": 1_500},
        "meta_url": f"/blocks/{block_id}/meta.json",
        "uncertainty": {"wind_sets": wind_sets},
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("apps/web/public/blocks/synthetic-40"))
    parser.add_argument("--size", type=int, default=40)
    args = parser.parse_args()
    build_synthetic(args.out, args.size)


if __name__ == "__main__":
    main()
