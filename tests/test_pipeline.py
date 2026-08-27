from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import yaml

from pipeline.build import build
from pipeline.osm import building_height, transformer
from pipeline.population import build_population_proxy
from pipeline.thermal import sanitize_temperature


def test_population_proxy_is_calibrated_to_declared_total() -> None:
    base = np.arange(16, dtype=float).reshape(4, 4)
    result = build_population_proxy(base, base[::-1], np.ones_like(base), 18_420, 0.10)
    assert np.isclose(result["population"].sum(), 1_842, rtol=1e-6)


def test_temperature_boundary_rejects_excess_fill_values() -> None:
    values = np.full(100, 305.0)
    values[0] = -9999
    with pytest.raises(ValueError, match="clamping"):
        sanitize_temperature(values)


def test_building_height_precedence() -> None:
    assert building_height({"height": "11 m", "building:levels": "2"}) == (11.0, False)
    assert building_height({"building": "school"}) == (9.0, True)


def test_wgs84_utm_roundtrip_is_within_one_metre() -> None:
    coordinate = (91.7362, 26.1445)
    projection = transformer(*coordinate)
    east, north = projection.transform(*coordinate)
    longitude, latitude = projection.transform(east, north, direction="INVERSE")
    assert abs(longitude - coordinate[0]) < 1e-7
    assert abs(latitude - coordinate[1]) < 1e-7


def test_cached_synthetic_pipeline_is_resumable(tmp_path: Path) -> None:
    config = {
        "mode": "synthetic",
        "synthetic_size": 20,
        "block_id": "synthetic-20",
        "bbox_wgs84": [91.73, 26.18, 91.7365, 26.1855],
        "scene": "SYNTHETIC-NOT-EVIDENCE",
        "datetime": "2026-05-04T14:00:00+05:30",
    }
    first = build(config, tmp_path / "bundle")
    second = build(config, tmp_path / "bundle")
    assert not any(item["cached"] for item in first)
    assert all(item["cached"] for item in second)
    assert (tmp_path / "bundle" / "manifest.json").is_file()


def test_every_cost_has_source_and_retrieval_date() -> None:
    costs = yaml.safe_load(Path("data/costs.yaml").read_text(encoding="utf-8"))
    for value in costs.values():
        assert value["source"]
        assert value["retrieved"]
