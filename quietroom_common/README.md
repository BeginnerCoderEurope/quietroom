# `quietroom_common/` — Shared Geometry, Materials & Path Helpers

Shared utility package imported across all Python tiers (`perception/`, `meshing/`, `rom/`, `optimization/`, `app/`, `tests/`) so there is a single source of truth with zero `sys.path` hacks.

## Files
- **`geometry.py`** — 2D/3D room geometry primitives: polygon area & self-intersection checks, point-in-polygon tests, flat/shed/gable roof height $z_{\text{roof}}(x,y)$ evaluation, and bounding-box overlap checks.
- **`materials.py`** — Loads `schemas/material_catalog.json` and exposes normalized admittance, Miki `porous_efm`, `slotted_resonant`, `radiation_aperture` parameters, and 6-octave Sabine/Eyring absorption tables.
- **`paths.py`** — Repo-root discovery and portable relative-path resolution for `simulation.json` (`mesh_path`, `materials_path`, `output_dir`).
