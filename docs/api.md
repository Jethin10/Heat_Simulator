# HeatRx API contract

The FastAPI application exposes exactly four endpoints under `/api`:

- `GET /api/block/{block_id}` returns the immutable bundle manifest.
- `POST /api/simulate` runs the accurate solver and returns encoded fields, metrics, fingerprint deltas, and ventilation warnings.
- `POST /api/optimize` streams `started`, `generation`, and `complete` SSE events. Only one optimizer run is admitted at a time.
- `POST /api/export` returns a frontend-downloadable PDF, GeoJSON, or CSV data URL.

OpenAPI schemas are generated at runtime at `/openapi.json`. Errors use `{error:{code,message,details,trace_id}}`. Bodies are limited to 1 MB, simulations to 30/minute/client and four concurrent solves, and accurate solves time out after ten seconds.
