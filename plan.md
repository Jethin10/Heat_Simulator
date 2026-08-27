# HeatRx — Complete Build Specification

> **Project:** HeatRx / HeatSim — a playable urban-cooling simulator
> **Team:** Unlucky (IIT Guwahati) — Jatin Kumar, Satvik Kr. Mishra, Maan Singh, Jethin Kosaraju, Kavya Jaiswal
> **Problem statement:** Urban Heat Island Mitigation Simulation — *"Create a computational simulation to evaluate and optimize the strategic placement of localized water bodies, green infrastructure, and high-albedo building materials to reduce ambient temperatures in a densely populated city block."*
> **Repository:** `Jethin10/HeatSim`
> **Spec version:** 1.1
> **Status:** authoritative. This document supersedes the pitch deck and all prior planning conversations.

---

## §0 · How to use this document

This file is the single source of truth. It is written so that an engineer or an autonomous agent who has never seen this project can build it correctly without asking a question.

**Conventions used throughout:**

| Marker | Meaning |
|---|---|
| **MUST** | Non-negotiable. Deviating breaks a downstream contract. |
| **SHOULD** | Strong default. Deviate only with a written reason in `docs/decisions.md`. |
| **MAY** | Genuinely optional. |
| `E##` | A catalogued failure mode. See §22. |
| `T##` | A required test. See §21. |
| ⚠ | A known trap that has bitten this class of system before. |

**Reading order for a new contributor:** §1 (what we're building) → §2 (notation) → §3 (physics) → §5 (the central trick) → then whichever of §11–§19 is your lane → §25 (your phase and its exit test).

**Reading order for an agent asked to implement a module:** §2 → §12 (data formats) → §13 (API contracts) → your module's section → §21 (its tests) → §22 (its failure modes).

**The one rule that governs everything else:** the renderer never contains a physics constant. Not `tree = -1.5°C`, not a fudge factor, not "just for the demo." The frontend knows only *old state → new state → animate between them*. Every number displayed originates in `simulation/`. This is what lets the physics improve for weeks without the game being rewritten once, and it is the first thing to check in code review.

---

## §1 · Product definition

### 1.1 One sentence

HeatRx is a physics-informed city-cooling simulator: you play a real 500 × 500 m urban block, place trees, water bodies and high-albedo surfaces, watch a real thermal model respond in real time — and then watch a multi-objective optimizer beat your best manual plan under identical budget, water and land constraints.

### 1.2 The three claims we make, and how each is proved

| Claim | Proof | Section |
|---|---|---|
| **Diagnosis** — we identify *why* a location is hot, not just *that* it is | Five-component thermal fingerprint derived from ratios in the surface energy balance, per cell | §3.7, §20.4 |
| **Search** — mechanism-aware optimization beats hotspot-greedy placement at equal budget | Five-policy benchmark, 30 seeds, identical simulator and scoring | §20.2 |
| **Fidelity** — the model reproduces reality well enough to plan with | Modelled LST vs Landsat 9 retrieval: MAE, RMSE, R², top-decile Spearman, residual map | §20.3 |

⚠ **These are three separate claims with three separate evidence sets.** Conflating "our optimizer beats greedy" with "our model is accurate" is the single most likely way to lose a technical question. A panel will say *"you optimized against your own model, of course it wins."* The answer is: yes — and here, separately, is how that model compares to satellite. Rehearse this.

### 1.3 Definition of done

Not "every architecture box exists." It is done when a stranger can be handed the laptop with **no explanation** and will, unprompted:

1. See a hot city and recognise it as a city.
2. Place a tree.
3. Notice the heat move.
4. Discover there are trade-offs (budget falls, water falls, one placement gets refused).
5. Try to cool the block.
6. Press the optimize button.
7. Watch the machine beat them.
8. Ask **why**.

If that happens while every number underneath came from `simulation/`, the project is finished.

### 1.4 Explicitly out of scope

Listed here so nobody spends an hour on them. Anything on this list requires a phase number and an exit test before it gets work.

- Full CFD. We say this out loud in the pitch. (§3.5 is a screening proxy and is labelled as one everywhere.)
- Photorealistic 3D. The art direction is flat isometric (§16) and that is a decision, not a limitation.
- LLM / chatbot / "AI assistant" surface.
- Live satellite ingestion during the demo. All data is a pre-baked static bundle (§11.9).
- Multi-block or city-scale. One block, done properly.
- PINNs. See §29.3 for why, and for the honest thing to say if asked.
- User accounts, persistence, multiplayer.

---

## §2 · Notation, units and conventions

### 2.1 Units — MUST

- **All internal computation is SI.** Temperature in **kelvin**. Length in **metres**. Time in **seconds**. Energy flux in **W m⁻²**.
- **Celsius appears only at the display boundary and in this document's prose.** Conversion happens in exactly one place per stack: `simulation/units.py::k_to_c` and `web/game/format.ts::kToC`.
- **Currency is integer paise** internally (`int64`), formatted to ₹ lakh at display. Never float rupees. (`E21`)
- **Grid indices are `(x, y)` with x east, y south**, origin at the block's north-west corner in grid space. Flat index `j = y * W + x`. This ordering is baked into every binary format (§12) and **MUST NOT** vary.

### 2.2 Symbol table

| Symbol | Meaning | Units | Typical |
|---|---|---|---|
| `S↓` | global horizontal irradiance | W m⁻² | 850 (clear, 14:00, May, 26°N) |
| `S_dir` | direct beam on horizontal | W m⁻² | 680 |
| `S_dif` | diffuse on horizontal | W m⁻² | 170 |
| `L↓` | downwelling longwave | W m⁻² | 400 |
| `α` | albedo | – | 0.04 (water) … 0.70 (white roof) |
| `ε` | emissivity | – | 0.90 – 0.97 |
| `σ` | Stefan–Boltzmann | W m⁻² K⁻⁴ | 5.670374419e-8 |
| `ρ` | air density | kg m⁻³ | 1.16 @ 30 °C |
| `c_p` | specific heat of air | J kg⁻¹ K⁻¹ | 1005 |
| `T_a` | air temperature (2 m) | K | 308 |
| `T_s` | surface temperature | K | 300 – 335 |
| `T_bg` | background/upwind air temp | K | boundary condition |
| `T_mrt` | mean radiant temperature | K | 305 – 345 |
| `r_a` | aerodynamic resistance | s m⁻¹ | 20 – 200 |
| `z0m` | roughness length (momentum) | m | 0.0002 – 0.8 |
| `d` | zero-plane displacement | m | 0 – 5 |
| `ψ` | sky view factor | – | 0.15 (canyon) – 1.0 (open) |
| `f_sun` | sunlit fraction of cell | – | 0 – 1 |
| `φ` | porosity to airflow | – | 0.02 (building) – 1.0 (open) |
| `κ_h` | horizontal turbulent diffusivity | m² s⁻¹ | 4.0 (tuned) |
| `τ_v` | vertical exchange timescale | s | 900 (tuned) |
| `h_slab` | canopy-layer slab depth | m | 10 |
| `μ` | thermal admittance | J m⁻² K⁻¹ s⁻½ | 600 – 2200 |
| `LAI` | leaf area index | – | 3.0 (mature street tree) |
| `Δ` | grid spacing | m | 5 |
| `P_i` | population presence | person-hours day⁻¹ | 0 – ~40 |
| `Φ_i` | heat-stress excess | K | max(0, UTCI − 26) |
| `E` | total exposure objective | person·K·h | the thing we minimise |

### 2.3 Free parameters — the honest list

Exactly **three** parameters in this model are tuned rather than derived. They are calibrated once against the Landsat scene (§20.3) and then frozen. **MUST** be declared in `data/blocks/<id>/meta.json` under `calibration` with the fit residual, so nobody can quietly change them later.

| Parameter | Range | Role |
|---|---|---|
| `κ_h` | 1 – 15 m² s⁻¹ | how far heat smears laterally |
| `τ_v` | 400 – 2000 s | how fast the canopy layer exchanges with the boundary layer above |
| `β_soil` | 0.1 – 0.9 | soil-moisture availability for evapotranspiration |

Everything else is a physical constant or comes from a cited table (§28.1). If you find yourself adding a fourth tunable, stop and write down why in `docs/decisions.md`.

---

## §3 · The physical model

This is a **reduced-order urban surface energy balance** solved at a single hour (default 14:00 local, peak load). It is not CFD and does not claim to be. Every term is a real, named, citable term.

### 3.1 Solar geometry

Inputs: block centroid latitude/longitude, scene date, hour, timezone.

Use the **NOAA solar position algorithm** (`pvlib.solarposition.get_solarposition`, or a 40-line implementation — both are acceptable; the test `T01` pins the result). Outputs solar zenith `θ_z` and azimuth `A_s`.

```
S_dir_horizontal = S_dir_normal · cos(θ_z)
S↓ = S_dir_horizontal + S_dif
```

⚠ **`E18` — the most common bug in this whole pipeline is a timezone error.** Store scene time as a UTC epoch in `meta.json` plus an explicit IANA timezone string. Never store "14:00" alone. `T01` asserts that solar noon for the block's longitude lands within 4 minutes of the computed value.

### 3.2 Shadow raster — `f_sun`

For each cell, march along the horizontal projection of the sun vector and test whether anything blocks the beam.

```
direction  d = (sin A_s, -cos A_s)          # grid coords, y south
step       Δ = 5 m
for k = 1 .. K_max (K_max = 40, i.e. 200 m):
    p = cell + k·d
    if out of bounds: break
    required_height = k · Δ · tan(90° − θ_z)
    if H(p) > required_height:               # building blocks
        f_sun = 0 ; break
    if canopy(p) > 0 and crown_top(p) > required_height:
        f_sun *= transmissivity(p)           # partial
```

Canopy transmissivity uses Beer–Lambert:

```
t_crown = exp(−k_ext · LAI)      k_ext = 0.5 , LAI = 3.0  →  t ≈ 0.223
```

Vectorise over all cells simultaneously (one array shift per step k). Cost: 40 shifted comparisons over a 100×100 array ≈ 2 ms. **Do not write a per-cell Python loop.**

### 3.3 Sky view factor — `ψ`

Cast `N = 16` azimuth rays from each cell; for each ray find the maximum obstruction elevation angle `β_n` within 200 m.

```
ψ = 1 − (1/N) · Σ_n sin²(β_n)
```

This is the standard isotropic-sky SVF. Same vectorised marching as §3.2. Precomputed once per block and stored in `grid.bin`; it changes only when a building changes, which never happens in this product.

⚠ Buildings shorter than the observer are ignored — the observer is at ground level (z = 0) for surface SVF and at z = 1.1 m for the pedestrian MRT calculation. Compute **both** and store both (`sky_view_ground`, `sky_view_ped`). They differ by a few percent in dense canyons and it matters for MRT.

### 3.4 Radiation balance per cell

**Shortwave absorbed:**

```
S_inc = S_dir · f_sun + S_dif · ψ + S_ref
S_ref = (1 − ψ_i) · Σ_{j ∈ N₃(i)} w_ij · α_j · (S_dir·f_sun_j + S_dif·ψ_j)
        w_ij = (1/d_ij) / Σ(1/d_ij)     # inverse-distance weights, 3-cell radius
S_abs = (1 − α_i) · S_inc
```

`S_ref` is a **single-bounce** approximation of inter-reflection between surfaces. One bounce captures ~85% of the effect in a typical canyon; the second bounce is under 3% and is deliberately dropped. Document this when asked.

**Longwave:**

```
ε_sky = 1.24 · (e_a / T_a)^(1/7)                 # Brutsaert (1975), e_a in hPa, T_a in K
L_sky = ε_sky · σ · T_a⁴
L_surr = ε_w · σ · T_surr⁴                        # neighbouring surfaces
L_in  = ψ_i · L_sky + (1 − ψ_i) · L_surr
L_out = ε_i · σ · T_s⁴
```

On the first pass set `T_surr = T_a`. After the first `T_s` solve, recompute `L_surr` from the neighbourhood mean `T_s` and re-solve once. **Two passes only.** A third pass changes results by < 0.05 K (`T02` asserts this).

**Net all-wave:**

```
Q* = S_abs + ε_i · L_in − ε_i · σ · T_s⁴
```

### 3.5 Wind field and ventilation

We model airflow as **mass-conserving flow through a porous medium** — a Darcy analogue where buildings are near-impermeable and canopy is partially permeable. This is a *screening proxy*, not CFD, and every place it is surfaced in the UI or the pitch **MUST** say so.

```
Solve:   ∇·( φ ∇p ) = 0

BCs:     p = p_in    on the windward edge     (from meteorological wind direction)
         p = 0       on the leeward edge
         ∂p/∂n = 0   on the two lateral edges

Flux:    q = −φ ∇p                      [porosity-weighted volume flux]
Speed:   |u| = |q| / max(φ, φ_min)      [interstitial speed]
```

`p_in` is chosen by a single scaling pass so that the area-mean `|u|` over open cells equals the measured `U∞`. (Solve once with `p_in = 1`, measure mean open-cell speed `u₁`, then scale `p ← p · U∞/u₁`. The system is linear so this is exact.)

**Porosity table:**

| Surface | φ |
|---|---|
| open ground, road, water | 1.00 |
| low fence / hedge | 0.75 |
| tree canopy (mature, full crown) | 0.70 |
| green wall | 0.90 |
| building | **0.02** |

⚠ **`E01` — do not use φ = 0 for buildings.** A cell fully enclosed by zero-porosity neighbours makes the matrix singular and `splu` raises `RuntimeError: Factor is exactly singular`. Use `φ_min = 0.02` and additionally add `1e-9` to the diagonal. `T03` builds a deliberately enclosed courtyard and asserts the solve succeeds.

**Ventilation restriction index:**

```
V_i = clamp( 1 − |u_i| / U∞ , 0 , 1 )
```

**Aerodynamic resistance** (this is where wind couples back into temperature):

```
z_rel = max(2.0 m, 10 · z0m)                 # height above displacement plane
z_ref = d + z_rel                            # absolute exchange height
r_a = ln(z_rel/z0m) · ln(z_rel/z0h) / (k_vk² · u_ref)
k_vk = 0.41 ,  z0h = 0.1 · z0m
```

`z_ref` is surface-dependent. **Do not substitute a universal absolute `z = 2 m`:** for buildings and tree canopy, `d > 2 m`, which makes `ln((z − d)/z0)` undefined. The `10·z0m` floor keeps the reference above the roughness sublayer; the 2 m floor retains the pedestrian-scale convention over smooth ground. `u_ref` is the local porous-flow speed ratio multiplied by the meteorological neutral-log wind evaluated at `z_ref`; record the meteorological measurement height as `wind_measurement_height_m` in `meta.json` (default 10 m only when the source does not report it). `T31` asserts finite positive `r_a` for every surface class and permitted parameter combination.

| Surface | z0m [m] | d [m] |
|---|---|---|
| water | 0.0002 | 0 |
| smooth paved | 0.005 | 0 |
| grass / low veg | 0.030 | 0.10 |
| low buildings (< 10 m) | 0.500 | 3.0 |
| tree canopy | 0.800 | 5.0 |

⚠ **`E02` — floor the wind speed.** In a deep courtyard the solved `u_ref` can approach zero, `r_a → ∞`, the sensible-heat denominator collapses, and `T_s` explodes past 400 K. **MUST** apply `u_ref = max(u_ref, 0.30)` m s⁻¹ before computing `r_a`. Physically this represents residual buoyant and mechanical mixing that a 2D potential-flow model cannot represent. `T04` asserts `T_s < 350 K` everywhere for every block.

### 3.6 Surface temperature — closed form

**Storage flux `G`** via the Objective Hysteresis Model (Grimmond & Oke, 1999):

```
G = a1 · Q* + a2 · (dQ*/dt) + a3
```

| Surface class | a1 | a2 [h] | a3 [W m⁻²] |
|---|---|---|---|
| asphalt / road | 0.36 | 0.23 | −19.3 |
| concrete / roof | 0.34 | 0.32 | −27.4 |
| bare soil | 0.38 | 0.56 | −27.3 |
| short grass | 0.32 | 0.54 | −27.4 |
| tree canopy | 0.11 | 0.11 | −12.3 |
| water | 0.50 | 0.21 | −39.1 |

`dQ*/dt` is evaluated analytically from the solar geometry: compute `Q*` at t−30 min and t+30 min and difference. At 14:00 it is negative (past solar noon), which is exactly why the hysteresis term matters.

**Latent flux `LE`** via Priestley–Taylor:

```
LE = Ω · (Δ_svp / (Δ_svp + γ)) · (Q* − G)

Ω     = α_PT · f_veg · β_soil        (open water: α_PT · 1.0 · 1.0)
α_PT  = 1.26
γ     = 66 Pa K⁻¹
e_s(T)     = 610.8 · exp(17.27·T_c / (T_c + 237.3))        [Pa], T_c in °C
Δ_svp(T)   = 4098 · e_s(T) / (T_c + 237.3)²                [Pa K⁻¹]
```

Impervious surfaces: `f_veg = 0` → `LE = 0`. Do not add a "wet pavement" term; it is not in scope and adds a fourth tunable.

**The energy balance.** `Q* = H + LE + G` with `H = ρ c_p (T_s − T_a) / r_a`. Substituting and linearising the outgoing longwave about air temperature — `εσT_s⁴ ≈ εσT_a⁴ + 4εσT_a³(T_s − T_a)` — yields a closed form with no iteration:

```
                S_abs + ε·L_in − ε·σ·T_a⁴ − LE − G
    T_s = T_a + ───────────────────────────────────
                     4·ε·σ·T_a³ + ρ·c_p / r_a
```

⚠ `LE` and `G` both depend on `Q*`, which depends on `T_s`. Run **one Picard iteration**: evaluate `Q*` at `T_s = T_a`, compute `G` and `LE`, solve for `T_s`, recompute `Q*`, `G`, `LE`, solve again. Stop. `T02` asserts the third iteration moves `T_s` by less than 0.05 K.

⚠ **`E06` — clamp before you transcendental.** `e_s(T)` and `ε_sky` involve exponentials and logs. If any ingested temperature is a fill value (−9999, 0 K, NaN), the whole field becomes NaN and the map renders black with no error. **MUST** clamp every ingested temperature to `[250 K, 340 K]` at the pipeline boundary and raise a hard error if more than 0.5% of cells needed clamping.

### 3.7 Air temperature field — the sparse solve

Energy balance over a canopy-layer slab of depth `h_slab = 10 m`:

```
    u·∇T_a  −  κ_h ∇²T_a  =  (T_s − T_a)/τ_c  −  (T_a − T_bg)/τ_v

    τ_c = r_a · h_slab          ← derived, not tuned
    τ_v                          ← tuned (§2.3)
    κ_h                          ← tuned (§2.3)
```

Note `τ_c = r_a · h_slab` falls straight out of `H = ρc_p(T_s − T_a)/r_a` divided by `ρ c_p h_slab`. It is **not** a free parameter, and saying so is worth doing when someone asks how many knobs you have.

**Discretisation — MUST use first-order upwind for advection and central differences for diffusion.**

```
advection, x:   u > 0 :  u·(T_ij − T_{i-1,j}) / Δ
                u < 0 :  u·(T_{i+1,j} − T_ij) / Δ
                (same form in y with v)

diffusion:      κ_h · (T_{i+1,j} + T_{i-1,j} + T_{i,j+1} + T_{i,j-1} − 4·T_ij) / Δ²
```

Assembling row `j` of `A`:

```
diag       =  (|u|+|v|)/Δ  +  4κ_h/Δ²  +  1/τ_c  +  1/τ_v
west  nbr  = −max(u,0)/Δ  −  κ_h/Δ²
east  nbr  = −max(−u,0)/Δ −  κ_h/Δ²
north nbr  = −max(v,0)/Δ  −  κ_h/Δ²
south nbr  = −max(−v,0)/Δ −  κ_h/Δ²
b          =  T_s/τ_c  +  T_bg/τ_v
```

**Why upwind, specifically.** With upwind, every off-diagonal entry is ≤ 0 and the diagonal strictly dominates. `A` is therefore an **M-matrix**: it is guaranteed non-singular, and the solution obeys a discrete maximum principle — no air temperature can appear outside the range spanned by the sources and boundary values. Central differencing on advection at our cell Péclet number (`Pe = uΔ/κ ≈ 2.5·5/4 ≈ 3`) produces a checkerboard oscillation (`E03`) that looks like a rendering bug and will waste a day. Do not "improve" this to second-order without adding a flux limiter.

**Boundary conditions:**

- Edge cell where the flow enters (`u·n̂ < 0`): Dirichlet, `T = T_bg`.
- Edge cell where the flow leaves: zero-gradient (fold the ghost cell into the diagonal).
- Determine per-edge-cell from the solved wind field, not from the nominal wind direction — near buildings the edge flow can reverse.

**Solving:**

```python
from scipy.sparse import csc_matrix
from scipy.sparse.linalg import splu
lu = splu(A.tocsc())        # ~50–150 ms for 10,000 unknowns, 50,000 nnz
T_a = lu.solve(b)           # ~8 ms
```

Keep the `lu` object alive. §5 depends entirely on being able to back-substitute 8,000 more times cheaply.

### 3.8 Mean radiant temperature

MRT is what a person actually feels, and it is where the interesting trade-off lives. Six-directional formulation for a standing person at 1.1 m:

```
K_abs = a_k · [ f_p · S_dir · f_sun
              + ψ_ped · S_dif
              + F_gnd · α_gnd · S_inc_gnd
              + Σ_lat F_lat · α_wall · S_inc_wall ]

L_abs = ε_p · [ ψ_ped · L_sky
              + F_gnd · ε_gnd · σ · T_gnd⁴
              + Σ_lat F_lat · ε_w · σ · T_wall⁴ ]

T_mrt = ( (K_abs + L_abs) / (ε_p · σ) ) ^ 0.25
```

with `a_k = 0.70` (human shortwave absorptivity), `ε_p = 0.97`, `f_p = 0.22` (projected area factor, standing, azimuth-averaged), `F_gnd = 0.5·(1 − ψ_ped)` … view factors summing to 1.

#### The cool-pavement paradox — worked, because this is the detail that proves the model is real

Raising pavement albedo from 0.12 to 0.40 under `S_inc = 850 W m⁻²`:

```
Reflected flux from the ground rises by   Δα · S_inc = 0.28 × 850 = 238 W m⁻²
The pedestrian intercepts a fraction      F_gnd ≈ 0.5, absorptivity a_k = 0.70
  → shortwave absorbed by the person      +238 × 0.5 × 0.70 ≈ +83 W m⁻²

Ground surface temperature falls by       ≈ 8 K
Longwave emitted by the ground falls by   4εσT³ · ΔT = 4 × 0.95 × 5.67e-8 × 320³ × 8
                                          ≈ 56 W m⁻²
  → longwave absorbed by the person       −56 × 0.5 × 0.97 ≈ −27 W m⁻²

NET on the person:  +83 − 27 = +56 W m⁻²   →   T_mrt rises several kelvin
```

**A high-albedo pavement cools the surface and warms the pedestrian standing on it.** This is a real, published effect. It is the single most convincing sign to a technical judge that the simulation is a model rather than a lookup table, and it costs us nothing to include. `T05` asserts the sign of this effect for a synthetic open plaza.

Corollary the UI must express: cool pavement is a good intervention *for reducing building cooling load and surface storage*, and a poor one *directly under pedestrians*. The optimizer will discover this on its own once exposure is population-weighted, which is a satisfying thing to point at during the demo.

### 3.9 Thermal stress and the objective

Use **UTCI** (Universal Thermal Climate Index), Bröde et al. 2012 — the published 6th-order polynomial. **MUST** use the `pythermalcomfort` implementation (`pythermalcomfort.models.utci`), not a hand-rolled approximation. It takes `(tdb, tr, v, rh)` = air temperature, mean radiant temperature, wind at 10 m, relative humidity. It is pure arithmetic and vectorises fine over 10,000 cells.

```
UTCI_i  = utci(tdb=T_a_i, tr=T_mrt_i, v=u10_i, rh=RH)
Φ_i     = max(0, UTCI_i − 26)          [K above the "no thermal stress" ceiling]
```

26 °C is the published upper bound of the UTCI *no thermal stress* band (9–26 °C). Using it as the zero point means `Φ` has a real interpretation rather than being an invented index.

**The objective:**

```
    E  =  Σ_i  P_i · Φ_i · D_i          [person · K · hours]
```

Read aloud: *person-degree-hours of heat stress*. A 46 °C empty rooftop scores near zero. A 42 °C bus stop scores enormously. That inversion is the entire human-centric argument and it is one line of code — provided `P` exists, which is §11.7 and which nothing in the original deck sources.

### 3.10 The thermal fingerprint

Five normalised mechanism scores per cell. Each is a genuine ratio out of the energy balance, **not** an ML attribution — you can show the arithmetic on a whiteboard.

```
R  radiation load           S_abs / (S_abs + ε·L_in)
H  heat-storage intensity   G / Q*
E  ET deficit               1 − LE / LE_potential      (LE_potential = Ω_max PT rate)
V  ventilation restriction  from §3.5
A  anthropogenic heat       Q_anth / Q*                (proxy, §11.6)

each min-max normalised across the block, then clipped to [0,1]
```

Two cells at 44 °C with fingerprints `[0.92 0.74 0.21 0.30 0.11]` and `[0.53 0.48 0.72 0.91 0.18]` require different interventions, and the reason is visible in the numbers. **This is the pitch.** Everything else in this document exists to make that sentence demonstrable rather than assertable.

**Dominant mechanism** for the inspector panel: take the top component; if the top two are within 0.12 of each other, name both ("radiative + storage").

---

## §4 · Numerical methods — the solver contract

Everything in §3 reduces to two sparse linear solves and a pile of vectorised per-cell arithmetic. This section pins the numerical guarantees the rest of the system relies on.

### 4.1 The two operators

| Operator | Equation | Structure | Reused for |
|---|---|---|---|
| `A_air` | §3.7 advection–diffusion–relaxation | 5-point, M-matrix, non-symmetric (advection) | air temperature, and every influence kernel in §5 |
| `A_flow` | §3.5 `∇·(φ∇p) = 0` | 5-point, M-matrix, **symmetric** | wind field, and the ventilation sensitivity map in §6.2 |

Both are assembled once per block and factorised once. `A_air` is factorised with `splu` (non-symmetric); `A_flow` **SHOULD** use `scikit-sparse`'s CHOLMOD if available and fall back to `splu` otherwise.

### 4.2 Guarantees we depend on — MUST hold

1. **Non-singularity.** Both matrices are strictly diagonally dominant with non-positive off-diagonals. Guaranteed provided `φ_min > 0` (`E01`) and `τ_v` finite.
2. **Discrete maximum principle.** No solved air temperature lies outside `[min(T_s, T_bg), max(T_s, T_bg)]`. `T06` asserts this on every solve in CI. A violation means somebody changed the discretisation.
3. **Baseline linearity.** For a fixed wind field and fixed baseline `r_a`, `A_air,0` does not depend on `T_a`. This is what makes §5 possible. Interventions that change porosity, roughness or displacement can change the accurate operator; the fast path deliberately uses `A_air,0` plus the §6 corrections, while `POST /simulate` reassembles and re-solves the modified operator. **Any change that makes the baseline operator depend on the solution invalidates every kernel and MUST bump `KERNEL_VERSION`.**

⚠ Note the deliberate ordering: `r_a` depends on the *wind* field, not on the temperature field. If someone adds a buoyancy correction that makes `r_a` depend on `T_s − T_a`, linearity dies. If you genuinely need that, freeze `r_a` at the baseline solution and treat the buoyancy term as a §6 correction — do not let it into `A_air`.

### 4.3 Determinism — MUST

The whole pipeline is deterministic given `(grid.bin, meta.json, seed)`. Enforced by:

- `PYTHONHASHSEED=0` in every entry point.
- All RNG through `numpy.random.default_rng(seed)` passed explicitly. **Never** `np.random.*` module-level.
- Sparse assembly in a fixed order (COO built from index arrays, not from dict iteration).
- `float64` throughout the physics; `float32` only at the serialisation boundary.

`T07` runs the full baseline twice and asserts a byte-identical `baseline.json`. This is what lets §20 benchmarks be reproducible and lets §25 exit tests mean something.

### 4.4 Performance envelope

| Step | Budget | Notes |
|---|---|---|
| SVF + shadow rasters | < 4 s | vectorised marching, once per block |
| `A_flow` assemble + factorise + solve | < 300 ms | |
| `A_air` assemble + factorise | < 250 ms | |
| single `A_air` back-substitution | < 3 ms | this × 8,000 is the §5 precompute |
| full baseline (everything above) | **< 15 s** | `T08` |
| kernel precompute | **< 90 s** | `T09` |

If the full baseline exceeds 15 s, something is looping in Python. Profile before optimising anything else.

---

## §5 · The kernel engine — the central mechanism

This is the module that makes the product possible. **It is written first, before a single pixel of frontend.** It is the deck's "Thermal Influence Graph", finally given a definition.

### 5.1 The problem it solves

Placing a tree must repaint the thermal field in under one frame (16.7 ms), *and* the optimizer must evaluate ~10,000 candidate portfolios in seconds. Re-solving §3.7 per interaction costs ~300 ms and per optimizer evaluation makes the run take 50 minutes.

The naive fix — train a neural surrogate on simulation outputs — is wrong here for two reasons:

1. **Circular dependency.** The surrogate needs the accurate model to already exist and to have generated a training set. That serialises two workstreams and pushes the game's core feel to the end of the critical path.
2. **Drift.** A surrogate is approximate. On stage, hover says `−3.8%`, the judge clicks, the accurate solve says `−1.9%`, and the project's credibility is gone in one second. There is no recovering from that in a Q&A.

### 5.2 The mechanism

From §4.2(3), the **baseline-frozen** operator `A_air,0` is constant. Within that linear subproblem, an intervention at cell `j` changes only the local source term:

```
    A₀·T = b           b_j = T_s,j / τ_c,0 + T_bg / τ_v

    intervention changes T_s at j by  δT_s
    ⇒  δb_j = δT_s / τ_c,0,j
    ⇒  δT_a = A₀⁻¹ · e_j · (δT_s / τ_c,0,j)
             = g_j · δT_s

    where  g_j = (A₀⁻¹ e_j) / τ_c,0,j
          units: K_air per K_surface
```

**The spatial shape `g_j` is independent of which intervention was placed while `A_air,0` is fixed.** Only the scalar strength `δT_s` differs between a tree, a cool roof and a water body. This is exact for the baseline-linear subproblem:

```
    ΔT_a field  =  g_j  ×  s[type][j]

    g_j        geometry — one patch per placeable cell        (kernels.bin)
    s[type][j] strength — one float per (type, cell)          (source.bin)
```

Multi-cell interventions (a water body spanning 4 cells, a cool roof spanning a whole building) are the **sum** of their per-cell sources within the baseline-linear subproblem. The §6 corrections account for the deliberately retained interactions; the accurate path re-solves the changed state.

```
OFFLINE  (once per block, < 90 s)
  A₀·T=b ──factorise──▶ LU ──solve e_j, divide by τ_c,0,j──▶ g_j ──truncate,quantise──▶ kernels.bin
  10,000 unknowns      reused 8,000×               per placeable cell        ~3 MB gzipped
                                                                                   │
RUNTIME  (every pointer-move, < 0.05 ms)                                  shipped to browser
  hover cell j ──index lookup──▶ patch g_j ──scale by s[t][j], scatter-add──▶ ΔT ──▶ GPU
```

The Green's-function step is an exact factorisation of the baseline-linear air operator. The complete preview is nevertheless a **controlled approximation** because patches are truncated and quantised, the UTCI gate is frozen, and ventilation, shade and humidity interactions use the §6 fast corrections. The contract is therefore empirical and explicit: `T12` and `T30` MUST keep preview error within the stated bounds and preserve sign. Never claim that preview and accurate results are structurally incapable of disagreeing.

### 5.3 Truncation — adaptive, not fixed

⚠ **`E05`** A fixed 25 × 25 patch is wrong. The Green's function of an advection–diffusion operator is **anisotropic**: it decays fast upwind and crosswind but has a long downwind plume. A symmetric box clips the plume and produces a visible hard edge in the rendered field, and — worse — silently under-counts the benefit of upwind placements, which biases the optimizer.

Use an **adaptive per-cell bounding box**:

```python
def truncate(g, target_mass=0.97):
    # g is the full 100x100 response field for source cell j
    absg = np.abs(g)
    total = absg.sum()
    # grow a box from the source cell until it captures target_mass of |g|
    box = grow_box_until(absg, center=j, fraction=target_mass)
    captured = absg[box].sum() / total
    assert captured >= target_mass
    return box, g[box]
```

Record the captured fraction per patch. **MUST** assert the *minimum* captured fraction across all patches is ≥ 0.95 and the mean is ≥ 0.97. Emit both into `meta.json`. `T10`.

Typical resulting boxes with a 2.5 m s⁻¹ westerly: about 19 crosswind × 44 downwind cells, i.e. ~840 values, not 625. Budget accordingly.

### 5.4 Quantisation

```
value_int16 = round( ΔT_a / scale )        scale = 1e-3 K per LSB
```

⚠ **`E07`** `int16` saturates at ±32.767 K. A unit source (`δT_s = 1 K`) never produces `ΔT_a` above ~0.3 K, so this is safe — **but** the precompute **MUST** assert `max|g| · scale⁻¹ < 30000` and raise if not, rather than silently wrapping and painting one patch with wild colours.

Quantisation error is ±0.0005 K per cell. Over an 840-cell patch, worst-case accumulated error on a summed metric is ~0.4 mK — three orders of magnitude below anything visible or decision-relevant. Document this so nobody "improves" it to float32 and quadruples the download.

### 5.5 The exposure kernel — what the optimizer actually uses

The optimizer does not need the ΔT field; it needs the scalar `ΔE`. Differentiating §3.9:

```
ΔE  ≈  Σ_i  P_i · D_i · s_i · [ (∂UTCI/∂T_a)_i · ΔT_a,i  +  (∂UTCI/∂T_mrt)_i · ΔT_mrt,i ]

    s_i = 1 if UTCI_i > 26 else 0            ← the threshold gate
```

Both partials are obtained by finite-differencing `pythermalcomfort.utci` once per cell at baseline (±0.1 K). Typical values: `∂UTCI/∂T_a ≈ 0.75–0.90`, `∂UTCI/∂T_mrt ≈ 0.15–0.25`.

Because that is a **linear functional of the ΔT field**, the whole thing collapses to one precomputed scalar per (type, cell):

```
ΔE[type][j]     5 types × 10,000 cells × float32  =  200 KB
```

⚠ **Known approximation, and it MUST be documented in the UI's methods panel.** The gate `s_i` is frozen at baseline. If an intervention pushes a cell from UTCI 26.3 down to 25.4, the linearised model keeps counting a shrinking positive contribution that should have gone to zero. The error is bounded by the contribution of cells within ±1 K of the threshold, which is typically < 1.5% of `E`. The **accurate** path (`POST /simulate`) recomputes the gate properly. `T11` measures this discrepancy on 200 random portfolios and asserts it stays under 2%.

### 5.6 The MRT kernel — computed live, not stored

`ΔT_mrt` is short-range: it comes from view factors within ~4 cells plus the local surface temperature change. Storing a 9 × 9 patch per (type, cell) would cost another 8 MB for no benefit.

**Compute it in the worker on demand.** For a placement at `j`, recompute `T_mrt` for the 81 cells in the 9 × 9 neighbourhood using §3.8 with the modified `α`, `f_sun` and `T_s`. That is 81 evaluations of a closed-form expression — under 10 µs. This is also what makes the cool-pavement paradox show up correctly in the live preview rather than only in the accurate solve.

### 5.7 Precompute algorithm — full

```python
def build_kernels(grid, params) -> KernelBundle:
    A_air = assemble_air_operator(grid, params)     # §3.7
    lu = splu(A_air.tocsc())

    placeable = placeable_mask(grid)                # any tool can act here
    idx = np.flatnonzero(placeable)                 # ~8,000

    patches, index = [], []
    for j in idx:                                   # ~8,000 back-substitutions
        e = np.zeros(N); e[j] = 1.0
        g = (lu.solve(e) / grid.tau_c_baseline[j]).reshape(H, W)  # ~2 ms each
        box, data, captured = truncate(g, 0.97)
        assert np.abs(data).max() < 30.0            # E07
        patches.append(quantise(data, 1e-3))
        index.append((j, *box, captured))

    source = build_source_table(grid, params)       # δT_s per (type, cell), §5.8
    dE     = build_exposure_kernels(patches, index, source, grid)   # §5.5

    return KernelBundle(patches, index, source, dE, meta=...)
```

Wall time ≈ 8,000 × 2 ms ≈ 16 s for the back-substitutions, plus truncation. Comfortably inside the 90 s budget (`T09`).

**Parallelise** the back-substitution loop with `joblib` over cores if you want it faster, but the `lu` object is not picklable — use `threading` (SuperLU releases the GIL during solve) rather than `multiprocessing`.

### 5.8 The source table `s[type][j]`

For each tool type and each cell, apply the tool's property deltas (§7) and recompute `T_s` at that single cell via §3.6. The difference is the source strength:

```
s[type][j] = T_s_after(j) − T_s_before(j)          [K]
```

This is a purely local computation — 5 × 10,000 closed-form evaluations, well under a second. It is also where legality is decided: `s[type][j] = NaN` marks "this tool cannot be placed here", and the frontend uses exactly that mask to grey out illegal cells (§18.3). One source of truth for legality; no duplicated rules in the UI.

**The vertical coupling factor — MUST NOT be omitted.** Our air solve (§3.7) represents a slab at pedestrian level. A roof at 12 m does **not** inject heat into that slab the way a road surface does; its plume mixes into the boundary layer above and only partially reaches the street. Ignoring this would make cool roofs look far better at street level than they are, which is a physically wrong result the optimizer would then chase.

```
s[type][j]  ×=  c_vert(j)

c_vert = 1.00                            ground, road, footway, water, canopy
c_vert = exp( −h_j / h_mix )             roof cells,  h_mix = 14 m
         → 12 m roof: 0.42   ·   4 m roof: 0.75   ·   25 m roof: 0.17
```

`h_mix` is a mixing depth, not a fourth free parameter — set it to `h_slab + mean building height / 2` and record it in `meta.json`. This is a coarse treatment of a genuinely 3D process and §29.1 lists it as such.

⚠ **The honest consequence, and it is a good one for the demo:** cool roofs score modestly on *pedestrian* exposure and strongly on *surface temperature and building cooling load*. That is the real finding in the literature, and it means the optimizer will correctly prefer trees and pavement near people while still choosing roofs for the block-scale metrics. If your early results show cool roofs dominating the pedestrian objective, `c_vert` is missing.

### 5.9 Exit test — the gate for the entire project

**Do not start any downstream work until this passes.** `T12`:

```
Generate 200 random legal intervention portfolios (5–60 items, mixed types).
For each, compute ΔE two ways:
   (a) kernels + the three §6 corrections
   (b) a full re-solve of §3 from scratch with the interventions applied
Assert:
   • mean |relative error| on ΔE          < 2 %
   • max  |relative error| on ΔE          < 5 %
   • sign agreement                       100 %   ← no exceptions
   • per-cell RMS error on the ΔT field   < 0.05 K
```

If this fails, the engine is wrong and no amount of frontend polish will save the demo. If sign agreement fails even once, find that portfolio and understand it before continuing — it is almost always a ventilation-feedback case (§6.2) and it is the most interesting bug you will hit.

---

## §6 · Nonlinear corrections

Pure superposition means interventions never interact — which flatly contradicts one of the project's strongest claims, that the best *portfolio* is not the best individual pieces. This section resolves that contradiction with exactly **three** explicit second-order terms. Each is cheap, each is physically real, each is defensible in one sentence, and each produces a visible moment in the demo.

⚠ Resist adding a fourth. Every correction costs preview latency and adds a place for the preview and the accurate path to diverge.

### 6.1 Shade saturation

**Why it's real:** two tree crowns over the same cell do not shade it twice.

```
WRONG:   σ_sh = Σ_k s_k                    can exceed 1
RIGHT:   σ_sh = 1 − Π_k (1 − s_k)
```

**Implementation:** the worker keeps a per-cell `shade_stack` (list of contributing crown fractions). Placement pushes, undo pops. Recompute `σ_sh` for the ~50 affected cells, and rescale that cell's source strength `s[tree][j]` by the ratio of marginal shade gained to the shade a lone tree would have provided.

**Demo consequence:** planting a second tree beside the first visibly returns less benefit than the first did, and the readout says so. Judges notice diminishing returns being modelled.

### 6.2 Ventilation feedback — the important one

**Why it's real:** canopy reduces porosity (§3.5), which slows airflow, which raises `r_a`, which reduces sensible heat removal, which *warms* downstream cells. It is nonlinear (porosity multiplies) and directional (only downwind cells are affected).

**This is the mechanism behind "DO NOT PLANT HERE", which is the best twenty seconds in the demo.**

Two paths, and they must agree in sign:

**Fast path (preview, < 0.1 ms).** Precompute a **ventilation sensitivity map** using exactly the same Green's-function trick on `A_flow`:

```
For each placeable cell j:
    ∂E/∂φ_j  =  the change in total exposure per unit change in porosity at j
Computed as:  perturb φ_j, the flow response is  A_flow⁻¹ · (∂/∂φ_j) applied,
              propagate to |u| → r_a → T_s → (via the air kernel) → ΔE
Stored as one float32 per cell:  vent.bin,  40 KB
```

Preview then adds `Δφ_j · (∂E/∂φ)_j` to the kernel estimate. Because it is a first-order sensitivity, it is accurate for one or two trees and degrades for a dense cluster — which is exactly the regime where the warning should fire anyway.

**Accurate path (`POST /simulate`).** Re-solve `A_flow` with the modified porosity field, then re-solve `A_air`. Two sparse solves, ~300 ms total. This is the number that goes on the record.

**Warning trigger** (§18.4):

```
fire warning if   Δφ_j · (∂E/∂φ)_j  >  0.35 × |kernel benefit at j|
```

i.e. the airflow penalty eats more than a third of the cooling benefit. Below that threshold it is a cost, not a warning — do not cry wolf.

⚠ **The honest limitation, and you must say it out loud:** §3.5 is potential flow through a porous medium. It has no turbulence, no separation, no vertical exchange. It gets the *pattern* of channelling and sheltering right and the *magnitude* approximately. Call it a screening proxy every single time it appears. A judge who hears you volunteer the limitation stops attacking it; a judge who catches you hiding it does not.

### 6.3 Humidity saturation

**Why it's real:** a water body raises local vapour pressure, which reduces the vapour-pressure deficit, which suppresses evapotranspiration from vegetation placed beside it. Two cooling mechanisms that partially cancel.

```
Δq_local  =  Σ_water  w_evap · exp(−d / λ_q)          λ_q = 25 m
LE_i     ×=  (1 − β_q · Δq_local)                      β_q ≈ 0.4, clamped to [0.5, 1.0]
```

**Implementation:** maintain a `humidity_plume` field (one float per cell) updated on water placement; scale `s[tree][j]` and `s[green][j]` by the factor before applying the kernel.

**Demo consequence:** ringing a pond with trees returns visibly less than the same trees spread out. That is a genuinely non-obvious planning insight and it comes free from modelling the physics properly.

### 6.4 Application order — MUST

Corrections are not commutative. Fixed order, both in the worker and in the server-side accurate path:

```
1. compute base source strengths  s[type][j]
2. apply humidity saturation      (scales LE-driven strength)
3. apply shade saturation         (scales shading-driven strength)
4. scatter-add scaled kernels     → ΔT_a field
5. recompute local MRT             (§5.6, 9×9 neighbourhoods)
6. add ventilation feedback        (fast: sensitivity map · accurate: re-solve)
7. evaluate ΔE                     (§5.5 gate, or full recompute on accurate path)
```

Encode this order as a single function `apply_portfolio(state, portfolio)` in **one** place, shared conceptually between `simulation/interventions.py` and `web/worker/portfolio.ts`. `T13` runs the same 200 portfolios through both implementations and asserts agreement to 1e-4 — this is the test that stops the two codebases drifting apart, and it **MUST** run in CI.

---

## §7 · Intervention catalogue

Five tools. Each one moves physics terms; **none** of them has a hardcoded temperature effect.

### 7.1 The table

| Tool | id | Property deltas | Cost (paise) | Water (L/day) | Land (m²) | Legal on |
|---|---|---|---|---|---|---|
| **Tree** | `tree` | `f_veg += 0.55`, `LAI += 3.0`, crown r = 4 m → `σ_sh` contribution 0.78 within crown, `φ ×= 0.70`, `α −= 0.02`, `z0m → 0.8`, `d → 5.0`, OHM class → canopy | 4 000 000 | 200 | 20 | ground, verge, parking, footway ≥ 2 m wide |
| **Water body** | `water` | `α → 0.06`, `ε → 0.96`, `f_veg → 0`, `Ω → 1.26` (open water), OHM class → water, `z0m → 0.0002`, raises `Δq` (§6.3) | 50 000 000 per 100 m² | 1 800 | 100 | contiguous open ground, **min 4 cells** |
| **Cool roof** | `roof` | `α: 0.15 → 0.65`, `ε → 0.90`, OHM class unchanged | 20 000 000 per building | 0 | 0 | all roof cells of one building, **all-or-nothing** |
| **Cool pavement** | `pavement` | `α: 0.12 → 0.40`, `ε → 0.93`, OHM class unchanged | 10 000 000 per 100 m² | 0 | 0 | road, footway, parking |
| **Green infrastructure** | `green` | `f_veg += 0.35`, `LAI += 1.5`, façade `α += 0.08`, `φ ×= 0.90`, OHM class → grass | 15 000 000 per 50 m² | 600 | 10 | building façade cells, roadside strips |

### 7.2 Sourcing — MUST be done before presenting

⚠ **The cost figures above are placeholders inherited from planning conversation. They are not cited.** Every row needs a real source before the pitch:

- Tree planting + 3-year establishment: municipal greening tender or CPWD Schedule of Rates.
- Cool-roof coating: ₹/m² from a supplier quote or a published retrofit study.
- Cool pavement: high-albedo surfacing ₹/m² from a PWD rate schedule.
- Water requirement per tree: local horticulture department guidance for the species and climate.

Put them in `data/costs.yaml` with a `source:` and `retrieved:` field on **every** number, and render the source in the UI's methods panel. When a judge asks "where did ₹40,000 per tree come from?", the answer is a citation, not a shrug. This is a 90-minute job that measurably raises the score.

### 7.3 Placement geometry

| Tool | Footprint | Multi-cell handling |
|---|---|---|
| tree | 1 cell source; crown shade over r = 4 m (≈ 5 cells) | one source, multi-cell shade stamp |
| water | ≥ 4 contiguous cells, flood-fill from the click within a drag rectangle | sum of per-cell sources |
| roof | every roof cell of `building_id` at the click | sum of per-cell sources |
| pavement | brush, 4 cells (100 m²) per application | sum of per-cell sources |
| green | 2 cells (50 m²) per application | sum |

### 7.4 Legality — one source of truth

Legality is `!isnan(s[type][j])` from §5.8. **MUST NOT** be re-implemented in the frontend. The frontend receives the legality mask as a bitfield in the bundle and greys out illegal cells the instant a tool is armed (§18.3).

Additional dynamic constraints, checked at commit time (not at hover):

| Rule | Reason | Error |
|---|---|---|
| tree spacing ≥ 3 m from another tree | crowns cannot overlap fully | `ERR_TOO_CLOSE` |
| water body must be contiguous ≥ 4 cells | a 25 m² pond is not a pond | `ERR_TOO_SMALL` |
| roof intervention idempotent per building | can't cool a roof twice | `ERR_ALREADY_APPLIED` |
| total cost ≤ budget | | `ERR_OVER_BUDGET` |
| total water ≤ cap | | `ERR_OVER_WATER` |
| total land ≤ cap | | `ERR_OVER_LAND` |

### 7.5 Extensibility contract

Adding a sixth tool **MUST** require touching exactly three places:

1. `simulation/interventions.py` — a dataclass with property deltas, cost, resources, legality predicate.
2. `data/costs.yaml` — costs with citation.
3. `web/game/tools/registry.ts` — icon, label, brush geometry.

If adding a tool requires touching the solver, the abstraction is wrong. `T14` adds a synthetic "white paint" tool at test time and asserts the full pipeline runs without solver changes.

---

## §8 · Population and exposure

### 8.1 Why this section exists

The headline metric is `E = Σ P_i · Φ_i · D_i`. **Nothing in the original pitch deck or the planning conversation sources `P`.** Without it, "human-centric optimization" is a slogan and the differentiating claim is unsupported. This is the single largest unclaimed gap in the project, and it is entirely buildable.

### 8.2 The proxy

An explicit, auditable, defensible OSM-derived proxy. Not a black box — a planner should be able to read the formula and agree with it.

```
P_raw(cell) =
      w₁ · Σ_POI  gaussian(d_POI, σ=25 m) · weight(POI_type)
    + w₂ · pedestrian_way_length_in_cell · class_weight(highway_type)
    + w₃ · Σ_buildings_overlapping  floor_area · occupancy(building_use) · exposure_share
```

**POI weights** (from `amenity`, `shop`, `public_transport`, `office`, `leisure` tags):

| Tag family | weight | rationale |
|---|---|---|
| `public_transport=platform`, `highway=bus_stop` | 10.0 | people stand still, outdoors, in the sun |
| `amenity=school`, `amenity=hospital`, `amenity=clinic` | 8.0 | vulnerable populations |
| `amenity=marketplace`, `shop=*` | 6.0 | high dwell, outdoors |
| `amenity=place_of_worship`, `leisure=park` | 4.0 | |
| `office=*`, `amenity=bank` | 2.0 | mostly indoors |

**Highway class weights:** `footway`/`pedestrian` 1.0, `residential`/`living_street` 0.6, `service` 0.3, `primary`/`secondary` 0.4 (people walk beside them), `motorway`/`trunk` 0.05.

**Occupancy** (persons per m² of floor area, from land-use tag): residential 0.03, commercial 0.08, retail 0.12, industrial 0.02, education 0.15.

**`exposure_share`** — the fraction of a building's occupants who are *outdoors near it* during the simulated hour. Default 0.10, i.e. one in ten. This is a modelling assumption; declare it in `meta.json`.

### 8.3 Calibration — MUST

```
Scale P so that   Σ_cells P  ==  ward_population × outdoor_fraction × hours
```

Take ward population from Census of India 2011 (or the most recent available) for the enclosing ward, `outdoor_fraction = 0.15`, `hours = 1` (we simulate one hour).

⚠ **`E20`** Without calibration, `P` is in arbitrary units and every "−24% exposure" claim is meaningless as an absolute. It is still valid as a *relative* comparison between policies (which is what §20.2 needs), but the demo says "person-hours" and that word obliges you to have real units. `T15` asserts `Σ P` is within a factor of 2 of the census-derived expectation.

### 8.4 Duration weight `D_i`

For the single-hour simulation, `D_i = 1` for all cells. The field exists so the time-of-day extension (§19.5) can weight morning/afternoon/evening differently without changing the objective's shape. **Do not delete it.**

### 8.5 What the exposure lens shows

`P_i · Φ_i · D_i` per cell — *not* `P_i` and *not* `Φ_i`. That product is the thing being minimised, and seeing it is the moment the human-centric argument lands: the 46 °C rooftop goes dark, the 42 °C bus stop lights up.

---

## §9 · The optimizer

### 9.1 Algorithm choice

**NSGA-II** (Deb et al. 2002) via `pymoo`. The decision space is discrete, spatial, combinatorial, non-convex and interacting — gradient methods do not apply and exhaustive search is astronomically large. Evolutionary multi-objective search is the standard tool for exactly this and is easy to defend.

⚠ Do not describe it as "AI". It is combinatorial optimization. Calling it AI invites the wrong question; calling it multi-objective evolutionary optimization invites the right one.

### 9.2 Encoding

**Variable-length genome, legal by construction:**

```
individual = [ (cell_index, tool_id, magnitude), ... ]     length 5 … 120
```

Sampling, crossover and mutation operate only on cells where `s[tool][cell]` is not NaN, so **every** individual is legal at every point in the search. No repair operator, no penalty terms, no wasted evaluations.

| Operator | Definition |
|---|---|
| **Sampling** | draw `n ~ U(5, 60)` items; for each, pick a tool by weight then a legal cell weighted by `|ΔE[tool][cell]|` (biased but not deterministic — pure random start wastes ~15 generations) |
| **Crossover** | spatial one-point: split the block along a random axis at a random position; child takes parent A's items on one side and parent B's on the other. Preserves spatial structure, which uniform crossover destroys. |
| **Mutation** | per item, with p = 0.15, one of: *jitter* (move to a random legal cell within 25 m), *retype* (change tool, if legal), *drop*, *duplicate-and-jitter*. Plus with p = 0.10 append a fresh random item. |
| **Duplicate handling** | two items on the same cell with the same tool → merge and cap magnitude |

### 9.3 Objectives and constraints

```
minimise    f₁ = E(portfolio)                  exposure, person·K·h
            f₂ = cost(portfolio)               paise
            f₃ = water(portfolio)              L/day
            f₄ = land(portfolio)               m²

subject to  cost  ≤ B
            water ≤ W
            land  ≤ L
```

⚠ **`E14` — normalise objectives before they reach NSGA-II.** Cost is ~10⁸, water ~10⁴, exposure ~10³. Raw magnitudes wreck crowding-distance computation and the front collapses onto whichever objective has the largest numeric range — typically producing a "solution" of 200 trees and nothing else. **MUST** map each objective to `[0, 1]` using the baseline and the single-objective optimum as the endpoints, and store the scaling in the result so it can be inverted for display.

Constraints are handled by **repair-at-sampling**, not by penalty: if an individual exceeds a cap, drop its lowest `ΔE`-per-unit-resource items until it fits. Deterministic, cheap, and it keeps the whole population feasible.

### 9.4 Performance

```
population 120  ×  80 generations  =  9,600 evaluations
per evaluation: ~40 patch scatter-adds (~34k mults)  +  weighted sum over 10,000 cells
              ≈ 250 µs vectorised in numpy
total ≈ 3–8 s wall clock
```

**MUST** evaluate the population as a batch (one `(120, H, W)` array operation per generation), not one individual at a time in a Python loop. That is the difference between 4 seconds and 4 minutes.

This number exists **only** because of §5. Against a server-side re-solve at 300 ms per evaluation the same run is 48 minutes.

### 9.5 Output — three named plans, not one

Extract three points from the Pareto front:

| Name | Selection rule |
|---|---|
| **Maximum cooling** | minimum `f₁` among feasible |
| **Balanced** | maximum-curvature knee of the (exposure, cost) projection, found by the largest perpendicular distance from the chord joining the two extremes |
| **Low resource** | minimum `f₂ + f₃` normalised, subject to `f₁` improving by at least 12% over baseline |

Returning one "optimal" answer would be a lie — there is no single optimum in a four-objective problem. Returning a trade-space is what turns "AI tells government what to do" into "decision-support tool exposing the trade-offs", which is both more honest and more impressive.

### 9.6 Progress streaming

`POST /optimize` streams **Server-Sent Events**, one per generation:

```
event: generation
data: {"gen": 14, "best_exposure": -0.187, "hypervolume": 0.412,
       "front_size": 38, "best_portfolio": [[4721,"tree",1], ...]}
```

The frontend renders the best-so-far portfolio every generation (§17, 8 fps) so the judge watches the search happen rather than watching a spinner. **MUST NOT** fake this with a canned animation — the whole point is that it is real. (A *recorded real run* as an offline fallback is fine and honest; see §27.)

### 9.7 Determinism and fallback

- Seeded RNG; the seed goes in the response so any run is reproducible.
- **MUST** ship `data/blocks/<id>/recorded_run.json` — a real optimizer run captured to disk. If the live run fails or the venue network dies, the UI replays it and labels it *"replay of run 2026-xx-xx"*. Never present a replay as live.

### 9.8 Constraint feasibility pre-check

⚠ **`E13`** If the budget is below the cheapest single item, NSGA-II returns an empty front and the UI shows nothing with no explanation. **MUST** validate before running:

```
if budget < min(tool costs):    400 ERR_INFEASIBLE_BUDGET
if water_cap < 0:               400 ERR_INVALID_CONSTRAINT
if no legal cell for any tool:  400 ERR_NO_LEGAL_PLACEMENT
```

Return a message naming the binding constraint and the minimum viable value.

---

## §10 · Uncertainty quantification

### 10.1 Why it earns its place

Every other team will report a point estimate. Reporting an interval — and being able to say *"Option A cools more on average but Option B is the safer investment"* — signals that you thought past the demo. It costs seconds of compute because of §5.

### 10.2 Method

Monte Carlo over the uncertain inputs. **200 draws** per recommended plan.

| Input | Distribution | Justification |
|---|---|---|
| `U∞` wind speed | lognormal, σ_ln = 0.35 about the record | day-to-day variability |
| wind direction | categorical over record ±30°, ±15°, 0°; weights ∝ von Mises(κ=8) | five-point approximation to the prevailing-flow regime |
| `S↓` | normal, σ = 6% | aerosol / thin cloud |
| `β_soil` | uniform [0.25, 0.75] | genuinely unknown |
| crown radius | normal, μ = 4 m, σ = 0.8 m | planting stock variation |
| achieved roof albedo | normal, μ = 0.65, σ = 0.07 | application quality, soiling |
| `κ_h` | lognormal about the calibrated value, σ_ln = 0.25 | it is a tuned parameter; own that |

**The wind draws are the expensive ones** — a new wind direction changes `A_air` and invalidates every wind-dependent response asset. Precompute five complete response sets (the record direction ± 15°, ± 30°), each containing `kernels.bin`, `source.bin`, `exposure.bin` and `vent.bin`, under `uq/wind-<deg>/` (§11.9, §12.4). Sample among those five directions using normalized von-Mises weights; do not interpolate packed kernel bytes or imply uncertainty outside this prevailing-flow sector. The top-level response files are byte-identical aliases/copies of the recorded-direction set used by the browser. `T32` enforces completeness, direction headers and alias identity. Five sets remain small enough for deployment, and the browser downloads only the default set.

### 10.3 Reporting

```
Balanced plan
  exposure reduction   −24.1 %
  90 % interval        [ −21.8 % , −26.0 % ]
  confidence           HIGH        (interval width < 5 pp)
```

Confidence bands: HIGH < 5 pp, MEDIUM 5–10 pp, LOW > 10 pp. Show the band, not just the label — a bare "HIGH" with no number is decoration.

### 10.4 What we do not claim

We do **not** claim calibrated predictive uncertainty. This is a sensitivity analysis over declared input distributions, which is a different and weaker thing. Say "sensitivity to input uncertainty" rather than "prediction interval" and no statistician in the room can object.

---

## §11 · The data pipeline

One real block, ingested once, emitted as a **static bundle**. Nothing in the demo makes a network call to a third party. Ever.

### 11.1 Choosing the block — do this first, it gates everything

Requirements, in priority order:

1. **Dense and genuinely hot** — high impervious fraction, low canopy. A leafy campus makes a boring demo.
2. **OSM building coverage ≥ 90%** of visible footprints, and **`building:levels` present on ≥ 40%**. Check before committing (`scripts/check_block.py`).
3. **A cloud-free Landsat 9 scene** exists within the last 18 months over the block, ideally in the pre-monsoon hot season.
4. **Recognisable** to a judge, or locally meaningful. A Guwahati block reads well at IIT Guwahati.
5. **Mixed land use** — a market, a school, a bus route, some open ground. This is what makes the population field interesting and gives the optimizer something to discover.

Candidate blocks **MUST** be scored in `docs/block-selection.md` with the numbers, not chosen by vibe. Pick three candidates, run the checker on all three, take the best.

### 11.2 Buildings

```
Overpass query:
  [out:json][timeout:60];
  ( way["building"](bbox); relation["building"](bbox); );
  out geom;
```

Height resolution, in order:

1. `height` tag → metres directly.
2. `building:levels` × 3.0 m + 1.0 m parapet.
3. **Fallback prior by `building` tag:** `house` 4 m, `residential`/`apartments` 12 m, `commercial`/`retail` 9 m, `industrial`/`warehouse` 8 m, `school` 9 m, default 7 m.

⚠ **`E11`** Every cell whose height came from the fallback **MUST** be flagged in a `height_inferred` mask stored in the bundle, and the count reported in `meta.json`. If more than 60% of building area is inferred, `scripts/check_block.py` **MUST** fail — pick a different block. Shadow geometry is wrong when heights are wrong, and shadows drive `f_sun`, which drives everything.

Rasterise footprints to the 5 m grid with `rasterio.features.rasterize`, `all_touched=False`, storing `building_id` per cell so cool-roof placement can act on a whole building.

### 11.3 Roads, paths and surfaces

```
Overpass: way["highway"](bbox);  way["landuse"](bbox);  way["natural"](bbox);
```

Buffer each way by a class-dependent half-width, union, rasterise:

| highway | half-width | surface class | α | z0m |
|---|---|---|---|---|
| motorway / trunk / primary | 7.0 m | asphalt | 0.10 | 0.005 |
| secondary / tertiary | 5.0 m | asphalt | 0.11 | 0.005 |
| residential / service | 3.5 m | asphalt | 0.12 | 0.005 |
| footway / pedestrian / path | 1.5 m | concrete paving | 0.20 | 0.005 |
| parking (`amenity=parking`) | polygon | asphalt | 0.10 | 0.005 |

Everything not covered by a building, road or water polygon is **open ground**, subdivided by NDVI in §11.4.

### 11.4 Land cover from Sentinel-2

Fetch the least-cloudy Sentinel-2 L2A scene within ±45 days of the Landsat scene. Compute NDVI from B08 (NIR) and B04 (red), resample 10 m → 5 m bilinear.

```
NDVI  <  0.10   →  bare / impervious      f_veg = 0.00
0.10 – 0.25     →  sparse vegetation      f_veg = 0.25
0.25 – 0.45     →  grass / shrub          f_veg = 0.55
>  0.45         →  dense canopy           f_veg = 0.85
NDWI >  0.20    →  water                  (overrides)
```

`canopy_frac` for shadow-casting is derived from NDVI over *non-building* cells only; rooftop vegetation is out of scope.

### 11.5 The thermal anchor — Landsat 9

⚠ **`E12`** Pick the scene **early** and verify it properly. The single most common failure here is discovering on presentation week that every candidate scene is 40% cloud.

```
Collection 2 Level-2, band ST_B10 (surface temperature), plus QA_PIXEL.
Accept only if:
   • cloud cover over the block bbox  <  5 %   (from QA_PIXEL bits 3,4 dilated by 2 px)
   • ST_QA (uncertainty band)  <  2.0 K  over  ≥ 90 %  of the block
   • acquisition local time within the hot season for the region
Shortlist THREE scenes. Store the chosen one's ID in meta.json.
```

Landsat's 100 m native thermal resolution (resampled to 30 m in the product) is **20× coarser** than our 5 m grid. Handle this honestly:

- **Do not** upsample Landsat and compare cell-by-cell — that compares our detail to interpolation artefacts.
- **Do** aggregate *our* modelled `T_s` to the Landsat 30 m footprint (area-weighted mean) and compare at 30 m. This is the correct comparison and is what §20.3 specifies.
- State the resolution mismatch in the validation slide. It is a limitation, not a flaw, and volunteering it is worth points.

### 11.6 Weather and anthropogenic heat

**Weather** for the exact scene datetime: `T_a`, RH, wind speed, wind direction, wind measurement height, and if available `S↓`. Sources in priority order: nearest IMD station → ERA5 reanalysis (`cdsapi`) → a documented climatological default. Whichever is used **MUST** be recorded in `meta.json` with the station ID or grid cell. Preserve the source measurement height; if it is absent, use and explicitly flag a 10 m assumption so §3.5 can transform wind consistently to each surface exchange height.

If `S↓` is unavailable, compute clear-sky irradiance from solar geometry with a turbidity assumption (`Linke TL = 4.5` for an Indian urban summer) and record that it was modelled, not measured.

**Anthropogenic heat `Q_anth`** — an explicit proxy, since no data source exists at this scale:

```
Q_anth(cell) = traffic_term + building_term

traffic_term  = road_length × class_flow × 8 W m⁻² per (veh h⁻¹ per m)   [scaled to plausible range]
building_term = floor_area × use_class_intensity                        [AC waste heat]
                residential 4, commercial 12, retail 15, industrial 20  [W m⁻²]

clip total to [0, 60] W m⁻²
```

This is a **proxy with invented coefficients**. Label it as such in the fingerprint tooltip (`A` component) and in `meta.json`. It contributes a small term; do not oversell it.

### 11.7 Population

Implemented per §8.2 in `pipeline/population.py`. Emits `population` as float32 person-hours per cell, calibrated per §8.3. Also emits the intermediate layers (`poi_density`, `way_density`, `floor_occupancy`) so the proxy can be audited and shown in the methods panel.

### 11.8 Coordinate handling

```
Source          WGS84 (EPSG:4326) from OSM, native UTM from Sentinel/Landsat
Working CRS     UTM zone of the block CENTROID, forced for all layers
Grid origin     the UTM coordinate of the block's NW corner, stored as float64
```

⚠ **`E19`** If the block straddles a UTM zone boundary, reprojecting each layer to "its own" zone produces geometry offset by hundreds of metres with no error raised. **MUST** force a single zone from the centroid and reproject everything into it. `scripts/check_block.py` warns if the block is within 20 km of a zone boundary.

⚠ Latitude/longitude ordering. `pyproj` ≥ 2.0 respects axis order by CRS, which for EPSG:4326 is **(lat, lon)** — the opposite of GeoJSON. Use `pyproj.Transformer.from_crs(..., always_xy=True)` **everywhere** and add `T16` asserting a known landmark round-trips to within 1 m.

### 11.9 The output bundle

```
data/blocks/<block-id>/
  meta.json           provenance, calibration, all assumptions, citations
  grid.bin            static cell state              (§12.1)
  kernels.bin         Green's function patches        (§12.2)
  source.bin          per-(tool,cell) source strength (§12.3)
  exposure.bin        per-(tool,cell) ΔE kernel        (§12.3)
  vent.bin            ∂E/∂φ sensitivity map           (§12.3)
  uq/                  five complete wind response sets (§12.4)
    wind-<deg>/        kernels.bin · source.bin · exposure.bin · vent.bin
  buildings.geojson   footprints + heights + ids
  roads.geojson       triangulation-ready polygons
  baseline.json       solved fields, fingerprints, summary metrics
  recorded_run.json   a real captured optimizer run (§9.7)
  legality.bin        per-tool legality bitfields     (§12.3)
  preview.png         a debug render, for eyeballing that ingest worked
```

Fully static, fully cacheable, served from `public/blocks/<id>/`. **The demo loads a folder.** Nothing can time out on stage.

### 11.10 Pipeline CLI

```bash
python -m pipeline.build \
    --bbox 91.7300,26.1800,91.7365,26.1855 \
    --block-id guwahati-central \
    --scene LC09_L2SP_137043_20260504 \
    --datetime 2026-05-04T14:00:00+05:30 \
    --out data/blocks/guwahati-central

# individual stages, all resumable and cached
python -m pipeline.build --stage osm|landcover|thermal|weather|population|solve|kernels
```

Every stage writes an intermediate to `data/blocks/<id>/.cache/` keyed by an input hash. Re-running with unchanged inputs is a no-op. This matters: you will re-run the kernel stage many times while tuning, and re-downloading Sentinel each time is intolerable.

---

## §12 · Binary formats

All little-endian. All offsets are byte offsets from the start of the file. Every file starts with a 4-byte magic and a `uint32` version. **A version mismatch is a hard error, never a silent fallback** (`E22`).

### 12.1 `grid.bin`

```
HEADER  (128 bytes)
  offset  type      field
  0       char[4]   magic          "HRXG"
  4       uint32    version        = 1
  8       uint32    grid_w
  12      uint32    grid_h
  16      float32   cell_size_m    = 5.0
  20      int32     epsg           working CRS
  24      float64   origin_east    UTM easting of NW corner
  32      float64   origin_north   UTM northing of NW corner
  40      int64     scene_epoch_utc
  48      uint32    n_fields
  52      uint64    block_id_hash  FNV-1a of the block id string
  60      char[68]  reserved       zero-filled

FIELD TABLE  (n_fields × 32 bytes, immediately after header)
  0       char[16]  name           NUL-padded
  16      uint8     dtype          0=uint8  1=int16  2=float32  3=int32
  17      uint8     flags          bit0 = has_nodata
  18      char[2]   pad
  20      float32   scale          value = raw*scale + offset
  24      float32   offset
  28      uint32    data_offset

FIELD DATA
  each field is grid_w*grid_h elements, row-major, x fastest
```

Required fields, in this order:

| name | dtype | scale | range | notes |
|---|---|---|---|---|
| `land_class` | uint8 | 1 | 0–7 | 0 ground, 1 road, 2 footway, 3 roof, 4 water, 5 canopy, 6 parking, 7 bare |
| `albedo` | uint8 | 1/255 | 0–1 | |
| `emissivity` | uint8 | 1/255 | 0.85–1 | offset 0.85, scale 0.15/255 |
| `admittance` | float32 | 1 | J m⁻²K⁻¹s⁻½ | |
| `height` | float32 | 1 | m | 0 for non-roof |
| `sky_view_ground` | uint8 | 1/255 | 0–1 | |
| `sky_view_ped` | uint8 | 1/255 | 0–1 | |
| `canopy_frac` | uint8 | 1/255 | 0–1 | |
| `porosity` | uint8 | 1/255 | 0.02–1 | |
| `f_veg` | uint8 | 1/255 | 0–1 | |
| `population` | float32 | 1 | person-h | |
| `q_anth` | float32 | 1 | W m⁻² | |
| `road_class` | uint8 | 1 | 0–6 | |
| `building_id` | int32 | 1 | −1 = none | |
| `height_inferred` | uint8 | 1 | 0/1 | provenance mask (§11.2) |

### 12.2 `kernels.bin`

```
HEADER  (64 bytes)
  0   char[4]  magic         "HRXK"
  4   uint32   version       = 1
  8   uint32   grid_w
  12  uint32   grid_h
  16  uint32   n_patches
  20  float32  scale         kelvin per LSB, = 1e-3
  24  uint64   block_id_hash must match grid.bin
  32  uint32   wind_dir_deg  the direction these kernels were built for
  36  float32  min_captured  minimum truncation mass fraction (§5.3)
  40  float32  mean_captured
  44  char[20] reserved

LOOKUP  (grid_w*grid_h × int32, immediately after header)
  cell_index -> patch slot, or -1 if not placeable by any tool

INDEX  (n_patches × 16 bytes)
  0   uint32   cell_index
  4   int16    x0            patch origin, grid coords (may be negative? NO - clamped ≥ 0)
  6   int16    y0
  8   uint16   w
  10  uint16   h
  12  uint32   data_offset   byte offset into the BLOB region

BLOB
  concatenated int16[w*h], row-major
  ΔT_a (kelvin) = raw * scale
```

**Reader contract:**

```ts
patchSlot = lookup[j];
if (patchSlot < 0) throw new Error("cell not placeable");   // never silently no-op
const {x0, y0, w, h, dataOffset} = index[patchSlot];
// values are the response at grid cells (x0..x0+w-1, y0..y0+h-1)
```

⚠ Patch boxes are clamped to the grid; they are **not** centred on the source cell and **MUST NOT** be assumed to be. A source near the block edge has an asymmetric box. Code that assumes `x0 = j.x − w/2` will be wrong near boundaries and correct in the middle, which is the worst kind of bug.

### 12.3 `source.bin`, `exposure.bin`, `vent.bin`, `legality.bin`

```
source.bin
  HEADER 32 B:  "HRXS", version, grid_w, grid_h, n_tools(uint32), block_id_hash,
                wind_dir_deg(uint32)
  TOOL TABLE:   n_tools × char[16] tool_id
  DATA:         n_tools × grid_w*grid_h × float32
                NaN  ⇒  tool illegal at this cell   (§5.8, single source of truth)

exposure.bin
  HEADER 32 B:  "HRXE", version, grid_w, grid_h, n_tools(uint32), block_id_hash,
                wind_dir_deg(uint32)
  TOOL TABLE:   n_tools × char[16] tool_id; MUST exactly match source.bin
  DATA:         n_tools × grid_w*grid_h × float32
                ΔE[type][cell] [person·K·h] for one baseline item (§5.5)
                NaN iff the matching source.bin entry is NaN

vent.bin
  HEADER 32 B:  "HRXV", version, grid_w, grid_h, block_id_hash,
                wind_dir_deg(uint32), reserved(uint32)
  DATA:         grid_w*grid_h × float32     ∂E/∂φ  [person·K·h per unit porosity]

legality.bin
  HEADER 32 B:  "HRXL", version, grid_w, grid_h, n_tools, block_id_hash,
                reserved(uint32)
  DATA:         n_tools × ceil(grid_w*grid_h / 8) bytes, bit i = cell i legal
                (a redundant, fast-to-scan mirror of the NaN mask in source.bin;
                 the build asserts the two agree — T17)
```

`T17` checks the NaN/legality identity across **all three** representations: `source.bin`, `exposure.bin`, and `legality.bin`. A tool-table order mismatch is a hard build error, not something a reader may repair.

### 12.4 Wind-response sets for uncertainty

Each `uq/wind-<deg>/` directory contains the four wind-dependent files defined above. Every response header carries that directory's `wind_dir_deg`; readers MUST reject a set whose directions, versions, or `block_id_hash` values disagree. The recorded weather direction MUST be one of the five directions, and the top-level four files MUST be byte-identical to that set. The block manifest lists all five sets so deployment and cache validation are explicit; the browser does not fetch them during normal play.

### 12.5 `meta.json` — the provenance file

**Everything assumed, tuned, inferred or cited lives here.** If a number in the UI has no lineage back to this file, that is a bug.

```json
{
  "block_id": "guwahati-central",
  "spec_version": "1.1",
  "kernel_version": 1,
  "bbox_wgs84": [91.7300, 26.1800, 91.7365, 26.1855],
  "epsg_working": 32646,
  "grid": { "w": 100, "h": 100, "cell_size_m": 5.0 },
  "scene": {
    "landsat_id": "LC09_L2SP_137043_20260504_...",
    "datetime_utc": "2026-05-04T08:30:00Z",
    "timezone": "Asia/Kolkata",
    "cloud_pct_over_block": 1.2,
    "st_qa_mean_k": 1.1
  },
  "weather": {
    "source": "IMD station 42410 / ERA5 fallback",
    "t_air_k": 308.15, "rh_pct": 61, "wind_ms": 2.4, "wind_dir_deg": 265,
    "wind_measurement_height_m": 10.0,
    "sw_down_wm2": 848, "sw_down_measured": false, "linke_turbidity": 4.5
  },
  "calibration": {
    "kappa_h": 4.2, "tau_v": 910, "beta_soil": 0.44,
    "fitted_against": "landsat_st_b10_30m",
    "mae_k": 2.11, "rmse_k": 2.68, "r2": 0.79, "top_decile_spearman": 0.81
  },
  "assumptions": {
    "outdoor_exposure_share": 0.10,
    "ward_population": 18420,
    "population_source": "Census of India 2011, ward 27",
    "anthropogenic_heat": "PROXY - invented coefficients, see plan.md §11.6"
  },
  "provenance": {
    "building_height_inferred_area_pct": 38.2,
    "osm_snapshot": "2026-04-19T00:00:00Z",
    "sentinel_scene": "S2B_MSIL2A_20260428_..."
  },
  "kernels": { "n_patches": 8117, "min_captured": 0.958, "mean_captured": 0.974,
               "wind_dirs_deg": [235, 250, 265, 280, 295] },
  "costs_source": "data/costs.yaml @ sha256:..."
}
```

---

## §13 · Backend API

FastAPI. Four endpoints. **No more than four** — every additional endpoint is a place for the frontend to acquire a physics opinion.

### 13.1 `GET /api/block/{block_id}`

Returns the bundle manifest. The frontend then fetches the binaries directly from static hosting (they are immutable and CDN-cacheable).

```json
{
  "block_id": "guwahati-central",
  "kernel_version": 1,
  "grid": {"w": 100, "h": 100, "cell_size_m": 5.0},
  "assets": {
    "grid":      {"url": "/blocks/guwahati-central/grid.bin",     "bytes": 1240064, "sha256": "..."},
    "kernels":   {"url": "/blocks/guwahati-central/kernels.bin",  "bytes": 14203392, "sha256": "..."},
    "source":    {"url": "...", "bytes": 200112, "sha256": "..."},
    "exposure":  {"url": "...", "bytes": 200112, "sha256": "..."},
    "vent":      {"url": "...", "bytes": 40032,  "sha256": "..."},
    "legality":  {"url": "...", "bytes": 6282,   "sha256": "..."},
    "buildings": {"url": "...", "bytes": 412001, "sha256": "..."},
    "roads":     {"url": "...", "bytes": 210044, "sha256": "..."},
    "baseline":  {"url": "...", "bytes": 980221, "sha256": "..."}
  },
  "uncertainty": {
    "wind_sets": [
      {"wind_dir_deg": 235, "kernels": {"url": "...", "bytes": 14203392, "sha256": "..."},
       "source": {"url": "...", "bytes": 200112, "sha256": "..."},
       "exposure": {"url": "...", "bytes": 200112, "sha256": "..."},
       "vent": {"url": "...", "bytes": 40032, "sha256": "..."}}
    ]
  },
  "tools": [ { "id": "tree", "cost_paise": 4000000, "water_lpd": 200, "land_m2": 20,
               "min_cells": 1, "brush": "point" }, ... ],
  "defaults": { "budget_paise": 300000000, "water_lpd": 8000, "land_m2": 1500 },
  "meta_url": "/blocks/guwahati-central/meta.json"
}
```

`uncertainty.wind_sets` MUST contain exactly five entries in ascending circular order around the recorded direction. The single object above illustrates the schema; production manifests contain all five with real, non-zero byte sizes and hashes.

### 13.2 `POST /api/simulate` — the accurate path

```json
// request
{
  "block_id": "guwahati-central",
  "kernel_version": 1,
  "interventions": [
    {"tool": "tree",     "cells": [4721], "magnitude": 1.0},
    {"tool": "roof",     "cells": [3011, 3012, 3111, 3112], "building_id": 87},
    {"tool": "pavement", "cells": [5501, 5502, 5601, 5602]}
  ],
  "return_fields": ["t_air", "t_surf", "mrt", "utci", "exposure", "wind"]
}

// 200 response
{
  "run_id": "sim_01HX...",
  "compute_ms": 287,
  "metrics": {
    "exposure":            {"baseline": 41822.4, "value": 33115.9, "delta_pct": -20.82},
    "mean_t_air_k":        {"baseline": 308.91,  "value": 308.22,  "delta_k": -0.69},
    "peak_t_surf_k":       {"baseline": 334.10,  "value": 330.86,  "delta_k": -3.24},
    "mean_mrt_k":          {"baseline": 322.44,  "value": 320.01,  "delta_k": -2.43},
    "cost_paise":          38000000,
    "water_lpd":           1400,
    "land_m2":             120,
    "cooling_roi":         2.29
  },
  "fields": {
    "t_air":   {"encoding": "int16", "scale": 0.01, "offset": 273.15, "b64": "..."},
    "exposure":{"encoding": "float32", "b64": "..."}
  },
  "fingerprint_deltas": [ {"cell": 4721, "R": -0.31, "H": -0.12, "E": -0.19, "V": 0.08, "A": 0.0} ],
  "warnings": [
    {"code": "VENTILATION_PENALTY", "cells": [4809],
     "message": "Canopy at (9,48) reduces westerly airflow by 16%; downstream exposure +0.3%."}
  ]
}
```

**Field encoding.** Grids are base64 of the raw little-endian array described by `encoding`/`scale`/`offset`. **MUST NOT** send JSON arrays of 10,000 numbers — that is 200 KB of text per field and it will stutter.

### 13.3 `POST /api/optimize` — SSE stream

```json
// request
{
  "block_id": "guwahati-central",
  "constraints": {"budget_paise": 300000000, "water_lpd": 8000, "land_m2": 1500},
  "objectives": ["exposure", "cost", "water", "land"],
  "population": 120, "generations": 80, "seed": 42,
  "fixed_interventions": []          // the player's plan, if they want it locked in
}
```

```
event: started
data: {"run_id":"opt_01HX...","estimated_ms":6200}

event: generation
data: {"gen":1,"best_exposure_pct":-8.4,"hypervolume":0.11,"front_size":14,
       "best_portfolio":[[4721,"tree",1],[3011,"roof",1]]}

... one per generation ...

event: complete
data: {"run_id":"opt_01HX...","compute_ms":6104,"generations":80,"seed":42,
       "plans":[
         {"name":"maximum_cooling","portfolio":[...],"metrics":{...},
          "uncertainty":{"exposure_pct_p05":-30.2,"exposure_pct_p95":-25.9,"confidence":"HIGH"}},
         {"name":"balanced", ...},
         {"name":"low_resource", ...}
       ],
       "pareto_front":[{"exposure":...,"cost":...,"water":...,"land":...}, ...]}

event: error
data: {"code":"SOLVER_DIVERGED","message":"...","run_id":"opt_01HX..."}
```

⚠ SSE through nginx needs `proxy_buffering off;` and `X-Accel-Buffering: no`, or generations arrive in one lump at the end and the whole "watch it search" moment is dead. `T18` asserts the first `generation` event arrives within 800 ms in the deployed configuration, not just locally.

### 13.4 `POST /api/export`

```json
{ "block_id":"...", "portfolio":[...], "format":"pdf" | "geojson" | "csv",
  "include": ["plan","justifications","validation","methods"] }
```

Returns a signed URL to the generated artefact. PDF is generated server-side with WeasyPrint from an HTML template — a planner should be able to hand it to a contractor.

### 13.5 Error contract — MUST

Every error is JSON with a stable machine code, a human message, and a trace id.

```json
{"error": {"code":"ERR_OVER_BUDGET","message":"Portfolio costs ₹41.2L, budget is ₹30.0L.",
           "details":{"cost_paise":41200000,"budget_paise":30000000},
           "trace_id":"01HX..."}}
```

| HTTP | Code | Meaning | Frontend behaviour |
|---|---|---|---|
| 400 | `ERR_INVALID_INTERVENTION` | tool illegal at that cell | should be unreachable — log loudly, this means the legality mask desynced |
| 400 | `ERR_OVER_BUDGET` / `_WATER` / `_LAND` | constraint exceeded | inline message on the relevant meter |
| 400 | `ERR_INFEASIBLE_BUDGET` | budget below cheapest item (§9.8) | name the binding constraint and the minimum viable value |
| 400 | `ERR_NO_LEGAL_PLACEMENT` | no legal cell for any tool | block is misconfigured; fail loudly |
| 404 | `ERR_BLOCK_NOT_FOUND` | | full-page error, offer the default block |
| 409 | `ERR_KERNEL_VERSION_MISMATCH` | client bundle is stale | force a hard reload with a cache-bust |
| 422 | `ERR_SOLVER_DIVERGED` | maximum principle violated or NaN produced | fall back to the last good field, surface a toast, log the portfolio for repro |
| 429 | `ERR_RATE_LIMITED` | | disable the button, show a countdown |
| 503 | `ERR_OPTIMIZER_BUSY` | concurrency cap hit | queue position + fall back to `recorded_run.json` |

⚠ **`E23`** The frontend **MUST NOT** invent a fallback number when a request fails. Show the last known good state plus an explicit "could not update" indicator. A silently stale number that looks live is worse than a visible error, because on stage you will not notice it.

### 13.6 Concurrency and limits

- `/simulate`: max 4 concurrent, 10 s timeout, per-IP 30/min.
- `/optimize`: max **1** concurrent per instance (it saturates cores). Second request gets `503` with a queue position. During the demo, run a dedicated instance.
- Request body cap 1 MB; portfolios above 500 interventions are rejected with `ERR_PORTFOLIO_TOO_LARGE`.

---

## §14 · Frontend architecture

### 14.1 Stack — fixed

| Concern | Choice | Why not the alternative |
|---|---|---|
| Framework | **Next.js 15** (App Router), TypeScript strict | Streamlit cannot render a game. Delete Streamlit from the deck's stack slide. |
| Renderer | **PixiJS v8**, WebGL2 | Three.js means real geometry, real shadow maps and 3× the work for a look we do not want (§16). Phaser bundles a physics/scene system we would fight. Pixi is a fast 2D scene graph and a shader host, which is exactly the job. |
| State | **Zustand** with `subscribeWithSelector` | Redux ceremony buys nothing here; Context re-renders the world on every tick. |
| Simulation client | **Web Worker** + transferable `ArrayBuffer` | keeps 10,000-cell math off the frame thread |
| Numbers/UI | React, but **never re-rendering on a sim tick** (§14.4) | |
| Tests | Vitest (unit), Playwright (E2E + visual) | |

### 14.2 Module boundaries — MUST

```
app/                      Next.js routes, layout, theme
game/
  engine/                 Pixi app bootstrap, ticker, resize
  renderer/
    layers/               ground · roads · shadows · buildings · props · field · particles · overlay
    shaders/              *.vert *.frag as raw strings, colocated with their layer
    luts/                 the seven colormaps, generated at build time
  camera/                 iso projection, pan/zoom, screen↔grid picking
  tools/                  placement state machine (§18.2), brush geometry, registry
  overlays/               lens definitions, isotherm config
  animation/              THE timing table (§17) — one file, no magic numbers elsewhere
  format.ts               every unit conversion and number format, in one place
worker/
  bundle.ts               binary parsing (§12) — the ONLY place that knows byte layouts
  kernels.ts              patch store, scatter-add
  portfolio.ts            §6.4 application order — mirror of simulation/interventions.py
  metrics.ts              exposure/cost/water/land accumulation
state/                    Zustand stores: session, portfolio, ui, optimizer
components/               HUD, inspector, tool bar, meters, optimizer panel, methods panel
api/                      typed fetch wrappers, SSE client, error mapping (§13.5)
```

**Rules:**
- Only `worker/bundle.ts` knows byte layouts. If a `DataView` appears anywhere else, that is a review rejection.
- Only `game/animation/timings.ts` holds durations and easings. A literal `300` in a component is a review rejection.
- Only `game/format.ts` converts K↔°C and paise↔₹. `E24`: two different Celsius conversions in two components is how a demo ends up showing 43.8 °C in one panel and 316.9 in another.

### 14.3 Load sequence

```
1. GET /api/block/{id}                                        ~40 ms
2. parallel fetch: grid.bin, legality.bin, source.bin,        ~1.2 s on venue wifi
   exposure.bin, vent.bin, buildings.geojson, roads.geojson, baseline.json
3. build static meshes (ground texture, roads, buildings)     ~180 ms
4. FIRST PAINT — the block is visible and pannable            ← target < 2.0 s
5. background: fetch kernels.bin (~3 MB gz), parse in worker  ~1.5 s
6. tools become enabled when the kernel store reports ready
```

⚠ **`E25`** Do **not** block first paint on `kernels.bin`. The block must be visible and explorable within 2 seconds; interaction can arrive a second later with the tool bar in a visibly loading state. A four-second white screen on stage reads as "it's broken" long before it reads as "it's loading".

`T19` (Playwright, throttled to Slow 3G) asserts first paint < 4 s and tools enabled < 8 s.

### 14.4 The React/render firewall — MUST

This is the rule that decides whether the product runs at 60 fps or 15.

```
Simulation tick  →  worker posts a transferable Float32Array
                 →  renderer uploads it to a GPU texture (texSubImage2D)
                 →  metrics written into a plain mutable object
                 →  a rAF loop tweens displayed numbers and writes them
                    directly into pre-selected DOM text nodes

React re-renders ONLY on:
   • tool selection change
   • lens change
   • panel open/close
   • optimizer phase transition (idle → running → complete)
   • an error appearing
```

Implementation for the counters:

```ts
// components/Meter.tsx
const ref = useRef<HTMLSpanElement>(null);
useEffect(() => useMetricsTween(key, v => { ref.current!.textContent = fmt(v); }), [key]);
return <span ref={ref} className="tabular" />;   // never re-renders
```

`T20` (Playwright + CDP performance trace) asserts fewer than 5 React commits during a 10-second drag interaction.

### 14.5 State model

```ts
type Intervention = { id: string; tool: ToolId; cells: number[]; magnitude: number };

type PortfolioState = {
  items: Intervention[];              // THE source of truth
  // derived, recomputed from items — never mutated independently
  deltaField: Float32Array;
  metrics: Metrics;
};
```

⚠ **`E15`** Never accumulate `deltaField` incrementally forever. Repeated add/subtract in float32 drifts, and undo eventually leaves the field visibly wrong. **MUST** treat `items` as truth and fully recompute `deltaField` from scratch every 50 mutations, and always on undo of a multi-cell item. Full recompute is ~40 patch adds — under a millisecond. `T21` performs 500 random place/undo operations and asserts the final field matches a from-scratch recompute to 1e-4 K.

### 14.6 Offline resilience

The whole app **MUST** work with the network unplugged after load:

- All bundle assets are static and cached by a service worker on first load.
- `/simulate` unavailable → the kernel preview *is* the answer; surface a small "approximate" badge rather than an error.
- `/optimize` unavailable → play `recorded_run.json`, labelled as a replay.

Venue wifi is a demo's most reliable enemy. `T22` runs the full Playwright demo script with the network blocked after load and asserts every step still completes.

---

## §15 · Rendering pipeline

The whole architecture follows from one observation: **almost nothing on screen is a sprite.** Ten thousand tile sprites would be slow *and* would look like a spreadsheet. Most layers are a single mesh with a shader that reads a small data texture.

### 15.1 Layer stack

| # | Layer | Construction | Draw calls | Updates when |
|---|---|---|---|---|
| 1 | **Ground** | one quad; fragment shader samples a 100×100 `land_class` texture (NEAREST) → palette lookup + value noise | 1 | never (static) |
| 2 | **Roads & paths** | `earcut`-triangulated OSM polygons → one static `Mesh` with per-vertex colour | 1 | on cool-pavement placement (vertex colour tween) |
| 3 | **Sun shadows** | footprints projected along the 14:00 sun azimuth, triangulated → one static mesh, flat `#2E2B26` @ 12% | 1 | never |
| 4 | **Buildings** | extruded prisms (top + 2 side faces) → **one static mesh**, per-vertex colour, triangles pre-sorted by `x+y` at build time | 1 | on cool-roof placement (vertex colour tween) |
| 5 | **Props** | trees, water, green infra → batched sprites from one atlas, depth-sorted on insert | 1 | on placement |
| 6 | **Thermal field** | one quad; two RGBA8 data textures (8 scalar channels) + a 256×1 LUT | 1 | on any field change |
| 7 | **Isotherms** | generated *inside* layer 6's fragment shader | 0 | — |
| 8 | **Particles** | 3,000 in a `ParticleContainer`, advected by the wind channels | 1 | every frame when the airflow lens is active |
| 9 | **Overlay** | ghost, cooling rings, selection, legality dimming | 1–2 | per frame during interaction |

**Total 9–11 draw calls.** `T23` asserts `renderer.gl` draw-call count ≤ 12 in the default view via a `WebGLRenderingContext` proxy in the test build.

### 15.2 Why depth sorting is free

The camera never rotates. Therefore painter's-algorithm order for an isometric scene is a fixed function of `x + y`. Building triangles are sorted **once at mesh construction** and never touched again. Props are inserted into a sorted list on placement (`O(log n)` binary search + splice). There is no per-frame sort anywhere in the renderer, and there **MUST NOT** be one.

### 15.3 The ground shader

```glsl
// ground.frag
precision highp float;
in  vec2 vUV;                 // 0..1 across the block
out vec4 fragColor;

uniform sampler2D uClass;     // 100x100 R8, land_class / 255
uniform sampler2D uPalette;   // 8x1 RGBA, one colour per class
uniform vec2  uGrid;          // (100, 100)
uniform float uNoise;         // 0.012

float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }

float valueNoise(vec2 p){
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1,0)), f.x),
             mix(hash(i + vec2(0,1)), hash(i + vec2(1,1)), f.x), f.y);
}

void main(){
  float cls = texture(uClass, vUV).r;                 // NEAREST sampling
  vec3 base = texture(uPalette, vec2(cls * 255.0 / 8.0 + 0.0625, 0.5)).rgb;
  float g = (valueNoise(vUV * uGrid * 2.0) - 0.5) * uNoise;
  fragColor = vec4(base + g, 1.0);
}
```

⚠ The `uClass` texture **MUST** use `NEAREST` filtering and `CLAMP_TO_EDGE`. Linear filtering interpolates *class indices*, producing a road-coloured fringe on every building edge. This looks like an antialiasing feature and is in fact garbage.

### 15.4 The thermal field shader — where the beauty lives

```glsl
// field.frag
precision highp float;
in  vec2 vUV;
out vec4 fragColor;

uniform sampler2D uFieldA;   // R=T_air  G=radiation  B=heat_storage  A=et_deficit   (state 0)
uniform sampler2D uFieldB;   // same channels, state 1  (crossfade target)
uniform sampler2D uFieldC;   // R=ventilation  G=exposure  B=wind_u  A=wind_v
uniform sampler2D uLUT;      // 256x1 colormap for the active lens
uniform sampler2D uMask;     // 100x100 R8: 1 where field should render (0 inside buildings, if desired)

uniform int   uChannel;      // which channel the active lens reads
uniform float uMix;          // 0..1  field crossfade                     (§17)
uniform float uIso;          // 0..1  isotherm opacity
uniform float uIsoStep;      // contour interval, normalised units
uniform float uIsoOffset;    // animated dash offset
uniform vec3  uPulse;        // (x, y, t01)  cooling ring
uniform float uTime;
uniform float uOpacity;

float pick(vec4 a, vec4 c, int ch){
  if (ch == 0) return a.r;  if (ch == 1) return a.g;
  if (ch == 2) return a.b;  if (ch == 3) return a.a;
  if (ch == 4) return c.r;  return c.g;
}

void main(){
  vec4 a = texture(uFieldA, vUV);
  vec4 b = texture(uFieldB, vUV);
  vec4 c = texture(uFieldC, vUV);

  // GPU bilinear filtering is what makes heat a continuous field
  // rather than a mosaic of tiles. This is deliberate, not incidental.
  float v = mix(pick(a, c, uChannel), pick(b, c, uChannel), uMix);

  vec3 col = texture(uLUT, vec2(clamp(v, 0.0, 1.0), 0.5)).rgb;

  // ---- isotherms, derivative-aware so they stay 1px at any zoom ----
  float f  = v / uIsoStep + uIsoOffset;
  float d  = abs(fract(f) - 0.5) / max(fwidth(f), 1e-5);
  float iso = 1.0 - smoothstep(0.6, 1.4, d);
  col = mix(col, col * 0.55 + vec3(0.35), iso * uIso);

  // ---- cooling ring on placement ----
  float dist = distance(vUV, uPulse.xy);
  float r    = uPulse.z * 0.28;
  float ring = exp(-pow((dist - r) / 0.012, 2.0)) * (1.0 - uPulse.z);
  col += ring * 0.20;

  // ---- heat shimmer, hottest cells only ----
  float hot = smoothstep(0.72, 0.95, v);
  col += hot * 0.02 * sin(uTime * 3.1 + vUV.y * 220.0);

  fragColor = vec4(col, uOpacity * texture(uMask, vUV).r);
}
```

**Three uniforms carry three of the demo's best moments** — the field transition (`uMix`), the placement wave (`uPulse`), the heat haze (`uTime`) — and none of them touch the simulation or cost a draw call.

⚠ **`E17`** Isotherms **MUST** use `fwidth()` for line width. A fixed-width contour computed from a low-resolution field moirés horribly when zoomed out and disappears when zoomed in.

### 15.5 Data texture management

```
Two RGBA8 textures, 100×100, allocated ONCE at load.
Updates go through gl.texSubImage2D into the existing allocation.
NEVER create a new texture per update. (E10)

Channel packing (RGBA8, so each channel is a normalised 0..1 byte):
  A.r  T_air        mapped from [T_min − 1, T_max + 1] of the baseline
  A.g  radiation    normalised across the block
  A.b  heat_storage normalised
  A.a  et_deficit   normalised
  C.r  ventilation  0..1 already
  C.g  exposure     normalised, log-scaled (population is heavy-tailed)
  C.b  wind_u       (u/U_max + 1)/2
  C.a  wind_v       (v/U_max + 1)/2

8-bit gives 1/256 of the range. For a 22 K temperature span that is 0.086 K
per level — below the isotherm interval and far below decision relevance.
If a future lens needs more precision, pack into RG (16-bit) rather than
switching to float textures, which are a WebGL2 extension minefield on
integrated GPUs.
```

The normalisation ranges are computed **once from the baseline** and frozen in `baseline.json`. If they were recomputed per frame, every placement would rescale the colormap and the map would appear to change everywhere — a genuinely disorienting bug (`E26`).

### 15.6 Building mesh construction

```
For each building polygon:
  1. earcut-triangulate the footprint → the ROOF face
  2. for each footprint edge, emit a quad → the WALL faces
  3. keep only walls facing the camera (south and east in our fixed iso view)
  4. per-vertex colour:
        roof  = roof_palette          × 1.00
        left  = roof_palette          × 0.86
        right = roof_palette          × 0.72
  5. append to a shared geometry buffer, tagging vertex range → building_id
Sort all triangles by centroid (x + y) ONCE. Upload. Never touch again.
```

Cool-roof placement then only rewrites the colour attribute for that building's roof vertex range, tweened over 600 ms (§17). No geometry rebuild, no re-sort, no new draw call. This is why cool roofs are visually instant.

### 15.7 Particles

```
3,000 sprites in a ParticleContainer (position + alpha + scale only).
Per frame, per particle:
    read (u, v) from the CPU-side wind field at the particle's cell
    p += (u, v) · dt · speed_scale
    age += dt
    if age > lifetime OR out of bounds OR |u| < 0.05:
        respawn on the inflow edge at a random position, age = 0
Trail effect: alpha ramps 0 → 1 → 0 over lifetime, and each particle
draws a 6-px streak sprite rotated to atan2(v, u).
```

⚠ **`E16`** Without the `|u| < 0.05` respawn condition, particles pile up in stagnation zones behind buildings and after 20 seconds the whole field is a few bright clumps. The pile-up is physically meaningful but visually reads as a bug — respawn instead, and communicate stagnation through the *darkening* of restricted zones in the ventilation lens.

3,000 is tuned for a mid laptop. `game/engine/quality.ts` **MUST** measure frame time over the first 3 seconds and drop to 1,200 particles if the median frame exceeds 14 ms.

### 15.8 Camera

```
Projection (fixed, never rotates):
    screen.x = (grid.x - grid.y) * TILE_W/2 * zoom + pan.x
    screen.y = (grid.x + grid.y) * TILE_H/2 * zoom + pan.y
    TILE_W = 64, TILE_H = 32

Inverse (screen → grid), needed every pointer-move:
    let sx = (screen.x - pan.x) / zoom
    let sy = (screen.y - pan.y) / zoom
    grid.x = ( sx / (TILE_W/2) + sy / (TILE_H/2) ) / 2
    grid.y = ( sy / (TILE_H/2) - sx / (TILE_W/2) ) / 2
    → floor, then clamp to [0, W-1] × [0, H-1]
```

`T24` asserts round-trip `grid → screen → grid` identity for all 10,000 cells at three zoom levels. Picking bugs are miserable to debug visually; a unit test costs ten minutes.

Zoom range 0.5 – 4.0, continuous. Zoom is anchored to the **cursor**, not the viewport centre — anchoring to the centre feels wrong in a way users cannot articulate but always notice.

### 15.9 Performance budget

```
Frame budget @ 60 fps                                    16.67 ms
  render (9–11 draw calls, all layers)                    3.2 ms
  particle update (3,000, CPU)                            1.8 ms
  HUD tween → DOM writes                                  0.9 ms
  camera + picking                                        0.4 ms
  kernel preview scatter-add (worker, off-thread)         0.05 ms
  ────────────────────────────────────────────────────
  headroom                                               10.3 ms
```

**Non-negotiable rules:**

1. **No per-tile display objects.** If you are iterating over 10,000 anything on the main thread, it belongs in a shader.
2. **No allocation in the frame loop.** Pre-allocate every typed array; reuse. GC pauses show up as exactly the kind of one-frame hitch that is invisible in development and obvious on a projector.
3. **Data textures are uploaded, never recreated.**
4. **A frame-time overlay behind a keypress (`F3`), enabled from Phase 05 onward.** Median, p95, draw calls, worker latency. If it is not always visible to whoever is working, regressions land silently.
5. **Playwright performance test in CI** asserting median frame time < 14 ms during a scripted drag. `T25`.

---

## §16 · Art direction

**Clean flat isometric.** The city is deliberately quiet so the thermal field is the loudest thing on screen. The mistake to avoid is a city that competes with its own data — every surface colour is desaturated and close in value, and all the chroma in the frame belongs to the heat.

### 16.1 City surface palette

| Surface | Hex | Notes |
|---|---|---|
| open ground | `#DEDAD2` | warm neutral, low chroma |
| bare / dust | `#D4CCBE` | |
| asphalt | `#B6B2AB` | |
| footway / paving | `#CFC9BE` | |
| parking | `#BDB9B1` | |
| roof — top face | `#C9C3B7` | × 1.00 |
| roof — left face | `#ACA69B` | × 0.86 |
| roof — right face | `#908B81` | × 0.72 |
| existing water | `#7BA9C2` | |
| existing canopy | `#93B487` | |
| building outline | `#3D3A34` @ 30% | 1 px, **silhouette only** |
| baked sun shadow | `#2E2B26` @ 12% | |

**Cool-roof state:** `#C9C3B7` → `#F0EDE6` (top face), sides scaled by the same multipliers. The change is visible but not cartoonish.
**Cool-pavement state:** `#B6B2AB` → `#D8D4CC`.

### 16.2 Geometry rules

- **Tile:** 64 × 32 px diamond at zoom 1.0. World extent 6,400 × 3,200 px.
- **Buildings:** real OSM footprints extruded to `levels × 3 m`. Three flat faces, fixed brightness multipliers. **No gradients, no textures, no bevels, no ambient occlusion.** The flatness is the style.
- **Outlines** on building silhouettes only — **never** on ground tiles. Outlining every tile is what makes an isometric scene read as a spreadsheet with a diamond grid instead of as a designed illustration. This one rule does more for the look than anything else in this section.
- **Sun shadows:** one baked polygon per building, cast at the *true* solar azimuth for the scene datetime (§3.1). Free realism, and it makes the radiation lens self-explanatory — the shadows in the picture are the shadows in the physics.
- **Trees:** three crown sizes × three rotations = **nine sprites total**. Variety comes from ±8% scale jitter and a two-tone palette (`#8FB37E` crown, `#6E9160` shade side), not from more art. Nine sprites is an afternoon; ninety is a week and looks worse because it lacks unity.
- **Water:** flat `#6FA3BE` fill with a 2 px lighter rim `#9CC4D8` and a very slow horizontal UV drift on a subtle caustic texture. Nothing more.

### 16.3 Interface palette

| Role | Light | Dark |
|---|---|---|
| panel | `#FAFAF9` | `#141A1E` |
| panel raised | `#FFFFFF` | `#1C2429` |
| ink primary | `#1B242B` | `#E4EAEE` |
| ink secondary | `#5A6771` | `#A0AEB7` |
| rule | `#DDE2E5` | `#2A343A` |
| accent hot (HeatRx) | `#D9432A` | `#F2694E` |
| accent cool | `#1F7A8C` | `#4FB3C4` |
| good | `#3F7F5B` | `#6BB98C` |
| warning | `#A8761A` | `#D3A44F` |
| critical | `#B3301C` | `#E8654A` |

Semantic colour (good / warning / critical) is **separate** from the accent and is never reused for a data series.

### 16.4 The thermal ramp

Eight stops, mapped across the block's baseline `[T_min − 1, T_max + 1]`:

```
#26456E   #2C7FA6   #4FAE9E   #93C56A   #EFC64C   #E58B36   #CE4A2C   #7E2018
  cold                                                                   hot
```

**Accessibility — MUST implement both mitigations.** A multi-hue ramp is the convention of the instrument being imitated (a thermal camera), and abandoning it would make the product read wrong. But multi-hue ramps fail for colour-vision-deficient viewers, so:

1. **Isotherm contours** at fixed 2 K intervals, always on by default. Magnitude becomes readable from *line density* alone, independent of hue perception.
2. **A single-hue accessible ramp** behind a settings toggle: `#F7F3EE → #E8C39A → #D08A54 → #A9481F → #5E1A0A`, monotone in lightness, and the isotherms stay.

Judges notice this. Almost nobody else will have done it.

### 16.5 Typography

| Role | Face | Usage |
|---|---|---|
| Display / headings / tool labels | **Archivo** 600–700, tracking −0.02em | |
| Body / descriptions | **Source Serif 4** 400 | inspector prose, methods panel, justifications |
| **All numbers, everywhere** | **JetBrains Mono** 400–700, `font-variant-numeric: tabular-nums` | |

⚠ Tabular numerals on animated counters is not a nicety. Proportional digits make a tweening counter jitter horizontally as digit widths change, which reads as instability. `T26` is a visual-regression snapshot of the meter row mid-tween.

### 16.6 Iconography

Line icons, 1.5 px stroke, 20 × 20 grid, rounded caps. Five tool icons, six lens icons, and a small set for warnings. Draw them once as an SVG sprite sheet. **No emoji in the product UI** — they render differently on every OS and will look wrong on the venue machine.

### 16.7 Sound

Build last, ship muted by default with a visible toggle.

| Event | Sound | Duration |
|---|---|---|
| placement (valid) | soft low wooden thunk, ~120 Hz fundamental | 180 ms |
| field settles after a cooling change | airy rising tone, filtered noise sweep | 700 ms |
| invalid / warned placement | dull muted tick, no pitch | 90 ms |
| optimizer completes | a single soft bell | 500 ms |

Four samples. Nothing musical, nothing looping. This is roughly an hour of work and it roughly doubles how satisfying placement feels — one of the highest-leverage hours in the whole build. ⚠ Autoplay policy: audio context **MUST** be created inside the first user gesture, or it stays suspended silently.

---

## §17 · Animation specification

Every animation in the build, with duration, curve and where it runs. **All values live in `game/animation/timings.ts`.** A duration literal anywhere else is a review rejection.

### 17.1 The table

| Moment | Duration | Curve | Runs on |
|---|---|---|---|
| Thermal field transition (heat recedes) | 900 ms | `easeOutCubic` | GPU · `uMix` |
| Cooling wave ring from the placed cell | 1100 ms | `easeOutQuad`, α 0.5→0 | GPU · `uPulse` |
| Placement pop (sprite scale 0 → 1.15 → 1.0) | 380 ms | `easeOutBack(1.7)` | CPU · sprite |
| Tree grow (scaleY 0.2 → 1, + 3 leaf particles) | 520 ms | `easeOutBack(1.4)` | CPU · sprite |
| Cool roof brightening (vertex colour lerp) | 600 ms | `easeInOutSine` | GPU · attribute |
| Cool pavement brightening | 600 ms | `easeInOutSine` | GPU · attribute |
| Metric counters (exposure, budget, water, land) | 600 ms | `easeOutExpo` | rAF → DOM |
| Lens change (LUT crossfade + desaturation dip) | 450 ms | `easeInOutQuad` | GPU · LUT mix |
| Camera pan inertia after release | — | friction 0.92 / frame | CPU |
| Camera zoom toward cursor | — | lerp 0.18 / frame | CPU |
| Hover ghost (40% alpha, tinted by predicted Δ) | per frame | — | CPU |
| Legality dimming on tool arm | 180 ms | `easeOutQuad` | GPU · overlay α |
| Warning shake (the refusal) | 240 ms | 6 px, 3 oscillations, decaying | CPU |
| Optimizer candidate replay | 8 fps | linear | GPU · texture swap |
| Optimizer best-so-far bar | 300 ms per update | `easeOutQuad` | rAF → DOM |
| Before/after slider wipe | follows pointer | — | GPU · `uMix` |
| Isotherm drift (ambient) | continuous | 20 px/s dash offset | GPU |
| Heat shimmer (hottest 28% of cells) | continuous | 0.6 px sine, 3.1 rad/s | GPU |
| Inspector panel open | 260 ms | `easeOutCubic` + 8 px rise | CSS |
| Camera fly-to (from a citizen post or a plan item) | 700 ms | `easeInOutCubic` | CPU |

### 17.2 The two rules that stop this becoming noise

**Rule 1 — one orchestrated beat per action.** Placing a tree fires the pop, the wave, the field transition and the counters. Those are **one 1.1-second composed beat**, not four independent effects racing. Implement as a single timeline object with staggered offsets:

```ts
placementBeat(cell) {
  timeline()
    .at(0)    .run(sprite.pop, 380)
    .at(60)   .run(field.crossfade, 900)
    .at(60)   .run(field.pulse, 1100)
    .at(120)  .run(meters.tween, 600)
    .at(140)  .run(sound.thunk);
}
```

**Rule 2 — `prefers-reduced-motion` is honoured properly.** Not "animations slightly faster": durations to 0, ambient shimmer and isotherm drift off, camera fly-to becomes a jump. Every state change stays instant and fully legible. `T27` runs the demo script with the media feature forced and asserts every state is reached.

### 17.3 Easing definitions

```ts
export const ease = {
  outCubic:   (t: number) => 1 - Math.pow(1 - t, 3),
  outQuad:    (t: number) => 1 - (1 - t) * (1 - t),
  outExpo:    (t: number) => t === 1 ? 1 : 1 - Math.pow(2, -10 * t),
  inOutSine:  (t: number) => -(Math.cos(Math.PI * t) - 1) / 2,
  inOutQuad:  (t: number) => t < 0.5 ? 2*t*t : 1 - Math.pow(-2*t + 2, 2) / 2,
  inOutCubic: (t: number) => t < 0.5 ? 4*t*t*t : 1 - Math.pow(-2*t + 2, 3) / 2,
  outBack:    (s = 1.70158) => (t: number) =>
                1 + (s + 1) * Math.pow(t - 1, 3) + s * Math.pow(t - 1, 2),
};
```

### 17.4 The field crossfade, precisely

```
On any change to the thermal state:
  1. current live texture becomes uFieldA (it already is)
  2. new field is uploaded into uFieldB
  3. uMix animates 0 → 1 over 900 ms, easeOutCubic
  4. on completion, copy B → A, reset uMix = 0
```

⚠ **`E27`** If a second change arrives mid-transition (the player places two trees quickly), **MUST** first snapshot the *currently displayed interpolated* field into A, then start a new transition — do not simply retarget B, or the animation visibly jumps backwards. Snapshot via a small framebuffer render at the current `uMix`, or equivalently by CPU-lerping the two source arrays. This is a two-line fix that is invisible until someone places trees fast on stage, which is exactly what an excited judge does.

---

## §18 · Interaction design

### 18.1 Screen layout

```
┌── lens bar ─────────────────── HEAT · SOLAR · STORAGE · ET · AIRFLOW · EXPOSURE ──┐
│                                                                                    │
│                                                       ┌──── inspector ─────────┐  │
│                                                       │ CELL 47, 62            │  │
│                                                       │ 43.8 °C   UTCI 39.1    │  │
│              the block                                │ ── thermal fingerprint │  │
│         (pan · zoom · click)                          │ Radiation      ████ 87 │  │
│                                                       │ Heat storage   ███▏ 76 │  │
│                                                       │ ET deficit     █▎   32 │  │
│                                                       │ Ventilation    ███▏ 71 │  │
│                                                       │ Anthropogenic  ▌    14 │  │
│                                                       │ DOMINANT: radiative +  │  │
│                                                       │           storage      │  │
│                                                       │ ── would respond to ── │  │
│                                                       │ 1 Cool roof    −4.1 %  │  │
│                                                       │ 2 Tree (W edge)−3.8 %  │  │
│                                                       │ 3 Cool pavement−0.9 %  │  │
│                                                       └────────────────────────┘  │
│ ┌ EXPOSURE 100.0 ─── ₹30.0L ─── 8,000 L/day ─── 1,500 m² ─────── ✦ OPTIMIZE ──┐  │
│ └ 🌳 Tree ₹0.4L │ 💧 Water ₹5L │ ▢ Roof ₹2L │ ▦ Pavement ₹1L │ 🌿 Green ₹1.5L ┘  │
└────────────────────────────────────────────────────────────────────────────────────┘
```

### 18.2 Placement state machine — MUST be implemented as an explicit machine

```
                    ┌──────────────────────────────────────────┐
                    ▼                                          │
  ┌──────┐ selectTool  ┌───────┐ pointerMove ┌─────────┐ pointerDown ┌────────────┐
  │ IDLE │────────────▶│ ARMED │────────────▶│ PREVIEW │────────────▶│ COMMITTING │
  └──────┘             └───────┘◀────────────└─────────┘             └────────────┘
     ▲                     │      pointerLeave    │                        │
     │   deselect / Esc    │                      │ Esc                    │ done
     └─────────────────────┴──────────────────────┘                        │
                    ▲                                                      │
                    └──────────────────────────────────────────────────────┘

PREVIEW substates:   VALID  │  WARNED  │  ILLEGAL
```

| State | Entered by | Does |
|---|---|---|
| `IDLE` | start, deselect, Esc | inspector active on click; no ghost |
| `ARMED` | tool selected | legality mask dims illegal cells over 180 ms; cursor changes |
| `PREVIEW` | pointer over a cell | ghost sprite; scratch-buffer kernel apply each frame; readout follows cursor |
| `PREVIEW/VALID` | legal + no ventilation penalty | ghost tinted `--good`, readout normal |
| `PREVIEW/WARNED` | legal but penalty > 35% of benefit (§6.2) | ghost tinted `--warning`, warning card, alternative suggested |
| `PREVIEW/ILLEGAL` | `isnan(s[tool][cell])` or constraint would break | ghost tinted `--critical`, reason shown, click does nothing but shakes |
| `COMMITTING` | pointerdown on a valid/warned cell | append to portfolio, fire the §17.2 beat, return to `ARMED` |

Tool stays armed after commit — planting twenty trees should not require twenty tool clicks.

### 18.3 The hover readout

Follows the cursor with a 12 px offset, flipping side near the viewport edge.

```
  PLACE TREE
  Exposure    ↓ 2.7 %
  Air temp    ↓ 0.8 °C
  MRT         ↓ 3.1 °C
  Water       + 420 L/day
  Cost        ₹ 40,000
  Remaining   ₹ 29.6L  ·  7,580 L/day
```

All five numbers come from the worker's kernel apply, recomputed every frame. **MUST** be identical to what `/simulate` would return (within the §5.5 bound). This is the promise §5 exists to keep.

### 18.4 The warning — the twenty seconds that win the round

```
  ⚠  AIRFLOW OBSTRUCTION

  Dense canopy here reduces westerly airflow through this
  corridor by approximately 16 %.

  Cooling benefit here      − 1.1 %
  Downstream heat penalty   + 1.5 %
  Net effect                + 0.4 %   ← worse

  Better: 40 m north — same cost, exposure ↓ 3.8 %
  [ Place anyway ]   [ Show me ]
```

- **Cause** is the porosity change. **Effect** is a number, not an adjective. **Alternative** is a real suggestion.
- The alternative comes from a bounded greedy scan: evaluate `ΔE[tool][cell]` over legal cells within 60 m, take the best, describe its direction and distance in words.
- **"Place anyway" MUST exist.** A tool that refuses to be overruled is a lecture, not an instrument, and planners have context we do not model.
- **"Show me"** switches to the airflow lens and flies the camera so the corridor is centred. This is the single best-designed moment in the product: the abstract claim becomes three thousand particles visibly diverting.

### 18.5 The inspector

Click a cell with no tool armed. Shows temperature, UTCI, the five fingerprint bars, the dominant mechanism named in plain words, and — the part that matters — **"would respond to"**: the top three tools ranked by `ΔE[tool][cell]` at that exact cell.

That ranked list is not a generic recommendation. It is the optimizer's own preference function, evaluated at one point, and it is what makes the diagnosis feel like a diagnosis.

### 18.6 Keyboard and accessibility

| Key | Action |
|---|---|
| `1`–`5` | select tool |
| `Q`/`E` | cycle lens |
| `Space` | toggle thermal overlay on/off |
| `Ctrl+Z` / `Ctrl+Shift+Z` | undo / redo (unlimited) |
| `Esc` | deselect tool / close panel |
| `F3` | performance overlay |
| arrow keys | pan; `+`/`−` zoom |
| `Tab` | move between HUD controls (visible focus ring, `--accent-hot`, 2 px, 3 px offset) |

⚠ A canvas game is not keyboard-accessible by default and we should not pretend otherwise. What we **MUST** provide: full keyboard operation of the HUD, the lens bar, and the optimizer; a text summary panel (`docs`-style) that states the current plan and its metrics in prose for a screen reader; and `aria-live="polite"` announcements on metric changes and on warnings. Cell-by-cell canvas navigation is out of scope and that is a documented limitation, not an oversight.

### 18.7 Undo

`items` is truth (§14.5). Undo pops, then recomputes. Because a full recompute is ~40 patch adds, undo is instant and exact — there is no accumulated-error path. Redo stack cleared on a new placement.

---

## §19 · Game modes and the ideas that make it memorable

### 19.1 Mode 1 — Explore

No tools, no budget. Pan, zoom, switch lenses, click cells. This mode alone justifies the project as a diagnostic instrument, and it is what you leave running on the table between judging slots.

### 19.2 Mode 2 — Sandbox

Unlimited resources. Place anything anywhere, break things deliberately. This is where you demonstrate the cool-pavement MRT paradox (§3.8) and the ventilation penalty with no clock running and no pressure.

### 19.3 Mode 3 — Challenge: Human vs HeatRx

```
COOL THIS BLOCK
  Budget    ₹30,00,000
  Water     8,000 L/day
  Land      1,500 m²
  Target    reduce human heat exposure by 20 %
  Time      60 seconds
```

The judge plays. They will land somewhere around −13%. Then one button: **CAN HEATRX BEAT YOU?** The optimizer runs on screen and lands near −27% under identical constraints, and the two plans sit side by side.

**Why it works:** the judge has personally experienced the combinatorial problem before you explain it. *"What you just did by hand is the problem every city planner has. Their block has millions of combinations. That is what we compute."*

### 19.4 The Regret Map — a lens nobody else will have

⚠ **This is the strongest original idea in the product and it costs almost nothing.**

A seventh lens showing, per cell:

```
regret(cell) = max over tools of  |ΔE[tool][cell]|   (normalised)
```

That is *already precomputed* in `exposure.bin` (§5.5). Zero additional compute.

What it shows is **where intervention would matter most** — which is emphatically *not* the same map as where it is hottest. A blazing empty rooftop has near-zero regret. A moderately warm pedestrian corridor with high population and low canopy has enormous regret.

Put the temperature lens and the regret lens side by side and the entire thesis of the project is visible in one image, with no narration:

> **Where it is hot ≠ where it matters.**

This single toggle is worth more than any architecture slide. Build it in Phase 06 with the other lenses; it is fifteen lines.

### 19.5 Time-of-day scrubber

Solve the baseline at **five hours** — 08:00, 11:00, 14:00, 17:00, 20:00 — offline, and let the player scrub between them.

Cost: five baseline solves (~1 minute of precompute) plus five field textures (~200 KB). Kernels are built for 14:00 only; while scrubbing, interventions display their 14:00 delta with an honest "peak-hour estimate" badge.

**Why it earns its place:** the 20:00 field is the real public-health story. Thermal mass releases stored heat at night, which is when heat mortality actually concentrates, and cool roofs shine at 20:00 in a way trees do not. Being able to *show* that, rather than assert it, is a genuinely differentiating twenty seconds.

### 19.6 The citizen ticker

The original vision asked for social-media reactions. That is not decoration if it is generated from the exposure field:

```
Every 4 seconds, sample a cell with probability ∝ P_i · Φ_i
Emit a templated post bound to that cell:
   "Waiting at [nearest POI name] and it is unbearable today."     Φ high, P high
   "Finally some shade near [POI]. Whoever planted these, thank you." after a nearby tree
   "The new white roof on [building] — the lane below feels different."
Clicking a post flies the camera to that cell and opens the inspector.
```

Each post is **traceable to a cell and a number**. It converts a metric into a voice without inventing anything. Keep the tone plain — resist writing jokes; earnest reads better and ages better.

⚠ Do **not** style these as real posts from a real platform (no logos, no fake handles, no verified badges). Render them as neutral cards labelled *simulated resident feedback*. Fabricated-looking social content is a bad look in a judged setting and is trivially avoided.

### 19.7 The optimizer's ghost

After the optimizer finishes, the player's plan and HeatRx's plan can be overlaid — the machine's placements shown as translucent phantoms over the player's solid ones, with a small diff panel:

```
  You placed 22 trees · HeatRx placed 14
  You spent ₹4.2L on pavement · HeatRx spent ₹0
  HeatRx put ₹8L into cool roofs · you put ₹2L
  Biggest single difference: the western corridor
```

It converts "the machine won" into "here is *why* the machine won", which is the difference between a party trick and a decision-support tool.

### 19.8 Postcard export

One button, one PNG: the block before and after, side by side, with the headline metrics and the block name. It goes straight into the deck, into a tweet, into the report. Fifteen minutes of work, used constantly.

---

## §20 · Validation and benchmarks

The empty `TBD` table is the single biggest weakness in the current pitch deck. This section fills it — and **all of §20.2 can be finished before a single pixel is drawn.**

### 20.1 Split the claim in two — MUST

| | Claim A — search quality | Claim B — model fidelity |
|---|---|---|
| **Statement** | Under our thermal model, mechanism-aware optimization reduces person-weighted exposure by X% more than hotspot-greedy placement at identical budget. | Our thermal model reproduces observed Landsat 9 surface temperature over this block with MAE of Y K and top-decile ranking agreement Z. |
| **Evidence** | §20.2 benchmark table, 5 policies × 30 seeds | §20.3 satellite comparison + residual map |
| **Depends on** | the engine only | the engine + the Landsat scene |

These are separate claims with separate evidence. Conflating them is exactly what a panel will pull on — *"you optimized against your own model, of course it wins."* Present both and the objection evaporates. **Rehearse the two-sentence answer.**

### 20.2 Claim A — the benchmark table

Five placement policies. Identical budget, identical water and land caps, identical simulator, identical scoring function. Needs **no renderer, no game, no UI**, which is why it is scheduled immediately after the Phase 03 optimizer core, in Phase 04.

| Policy | Definition |
|---|---|
| **Baseline** | no intervention |
| **Random** | uniform sampling over legal cells until the budget is spent |
| **Hotspot-only** | sort cells by `T_surf` descending, place the cheapest legal tool at each until budget spent — *this is what a conventional heatmap tool implies* |
| **Greedy** | at each step place the single intervention with the highest `ΔE` per rupee; repeat until budget spent |
| **HeatRx** | NSGA-II, mechanism-aware, multi-objective (§9) |

Report for each: exposure reduction %, peak surface T reduction K, mean MRT reduction K, water use, land use, cooling ROI (`person·K·h avoided per ₹ lakh`), and **mean ± standard deviation over 30 seeds**.

⚠ **A single run is an anecdote.** Seed variance on Random is large and on Greedy is small; reporting only means hides that and invites a fair criticism.

**Greedy is the honest opponent, not Random.** Greedy already uses `ΔE`, so beating it demonstrates that *portfolio* search beats *sequential* search — which is the real claim, and a more interesting one than beating a strawman. Expect the gap to come from three places: the ventilation penalty (greedy walks into corridors), the humidity saturation (greedy clusters water and trees), and shade saturation (greedy over-plants one hot cell). If those three corrections are absent, greedy will roughly tie HeatRx — which is itself a useful diagnostic that §6 is not wired in.

**Run this the day the optimizer core works.** If HeatRx does not beat greedy by a convincing margin you need to know immediately, while there is still time to change the objective — not the week of the pitch. This is the Phase 04 go/no-go gate (§25).

### 20.3 Claim B — against satellite

```
1. Solve the baseline for the exact datetime of the chosen Landsat 9 scene.
2. Aggregate MODELLED T_surf to the Landsat 30 m grid by area-weighted mean.
   (NOT the reverse — see §11.5. Upsampling Landsat to 5 m compares our
    detail against interpolation artefacts and is not a real test.)
3. Mask out cells where QA_PIXEL flags cloud/shadow, dilated by 2 pixels.
4. Report:  MAE (K) · RMSE (K) · R² · bias (K) · Spearman ρ on the top decile
5. Publish the RESIDUAL MAP beside the scatter.
```

**Targets:** MAE < 2.5 K, top-decile Spearman > 0.70. Both are honest for a reduced-order model at this resolution, and both are defensible.

**Calibration protocol — MUST avoid fitting to the test.** The three tunables (§2.3) are fitted on a **random 60% of valid cells**; all reported metrics are computed on the held-out 40%. State this. Fitting and reporting on the same cells is the most common quiet mistake in this kind of validation and a sharp reviewer will ask.

**Show the residual map.** Where the model is wrong is more persuasive than a scatter plot that hides it — and residuals will cluster somewhere interesting (usually cells with inferred building heights, §11.2, which you can then point at as a data limitation rather than a model limitation).

### 20.4 Claim C (supporting) — is the fingerprint informative?

Not a headline claim, but cheap and it pre-empts *"how do you know the mechanism attribution means anything?"*

```
Cluster the 10,000 fingerprint vectors with k-means, k = 5.
Assert: clusters correspond to interpretable urban morphologies
        (open sunlit ground / deep canyon / large flat roof /
         vegetated / ventilated open corridor)
Assert: within-cluster variance of the BEST TOOL is low —
        i.e. cells with similar fingerprints prefer similar interventions.
Report: the confusion between "hottest tool choice" and "fingerprint tool choice".
```

That last number *is* the mechanism-aware argument, quantified: **the fraction of cells where the temperature-ranked best tool differs from the fingerprint-ranked best tool.** If it is 40%, say so — that is the headline.

### 20.5 Sanity checks that catch real bugs

Cheap, fast, and each has caught a real class of error in systems like this.

| Check | Expected | Catches |
|---|---|---|
| Remove all vegetation | exposure rises | sign errors in `LE` |
| Set all albedo → 0.9 | `T_surf` collapses; pedestrian MRT falls **much less** | §3.8 wired up wrongly |
| Reverse wind direction | the warm plume flips downstream | upwind stencil orientation |
| Double `U∞` | ventilation restriction falls, exposure falls | wind scaling |
| Place one tree, kernels vs full re-solve | agree within 2% | §5.9, the master test |
| Set `P` uniform | HeatRx's answer moves toward hotspot-only | confirms the population weighting is actually driving the difference |
| Place a tree in the middle of the largest open area, no wind | ΔT field is radially symmetric | advection leaking in when `u = 0` |

### 20.6 The comparison slide

Two panels, side by side, both with real numbers:

```
  LEFT   the §20.2 benchmark table, 5 policies, mean ± sd
  RIGHT  modelled vs observed LST scatter + MAE/RMSE/R² + the residual map
```

Under both: *"Everything you watched in the demo came out of the model on the right, and the plan it produced is the row on the left."* That one sentence is the entire evidence story.

---

## §21 · Testing strategy

### 21.1 The required tests

Every `T##` referenced in this document, in one place. **All MUST run in CI.**

| ID | Layer | Assertion |
|---|---|---|
| `T01` | unit | solar noon for the block longitude within 4 min of computed; azimuth at solar noon within 2° of due south (N hemisphere) |
| `T02` | unit | third Picard iteration moves `T_s` by < 0.05 K everywhere |
| `T03` | unit | fully enclosed courtyard (φ ring of buildings) → `A_flow` solves without exception |
| `T04` | property | `T_surf < 350 K` and `> 270 K` for every cell, every block |
| `T05` | unit | on a synthetic open plaza, raising pavement α 0.12→0.40 **lowers** `T_surf` and **raises** `T_mrt` |
| `T06` | property | discrete maximum principle: `min(T_s,T_bg) ≤ T_air ≤ max(T_s,T_bg)` |
| `T07` | integration | full baseline run twice → byte-identical `baseline.json` |
| `T08` | perf | full baseline < 15 s |
| `T09` | perf | kernel precompute < 90 s |
| `T10` | unit | min truncation captured mass ≥ 0.95, mean ≥ 0.97 |
| `T11` | integration | frozen-gate linearisation error < 2% over 200 portfolios |
| `T12` | **integration — THE GATE** | 200 portfolios: mean rel. error < 2%, max < 5%, **sign agreement 100%**, ΔT RMS < 0.05 K |
| `T13` | cross-language | `simulation/interventions.py` and `worker/portfolio.ts` agree to 1e-4 on 200 portfolios |
| `T14` | integration | a synthetic sixth tool added at test time runs end-to-end without solver changes |
| `T15` | integration | `Σ P` within a factor of 2 of the census-derived expectation |
| `T16` | unit | a known landmark round-trips WGS84 → UTM → WGS84 within 1 m; `always_xy` respected |
| `T17` | unit | `legality.bin` bitfields exactly match the NaN masks in both `source.bin` and `exposure.bin`; tool-table order agrees |
| `T18` | e2e (deployed) | first SSE `generation` event arrives < 800 ms through the real proxy |
| `T19` | e2e (throttled) | first paint < 4 s, tools enabled < 8 s on Slow 3G |
| `T20` | e2e + trace | < 5 React commits during a 10 s drag |
| `T21` | unit | 500 random place/undo ops → field matches from-scratch recompute to 1e-4 K |
| `T22` | e2e | full demo script completes with the network blocked after load |
| `T23` | e2e | draw calls ≤ 12 in the default view |
| `T24` | unit | grid→screen→grid identity for all 10,000 cells at zoom 0.5, 1.0, 4.0 |
| `T25` | perf e2e | median frame time < 14 ms during a scripted drag |
| `T26` | visual | meter row mid-tween snapshot (catches proportional-figure jitter) |
| `T27` | e2e | every demo state reachable with `prefers-reduced-motion: reduce` |
| `T28` | unit | every `data/costs.yaml` entry has a non-empty `source` and `retrieved` field |
| `T29` | unit | every binary reader rejects a wrong magic and a wrong version with a *typed* error, never a silent parse |
| `T30` | integration | `/simulate` and the worker preview agree on `Δexposure` within 2% for 50 portfolios (the anti-drift test, `E04`) |
| `T31` | unit/property | aerodynamic resistance is finite and positive for every surface class; `z_rel/z0m ≥ 10`; no permitted `(z_ref − d)` is non-positive |
| `T32` | integration | exactly five UQ wind sets exist; all four response files in each agree on direction/hash/version; top-level files are byte-identical to the recorded-direction set |

### 21.2 Property-based tests

Use `hypothesis` for the physics. These find bugs that example tests never will:

```python
@given(portfolios(min_size=1, max_size=80))
def test_monotone_in_open_field(p):
    """In a flat open field with no wind, more shade never increases exposure."""
    assume(all(is_open_ground(i.cell) for i in p))
    assert exposure(apply(flat_block_no_wind, p)) <= exposure(flat_block_no_wind)

@given(portfolios(), portfolios())
def test_superposition_commutes(a, b):
    """Order of placement must not change the result."""
    assert close(apply(base, a + b).exposure, apply(base, b + a).exposure, rtol=1e-6)

@given(portfolios())
def test_undo_is_exact(p):
    s = base
    for item in p: s = place(s, item)
    for item in reversed(p): s = unplace(s, item)
    assert np.allclose(s.field, base.field, atol=1e-4)
```

⚠ `test_superposition_commutes` will **fail** once §6 corrections are added unless the corrections are applied in the fixed order of §6.4 from the *complete* portfolio rather than incrementally. That failure is a feature — it is the test that forces the correct architecture.

### 21.3 Golden files

`tests/golden/` holds the baseline `T_surf`, `T_air` and fingerprint arrays for a small synthetic block, as `.npy` with a SHA-256 in the test. Any change to the physics that moves them **MUST** be an explicit commit that updates the golden files with a note in `docs/decisions.md` saying why. This is what stops silent physics drift over three weeks of tuning.

### 21.4 Visual regression

Playwright screenshots at fixed camera positions for: default view, each of the seven lenses, hover preview, warning state, optimizer complete. Compare with a 0.2% pixel tolerance. Catches shader regressions that no unit test can see.

### 21.5 CI pipeline

```
on: push, pull_request
jobs:
  python:   ruff · mypy --strict · pytest (unit + property)  ~90 s
  physics:  pytest -m "slow"  (T07–T12, T31 on the synthetic block)  ~4 min
  bundle:   T17, T29, T32 — format identity, rejection and UQ completeness
  web:      tsc --noEmit · eslint · vitest                    ~60 s
  e2e:      playwright (T19–T27) against a built preview      ~5 min
  parity:   T13, T30  — the two tests that stop the codebases diverging
```

`T12`, `T13`, and `T30` are **required checks** once their phases exist. A PR that breaks any of them cannot merge, regardless of what else it does. Together they bound kernel-vs-full-solve error and prevent Python/TypeScript preview drift.

---

## §22 · Failure-mode catalogue

Every trap this class of system falls into, the symptom you will actually observe, the cause, and the fix. Referenced as `E##` throughout.

| ID | Symptom you observe | Root cause | Fix | Guard |
|---|---|---|---|---|
| `E01` | `RuntimeError: Factor is exactly singular` on some blocks and not others | a cell fully enclosed by φ = 0 buildings | `φ_min = 0.02`, plus `1e-9` on the diagonal | `T03` |
| `E02` | one cell reads 412 °C; the colormap is destroyed | wind → 0 in a courtyard, `r_a → ∞` | floor `u_ref ≥ 0.30 m/s` | `T04` |
| `E03` | alternating hot/cold cells in a checkerboard; looks like a shader bug | central differencing on advection at Pe ≈ 3 | first-order upwind (§3.7) | `T06` |
| `E04` | hover says −3.8%, click says −1.9% | somebody added a shortcut to the preview path | there is only one operator; delete the shortcut | `T30` (required check) |
| `E05` | cooling patch has a visible straight edge; upwind placements underperform | fixed-size symmetric kernel patch clipping the downwind plume | adaptive bbox to 97% mass (§5.3) | `T10` |
| `E06` | entire map renders black, no error in console | NaN propagated from a fill value through `exp`/`log` | clamp all ingested temps to [250, 340] K, hard-fail if > 0.5% clamped | assertion in pipeline |
| `E07` | one patch renders in wild colours; neighbours fine | `int16` overflow in a quantised kernel | assert `max\|g\|/scale < 30000` at build | build assertion |
| `E08` | 200 ms stutter every time the lens changes | LUT texture recreated per switch | pre-create all seven LUTs at load | `T25` |
| `E09` | 15 fps whenever the HUD is open | React re-rendering on every sim tick | transient store subscription + rAF DOM writes (§14.4) | `T20` |
| `E10` | tab crashes on load, or memory climbs to 2 GB | per-tile display objects, or textures recreated per frame | one mesh per layer; `texSubImage2D` only | `T23` |
| `E11` | all shadows the same length; radiation lens looks flat and wrong | `building:levels` absent, everything defaulted to 3 m | land-use height prior + `height_inferred` mask + fail block if > 60% inferred | `scripts/check_block.py` |
| `E12` | validation impossible in presentation week | chosen Landsat scene is cloudy, discovered late | shortlist **three** scenes at Phase 00, verify QA_PIXEL | pipeline assertion |
| `E13` | optimizer returns nothing; UI shows an empty panel | constraints infeasible (budget < cheapest item) | pre-check and return `ERR_INFEASIBLE_BUDGET` naming the binding constraint | §9.8 |
| `E14` | optimizer's "best" plan is 200 trees and nothing else | raw objective magnitudes (10⁸ vs 10³) wreck crowding distance | normalise all objectives to [0,1] before NSGA-II | §9.3 |
| `E15` | after 30 undos the field is subtly wrong | float32 drift from incremental add/subtract | `items` is truth; full recompute every 50 mutations and on every undo | `T21` |
| `E16` | after 20 s all wind particles are in three bright clumps | no respawn condition in stagnation zones | respawn when `\|u\| < 0.05` or out of bounds | visual check |
| `E17` | isotherms moiré when zoomed out, vanish when zoomed in | fixed-width contour on a low-res field | `fwidth()`-derived line width (§15.4) | `T24` visual |
| `E18` | shadows point the wrong way; nobody notices for two days | timezone / UTC confusion in the scene datetime | store UTC epoch + explicit IANA tz; never a bare "14:00" | `T01` |
| `E19` | geometry offset by several hundred metres, no error | block straddles a UTM zone boundary and layers reprojected independently | force one zone from the centroid; warn if within 20 km of a boundary | `T16` |
| `E20` | "−24% exposure" is dimensionally meaningless | population proxy never calibrated to a real total | calibrate to ward census (§8.3) | `T15` |
| `E21` | budget shows ₹29.999999L; totals drift over many placements | float rupees | integer paise internally, format at display only | lint rule |
| `E22` | app loads a stale bundle after a rebuild and behaves subtly wrongly | version mismatch silently tolerated | typed error on magic/version mismatch; `409` forces a cache-busted reload | `T29` |
| `E23` | a number on screen is stale but looks live | frontend invented a fallback when a request failed | never fabricate; show last-good + an explicit "could not update" chip | §13.5 |
| `E24` | one panel says 43.8 °C, another says 316.9 | two independent K→°C conversions | one `format.ts`, one `units.py` | lint rule + review |
| `E25` | four-second white screen at load; reads as broken | first paint blocked on `kernels.bin` | render the block first, enable tools when kernels land | `T19` |
| `E26` | placing one tree appears to change the colour of the whole map | colormap range recomputed per frame | freeze normalisation ranges from the baseline | visual check |
| `E27` | field animation visibly jumps backwards on rapid placement | second transition retargets `uFieldB` mid-flight | snapshot the interpolated field into A first (§17.4) | manual: place 5 trees fast |
| `E28` | SSE generations all arrive at once at the end | proxy buffering | `proxy_buffering off` + `X-Accel-Buffering: no` | `T18` |
| `E29` | audio never plays and there is no error | AudioContext created outside a user gesture | create it in the first pointerdown handler | manual |
| `E30` | optimizer result is not reproducible | module-level `np.random` somewhere | all RNG through an explicitly passed `default_rng(seed)` | `T07` |
| `E31` | demo works on the dev machine, fails at the venue | integrated GPU lacks a WebGL2 extension the shaders assume | test on an integrated-GPU machine before demo day; no float textures (§15.5) | §24 runbook |
| `E32` | the block loads but is entirely one colour | `land_class` texture uploaded with LINEAR filtering, or the palette texture is 8 px wide but sampled at the wrong offset | `NEAREST` + `CLAMP_TO_EDGE`; sample palette at `(i + 0.5)/8` | `T24` visual |

---

## §23 · Environment, repository and tooling

### 23.1 Repository layout

```
HeatSim/
├─ apps/
│  ├─ web/                       Next.js 15 · TypeScript strict · PixiJS 8
│  │  ├─ app/                    routes, layout, theme
│  │  ├─ game/
│  │  │  ├─ engine/              Pixi bootstrap, ticker, quality autotune
│  │  │  ├─ renderer/layers/     ground · roads · shadows · buildings · props
│  │  │  │                       · field · particles · overlay
│  │  │  ├─ renderer/shaders/    *.vert *.frag colocated with their layer
│  │  │  ├─ renderer/luts/       seven colormaps, generated at build time
│  │  │  ├─ camera/              iso projection · pan/zoom · picking
│  │  │  ├─ tools/               placement state machine · brushes · registry
│  │  │  ├─ overlays/            lens definitions · isotherm config
│  │  │  ├─ animation/timings.ts THE timing table — no durations elsewhere
│  │  │  └─ format.ts            every unit conversion — nowhere else
│  │  ├─ worker/
│  │  │  ├─ bundle.ts            binary parsing — the ONLY DataView in the app
│  │  │  ├─ kernels.ts           patch store · scatter-add
│  │  │  ├─ portfolio.ts         §6.4 order — mirror of interventions.py
│  │  │  └─ metrics.ts
│  │  ├─ state/                  zustand stores
│  │  ├─ components/             HUD · inspector · meters · optimizer · methods
│  │  └─ api/                    typed fetch · SSE client · error mapping
│  └─ api/                       FastAPI
│     ├─ main.py  routes/  schemas/  services/  errors.py
├─ simulation/
│  ├─ units.py                   the only K↔°C conversion in Python
│  ├─ grid.py                    cell state container
│  ├─ geometry.py                SVF · shadow raster · view factors
│  ├─ radiation.py               §3.4
│  ├─ storage.py                 §3.6 OHM
│  ├─ vegetation.py              §3.6 Priestley–Taylor
│  ├─ ventilation.py             §3.5
│  ├─ surface.py                 §3.6 closed-form T_s
│  ├─ air.py                     §3.7 sparse solve
│  ├─ comfort.py                 §3.8 MRT · §3.9 UTCI
│  ├─ fingerprint.py             §3.10
│  ├─ kernels.py                 §5  ← WRITTEN FIRST
│  ├─ corrections.py             §6
│  ├─ interventions.py           §7 · §6.4 apply order
│  ├─ exposure.py                §8
│  └─ simulator.py               orchestration
├─ optimizer/
│  ├─ encoding.py  objectives.py  constraints.py  nsga.py  pareto.py  uncertainty.py
├─ pipeline/
│  ├─ build.py  osm.py  landcover.py  thermal.py  weather.py
│  ├─ population.py  anthropogenic.py  pack.py
├─ benchmarks/
│  ├─ policies.py                random · hotspot · greedy · heatrx
│  ├─ run.py                     30 seeds, emits the §20.2 table
│  └─ results/                   committed CSV + the generated markdown table
├─ data/
│  ├─ costs.yaml                 every cost WITH a citation
│  ├─ constants.yaml             §28.1
│  └─ blocks/<block-id>/         the bundle (§11.9)
├─ scripts/
│  ├─ check_block.py             §11.1 block suitability scoring
│  ├─ record_run.py              captures a real optimizer run (§9.7)
│  └─ postcard.py                §19.8
├─ tests/
│  ├─ unit/  property/  golden/  integration/  parity/
├─ docs/
│  ├─ model.md                   the physics, for the report
│  ├─ validation.md              §20 results, regenerated by benchmarks/run.py
│  ├─ decisions.md               every MUST/SHOULD deviation, dated
│  ├─ block-selection.md         §11.1 scoring for the three candidates
│  └─ demo.md                    §30, with timings
├─ plan.md                       ← THIS FILE. The source of truth.
├─ pyproject.toml  package.json  docker-compose.yml  .github/workflows/ci.yml
```

### 23.2 Python environment

```toml
# pyproject.toml  (extract)
[project]
requires-python = ">=3.11,<3.13"
dependencies = [
  "numpy>=1.26,<3",
  "scipy>=1.11",
  "geopandas>=1.0",
  "shapely>=2.0",
  "rasterio>=1.3",
  "pyproj>=3.6",
  "pandas>=2.1",
  "requests>=2.31",
  "pvlib>=0.11",              # solar position
  "pythermalcomfort>=2.9",    # UTCI — do NOT hand-roll it
  "pymoo>=0.6",               # NSGA-II
  "pyyaml>=6",
  "fastapi>=0.115",
  "uvicorn[standard]>=0.32",
  "sse-starlette>=2.1",
  "weasyprint>=62",           # PDF export
]
[project.optional-dependencies]
dev = ["pytest>=8", "hypothesis>=6.100", "ruff>=0.6", "mypy>=1.11",
       "pytest-benchmark", "matplotlib"]
fast = ["scikit-sparse>=0.4"]   # CHOLMOD for A_flow; optional, falls back to splu
```

⚠ **`scikit-sparse` is a pain to install on Windows.** It is optional by design; `simulation/air.py` **MUST** fall back to `splu` with a one-line log message, never an ImportError. Half this team is on Windows.

⚠ Pin `numpy < 3` explicitly. A major numpy bump mid-project is not a thing you want to discover through a broken CI on the day of the pitch.

### 23.3 Node environment

```json
{
  "engines": { "node": ">=20.11" },
  "dependencies": {
    "next": "^15.0.0",
    "react": "^18.3.0",
    "pixi.js": "^8.5.0",
    "zustand": "^5.0.0",
    "earcut": "^3.0.0",
    "comlink": "^4.4.1"
  },
  "devDependencies": {
    "typescript": "^5.6.0",
    "vitest": "^2.1.0",
    "@playwright/test": "^1.48.0",
    "eslint": "^9.0.0"
  }
}
```

`tsconfig.json` **MUST** have `"strict": true`, `"noUncheckedIndexedAccess": true`. The second one is unusual and worth it: this codebase indexes typed arrays constantly and off-by-one reads returning `undefined` instead of a number is a whole bug class it eliminates.

### 23.4 Lint rules that enforce this document

Custom ESLint rules (or a `grep` in CI if that is faster to write):

```
no-raw-duration        numeric literal followed by `ms` outside animation/timings.ts
no-inline-physics      /\b(273\.15|5\.67e-8|1005|0\.41)\b/ outside simulation/ or units
no-dataview-outside    `new DataView` outside worker/bundle.ts
no-emoji-in-ui         emoji literal in components/ (§16.6)
no-float-currency      `paise` variables typed number without `| bigint` audit
```

These sound fussy. They encode the four rules in this document that everyone breaks under deadline.

### 23.5 Local development

```bash
# one-time
uv venv && uv pip install -e ".[dev]"
cd apps/web && npm ci

# build the bundle for a block (slow, cached, do once)
python -m pipeline.build --block-id guwahati-central --config data/blocks/guwahati-central/config.yaml

# the synthetic block for frontend work — available on day one
python -m pipeline.synthetic --size 40 --out data/blocks/synthetic-40

# run
uvicorn apps.api.main:app --reload --port 8000
cd apps/web && npm run dev          # proxies /api to :8000
```

`pipeline.synthetic` is **not optional**. It ships in Phase 00 and it is what unblocks Phases 05–08 from running in parallel with 01–04. A 40 × 40 hand-authored block with a plaza, a canyon, a park and a bus stop, with hand-set values, exercises every code path without waiting for real data.

---

## §24 · Deployment and the demo-day runbook

### 24.1 Deployment

```
docker-compose:
  web       Next.js standalone build, nginx in front
  api       uvicorn, 4 workers for /simulate, 1 dedicated worker for /optimize
  static    the block bundles, immutable, far-future Cache-Control
```

nginx **MUST** include, for the SSE route (`E28`):

```nginx
location /api/optimize {
    proxy_pass http://api;
    proxy_buffering off;
    proxy_read_timeout 300s;
    add_header X-Accel-Buffering no;
}
```

### 24.2 Demo-day runbook — MUST be rehearsed once, end to end, on the actual machine

```
T−7 days   Test on an INTEGRATED-GPU laptop, not just the dev machine (E31).
           Record recorded_run.json from a real optimizer run.
           Take the postcard export for the deck.
T−1 day    Full offline rehearsal: unplug the network after load (T22).
           Check display scaling — the venue projector is probably 1080p, and
           a 4K-authored HUD at 1080p looks broken. Test at 1920×1080 exactly.
           Charge everything. Bring an HDMI adapter AND a spare.
T−1 hour   Load the app once so the service worker has cached the bundle.
           Set browser zoom to 100%. Close every other tab.
           Disable OS notifications, screen dimming, and any auto-update prompt.
           Set the app to Explore mode on the default block.
T−0        Leave Explore mode running on the table between slots (§19.1).
```

**Failure drills — know the recovery for each, in advance:**

| If | Do |
|---|---|
| network dies | nothing; §14.6 covers it. Do not mention it. |
| optimizer hangs > 20 s | press Escape; it falls back to the recorded run, labelled as a replay. Say "this is a recorded run of the same solver" and continue. |
| frame rate collapses | `F3` shows why; switch off the airflow lens (particles are the biggest cost) and continue. |
| a placement produces an absurd number | switch to Explore mode and pivot to the validation slide. Do not debug on stage. |
| projector shows the wrong colours | the accessible single-hue ramp (§16.4) is one toggle away and reads better on bad projectors. |

### 24.3 What to leave running on the table

Explore mode, thermal lens, on the real block, with the regret-map lens one click away. Anyone who wanders past can pan around and click a hotspot without you being there. That is worth more than a poster.

---

## §25 · Build order

Ordered by dependency and by risk — hardest-to-fake things first. **Each phase has an exit test. Within either parallel lane, do not start the next phase until its predecessor passes.**

| # | Phase | Deliverable | Exit test |
|---|---|---|---|
| **00** | **Data bundle** | Block chosen and scored (`docs/block-selection.md`). OSM, Sentinel, Landsat, weather pulled. Population proxy built. `grid.bin` emitted. Synthetic 40×40 block shipped. | 100×100 grid of fully populated cells loads; `preview.png` looks like the real place; `check_block.py` passes; `T15`, `T16` |
| **01** | **Physics core, headless** | §3 complete. No UI. Matplotlib output only. | Modelled LST vs Landsat MAE < 2.5 K on held-out cells; all §20.5 sanity checks pass; `T01`–`T08`, `T31` |
| **02** | **Kernel engine** | §5 + §6. Default and UQ wind response sets: `kernels.bin`, `source.bin`, `exposure.bin`, `vent.bin`, plus `legality.bin`. | **`T12`** — 200 portfolios, mean error < 2%, sign agreement 100%. `T09`, `T10`, `T11`, `T17`, `T32` |
| **03** | **Optimizer core** | §9. NSGA-II encoding/operators, normalized objectives, feasibility pre-check, Pareto extraction and three named plans. Still no UI. | Fixed-seed run < 10 s; deterministic non-empty Pareto front; all returned plans satisfy budget, water and land constraints. |
| **04** | **Benchmark + uncertainty gate** | §10 + §20.2. Five policies × 30 seeds, 200-draw Monte Carlo for the three named plans, generated validation table. | Every benchmark cell has a real mean ± sd; plans have 90% intervals; **HeatRx beats greedy by a margin worth showing.** ← **GO / NO-GO GATE FOR THE WHOLE CONCEPT** |
| **05** | **Renderer — world** | Ground shader, road mesh, building mesh, baked shadows, camera, picking. `F3` overlay live from here. | Real block recognisable; 60 fps panning and zooming; ≤ 6 draw calls before overlays; `T23`, `T24` |
| **06** | **Field + lenses** | Field shader, LUT system, isotherms, **all seven lenses including the regret map (§19.4)**, 450 ms crossfade. | Seven lenses switch smoothly; heat is continuous with no visible tile edges; `T25`, `E26` visual check |
| **07** | **Placement + preview** | Worker kernel store, ghost, live readout, legality dimming, the §17.2 beat, undo. | Dragging a tree updates the field every frame with zero stutter; hover numbers match `/simulate`; `T13`, `T21`, `T27`, **`T30`** |
| **08** | **HUD, inspector, constraints** | Meters, tweened counters, fingerprint panel, "would respond to" list, methods panel. | React commits < 5 during a 10 s drag (`T20`); `T26` |
| **09** | **Do-not-plant warnings** | Ventilation sensitivity in the preview path, warning card, suggested alternative, "Show me". | A tree in the corridor is refused with a reason, a number, and a better nearby cell; the airflow lens visibly explains it |
| **10** | **Optimize + reveal** | SSE stream, candidate replay, best-so-far bar, before/after slider, plan comparison, **the optimizer's ghost (§19.7)**. | Click → result < 15 s; recorded-run fallback works with the network blocked; `T18`, `T22` |
| **11** | **Challenge mode** | Timer, target, scoring, head-to-head result screen. | A stranger completes a round with no explanation from you. |
| **12** | **Particles + polish** | Wind particles, ET particles, shimmer, isotherm drift, sound, reduced-motion path, quality autotune. | Still 60 fps with the airflow lens and 3,000 particles; `T25` on an integrated GPU |
| **13** | **Time-of-day + citizens** | §19.5 five-hour scrub, §19.6 citizen ticker, §19.8 postcard. | 20:00 field visibly differs; every citizen post traces to a cell |
| **14** | **Explainability + export** | Per-intervention justification cards, Pareto UI, PDF/GeoJSON/CSV. | A planner could hand the exported PDF to a contractor. `T28` |
| **15** | **Deck rebuild** | Rebuild around *same temperature ≠ same cause ≠ same solution*. Drop PINNs from slide 1. Replace the nine dashboard wireframes with four screenshots of the running game. Fill the TBD table from §20.2 or delete it. | Every technology on the stack slide is actually running in the build. |

### 25.1 What runs in parallel

```
Phase 00 ──┬──▶ 01 ──▶ 02 ──▶ 03 ──▶ 04 ──────────────┬──▶ 09 ─▶ 10 ─▶ 11 ─▶ 12 ─▶ 13 ─▶ 14 ─▶ 15
           │                                          │
           └──▶ 05 ──▶ 06 ──▶ 07 ──▶ 08 ──────────────┘
                (against the synthetic block)
```

The frontend first integrates the real kernel bundle in Phase 07, replacing the synthetic response data. The scientific and frontend critical paths fully rejoin before Phase 09, after Phases 04 and 08 have both passed. This is why `pipeline.synthetic` ships in Phase 00 and why the binary formats (§12) are frozen at the end of Phase 02.

---

## §26 · Team and integration protocol

### 26.1 Assignments

| Person | Deck role | Owns | Phases |
|---|---|---|---|
| **Jethin** | Backend · APIs & data | Data pipeline, population proxy, kernel packing and serving, the API, worker integration, deployment. **Everything else blocks on this — start first.** | 00 · 02 · 10(API) · 14 |
| **Satvik** | AI/ML | Physics core: radiation, storage, vegetation, ventilation, surface, air solve, MRT, UTCI, fingerprints. This is SciPy work, not PyTorch work. | 01 · 02 · 09 |
| **Maan** | AI/ML | Optimizer, benchmark harness, uncertainty, Landsat validation, `docs/validation.md`. | 03 · 04 |
| **Jatin** | Team lead · architecture | The game world: renderer, shaders, camera, picking, field and lens system, particles, performance. Plus the deck rebuild. | 05 · 06 · 12 · 15 |
| **Kavya** | Frontend · UI/UX | Tools and placement UX, HUD, inspector, optimizer panel, art direction, the animation table, challenge mode, citizen ticker. | 07 · 08 · 10(UI) · 11 · 13 |

**Two deliberate changes from the original split.** Kavya cannot own both the game world and the interface — that is two full jobs, and the world is where the performance risk lives, so Jatin takes it. And with PINNs deprioritised, Satvik and Maan move off ML onto numerical simulation and combinatorial optimization, which is where the actual difficulty is. Nobody's stated strength goes unused.

### 26.2 Integration protocol — MUST

1. **Formats freeze at the end of Phase 02.** `grid.bin`, `kernels.bin`, `source.bin`, `exposure.bin`, `vent.bin`, `legality.bin`, the UQ wind-set layout, and the §13 API schemas. After that, a change requires a version bump and a note in `docs/decisions.md`.
2. **The synthetic block ships in Phase 00** so the frontend never waits on data.
3. **`T12`, `T13`, and `T30` are required CI checks once their phases exist.** `T12` bounds fast-vs-accurate physics error; `T13` and `T30` stop `simulation/interventions.py` and `worker/portfolio.ts` from silently diverging.
4. **`docs/decisions.md` is append-only, dated, and one paragraph per entry.** Every deviation from a MUST goes there. When ChatGPT or a reviewer asks "why did you do X", the answer is a link.
5. **Nobody edits `plan.md` casually.** Changes to this file are a deliberate act with a commit message explaining what changed and why.

### 26.3 Definition of "my phase is done"

Not "the code exists". A phase is done when: the exit test passes in CI, the failure modes listed for that phase have guards, and someone else on the team has run it from a clean checkout without asking a question.

---

## §27 · Risk register

| Risk | Severity | Early signal | Mitigation |
|---|---|---|---|
| **HeatRx does not beat greedy** by a convincing margin | **Fatal** | Phase 04 benchmark | Phase 04 is the scientific go/no-go gate. If the margin is thin: check the §6 corrections are actually wired in (a purely linear engine ties greedy by construction), then check `P` is calibrated — greedy optimises temperature, we optimise person-weighted exposure, and the gap widens once population is real. |
| **Preview and accurate result disagree** on stage | **Fatal** | `T30` failing | The fast path is a controlled approximation of the same baseline physics, not an identity. `T12` and `T30` enforce the error/sign contract; never add an unvalidated shortcut or present preview values as final. |
| **Ventilation model is the weakest physics** but carries the best demo moment | High | reviewers pressing on CFD | Own it out loud, every time: "screening proxy, not CFD". Validate qualitatively against street orientation and known channelling. Never claim CFD accuracy. A volunteered limitation ends the line of questioning; a discovered one does not. |
| **The chosen block has bad OSM heights** | High | `check_block.py` at Phase 00 | Shortlist three blocks, score all three, fail any block over 60% inferred height. Discovering this at Phase 05 costs a week. |
| **Landsat scene turns out unusable** | High | QA_PIXEL check at Phase 00 | Shortlist three scenes. Verify cloud AND ST_QA. Do this in week one. |
| **Optimizer stalls or diverges live** | Medium | rehearsal | `recorded_run.json`, labelled honestly as a replay. Never put the highest-stakes 15 seconds on a live solver with no net. |
| **Venue machine has an integrated GPU and the shaders fall over** | Medium | T−7 test | Test on integrated graphics a week out. No float textures (§15.5). Quality autotune drops particle count. |
| **Population proxy is challenged as arbitrary** | Medium | any reviewer | It *is* a proxy — the defence is that it is explicit, auditable, calibrated to census, and shown in the methods panel. An explicit imperfect proxy beats an unexplained one. |
| **Scope creep** — 3D, chatbot, live satellite, "a PINN so we can say PINN" | Medium | anyone starting work not in §25 | The build order is the contract. New work needs a phase number and an exit test before it gets an hour. |
| **The two codebases drift** (Python physics vs TS worker) | Medium | `T13` failing | `T13` is a required check. If it starts failing frequently, that is a signal to generate the TS from the Python rather than hand-maintaining both. |
| **Deck still pitches the old product** | Medium | reading slide 1 | Phase 15. The deck currently leads with PINNs and shows nine dashboard wireframes; the build is a game. They must converge before submission. |

---

## §28 · Constants and citations

### 28.1 Physical constants — `data/constants.yaml`

```yaml
stefan_boltzmann:      5.670374419e-8   # W m-2 K-4   CODATA 2018
von_karman:            0.41
air_density_30c:       1.164            # kg m-3
air_cp:                1005             # J kg-1 K-1
psychrometric_gamma:   66               # Pa K-1      at sea level
priestley_taylor_alpha: 1.26            # Priestley & Taylor 1972
beer_lambert_k_ext:    0.5              # canopy extinction
human_sw_absorptivity: 0.70             # a_k, Höppe 1992
human_emissivity:      0.97             # eps_p
projected_area_factor: 0.22             # f_p, standing, azimuth-averaged
utci_no_stress_upper:  26.0             # degC, Brode et al. 2012
```

### 28.2 Tabulated coefficients — with sources

| Table | Source |
|---|---|
| OHM storage coefficients `a1,a2,a3` (§3.6) | Grimmond & Oke (1999), *Heat storage in urban areas*, J. Appl. Meteorol. 38 |
| Roughness lengths `z0m`, displacement `d` (§3.5) | Wieringa (1993) / Oke (2017) *Urban Climates*, Table 4.1 |
| Sky emissivity `ε_sky` (§3.4) | Brutsaert (1975), Water Resour. Res. 11 |
| Saturation vapour pressure, `Δ_svp` (§3.6) | FAO-56 Allen et al. (1998), Eqs. 11–13 |
| UTCI polynomial (§3.9) | Bröde et al. (2012), Int. J. Biometeorol. 56 — via `pythermalcomfort` |
| MRT six-directional formulation (§3.8) | Thorsson et al. (2007); Höppe (1992) |
| NSGA-II (§9) | Deb, Pratap, Agarwal, Meyarivan (2002), IEEE Trans. Evol. Comput. 6 |
| Solar position (§3.1) | NOAA SPA — via `pvlib` |
| Cool-pavement MRT effect (§3.8) | Erell et al. (2014); Yang, Wang & Kaloush (2015) |
| Albedo values by surface | Oke (2017) Table 2.2; Taha (1997) |

⚠ **Every cost in `data/costs.yaml` MUST carry `source:` and `retrieved:` fields.** `T28` enforces it. The cost numbers currently in §7.1 are placeholders inherited from planning conversation and are **not yet cited**. This is a 90-minute task that measurably raises the score.

---

## §29 · Known limitations and the hard questions

Write these down, rehearse them, and volunteer them. A team that names its own limitations reads as rigorous; a team caught hiding one reads as unserious.

### 29.1 Physical limitations

| Limitation | Honest statement |
|---|---|
| No CFD | "We use a porous-medium potential-flow screening model. It gets channelling and sheltering patterns right and magnitudes approximately. It is not a turbulence model and we do not claim it is." |
| Steady state, single hour | "We solve the peak-load hour. The five-hour scrub shows the diurnal shape; interventions are evaluated at 14:00." |
| Linearised radiation | "We linearise the T⁴ term about air temperature. Over our 15 K range that is under 0.3 K of error, and we can show the residual." |
| Single-bounce inter-reflection | "One bounce captures about 85% of the canyon effect; the second is under 3%." |
| Frozen-gate exposure linearisation | "The fast path freezes the UTCI stress threshold at baseline. Bounded under 2%, and the accurate path recomputes it." |
| Anthropogenic heat is a proxy | "Invented coefficients, small contribution, flagged in the UI. If we had traffic counts we would use them." |
| 2D | "We resolve the horizontal plane at pedestrian level. Vertical structure enters through sky view factor, building height, roughness, and an explicit roof-to-street coupling factor — not as a third dimension." |
| Roof coupling is coarse | "Roof heat reaches street level through an exponential mixing factor (§5.8), not a resolved plume. It is why we report cool-roof benefits separately for pedestrian exposure and for surface temperature rather than collapsing them into one number." |

### 29.2 Data limitations

- **Resolution mismatch**: Landsat thermal is 30 m (100 m native); our grid is 5 m. We aggregate our model up to compare, never interpolate Landsat down.
- **Inferred building heights**: reported as a percentage in `meta.json` and visible as a provenance layer.
- **Population is a proxy**, calibrated to ward census, auditable in the methods panel, not a measurement.

### 29.3 "Where are the PINNs?"

The deck's first slide currently leads with physics-informed neural networks. **They are not in this build, and that is a considered decision, not a shortfall.** The answer to give:

> "We started there. When we specified the PDE we needed, it turned out to be a linear elliptic operator on a 10,000-cell grid, which a sparse direct solver handles directly in milliseconds. A PINN would have approximated something we can solve numerically — and it would still have needed that solver to generate training data. We therefore factor the baseline operator and precompute its Green's-function responses for instant interaction. The complete preview includes bounded nonlinear corrections and is tested against full re-solves to stay within 2%. The neural network would have added another approximation without earning speed or evidence."

That is a stronger answer than any PINN implementation would have been, and it is true. **Phase 15 MUST remove the PINN claim from slide 1** so the answer is a design rationale rather than a correction.

### 29.4 "Isn't this just a game?"

> "The game is the interface. Every number it shows comes out of a surface energy balance solved on a 5-metre grid and validated against Landsat 9 — here is the residual map. We built it as a game because urban cooling is a combinatorial placement problem, and the fastest way to make someone understand a combinatorial problem is to let them fail at it for sixty seconds."

### 29.5 "How is this different from ENVI-met / UMEP / existing UHI tools?"

> "Those model the environment. They tell you the temperature field for a configuration you specify. They don't search the configuration space, they don't weight by who is actually outside, and they take hours per scenario. We are three orders of magnitude faster per scenario, which is what makes search possible — and search is the actual planning problem. We are less accurate than ENVI-met and we would use ENVI-met to verify a shortlist. We are a screening and prioritisation tool that hands you the shortlist."

That answer — *we are the front of the funnel, not a replacement* — is both honest and much harder to attack than claiming superiority.

---

## §30 · The demo — 2 minutes 40

Rehearse until the timings are muscle memory, then cut ten seconds.

| Time | Beat |
|---|---|
| **0:00** | *"Everyone knows trees cool cities. Nobody knows **where to put them**."* Block on screen, no overlay. It looks like a game. |
| **0:12** | Thermal lens on. The field blooms across the block over 900 ms. **Let it land in silence.** |
| **0:22** | Click a hotspot. Not "43.8 °C" — the five fingerprint bars and the dominant mechanism named. *"This is not a heatmap. This is a diagnosis."* |
| **0:38** | Click a second hotspot at the **same temperature** with a different fingerprint. *"Same temperature. Different cause. They need different interventions."* ← the entire thesis, in fifteen seconds |
| **0:50** | Switch to the **regret map** beside the thermal lens. *"Where it's hot is not where it matters."* The empty rooftop goes dark; the bus-stop corridor lights up. |
| **1:02** | Hand over the budget. Place a tree in a good spot — the wave, the counters ticking, the red retreating. |
| **1:14** | Switch to the **airflow lens**. Three thousand particles streaming through the block. Drag a tree into the corridor. Particles slow, divert, heat pools behind. The warning fires with a number. *"It also tells planners what **not** to build."* |
| **1:34** | Cool roofs and a water body. Manual total lands around **−14%**. |
| **1:44** | *"A planner cannot hand-search millions of combinations."* Press **OPTIMIZE**. |
| **1:48** | Candidates flash across the block; the best-so-far bar climbs. **Do not narrate over this.** Let them watch it. |
| **2:02** | **−27%.** Same budget. The winning configuration materialises. Before/after slider. |
| **2:12** | The optimizer's ghost: *"You spent ₹4.2 lakh on pavement. It spent nothing there, and put it into the western corridor instead."* |
| **2:22** | Click one recommended tree cluster: why here, expected impact, water, cost, **confidence interval**. |
| **2:32** | Final frame — the §20.2 benchmark table with real numbers beside the Landsat validation and residual map. *"Everything you just watched came out of that model, and that model is checked against satellite."* |

### 30.1 What to have ready for questions

- The residual map, one keypress away.
- `meta.json` open in a tab — every assumption, sourced.
- The §29 answers rehearsed, especially 29.3 and 29.5.
- The benchmark table's **standard deviations**, not just the means.

---

## Appendix A · Quick reference card

```
GRID           100 × 100 cells · 5 m · 500 × 500 m block
FLAT INDEX     j = y * 100 + x        x east, y south, origin NW
UNITS          kelvin · metres · seconds · W m-2 · integer paise
HOUR           14:00 local, scene datetime stored as UTC epoch + IANA tz

TWO OPERATORS  A_air  (advection-diffusion, upwind, M-matrix, non-symmetric)
               A_flow (porous potential flow, symmetric)
THE TRICK      baseline A_air,0 is fixed ⇒ g_j = (A_air,0⁻¹ e_j)/τ_c,0,j
               ΔT_a = g_j × s[tool][j]          shape × strength
THREE CORRECTIONS   shade saturation · ventilation feedback · humidity saturation
APPLY ORDER    humidity → shade → kernels → MRT → ventilation → exposure

OBJECTIVE      E = Σ P_i · max(0, UTCI_i − 26) · D_i     [person·K·h]
FINGERPRINT    F = [R radiation, H storage, E ET-deficit, V ventilation, A anthro]

THE GATE       T12 — 200 portfolios, mean <2%, sign agreement 100%
GO/NO-GO       Phase 04 — HeatRx must beat greedy convincingly
FIRST DATA     pipeline.synthetic + a versioned synthetic bundle
FIRST SCIENCE  the §3 baseline solver; simulation/kernels.py follows it
FIRST PAINT    < 2 s, must not block on kernels.bin

BUDGET         16.67 ms/frame · ≤12 draw calls · 3.2 ms render · 10.3 ms headroom
NEVER          physics constants in the frontend · per-tile display objects ·
               React re-render on a sim tick · a fabricated fallback number ·
               a duration literal outside animation/timings.ts
```

---

*End of specification. Version 1.1. If something in this document is wrong, fix it here first and then fix the code — not the other way round.*
