# Block selection

No real-world block has been selected in this repository. The committed `synthetic-40` block is a software fixture, not a candidate and not evidence.

Before enabling external claims, score three candidates using the following fixed columns and commit the source links and retrieval timestamps: impervious fraction, canopy fraction, visible OSM footprint coverage, building-level tag coverage, Landsat cloud percentage over the exact block, ST_QA coverage below 2 K, mixed-use score, recognisability, inferred-height area percentage, and distance to the nearest UTM-zone boundary.

The production gate rejects inferred building heights above 60% of building area and requires a scene with less than 5% block cloud and ST_QA below 2 K over at least 90% of the block. The selected row must be the highest-scoring candidate that passes every hard gate; it must not be chosen by visual preference alone.
