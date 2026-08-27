from __future__ import annotations

import numpy as np

USE_INTENSITY = {"residential": 4.0, "commercial": 12.0, "retail": 15.0, "industrial": 20.0}


def estimate(
    road_length_m: np.ndarray,
    class_flow: np.ndarray,
    floor_area_m2: np.ndarray,
    use_class: np.ndarray,
    cell_area_m2: float,
) -> np.ndarray:
    road = np.asarray(road_length_m, dtype=np.float64) * np.asarray(class_flow, dtype=np.float64)
    traffic = 8.0 * road / max(cell_area_m2, 1e-9) / 100.0
    intensity = np.vectorize(lambda value: USE_INTENSITY.get(str(value), 6.0))(use_class)
    building = np.asarray(floor_area_m2, dtype=np.float64) * intensity / max(cell_area_m2, 1e-9)
    return np.clip(traffic + building, 0.0, 60.0)
