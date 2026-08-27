from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import asdict, replace
from datetime import UTC
from pathlib import Path

import numpy as np
from PIL import Image

from optimizer.nsga import optimize
from pipeline.anthropogenic import estimate as anthropogenic_heat
from pipeline.cache import StageCache
from pipeline.calibration import fit_calibration
from pipeline.landcover import classify, load_landcover
from pipeline.osm import rasterize_osm
from pipeline.pack import (
    GRID_FIELDS,
    GridHeader,
    block_id_hash,
    write_grid,
    write_kernel_bundle,
    write_legality,
)
from pipeline.population import build_population_proxy
from pipeline.spec import GridSpec
from pipeline.thermal import load_thermal
from pipeline.weather import load_weather, parse_scene_datetime
from simulation.geometry import sky_view_factor
from simulation.grid import Calibration, Grid, Weather
from simulation.interventions import TOOLS
from simulation.kernels import build_kernels
from simulation.simulator import Simulator

UPSTREAM = {
    "osm": (),
    "landcover": ("osm",),
    "thermal": (),
    "weather": (),
    "population": ("osm",),
    "solve": ("osm", "landcover", "thermal", "weather", "population"),
    "kernels": ("solve",),
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _artifact(result: dict, name: str = "artifact") -> Path:
    path = Path(result[name])
    if not path.is_file():
        raise FileNotFoundError(f"cached artifact is missing: {path}")
    return path


def _json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True), encoding="utf-8")


class ProductionBuilder:
    def __init__(self, config: dict, out: Path, cache: StageCache):
        self.config = config
        self.out = out.resolve()
        self.cache = cache
        self.grid_spec = GridSpec.from_config(config)
        self.sources = {name: Path(value).resolve() for name, value in config["sources"].items()}

    def inputs(self, stage: str) -> dict:
        source = self.sources.get(stage)
        value = {
            "config": self.config,
            "grid": self.grid_spec.as_dict(),
            "upstream": {name: self.cache.latest_key(name) for name in UPSTREAM[stage]},
        }
        if source:
            value["source"] = {
                "path": str(source),
                "bytes": source.stat().st_size,
                "sha256": sha256(source),
            }
        return value

    def run(self, stage: str) -> tuple[dict, bool]:
        action = getattr(self, f"stage_{stage}")
        return self.cache.run(stage, self.inputs(stage), action)

    def _required_source(self, stage: str) -> Path:
        path = self.sources.get(stage)
        if path is None:
            raise ValueError(f"production stage '{stage}' requires sources.{stage}")
        if not path.is_file():
            raise FileNotFoundError(f"configured {stage} source does not exist: {path}")
        return path

    def stage_osm(self, root: Path) -> dict:
        source = self._required_source("osm")
        result = rasterize_osm(
            source,
            self.grid_spec,
            int(self.config.get("sources_epsg", {}).get("osm", 4326)),
        )
        buildings = result.pop("buildings")
        roads = result.pop("roads")
        artifact = (root / "osm.npz").resolve()
        np.savez_compressed(artifact, **result)
        buildings_path = (self.out / "buildings.geojson").resolve()
        roads_path = (self.out / "roads.geojson").resolve()
        _json(buildings_path, {"type": "FeatureCollection", "features": buildings})
        _json(roads_path, {"type": "FeatureCollection", "features": roads})
        return {
            "artifact": str(artifact),
            "buildings": str(buildings_path),
            "roads": str(roads_path),
            "building_count": len(buildings),
        }

    def stage_landcover(self, root: Path) -> dict:
        source = self._required_source("landcover")
        with np.load(_artifact(self.cache.latest("osm"))) as osm:
            building_mask = osm["building_id"] >= 0
        bands = load_landcover(
            source,
            self.grid_spec,
            self.config.get("landcover", {}).get("bands"),
        )
        result = classify(bands["ndvi"], bands["ndwi"], building_mask)
        artifact = (root / "landcover.npz").resolve()
        np.savez_compressed(artifact, **result)
        return {"artifact": str(artifact)}

    def stage_thermal(self, root: Path) -> dict:
        result = load_thermal(self._required_source("thermal"))
        artifact = (root / "thermal.npz").resolve()
        np.savez_compressed(artifact, **result)
        return {
            "artifact": str(artifact),
            "cloud_pct": float(result["cloud_pct"]),
            "st_qa_mean_k": float(result["st_qa_mean_k"]),
        }

    def stage_weather(self, root: Path) -> dict:
        result = load_weather(self._required_source("weather"), self.config)
        artifact = (root / "weather.json").resolve()
        _json(artifact, result)
        return {"artifact": str(artifact)}

    def stage_population(self, root: Path) -> dict:
        with np.load(_artifact(self.cache.latest("osm"))) as osm:
            proxy = build_population_proxy(
                osm["poi_density"],
                osm["way_density"],
                osm["floor_occupancy"],
                float(self.config["population"]["ward_population"]),
                float(self.config["population"].get("outdoor_exposure_share", 0.10)),
            )
        declared = self.sources.get("population")
        if declared:
            with np.load(self._required_source("population")) as supplied:
                if "population" not in supplied:
                    raise ValueError("population source must contain a population array")
                population = np.asarray(supplied["population"], dtype=np.float32)
                if population.shape != self.grid_spec.shape:
                    raise ValueError("supplied population shape does not match the target grid")
                expected = float(proxy["calibration_total"])
                if population.sum() <= 0:
                    raise ValueError("supplied population total must be positive")
                proxy["population"] = population * (expected / population.sum())
        artifact = (root / "population.npz").resolve()
        np.savez_compressed(artifact, **proxy)
        return {"artifact": str(artifact), "calibration_total": proxy["calibration_total"]}

    def _assemble_grid(self) -> tuple[Grid, Weather, dict, dict]:
        with (
            np.load(_artifact(self.cache.latest("osm"))) as osm,
            np.load(_artifact(self.cache.latest("landcover"))) as cover,
            np.load(_artifact(self.cache.latest("population"))) as population,
        ):
            land = osm["land_class"].astype(np.int32)
            open_cells = land == 0
            land = np.where(open_cells & cover["water"], 4, land)
            land = np.where(open_cells & ~cover["water"] & (cover["canopy_frac"] > 0.5), 5, land)
            land = np.where(open_cells & ~cover["water"] & (cover["f_veg"] < 0.01), 7, land)
            albedo = np.take(np.asarray([0.22, 0.12, 0.20, 0.15, 0.06, 0.18, 0.10, 0.25]), land)
            emissivity = np.take(np.asarray([0.95, 0.94, 0.94, 0.92, 0.96, 0.97, 0.94, 0.95]), land)
            admittance = np.take(
                np.asarray([1100, 1800, 1400, 1600, 500, 650, 1800, 1000], dtype=float),
                land,
            )
            height = osm["height"].astype(np.float64)
            sky_ground = sky_view_factor(height, self.grid_spec.cell_size_m, observer_m=0.0)
            sky_ped = sky_view_factor(height, self.grid_spec.cell_size_m, observer_m=1.5)
            canopy = np.where(land == 5, cover["canopy_frac"], 0.0)
            f_veg = np.where(np.isin(land, [0, 5]), cover["f_veg"], 0.0)
            porosity = np.where(land == 3, 0.02, np.where(land == 5, 0.85, 1.0))
            use_names = np.take(
                np.asarray(["unknown", "residential", "commercial", "retail", "industrial"]),
                osm["use_class"],
            )
            q_anth = anthropogenic_heat(
                osm["road_length_m"],
                osm["class_flow"],
                osm["floor_area_m2"],
                use_names,
                self.grid_spec.cell_size_m**2,
            )
            grid = Grid(
                self.grid_spec.width,
                self.grid_spec.height,
                self.grid_spec.cell_size_m,
                land.ravel(),
                albedo.ravel(),
                emissivity.ravel(),
                admittance.ravel(),
                height.ravel(),
                sky_ground.ravel(),
                sky_ped.ravel(),
                canopy.ravel(),
                porosity.ravel(),
                f_veg.ravel(),
                population["population"].astype(np.float64).ravel(),
                q_anth.ravel(),
                osm["road_class"].astype(np.int32).ravel(),
                osm["building_id"].astype(np.int32).ravel(),
                osm["height_inferred"].astype(bool).ravel(),
                np.full(land.size, float(self.config.get("duration_h", 1.0))),
            )
            grid.validate()
            population_meta = {
                "ward_population": float(self.config["population"]["ward_population"]),
                "outdoor_exposure_share": float(
                    self.config["population"].get("outdoor_exposure_share", 0.10)
                ),
                "population_source": self.config["population"].get("source", "declared config"),
            }
        weather_payload = json.loads(
            _artifact(self.cache.latest("weather")).read_text(encoding="utf-8")
        )
        weather = Weather(
            t_air_k=float(weather_payload["t_air_k"]),
            rh_pct=float(weather_payload["rh_pct"]),
            wind_ms=float(weather_payload["wind_ms"]),
            wind_dir_deg=float(weather_payload["wind_dir_deg"]),
            sw_direct_wm2=float(weather_payload["sw_direct_wm2"]),
            sw_diffuse_wm2=float(weather_payload["sw_diffuse_wm2"]),
            wind_measurement_height_m=float(weather_payload["wind_measurement_height_m"]),
            solar_zenith_deg=float(weather_payload["solar_zenith_deg"]),
            solar_azimuth_deg=float(weather_payload["solar_azimuth_deg"]),
        )
        return grid, weather, weather_payload, population_meta

    def stage_solve(self, root: Path) -> dict:
        grid, weather, weather_payload, population_meta = self._assemble_grid()
        with np.load(_artifact(self.cache.latest("thermal"))) as thermal:
            calibration, metrics, modelled_thermal, residual = fit_calibration(
                grid,
                weather,
                thermal["surface_k"],
                thermal["valid"],
                float(thermal["cell_size_m"]),
                seed=int(self.config.get("seed", 42)),
                max_nfev=int(self.config.get("calibration", {}).get("max_nfev", 18)),
            )
            thermal_meta = {
                "cloud_pct_over_block": float(thermal["cloud_pct"]),
                "st_qa_mean_k": float(thermal["st_qa_mean_k"]),
            }
        simulator = Simulator(grid, weather, calibration)
        baseline = simulator.baseline
        grid_fields = {
            "land_class": grid.land_class,
            "albedo": grid.albedo,
            "emissivity": grid.emissivity,
            "admittance": grid.admittance,
            "height": grid.building_height_m,
            "sky_view_ground": grid.sky_view_ground,
            "sky_view_ped": grid.sky_view_ped,
            "canopy_frac": grid.canopy_frac,
            "porosity": grid.porosity,
            "f_veg": grid.f_veg,
            "population": grid.population,
            "q_anth": grid.q_anth_wm2,
            "road_class": grid.road_class,
            "building_id": grid.building_id,
            "height_inferred": grid.height_inferred,
        }
        if tuple(grid_fields) != GRID_FIELDS:
            raise RuntimeError("production grid fields are out of contract order")
        block_hash = block_id_hash(self.config["block_id"])
        scene_epoch = int(parse_scene_datetime(self.config["datetime"]).astimezone(UTC).timestamp())
        write_grid(
            self.out / "grid.bin",
            header=GridHeader(
                grid.width,
                grid.height,
                grid.cell_size_m,
                self.grid_spec.epsg,
                self.grid_spec.origin_east,
                self.grid_spec.origin_north,
                scene_epoch,
                block_hash,
            ),
            fields=grid_fields,
        )
        baseline_payload = {
            "block_id": self.config["block_id"],
            "grid": {"w": grid.width, "h": grid.height, "cell_size_m": grid.cell_size_m},
            "fields": {
                "surface_k": baseline.t_surface_k.round(4).tolist(),
                "air_k": baseline.t_air_k.round(4).tolist(),
                "mrt_k": baseline.mrt_k.round(4).tolist(),
                "utci_k": baseline.utci_k.round(4).tolist(),
                "population": grid.population.round(4).tolist(),
                "land_class": grid.land_class.tolist(),
                "fingerprints": baseline.fingerprints.round(5).reshape(-1).tolist(),
            },
            "summary": {
                "exposure_person_k_h": baseline.total_exposure,
                "surface_min_k": float(baseline.t_surface_k.min()),
                "surface_max_k": float(baseline.t_surface_k.max()),
            },
        }
        _json(self.out / "baseline.json", baseline_payload)
        np.savez_compressed(
            root / "solver_state.npz",
            **grid_fields,
            duration_h=grid.duration_h,
            modelled_thermal=modelled_thermal,
            residual=residual,
        )
        _json(root / "weather.json", weather_payload)
        _json(root / "calibration.json", {**asdict(calibration), "validation": metrics})
        inferred = grid.height_inferred & (grid.building_id >= 0)
        building = grid.building_id >= 0
        inferred_pct = 100 * inferred.sum() / max(building.sum(), 1)
        if inferred_pct > 60:
            raise ValueError(f"inferred building-height area is {inferred_pct:.1f}% (>60%)")
        meta = {
            "block_id": self.config["block_id"],
            "spec_version": "1.1",
            "kernel_version": 1,
            "synthetic": False,
            "evidence_eligible": bool(
                metrics["mae_k"] < 2.5 and metrics["top_decile_spearman"] > 0.70
            ),
            "bbox_wgs84": self.config["bbox_wgs84"],
            "epsg_working": self.grid_spec.epsg,
            "grid": {"w": grid.width, "h": grid.height, "cell_size_m": grid.cell_size_m},
            "scene": {
                "landsat_id": self.config["scene"],
                "datetime_utc": parse_scene_datetime(self.config["datetime"])
                .astimezone(UTC)
                .isoformat()
                .replace("+00:00", "Z"),
                "timezone": self.config.get("timezone", "UTC"),
                **thermal_meta,
            },
            "weather": weather_payload,
            "calibration": {**asdict(calibration), **metrics},
            "assumptions": {
                **population_meta,
                "anthropogenic_heat": "PROXY - invented coefficients, see plan.md section 11.6",
            },
            "provenance": {
                "building_height_inferred_area_pct": inferred_pct,
                "sources": {
                    name: {"path": str(path), "sha256": sha256(path)}
                    for name, path in self.sources.items()
                },
            },
        }
        _json(self.out / "meta.json", meta)
        self._preview(grid, baseline.t_surface_k)
        return {
            "artifact": str((root / "solver_state.npz").resolve()),
            "weather": str((root / "weather.json").resolve()),
            "calibration": str((root / "calibration.json").resolve()),
            "validation": metrics,
        }

    def _load_solved(self) -> tuple[Grid, Weather, Calibration]:
        result = self.cache.latest("solve")
        with np.load(_artifact(result)) as values:
            grid = Grid(
                self.grid_spec.width,
                self.grid_spec.height,
                self.grid_spec.cell_size_m,
                values["land_class"].astype(np.int32),
                values["albedo"],
                values["emissivity"],
                values["admittance"],
                values["height"],
                values["sky_view_ground"],
                values["sky_view_ped"],
                values["canopy_frac"],
                values["porosity"],
                values["f_veg"],
                values["population"],
                values["q_anth"],
                values["road_class"].astype(np.int32),
                values["building_id"].astype(np.int32),
                values["height_inferred"].astype(bool),
                values["duration_h"],
            )
        weather_values = json.loads(Path(result["weather"]).read_text(encoding="utf-8"))
        weather = Weather(
            **{
                name: weather_values[name]
                for name in (
                    "t_air_k",
                    "rh_pct",
                    "wind_ms",
                    "wind_dir_deg",
                    "sw_direct_wm2",
                    "sw_diffuse_wm2",
                    "wind_measurement_height_m",
                    "solar_zenith_deg",
                    "solar_azimuth_deg",
                )
            }
        )
        fitted = json.loads(Path(result["calibration"]).read_text(encoding="utf-8"))
        calibration = Calibration(fitted["kappa_h"], fitted["tau_v"], fitted["beta_soil"])
        return grid, weather, calibration

    def stage_kernels(self, root: Path) -> dict:
        grid, weather, calibration = self._load_solved()
        recorded_direction = int(round(weather.wind_dir_deg)) % 360
        directions = tuple((recorded_direction + delta) % 360 for delta in (-30, -15, 0, 15, 30))
        response_sets = []
        recorded_bundle = None
        for direction in directions:
            simulator = Simulator(
                grid, replace(weather, wind_dir_deg=float(direction)), calibration
            )
            bundle = build_kernels(simulator)
            target = self.out / "uq" / f"wind-{direction}"
            write_kernel_bundle(
                target,
                bundle,
                block_id_hash(self.config["block_id"]),
                direction,
                include_legality=False,
            )
            response_sets.append(
                {
                    "wind_dir_deg": direction,
                    "path": f"uq/wind-{direction}",
                    **{
                        name: {
                            "url": (
                                f"/blocks/{self.config['block_id']}/uq/wind-{direction}/{name}.bin"
                            ),
                            "bytes": (target / f"{name}.bin").stat().st_size,
                            "sha256": sha256(target / f"{name}.bin"),
                        }
                        for name in ("kernels", "source", "exposure", "vent")
                    },
                }
            )
            if direction == recorded_direction:
                recorded_bundle = bundle
        if recorded_bundle is None:
            raise RuntimeError("recorded wind direction is missing from UQ sets")
        recorded_root = self.out / "uq" / f"wind-{recorded_direction}"
        for name in ("kernels.bin", "source.bin", "exposure.bin", "vent.bin"):
            shutil.copyfile(recorded_root / name, self.out / name)
        write_legality(
            self.out / "legality.bin",
            np.isfinite(recorded_bundle.source),
            grid.width,
            grid.height,
            block_id_hash(self.config["block_id"]),
        )
        meta_path = self.out / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        captured = np.asarray([patch.captured for patch in recorded_bundle.patches.values()])
        meta["kernels"] = {
            "n_patches": len(recorded_bundle.patches),
            "min_captured": float(captured.min()),
            "mean_captured": float(captured.mean()),
            "wind_dirs_deg": list(directions),
        }
        _json(meta_path, meta)
        self._record_optimizer(recorded_bundle, grid, weather, calibration)
        assets = {}
        for name in (
            "grid.bin",
            "kernels.bin",
            "source.bin",
            "exposure.bin",
            "vent.bin",
            "legality.bin",
            "baseline.json",
            "meta.json",
            "buildings.geojson",
            "roads.geojson",
            "preview.png",
            "recorded_run.json",
        ):
            path = self.out / name
            assets[name.rsplit(".", 1)[0]] = {
                "url": f"/blocks/{self.config['block_id']}/{name}",
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
        manifest = {
            "block_id": self.config["block_id"],
            "kernel_version": 1,
            "grid": {"w": grid.width, "h": grid.height, "cell_size_m": grid.cell_size_m},
            "assets": assets,
            "tools": [
                {
                    "id": tool.id,
                    "label": {
                        "tree": "Tree",
                        "water": "Water",
                        "roof": "Cool roof",
                        "pavement": "Cool pavement",
                        "green": "Green infrastructure",
                    }[tool.id],
                    "cost_paise": tool.cost_paise,
                    "water_lpd": tool.water_lpd,
                    "land_m2": tool.land_m2,
                    "min_cells": tool.min_cells,
                    "brush": "building"
                    if tool.id == "roof"
                    else "area"
                    if tool.min_cells > 1
                    else "point",
                    "sprite_index": {
                        "tree": 0,
                        "water": 1,
                        "roof": 2,
                        "pavement": 3,
                        "green": 4,
                    }[tool.id],
                    "porosity_delta": tool.porosity_factor - 1.0,
                }
                for tool in TOOLS.values()
            ],
            "defaults": self.config.get(
                "defaults",
                {"budget_paise": 300_000_000, "water_lpd": 8_000, "land_m2": 1_500},
            ),
            "meta_url": f"/blocks/{self.config['block_id']}/meta.json",
            "background_url": f"/blocks/{self.config['block_id']}/preview.png",
            "sprite_sheet_url": self.config.get("sprite_sheet_url", "/assets/interventions.png"),
            "uncertainty": {"wind_sets": response_sets},
        }
        _json(self.out / "manifest.json", manifest)
        return {
            "artifact": str((self.out / "manifest.json").resolve()),
            "wind_directions": list(directions),
        }

    def _record_optimizer(
        self, bundle, grid: Grid, weather: Weather, calibration: Calibration
    ) -> None:
        settings = self.config.get("recorded_run", {})
        simulator = Simulator(grid, weather, calibration)
        result = optimize(
            bundle,
            simulator,
            self.config.get(
                "defaults",
                {"budget_paise": 300_000_000, "water_lpd": 8_000, "land_m2": 1_500},
            ),
            population_size=int(settings.get("population", 120)),
            generations=int(settings.get("generations", 80)),
            seed=int(settings.get("seed", self.config.get("seed", 42))),
        )
        payload = {
            "block_id": self.config["block_id"],
            "seed": result.seed,
            "generations": result.generations,
            "objective_scaling": result.objective_scaling,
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
                for name, candidate in result.plans.items()
            },
        }
        _json(self.out / "recorded_run.json", payload)

    def _preview(self, grid: Grid, surface_k: np.ndarray) -> None:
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
            dtype=np.float64,
        )
        image = palette[grid.land_class].reshape(grid.height, grid.width, 3)
        thermal = surface_k.reshape(grid.height, grid.width)
        normalized = (thermal - thermal.min()) / max(float(np.ptp(thermal)), 1e-9)
        heat = np.stack(
            [255 * normalized, 60 * (1 - normalized), np.zeros_like(normalized)], axis=-1
        )
        blended = np.clip(0.65 * image + 0.35 * heat, 0, 255).astype(np.uint8)
        Image.fromarray(blended).resize((grid.width * 4, grid.height * 4)).save(
            self.out / "preview.png"
        )
