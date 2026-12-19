# AGENTS.md

Shared instructions and interface contracts for working on **QuietRoom**.

## Core Principle

Keep **probabilistic AI** strictly in `perception/` and **deterministic geometry/physics** in `meshing/`, `solver/`, and `rom/`. Never mix LLM logic into meshing, FEM solving, or reduced-order modeling.

## Project Structure & Ownership

| Folder | Tier | Responsibility |
| --- | --- | --- |
| `perception/` | 1. Perception Layer | Vision LLM pipeline: room photos + 1 reference dimension → validated `room.json` & parametric geometry script |
| `meshing/` | 2. Geometry & Meshing | Python + Gmsh API: `room.json`/script → watertight 2D/3D `room.msh` + Physical ID impedance/EFM map |
| `solver/` | 3. Physics Core | deal.II C++ solver: `room.msh` + `materials.json` → lossy Helmholtz FEM solution (≤ 300–900 Hz) + snapshots |
| `rom/` | 3b. Reduced Order Model | Fast parametric ROM / operator surrogate trained & validated on `deal.II` snapshots |
| `optimization/` | 4. Design & Optimization | Panel/furniture layout optimization (DIN 18041 priors), ParaView heatmaps, and final `deal.II` re-simulation |
| `schemas/` | Contracts | Canonical JSON schemas and shared definitions (source of truth for cross-tier formats) |
| `research/` | Research | Literature review, distilled architecture decisions (`decisions/`), and validation benchmarks (`benchmarks/`) |
| `data/` | Artifacts | Input photos, intermediate `.msh` files, and `.vtu` outputs (keep out of git) |

## Data Handoff Folders (`data/`)

| Folder | Producer → Consumer | Contents |
| --- | --- | --- |
| `data/01_inputs/` | User → `perception/` | Room photos, reference dimension, optional sparse calibration sweep |
| `data/02_perception/` | `perception/` → `meshing/` | Validated `room.json`, material priors, optional parametric Gmsh script |
| `data/03_meshes/` | `meshing/` → `solver/` | Watertight `room.msh` + Physical ID impedance/EFM `materials.json` |
| `data/04_fem_results/` | `solver/` → `rom/` & `optimization/` | `deal.II` `.vtu` pressure fields, SPL metrics, FEM snapshots/operators |
| `data/05_rom/` | `rom/` → `optimization/` | Trained ROM/surrogate artifacts and FEM-vs-ROM validation error report |
| `data/06_optimization/` | `optimization/` → User | Candidate A/B metrics, `deal.II`-verified final `.vtu`, ParaView heatmaps |

## Cross-Tier Contracts

1. **Units:** All coordinates and dimensions in **meters (m)**, frequencies in **Hz**, sound pressure levels in **dB SPL**.
2. **`perception/` → `meshing/`:** Must conform to `schemas/room.schema.json` once defined. Prefer executable parametric Gmsh/CAD scripts paired with validated metadata over raw ad-hoc JSON geometry.
3. **`meshing/` → `solver/`:** Every boundary surface must have a deterministic Gmsh Physical ID mapped to a frequency-dependent complex impedance or EFM porous-absorber entry in `materials.json`.
4. **`solver/` → `rom/` & `optimization/`:** Solve the low-frequency modal regime (≤ 300–900 Hz) in `deal.II` with air absorption and impedance/EFM BCs; output `.vtu` pressure fields, machine-readable SPL metrics, and snapshot/operator data for ROM construction.
5. **`rom/` validation:** Any reduced-order model must be validated against full-order `deal.II` FEM solutions before being used in `optimization/`.
6. **Closed-loop verification:** Final winning panel/furniture layouts from `optimization/` must be re-simulated in `deal.II` to physically verify modal-peak reduction.

## Working Guidelines

- Update `schemas/` first when changing any cross-tier data format, then update producers and consumers.
- Keep each tier runnable and testable independently using fixture data in `data/`.
- Update this file when build, test, or lint commands are added for a tier.

## Build & Run Commands

- **Extract & validate `room.json` from photos (`perception/`):**
  `python3 perception/extract_room.py --room-name my_room --images photo1.jpg photo2.jpg --ref-dim "room_length_m=5.4" --ref-length-m 5.4 --wall-type brick_concrete --provider gemini --out-dir data/02_perception/my_room` (use `--provider dry-run` offline)
  `python3 perception/validate_room.py data/02_perception/living_room_gable/room.json`
  `python3 perception/generate_synth_benchmark.py --n-rooms 24`
- **Auto-zone & mesh (`meshing/`):**
  `python3 meshing/auto_zones.py --room-json data/02_perception/demo_brick_gable/room.json --out-json data/02_perception/demo_brick_gable/room_zoned.json`
- **Generate benchmark meshes:**
  `python3 meshing/generate_shoebox.py` (hex or `--element tet`)
  `python3 meshing/generate_zoned_room.py` (11-zone tet room for panel optimization)
  `python3 meshing/build_room.py --room-json data/02_perception/living_room_gable/room.json --out-dir data/03_meshes/living_room_gable` (general 3D room: pitched roof, carpets, furniture)
- **Build deal.II solver:**
  `cmake -S solver -B solver/build -DCMAKE_BUILD_TYPE=Release && cmake --build solver/build -j$(nproc)`
- **Run deal.II solver:**
  `./solver/build/quietroom_solver data/03_meshes/shoebox_5x4x2p8/simulation.json`
- **Build & validate Greedy RBM:**
  `python3 rom/greedy_rbm.py --base-sim data/03_meshes/shoebox_zoned/simulation.json --solver-bin solver/build/quietroom_solver --out-dir data/05_rom/shoebox_zoned_greedy --f-min 25 --f-max 155 --tol 1e-2`
  `python3 rom/pod_galerkin.py validate --model data/05_rom/shoebox_5x4x2p8_greedy/rom_model.npz --ref-sim data/03_meshes/shoebox_5x4x2p8/sim_heldout_freqs.json --report data/05_rom/shoebox_5x4x2p8_greedy/val_heldout_freqs.json`
- **Run closed-loop panel optimizer (+ deal.II verification):**
  `python3 optimization/optimize_panels.py --mesh-dir data/03_meshes/shoebox_zoned --rom-model data/05_rom/shoebox_zoned_greedy/rom_model.npz --solver-bin solver/build/quietroom_solver --out-dir data/06_optimization/shoebox_zoned_2panels --n-panels 2`
- **Render before/after SPL heatmaps from `.vtu`:**
  `python3 optimization/render_heatmaps.py --before-vtu data/04_fem_results/living_room_gable/field_006_90Hz.vtu --after-vtu data/06_optimization/living_room_gable_2panels/dealii_verification/field_006_90Hz.vtu --sim-json data/03_meshes/living_room_gable/simulation.json --out-dir data/06_optimization/living_room_gable_2panels/heatmaps --z-slice 0.6 --freq-label "90 Hz"`
- **Run mid/high-frequency $RT_{60}$ & flutter-echo engine (speaking / dinner party / karaoke):**
  `python3 optimization/rt60_midhigh.py --room-json data/02_perception/living_room_gable/room.json --treated panel_side_y0 panel_side_y1`
- **Recommend everyday household objects & placement across bands:**
  `python3 optimization/recommend_objects.py --room-json data/02_perception/living_room_gable/room.json --mesh-dir data/03_meshes/living_room_gable --rom-model data/05_rom/living_room_gable_greedy/rom_model_adjoint.npz --probe-id sofa_head_pos --zero-budget-json data/06_optimization/living_room_gable_mc/zero_budget_seat.json --out-json data/06_optimization/living_room_gable_mc/recommendations.json`
- **Run automated test suite (`tests/`):**
  `python3 -m unittest discover -s tests -v`
- **Launch interactive QuietRoom Web Studio (`app/`):**
  `python3 app/server.py --port 8765` (open `http://127.0.0.1:8765`)
- **Smartphone sweep generator & Farina deconvolution (`ISS-20`):**
  `python3 research/benchmarks/smartphone_measure.py generate-sweep --out-dir data/01_inputs/smartphone_sweep`
  `python3 research/benchmarks/smartphone_measure.py deconvolve --recording phone_rec.wav --inv-filter data/01_inputs/smartphone_sweep/quietroom_inv_filter.npy --out-dir data/01_inputs/my_room_meas`
- **Validation history:** See `research/benchmarks/validation-log.md` for all verified tests, accuracy metrics, and known limitations.
- **Progress & open issues:** See `research/progress.md` for completion percentages and the prioritized issue tracker.
