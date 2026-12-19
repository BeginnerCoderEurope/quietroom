# QuietRoom Example Rooms — Visual Gallery

Six schema-validated room archetypes demonstrating how QuietRoom models **non-rectangular L-shapes, sloped (`shed`) & pitched (`gable`) roofs, bare concrete lofts, and compact cubic rooms** — and shows the exact before-and-after impact of wood-slat panels, bass traps, rugs, and seat moves before you buy anything.

---

### 1. Pitched Gable Living Room ([`gable_living_room/room.json`](gable_living_room/room.json))
*Flagship room matching the README 3D heatmaps and [live GitHub Pages demo](https://beginnercodereurope.github.io/quietroom/).*

![Pitched Gable Living Room Preview](gable_living_room/preview.png)

---

### 2. L-Shaped Open-Plan Living + Dining ([`l_shaped_open_plan/room.json`](l_shaped_open_plan/room.json))
*Non-rectangular 6-vertex floor polygon where flat shoebox calculators fail — targets dinner-party chatter echo and coupled-volume bass.*

![L-Shaped Open-Plan Preview](l_shaped_open_plan/preview.png)

---

### 3. Sloped-Ceiling Attic Home Office ([`attic_shed_office/room.json`](attic_shed_office/room.json))
*Single-slope `shed` roof (1.85 → 3.1 m) — wood-slat accent wall drops speech echo by **42%** right into the DIN 18041 comfort band.*

![Attic Shed Office Preview](attic_shed_office/preview.png)

---

### 4. Concrete Minimalist Loft ([`concrete_minimalist_loft/room.json`](concrete_minimalist_loft/room.json))
*Bare concrete walls and large glass windows (`RT60 = 1.11 s` untreated) — dramatic reduction in flutter echo and reverberation.*

![Concrete Minimalist Loft Preview](concrete_minimalist_loft/preview.png)

---

### 5. Small Near-Cubic Bedroom ([`small_cubic_bedroom/room.json`](small_cubic_bedroom/room.json))
*Compact 3.6 × 3.4 × 2.6 m room with overlapping ~48–50 Hz axial bass modes — ideal showcase for **Option A (€0 Best Listening Seat)** + corner bass traps.*

![Small Cubic Bedroom Preview](small_cubic_bedroom/preview.png)

---

### 6. Concrete Basement Media / Karaoke Den ([`basement_media_den/room.json`](basement_media_den/room.json))
*Low 2.3 m concrete ceiling — balances deep bass punch (30–150 Hz `deal.II` FEM/ROM) with vocal clarity (250 Hz–4 kHz Eyring $RT_{60}$).*

![Basement Media Den Preview](basement_media_den/preview.png)

---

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

*(Re-generate all 6 preview cards anytime via `python3 -m examples.render_example_previews`.)*
