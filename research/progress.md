# QuietRoom Research & Engineering Progress

**Last Updated:** 2026-12-19  
**Overall Completion:** **86%** (57 / 66 tracked milestones & audit issues completed)

---

## Progress by Subsystem

| Subsystem | Progress | Completed | Remaining |
| --- | :---: | --- | --- |
| **Research, Schemas & Benchmarks** | **100%** (6/6) | Lit review, ADRs 001–002, 3 JSON schemas, perception dataset survey, MeshRIR + RAF (`EmptyRoom` & `FurnishedRoom`) benchmarks | — |
| **Tier 1: `perception/` (VLM)** | **100%** (4/4) | `room.json` validator (`ISS-03`), VLM photo-to-`room.json` pipeline (`ISS-02`), 24-room synthetic sloped-roof pack (`ISS-11`), material-uncertainty SPL bounds (`ISS-12`) | — |
| **Tier 2: `meshing/` (Gmsh)** | **100%** (4/4) | Hex/tet shoebox, 11-zone room, unified 3D mesher (pitched roof, carpets, furniture, windows/doors, panel zones) | — |
| **Tier 3: `solver/` (`deal.II`)** | **100%** (5/5) | Mesh-agnostic hex/tet Helmholtz, Miki EFM, `.vtu` + ROM & probe export, CSL-GMRES+ILU iterative solver (`ISS-09`), analytical & MeshRIR/RAF tests | — |
| **Tier 3b: `rom/` (Greedy RBM)** | **100%** (4/4) | POD-Galerkin, Greedy RBM, live residual-triggered enrichment (`0.013 dB`), adjoint seat enrichment (`ISS-06`) | — |
| **Tier 4: `optimization/`** | **100%** (4/4) | Exhaustive ROM panel A/B search + `deal.II` verification, automated SPL heatmaps, multi-criteria seat+cost scoring (`ISS-07`), household object recommender (`M35`) | — |
| **UX & Product (`research/ux-blueprint.md`)** | **100%** (13/13) | Pain-point routing & $RT_{60}$ (`ISS-13`), seat headline dB (`ISS-14`), auto zones (`ISS-15`), zero-budget seat (`ISS-18`), interactive studio (`ISS-16/17/19`), GitHub Pages demo (`ISS-36`), Docker (`ISS-37`), phone handoff & VLM privacy (`ISS-38`), sensitivity Qs & Engineer View (`ISS-39`), consumer microcopy & errors (`ISS-40`), wood-slat resonant model (`ISS-41`) | — |
| **Real-World Validation (smartphone)** | **50%** (4/8) | Smartphone sweep/Farina toolkit (`ISS-20`), instrument check (`ISS-21`: ±0.007 s $RT_{60}$, ±0.88 dB 40–60 Hz, speaker cutoff ~115 Hz), real-room bass mode peaks (`ISS-23`: 83.5 vs 83.0 Hz [0.6%], 99.6 vs 97.0 Hz [2.7%], 130 vs 130 Hz [0.0%]), measured $RT_{60}$ (`ISS-26`: 0.507 s vs 0.614 s [17.4%] + window closed→tilted→open monotonic drop) | Multi-room photo geometry (`ISS-22`, Room 1/3 passed at 0.0% & 1.8%), 9–15-spot heatmap grid (`ISS-24`), full interventions (`ISS-25`, window passed), multi-room generalization (`ISS-27`) |
| **Engineering Infrastructure** | **100%** (8/8) | Automated test suite (`ISS-34`: 11/11 in 15 s), git + `.gitignore` (`ISS-28`), `pyproject.toml` + `quietroom_common/` (`ISS-29`), unified `material_catalog.json` + Miki parity test (`ISS-30`), auto `jsonschema` (`ISS-31`), relative `simulation.json` paths (`ISS-32`), `README.md` & `requirements.txt` (`ISS-33`), benchmark CLI + hygiene (`ISS-35`) | — |

---

## Completed Milestones (57)

- [x] **M01** — State-of-the-art literature review (2020–2026) formatted and archived (`research/literature-review.md`).
- [x] **M02** — ROM strategy Architecture Decision Record (`research/decisions/001-rom-strategy.md`).
- [x] **M03** — Canonical cross-tier JSON schemas (`room.schema.json`, `materials.schema.json`, `simulation.schema.json`) + `schemas/README.md`.
- [x] **M04** — Living validation & benchmark log (`research/benchmarks/validation-log.md`, Tests 01–08).
- [x] **M05** — Analytical shoebox mesh generator (`meshing/generate_shoebox.py`, hex & tet).
- [x] **M06** — Conformally zoned 11-surface room mesher (`meshing/generate_zoned_room.py`, DIN 18041 ceiling border/center + upper/lower walls).
- [x] **M07** — General 3D room mesher (`meshing/build_room.py`: floor polygons, flat/shed/gable roofs, 2D carpets, 3D subtracted furniture).
- [x] **M08** — Mesh-agnostic `deal.II` 9.5.1 C++ Helmholtz solver (`solver/src/main.cc`) supporting hex (`FE_Q`) & tet (`FE_SimplexP`).
- [x] **M09** — Frequency-dependent Miki `porous_efm` absorber boundary conditions + complex air absorption in `deal.II`.
- [x] **M10** — Affine FEM operator (`K`, `M`, `B_<id>`, `source_shape_rhs`) & complex snapshot export for ROM.
- [x] **M11** — Analytical rigid-mode, spatial nodal-line, and tetrahedral-vs-hex solver verification (Tests 01, 02, 05).
- [x] **M12** — POD-Galerkin ROM (`rom/pod_galerkin.py`) with ~5,000× speedup and < 0.06 dB sub-80 Hz error (Test 03).
- [x] **M13** — Greedy RBM (`rom/greedy_rbm.py`) with residual-based *a posteriori* error control (`0.21%` max $L_2$, `0.0003 dB` max SPL on held-out freqs; Test 04).
- [x] **M14** — Closed-loop ROM panel optimizer (`optimization/optimize_panels.py`) with automatic `deal.II` re-simulation verification (Test 06) + MeshRIR real-world baseline (Test 07) + 3D gable/carpet/sofa end-to-end test (Test 08).
- [x] **M15** — Hybrid sparse-mic complex impedance calibration on MeshRIR (`research/benchmarks/calibrate_meshrir.py`, Test 09: 1.01 s ROM calibration from 8 mics → +0.080 complex corr on 117 held-out mics in `deal.II`).
- [x] **M16** — Unified 3D room mesher with `wall_patches` (windows, doors, treatable panel zones) + auto `zones.json` in `meshing/build_room.py`, verified end-to-end through `deal.II` + Greedy RBM + `optimize_panels.py` (Test 10: 0.089 dB mean verified SPL error).
- [x] **M17** — Automated headless VTK + Matplotlib before/after/delta SPL heatmap renderer (`optimization/render_heatmaps.py`) verified on `living_room_gable` horizontal (sofa cutout) and vertical (gable roof) slices.
- [x] **M18** — Schema & 3D geometric sanity validator (`perception/validate_room.py`, `ISS-03`) catching self-intersecting polygons, overlapping patches/furniture, roof-piercing elements, and probes/sources inside furniture.
- [x] **M19** — Live residual-triggered ROM enrichment inside `optimization/optimize_panels.py` (`ISS-05`, Test 11: cut treated-room max ROM-vs-`deal.II` SPL error 55× from 1.62 dB → 0.029 dB).
- [x] **M20** — Adjoint / goal-oriented RBM enrichment & analytical seat sensitivity ranking (`rom/adjoint_enrich.py`, `ISS-06`, Test 12).
- [x] **M21** — Multi-criteria panel optimizer combining listening-seat peak/flatness, domain peak, and cost (`optimization/optimize_panels.py`, `ISS-07`, Test 13: 0.002 dB mean verified SPL error).
- [x] **M22** — Material-uncertainty SPL bounds via Monte Carlo Greedy RBM (`rom/uncertainty_bounds.py`, `ISS-12`, Test 14: 7,320 solves in 2.52 s).
- [x] **M23** — Real Acoustic Fields (`RAF`, CVPR 2024) `EmptyRoom` & `FurnishedRoom` benchmark (`research/benchmarks/validate_raf.py`, `ISS-10`, Test 15: 12–17 s Greedy RBM on 171 m³ room; +0.158 held-out corr gain after 12-mic ROM calibration).
- [x] **M24** — Mid/high-frequency (125 Hz – 4 kHz) octave-band Sabine/Eyring $RT_{60}$, parallel-wall flutter-echo check & pain-point router (`optimization/rt60_midhigh.py`, `ISS-13`, Test 16).
- [x] **M25** — Auto-generated wall treatment zones & corner bass traps from bare `room.json` (`meshing/auto_zones.py`, `ISS-15`, Test 17).
- [x] **M26** — Seat-based headline dB metrics combining bass ROM + speech $RT_{60}$ (`optimization/seat_metrics.py`, `ISS-14`, Test 18).
- [x] **M27** — Zero-budget best listening seat search with 0 extra FEM solves (`optimization/zero_budget.py`, `ISS-18`, Test 19: -5.3 dB boom / -2.2 dB evenness in 322 ms).
- [x] **M28** — VLM photo-to-`room.json` pipeline (`perception/extract_room.py`, `ISS-02`: Gemini/OpenAI/Ollama/dry-run REST client, ref-length rescaling, ADR 002 wall-type prior, curtain/shade classes, and automatic `validate_room.py` self-repair loop).
- [x] **M29** — 24-room synthetic sloped-roof & furnished VLM perception benchmark pack (`perception/generate_synth_benchmark.py`, `ISS-11`: 8 flat / 8 shed / 8 gable rooms, 48 rendered views, 100% schema-validated + prediction evaluator).
- [x] **M30** — Interactive live zone-toggle ROM web app + one-click full `deal.II` "Verify" badge (`app/server.py` + `app/index.html`, `ISS-16`: 46 ms ROM updates, 1.23 s `deal.II` verification at 0.034 dB mean error).
- [x] **M31** — >80 Hz uncalibrated confidence warning, `ISS-12` shaded uncertainty band, and guided 6-spot sweep calibration flow in `app/` (`ISS-17`).
- [x] **M32** — Guided floorplan + side-elevation roof sanity check UI with ADR 002 wall-type toggle and live `validate_room.py` validation (`ISS-19`).
- [x] **M33** — Smartphone acoustic measurement toolkit (`research/benchmarks/smartphone_measure.py`, `ISS-20`, Test 20: Farina sweep + deconvolution + magnitude-only ROM calibration cutting MeshRIR held-out RMSE from 5.62 → 4.90 dB without phase).
- [x] **M34** — `deal.II` Complex Shifted-Laplacian GMRES+ILU iterative solver with automatic UMFPACK fallback (`solver/src/main.cc`, `ISS-09`, Test 21: 4.4× speedup at 4.3k DoFs, verified to 31.6k coupled DoFs up to 250 Hz).
- [x] **M35** — Household furniture & acoustic object recommender across frequency bands (`optimization/recommend_objects.py`: seat moves, wall art/bookshelves, rugs, curtains, corner bass traps).
- [x] **M36** — Automated regression test suite (`tests/`, `ISS-34`: 11 unit/integration tests covering schemas, material catalog parity, geometry guards, Gmsh meshing, `deal.II` analytical/GMRES/tet/Miki-EFM parity, Greedy RBM, $RT_{60}$, Farina round-trip, and live `app/server.py` API; runs in 15 s using self-contained `tests/fixtures/`).
- [x] **M37** — Git repository initialized with `.gitignore` excluding 46 GB `data/`, `solver/build/`, and Python/cache artifacts (`ISS-28`).
- [x] **M38** — Single source of truth for acoustic materials in `schemas/material_catalog.json` consumed by `perception/`, `meshing/`, `rom/`, and `optimization/`, plus C++ vs. Python Miki EFM residual parity test (`< 1e-8`, `ISS-30`).
- [x] **M39** — Automatic `jsonschema` validation against `schemas/room.schema.json` enforced inside `perception/validate_room.py` and verified by regression tests (`ISS-31`).
- [x] **M40** — Updated `requirements.txt` (aligned with `solver/CMakeLists.txt`: `deal.II >= 9.4`, `CMake >= 3.16`, `nlohmann-json3-dev`, full Python deps) and renamed `README` → `README.md` with install, VLM, $RT_{60}$, Web Studio, and test quickstarts (`ISS-33`).
- [x] **M41** — Added `pyproject.toml` and shared `quietroom_common/` package (`geometry.py`, `materials.py`, `paths.py`), eliminating all `sys.path` hacks across all tiers (`ISS-29`).
- [x] **M42** — Portable relative paths in generated `simulation.json` (`mesh_path`, `materials_path`, `output_dir`) resolved relative to the JSON parent dir in `solver/src/main.cc` and Python loaders, verified from `/tmp` (`ISS-32`).
- [x] **M43** — Repository hygiene: added CLI path flags (`--data-dir`, `--mesh-dir`, `--out-dir`, `--solver-bin`) to `validate_meshrir.py`, `calibrate_meshrir.py`, and `validate_raf.py`, removed dropped 53 MB `hifi_harp/FOA_valid.zip`, and normalized folder permissions to `755` (`ISS-35`).
- [x] **M44** — Slotted/wood-slat Helmholtz resonant absorber model (`slotted_resonant` / `wood_slat_panel`) implemented identically in C++ (`solver/src/main.cc`) and Python (`rom/pod_galerkin.py`), added to `schemas/material_catalog.json` & `materials.schema.json`, and verified to `< 1e-8` C++/Python parity (`ISS-41`).
- [x] **M45** — One-command local Docker packaging (`Dockerfile`, `docker-compose.yml`, `.dockerignore`) bundling `deal.II`, `gmsh`, Python deps, and `app/server.py` with host Ollama support (`ISS-37`).
- [x] **M46** — Phone-to-laptop Wi-Fi photo handoff (`GET /mobile-upload`, `POST /api/upload-photos`, `GET /api/uploaded-photos`) and Cloud vs. Local Ollama VLM privacy onboarding in `app/` (`ISS-38`).
- [x] **M47** — Live adjoint sensitivity-guided top-2 material questions and Progressive Disclosure (**Engineer View** toggle hiding raw SPL curves, rank/DoFs, and uncertainty bands by default) in `app/` (`ISS-39`).
- [x] **M48** — Consumer-friendly microcopy, honest 1–3 dB expectation framing, and explicit error-recovery banners across `app/index.html` (`ISS-40`).
- [x] **M49** — Static GitHub Pages landing page + precomputed interactive demo (`docs/index.html` + `docs/demo_data.json`, 222 KB) generated from real `living_room_gable` ROM/RT60 physics with 1-command Docker transition (`ISS-36`).
- [x] **M50** — Real-world smartphone instrument characterization (`ISS-21`): 3× repeats at sofa seat (`M1`) verified ±0.007 s $RT_{60}$ repeatability, ±0.88 dB median std in 40–60 Hz, and identified the bookshelf speaker's ~115 Hz low-frequency roll-off.
- [x] **M51** — Real-world L-shaped concrete living-room bass mode validation (`ISS-23`): pre-registered `deal.II` corner peaks (`83.0`, `97.0`, `130.0`, `148.0 Hz`) matched measured phone corner sweeps at `83.5 Hz` (`0.6%`), `99.6 Hz` (`2.7%`), `130.0 Hz` (`0.0%`), and `149.0 Hz` (`0.7%`).
- [x] **M52** — Real-world measured $RT_{60}$ & window-state validation (`ISS-26`): measured untreated speech $RT_{60} = 0.507\text{ s}$ across 5 room spots vs. `0.614 s` predicted (`17.4%` error, passing `±20%`), plus exact monotonic window drop (`Closed 0.51 s → Tilted 0.49 s → Open 0.46 s`).
- [x] **M53** — Fresh-clone & Docker auto-bootstrap (`ISS-44`): added `bootstrap_case()` + `--data-root` in `app/server.py`, bundled `examples/` in `Dockerfile`, and updated `tests/test_app_api.py` to cold-bootstrap against an empty temporary directory.
- [x] **M54** — Real Web Studio calibration & async photo-to-ROM pipeline (`ISS-45`): replaced mocked `/api/calibrate-sweep` toggle with real `calibrate_magnitude_only()` on positioned phone sweeps, added `POST /api/build-room` + `GET /api/build-status` with hot-reload + UI wiring in `app/index.html`, added `air_alpha` parity and 50 MB `Content-Length` guard.
- [x] **M55** — Reproducible CLI docs & `ISS-25` transparency (`ISS-46`): fixed broken CLI flags in `REPRODUCE.md`, aligned `12/12` test counts across `README.md`/`REPRODUCE.md`, committed `research/benchmarks/score_iss25.py`, and disclosed the pre-registered peak-boom failure alongside exploratory metrics.
- [x] **M56** — Full-basis ear-height 2D heatmap projection (`ISS-49`): exported `rom_operators/dof_coords.csv` from `solver/src/main.cc` and updated `app/server.py` to interpolate the full ROM basis `V` directly at seated ear height (`1.15 m`) without 13-snapshot truncation.
- [x] **M57** — GitHub Actions CI & validation-log hygiene (`ISS-52`): added `.github/workflows/ci.yml` (Ubuntu 24.04 + `deal.II` build + full `unittest` regression) and synced stale checkboxes in `research/benchmarks/validation-log.md`.

---

## Open Issues & Technical Debt (9)

| ID | Tier | Issue / Gap | Impact | Status |
| --- | --- | --- | --- | --- |
| **ISS-22** | `perception/` | **Test 18 — Photo-to-geometry accuracy (Room 1/3 passed at 0.0% & 1.8%):** capture 2 more rooms vs. tape measure; target < 3% dimension error and correct roof type; one capture by a newcomer. | High — geometry error shifts every modal frequency | In Progress |
| **ISS-24** | `optimization/` + `rom/` | **Test 20 — Ear-height heatmap & best-seat ranking:** 9–15-position grid at 1.1–1.2 m; dB-map correlation > 0.7 below 80 Hz; predicted best seat in measured top 3; magnitude-only calibration on 6–8 points evaluated on the rest. | High — validates the diagnostic view and calibration step | Open |
| **ISS-25** | `optimization/` | **Test 21 — Pre-registered intervention predictions (window closed→tilted→open passed; seat-move peak boom FAILED pre-registered sign check, smoothness passed):** see `research/benchmarks/iss25_my_living_room_preregistration.md`. Re-run with locked gain + full-range bass source; still to test: speaker move & duvet/mattress absorber proxy. | High — validates the product's core claim | In Progress |
| **ISS-27** | `research/benchmarks/` | **Test 23 — Multi-room generalization:** repeat Tests 18–22 in ≥ 3 room types (bedroom, living room, sloped ceiling). | Medium — guards against single-room overfitting | Open |
| **ISS-43** | `examples/` + `docs/` | **Real-room worked example (`my_living_room`):** end-to-end walkthrough of one real L-shaped living room, from photos through `room.json`, mesh, FEM, phone sweep validation (ISS-21/23/25/26), best seat and panel recommendation, showing every predicted vs. measured number, failures included (ISS-25 seat-move peak Δ had the wrong sign). Prompt: `research/prompts/iss-43-real-room-walkthrough-prompt.md`. | High — shows a potential user the whole workflow and how far to trust it | Open |
| **ISS-47** | `perception/` | **[Audit — Major] Quantitative VLM perception benchmarks:** run Gemini, OpenAI, and local Ollama on the 24-room synthetic sloped-roof pack (`perception/generate_synth_benchmark.py`) and publish dimension error %, roof accuracy, material F1, and JSON repair rates. | Major — perception tier currently unbenchmarked | Open |
| **ISS-48** | `solver/` + `schemas/` | **[Audit — Major] Mesh dispersion control & low-frequency porous/aperture physics:** enforce ≥ 10 elements/λ (or `fe_degree = 2` with CSL-GMRES), replace/clamp Miki (1990) below its $f/\sigma = 0.01$ calibration floor (e.g., JCA or measured impedance tables), and replace ad-hoc closed-window `tx_factor = 1e-3` with a proper transmission-loss ($R_w$) model. | Major — reduces >120 Hz dispersion & <100 Hz absorber error | Open |
| **ISS-50** | `meshing/` + `perception/` + `optimization/` | **[Audit — Moderate] Fix geometry & $RT_{60}$ edge-case bugs:** honor `slope_axis` for `shed` roofs in `build_room.py`, use dynamic non-colliding Physical IDs, allow wall patches on L-shaped interior re-entrant walls in `validate_room.py`, and compute true polygon perimeter/volume in `rt60_midhigh.py`. | Moderate — fixes non-rectangular & shed-roof bugs | Open |
| **ISS-51** | `solver/` + `rom/` | **[Audit — Moderate] Volume-weighted $L_2$ RMS, `B_j` sparsity & `deal.II` adjoint solves:** replace unweighted nodal `domain_rms_spl` with mass-matrix $L_2(\Omega)$ norm, build boundary-only sparsity for `B_matrices`, add joint $(\omega, \boldsymbol{\beta})$ offline greedy sampling, and move adjoint solves out of SciPy `spsolve` for 30k+ DoF scaling. | Moderate — improves mesh-independence & large-room scaling | Open |

*(Full audit details archived in [`research/audit-report.md`](audit-report.md).)*

---

## How Percentage Is Calculated

$$\text{Progress} = \frac{\text{Completed Milestones}}{\text{Completed Milestones} + \text{Open Issues}} = \frac{57}{57 + 9} = 86.4\% \approx 86\%$$

Update this file whenever an issue is closed (move it to Completed Milestones and recalculate the table).
