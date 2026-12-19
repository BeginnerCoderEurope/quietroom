# QuietRoom

**Turn photos of your living room into a 3D physics-based acoustic simulation — test wood-slat panels, bass traps, rugs, curtains, and seat moves before you buy anything.**

[![Live Interactive Demo](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages-38bdf8?style=for-the-badge)](https://beginnercodereurope.github.io/quietroom/)
[![Docker Ready](https://img.shields.io/badge/Run%20Locally-Docker%20Compose-22c55e?style=for-the-badge)](#quick-start-docker-recommended)
[![Tests](https://img.shields.io/badge/Tests-12%2F12%20Passing-4ade80?style=for-the-badge)](#running-tests)
[![Physics](https://img.shields.io/badge/Physics-deal.II%20FEM%20%2B%20Greedy%20RBM-6366f1?style=for-the-badge)](#architecture)

> **[Try the zero-install interactive demo in your browser →](https://beginnercodereurope.github.io/quietroom/)**

### What QuietRoom Models (3D Room → Acoustic Wave Field)

![3D cutaway model of the pitched-roof living room](docs/images/room-3d-model.png)
*Example 3D room model ([`examples/gable_living_room/room.json`](examples/gable_living_room/room.json)): pitched gable roof (2.2 → 3.4 m), subtracted 3D upholstered sofa, imprinted floor rug, glass window, wood door, candidate acoustic panel zones, loudspeaker, and listening seat.*

![Ear-height SPL heatmap before and after acoustic treatment](docs/images/heatmap-before-after-xy.png)
*Resulting `deal.II` 3D Helmholtz FEM ear-height sound pressure map for the room above: before treatment, after adding side-wall absorbers, and the verified Δ dB reduction (gray cutout = 3D sofa).*

---

## Why QuietRoom Exists

Most room-acoustics tools force an awkward tradeoff:
* **Engineering FEM tools** (like COMSOL) are physically accurate at low frequencies, but require tedious manual CAD modeling and meshing.
* **Consumer calculators** are easy to use, but rely on flat-box formulas that miss pitched roofs, furniture, and standing-wave hot spots.

QuietRoom bridges both worlds by keeping **probabilistic AI strictly in the perception layer** (`perception/`) and **deterministic PDE math** in geometry, FEM solving, reduced-order modeling, and optimization.

---

## Quick Start (Docker — Recommended)

Run the full Acoustic Studio locally on your laptop (no C++ compilation or `libdeal.ii-dev` setup required):

```bash
git clone https://github.com/BeginnerCoderEurope/quietroom.git
cd quietroom
docker compose up --build
```

Open **[http://localhost:8765](http://localhost:8765)** to:
1. Send 1–5 living-room photos straight from your phone over local Wi-Fi (`/mobile-upload`) — using either **Cloud AI** (`GEMINI_API_KEY` / `OPENAI_API_KEY`) or **100% private Local AI** (Ollama).
2. Answer at most **1–2 sensitivity-ranked material questions** and check your floorplan + roof profile.
3. Toggle **wood-slat panels (Akupanel)**, **10 cm bass traps**, **5 cm fabric panels**, or **€0 seat moves** with millisecond previews, then click **Run Full Physics Double-Check** to verify against `deal.II`.

---

## Architecture

![QuietRoom Closed-Loop Physics Architecture](docs/images/architecture-pipeline.svg)

Every cross-tier handoff is enforced by JSON Schema contracts in [`schemas/`](schemas/) and a single unified material database in [`schemas/material_catalog.json`](schemas/material_catalog.json) (supporting Miki porous absorbers, slotted wood-slat Helmholtz resonant panels, and open/tilted window `radiation_aperture` leakage — all verified to `< 1e-8` C++ vs. Python parity).

---

## What You Can Optimize

| Optimization Mode | Engine | Speed | What It Solves |
| --- | --- | :---: | --- |
| **€0 Best Listening Seat** (`optimization/zero_budget.py`) | Greedy RBM / FEM field | `< 0.5 s` (0 FEM solves) | Finds the least boomy, smoothest ear-height seat in your existing room |
| **Multi-Criteria Panel Placement** (`optimization/optimize_panels.py`) | Greedy RBM + live enrichment + `deal.II` verify | Milliseconds / combo | Balances seat bass peak, bass flatness, room peak, and € budget across porous, bass-trap & wood-slat zones |
| **Household Furniture & Object Recommender** (`optimization/recommend_objects.py`) | Adjoint RBM + Eyring $RT_{60}$ + flutter check | `< 1 s` | Ranks bookshelves, wall art/panels, wood-slat panels, rugs, curtains, and corner traps across bass + speech/party/karaoke bands |
| **Open / Tilted Window Leakage** (`app/server.py`) | Greedy RBM + `radiation_aperture` | `~50 ms` | Compares exact radiated acoustic power ($P_{\text{out}}$) and room $RT_{60}$ across **Closed**, **Tilted (*Kipp*)**, and **Open** window states |
| **Smartphone Impedance Calibration** (`research/benchmarks/smartphone_measure.py`) | Greedy RBM + Farina ESS | `~1 s` | Fits unknown wall admittances ($\beta_j$) from real phone sweeps (magnitude-only) to tighten `> 80 Hz` accuracy |
| **Adjoint Material Sensitivity** (`rom/adjoint_enrich.py`) | Adjoint RBM gradients | `< 0.2 s` | Ranks the 1–2 surfaces that matter most at your seat so you only answer high-impact questions |

> **Scope note:** Changing surface materials, panel zones, window state, or listening seats runs in milliseconds on the ROM. Physically changing 3D subtracted furniture or moving the sound source requires a fast (~2–5 s) Gmsh re-mesh + `deal.II` solve.

---

## 3D Sloped-Roof Physics & Frequency Scope

![QuietRoom Hybrid Frequency Coverage](docs/images/frequency-scope.svg)

| Regime | Engine | What It Solves |
| --- | --- | --- |
| **20 – 200 Hz** (Bass modes) | **`deal.II` 3D Helmholtz FEM + Greedy RBM** | Standing waves, corner boom, sloped-roof modes, furniture cutouts, €0 seat-move search, porous & wood-slat panels |
| **125 Hz – 4 kHz** (Echo & voice) | **Octave-Band Eyring/Sabine $RT_{60}$ + Flutter Check** | Speaking clarity, dinner-party chatter echo, karaoke vocals, rugs/curtains/wall-art impact |

![Vertical cross-section through pitched gable roof](docs/images/heatmap-gable-roof-yz.png)
*Vertical `deal.II` cross-section through the pitched gable roof (2.2 m eaves → 3.4 m ridge), capturing vertical standing waves that flat-ceiling calculators miss.*

---

## Benchmarks & Honest Accuracy

QuietRoom is validated against analytical modes, real-world measured datasets (**MeshRIR** and **CVPR 2024 Real Acoustic Fields**), smartphone room sweeps, and Monte Carlo material-uncertainty propagation. See **[REPRODUCE.md](REPRODUCE.md)** for full dataset sources, experimental protocols, and exact CLI commands to reproduce every number below (and [`research/benchmarks/validation-log.md`](research/benchmarks/validation-log.md) for detailed per-test logs):

| Benchmark | Key Result |
| --- | --- |
| **ROM vs. `deal.II` Verification** | **< 0.03 dB** verified SPL error at **~5,000× speedup** (46 ms interactive updates; live residual-triggered enrichment) |
| **C++ vs. Python Impedance Parity** | **< 1e-8** relative residual for both Miki `porous_efm` and `slotted_resonant` wood-slat panels |
| **MeshRIR (125 real 3D mics)** | Sparse 8-mic ROM calibration improves held-out spatial correlation by **+0.080**; magnitude-only smartphone calibration cuts RMSE **5.62 → 4.90 dB** |
| **RAF `EmptyRoom` & `FurnishedRoom` (171 m³)** | **12–17 s** Greedy RBM build; **+0.158** held-out spatial correlation gain after 12-mic ROM calibration |
| **Iterative Solver Scaling** | Complex Shifted-Laplacian GMRES+ILU delivers **4.4× speedup** over UMFPACK, verified to **31.6k coupled DoFs** up to 250 Hz |

> **Honest expectations:** From photos alone, bass maps are most reliable **below 80 Hz**. Above 80 Hz, uncalibrated wall materials introduce ~5 dB spatial uncertainty — running the guided 6-spot smartphone sweep tightens those bounds. Realistic living-room treatments typically reduce worst bass boom by **1–3 dB** and speech echo by **30–50%**.

![Monte Carlo 90% material uncertainty SPL band](docs/images/spl-uncertainty-band.png)
*90% material-uncertainty SPL band propagated through 7,320 Greedy RBM solves in 2.5 s.*

---

## Manual Local Install & CLI Usage

<details>
<summary><strong>Click to expand native Ubuntu/Debian build & individual CLI commands</strong></summary>

### 1. System & Python Dependencies
Matches `solver/CMakeLists.txt` (`CMake >= 3.16`, `deal.II >= 9.4`, `nlohmann_json`, C++17):

```bash
sudo apt update
sudo apt install -y libdeal.ii-dev nlohmann-json3-dev gmsh cmake g++
pip install -r requirements.txt
cmake -S solver -B solver/build -DCMAKE_BUILD_TYPE=Release
cmake --build solver/build -j$(nproc)
```

### 2. Step-by-Step Pipeline Commands

```bash
# 1. Extract & validate room.json from photos (Gemini / OpenAI / Ollama / dry-run)
export GEMINI_API_KEY="your-key-here"
python3 -m perception.extract_room \
  --room-name my_room --images photo1.jpg photo2.jpg \
  --ref-dim "back_wall_width_m=5.5" --ref-length-m 5.5 \
  --wall-type drywall --provider gemini --out-dir data/02_perception/my_room

python3 -m perception.validate_room tests/fixtures/living_room_gable.room.json

# 2. Auto-zone & build watertight 3D Gmsh mesh
python3 -m meshing.auto_zones \
  --room-json tests/fixtures/living_room_gable.room.json \
  --out-json data/02_perception/demo/room_zoned.json
python3 -m meshing.build_room \
  --room-json data/02_perception/demo/room_zoned.json \
  --out-dir data/03_meshes/demo

# 3. Run deal.II Helmholtz FEM solver & build Greedy RBM
./solver/build/quietroom_solver data/03_meshes/demo/simulation.json
python3 -m rom.greedy_rbm \
  --base-sim data/03_meshes/demo/simulation.json \
  --solver-bin solver/build/quietroom_solver \
  --out-dir data/05_rom/demo --f-min 25 --f-max 155 --tol 1e-2

# 4. Mid/high-frequency RT60 & Web Studio
python3 -m optimization.rt60_midhigh --room-json tests/fixtures/living_room_gable.room.json
python3 -m app.server --port 8765
```

</details>

---

## Running Tests

The automated regression suite covers JSON schemas, unified material catalog parity, geometry guards, Gmsh meshing, `deal.II` analytical/GMRES/tet/Miki/wood-slat parity, Greedy RBM, $RT_{60}$, Farina sweep deconvolution, and the live Web Studio API (~15 s):

```bash
python3 -m unittest discover -s tests -v
```

---

## Project Layout

| Directory | Purpose |
| --- | --- |
| `perception/` | VLM photo-to-`room.json` extraction, schema/3D geometry validator, 24-room synthetic sloped-roof benchmark |
| `meshing/` | Gmsh OpenCASCADE 3D room builder (polygons, flat/shed/gable roofs, carpets, windows/doors, furniture) & auto-zoner |
| `solver/` | `deal.II` C++ Helmholtz FEM solver (`FE_Q` hex & `FE_SimplexP` tet, Miki EFM, wood-slat resonant panels, CSL-GMRES+ILU) |
| `rom/` | POD-Galerkin, Greedy RBM, adjoint seat-sensitivity enrichment, Monte Carlo material-uncertainty bounds |
| `optimization/` | Closed-loop panel optimizer, Eyring $RT_{60}$ & flutter engine, €0 seat-move search, household object recommender, VTK heatmaps |
| `app/` | Local interactive Web Studio (`server.py`, `index.html`, `/mobile-upload` phone handoff, static demo exporter) |
| `quietroom_common/` | Shared geometry, material-catalog, and portable relative-path helpers (`pyproject.toml`) |
| `schemas/` | Canonical JSON schemas (`room`, `materials`, `simulation`) + unified `material_catalog.json` |
| `docs/` | Static GitHub Pages interactive demo (`docs/index.html`) + README visual assets (`docs/images/`) |
| `examples/` | 6 schema-validated example rooms (gable, shed, L-shaped, concrete loft, cubic bedroom, basement den) |
| `tests/` | Automated unit & integration test suite (`12/12` passing) + self-contained fixtures |
| `research/` | Literature review, ADRs, MeshRIR/RAF/smartphone benchmarks, validation log, and [`progress.md`](research/progress.md) |
