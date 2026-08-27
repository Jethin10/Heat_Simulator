# HeatRx backend model

HeatRx uses a deterministic reduced-order urban heat model intended for rapid planning-screening, not construction design or CFD replacement.

The accurate path solves, in order: solar exposure and raster shadows; two-pass long-wave and short-wave radiation; porous-flow ventilation; aerodynamic resistance with a 0.30 m/s wind floor; a two-pass surface energy balance; an upwind sparse air-temperature operator; mean radiant temperature; UTCI; and population-duration-weighted excess exposure. All temperatures are Kelvin internally.

The preview path uses quantized, adaptively truncated Green's-function patches from the same baseline air operator. Source, exposure, ventilation, and legality arrays are immutable binary response assets. Portfolio corrections are applied in one fixed order for humidity saturation, shade overlap, kernel scatter, exposure response, and ventilation penalty. Accurate API simulations always recompute the nonlinear physical fields.

The optimizer is deterministic for an explicit seed. It constructs legal connected intervention units, repairs overlaps and resource violations, and uses non-dominated sorting with normalized crowding distance. Results include maximum-cooling, balanced, and low-resource plans plus declared-input sensitivity intervals.

Known limitations include 2-D porous-flow rather than CFD, a single representative scene, proxy anthropogenic heat, inferred building heights where source tags are absent, frozen UTCI gating in preview kernels, and sensitivity intervals that are not calibrated prediction intervals.
