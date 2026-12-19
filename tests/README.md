# `tests/` — Automated Regression & Physics Parity Test Suite

Self-contained `unittest` suite verifying every tier of QuietRoom in ~15 seconds using small fixtures in `tests/fixtures/` (no external datasets required).

## Test Modules
- **`test_schemas_and_geometry.py`** — Validates `schemas/*.json`, `material_catalog.json`, `quietroom_common/geometry.py`, `perception/validate_room.py`, and every example room in `examples/`.
- **`test_meshing.py`** — Verifies Gmsh 3D tetrahedral meshing (`meshing/build_room.py`), Physical Surface ID assignment, and portable relative paths in `simulation.json` (`ISS-32`).
- **`test_physics_solver.py`** — Verifies `deal.II` C++ Helmholtz solver (`solver/build/quietroom_solver`): analytical rigid-room modes, tet-vs-hex accuracy, CSL-GMRES iterative solver, and `< 1e-8` C++ vs. Python parity for Miki `porous_efm`, `slotted_resonant`, and `radiation_aperture`.
- **`test_rom_and_opt.py`** — Verifies Greedy RBM accuracy, Eyring $RT_{60}$, Farina sweep deconvolution round-trip, and zero-budget seat search.
- **`test_app_api.py`** — Integration tests against a live `app/server.py` instance (zone toggles, window state leakage, mobile photo/audio upload).
- **`fixtures/`** — Minimal self-contained `room.json`, `materials.json`, and `simulation.json` files used by the tests.

## Run All Tests
```bash
python3 -m unittest discover -s tests -v
```
