# QuietRoom Validation & Test Log

Living record of verified experiments, solver checks, ROM accuracy benchmarks, and engineering insights. Update this file whenever a new validation test or benchmark is run.

---

## Test 01 — Analytical Shoebox Room & `deal.II` Helmholtz Solver (`2026-12-19`)

- **Goal:** Verify the mesh-agnostic `deal.II` 9.5.1 C++ Helmholtz solver (`solver/src/main.cc`) against closed-form shoebox room acoustics.
- **Setup:**
  - Mesh: `data/03_meshes/shoebox_5x4x2p8/room.msh` (5.0 m × 4.0 m × 2.8 m, structured hex, $h = 0.25\text{ m}$, 3,520 cells, 4,284 scalar DoFs = 8,568 coupled real/imag DoFs).
  - Boundaries: Gmsh Physical IDs `1..6` mapped to uniform lightly damped walls ($\beta = 0.01 + 0i$).
  - Source: Corner monopole at `(0.5, 0.5, 0.4)` m, $Q_0 = 10^{-3}\text{ m}^3/\text{s}$, $\sigma = 0.2\text{ m}$.
  - Sweep: 20–200 Hz in 5 Hz steps (37 frequencies), exporting `.vtu` fields, `spl_metrics.json`, affine operators (`K`, `M`, `B_1..B_6`, `source_shape_rhs`), and complex snapshots.
- **Results:**
  - **Runtime:** 34 s total (~0.92 s/freq including `.vtu` and operator I/O).
  - **Modal alignment:** Domain RMS SPL peaks match analytical rigid-wall modes ($c = 343\text{ m/s}$):
    - `(1,0,0)` 34.30 Hz → peak at 35 Hz (80.86 dB), refined check at 34.30 Hz = 84.65 dB
    - `(0,1,0)` 42.88 Hz → peak at 45 Hz (73.46 dB), refined check at 42.88 Hz = 83.97 dB
    - `(1,1,0)` 54.91 Hz → peak at 55 Hz (85.24 dB), refined check at 54.91 Hz = 85.19 dB
    - `(0,0,1)` 61.25 Hz → peak at 60 Hz (76.16 dB), refined check at 61.25 Hz = 82.64 dB
  - **Spatial nodal verification:** `listening_pos` at room center `(2.5, 2.0, 1.2)` m sits on the nodal line of odd axial/tangential modes (flat ~55–57 dB at 34–55 Hz) and spikes on vertical/even modes (71.36 dB at 61.25 Hz, 78.00 dB at 70 Hz).
- **Status:** **PASS**

---

## Test 02 — Miki Porous EFM Absorber Treatment in `deal.II` (`2026-12-19`)

- **Goal:** Verify frequency-dependent Miki Equivalent Fluid Model (`porous_efm`) boundary damping on selective walls without remeshing.
- **Setup:**
  - Same `room.msh`; swapped `ceiling` (ID 2) and `wall_x1` (ID 4) in `materials_treated_efm.json` to 5 cm porous absorber ($\sigma = 20{,}000\text{ Pa}\cdot\text{s/m}^2$, $d = 0.05\text{ m}$).
  - Reference run: `data/04_fem_results/shoebox_treated_efm/` (11 frequencies, 25–190 Hz, runtime 10 s).
- **Results:**
  - Clear, physically consistent modal attenuation across all peaks:
    - 34.30 Hz: 84.65 dB → **80.11 dB** (-4.54 dB)
    - 42.88 Hz: 83.97 dB → **79.74 dB** (-4.23 dB)
    - 54.91 Hz: 85.19 dB → **78.74 dB** (-6.45 dB)
    - 61.25 Hz: 82.64 dB → **74.80 dB** (-7.84 dB)
- **Status:** **PASS**

---

## Test 03 — POD-Galerkin ROM Validation (`2026-12-19`)

- **Goal:** Build a mesh-agnostic POD-Galerkin ROM (`rom/pod_galerkin.py`) from the untreated `shoebox_5x4x2p8` `deal.II` run (37 snapshots, 20–200 Hz at 5 Hz step) and validate against:
  1. Training frequencies (`val_train.json`)
  2. Held-out off-grid frequencies including exact modal peaks (`val_heldout_freqs.json`)
  3. Unseen Miki `porous_efm` treated room (`val_treated_efm.json`)
- **ROM Specs:**
  - Build time: 678 ms; compressed 4,284 DoFs → **rank 65** (real orthonormal basis from `[Re(P), Im(P)]`).
  - Online solve speed: **0.14–0.18 ms/freq** (~5,000× faster than full-order `deal.II`).
- **Results:**

| Validation Suite | Mean Rel $L_2$ | Max Rel $L_2$ | Mean SPL Err | Max SPL Err | Notes |
| --- | --- | --- | --- | --- | --- |
| Training (37 freqs, 20–200 Hz) | 0.010% | 0.129% | 0.0001 dB | 0.0027 dB | Exact projection check |
| Held-out freqs (12 freqs, 22.5–192.5 Hz) | 14.04% | 62.20% | 0.27 dB | 1.16 dB | **< 0.2% $L_2$ & < 0.002 dB below 80 Hz** |
| Treated EFM room (11 freqs, 25–190 Hz) | 16.45% | 60.06% | 0.30 dB | 1.34 dB | **< 1.4% $L_2$ & < 0.06 dB below 80 Hz** |

- **Key Knowledge & Takeaways:**
  1. **Sub-80 Hz bass-modal regime is near-exact (< 0.06 dB)** even when swapping wall materials to completely unseen `porous_efm` absorbers without retraining.
  2. **Above 100 Hz**, $L_2$ error grows (15–62%, SPL up to 1.34 dB) because 5 Hz snapshot spacing becomes too coarse as 3D modal density scales with $f^3$.
  3. **Actionable improvement for future ROMs:** Use denser frequency sampling above ~90 Hz (or greedy/residual-based snapshot enrichment) to keep high-frequency $L_2$ error under 1–2% up to 200–300 Hz.
- **Status:** **PASS (with known high-frequency sampling insight)**

---

## Test 04 — Greedy RBM with Residual-Based *A Posteriori* Error Control (`2026-12-19`)

- **Goal:** Upgrade from uniform 5 Hz POD-Galerkin to Greedy RBM (`rom/greedy_rbm.py`) using the exact discrete Helmholtz relative residual $\eta(\omega) = \|\mathbf{f} - A V \mathbf{a}\|_2 / \|\mathbf{f}\|_2$ over a 1 Hz grid (20–200 Hz, 181 candidates) with target $\max \eta \le 10^{-2}$, and verify against the same held-out `deal.II` benchmarks from Test 03.
- **Convergence:**
  - Started from the 37 uniform snapshots (Round 0: $\max \eta = 1.18$ at 162 Hz, mean $\eta = 1.30 \times 10^{-1}$).
  - Converged in **7 greedy rounds** (+29 adaptive `deal.II` snapshots, all automatically placed in 104–199 Hz; total 66 snapshots, **rank 130**, total build time 37.2 s).
  - Final residual across all 181 frequencies: **$\max \eta = 6.02 \times 10^{-3}$**, **mean $\eta = 4.07 \times 10^{-4}$**.
- **Results (vs. Test 03 Uniform POD):**

| Validation Suite | Test 03 Max $L_2$ | **Test 04 Max $L_2$** | Test 03 Max SPL Err | **Test 04 Max SPL Err** | Test 04 Mean SPL Err |
| --- | --- | --- | --- | --- | --- |
| Held-out off-grid freqs (22.5–192.5 Hz) | 62.20% | **0.206%** | 1.16 dB | **0.0003 dB** | **0.0000 dB** |
| Unseen treated EFM room (25–190 Hz) | 60.06% | **36.23%** (5.54% mean) | 1.34 dB | **0.36 dB** | **0.095 dB** |

- **Speed:** **0.75 ms/freq** (~1,200× faster than full-order `deal.II`).
- **Key Knowledge & Takeaways:**
  1. Residual-driven greedy sampling cut held-out frequency $L_2$ error by **300×** (62.2% → 0.21%) and drove SPL error to **0.0003 dB** across the full 20–200 Hz band without wasting snapshots below 100 Hz.
  2. Even with **zero treated-room training snapshots**, the Greedy RBM predicts the unseen Miki `porous_efm` ceiling+wall treatment to within **0.095 dB mean / 0.36 dB max** across 25–190 Hz.
  3. Residual-based *a posteriori* checking is fast (~1 s for 181 frequencies) and ready to serve as a live safety trigger inside `optimization/`.
- **Status:** **PASS**

---

## Test 05 — Tetrahedral Mesh Verification (`deal.II` `FE_SimplexP`) (`2026-12-19`)

- **Goal:** Verify that `solver/src/main.cc` handles unstructured tetrahedral Gmsh meshes (`FE_SimplexP<3>` + `QGaussSimplex`) with the same accuracy as structured hex meshes (`FE_Q<3>`).
- **Setup:** `meshing/generate_shoebox.py --element tet --h 0.35` → `data/03_meshes/shoebox_tet_check/room.msh` (7,115 simplex cells, 1,679 DoFs, Physical IDs `1..6`).
- **Results (Domain RMS SPL vs. Hex Benchmark):**
  - 25.0 Hz: 61.60 dB (hex: 61.35 dB)
  - 34.3 Hz `(1,0,0)`: 84.79 dB (hex: 84.65 dB, Δ = 0.14 dB)
  - 42.9 Hz `(0,1,0)`: 83.94 dB (hex: 83.97 dB, Δ = 0.03 dB)
  - 54.9 Hz `(1,1,0)`: 84.68 dB (hex: 85.19 dB, Δ = 0.51 dB)
  - Affine ROM operators (`K`, `M`, `B_1..B_6`, `source_shape_rhs`) exported cleanly.
- **Status:** **PASS**

---

## Test 06 — Closed-Loop Panel Optimization (`shoebox_zoned`, 11 Zones) (`2026-12-19`)

- **Goal:** Run the full closed-loop pipeline (`meshing/` → `solver/` → `rom/greedy_rbm.py` → `optimization/optimize_panels.py` → `deal.II` verification) on a conformally zoned tetrahedral room.
- **Setup:**
  - Mesh: `meshing/generate_zoned_room.py` → 7,210 simplex cells, 1,705 DoFs, **11 Physical Surface IDs** (floor, ceiling center/border, and lower/upper halves of all 4 walls; 6 treatable zones).
  - Greedy RBM: Converged in **5 rounds / 4.81 s** (39 `deal.II` snapshots, rank 78, $\max \eta = 5.11 \times 10^{-3}$ over 25–155 Hz at 1 Hz step).
  - Optimizer: Exhaustive A/B search over all $\binom{6}{2} = 15$ two-zone combinations × 131 frequencies = **1,965 Helmholtz solves**, using 10 cm Miki `porous_efm` panels ($\sigma = 10{,}000\text{ Pa}\cdot\text{s/m}^2$).
- **Results:**
  - **ROM search time:** **647 ms** (0.33 ms/solve).
  - **Baseline untreated:** Peak = 86.30 dB, Mean = 77.75 dB, Std = 5.12 dB.
  - **Winning layout (Peak SPL):** `wall_x1_upper + wall_y0_upper` (12.6 m²) → Peak = **83.68 dB (-2.62 dB)**, Mean = 76.50 dB (-1.25 dB). Treating orthogonal upper walls damps both $x$- and $y$-axial modes simultaneously with the smallest panel area.
  - **Runner-up (DIN 18041 alignment):** `ceiling_border + wall_x1_upper` (17.4 m²) → Peak = 83.97 dB (-2.33 dB), Mean = **75.94 dB (-1.81 dB)**.
  - **Closed-loop `deal.II` verification (1.08 s, 10 frequencies):** Mean SPL error = **0.400 dB**, Max = 1.618 dB; verified `.vtu` fields written to `data/06_optimization/shoebox_zoned_2panels/dealii_verification/`.
- **Status:** **PASS**

---

## Test 07 — Real-World Room Validation on MeshRIR (`S1-M3969`) (`2026-12-19`)

- **Goal:** Benchmark zero-shot `deal.II` + Greedy RBM against real measured 3D sound fields from the **MeshRIR `S1-M3969`** dataset (`doi:10.5281/zenodo.10852693`).
- **Setup:**
  - Real room: 7.0 m × 6.4 m × 2.7 m ($V = 121\text{ m}^3$, $RT_{60} \approx 0.38\text{ s}$, measured $T = 26.3^\circ\text{C} \Rightarrow c_0 = 347.24\text{ m/s}$).
  - Mesh: `data/03_meshes/meshrir_room/room.msh` (2,880 hex cells, 3,591 DoFs, $h = 0.35\text{ m}$).
  - Zero-shot boundary prior: Uniform Sabine-derived admittance $\beta = 0.06 + 0i$ on all 6 walls (no impedance fitting).
  - Probes: 125 3D microphones ($5 \times 5 \times 5$ spanning the $1.0 \times 1.0 \times 0.4\text{ m}$ measurement cuboid) evaluated across 18 exact MeshRIR FFT bins (43.95–143.55 Hz).
  - Script: `research/benchmarks/validate_meshrir.py` → `data/04_fem_results/meshrir_room/meshrir_validation.json`.
- **Results:**
  - **Zero-shot `deal.II` vs. Real MeshRIR (125 3D mics):**
    - **43.95 Hz:** Complex spatial correlation = **0.947**, normalized spatial SPL RMSE = **2.07 dB**.
    - **44–67 Hz (low modal band):** Complex spatial correlation = **0.78–0.95** (mean ~0.83), SPL RMSE = **2.1–4.8 dB**.
    - **Full 44–144 Hz band:** Mean complex spatial correlation = **0.608**, mean normalized SPL RMSE = **5.67 dB**.
  - **Greedy RBM convergence on realistic 121 m³ room:**
    - Converged in just **2 greedy rounds / 8.06 s** (28 `deal.II` snapshots, **rank 56** / 3,591 DoFs) to $\max \eta = 2.59 \times 10^{-3}$ across 44–144 Hz (1 Hz step).
- **Key Knowledge & Takeaways:**
  1. **Real-world damping dramatically accelerates Greedy RBM:** At realistic residential damping ($RT_{60} \approx 0.38\text{ s}$), the Greedy RBM needs only ~28 snapshots and 8 s to reach $\max \eta < 3 \times 10^{-3}$—much faster than lightly damped test boxes.
  2. **Sim2Real gap above ~75 Hz confirms literature-review insight:** A uniform real-only Sabine prior tracks the real 3D field well below ~70 Hz (0.78–0.95 complex correlation), but diverges at higher frequencies where asymmetric wall impedances, wall reactance ($\text{Im}(\beta)$), and exact wall-to-origin offsets shift nodal planes. This strongly validates QuietRoom's planned **hybrid calibration** (fitting per-wall complex $\beta_j$ via fast ROM against a sparse smartphone sweep).
- **Status:** **PASS (Baseline Sim2Real Established)**

---

## Test 08 — General 3D Room Mesher: Gable Roof + Carpet + 3D Sofa (`2026-12-19`)

- **Goal:** Verify that a realistic non-shoebox 3D room defined via `schemas/room.schema.json` (pitched gable roof, 2D imprinted floor rug, and 3D subtracted sofa) runs end-to-end through `meshing/build_room.py` → `solver/` (`deal.II`) → `rom/greedy_rbm.py` with zero solver or ROM code changes.
- **Setup:**
  - Input: `data/02_perception/living_room_gable/room.json` (5.5 m × 4.2 m footprint, gable roof 2.2 m eaves / 3.4 m ridge, 2.4 m × 2.2 m `living_rug` carpet patch, 0.95 m × 2.2 m × 0.85 m `main_sofa` subtracted volume).
  - Mesh: `data/03_meshes/living_room_gable/room.msh` — 1 connected watertight volume, **62.9035 m³** (matches exact analytical volume $64.68 - 1.7765 = 62.9035\text{ m}^3$), 7,959 tetrahedra, 0 ill-shaped tets, 1,885 DoFs.
  - Physical IDs: `1` (`floor_bare`), `2` (`roof`), `3` (`walls`), `10` (`living_rug`, Miki `porous_efm`), `20` (`main_sofa`, Miki `porous_efm`).
- **Results:**
  - `deal.II` solved 30–150 Hz cleanly and wrote 13 `.vtu` fields to `data/04_fem_results/living_room_gable/` (viewable in ParaView).
  - Greedy RBM converged in **4 rounds / 3.13 s** (33 snapshots, **rank 66** / 1,885 DoFs) to $\max \eta = 5.60 \times 10^{-3}$ across 30–150 Hz (1 Hz step).
- **Status:** **PASS**

---

## Test 09 — MeshRIR Sparse-Mic Hybrid Impedance Calibration (`ISS-01`) (`2026-12-19`)

- **Goal:** Use the millisecond-fast Greedy RBM to calibrate 6 per-wall complex admittances ($\beta_j = \beta_{r,j} + i\beta_{i,j}$) from only **8 sparse corner microphones**, then verify generalization on the **117 strictly held-out 3D microphones** in full-order `deal.II`.
- **Setup:** `research/benchmarks/calibrate_meshrir.py` → exact reduced probe operator $CV$ (rel error `1.59e-15`), L-BFGS-B optimization over 12 bounded passive parameters ($\beta_r \in [0.005, 0.40]$, $\beta_i \in [-0.30, 0.30]$).
- **Results (117 strictly held-out 3D mics, 44–144 Hz):**
  - **Calibration speed:** **1.01 s** for 494 ROM evaluations (8,892 Helmholtz solves).
  - **Baseline (`deal.II`, uniform $\beta = 0.06$):** Complex Corr = **0.6138**, SPL RMSE = **5.617 dB**.
  - **Calibrated ROM:** Complex Corr = **0.6888**, SPL RMSE = **5.098 dB**.
  - **Calibrated `deal.II` (verified):** Complex Corr = **0.6935** (+0.080), SPL RMSE = **5.217 dB** (-0.40 dB).
- **Key Knowledge & Takeaways:**
  1. Confirms the NeIB / hybrid-calibration concept from the literature review: 1 second of ROM optimization from just 8 sparse mics measurably improves real-world 3D field prediction on 117 unseen mics.
  2. ROM tracked full-order `deal.II` closely (`0.689` vs `0.694`) even far outside the training admittance (`0.06` → `0.40`, `±0.30i`).
  3. Remaining ~5 dB RMSE above 75 Hz reflects frequency-dependent wall impedances and exact wall-to-origin offsets not published in MeshRIR metadata.
- **Status:** **PASS (`ISS-01` closed)**

---

## Test 10 — Unified 3D Mesher (`build_room.py`) with Windows, Doors & Panel Optimization (`ISS-04`) (`2026-12-19`)

- **Goal:** Unify wall/ceiling panel zoning, windows, doors, carpets, pitched roofs, and 3D furniture inside `meshing/build_room.py` + `schemas/room.schema.json`, and run the complete closed-loop pipeline (`build_room.py` → `deal.II` → `greedy_rbm.py` → `optimize_panels.py` → `deal.II` verification).
- **Setup:** `data/02_perception/living_room_gable/room.json` extended with `front_window` (`glass_window`), `entry_door` (`wood_door`), and 3 treatable wall panel patches (`panel_rear_wall`, `panel_side_y0`, `panel_side_y1`) + treatable gable `roof`, alongside `living_rug` and `main_sofa`.
- **Results:**
  - **Meshing:** 140 ms, 1 watertight volume (8,388 tets, 2,004 DoFs, **10 Physical Surface IDs**: `1, 2, 3, 10, 20, 30, 31, 32, 33, 34`) + auto-generated `zones.json`.
  - **Greedy RBM:** Converged in **4 rounds / 4.17 s** (33 snapshots, rank 66, $\max \eta = 9.29 \times 10^{-3}$ across 30–150 Hz).
  - **Panel Optimization:** 6 layouts × 121 frequencies (**726 solves**) in **201.5 ms**; winner `panel_side_y1 + roof` reduced peak modal SPL by **-2.02 dB** (82.58 → 80.56 dB).
  - **Closed-loop `deal.II` verification (1.38 s):** ROM vs. `deal.II` mean SPL error = **0.089 dB**, max = **0.426 dB**; verified `.vtu` fields written to `data/06_optimization/living_room_gable_2panels/dealii_verification/`.
- **Status:** **PASS (`ISS-04` closed)**

---

## Test 11 — Live Residual-Triggered ROM Enrichment in Optimizer (`ISS-05`) (`2026-12-19`)

- **Goal:** Verify that automatic *a posteriori* residual checking (`--enrich-tol 0.05`) inside `optimization/optimize_panels.py` detects high-residual treated panel layouts, queries `deal.II` on the fly at worst-case frequencies, and eliminates ROM error on strong absorbers.
- **Setup:** Same `shoebox_zoned` 2-panel optimization as Test 06, now with `--enrich-tol 0.05` checking the top-3 layouts.
- **Results (vs. Test 06 without live enrichment):**
  - Automatically added 4 targeted `deal.II` snapshots per top-3 candidate (12 snapshots total; ROM rank 78 → 102).
  - **ROM vs. `deal.II` mean SPL error:** `0.400 dB` → **0.013 dB** (**30× reduction**)
  - **ROM vs. `deal.II` max SPL error:** `1.618 dB` → **0.029 dB** (**55× reduction**)
- **Status:** **PASS (`ISS-05` closed)**

---

## Test 12 — Adjoint / Goal-Oriented RBM Enrichment & Sensitivity Ranking (`ISS-06`) (`2026-12-19`)

- **Goal:** Export exact listener-probe FE functionals (`probe_<id>_rhs.csv`) from `deal.II`, solve dual/adjoint snapshots $A(\omega)\boldsymbol{\lambda} = \mathbf{g}_{\text{seat}}$ in `rom/adjoint_enrich.py`, and compute exact analytical boundary sensitivities $|\partial \hat{p}_{\text{seat}} / \partial \beta_j| = |i k \boldsymbol{\lambda}^T B_j \mathbf{p}|$.
- **Results (`living_room_gable`, target probe `sofa_head_pos`):**
  - Enriched in **1.23 s** (+12 dual snapshots, rank 66 → 90) and stored projected `gr_sofa_head_pos` inside `rom_model_adjoint.npz`.
  - Top analytical boundary sensitivities at the sofa: `walls` (30.8%), `roof` (23.5%), `floor_bare` (16.7%), `living_rug` (6.5%), `main_sofa` (5.8%), `panel_rear_wall` (3.9%).
- **Status:** **PASS (`ISS-06` closed)**

---

## Test 13 — Multi-Criteria Panel Optimization (Seat Peak + Flatness + Cost) (`ISS-07`) (`2026-12-19`)

- **Goal:** Upgrade `optimization/optimize_panels.py` to optimize listening-seat peak SPL, seat modal flatness (std), domain peak SPL, and panel cost (€60/m²).
- **Results (`living_room_gable`, `sofa_head_pos`):**
  - Evaluated 6 layouts × 121 frequencies (726 solves) in **425 ms**.
  - Selected **`panel_side_y0 + panel_side_y1`** (**5.9 m² / €356** — 4.4× cheaper than treating the 26 m² roof in Test 10), reducing `sofa_head_pos` peak SPL from 74.62 dB → **73.44 dB** (better at the seat than the €1,571 roof option at 74.29 dB).
  - Closed-loop `deal.II` verification (1.37 s): ROM vs. `deal.II` mean SPL error = **0.002 dB**, max = **0.021 dB**.
- **Status:** **PASS (`ISS-07` closed)**

---

## Test 14 — Material-Uncertainty SPL Bounds via Greedy RBM (`ISS-12`) (`2026-12-19`)

- **Goal:** Propagate VLM material ambiguity (e.g., drywall vs. concrete, rug/sofa porosity) through the adjoint Greedy RBM via Monte Carlo sampling (`rom/uncertainty_bounds.py`).
- **Results (`living_room_gable`, `sofa_head_pos`):**
  - Executed **7,320 ROM solves** (120 material draws × 61 freqs, 30–150 Hz) in **2.52 s**.
  - Quantified 90% SPL uncertainty band: **4.94 dB mean**, **18.54 dB max** at the sharp 98 Hz modal dip; rendered `spl_uncertainty_band.png` + `uncertainty_report.json`.
- **Status:** **PASS (`ISS-12` closed)**

---

## Test 15 — Real Acoustic Fields (RAF, CVPR 2024) `EmptyRoom` vs. `FurnishedRoom` (`ISS-10`) (`2026-12-19`)

- **Goal:** Benchmark `deal.II` + Greedy RBM + 12-mic hybrid impedance calibration on the real-world **RAF** dataset (`EmptyRoom`: 47,484 RIRs; `FurnishedRoom`: 39,132 RIRs; Metashape OBJ scans), comparing a box-envelope baseline before and after ROM calibration on 88 strictly held-out 3D microphones (40–130 Hz).
- **Setup:** `research/benchmarks/validate_raf.py` → aligned 6.11 m × 8.75 m × 3.20 m envelope ($V = 171.1\text{ m}^3$, $h = 0.40\text{ m}$), 16 exact FFT bins (40–130 Hz), 12 sparse calibration mics vs. 88 held-out 3D mics.
- **Results:**

| RAF Room | Greedy RBM Build | Baseline `deal.II` (88 held-out mics) | Calibrated `deal.II` (12-mic ROM opt) |
| --- | --- | --- | --- |
| **EmptyRoom** | 11.8 s (36 snaps, rank 72, $\max \eta = 7.75\times 10^{-3}$) | Corr `0.3248` \| RMSE `7.620 dB` | **Corr `0.3735` (+0.049) \| RMSE `7.415 dB`** (1.13 s opt) |
| **FurnishedRoom** | 17.0 s (47 snaps, rank 94, $\max \eta = 1.50\times 10^{-2}$) | Corr `0.3437` \| RMSE `8.441 dB` | **Corr `0.5018` (+0.158) \| RMSE `7.709 dB`** (2.31 s opt) |

- **Key Knowledge & Takeaways:**
  1. **Greedy RBM scales cleanly to large 171 m³ real rooms** (12–17 s build, 1–2 s impedance calibration).
  2. **12-mic ROM calibration consistently improves full-order `deal.II` generalization** on 88 unseen mics (+0.158 complex correlation / -0.73 dB RMSE on `FurnishedRoom`).
  3. **Why RAF box-envelope error (~7.4–7.7 dB) is higher than MeshRIR (~5.2 dB):** RAF's OBJ scans reveal non-rectangular interior alcoves, drop-ceiling height steps (`2.64 m` vs `3.23 m`), and a directional tracked loudspeaker (whereas baseline modeled an isotropic monopole in a rectangular box). This directly motivates accurate non-rectangular polygon + furniture extraction in `perception/` + `build_room.py`.
- **Status:** **PASS (`ISS-10` closed)**

---

## Test 16 — Mid/High-Frequency Sabine/Eyring $RT_{60}$, Flutter-Echo & Pain-Point Router (`ISS-13`) (`2026-12-19`)

- **Goal:** Complement the 20–200 Hz `deal.II` FEM/ROM bass engine with an honest mid/high-frequency (125 Hz – 4 kHz) statistical $RT_{60}$ + parallel-wall flutter-echo engine (`optimization/rt60_midhigh.py`) covering speaking clarity, dinner-party echo, and karaoke vocals.
- **Setup:** Evaluated directly on `data/02_perception/living_room_gable/room.json` (air volume 62.90 m³, matching Gmsh's 62.9035 m³; Schroeder crossover ~199 Hz), comparing untreated vs. Test 13's winning `panel_side_y0 + panel_side_y1` (5.9 m²).
- **Results:**
  - **Untreated:** Speech/dinner-party $RT_{60}$ (500–2k Hz avg) = **0.622 s** (above DIN 18041 target 0.40–0.55 s); flutter-echo risk `MODERATE_TO_HIGH` on both $x$- and $y$-axes.
  - **Treated (`panel_side_y0 + panel_side_y1`):** Speech/dinner-party $RT_{60}$ = **0.446 s** (**-28.3%**, inside DIN 18041 target); $y$-axis flutter-echo risk reduced to `LOW`.
- **Status:** **PASS (`ISS-13` closed)**

---

## Test 17 — Auto-Generated Treatment Zones & Corner Bass Traps (`ISS-15`) (`2026-12-19`)

- **Goal:** Verify that `meshing/auto_zones.py` automatically derives treatable upper-wall panel zones and unobstructed corner bass-trap columns from a bare `room.json` (no hand-authored panels), passes `validate_room.py`, and meshes watertightly in `build_room.py`.
- **Results (`living_room_auto`):**
  - Auto-placed 3 wall panels (`auto_panel_x1`, `auto_panel_y0`, `auto_panel_y1` — avoiding `front_window` and `entry_door`) and 3 corner bass traps (`bass_trap_c10`, `bass_trap_c11`, `bass_trap_c01` — avoiding `subwoofer_front_left` / `entry_door` corner).
  - Passed `validate_room.py` (0 warnings) and meshed in **188 ms** into 1 watertight volume (9,054 tets, 13 Physical Surface IDs).
- **Status:** **PASS (`ISS-15` closed)**

---

## Test 18 — Seat-Based Headline dB Metrics (`ISS-14`) (`2026-12-19`)

- **Goal:** Compute transparent, user-facing headline metrics at `sofa_head_pos` (`optimization/seat_metrics.py`) combining the 30–150 Hz adjoint ROM and 250 Hz – 4 kHz Eyring $RT_{60}$.
- **Results (`living_room_gable`, untreated vs. `panel_side_y0 + panel_side_y1`):**
  - **Before:** Worst bass boom = **74.6 dB @ 119 Hz** | Evenness = **±6.7 dB** | Speech $RT_{60}$ = **0.62 s**.
  - **After:** Worst bass boom = **73.6 dB @ 119 Hz (-1.0 dB)** | Evenness = **±6.8 dB** | Speech $RT_{60}$ = **0.45 s (-0.18 s)**.
- **Status:** **PASS (`ISS-14` closed)**

---

## Test 19 — Zero-Budget Listening Seat Search (`ISS-18`) (`2026-12-19`)

- **Goal:** Re-sample existing `deal.II` `.vtu` fields across an ear-height candidate seating grid (`optimization/zero_budget.py`, 0 extra FEM solves) to find the least-boomy zero-cost seat.
- **Results (`living_room_gable`, 117 candidate seats × 13 freqs in 321.8 ms):**
  - **Current seat `[3.3, 2.2, 1.15]`:** Boom = **74.4 dB @ 120 Hz**, Evenness = **±5.9 dB**.
  - **Best zero-budget seat `[2.7, 0.95, 1.15]`:** Boom = **69.1 dB @ 60 Hz (-5.3 dB)**, Evenness = **±3.7 dB (-2.2 dB)**.
- **Status:** **PASS (`ISS-18` closed)**

---

## Test 20 — Smartphone Measurement Toolkit & Magnitude-Only ROM Calibration (`ISS-20`) (`2026-12-19`)

- **Goal:** Build and verify the smartphone measurement toolkit (`research/benchmarks/smartphone_measure.py`): Farina exponential sine-sweep generation (20–4000 Hz, 48 kHz), deconvolution + octave-band Schroeder $RT_{60}$, and **magnitude-only** ROM impedance calibration (no inter-mic phase coherence required).
- **Results:**
  - **Farina round-trip (synthetic RIR, true $RT_{60} = 0.50\text{ s}$):** Recovered `500 Hz = 0.520 s`, `1 kHz = 0.490 s`, `2 kHz = 0.486 s`, `4 kHz = 0.521 s`.
  - **MeshRIR magnitude-only calibration (NO PHASE, 8 sparse corner mics → 117 held-out 3D mics):** Converged in **1.47 s** (741 ROM evals), cutting held-out SPL RMSE from **5.617 dB → 4.903 dB (-0.71 dB)**—outperforming complex-field calibration on SPL RMSE (5.10 dB in Test 09).
- **Status:** **PASS (`ISS-20` closed)**

---

## Test 21 — `deal.II` Iterative CSL-GMRES+ILU Solver & 31.6k-DoF Scaling (`ISS-09`) (`2026-12-19`)

- **Goal:** Add `"linear_solver": "auto" | "umfpack" | "gmres"` to `solver/src/main.cc` using a Complex Shifted-Laplacian (CSL) + `SparseILU` + `SolverGMRES` preconditioner with automatic `UMFPACK` fallback on extreme lightly damped high-frequency resonances.
- **Results:**
  - **4,284 scalar DoFs (8,568 coupled, 35–120 Hz):** `gmres` ran **4.4× faster** than `umfpack` (`0.81 s` vs. `3.54 s`) with **`2.91e-9 dB`** max SPL difference.
  - **15,808 scalar DoFs (31,616 coupled, 60–250 Hz):** Solved `60 Hz` iteratively and fell back cleanly to `UMFPACK` at `150 Hz` and `250 Hz` with zero crashes.
- **Status:** **PASS (`ISS-09` closed)**

---

## Planned Real-World Validation with a Smartphone (Tests 17–23)

**Status:** PLANNED (protocol defined 2026-12-19, not yet run). Tracked as `ISS-20` – `ISS-27` in `research/progress.md`.

**Goal:** Validate QuietRoom end to end (photos → `room.json` → `deal.II`/ROM → recommendations) in real rooms using **only a smartphone** (photos + microphone), plus a tape measure for ground truth. Tests 07, 09 and 15 used research datasets; these tests use self-captured rooms.

### Instrument Constraints

| Smartphone can measure | Smartphone cannot measure reliably |
| --- | --- |
| Photos for `perception/` | Absolute SPL (uncalibrated mic) |
| Relative magnitude response between positions or before/after | Below ~30–50 Hz (MEMS mic high-pass roll-off) |
| Decay ($RT_{60}$) and echo structure | Phase (no shared clock between playback and recording) |
| Repeated measurements at a fixed spot | Differences smaller than its own repeatability (~0.5–1 dB) |

**Consequences for the pipeline:**
1. Real-room metrics are **magnitude-only**: spatial dB-map correlation and dB RMSE instead of complex correlation (Tests 07/09/15).
2. One **global gain per room** is fitted (or each frequency is normalized by its spatial mean), because the real loudspeaker output is unknown.
3. The hybrid calibration (`research/benchmarks/calibrate_meshrir.py`) needs a **magnitude-only loss** variant (`ISS-20`).
4. The **source is the room's own hi-fi speaker / subwoofer** (sweep played from a laptop, TV or USB stick). A phone loudspeaker produces almost nothing below ~200–300 Hz. Below ~200 Hz, a monopole at the measured speaker position is a reasonable source model.

### Common Measurement Protocol

- **Recording:** uncompressed WAV, 48 kHz, AGC / noise suppression / voice processing **off** (iOS measurement mode, Android `UNPROCESSED` source; verify in Test 17).
- **Signal:** 10–20 s exponential sine sweep, 20 Hz – 20 kHz, 3 repetitions per position (averaged). Transfer function by Farina deconvolution offline in Python (`ISS-20`).
- **Positions:** tape-measured, ±5 cm (sufficient below ~150 Hz where $\lambda \geq 2.3$ m). Fixed phone height and orientation on a box/stand. Loudspeaker position recorded as the simulation source.
- **Environment:** HVAC off, fridge unplugged if possible, quiet hours.
- **Pre-registration:** for every intervention test, write the model's prediction down **before** measuring.
- **Data layout:** raw recordings and positions in `data/01_inputs/smartphone/<room_name>/`.

---

### Test 17 — Smartphone Instrument Characterization (PLANNED, `ISS-21`)

- **Goal:** Establish the measurement noise floor and usable frequency range of the phone + loudspeaker chain before any model comparison.
- **Procedure:**
  1. **Repeatability:** 3–5 sweeps at one fixed position → spread per frequency (dB).
  2. **Near-field reference:** phone mic ~1 cm from the woofer cone. The near-field response is nearly room-independent, so it captures the combined loudspeaker + phone response; all room measurements are divided by it.
  3. **Low-frequency limit:** frequency where the near-field response becomes unusable.
  4. **Linearity:** sweeps at two playback levels must give the same shape (no AGC, no distortion).
- **Pass criteria:** repeatability ≤ ±1 dB in 40–200 Hz; confirmed usable lower limit (expected ~35–50 Hz); level-independent shape.

---

### Test 18 — Photo-to-Geometry Accuracy (PLANNED, `ISS-22`)

- **Goal:** Validate `perception/` and the guided capture flow (`ISS-02`, `ISS-19`) against tape-measured ground truth.
- **Procedure:** Capture 3–5 rooms with the guided flow (2–4 corner photos + scale reference + length × width confirmation). At least one capture by a person unfamiliar with the project. Optional second reference: a LiDAR AR measuring app.
- **Metrics:** length/width/height error (%), roof type correct, material labels vs. reality, capture time.
- **Pass criteria:** dimension error **< 3%** (≈ 1–2 Hz shift of the lowest axial modes), roof type 100% correct.

---

### Test 19 — Real-Room Bass Mode Frequencies (PLANNED, `ISS-23`)

- **Goal:** Validate `deal.II` modal predictions in self-captured rooms.
- **Procedure:** Sweeps in 2–4 room corners at floor level (all modes have pressure maxima at corners, giving the best SNR). Compare measured peaks with simulated probes at the same corners. Run twice: (a) VLM-derived `room.json` and materials, (b) tape-corrected geometry and user-corrected materials. This separates perception error from physics error.
- **Metrics:** peak frequency error (Hz, %), peak −3 dB width vs. simulation (checks damping / $\beta$ priors).
- **Pass criteria:** peak frequency error **< 3% below 100 Hz** with corrected geometry.

---

### Test 20 — Ear-Height Heatmap & Best-Seat Ranking (PLANNED, `ISS-24`)

- **Goal:** Validate the diagnostic heatmap (`render_heatmaps.py` slice) and seat metrics (`ISS-14`), and test the smartphone calibration sweep (`ISS-17`).
- **Procedure:** 9–15 grid positions at seated ear height (1.1–1.2 m), including the real listening seat. Compare spatially normalized dB maps per band (30–80 Hz, 80–150 Hz) with the simulated slice. Then fit per-wall admittances from 6–8 positions (magnitude-only calibration) and evaluate on the held-out rest, mirroring Test 09.
- **Metrics:** magnitude dB-map correlation, band RMSE (dB), rank of the predicted best seat among measured seats, held-out improvement after calibration.
- **Pass criteria:** dB-map correlation **> 0.7 below 80 Hz**; predicted best seat within the **measured top 3**; calibration improves held-out RMSE.

---

### Test 21 — Pre-Registered Intervention Predictions (PLANNED, `ISS-25`)

- **Goal:** Validate the product's core claim: the model correctly predicts what a change does. Covers Option A (`ISS-18`) and proxies for Options B/C.
- **Procedure:** Write down the predicted per-seat Δ SPL, then measure before/after at the same positions, in this order:
  1. **Seat move** to the recommended position.
  2. **Door open vs. closed** (large low-frequency boundary change, modeled as a wall patch with changed admittance).
  3. **Speaker move** to the suggested position.
  4. **Absorber proxy:** mattress / duvets stacked in a corner, modeled as a `porous_efm` furniture volume (expect small effects at low frequencies).
  5. Real panels, if available.
- **Metrics:** sign agreement of measured vs. predicted Δ, magnitude error of Δ (dB), Δ relative to the Test 17 noise floor.
- **Pass criteria:** correct sign in all cases where the measured effect exceeds the noise floor; |measured − predicted Δ| **≤ 1.5 dB**.

---

### Test 22 — Measured $RT_{60}$ & Flutter Echo vs. Statistical Engine (PLANNED, `ISS-26`)

- **Goal:** Validate `optimization/rt60_midhigh.py` (Test 16, `ISS-13`) in real rooms.
- **Procedure:** Octave-band $RT_{60}$ (125 Hz – 4 kHz) by Schroeder backward integration of the deconvolved impulse responses; balloon pop or hand clap as a secondary impulsive source. Flutter: hand claps between parallel bare walls, inspect the impulse response / spectrogram for periodic reflections.
- **Metrics:** per-band $RT_{60}$ error (%), flutter flag agreement.
- **Pass criteria:** $RT_{60}$ within **±20%** (typical statistical-model accuracy); flutter flags match observations.

---

### Test 23 — Multi-Room Generalization (PLANNED, `ISS-27`)

- **Goal:** Show that results hold beyond a single room.
- **Procedure:** Repeat Tests 18–22 in **≥ 3 rooms** of different types, e.g. a small bedroom, a living room, and a room with a sloped / gable ceiling (not covered by public datasets, see `ISS-11`).
- **Metrics:** per-room summary table of all Test 18–22 metrics.
- **Pass criteria:** Test 18–22 criteria met in at least 2 of 3 rooms, with failures explained.

**Minimum viable run (one room, ~2–3 h):** Test 17 → Test 19 (corners) → Test 20 (grid) → Test 21 (door + seat move).

---

## Open Next Validation Milestones
- [x] **ROM residual-based greedy sampling:** Completed in Test 04 (0.21% max $L_2$, 0.0003 dB max SPL on held-out freqs).
- [x] **Tet-mesh verification:** Completed in Test 05 (`FE_SimplexP` matches hex within ~0.03–0.5 dB).
- [x] **Optimization loop prototype (`optimization/`):** Completed in Test 06 (1,965 solves in 647 ms + closed-loop `deal.II` verification).
- [x] **Real-world dataset baseline (`MeshRIR`):** Completed in Test 07 (0.95 complex spatial corr at 44 Hz; 8 s Greedy RBM convergence on 121 m³ room).
- [x] **General 3D room geometry (`room.schema.json` + `build_room.py`):** Completed in Test 08 (gable roof + carpet + 3D sofa end-to-end).
- [x] **Hybrid impedance calibration on MeshRIR:** Completed in Test 09 (1.01 s ROM calibration from 8 mics → +0.080 complex corr on 117 held-out mics in `deal.II`).
- [x] **Perception tier (`perception/`):** VLM room-photo → `room.json` pipeline + validator (`ISS-02`, `ISS-03`, `ISS-11`; quantitative VLM benchmark tracked as `ISS-47`).
- [x] **Smartphone measurement tooling (`ISS-20`):** sweep generator, deconvolution, near-field normalization, magnitude-only calibration (Test 20).
- [ ] **Real-world smartphone validation (Tests 17–23, `ISS-21` – `ISS-27`):** `ISS-21/23/26` completed on 1 room; `ISS-25` smoothness passed / peak-boom failed pre-registered sign check; `ISS-22/24/27` still open.
