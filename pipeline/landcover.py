from __future__ import annotations

import numpy as np


def spectral_indices(
    red: np.ndarray, nir: np.ndarray, green: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    red, nir, green = (np.asarray(value, dtype=np.float64) for value in (red, nir, green))
    ndvi = np.divide(nir - red, nir + red, out=np.zeros_like(nir), where=np.abs(nir + red) > 1e-9)
    ndwi = np.divide(
        green - nir, green + nir, out=np.zeros_like(nir), where=np.abs(green + nir) > 1e-9
    )
    return np.clip(ndvi, -1, 1), np.clip(ndwi, -1, 1)


def classify(
    ndvi: np.ndarray, ndwi: np.ndarray, building_mask: np.ndarray
) -> dict[str, np.ndarray]:
    ndvi = np.asarray(ndvi, dtype=np.float64)
    ndwi = np.asarray(ndwi, dtype=np.float64)
    building = np.asarray(building_mask, dtype=bool)
    if ndvi.shape != ndwi.shape or ndvi.shape != building.shape:
        raise ValueError("land-cover arrays must have identical shapes")
    water = (ndwi > 0.20) & ~building
    f_veg = np.select([ndvi < 0.10, ndvi < 0.25, ndvi < 0.45], [0.0, 0.25, 0.55], default=0.85)
    f_veg = np.where(building | water, 0.0, f_veg)
    canopy = np.where((ndvi > 0.45) & ~building & ~water, f_veg, 0.0)
    return {"ndvi": ndvi, "ndwi": ndwi, "water": water, "f_veg": f_veg, "canopy_frac": canopy}
