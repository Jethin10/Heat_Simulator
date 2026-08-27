# Production evidence acquisition

`pipeline.acquire` is the networked preparation boundary. It queries public catalogs and writes local evidence files; `pipeline.build`, the API, and the demonstration remain offline and reproducible.

Sources:

- OSM buildings, roads, parking, water, shops, and amenities through Overpass.
- Landsat Collection 2 Level-2 thermal, `QA_PIXEL`, and `ST_QA` through the Microsoft Planetary Computer STAC API.
- Sentinel-2 L2A red, green, and NIR bands through the same STAC API.
- Exact-hour air temperature, humidity, 10 m wind, direction, and shortwave irradiance from NASA POWER.

The command requires the optional acquisition dependencies:

```powershell
pip install -e ".[acquisition]"
python -m pipeline.acquire `
  --config data/blocks/example-config.yaml `
  --out data/blocks/guwahati-central
```

It writes `config.resolved.yaml` and an `evidence/` directory. Build that resolved configuration with `pipeline.build`. The builder still enforces block-level cloud/shadow below 5%, `ST_QA < 2 K` over at least 90% of the footprint, deterministic 60/40 calibration, provenance hashes, inferred-height limits, and complete UQ assets.

Catalog cloud metadata is only a shortlist filter. The actual acceptance decision is made from the downloaded QA rasters over the exact block. A rejected scene must never be weakened or silently replaced; adjust the acquisition date range and rerun.
