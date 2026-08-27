from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from affine import Affine
from pyproj import Transformer

from pipeline.osm import utm_epsg


@dataclass(frozen=True)
class GridSpec:
    width: int
    height: int
    cell_size_m: float
    epsg: int
    origin_east: float
    origin_north: float

    @property
    def transform(self) -> Affine:
        return Affine(
            self.cell_size_m,
            0.0,
            self.origin_east,
            0.0,
            -self.cell_size_m,
            self.origin_north,
        )

    @property
    def shape(self) -> tuple[int, int]:
        return self.height, self.width

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_config(cls, config: dict) -> GridSpec:
        declared = config.get("grid", {})
        required = {"width", "height", "cell_size_m", "epsg", "origin_east", "origin_north"}
        if required.issubset(declared):
            result = cls(
                int(declared["width"]),
                int(declared["height"]),
                float(declared["cell_size_m"]),
                int(declared["epsg"]),
                float(declared["origin_east"]),
                float(declared["origin_north"]),
            )
            result.validate()
            return result

        west, south, east, north = config["bbox_wgs84"]
        cell_size_m = float(declared.get("cell_size_m", 5.0))
        epsg = int(declared.get("epsg", utm_epsg((west + east) / 2, (south + north) / 2)))
        project = Transformer.from_crs(4326, epsg, always_xy=True)
        corners = [
            project.transform(longitude, latitude)
            for longitude, latitude in ((west, south), (west, north), (east, south), (east, north))
        ]
        eastings, northings = zip(*corners, strict=True)
        origin_east, origin_north = min(eastings), max(northings)
        width = math.ceil((max(eastings) - origin_east) / cell_size_m)
        height = math.ceil((origin_north - min(northings)) / cell_size_m)
        result = cls(width, height, cell_size_m, epsg, origin_east, origin_north)
        result.validate()
        return result

    def validate(self) -> None:
        if self.width <= 0 or self.height <= 0 or self.cell_size_m <= 0:
            raise ValueError("grid dimensions and resolution must be positive")
        if self.width * self.height > 1_000_000:
            raise ValueError("grid exceeds the one-million-cell pipeline safety limit")
