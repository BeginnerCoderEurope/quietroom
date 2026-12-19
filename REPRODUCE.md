# Reproducing QuietRoom Validation & Benchmarks

This guide documents **every dataset, experimental protocol, expected result, and exact CLI command** behind the numbers reported in [README.md](README.md) and [research/benchmarks/validation-log.md](research/benchmarks/validation-log.md).

---

## Summary Verification Matrix

| Benchmark / Claim | Dataset / Source | External Download? | Script / Command | Expected Result |
| :--- | :--- | :---: | :--- | :--- |
| **Analytical Modes, Solver & Impedance Parity** | Built-in fixtures (`tests/fixtures/`) | No | `python3 -m unittest discover -s tests -v` | **12/12 pass (~35 s)**; $f_{1,0,0}=34.30\text{ Hz}$ exact; GMRES vs. UMFPACK `< 1e-4 dB`; C++/Py Miki & wood-slat `< 1e-8`; cold Docker bootstrap & real calibration |
| **ROM vs. `deal.II` Speedup & Error** | `examples/gable_living_room/room.json` | No | `rom.greedy_rbm` + `optimization.optimize_panels` | **`< 0.03 dB`** verified SPL error (with live enrichment) at **~5,000× speedup** |
| **Monte Carlo Uncertainty Bounds** | `examples/gable_living_room/room.json` | No | `python3 -m rom.uncertainty_bounds` | **7,320** ROM solves in **~2.5 s** (90% SPL band) |
| **24-Room Sloped-Roof Perception Pack** | Synthetically rendered (`flat`/`shed`/`gable`) | No | `python3 -m perception.generate_synth_benchmark` | 24 schema-validated rooms, 48 rendered views |
| **MeshRIR Real 3D Sound Field** | MeshRIR `S1-M3969` (125 real 3D mics) | Yes | `research.benchmarks.validate_meshrir` & `calibrate_meshrir` | 8-mic ROM calibration → **`+0.080`** held-out complex corr (117 mics); phase-less calibration **`5.62 → 4.90 dB`** RMSE |
| **RAF `EmptyRoom` & `FurnishedRoom`** | CVPR 2024 Real Acoustic Fields (`171 m³`) | Yes | `research.benchmarks.validate_raf` | **12–17 s** Greedy RBM; 12-mic calibration → **`+0.158`** held-out spatial corr gain |
| **Real Smartphone Room Validation** | User phone Farina ESS sweeps | Own room | `research.benchmarks.smartphone_measure` | Repeatability `±0.007 s` $RT_{60}$; modal peaks `0.0–2.7%`; $RT_{60}$ within `±20%` |

---

## 0. Prerequisites & Build

Run from the repository root (`quietroom/`):

```bash
# Ubuntu / Debian system dependencies
sudo apt update
sudo apt install -y libdeal.ii-dev nlohmann-json3-dev gmsh cmake g++

# Python dependencies + editable install of quietroom_common
pip install -r requirements.txt
pip install -e .

# Build C++17 deal.II Helmholtz FEM solver
cmake -S solver -B solver/build -DCMAKE_BUILD_TYPE=Release
cmake --build solver/build -j$(nproc)
```

*(Alternatively, run inside the bundled Docker image via `docker compose run --rm quietroom <command>`.)*

---

## 1. Zero-Download Reproducible Benchmarks (Runs Immediately)

### 1A. Automated Regression & Physics Parity Suite (`12/12` tests, ~35 s)
Verifies JSON schemas, unified `schemas/material_catalog.json` parity, 3D geometry guards, Gmsh meshing, `deal.II` analytical shoebox eigenfrequencies ($f_{1,0,0} = 34.30\text{ Hz}$), Complex Shifted-Laplacian GMRES vs. UMFPACK (`< 1e-4 dB`), hex (`FE_Q`) vs. tet (`FE_SimplexP`), C++ vs. Python Miki `porous_efm` and `slotted_resonant` residual parity (`< 1e-8`), Greedy RBM, Eyring $RT_{60}$, Farina sweep deconvolution round-trip, and live Web Studio API:

```bash
python3 -m unittest discover -s tests -v
```

### 1B. Closed-Loop Pitched-Roof Living Room (Mesh → `deal.II` → Greedy RBM → Optimizer → Verification)
Reproduces the flagship `5.5 × 4.2 m` gable-roof living room (`examples/gable_living_room/room.json`), including €0 seat search, 2-panel optimization with live residual-triggered enrichment (`< 0.03 dB` verified error), Eyring $RT_{60}$, and Monte Carlo material-uncertainty bounds:

```bash
# 1. Validate room geometry & build watertight 3D Gmsh mesh
python3 -m perception.validate_room examples/gable_living_room/room.json
python3 -m meshing.build_room \
  --room-json examples/gable_living_room/room.json \
  --out-dir data/03_meshes/repro_gable

# 2. Build Greedy RBM (auto-invokes deal.II at worst-case residuals)
python3 -m rom.greedy_rbm \
  --base-sim data/03_meshes/repro_gable/simulation.json \
  --solver-bin solver/build/quietroom_solver \
  --out-dir data/05_rom/repro_gable \
  --f-min 25 --f-max 155 --tol 1e-2

# 3. Exhaustive ROM panel search + mandatory full-order deal.II verification
python3 -m optimization.optimize_panels \
  --mesh-dir data/03_meshes/repro_gable \
  --rom-model data/05_rom/repro_gable/rom_model.npz \
  --solver-bin solver/build/quietroom_solver \
  --out-dir data/06_optimization/repro_gable \
  --n-panels 2

# 4. Mid/high-frequency Eyring RT60 + flutter check & €0 best listening seat
python3 -m optimization.rt60_midhigh --room-json examples/gable_living_room/room.json
python3 -m optimization.zero_budget \
  --room-json examples/gable_living_room/room.json \
  --fem-dir data/06_optimization/repro_gable/dealii_verification \
  --out-json data/06_optimization/repro_gable/zero_budget.json

# 5. Fast Monte Carlo 90% material-uncertainty SPL band (~2.5 s)
python3 -m rom.uncertainty_bounds \
  --rom-dir data/05_rom/repro_gable \
  --base-materials data/03_meshes/repro_gable/materials.json \
  --out-dir data/06_optimization/repro_gable/mc_bounds
```

### 1C. 24-Room Synthetic Sloped-Roof Perception Benchmark
Generates 24 schema-validated rooms (8 `flat`, 8 `shed`, 8 `gable`) and 48 rendered views for evaluating VLM photo-to-`room.json` accuracy:

```bash
python3 -m perception.generate_synth_benchmark --out-dir data/02_perception/synth_bench
```

---

## 2. Public Real-World Acoustic Datasets

### 2A. MeshRIR (`S1-M3969`, Koyama et al., IEEE WASPAA 2021)
* **Dataset:** Real 3D room impulse responses measured in a `7.0 m × 6.4 m × 2.7 m` room ($RT_{60} \approx 0.38\text{ s}$, $T = 26.3^\circ\text{C} \implies c_0 = 347.24\text{ m/s}$). We evaluate a `5 × 5 × 5` grid of **125 real 3D microphones** spanning `1.0 × 1.0 × 0.4 m`.
* **Download:** Obtain the `S1-M3969_npy` archive from the official MeshRIR repository ([sh01k/MeshRIR](https://github.com/sh01k/MeshRIR)) and place the `.npy` files (`pos_mic.npy`, `pos_src.npy`, `ir_*.npy`) in:
  ```text
  data/01_inputs/meshrir/S1-M3969_npy/
  ```
* **Reproduce Baseline & Sparse-Mic Calibration:**
  ```bash
  # Untreated deal.II + Greedy RBM baseline across 125 microphones
  python3 -m research.benchmarks.validate_meshrir \
    --data-dir data/01_inputs/meshrir/S1-M3969_npy \
    --solver-bin solver/build/quietroom_solver

  # Sparse 8-mic complex calibration evaluated on 117 held-out mics in deal.II
  python3 -m research.benchmarks.calibrate_meshrir \
    --data-dir data/01_inputs/meshrir/S1-M3969_npy \
    --solver-bin solver/build/quietroom_solver
  ```
* **Protocol & Expected Results:**
  * **Complex 8-mic calibration (1.01 s ROM solve):** Improves held-out complex spatial correlation across the **117 unseen microphones** by **`+0.080`** when re-simulated in full `deal.II`.
  * **Phase-less magnitude-only calibration (smartphone protocol):** Mean-centered SPL calibration cuts held-out spatial RMSE from **`5.62 dB → 4.90 dB`** without phase synchronization.

### 2B. Real Acoustic Fields (`RAF`, Chen et al., CVPR 2024)
* **Dataset:** Tracked 3D room impulse responses and aligned Metashape room geometry (`6.11 m × 8.75 m × 3.20 m`, volume `171 m³`) for both **`EmptyRoom`** and **`FurnishedRoom`**.
* **Download:** Obtain `single_emptyroom.zip` and `single_furnishedroom.zip` from the official RAF dataset release ([facebookresearch/RealAcousticFields](https://github.com/facebookresearch/RealAcousticFields)) and place them at:
  ```text
  data/01_inputs/raf/rir/single_emptyroom.zip
  data/01_inputs/raf/rir/single_furnishedroom.zip
  ```
* **Reproduce:**
  ```bash
  python3 -m research.benchmarks.validate_raf \
    --solver-bin solver/build/quietroom_solver
  ```
* **Protocol & Expected Results:**
  * Builds the `171 m³` Greedy RBM in **`12–17 s`**.
  * Sparse **12-mic ROM impedance calibration** evaluated on held-out 3D microphones yields **`+0.158`** spatial correlation gain.

---

## 3. Smartphone Real-Room Field Validation (Your Own Room)

To reproduce the real-room smartphone validation protocol (Farina 2000 Exponential Sine Sweep + Schroeder $RT_{60}$ + bass modal peak check):

```bash
# 1. Generate a 10 s Farina exponential sine sweep (20 Hz – 8 kHz) + inverse filter
python3 -m research.benchmarks.smartphone_measure generate-sweep \
  --out-dir data/01_inputs/my_room_sweep --duration 10 --f-start 20 --f-end 8000

# 2. Play quietroom_sweep_20_4000Hz.wav on your living-room speaker and record WAVs on your phone at 3–6 spots

# 3. Deconvolve a recording into Room Impulse Response (RIR), octave-band RT60, and bass SPL peaks
python3 -m research.benchmarks.smartphone_measure deconvolve \
  --recording data/01_inputs/my_room_sweep/rec_seat.wav \
  --inv-filter data/01_inputs/my_room_sweep/quietroom_inv_filter.npy \
  --out-dir data/01_inputs/my_room_sweep/rec_seat_metrics
```

* **Reference Field Validation Results (L-shaped concrete living room, `6.0 × 5.5 × 2.49 m`):**
  * **Repeatability (`3×` repeats):** `±0.007 s` speech $RT_{60}$, `±0.88 dB` median std in `40–60 Hz` (note: un-locked phone/speaker gain introduced up to `4.6 dB` overall level drift across repeat takes).
  * **Bass Modal Peaks (Far Corner):** Predicted `83 / 97 / 130 / 148 Hz` vs. measured **`83.5 / 99.6 / 130.0 / 149.0 Hz`** (**`0.0–2.7%` error**).
  * **Speech $RT_{60}$ & Window State:** Measured `0.507 s` vs. `0.614 s` predicted (`17.4%` error, passing `±20%`), with monotonic drop **Closed (`0.51 s`) → Tilted (`0.49 s`) → Open (`0.46 s`)**.
  * **€0 Seat Move (`ISS-25` pre-registered vs. exploratory — see [`research/benchmarks/iss25_my_living_room_preregistration.md`](research/benchmarks/iss25_my_living_room_preregistration.md) & `research/benchmarks/score_iss25.py`):**
    * **Pre-registered smoothness (`80–150 Hz` std):** **PASS** (`M_Bestsofa`: measured **`-2.8 dB`** vs. `-2.3 dB` predicted; `M4_best_room`: **`-1.3 dB`** vs. `-2.1 dB`).
    * **Pre-registered absolute peak bass boom (`80–150 Hz` max):** **FAIL** (`M_Bestsofa`: **`+4.7 dB`** vs. `-3.0 dB` predicted; `M4_best_room`: **`+3.5 dB`** vs. `-5.2 dB` predicted — wrong sign, confounded by the TV speaker's `~115 Hz` roll-off and `4.6 dB` gain drift across takes).
    * **Exploratory (post-hoc) peak-over-median:** `M_Bestsofa` reduced peak-over-median by `-5.1 dB` (canceling overall level drift, though not pre-registered).

---

## Full Chronological Test Log

For detailed per-test numbers, mesh cell counts, and engineering notes across Tests 01–21, see [research/benchmarks/validation-log.md](research/benchmarks/validation-log.md).
