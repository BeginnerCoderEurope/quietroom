# QuietRoom Data Schemas

This folder is the **single source of truth** for data contracts between QuietRoom's pipeline tiers.

## Why We Use Strict Schemas

QuietRoom keeps **probabilistic AI** strictly in `perception/` and **deterministic geometry/physics** in `meshing/`, `solver/`, `rom/`, and `optimization/`. Explicit JSON schemas enforce that boundary:

1. **Decoupled tiers:** `solver/` (`deal.II`) and `rom/` never hardcode room dimensions, roof shapes, or furniture. Any valid mesh + `materials.json` + `simulation.json` works out of the box.
2. **Safe VLM handoff:** Vision-language models can hallucinate invalid geometry or typos. Validating `room.json` against `room.schema.json` catches structural errors before Gmsh or `deal.II` runs.
3. **Deterministic Physical IDs:** Every acoustic surface (bare floor, carpet patch, sloped roof, sofa face, candidate acoustic panel) gets a stable Gmsh `Physical Surface` ID that maps 1-to-1 to `materials.json` and an affine ROM boundary matrix `B_<id>.mtx`.

## Contract Flow

| File | Handoff | Purpose |
| --- | --- | --- |
| `room.schema.json` | `perception/` → `meshing/` (`data/02_perception/`) | Semantic 3D room layout: 2D floor polygon, flat/shed/gable roof, 2D `floor_patches` (rugs), 2D `wall_patches` (windows, doors, treatable panel zones), and 3D `furniture` volumes. |
| `materials.schema.json` | `meshing/` → `solver/` & `rom/` (`data/03_meshes/`) | Air properties + mapping from Gmsh `Physical Surface` IDs to acoustic boundary models (`rigid`, `normalized_admittance`, `frequency_table`, Miki `porous_efm`, `slotted_resonant`, and `radiation_aperture` for open/tilted windows). |
| `simulation.schema.json` | `meshing/` & `optimization/` → `solver/` (`data/03_meshes/`) | Relative or absolute mesh/materials/output paths, frequency sweep, sources, listener probes, and `.vtu` / ROM operator export flags. |
| `material_catalog.json` | Shared across all tiers via `quietroom_common/materials.py` | **Single source of truth** for every material class (`hardwood_floor`, `brick_concrete`, `upholstered_sofa`, `acoustic_panel_5cm`, `bass_trap_10cm`, `wood_slat_panel`, `open_window`, `tilted_window`, etc.), including low-frequency impedance parameters and 6-octave Sabine/Eyring absorption coefficients. |

## Acoustic Modeling Conventions

- **Units:** Meters (`m`), Hertz (`Hz`), Pascals (`Pa`), and `dB SPL` ($p_{\text{ref}} = 20\,\mu\text{Pa}$).
- **Thin surfaces (carpets, rugs, wall panels):** Modeled as **2D imprinted surface patches** (`floor_patches`) rather than thin 3D solids, avoiding degenerate tetrahedra while keeping exact `porous_efm` impedance BCs.
- **Large volumes (sofas, beds, bookshelves):** Subtracted as simplified 3D prisms from the room air volume (`furniture`) so both volume displacement and low-frequency absorption are captured.
- **Sloped/pitched roofs:** Modeled directly in 3D via OpenCASCADE boolean clipping into unstructured tetrahedral meshes (`FE_SimplexP` in `deal.II`).
