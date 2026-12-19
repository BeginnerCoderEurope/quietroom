# QuietRoom Example Rooms

Six schema-validated room archetypes demonstrating QuietRoom across flat, sloped (`shed`), pitched (`gable`), and non-rectangular (`L-shaped`) geometries.

| Example | Dimensions & Roof | Acoustic Challenge | Best Pipeline Feature |
| --- | --- | --- | --- |
| [`gable_living_room/`](gable_living_room/room.json) | 5.5 × 4.2 m, pitched gable (2.2–3.4 m) | Sloped-roof modes + side-wall bass boom | Flagship room matching README heatmaps & live GitHub Pages demo |
| [`l_shaped_open_plan/`](l_shaped_open_plan/room.json) | 6.8 × 5.2 m L-shape, flat (2.7 m) | Coupled-volume bass + dinner-party echo | Non-rectangular polygon mesher + Eyring $RT_{60}$ |
| [`attic_shed_office/`](attic_shed_office/room.json) | 4.4 × 3.4 m, single-slope shed (1.85–3.1 m) | Video-call echo + asymmetric vertical modes | Shed-roof mesher + `wood_slat_panel` wall treatment |
| [`concrete_minimalist_loft/`](concrete_minimalist_loft/room.json) | 6.0 × 4.5 m, flat (3.0 m), bare concrete | Severe parallel-wall flutter echo + $RT_{60} > 1\text{ s}$ | Household object recommender (curtains, rug, wall panels) |
| [`small_cubic_bedroom/`](small_cubic_bedroom/room.json) | 3.6 × 3.4 × 2.6 m near-cubic | Overlapping axial modes (~48–50 Hz bass pile-up) | Option A (€0 Best Listening Seat) + corner bass traps |
| [`basement_media_den/`](basement_media_den/room.json) | 5.2 × 3.8 × 2.3 m concrete basement | Hybrid deep bass boom + muddy karaoke vocals | Hybrid FEM/ROM (30–150 Hz) + Eyring $RT_{60}$ (250 Hz–4 kHz) |

## Try Any Example in 4 Commands

Replace `attic_shed_office` with any folder above:

```bash
# 1. Validate schema & 3D geometry
python3 -m perception.validate_room examples/attic_shed_office/room.json

# 2. Check mid/high-frequency RT60 & flutter echo (instant)
python3 -m optimization.rt60_midhigh --room-json examples/attic_shed_office/room.json

# 3. Build watertight 3D Gmsh mesh + materials.json + simulation.json
python3 -m meshing.build_room \
  --room-json examples/attic_shed_office/room.json \
  --out-dir data/03_meshes/attic_shed_office

# 4. Run deal.II 3D Helmholtz FEM solver
./solver/build/quietroom_solver data/03_meshes/attic_shed_office/simulation.json
```
