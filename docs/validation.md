# Validation status

The backend includes the reproducible validation and benchmark harness, strict bundle integrity checks, deterministic solver tests, and the five-policy/30-seed runner described in `plan.md`.

No real Landsat/OSM block is committed yet. Therefore no satellite MAE, R², top-decile rank agreement, or claim that HeatRx beats greedy is reported here. The synthetic block is useful for software validation only and is not scientific evidence.

## Synthetic search regression

The complete five-policy × 30-seed harness was run against `synthetic-40` after accurate final-candidate re-ranking was enabled. Mean exposure changes were: HeatRx −1.860%, greedy −1.860%, random −0.540% ± 0.810%, baseline 0.000%, and hotspot-only +0.440%. The raw runs are committed at `benchmarks/results/synthetic-40-policies.csv`.

This is a software gate, not the §20.2 claim: the deterministic development block makes HeatRx tie its seeded greedy comparator. A production evidence bundle must demonstrate a meaningful improvement before any “beats greedy” language is used.

For a production block:

1. Build the cached bundle from the selected local evidence inputs.
2. Run `scripts/check_block.py` and reject blocks with more than 60% inferred building-height area.
3. Aggregate modeled surface temperature to the Landsat footprint, retain the deterministic 60/40 calibration/test split, and publish held-out metrics and a residual map.
4. Run `python -m benchmarks.run --block-id <id> --seeds 30` and report mean ± standard deviation for all five policies.
5. Record a deterministic optimizer fallback run only after those gates pass.
