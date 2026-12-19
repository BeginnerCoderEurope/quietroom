# `meshing/` — Tier 2: 3D Conformal CAD & Gmsh Tetrahedral Meshing

Deterministic geometry & meshing tier. Converts a validated `room.json` into a conformal 3D Gmsh `.msh` (MSH2) mesh plus `materials.json`, `simulation.json` (with portable relative paths), and `zones.json`.

## Files
- **`build_room.py`** — Main production mesher. Uses OpenCASCADE boolean operations to extrude arbitrary 2D floor polygons, clip flat/shed/gable roofs, imprint 2D `floor_patches` (rugs) and `wall_patches` (windows, doors, candidate acoustic panels), subtract 3D `furniture` volumes, and assign stable `Physical Surface` IDs.
- **`auto_zones.py`** — Automatically generates treatable wall panel zones and unobstructed corner bass-trap candidates on a bare `room.json` without manual zone annotation.
- **`generate_shoebox.py`** — Analytical hexahedral & tetrahedral rectangular room generator used for solver verification tests.
- **`generate_zoned_room.py`** — 11-surface conformally zoned shoebox mesher (DIN 18041 ceiling border/center + upper/lower walls).

## Quick Command
```bash
python3 -m meshing.build_room --room-json examples/gable_living_room/room.json --out-dir data/03_meshes/gable_living_room
```
