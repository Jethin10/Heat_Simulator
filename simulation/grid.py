from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int32]


@dataclass(frozen=True)
class Weather:
    t_air_k: float = 304.0
    rh_pct: float = 58.0
    wind_ms: float = 2.4
    wind_dir_deg: float = 270.0
    sw_direct_wm2: float = 680.0
    sw_diffuse_wm2: float = 170.0
    wind_measurement_height_m: float = 10.0
    solar_zenith_deg: float = 25.0
    solar_azimuth_deg: float = 255.0


@dataclass(frozen=True)
class Calibration:
    kappa_h: float = 4.0
    tau_v: float = 900.0
    beta_soil: float = 0.45


@dataclass(frozen=True)
class Grid:
    width: int
    height: int
    cell_size_m: float
    land_class: IntArray
    albedo: FloatArray
    emissivity: FloatArray
    admittance: FloatArray
    building_height_m: FloatArray
    sky_view_ground: FloatArray
    sky_view_ped: FloatArray
    canopy_frac: FloatArray
    porosity: FloatArray
    f_veg: FloatArray
    population: FloatArray
    q_anth_wm2: FloatArray
    road_class: IntArray
    building_id: IntArray
    height_inferred: NDArray[np.bool_]
    duration_h: FloatArray

    @property
    def count(self) -> int:
        return self.width * self.height

    def shape(self, values: FloatArray) -> FloatArray:
        return np.asarray(values, dtype=np.float64).reshape(self.height, self.width)

    def validate(self) -> None:
        if self.width <= 0 or self.height <= 0 or self.cell_size_m <= 0:
            raise ValueError("grid dimensions and cell size must be positive")
        for name, value in vars(self).items():
            if isinstance(value, np.ndarray) and value.size != self.count:
                raise ValueError(f"{name} has {value.size} values; expected {self.count}")
        if np.any((self.porosity < 0.02) | (self.porosity > 1.0)):
            raise ValueError("porosity must lie in [0.02, 1]")
        if np.any((self.albedo < 0) | (self.albedo > 1)):
            raise ValueError("albedo must lie in [0, 1]")

    def with_updates(self, **updates: object) -> Grid:
        result = replace(self, **updates)
        result.validate()
        return result


def synthetic_grid(size: int = 40, cell_size_m: float = 12.5) -> Grid:
    from pipeline.synthetic import _cell_state

    count = size * size
    land = np.zeros(count, dtype=np.int32)
    fingerprint = np.zeros((count, 5), dtype=np.float64)
    height = np.zeros(count, dtype=np.float64)
    population = np.zeros(count, dtype=np.float64)
    for y in range(size):
        for x in range(size):
            cell = y * size + x
            state = _cell_state(x, y, size)
            land[cell], fingerprint[cell], _, _, _, _, population[cell] = state
            if land[cell] == 3:
                height[cell] = 8.0 + 2.0 * ((x // 6 + y // 6) % 4)
    is_road = land == 1
    is_roof = land == 3
    is_veg = land == 5
    albedo = np.select([is_road, is_roof, is_veg], [0.12, 0.15, 0.18], default=0.22)
    emissivity = np.select([is_roof, land == 4], [0.92, 0.96], default=0.95)
    porosity = np.where(is_roof, 0.02, np.where(land == 5, 0.85, 1.0))
    grid = Grid(
        width=size,
        height=size,
        cell_size_m=cell_size_m,
        land_class=land,
        albedo=albedo.astype(np.float64),
        emissivity=emissivity.astype(np.float64),
        admittance=np.select([is_road, is_roof, is_veg], [1800.0, 1600.0, 650.0], default=1100.0),
        building_height_m=height,
        sky_view_ground=np.clip(1.0 - height / 30.0, 0.2, 1.0),
        sky_view_ped=np.clip(1.0 - height / 35.0, 0.25, 1.0),
        canopy_frac=np.where(is_veg, 0.65, 0.0),
        porosity=porosity.astype(np.float64),
        f_veg=np.where(is_veg, 0.8, 0.0),
        population=population,
        q_anth_wm2=(fingerprint[:, 4] * 75.0).astype(np.float64),
        road_class=np.where(is_road, 2, 0).astype(np.int32),
        building_id=np.where(is_roof, np.arange(count) // 36, -1).astype(np.int32),
        height_inferred=is_roof.copy(),
        duration_h=np.ones(count, dtype=np.float64),
    )
    grid.validate()
    return grid
