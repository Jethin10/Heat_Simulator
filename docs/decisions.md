# Backend decisions

## 2026-08-27 — implementation base

HeatRx is implemented from scratch against `plan.md`; no external simulator repository is used as the application base. Mature scientific libraries are used for sparse linear algebra, UTCI, projections, raster operations, and PDF generation.

## 2026-08-27 — static runtime responses

The optimizer API loads versioned kernel/source/exposure/vent assets from the block bundle. Kernel construction remains available as a build-stage operation and is intentionally kept off the request path.

## 2026-08-27 — evidence boundary

The committed `synthetic-40` block is deterministic development data and is explicitly marked `evidence_eligible: false`. It exercises every backend/frontend contract but must not be cited as satellite validation or a real-place performance claim.

## 2026-08-27 — production ingestion

Pipeline stages consume local, pre-fetched evidence sources and cache them by content hash. Missing production inputs fail loudly. Demo-time and API code never contact OSM, Sentinel, Landsat, or weather providers.
