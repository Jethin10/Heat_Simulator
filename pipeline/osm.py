from __future__ import annotations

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
