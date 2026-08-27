from __future__ import annotations

import math
from datetime import datetime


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
