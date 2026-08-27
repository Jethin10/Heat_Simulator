from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from apps.api.services import simulator_for
from pipeline.build import build
from pipeline.calibration import _comparison_grid
from pipeline.osm import building_height, transformer
from pipeline.population import build_population_proxy
from pipeline.thermal import sanitize_temperature
from scripts.check_block import check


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


def test_local_evidence_pipeline_builds_complete_production_bundle(
    tmp_path: Path, monkeypatch
) -> None:
    origin_east, origin_north = 500_000.0, 2_900_000.0
    osm_path = tmp_path / "osm.geojson"
    osm_path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [
                                [
                                    [origin_east + 10, origin_north - 10],
                                    [origin_east + 35, origin_north - 10],
                                    [origin_east + 35, origin_north - 35],
                                    [origin_east + 10, origin_north - 35],
                                    [origin_east + 10, origin_north - 10],
                                ]
                            ],
                        },
                        "properties": {"building": "commercial", "building:levels": "3"},
                    },
                    {
                        "type": "Feature",
                        "geometry": {
                            "type": "LineString",
                            "coordinates": [
                                [origin_east, origin_north - 55],
                                [origin_east + 100, origin_north - 55],
                            ],
                        },
                        "properties": {"highway": "primary"},
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    shape = (20, 20)
    landcover_path = tmp_path / "landcover.npz"
    np.savez_compressed(
        landcover_path,
        red=np.full(shape, 0.20),
        nir=np.full(shape, 0.32),
        green=np.full(shape, 0.24),
    )
    yy, xx = np.indices(shape)
    thermal_path = tmp_path / "thermal.npz"
    np.savez_compressed(
        thermal_path,
        surface_k=305.0 + 0.03 * xx + 0.02 * yy,
        qa_pixel=np.zeros(shape, dtype=np.uint16),
        st_qa_k=np.full(shape, 1.0),
        cell_size_m=np.asarray(5.0),
    )
    weather_path = tmp_path / "weather.json"
    weather_path.write_text(
        json.dumps(
            {
                "source": "test station",
                "t_air_k": 304.0,
                "rh_pct": 58.0,
                "wind_ms": 2.4,
                "wind_dir_deg": 270.0,
                "wind_measurement_height_m": 10.0,
                "sw_down_wm2": 850.0,
            }
        ),
        encoding="utf-8",
    )
    config = {
        "block_id": "production-fixture",
        "bbox_wgs84": [91.73, 26.18, 91.731, 26.181],
        "scene": "LC09_TEST",
        "datetime": "2026-05-04T14:00:00+05:30",
        "timezone": "Asia/Kolkata",
        "grid": {
            "width": 20,
            "height": 20,
            "cell_size_m": 5.0,
            "epsg": 32646,
            "origin_east": origin_east,
            "origin_north": origin_north,
        },
        "sources_epsg": {"osm": 32646},
        "sources": {
            "osm": str(osm_path),
            "landcover": str(landcover_path),
            "thermal": str(thermal_path),
            "weather": str(weather_path),
        },
        "population": {"ward_population": 5000, "outdoor_exposure_share": 0.10},
        "calibration": {"max_nfev": 4},
        "recorded_run": {"population": 20, "generations": 1, "seed": 7},
    }
    output = tmp_path / "production"
    stages = build(config, output)
    assert [stage["stage"] for stage in stages] == [
        "osm",
        "landcover",
        "thermal",
        "weather",
        "population",
        "solve",
        "kernels",
    ]
    assert check(output) == []
    assert (output / "recorded_run.json").is_file()
    meta = json.loads((output / "meta.json").read_text(encoding="utf-8"))
    assert meta["synthetic"] is False
    monkeypatch.setenv("HEATRX_BLOCKS_ROOT", str(tmp_path))
    deployed = tmp_path / "production-fixture"
    output.rename(deployed)
    simulator_for.cache_clear()
    runtime = simulator_for("production-fixture")
    assert runtime.weather.solar_zenith_deg == pytest.approx(meta["weather"]["solar_zenith_deg"])
    assert runtime.weather.solar_azimuth_deg == pytest.approx(meta["weather"]["solar_azimuth_deg"])
    assert runtime.calibration.kappa_h == pytest.approx(meta["calibration"]["kappa_h"])
    simulator_for.cache_clear()


def test_area_weighted_model_aggregation_supports_non_integer_landsat_footprints() -> None:
    modelled = np.arange(10000, dtype=np.float64).reshape(100, 100)
    aggregated = _comparison_grid(modelled, 5.0, (17, 17), 30.0)
    assert aggregated.shape == (17, 17)
    assert aggregated.mean() == pytest.approx(modelled.mean())
