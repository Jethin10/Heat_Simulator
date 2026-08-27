"""Acquire a reproducible local evidence packet for a HeatRx production build.

This command is deliberately separate from ``pipeline.build``. Network access is
allowed while preparing a block, never in the API or demonstration runtime.
"""

from __future__ import annotations

import argparse
import json
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from pipeline.spec import GridSpec
from pipeline.thermal import landsat_valid_mask

PC_STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
OVERPASS_ENDPOINTS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
NASA_POWER = "https://power.larc.nasa.gov/api/temporal/hourly/point"
OSM_MAP = "https://api.openstreetmap.org/api/0.6/map"


def _clients():
    try:
        import planetary_computer
        import pystac_client
        import requests
    except ImportError as error:  # pragma: no cover - exercised by CLI installations
        raise RuntimeError(
            'Evidence acquisition requires: pip install -e ".[acquisition]"'
        ) from error
    catalog = pystac_client.Client.open(PC_STAC, modifier=planetary_computer.sign_inplace)
    return catalog, requests


def _request(requests, method: str, url: str, *, attempts: int = 4, **kwargs):
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            response = requests.request(method, url, timeout=(20, 180), **kwargs)
            response.raise_for_status()
            return response
        except requests.RequestException as error:
            last_error = error
            if attempt == attempts - 1:
                break
    raise RuntimeError(f"evidence request failed after {attempts} attempts: {url}") from last_error


def _osm_xml_payload(content: bytes) -> dict:
    root = ET.fromstring(content)
    nodes = {
        int(node.attrib["id"]): (float(node.attrib["lon"]), float(node.attrib["lat"]))
        for node in root.findall("node")
    }
    elements = []
    for way in root.findall("way"):
        tags = {tag.attrib["k"]: tag.attrib["v"] for tag in way.findall("tag")}
        if not (
            tags.get("building")
            or tags.get("highway")
            or tags.get("natural") == "water"
            or tags.get("amenity") == "parking"
        ):
            continue
        geometry = [
            {"lon": nodes[ref][0], "lat": nodes[ref][1]}
            for child in way.findall("nd")
            if (ref := int(child.attrib["ref"])) in nodes
        ]
        elements.append(
            {"type": "way", "id": int(way.attrib["id"]), "tags": tags, "geometry": geometry}
        )
    for node in root.findall("node"):
        tags = {tag.attrib["k"]: tag.attrib["v"] for tag in node.findall("tag")}
        if tags.get("amenity") or tags.get("shop"):
            elements.append(
                {
                    "type": "node",
                    "id": int(node.attrib["id"]),
                    "tags": tags,
                    "geometry": [
                        {"lon": float(node.attrib["lon"]), "lat": float(node.attrib["lat"])}
                    ],
                }
            )
    return {"version": 0.6, "generator": "HeatRx OSM XML fallback", "elements": elements}


def acquire_osm(requests, bbox: list[float], destination: Path) -> None:
    west, south, east, north = bbox
    query = f"""
    [out:json][timeout:120];
    (
      way[building]({south},{west},{north},{east});
      way[highway]({south},{west},{north},{east});
      way[natural=water]({south},{west},{north},{east});
      way[amenity=parking]({south},{west},{north},{east});
      node[amenity]({south},{west},{north},{east});
      node[shop]({south},{west},{north},{east});
    );
    out geom;
    """
    failures = []
    payload = None
    try:
        payload = _osm_xml_payload(
            _request(
                requests,
                "GET",
                OSM_MAP,
                attempts=2,
                params={"bbox": ",".join(map(str, bbox))},
            ).content
        )
    except RuntimeError as error:
        failures.append(str(error))
    if payload is None:
        for endpoint in OVERPASS_ENDPOINTS:
            try:
                payload = _request(
                    requests,
                    "POST",
                    endpoint,
                    attempts=1,
                    data={"data": query},
                ).json()
                break
            except RuntimeError as error:
                failures.append(str(error))
    if payload is None:
        raise RuntimeError("all OSM providers failed: " + "; ".join(failures))
    if not payload.get("elements"):
        raise ValueError("Overpass returned no usable features for the block")
    destination.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")


def _search(catalog, collection: str, bbox: list[float], date_range: str, limit: int = 20):
    items = list(
        catalog.search(
            collections=[collection],
            bbox=bbox,
            datetime=date_range,
            query={"eo:cloud_cover": {"lt": 20}},
            max_items=limit,
        ).items()
    )
    return sorted(
        items,
        key=lambda item: (
            float(item.properties.get("eo:cloud_cover", 100.0)),
            str(item.datetime),
        ),
    )


def _asset_key(item, candidates: tuple[str, ...]) -> str:
    for key in candidates:
        if key in item.assets:
            return key
    raise KeyError(f"{item.id} lacks required asset; tried {', '.join(candidates)}")


def _band_scale(asset) -> tuple[float, float]:
    bands = asset.extra_fields.get("raster:bands", [])
    band = bands[0] if bands else {}
    return float(band.get("scale", 1.0)), float(band.get("offset", 0.0))


def _read_to_grid(asset, spec: GridSpec, *, categorical: bool = False) -> np.ndarray:
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.warp import reproject

    destination = np.empty(spec.shape, dtype=np.float64)
    with rasterio.open(asset.href) as source:
        reproject(
            source=rasterio.band(source, 1),
            destination=destination,
            src_transform=source.transform,
            src_crs=source.crs,
            dst_transform=spec.transform,
            dst_crs=f"EPSG:{spec.epsg}",
            resampling=Resampling.nearest if categorical else Resampling.bilinear,
            dst_nodata=np.nan,
        )
    scale, offset = _band_scale(asset)
    return destination if categorical else destination * scale + offset


def _read_native_window(asset, bbox: list[float], *, categorical: bool = False) -> np.ndarray:
    import rasterio
    from rasterio.warp import transform_bounds
    from rasterio.windows import from_bounds

    with rasterio.open(asset.href) as source:
        nodata = source.nodata
        bounds = transform_bounds("EPSG:4326", source.crs, *bbox, densify_pts=21)
        window = from_bounds(*bounds, transform=source.transform).round_offsets().round_lengths()
        values = source.read(1, window=window, boundless=True, fill_value=source.nodata)
    values = values.astype(np.float64)
    if nodata is not None:
        values[values == nodata] = np.nan
    scale, offset = _band_scale(asset)
    return values if categorical else values * scale + offset


def acquire_satellite(catalog, config: dict, evidence: Path) -> dict[str, Any]:
    bbox = config["bbox_wgs84"]
    date_range = config.get("acquisition", {}).get("date_range", "2025-03-01/2026-06-30")
    hot_months = set(config.get("acquisition", {}).get("hot_months", [3, 4, 5]))
    landsat = [
        item
        for item in _search(catalog, "landsat-c2-l2", bbox, date_range, limit=60)
        if item.datetime and item.datetime.month in hot_months
    ]
    accepted: list[tuple[Any, np.ndarray, np.ndarray, np.ndarray, dict[str, float]]] = []
    rejected: list[dict[str, Any]] = []
    for item in landsat:
        st_qa = _read_native_window(
            item.assets[_asset_key(item, ("st_qa", "ST_QA", "qa"))], bbox
        )
        qa_coverage = float(np.mean(np.isfinite(st_qa) & (st_qa < 2.0)))
        if qa_coverage < 0.90:
            rejected.append(
                {"scene": item.id, "reason": "ST_QA", "st_qa_under_2_fraction": qa_coverage}
            )
            continue
        thermal = _read_native_window(
            item.assets[_asset_key(item, ("lwir11", "ST_B10", "st_b10"))], bbox
        )
        qa_pixel = np.nan_to_num(
            _read_native_window(
                item.assets[_asset_key(item, ("qa_pixel", "QA_PIXEL"))],
                bbox,
                categorical=True,
            ),
            nan=1.0,
        ).astype(np.uint16)
        if thermal.shape != qa_pixel.shape or thermal.shape != st_qa.shape:
            rejected.append({"scene": item.id, "reason": "misaligned thermal/QA assets"})
            continue
        valid = landsat_valid_mask(qa_pixel, st_qa)
        metrics = {
            "invalid_cloud_pct": float(100.0 * (1.0 - valid.mean())),
            "st_qa_under_2_fraction": qa_coverage,
        }
        if metrics["invalid_cloud_pct"] < 5.0 and metrics["st_qa_under_2_fraction"] >= 0.90:
            accepted.append((item, thermal, qa_pixel, st_qa, metrics))
            if len(accepted) == 3:
                break
        else:
            rejected.append({"scene": item.id, **metrics})
    if len(accepted) < 3:
        raise ValueError(
            "fewer than three hot-season Landsat scenes pass block QA: "
            + json.dumps(rejected[:12], separators=(",", ":"))
        )
    candidates = [entry[0] for entry in accepted]
    chosen, thermal, qa_pixel, st_qa, chosen_qa = accepted[0]
    scene_time = chosen.datetime
    if scene_time is None:
        raise ValueError(f"Landsat item {chosen.id} has no acquisition datetime")

    thermal_path = evidence / "landsat-thermal.npz"
    np.savez_compressed(
        thermal_path,
        surface_k=thermal,
        qa_pixel=qa_pixel,
        st_qa_k=st_qa,
        cell_size_m=np.asarray(30.0),
    )

    sentinel = _search(catalog, "sentinel-2-l2a", bbox, date_range)
    if not sentinel:
        raise ValueError("no Sentinel-2 L2A scene satisfies the catalog cloud filter")
    sentinel_item = min(
        sentinel,
        key=lambda item: abs((item.datetime - scene_time).total_seconds())
        if item.datetime
        else float("inf"),
    )
    spec = GridSpec.from_config(config)
    landcover_path = evidence / "landcover.npz"
    np.savez_compressed(
        landcover_path,
        red=_read_to_grid(sentinel_item.assets[_asset_key(sentinel_item, ("B04", "red"))], spec),
        nir=_read_to_grid(sentinel_item.assets[_asset_key(sentinel_item, ("B08", "nir"))], spec),
        green=_read_to_grid(
            sentinel_item.assets[_asset_key(sentinel_item, ("B03", "green"))], spec
        ),
    )
    return {
        "scene": chosen.id,
        "datetime": scene_time.astimezone(UTC).isoformat(),
        "landsat_candidates": [item.id for item in candidates],
        "landsat_candidate_qa": [entry[4] for entry in accepted],
        "chosen_landsat_qa": chosen_qa,
        "sentinel_scene": sentinel_item.id,
        "thermal": thermal_path,
        "landcover": landcover_path,
    }


def acquire_weather(requests, config: dict, scene_time: datetime, destination: Path) -> None:
    west, south, east, north = config["bbox_wgs84"]
    longitude, latitude = (west + east) / 2, (south + north) / 2
    utc = scene_time.astimezone(UTC)
    response = _request(
        requests,
        "GET",
        NASA_POWER,
        params={
            "parameters": "T2M,RH2M,WS10M,WD10M,ALLSKY_SFC_SW_DWN",
            "community": "SB",
            "longitude": longitude,
            "latitude": latitude,
            "start": utc.strftime("%Y%m%d"),
            "end": utc.strftime("%Y%m%d"),
            "format": "JSON",
            "time-standard": "UTC",
        },
    ).json()
    parameters = response["properties"]["parameter"]
    key = utc.strftime("%Y%m%d%H")

    def value(name: str) -> float:
        result = float(parameters[name][key])
        if result <= -900:
            raise ValueError(f"NASA POWER returned a fill value for {name} at {key}")
        return result

    weather = {
        "source": "NASA POWER hourly API",
        "source_url": NASA_POWER,
        "source_datetime_utc": utc.isoformat(),
        "t_air_k": value("T2M") + 273.15,
        "rh_pct": value("RH2M"),
        "wind_ms": value("WS10M"),
        "wind_dir_deg": value("WD10M"),
        "wind_measurement_height_m": 10.0,
        "sw_down_wm2": value("ALLSKY_SFC_SW_DWN"),
    }
    destination.write_text(json.dumps(weather, indent=2), encoding="utf-8")


def acquire(config_path: Path, output: Path) -> Path:
    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    catalog, requests = _clients()
    evidence = output / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    osm_path = evidence / "osm-overpass.json"
    acquire_osm(requests, config["bbox_wgs84"], osm_path)
    satellite = acquire_satellite(catalog, config, evidence)
    scene_time = datetime.fromisoformat(satellite["datetime"])
    weather_path = evidence / "weather.json"
    acquire_weather(requests, config, scene_time, weather_path)
    config.update({"scene": satellite["scene"], "datetime": satellite["datetime"]})
    config["sources"] = {
        "osm": str(osm_path.resolve()),
        "landcover": str(Path(satellite["landcover"]).resolve()),
        "thermal": str(Path(satellite["thermal"]).resolve()),
        "weather": str(weather_path.resolve()),
    }
    config["acquisition_record"] = {
        "provider": "Microsoft Planetary Computer STAC + Overpass + NASA POWER",
        "landsat_candidates": satellite["landsat_candidates"],
        "landsat_candidate_qa": satellite["landsat_candidate_qa"],
        "chosen_landsat_qa": satellite["chosen_landsat_qa"],
        "sentinel_scene": satellite["sentinel_scene"],
        "created_utc": datetime.now(UTC).isoformat(),
    }
    resolved = output / "config.resolved.yaml"
    resolved.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return resolved


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Acquire a local HeatRx production evidence packet"
    )
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print(acquire(args.config.resolve(), args.out.resolve()))


if __name__ == "__main__":
    main()
