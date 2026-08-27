from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from pyproj import Transformer
from rasterio.features import rasterize
from scipy.ndimage import gaussian_filter
from shapely.geometry import LineString, Polygon, mapping, shape
from shapely.ops import transform as transform_geometry

HEIGHT_PRIORS = {
    "house": 4.0,
    "residential": 12.0,
    "apartments": 12.0,
    "commercial": 9.0,
    "retail": 9.0,
    "industrial": 8.0,
    "warehouse": 8.0,
    "school": 9.0,
}

ROAD_WIDTHS = {
    "motorway": (7.0, 1, 1.0),
    "trunk": (7.0, 1, 0.9),
    "primary": (7.0, 1, 0.8),
    "secondary": (5.0, 1, 0.6),
    "tertiary": (5.0, 1, 0.5),
    "residential": (3.5, 1, 0.3),
    "service": (3.5, 1, 0.2),
    "footway": (1.5, 2, 0.02),
    "pedestrian": (1.5, 2, 0.02),
    "path": (1.5, 2, 0.01),
}
USE_CODES = {"residential": 1, "apartments": 1, "commercial": 2, "retail": 3, "industrial": 4}


def building_height(tags: dict[str, str]) -> tuple[float, bool]:
    if tags.get("height"):
        raw = tags["height"].lower().replace("metres", "").replace("meters", "").replace("m", "")
        try:
            return max(1.0, float(raw.strip())), False
        except ValueError:
            pass
    if tags.get("building:levels"):
        try:
            return max(1.0, float(tags["building:levels"]) * 3.0 + 1.0), False
        except ValueError:
            pass
    return HEIGHT_PRIORS.get(tags.get("building", ""), 7.0), True


def utm_epsg(longitude: float, latitude: float) -> int:
    zone = int((longitude + 180) // 6) + 1
    return (32600 if latitude >= 0 else 32700) + zone


def transformer(longitude: float, latitude: float):
    from pyproj import Transformer

    return Transformer.from_crs(4326, utm_epsg(longitude, latitude), always_xy=True)


def _tags(feature: dict) -> dict:
    properties = feature.get("properties", {})
    return properties.get("tags", properties)


def load_features(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("type") == "FeatureCollection":
        return list(payload.get("features", []))
    if "elements" not in payload:
        raise ValueError("OSM source must be GeoJSON or Overpass JSON")
    features = []
    for element in payload["elements"]:
        coordinates = [
            (float(point["lon"]), float(point["lat"])) for point in element.get("geometry", [])
        ]
        if len(coordinates) < 2:
            continue
        tags = element.get("tags", {})
        closed = len(coordinates) >= 4 and coordinates[0] == coordinates[-1]
        geometry = Polygon(coordinates) if closed else LineString(coordinates)
        features.append(
            {
                "type": "Feature",
                "id": element.get("id"),
                "geometry": mapping(geometry),
                "properties": tags,
            }
        )
    return features


def rasterize_osm(path: Path, grid, source_epsg: int = 4326) -> dict[str, np.ndarray | list]:
    features = load_features(path)
    projection = Transformer.from_crs(source_epsg, grid.epsg, always_xy=True).transform
    shape_out = grid.shape
    building_id = np.full(shape_out, -1, dtype=np.int32)
    height = np.zeros(shape_out, dtype=np.float64)
    height_inferred = np.zeros(shape_out, dtype=np.uint8)
    road_class = np.zeros(shape_out, dtype=np.uint8)
    land_class = np.zeros(shape_out, dtype=np.uint8)
    road_length = np.zeros(shape_out, dtype=np.float64)
    class_flow = np.zeros(shape_out, dtype=np.float64)
    floor_area = np.zeros(shape_out, dtype=np.float64)
    use_class = np.zeros(shape_out, dtype=np.uint8)
    poi_density = np.zeros(shape_out, dtype=np.float64)
    building_features: list[dict] = []
    road_features: list[dict] = []

    next_building_id = 0
    for feature in features:
        if not feature.get("geometry"):
            continue
        tags = _tags(feature)
        source_geometry = shape(feature["geometry"])
        projected = transform_geometry(projection, source_geometry)
        if projected.is_empty:
            continue
        if tags.get("building") and projected.geom_type in {"Polygon", "MultiPolygon"}:
            resolved_height, inferred = building_height(tags)
            mask = rasterize(
                [(projected, 1)], out_shape=shape_out, transform=grid.transform, fill=0, dtype="u1"
            ).astype(bool)
            if not mask.any():
                continue
            building_id[mask] = next_building_id
            height[mask] = resolved_height
            height_inferred[mask] = int(inferred)
            land_class[mask] = 3
            levels = max(1.0, (resolved_height - 1.0) / 3.0)
            floor_area[mask] = grid.cell_size_m**2 * levels
            use_class[mask] = USE_CODES.get(tags.get("building", ""), 0)
            enriched = dict(feature)
            enriched["properties"] = {
                **feature.get("properties", {}),
                "building_id": next_building_id,
                "height_m": resolved_height,
                "height_inferred": inferred,
            }
            building_features.append(enriched)
            next_building_id += 1
            continue

        highway = tags.get("highway")
        parking = tags.get("amenity") == "parking"
        water = tags.get("natural") == "water" or tags.get("water") is not None
        if highway:
            half_width, cell_class, flow = ROAD_WIDTHS.get(highway, (3.5, 1, 0.15))
            road_geometry = (
                projected.buffer(half_width) if projected.geom_type != "Polygon" else projected
            )
            mask = rasterize(
                [(road_geometry, 1)],
                out_shape=shape_out,
                transform=grid.transform,
                fill=0,
                dtype="u1",
            ).astype(bool)
            free = mask & (building_id < 0)
            road_class[free] = cell_class
            land_class[free] = cell_class
            road_length[free] += grid.cell_size_m
            class_flow[free] = np.maximum(class_flow[free], flow)
            road_features.append(feature)
        elif parking or water:
            cell_class = 6 if parking else 4
            mask = rasterize(
                [(projected, 1)], out_shape=shape_out, transform=grid.transform, fill=0, dtype="u1"
            ).astype(bool)
            land_class[mask & (building_id < 0)] = cell_class

        if source_geometry.geom_type == "Point" or tags.get("amenity") or tags.get("shop"):
            centroid = projected.centroid
            column = int((centroid.x - grid.origin_east) // grid.cell_size_m)
            row = int((grid.origin_north - centroid.y) // grid.cell_size_m)
            if 0 <= row < grid.height and 0 <= column < grid.width:
                poi_density[row, column] += 1.0

    way_density = gaussian_filter((road_class > 0).astype(np.float64), sigma=2.0)
    poi_density = gaussian_filter(poi_density, sigma=2.0)
    floor_occupancy = floor_area * np.take(np.asarray([0.05, 0.15, 0.45, 0.55, 0.35]), use_class)
    return {
        "building_id": building_id,
        "height": height,
        "height_inferred": height_inferred,
        "road_class": road_class,
        "land_class": land_class,
        "road_length_m": road_length,
        "class_flow": class_flow,
        "floor_area_m2": floor_area,
        "use_class": use_class,
        "poi_density": poi_density,
        "way_density": way_density,
        "floor_occupancy": floor_occupancy,
        "buildings": building_features,
        "roads": road_features,
    }
