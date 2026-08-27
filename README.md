# HeatRx / Heat Simulator

HeatRx is a physics-informed urban-cooling backend with a playable Next.js/PixiJS client. The implementation is built from scratch against [`plan.md`](plan.md); it uses established scientific libraries, but no third-party simulator repository as its application base.

## Backend capabilities

- Deterministic radiation, porous-flow wind, surface-energy, sparse air-temperature, MRT, UTCI, exposure, and thermal-fingerprint solvers.
- Accurate portfolio simulation with placement legality, connected footprints, resource constraints, and ventilation warnings.
- Quantized adaptive Green's-function response bundles with strict magic/version/hash validation and redundant legality checks.
- Deterministic multi-objective optimization with overlap/resource repair, normalized NSGA-II crowding, three named plans, SSE progress, and declared-input sensitivity intervals.
- Resumable content-addressed pipeline stages plus OSM height, spectral land-cover, Landsat QA, weather, population calibration, anthropogenic-heat, projection, and packing utilities.
- PDF, GeoJSON, and CSV implementation exports.
- Five-policy benchmark and held-out satellite-validation utilities.

The committed `synthetic-40` bundle is development data. It is intentionally marked as ineligible for real-world evidence; it must not be used for satellite-fidelity or optimization-superiority claims.

## Run locally

Python 3.11–3.13 and Node 22 are supported.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pnpm install --frozen-lockfile

python -m pipeline.synthetic --out apps/web/public/blocks/synthetic-40
uvicorn apps.api.main:app --reload --port 8000
pnpm --filter @heatrx/web dev
```

The API is at `http://localhost:8000`, its OpenAPI document is at `/openapi.json`, and the frontend is at `http://localhost:3000`.

For a separately hosted frontend, set `HEATRX_ALLOWED_ORIGINS` to a comma-separated origin list. Set `HEATRX_BLOCKS_ROOT` when block bundles are mounted outside `apps/web/public/blocks`.

The API container is defined in [`Dockerfile.api`](Dockerfile.api). If it sits behind nginx, use the SSE-safe settings in [`deploy/nginx.conf`](deploy/nginx.conf); optimizer buffering must remain disabled or generation events will arrive only after the run finishes.

## Build a bundle

The complete deterministic development bundle:

```powershell
python -m pipeline.build --synthetic-size 40 --out apps/web/public/blocks/synthetic-40
python -m scripts.check_block apps/web/public/blocks/synthetic-40
```

Production builds consume pre-fetched local evidence and never contact third parties at demo/API runtime:

```powershell
python -m pipeline.build `
  --config data/blocks/guwahati-central/config.yaml `
  --out data/blocks/guwahati-central
```

Stages are independently cached and can be selected with `--stage osm|landcover|thermal|weather|population|solve|kernels`. Missing production evidence fails loudly rather than being replaced with synthetic values.

To acquire a reproducible evidence packet first (networked preparation only):

```powershell
pip install -e ".[acquisition]"
python -m pipeline.acquire --config data/blocks/example-config.yaml --out data/blocks/guwahati-central
python -m pipeline.build `
  --config data/blocks/guwahati-central/config.resolved.yaml `
  --out data/blocks/guwahati-central/bundle
```

The acquisition command shortlists three Landsat Collection 2 Level-2 scenes, downloads a matching Sentinel-2 L2A footprint, captures OSM/Overpass features and exact-hour NASA POWER weather, and writes immutable local inputs plus a resolved configuration. See [`docs/acquisition.md`](docs/acquisition.md).

## Run the production stack

```powershell
docker compose up --build
```

The nginx entrypoint is then available at `http://localhost:3000`; it serves the standalone web app, proxies the four API routes, disables optimizer SSE buffering, and enforces the 1 MB request limit.

Start from [`data/blocks/example-config.yaml`](data/blocks/example-config.yaml). The OSM input may be GeoJSON or Overpass JSON; land cover is either a georeferenced raster or an NPZ containing `red`, `nir`, and `green`; thermal evidence is an NPZ containing `surface_k`, `qa_pixel`, `st_qa_k`, and optionally `cell_size_m`; weather is JSON containing air temperature, humidity, wind speed/direction, measurement height, and optional shortwave irradiance. A successful production build emits every frontend asset plus a calibrated `meta.json`, five wind-response sets, a real recorded optimizer run, and a hash-checked manifest.

## Validate and benchmark

```powershell
ruff check apps benchmarks optimizer pipeline simulation tests scripts
pytest
pnpm lint
pnpm typecheck
pnpm test
pnpm build

python -m benchmarks.run --block-id synthetic-40 --seeds 30
python -m scripts.record_run --block-id synthetic-40 --out apps/web/public/blocks/synthetic-40/recorded_run.json
```

See [`docs/model.md`](docs/model.md), [`docs/api.md`](docs/api.md), [`docs/validation.md`](docs/validation.md), and [`docs/decisions.md`](docs/decisions.md).
