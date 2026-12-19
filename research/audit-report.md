# Comprehensive Technical & Scientific Audit: QuietRoom

- **Repository:** `https://github.com/BeginnerCoderEurope/quietroom` (audited at commit `f66574f` on `main`, plus local uncommitted `README.md` edits and untracked `REPRODUCE.md`)
- **Audit Date:** 2026-12-19
- **Auditor Perspective:** Independent Senior Research Scientist, Computational Acoustics & Software Architecture Auditor

---

## 1. Executive Summary

### Central Idea & Problem
**QuietRoom** attempts to bridge the gap between high-accuracy engineering acoustics software (e.g., COMSOL Multiphysics, which requires manual CAD, meshing, and domain expertise) and consumer room-mode calculators (which assume empty shoebox rooms and ignore sloped ceilings, furniture, and localized standing waves). It proposes an end-to-end pipeline that turns 1–5 consumer smartphone photos of a living room into a 3D physics-based acoustic simulation and optimizes acoustic treatments (wall panels, bass traps, wood-slat panels, rugs, curtains, window states, and zero-cost listening-seat moves).

### Proposed Solution & Differentiating Design
QuietRoom's strongest architectural decision is **strictly isolating probabilistic AI to the perception front end** (`perception/`), while delegating geometry, physics, and optimization to **deterministic PDE mathematics**:
1. **Perception (`perception/`):** Vision-Language Model (VLM: Gemini, OpenAI, or local Ollama) extracts a schema-validated `room.json` with a self-repair validation loop.
2. **Meshing (`meshing/`):** OpenCASCADE/Gmsh scripts convert `room.json` into a watertight 3D tetrahedral mesh with subtracted furniture, pitched roofs (`flat`, `shed`, `gable`), and imprinted surface patches.
3. **Physics Core (`solver/`):** A C++17 `deal.II` 3D frequency-domain Helmholtz finite element solver (20–200 Hz) with locally reacting Miki porous, slotted wood-slat Helmholtz, and radiation-aperture boundary conditions, plus a Complex Shifted-Laplacian (CSL) GMRES+ILU iterative solver with UMFPACK fallback.
4. **Reduced-Order Modeling (`rom/`):** An affine-operator Greedy Reduced Basis Method (RBM) with exact discrete residual error control and adjoint seat-sensitivity enrichment, enabling millisecond material/zone sweeps.
5. **Hybrid Optimization & UI (`optimization/`, `app/`):** Combines low-frequency FEM/ROM bass optimization with octave-band Sabine/Eyring $RT_{60}$ (125 Hz–4 kHz) and a local zero-framework HTTP Web Studio (`app/server.py`).

### Target Beneficiaries & Current Maturity
- **Who benefits:** Acoustic hobbyists, hi-fi enthusiasts, home-studio builders, and computational acoustics researchers interested in RBM-accelerated residential room acoustics.
- **Current maturity:** **Early-stage research prototype / alpha proof-of-concept** (7 commits all authored on a single day, 2026-12-19; version `0.1.0`; no CI/CD or formal releases).

### Overall Assessment
QuietRoom has a **genuinely strong core physics-and-ROM kernel** (`solver/src/main.cc`, `rom/greedy_rbm.py`, `rom/adjoint_enrich.py`) that is cleaner and more mathematically honest than typical AI-acoustics demos. However, **critical reproducibility and product-integration gaps** undermine its stated user-facing workflow: the recommended Docker quick start crashes on a fresh clone due to gitignored `data/`, the Web Studio mocks calibration and does not wire photo uploads into the VLM/mesher/ROM pipeline, several `REPRODUCE.md` CLI commands use invalid flags, the VLM perception tier lacks any reported quantitative benchmark results, and the pre-registered real-room seat-move test failed on its primary peak-boom metric.

---

## 2. Idea and Conceptual Innovation

### Problem Definition & Logical Justification
The problem—making wave-based low-frequency room acoustics accessible for non-rectangular, furnished residential rooms—is clearly defined and well-motivated. Below the Schroeder frequency ($f_S \approx 2000\sqrt{RT_{60}/V} \approx 150\text{--}250\text{ Hz}$ in typical living rooms), geometric acoustics (ray tracing / image-source) fails to capture standing-wave modal peaks, diffraction around furniture, and sloped-ceiling modes.

### Original Contributions vs. Reused Ideas
- **Reused established methods:**
  - Frequency-domain 3D Helmholtz FEM (`deal.II`), Complex Shifted-Laplacian (CSL) preconditioning, Miki (1990) porous absorber impedance, slotted Helmholtz resonator impedance, Farina (2000) exponential sine sweep deconvolution, Schroeder backward integration, Sabine/Eyring $RT_{60}$, and affine Greedy RBM with adjoint enrichment.
- **Potentially novel / original synthesis:**
  - Closing the loop from **VLM-extracted JSON → watertight OpenCASCADE Gmsh → affine `deal.II` Helmholtz → Greedy RBM with live residual-triggered enrichment & adjoint seat sensitivity → mandatory full-order FEM verification** in a single open-source residential acoustics repository.
  - Using **exact adjoint boundary sensitivities** ($|\partial \hat{p}_{\text{seat}} / \partial \beta_j| = |i k \boldsymbol{\lambda}^T B_j \mathbf{p}|$) both to enrich the reduced basis and to rank the 1–2 highest-impact user questions ("Is your wall drywall or concrete?").
  - Combining **magnitude-only** sparse-microphone ROM impedance calibration (no inter-mic phase synchronization required) with consumer smartphone Farina sweeps.

### Conceptual Weaknesses & Unexplored Opportunities
1. **Rigid boundary / fixed-geometry limitation of affine RBM:** The affine decomposition $A(\omega, \boldsymbol{\beta}) = K - \tilde{k}^2 M + i k \sum_j \beta_j B_j$ only allows millisecond updates when *surface admittances* change on pre-imprinted patches. Moving a speaker, relocating a sofa, or changing panel dimensions requires re-meshing and re-building the ROM—limiting true layout optimization.
2. **Monopole source assumption:** Real loudspeakers have cabinet dimensions, baffle step, port tuning, and directivity; TV/bookshelf speakers roll off steeply below 80–120 Hz, which directly confounded the project's own real-room test (`ISS-25`).
3. **Unexplored opportunities:** Parametric geometric morphing or multi-source Green's function superposition (storing a small grid of candidate speaker positions in the ROM) would unlock zero-remesh speaker placement optimization.

---

## 3. Scientific Foundation and Methodology

### Mathematical Formulation Audit (`solver/src/main.cc` & `rom/`)
Inspecting [`solver/src/main.cc`](../solver/src/main.cc#L604-L664) confirms the weak form of the lossy Helmholtz equation under the $e^{+i\omega t}$ time-harmonic convention:
$$\int_\Omega \nabla \phi \cdot \nabla \hat{p}\,dV - \tilde{k}^2 \int_\Omega \phi \hat{p}\,dV + i k_r \sum_j \beta_j(\omega) \int_{\Gamma_j} \phi \hat{p}\,dS = -i\omega\rho_0 \int_\Omega \phi q\,dV$$
with $\tilde{k} = k_r - i k_i$ ($k_i \ge 0$).

- **Sign & Convention Consistency (Verified Correct):**
  - Outward-normal Robin BC $\frac{\partial \hat{p}}{\partial n} = -i k_r \beta \hat{p}$ produces $+i k_r \beta B_j$, matching $e^{+i\omega t}$.
  - Miki (1990) porous surface impedance $Z_s = Z_c \coth(\gamma d)$ has negative reactance (cavity compliance) at low $kd$, while slotted resonator inertance (`+omega * rho0 * t_eff / eps`) and radiation aperture reactance (`+x1`) have positive reactance under $e^{+i\omega t}$ — ensuring physically correct Helmholtz resonance cancellation.
  - Adjoint sensitivity in [`rom/adjoint_enrich.py`](../rom/adjoint_enrich.py#L75-L80) correctly exploits the **complex symmetry** ($A^T = A$, not Hermitian) of the Helmholtz operator, computing $\partial J / \partial \beta_j = -i k_r \boldsymbol{\lambda}^T B_j \mathbf{p}$ via un-conjugated `np.dot`.

### Scientific & Methodological Flaws Identified
1. **Miki (1990) Extrapolated Far Below Its Validity Floor (`ISS-48`):**
   Miki's empirical power law ($Z_c/\rho_0 c_0 = 1 + 0.070 X^{-0.632} - i\,0.107 X^{-0.632}$, $X = f/\sigma$) is calibrated for $0.01 \le f/\sigma \le 1.00$ (Miki, *J. Acoust. Soc. Jpn.* 1990). In [`schemas/material_catalog.json`](../schemas/material_catalog.json#L54-L74), QuietRoom applies it to `carpet_thick` ($\sigma = 30{,}000$) and `acoustic_panel_5cm` ($\sigma = 20{,}000$) down to 20–150 Hz, where $X = 6.7\times 10^{-4}$ to $7.5\times 10^{-3}$—more than an order of magnitude below the empirical calibration floor.
2. **Locally Reacting vs. Extended-Reaction Conflation (`ISS-48`):**
   While [`research/literature-review.md`](literature-review.md) cites Pind et al. (2020) and Kaltenbacher & Schoder (2025) on volumetric *extended-reaction* EFM, [`solver/src/main.cc`](../solver/src/main.cc#L81-L97) implements a **locally reacting** normal-incidence surface impedance $Z_s = Z_c \coth(\gamma d)$ (even for a 35 cm thick `upholstered_sofa`). This is a reasonable engineering simplification for thin wall panels, but not extended-reaction physics.
3. **Under-Resolved Mesh & Dispersion/Pollution Error (`ISS-48`):**
   Default `mesh_element_size_m = 0.35` m (`0.40` m in RAF) with linear P1 elements (`fe_degree = 1`) yields only $\lambda/h \approx 6.5$ elements/wavelength at 150 Hz and $\approx 4.9$ at 200 Hz (and $< 4$ at 250 Hz). For 3D linear Helmholtz FEM, $< 10$ elements/wavelength introduces substantial numerical dispersion (phase speed error) and $k^3 h^2$ pollution error, shifting simulated modal frequencies upward at higher frequencies.
4. **Unweighted Nodal RMS Metric (`ISS-51`):**
   [`solver/src/main.cc`](../solver/src/main.cc#L234-L238) and [`rom/pod_galerkin.py`](../rom/pod_galerkin.py#L106-L108) compute `domain_rms_spl` as an unweighted mean over DoF values rather than the true volume-weighted $L_2(\Omega)$ norm $\sqrt{\frac{1}{2|\Omega|}\mathbf{p}^H M \mathbf{p}}$. On unstructured tetrahedral meshes with varying element density, this biases the metric toward densely meshed regions.
5. **Frequency-Only Offline Greedy RBM (`ISS-51`):**
   [`rom/greedy_rbm.py`](../rom/greedy_rbm.py#L151-L195) trains its greedy basis solely over frequency $\omega$ at a *fixed* untreated material state, rather than jointly over $(\omega, \boldsymbol{\beta})$. Consequently, treated-room $L_2$ error can reach 36% without live enrichment (`validation-log.md`, Test 04).
6. **Closed-Window Transmission Heuristic (`ISS-48`):**
   [`app/server.py`](../app/server.py#L562-L563) multiplies closed-window boundary absorption power by an ad-hoc `tx_factor = 1.0e-3` (`-30 dB`), conflating surface absorption with sound transmission loss ($R_w$).

### Epistemic Classification
| Category | Examples in QuietRoom |
| --- | --- |
| **Established scientific knowledge** | 3D Helmholtz weak form, affine RBM projection, exact symmetric adjoint gradients, Farina ESS deconvolution, Schroeder $RT_{60}$, Sabine/Eyring formulas. |
| **Reasonable engineering assumptions** | Locally reacting Miki surface impedance for thin panels, Gaussian-regularized monopole source ($\sigma = 0.15\text{--}0.20\text{ m}$), Schroeder crossover split between FEM (<200 Hz) and Eyring (>250 Hz), magnitude-only calibration with per-frequency gain offset. |
| **Experimental hypotheses** | Sparse 6–8 smartphone sweep calibration reliably generalizes across residential rooms >80 Hz; VLM photo extraction achieves <3% geometric error across diverse sloped-roof rooms. |
| **Unsupported / overstretched claims** | `REPRODUCE.md` citing post-hoc `-5.1 dB` peak-over-median seat improvement without noting the pre-registered peak-boom failure; `tx_factor = 1e-3` window leakage model; Miki EFM accuracy at $f/\sigma < 0.001$. |

---

## 4. Technical Architecture and Implementation

### Architecture & Code Organization
The codebase (~10,271 lines across 74 core tracked files in the initial release, now 103 tracked files) is cleanly partitioned into modular tiers (`perception/`, `meshing/`, `solver/`, `rom/`, `optimization/`, `app/`, `quietroom_common/`, `schemas/`, `tests/`, `research/`). Using [`schemas/material_catalog.json`](../schemas/material_catalog.json) as a single source of truth across Python tiers and validating C++/Python parity to `< 1e-8` in [`tests/test_physics_solver.py`](../tests/test_physics_solver.py#L96-L176) is strong software engineering.

### Specific Bugs, Bottlenecks & Fragile Components

1. **CRITICAL — Fresh-Clone & Docker Crash (`ISS-44`):**
   [`app/server.py`](../app/server.py#L251-L263) hardcodes `QuietRoomBackend("living_room_gable")` loading from `data/02_perception/...`, `data/03_meshes/...`, `data/04_fem_results/...`, and `data/05_rom/...`. Because [`.gitignore`](../.gitignore#L4) excludes `data/` and [`docker-compose.yml`](../docker-compose.yml#L12) mounts `./data:/app/data`, running the recommended `docker compose up --build` (or `tests/test_app_api.py`) on a fresh clone immediately crashes with `FileNotFoundError`.
2. **CRITICAL — Mocked Calibration & Unwired Photo Pipeline (`ISS-45`):**
   - `POST /api/calibrate-sweep` ([`app/server.py`](../app/server.py#L795-L803)) does **not** run `calibrate_magnitude_only()` on uploaded audio; it merely toggles a boolean `BACKEND.calibrated` to swap between two precomputed synthetic Monte Carlo bands (`scale=1.0` vs `scale=0.35`).
   - `POST /api/upload-photos` ([`app/server.py`](../app/server.py#L759-L772)) saves images to disk, but no endpoint invokes `perception/extract_room.py`, `meshing/build_room.py`, or `rom/greedy_rbm.py`. The UI is locked to the precomputed `living_room_gable` room.
3. **MAJOR — Approximate 2D Heatmap Projection & Misleading Slice Height (`ISS-49`):**
   [`_build_slice_grid()`](../app/server.py#L270) slices at `z_slice=0.60` m (knee height, not seated ear height ~1.15 m, despite UI/comment references to ear height) and constructs `self.slice_op = Y_slice @ np.linalg.pinv(C_basis, rcond=1e-4)` ([`app/server.py`](../app/server.py#L451)) from only 13 baseline VTU snapshots. Any ROM basis vectors beyond those 13 snapshots (greedy/adjoint/treated modes) are silently truncated to zero in the 2D heatmap.
4. **MAJOR — Geometry & Meshing Limitations (`ISS-50`):**
   - [`meshing/build_room.py`](../meshing/build_room.py#L145-L164): `shed` roof branch completely ignores `slope_axis` (always slopes along `y`), unlike `gable`.
   - [`meshing/build_room.py`](../meshing/build_room.py#L168-L239): Physical IDs are assigned as `10+idx` (floor patches), `20+idx` (furniture), `30+idx` (wall patches) — silently colliding if a room has $\ge 10$ floor patches or furniture items.
   - [`perception/validate_room.py`](../perception/validate_room.py#L150-L169): Rejects wall patches not lying on the outer bounding box (`xmin/xmax/ymin/ymax`), preventing windows, doors, or panels on interior re-entrant walls of L-shaped rooms.
   - [`optimization/rt60_midhigh.py`](../optimization/rt60_midhigh.py#L68-L86): Uses bounding-box perimeter `2*(lx+ly)` for `wall_area_total` instead of true polygon perimeter, and `floor_area * h_avg` for volume (inexact for asymmetric non-rectangular footprints under pitched roofs).
5. **MODERATE — Solver Memory & Assembly Bottlenecks (`ISS-51`, `ISS-45`):**
   - [`setup_system()`](../solver/src/main.cc#L461-L462) allocates every boundary matrix `B_matrices[bid]` on the full volumetric `scalar_sparsity` pattern (wasting memory linearly with zone count).
   - [`solve_frequency()`](../solver/src/main.cc#L642-L651) calls `B_mat.el(row, col)` (binary search) for every boundary matrix on every volumetric nonzero at every frequency.
   - [`rom/adjoint_enrich.py`](../rom/adjoint_enrich.py#L75-L76) calls SciPy's SuperLU `spsolve` in Python on the full 3D matrix, which will bottleneck severely at $>10\text{k}$ DoFs.
   - [`app/server.py`](../app/server.py#L535) omits `air_alpha` (`ki`) in `simulate_rom()`, slightly diverging from `solver/src/main.cc` when air attenuation is non-zero.
6. **Security Considerations (`ISS-45`):**
   - Runs plain HTTP on `0.0.0.0:8765` in Docker with no authentication, no CSRF protection, and no `Content-Length` cap (memory DoS risk on untrusted LANs).
   - Because modern mobile browsers block `navigator.mediaDevices.getUserMedia` over non-HTTPS LAN origins, the live phone mic button on `/mobile-upload` cannot work over Wi-Fi without TLS (correctly caught with a fallback message to upload `.wav` files).
   - Path traversal on photo uploads is properly mitigated via `Path(...).name` ([`app/server.py`](../app/server.py#L767)).

---

## 5. Experimental Validation and Results

### Live Test Suite Verification
Running `python3 -m unittest discover -s tests -v` in the local workspace (with prebuilt `solver/build/quietroom_solver` and local `data/`):
- **Result:** **12/12 tests passed in 17.14 s.**
- **Coverage assessment:** Strong physics regression checks (analytical 34.30 Hz shoebox mode, GMRES vs. UMFPACK `< 1e-4 dB`, hex vs. tet `< 1.5 dB`, C++ vs. Python Miki/slotted/aperture residual `< 1e-8`, Greedy RBM regression, Farina round-trip, schema & example validation).
- **Blind spots:** No tests for `perception/extract_room.py` (beyond dry-run), no tests for `rom/adjoint_enrich.py` or `rom/uncertainty_bounds.py`, no tests for `optimization/optimize_panels.py` or `zero_budget.py`, and `test_app_api.py` silently depends on gitignored `data/`.

### Audit of Benchmark Claims & Real-World Validation
1. **Analytical & ROM Verification (Strong / Verified):**
   - `deal.II` analytical modes, CSL-GMRES+ILU 4.4× speedup, and `< 0.03 dB` ROM-vs-`deal.II` error with live residual-triggered enrichment are well-documented in [`research/benchmarks/validation-log.md`](benchmarks/validation-log.md) and backed by automated tests.
2. **Public Real-World Datasets — MeshRIR & RAF (Credible / Transparent):**
   - On MeshRIR (`121 m³`, 125 mics), zero-shot uniform-prior correlation is 0.78–0.95 below 70 Hz (0.608 across 44–144 Hz, 5.67 dB RMSE). Sparse 8-mic ROM calibration improves held-out 117-mic complex correlation by `+0.080` (`deal.II` verified), and magnitude-only calibration reduces RMSE `5.62 → 4.90 dB`.
   - On CVPR 2024 RAF (`171 m³`), box-envelope RMSE is higher (`7.4–7.7 dB`) with `+0.158` held-out correlation gain on `FurnishedRoom` after 12-mic calibration. Limitations (alcoves, drop ceilings, directional speaker) are honestly analyzed.
   - *Note:* Raw MeshRIR/RAF datasets were not re-run during this audit (external downloads), so these numbers are audited from logged outputs and inspection of `validate_meshrir.py`, `calibrate_meshrir.py`, and `validate_raf.py`.
3. **Pre-Registered Real-Room Smartphone Validation — Critical Reporting Discrepancy (`ISS-46`):**
   - Comparing [`REPRODUCE.md`](../REPRODUCE.md#L151) against [`research/benchmarks/iss25_my_living_room_preregistration.md`](benchmarks/iss25_my_living_room_preregistration.md#L58-L78):
     - `iss25_my_living_room_preregistration.md` honestly records **FAIL on peak bass boom** (`M_best_sofa`: measured `+4.7 dB` vs `-3.0 dB` predicted; `M_best_room`: `+3.5 dB` vs `-5.2 dB` predicted — wrong sign on both) and **PASS on smoothness** (`-2.8 dB` vs `-2.3 dB`), noting 4.6 dB repeat-take gain drift, TV speaker roll-off below 115 Hz, and an unexplained discrepancy when re-probing the FEM fields (`-3.9 / -1.1 dB` vs pre-registered `-3.0 / -2.3 dB`).
     - Yet `REPRODUCE.md` headlines only a post-hoc metric (`-5.1 dB peak-over-median`) without disclosing the pre-registered failure, and the scoring script (`/tmp/claude-1000/.../score_iss25.py`) is not in the repository.
4. **VLM Perception Tier — Unvalidated (`ISS-47`):**
   - Despite building a 24-room synthetic benchmark generator (`perception/generate_synth_benchmark.py`), **no quantitative VLM accuracy results** (dimension error %, roof classification accuracy, material F1, or JSON repair rate) are reported anywhere in the repo for Gemini, OpenAI, or Ollama.

### Capability Classification
| Status | Capabilities |
| --- | --- |
| **Demonstrated** | `deal.II` 3D hex/tet Helmholtz FEM; Miki/slotted/aperture impedance parity (`<1e-8`); Greedy RBM + live enrichment (`<0.03 dB`); adjoint sensitivity; Eyring $RT_{60}$ + flutter check; Farina sweep deconvolution; MeshRIR/RAF sparse-mic calibration scripts. |
| **Partially Implemented** | Web Studio (`app/server.py` works only on prebuilt `living_room_gable`, mocks calibration, lacks VLM/meshing orchestration); VLM photo-to-JSON (`extract_room.py` implemented but unbenchmarked); real-room smartphone validation (`ISS-21/23/26` done on 1 room, `ISS-25` mixed/failed on peak, `ISS-22/24/27` incomplete). |
| **Theoretical / Aspirational** | One-command Docker photo-to-simulation consumer experience; >80 Hz consumer smartphone calibration in the browser; multi-room VLM generalization (<3% geometric error). |

---

## 6. Practical Applications and Real-World Value

QuietRoom is **not yet production-ready** for non-technical consumers, but its modular physics/ROM backend already has clear practical utility for technical users.

### Scenario 1: Residential Hi-Fi / Home-Theater Bass-Mode Diagnostics & Panel Screening
- **Usefulness:** High for low-frequency modal planning (30–120 Hz) in irregular or sloped-roof living rooms where shoebox calculators fail.
- **Feasibility:** High via CLI today (`build_room.py` → `greedy_rbm.py` → `optimize_panels.py`).
- **Required Adaptations:** Wire `app/server.py` to build rooms on demand; add finer mesh auto-sizing ($\ge 10$ elem/$\lambda$) or P2 elements; add speaker position search.
- **Impact & Barriers:** Moderate-to-high impact for enthusiasts; main barrier is geometry input friction and ~5 dB uncalibrated uncertainty above 80 Hz.

### Scenario 2: Rapid Architectural Acoustics Pre-Screening for Small Studios / Offices
- **Usefulness:** Moderate-to-high for combining low-frequency modal checks with DIN 18041 mid/high $RT_{60}$ and flutter checks.
- **Feasibility:** Medium—requires fixing bounding-box wall-patch limits (for L-shaped rooms), `shed` roof `slope_axis`, and non-rectangular $RT_{60}$ perimeter/volume math.
- **Required Adaptations:** Support arbitrary-angle walls, extended-reaction or measured ISO 354 impedance tables, and calibrated sound-transmission loss ($R_w$) for apertures.
- **Impact & Barriers:** Competes with commercial tools (ODEON, Treble) that offer certified material libraries and ray-tracing/hybrid auralization.

### Scenario 3: Academic Research Testbed for Physics-Informed / Hybrid Room Acoustics
- **Usefulness:** High—provides a clean, reproducible C++ `deal.II` + Python Greedy RBM + adjoint + MeshRIR/RAF benchmark harness.
- **Feasibility:** High immediately once `REPRODUCE.md` CLI flags and fresh-clone bootstrap are fixed.
- **Required Adaptations:** Add CI/CD, commit scoring scripts, publish VLM benchmark baselines, and add joint $(\omega, \boldsymbol{\beta})$ greedy sampling.
- **Impact & Barriers:** High value for researchers exploring sim2real impedance calibration (NeIB-style) and RBM-accelerated inverse acoustics.

---

## 7. Comparison with Existing Solutions

| Dimension | QuietRoom | COMSOL Acoustics | Treble Technologies | FEniCSx / Bempp-cl | REW Room Sim / Amroc | Neural Fields (RAF / AVR / M-CAPA) |
| --- | --- | --- | --- | --- | --- | --- |
| **Core Methodology** | 3D Helmholtz FEM (`deal.II`) + Greedy RBM + Eyring $RT_{60}$ + VLM | Full multiphysics FEM / BEM / ray acoustics | Cloud DG-FEM (wave) + geometric acoustics hybrid | General-purpose open-source FEM / BEM | Analytical shoebox modes / image-source | Per-scene NeRF/INR or cross-modal generative DL |
| **Scientific Foundation** | Sound low-freq FEM + RBM; simplified local Miki & Eyring | Gold-standard (extended-reaction, thermoviscous, poroacoustics) | Peer-reviewed DG-FEM (Pind/Melander lineage) | Gold-standard PDE discretization | Exact for rigid rectangular boxes only | Data-driven; no explicit wave PDE for interventions |
| **Performance** | ~1–17 s ROM build; <50 ms UI updates | Slow per solve; manual ROM setup | GPU-accelerated cloud DG-FEM | Fast C++/Python; no built-in room RBM | Instant | Hours of GPU training per scene; fast inference |
| **Geometry & Ease of Use** | JSON/VLM schema + auto-mesher (prototype) | Manual CAD & meshing; steep learning curve | Polished web/SketchUp/Revit integration | Code-first; manual meshing | Trivial (3 numbers), shoebox only | Photo/scan input, but static/non-editable geometry |
| **Maturity & Ecosystem** | Early alpha (v0.1.0, 1 contributor) | Industry standard | Commercial SaaS | Large academic ecosystems | Mature freeware | Research codebases |

**Where QuietRoom is better:** Open-source, MIT-licensed, integrates affine Greedy RBM + adjoint sensitivity + sparse smartphone calibration in one lightweight stack, and handles sloped roofs + furniture cutouts far better than shoebox calculators.  
**Where QuietRoom is weaker:** Lacks extended-reaction poroacoustics, auralization/impulse-response synthesis, directional sources, polished end-to-end UX, and production reliability compared to COMSOL or Treble.

---

## 8. Repository Health and Engineering Quality

- **Structure & Packaging:** Clean modular layout with [`pyproject.toml`](../pyproject.toml), [`requirements.txt`](../requirements.txt), MIT [`LICENSE`](../LICENSE), JSON schemas, and per-subsystem `README.md` files.
- **Commit & Release History:** Only **7 commits**, all pushed within a ~3.5-hour window on `2026-12-19` (first commit `7791add` dumps 10,271 lines across 74 files). No version tags, no releases, no `CONTRIBUTING.md`.
- **CI/CD:** **None** (`.github/workflows` does not exist; tracked as `ISS-52`).
- **Documentation & Reproducibility Drift (`ISS-46`):**
  - `README.md` badge says `12/12 Passing`, while `README.md` Project Layout and `REPRODUCE.md` say `11/11`.
  - `REPRODUCE.md` contains **broken CLI commands** that do not match the actual `argparse` interfaces in `optimization/optimize_panels.py` (`--rom-dir`, `--zones-json`, `--base-sim` instead of `--mesh-dir`, `--rom-model`) and `research/benchmarks/smartphone_measure.py` (`--f-min`, `--f-max`, `--inverse`, `--out-json` instead of `--f-start`, `--f-end`, `--inv-filter`, `--out-dir`).
  - Fresh-clone `docker compose up --build` and `tests/test_app_api.py` fail because `data/` is gitignored and no bootstrap script generates the default demo room on startup (`ISS-44`).

---

## 9. Weaknesses, Risks, and Missing Pieces

| Severity | Issue ID | Problem & Evidence | Proposed Solution |
| --- | :---: | --- | --- |
| **Critical** | `ISS-44` | Fresh-clone & Docker crash: `app/server.py` hardcodes gitignored `data/.../living_room_gable/...` | Auto-bootstrap `examples/gable_living_room/room.json` into `data/` on startup/Docker build if missing |
| **Critical** | `ISS-45` | Mocked `/api/calibrate-sweep` toggle & unwired `/api/upload-photos` in `app/server.py` (plus `Content-Length` cap & `air_alpha`) | Wire real `calibrate_magnitude_only()` + async photo-to-ROM build endpoint; add request size limit & `air_alpha` |
| **Major** | `ISS-47` | VLM perception tier has zero reported quantitative benchmarks | Run & publish Gemini/OpenAI/Ollama metrics on 24-room synthetic pack + tape-measured rooms |
| **Major** | `ISS-46` | Pre-registered `ISS-25` peak-boom failure omitted in `REPRODUCE.md`; broken CLI flags & missing `/tmp` scoring script | Fix `REPRODUCE.md` flags, commit scoring script, align `12/12` test counts, disclose pre-registered failure |
| **Major** | `ISS-48` | Coarse P1 mesh dispersion (<6 elem/$\lambda$ >150 Hz); Miki extrapolated below $f/\sigma = 0.01$; ad-hoc `tx_factor = 1e-3` | Enforce $\ge 10$ elem/$\lambda$ or `fe_degree = 2`; add JCA/table porous model; replace `tx_factor` with $R_w$ model |
| **Major** | `ISS-49` | 2D heatmap slice in `app/server.py` uses `z = 0.60 m` and 13-snapshot pseudoinverse (truncating greedy/adjoint modes) | Export DoF coordinates from `deal.II` and interpolate full `V` directly at ear height (`1.15 m`) |
| **Moderate** | `ISS-50` | `shed` ignores `slope_axis`; Physical ID collisions at $\ge 10$ items; L-shape interior wall patches blocked; bbox perimeter in `rt60_midhigh.py` | Fix `build_room.py`, `validate_room.py`, and `rt60_midhigh.py` edge cases with unit tests |
| **Moderate** | `ISS-51` | Unweighted nodal `domain_rms_spl`; volumetric sparsity on `B_matrices`; SciPy `spsolve` adjoint bottleneck; freq-only offline RBM | Mass-matrix $L_2$ norm; boundary-only `B_j` sparsity; `deal.II` adjoint solves; joint $(\omega, \boldsymbol{\beta})$ RBM |
| **Moderate** | `ISS-52` | No CI/CD pipeline; stale `validation-log.md` open milestones | Add `.github/workflows/ci.yml` running C++ build + `unittest` on clean checkout; sync `validation-log.md` |

---

## 10. Improvement Roadmap

### Immediate Fixes (1–3 days — High Impact, Low Effort)
1. **`ISS-44`:** Bootstrap default demo room in `app/server.py` / `Dockerfile` so `docker compose up --build` and `test_app_api.py` pass on a fresh clone.
2. **`ISS-46`:** Fix all broken CLI commands in `REPRODUCE.md`, align `12/12` test counts, commit the `ISS-25` scoring script, and disclose the pre-registered peak-boom failure transparently.
3. **`ISS-52`:** Add GitHub Actions CI building `solver/` and running `python3 -m unittest discover -s tests -v` on every push.
4. **`ISS-50`:** Fix `shed` `slope_axis`, dynamic Physical IDs, L-shape interior wall-patch validation, and true polygon perimeter in `rt60_midhigh.py`.

### Short-Term Improvements (1–3 weeks — High Impact, Medium Effort)
5. **`ISS-45`:** Wire real `calibrate_magnitude_only()` and async photo-to-ROM build into `app/server.py`; add `air_alpha` and `Content-Length` guard.
6. **`ISS-49`:** Export DoF coordinates from `deal.II` and interpolate full ROM basis `V` directly at ear height (`1.15 m`).
7. **`ISS-47`:** Benchmark Gemini, OpenAI, and local Ollama on the 24-room synthetic pack and publish quantitative accuracy tables.
8. **`ISS-48` & `ISS-51`:** Upgrade to mass-matrix $L_2$ norm, enforce $\ge 10$ elem/$\lambda$ (or `fe_degree = 2`), and clamp/replace Miki below $f/\sigma = 0.01$.

### Medium-Term Development (1–3 months)
9. **`ISS-48`:** Implement JCA / extended-reaction porous options and proper $R_w$ window transmission loss.
10. **`ISS-51`:** Joint $(\omega, \boldsymbol{\beta})$ Greedy RBM and `deal.II`-native adjoint solves for 30k+ DoF scalability.
11. **`ISS-22/24/25/27`:** Complete multi-room real-world validation with locked-gain recording and a full-range bass source.

### Long-Term Research & Development (3–12 months)
12. Multi-source / movable-speaker ROM and directional loudspeaker models.
13. Time-domain / RIR auralization (inverse FFT of dense Helmholtz ROM + high-frequency ray-tracing crossover).

---

## 11. Scoring and Evaluation

| Dimension | Weight | Score (0–10) | Weighted |
|---|---:|---:|---:|
| Idea and conceptual innovation | 15% | 8.0 | 1.200 |
| Scientific foundation | 15% | 7.2 | 1.080 |
| Methodological correctness | 10% | 6.8 | 0.680 |
| Technical implementation | 15% | 6.8 | 1.020 |
| Experimental validation | 15% | 6.5 | 0.975 |
| Practical applicability | 10% | 5.8 | 0.580 |
| Architecture and maintainability | 10% | 7.3 | 0.730 |
| Documentation and reproducibility | 5% | 5.5 | 0.275 |
| Project maturity and sustainability | 5% | 4.8 | 0.240 |
| **Weighted Overall Score** | **100%** | — | **6.78 / 10.0** |

---

## 12. Final Verdict

1. **Is the underlying idea genuinely interesting?** **Yes.** Isolating VLM uncertainty to geometry/material extraction while running deterministic `deal.II` FEM + Greedy RBM + adjoint sensitivity + sparse phone calibration is a smart, principled architecture.
2. **Is the scientific foundation credible?** **Mostly yes, with caveats.** The core Helmholtz FEM, RBM, adjoint math, and Farina signal processing are sound, but low-frequency Miki extrapolation, coarse P1 mesh dispersion above 120 Hz, and ad-hoc window transmission factors need tightening.
3. **Is the implementation technically sound?** **Core physics/ROM: Yes. Web Studio / packaging: Not yet.** The C++ solver and Python ROM are clean and verified; the Web Studio has mocked calibration, unwired photo uploads, and crashes on a fresh clone.
4. **Does the project demonstrate that it works?** **Partially.** It convincingly demonstrates the FEM, RBM, and MeshRIR/RAF calibration components, but has **not** yet demonstrated the VLM photo-to-geometry tier quantitatively or passed its pre-registered real-room peak-boom intervention test.
5. **Does it solve a meaningful practical problem?** **Potentially, yes** — particularly for enthusiasts and small-room acousticians — once the end-to-end UX and >80 Hz calibration loop are actually connected.
6. **Is it worth continuing development?** **Yes.** The hardest mathematical and numerical plumbing (`deal.II` + affine Greedy RBM + adjoint + Gmsh OpenCASCADE) is already built and working.
7. **Greatest strength:** The mathematically rigorous, fast, and verified **C++ `deal.II` + Greedy RBM + adjoint sensitivity** physics engine with `< 1e-8` C++/Python parity.
8. **Greatest weakness:** The **disconnect between advertised end-to-end usability and actual repository state** (fresh-clone Docker crash, mocked Web Studio calibration, broken `REPRODUCE.md` flags, and unbenchmarked VLM perception).
9. **Next three priorities:**
   1. **`ISS-44` / `ISS-46` / `ISS-52`:** Make fresh-clone Docker & `test_app_api.py` work out of the box, fix `REPRODUCE.md` CLI flags, and add GitHub Actions CI.
   2. **`ISS-45` / `ISS-49`:** Replace mocked Web Studio calibration and unwired photo uploads with real end-to-end execution and full-basis ear-height heatmaps.
   3. **`ISS-47` / `ISS-25`:** Run and publish quantitative VLM perception benchmarks and re-run pre-registered real-room interventions with locked gain and a full-range bass source.

### Overall Classification
**6.78 / 10.0 — Promising, but significant improvements needed** (6.0–6.9 tier).
