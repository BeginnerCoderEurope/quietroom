# `solver/` — Tier 3: `deal.II` C++ 3D Helmholtz FEM Engine

High-accuracy deterministic 3D acoustic wave solver built on **`deal.II` 9.5.1** (C++17). Solves the frequency-domain complex Helmholtz equation $-\Delta p - k^2 p = f$ with impedance Robin boundary conditions on unstructured tetrahedral (`FE_SimplexP`) or hexahedral (`FE_Q`) meshes.

## Files
- **`src/main.cc`** — Full C++ FEM solver supporting:
  - Frequency-dependent boundary models: `rigid`, `normalized_admittance`, `frequency_table`, Miki `porous_efm`, `slotted_resonant` (wood-slat panels), and `radiation_aperture` (open/tilted window sound radiation).
  - Direct UMFPACK solver and Complex Shifted-Laplacian (CSL) GMRES + ILU iterative solver with automatic fallback (`ISS-09`).
  - Export of `.vtu` 3D fields, probe SPL metrics (`spl_metrics.json`), complex snapshots (`snapshots_real/imag.csv`), and affine ROM matrices (`K.mtx`, `M.mtx`, `B_<id>.mtx`, `source_shape_rhs.csv`, `probe_*_rhs.csv`).
- **`CMakeLists.txt`** — CMake build configuration (`deal.II >= 9.4`, `nlohmann-json`).

## Build & Run
```bash
cmake -S solver -B solver/build && cmake --build solver/build -j
./solver/build/quietroom_solver data/03_meshes/gable_living_room/simulation.json
```
