from __future__ import annotations

import math

import numpy as np
from numpy.typing import NDArray


def solar_position(
    latitude_deg: float,
    longitude_deg: float,
    day_of_year: int,
    hour_local: float,
    timezone_offset_hours: float | None = None,
) -> tuple[float, float]:
    """Deterministic NOAA-style solar zenith and azimuth approximation."""
    gamma = 2 * math.pi / 365 * (day_of_year - 1 + (hour_local - 12) / 24)
    equation_minutes = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )
    latitude = math.radians(latitude_deg)
    timezone_offset = (
        float(timezone_offset_hours)
        if timezone_offset_hours is not None
        else float(round(longitude_deg / 15))
    )
    true_solar_minutes = (
        hour_local * 60 + equation_minutes + 4 * longitude_deg - 60 * timezone_offset
    ) % 1440
    hour_angle = math.radians(true_solar_minutes / 4 - 180)
    cos_zenith = np.clip(
        math.sin(latitude) * math.sin(decl)
        + math.cos(latitude) * math.cos(decl) * math.cos(hour_angle),
        -1,
        1,
    )
    zenith = math.acos(float(cos_zenith))
    azimuth = math.atan2(
        math.sin(hour_angle),
        math.cos(hour_angle) * math.sin(latitude) - math.tan(decl) * math.cos(latitude),
    )
    return math.degrees(zenith), (math.degrees(azimuth) + 180) % 360


def shadow_fraction(
    heights: NDArray[np.float64],
    canopy: NDArray[np.float64],
    zenith_deg: float,
    azimuth_deg: float,
    cell_size_m: float,
    max_steps: int = 40,
) -> NDArray[np.float64]:
    height, width = heights.shape
    sun = np.ones((height, width), dtype=np.float64)
    azimuth = math.radians(azimuth_deg)
    dx, dy = math.sin(azimuth), -math.cos(azimuth)
    elevation = math.radians(90 - zenith_deg)
    yy, xx = np.indices((height, width))
    for step in range(1, max_steps + 1):
        sx = np.rint(xx + step * dx).astype(int)
        sy = np.rint(yy + step * dy).astype(int)
        inside = (sx >= 0) & (sx < width) & (sy >= 0) & (sy < height)
        obstruction = np.zeros_like(sun)
        obstruction[inside] = heights[sy[inside], sx[inside]]
        required = step * cell_size_m * math.tan(elevation)
        sun[(obstruction > required) & inside] = 0.0
        crown = np.zeros_like(sun)
        crown[inside] = canopy[sy[inside], sx[inside]]
        sun[(crown > 0) & (obstruction <= required) & inside] *= np.exp(
            -0.5 * 3.0 * crown[(crown > 0) & (obstruction <= required) & inside]
        )
    return sun


def sky_view_factor(
    heights: NDArray[np.float64],
    cell_size_m: float,
    observer_m: float = 0.0,
    rays: int = 16,
    max_steps: int = 40,
) -> NDArray[np.float64]:
    height, width = heights.shape
    yy, xx = np.indices((height, width))
    total = np.zeros_like(heights, dtype=np.float64)
    for angle in np.linspace(0, 2 * math.pi, rays, endpoint=False):
        max_beta = np.zeros_like(heights, dtype=np.float64)
        for step in range(1, max_steps + 1):
            sx = np.rint(xx + step * math.cos(angle)).astype(int)
            sy = np.rint(yy + step * math.sin(angle)).astype(int)
            inside = (sx >= 0) & (sx < width) & (sy >= 0) & (sy < height)
            sampled = np.zeros_like(heights)
            sampled[inside] = heights[sy[inside], sx[inside]]
            beta = np.arctan2(np.maximum(0, sampled - observer_m), step * cell_size_m)
            max_beta = np.maximum(max_beta, beta)
        total += np.sin(max_beta) ** 2
    return np.clip(1.0 - total / rays, 0.0, 1.0)
