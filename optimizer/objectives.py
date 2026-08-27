from __future__ import annotations

import numpy as np


def normalize(objectives: np.ndarray) -> tuple[np.ndarray, dict[str, tuple[float, float]]]:
    values = np.asarray(objectives, dtype=np.float64)
    low = values.min(axis=0)
    high = values.max(axis=0)
    scaled = (values - low) / np.maximum(high - low, 1e-12)
    names = ("exposure", "cost_paise", "water_lpd", "land_m2")
    return scaled, {
        name: (float(low[index]), float(high[index])) for index, name in enumerate(names)
    }
