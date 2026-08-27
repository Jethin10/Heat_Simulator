from __future__ import annotations

from pathlib import Path

import numpy as np
from rasterio.enums import Resampling
from rasterio.warp import reproject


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


def _resample_array(values: np.ndarray, shape_out: tuple[int, int]) -> np.ndarray:
    if values.shape == shape_out:
        return np.asarray(values, dtype=np.float64)
    from scipy.ndimage import zoom

    factors = (shape_out[0] / values.shape[0], shape_out[1] / values.shape[1])
    return zoom(np.asarray(values, dtype=np.float64), factors, order=1)


def load_landcover(path: Path, grid, band_map: dict | None = None) -> dict[str, np.ndarray]:
    """Load red/NIR/green evidence from NPZ or a georeferenced raster."""
    if path.suffix.lower() == ".npz":
        with np.load(path) as values:
            missing = {"red", "nir", "green"} - set(values.files)
            if missing:
                raise ValueError(f"land-cover NPZ is missing bands: {', '.join(sorted(missing))}")
            red, nir, green = (
                _resample_array(values[name], grid.shape) for name in ("red", "nir", "green")
            )
    else:
        import rasterio

        indexes = {"red": 1, "nir": 2, "green": 3, **(band_map or {})}
        projected = {}
        with rasterio.open(path) as source:
            for name, band in indexes.items():
                target = np.empty(grid.shape, dtype=np.float32)
                reproject(
                    rasterio.band(source, int(band)),
                    target,
                    src_transform=source.transform,
                    src_crs=source.crs,
                    dst_transform=grid.transform,
                    dst_crs=f"EPSG:{grid.epsg}",
                    resampling=Resampling.bilinear,
                )
                projected[name] = target
        red, nir, green = projected["red"], projected["nir"], projected["green"]
    if not all(np.all(np.isfinite(values)) for values in (red, nir, green)):
        raise ValueError("land-cover source contains non-finite reflectance")
    ndvi, ndwi = spectral_indices(red, nir, green)
    return {"red": red, "nir": nir, "green": green, "ndvi": ndvi, "ndwi": ndwi}
