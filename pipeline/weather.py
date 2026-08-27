from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

from simulation.geometry import solar_position


def normalize_weather(record: dict) -> dict:
    required = ("t_air_k", "rh_pct", "wind_ms", "wind_dir_deg")
    missing = [name for name in required if name not in record]
    if missing:
        raise ValueError(f"weather is missing {', '.join(missing)}")
    result = dict(record)
    result.setdefault("wind_measurement_height_m", 10.0)
    result.setdefault("wind_height_assumed", "wind_measurement_height_m" not in record)
    if not 250 <= result["t_air_k"] <= 340:
        raise ValueError("weather air temperature must be in [250, 340] K")
    if not 0 <= result["rh_pct"] <= 100 or result["wind_ms"] < 0:
        raise ValueError("weather humidity or wind is outside its physical range")
    result["wind_dir_deg"] %= 360
    return result


def clear_sky_shortwave(zenith_deg: float, linke_turbidity: float = 4.5) -> float:
    cosine = max(0.0, math.cos(math.radians(zenith_deg)))
    return 1361.0 * cosine * math.exp(-0.09 * linke_turbidity / max(cosine, 0.05))


def parse_scene_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("scene datetime must include an explicit UTC offset")
    return parsed


def load_weather(path: Path, config: dict) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    result = normalize_weather(payload)
    west, south, east, north = config["bbox_wgs84"]
    scene_time = parse_scene_datetime(config["datetime"])
    local_hour = scene_time.hour + scene_time.minute / 60 + scene_time.second / 3600
    zenith, azimuth = solar_position(
        (south + north) / 2,
        (west + east) / 2,
        scene_time.timetuple().tm_yday,
        local_hour,
        scene_time.utcoffset().total_seconds() / 3600,
    )
    result["solar_zenith_deg"] = zenith
    result["solar_azimuth_deg"] = azimuth
    if "sw_down_wm2" not in result:
        result["sw_down_wm2"] = clear_sky_shortwave(zenith)
        result["sw_down_measured"] = False
        result["linke_turbidity"] = 4.5
    else:
        result.setdefault("sw_down_measured", True)
    result.setdefault("source", "local prepared weather record")
    result.setdefault("sw_direct_wm2", result["sw_down_wm2"] * 0.80)
    result.setdefault("sw_diffuse_wm2", result["sw_down_wm2"] * 0.20)
    return result
