# Validation status

The backend includes the reproducible validation and benchmark harness, strict bundle integrity checks, deterministic solver tests, and the five-policy/30-seed runner described in `plan.md`.

No real Landsat/OSM block is committed yet. Therefore no satellite MAE, R², top-decile rank agreement, or claim that HeatRx beats greedy is reported here. The synthetic block is useful for software validation only and is not scientific evidence.

For a production block:

1. Build the cached bundle from the selected local evidence inputs.
2. Run `scripts/check_block.py` and reject blocks with more than 60% inferred building-height area.
3. Aggregate modeled surface temperature to the Landsat footprint, retain the deterministic 60/40 calibration/test split, and publish held-out metrics and a residual map.
4. Run `python -m benchmarks.run --block-id <id> --seeds 30` and report mean ± standard deviation for all five policies.
5. Record a deterministic optimizer fallback run only after those gates pass.
