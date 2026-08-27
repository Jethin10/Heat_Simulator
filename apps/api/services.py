from __future__ import annotations

import base64
import csv
import io
import json
import os
import threading
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

import numpy as np

from apps.api.errors import ApiError
from apps.api.schemas import InterventionModel
from pipeline.pack import read_grid, read_kernels, read_response
from simulation.grid import Calibration, Grid, Weather
from simulation.interventions import TOOLS, Intervention, resource_totals
from simulation.kernels import KernelBundle, KernelPatch
from simulation.simulator import Simulator


def blocks_root() -> Path:
    configured = os.getenv("HEATRX_BLOCKS_ROOT")
    return (
        Path(configured).expanduser().resolve()
        if configured
        else (Path(__file__).parents[1] / "web" / "public" / "blocks").resolve()
    )


def block_path(block_id: str) -> Path:
    allowed = "abcdefghijklmnopqrstuvwxyz0123456789-_"
    if not block_id or any(character not in allowed for character in block_id.lower()):
        raise ApiError(400, "ERR_INVALID_BLOCK_ID", "Invalid block identifier.")
    path = (blocks_root() / block_id).resolve()
    if blocks_root() not in path.parents or not path.is_dir():
        raise ApiError(404, "ERR_BLOCK_NOT_FOUND", f"Block '{block_id}' was not found.")
    return path


def manifest(block_id: str) -> dict:
    path = block_path(block_id) / "manifest.json"
    if not path.is_file():
        raise ApiError(404, "ERR_BLOCK_NOT_FOUND", f"Block '{block_id}' has no manifest.")
    return json.loads(path.read_text(encoding="utf-8"))


def block_meta(block_id: str) -> dict:
    path = block_path(block_id) / "meta.json"
    if not path.is_file():
        raise ApiError(500, "ERR_BUNDLE_IDENTITY", f"Block '{block_id}' has no meta.json.")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def simulator_for(block_id: str) -> Simulator:
    metadata = manifest(block_id)
    provenance = block_meta(block_id)
    header, fields = read_grid(block_path(block_id) / "grid.bin")
    count = header.width * header.height
    grid = Grid(
        width=header.width,
        height=header.height,
        cell_size_m=header.cell_size_m,
        land_class=fields["land_class"].astype(np.int32),
        albedo=fields["albedo"],
        emissivity=fields["emissivity"],
        admittance=fields["admittance"],
        building_height_m=fields["height"],
        sky_view_ground=fields["sky_view_ground"],
        sky_view_ped=fields["sky_view_ped"],
        canopy_frac=fields["canopy_frac"],
        porosity=np.clip(fields["porosity"], 0.02, 1.0),
        f_veg=fields["f_veg"],
        population=fields["population"],
        q_anth_wm2=fields["q_anth"],
        road_class=fields["road_class"].astype(np.int32),
        building_id=fields["building_id"].astype(np.int32),
        height_inferred=fields["height_inferred"].astype(bool),
        duration_h=np.full(count, float(metadata.get("duration_h", 1.0))),
    )
    weather_values = provenance.get("weather", {})
    weather = Weather(
        t_air_k=float(weather_values.get("t_air_k", 304.0)),
        rh_pct=float(weather_values.get("rh_pct", 58.0)),
        wind_ms=float(weather_values.get("wind_ms", 2.4)),
        wind_dir_deg=float(weather_values.get("wind_dir_deg", 270.0)),
        sw_direct_wm2=float(weather_values.get("sw_direct_wm2", 680.0)),
        sw_diffuse_wm2=float(weather_values.get("sw_diffuse_wm2", 170.0)),
        wind_measurement_height_m=float(weather_values.get("wind_measurement_height_m", 10.0)),
        solar_zenith_deg=float(weather_values.get("solar_zenith_deg", 25.0)),
        solar_azimuth_deg=float(weather_values.get("solar_azimuth_deg", 255.0)),
    )
    calibration_values = provenance.get("calibration", {})
    calibration = Calibration(
        kappa_h=float(calibration_values.get("kappa_h", 4.0)),
        tau_v=float(calibration_values.get("tau_v", 900.0)),
        beta_soil=float(calibration_values.get("beta_soil", 0.45)),
    )
    return Simulator(grid, weather, calibration)


_kernel_lock = threading.Lock()
_kernels: dict[str, KernelBundle] = {}
_uq_kernels: dict[str, tuple[KernelBundle, ...]] = {}


def kernels_for(block_id: str) -> KernelBundle:
    with _kernel_lock:
        if block_id not in _kernels:
            root = block_path(block_id)
            packed = read_kernels(root / "kernels.bin")
            source = read_response(root / "source.bin", b"HRXS")
            exposure = read_response(root / "exposure.bin", b"HRXE")
            vent = read_response(root / "vent.bin", b"HRXV")
            identity = (packed["width"], packed["height"], packed["hash"], packed["wind_dir"])
            if any(
                (item["width"], item["height"], item["hash"], item["wind_dir"]) != identity
                for item in (source, exposure, vent)
            ):
                raise ApiError(500, "ERR_BUNDLE_IDENTITY", "Packed response assets disagree.")
            patches = {
                int(cell): KernelPatch(
                    int(cell), int(x0), int(y0), int(width), int(height), values, 0.97
                )
                for cell, x0, y0, width, height, values in packed["patches"]
            }
            _kernels[block_id] = KernelBundle(
                packed["width"],
                packed["height"],
                patches,
                source["values"].astype(np.float64),
                exposure["values"].astype(np.float64),
                vent["values"].astype(np.float64),
                source["tools"],
            )
        return _kernels[block_id]


def uq_kernels_for(block_id: str) -> tuple[KernelBundle, ...]:
    with _kernel_lock:
        if block_id in _uq_kernels:
            return _uq_kernels[block_id]
        sets = manifest(block_id).get("uncertainty", {}).get("wind_sets", [])
        if len(sets) != 5:
            raise ApiError(
                500, "ERR_UQ_BUNDLE_INCOMPLETE", "Block must contain five wind response sets."
            )
        bundles = []
        for item in sets:
            root = block_path(block_id) / item["path"]
            packed = read_kernels(root / "kernels.bin")
            source = read_response(root / "source.bin", b"HRXS")
            exposure = read_response(root / "exposure.bin", b"HRXE")
            vent = read_response(root / "vent.bin", b"HRXV")
            identity = (packed["width"], packed["height"], packed["hash"], packed["wind_dir"])
            if any(
                (response["width"], response["height"], response["hash"], response["wind_dir"])
                != identity
                for response in (source, exposure, vent)
            ):
                raise ApiError(500, "ERR_BUNDLE_IDENTITY", "Packed UQ assets disagree.")
            patches = {
                int(cell): KernelPatch(
                    int(cell), int(x0), int(y0), int(width), int(height), values, 0.97
                )
                for cell, x0, y0, width, height, values in packed["patches"]
            }
            bundles.append(
                KernelBundle(
                    packed["width"],
                    packed["height"],
                    patches,
                    source["values"].astype(np.float64),
                    exposure["values"].astype(np.float64),
                    vent["values"].astype(np.float64),
                    source["tools"],
                )
            )
        _uq_kernels[block_id] = tuple(bundles)
        return _uq_kernels[block_id]


def to_interventions(items: Iterable[InterventionModel]) -> tuple[Intervention, ...]:
    return tuple(
        Intervention(item.tool, tuple(item.cells), item.magnitude, item.building_id)
        for item in items
    )


def validate_constraints(portfolio: tuple[Intervention, ...], constraints: dict[str, int]) -> None:
    totals = resource_totals(portfolio)
    limits = {
        "cost_paise": constraints["budget_paise"],
        "water_lpd": constraints["water_lpd"],
        "land_m2": constraints["land_m2"],
    }
    for key, suffix in (("cost_paise", "BUDGET"), ("water_lpd", "WATER"), ("land_m2", "LAND")):
        if totals[key] > limits[key]:
            raise ApiError(
                400,
                f"ERR_OVER_{suffix}",
                f"Portfolio exceeds the {key} constraint.",
                {key: totals[key], f"max_{key}": limits[key]},
            )


def encode_temperature(values: np.ndarray) -> dict[str, str | float]:
    scale, offset = 0.01, 273.15
    raw = np.rint((values - offset) / scale).astype("<i2")
    return {
        "encoding": "int16",
        "scale": scale,
        "offset": offset,
        "b64": base64.b64encode(raw.tobytes()).decode("ascii"),
    }


def encode_float(values: np.ndarray) -> dict[str, str]:
    return {
        "encoding": "float32",
        "b64": base64.b64encode(values.astype("<f4").tobytes()).decode("ascii"),
    }


def export_data_url(
    block_id: str,
    portfolio: tuple[Intervention, ...],
    format_name: str,
    include: tuple[str, ...] = ("plan", "justifications", "methods"),
) -> tuple[str, str]:
    rows = [
        {
            "tool": item.tool,
            "cells": ";".join(map(str, item.cells)),
            "magnitude": item.magnitude,
            "cost_paise": TOOLS[item.tool].cost_paise,
        }
        for item in portfolio
    ]
    if format_name == "csv":
        stream = io.StringIO()
        writer = csv.DictWriter(
            stream, fieldnames=list(rows[0]) if rows else ["tool", "cells", "magnitude"]
        )
        writer.writeheader()
        writer.writerows(rows)
        content, mime = stream.getvalue().encode(), "text/csv"
    elif format_name == "geojson":
        grid = simulator_for(block_id).grid
        features = []
        for item in portfolio:
            for cell in item.cells:
                x, y = cell % grid.width, cell // grid.width
                features.append(
                    {
                        "type": "Feature",
                        "geometry": {
                            "type": "Point",
                            "coordinates": [
                                (x + 0.5) * grid.cell_size_m,
                                -(y + 0.5) * grid.cell_size_m,
                            ],
                        },
                        "properties": {
                            "tool": item.tool,
                            "cell": cell,
                            "magnitude": item.magnitude,
                        },
                    }
                )
        content, mime = (
            json.dumps({"type": "FeatureCollection", "features": features}).encode(),
            "application/geo+json",
        )
    else:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen.canvas import Canvas

        stream = io.BytesIO()
        document = Canvas(stream, pagesize=A4, pageCompression=1)
        _page_width, page_height = A4
        y = page_height - 54

        def line(value: str, size: int = 9, leading: int = 13) -> None:
            nonlocal y
            if y < 54:
                document.showPage()
                y = page_height - 54
            document.setFont("Helvetica", size)
            document.drawString(54, y, value[:110])
            y -= leading

        document.setTitle(f"HeatRx implementation plan - {block_id}")
        line("HeatRx implementation plan", 18, 24)
        line(f"Block: {block_id}", 11, 18)
        totals = resource_totals(portfolio)
        line(
            f"Portfolio: {len(portfolio)} units | Cost: INR {totals['cost_paise'] / 100:,.0f} | "
            f"Water: {totals['water_lpd']:,} L/day | Land: {totals['land_m2']:,} m2"
        )
        if "plan" in include:
            line("Implementation schedule", 12, 18)
            for index, item in enumerate(portfolio, 1):
                line(
                    f"{index}. {TOOLS[item.tool].id.title()} - cells "
                    f"{', '.join(map(str, item.cells[:12]))}"
                )
        if "justifications" in include:
            justifications = {
                "tree": "Shade and evapotranspiration cooling; verify underground services.",
                "water": (
                    "Evaporative cooling; confirm water supply, drainage and hygiene controls."
                ),
                "roof": "Raises roof albedo; inspect waterproofing and structural compatibility.",
                "pavement": (
                    "Lowers surface absorption; check pedestrian radiant-exposure tradeoff."
                ),
                "green": (
                    "Adds evapotranspiration and permeable cover; define irrigation maintenance."
                ),
            }
            line("Design justifications", 12, 18)
            for tool in sorted({item.tool for item in portfolio}):
                line(f"{tool.title()}: {justifications[tool]}")
        if "validation" in include:
            line("Validation status", 12, 18)
            line("Results are screening estimates. Use block meta.json for calibration provenance.")
        if "methods" in include:
            line("Methods and limitations", 12, 18)
            line(
                "Reduced-order radiation, surface energy balance, porous-flow and sparse air solve."
            )
            line("Not CFD or construction drawings; verify dimensions, utilities and permits.")
        document.save()
        content, mime = stream.getvalue(), "application/pdf"
    return f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}", mime
