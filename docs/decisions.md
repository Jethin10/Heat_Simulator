# Backend decisions

## 2026-08-27 — implementation base

HeatRx is implemented from scratch against `plan.md`; no external simulator repository is used as the application base. Mature scientific libraries are used for sparse linear algebra, UTCI, projections, raster operations, and PDF generation.

## 2026-08-27 — static runtime responses

The optimizer API loads versioned kernel/source/exposure/vent assets from the block bundle. Kernel construction remains available as a build-stage operation and is intentionally kept off the request path.

## 2026-08-27 — evidence boundary

The committed `synthetic-40` block is deterministic development data and is explicitly marked `evidence_eligible: false`. It exercises every backend/frontend contract but must not be cited as satellite validation or a real-place performance claim.

## 2026-08-27 — production ingestion

Pipeline stages consume local, pre-fetched evidence sources and cache them by content hash. Missing production inputs fail loudly. Demo-time and API code never contact OSM, Sentinel, Landsat, or weather providers.

## 2026-08-27 — optimizer result certification

Green's-function responses remain the search-time approximation, but the final diverse shortlist is re-solved with the accurate simulator before Pareto extraction and named-plan selection. The deterministic greedy comparator is seeded into NSGA-II, preventing the maximum-cooling result from silently underperforming a known feasible candidate; preview progress remains explicitly provisional until the complete event.

## 2026-08-27 — synthetic benchmark boundary

The five-policy, 30-seed development benchmark makes HeatRx tie greedy at −1.860% exposure rather than beat it. This is recorded as an honest go/no-go result: it validates execution and accurate result certification, but it cannot satisfy or substitute for the §20.2 superiority claim on a real calibrated block.

## 2026-08-27 — evidence acquisition boundary

Networked acquisition is isolated in `pipeline.acquire`; production builds and runtime remain offline. The live Guwahati search retains the plan's block-level Landsat `ST_QA` and cloud thresholds even when no candidate passes. Scientific gates run only for an explicitly configured evidence block and are shown as skipped—not silently treated as passed—when the repository contains development evidence only.
