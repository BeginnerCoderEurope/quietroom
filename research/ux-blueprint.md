# QuietRoom UX Blueprint (v2)

**Last Updated:** 2026-12-19
**Status:** Draft. Revised from the original "UX Blueprint" against the validated capabilities in `research/benchmarks/validation-log.md` (Tests 01–11) and the open issues in `research/progress.md`.

The golden rule stays the same: **hide the math behind a clear visual story.** The revision adds a second rule: **never promise more than the solver has validated.** Each section lists what the current pipeline supports and the issue that closes any gap.

---

## 0. Scope: What QuietRoom Can Honestly Answer

| User problem | Physics band | Engine | Confidence today |
| --- | --- | --- | --- |
| **Boomy / uneven bass** (primary) | 20–200 Hz (optimizer: 25–155 Hz) | `deal.II` FEM + Greedy RBM | High below ~75 Hz uncalibrated (MeshRIR corr 0.78–0.95); moderate above |
| **Echo / long reverb** | ~250 Hz–4 kHz | Statistical RT60 estimate (Sabine/Eyring) from absorbing area | Estimate only, not simulated (`ISS-13`) |
| **Flutter echo** | mid–high | Parallel-wall geometric check from `room.json` | Rule-based flag (`ISS-13`) |
| **Muddy dialogue** | 80–500 Hz overlap | Upper-bass FEM result + RT60 estimate | Partial (`ISS-13`) |

**Bass is the flagship result.** Mid and high frequency results are labeled "Estimate" everywhere in the UI.

---

## 1. Guided Capture (30–60 s)

1. **Photos:** 2–4 corner photos (one per corner, ceiling visible).
2. **Scale:** one known reference (doorway width ~0.9 m, sofa width ~2.1 m) **plus** a confirmation of overall room length × width.
   - *Why:* axial mode frequencies scale as $f = c/2L$, so a 5% length error shifts every bass peak by 5%. One reference dimension is too fragile.
3. **Pain point:** Boomy bass (default) · Echo · Muddy dialogue. The choice sets the default objective and view (§5), not the engine.
4. **Optional accuracy boost (can be done later):** "Play a test tone and record at 4–8 spots." This feeds the hybrid per-wall impedance calibration (Test 09: from 8 sparse mics, +0.08 complex correlation and −0.4 dB RMSE on 117 held-out mics). The gain is modest, so present it as "improves accuracy" without a number (`ISS-17`).

---

## 2. Sanity-Check Blueprint (≈15 s)

A clean, color-coded 2D floorplan generated from `room.json`, plus a small **side elevation** strip.

- **Confirm height and roof type** (flat / shed / gable). Pitched roofs are supported by `meshing/build_room.py` and change the modal structure, but a plan view hides them.
- **Tap a wall/floor/ceiling** to confirm or change its material. Low-confidence VLM guesses are highlighted for one-tap confirmation (`ISS-02`).
- **Drag furniture**, place the **Speaker** and **You Are Here** icons.
- **Live validation while dragging:** run `perception/validate_room.py` on every edit to flag overlapping furniture, a speaker inside the sofa, objects piercing the roof, etc. (`ISS-19`).
- **Geometry locks when the simulation starts.** Moving furniture afterwards means re-meshing and rebuilding the ROM (~3–8 s), shown as "Re-run with new layout".

---

## 3. Progress Feedback (≈10 s end to end on a small room)

Measured stage times: meshing ~0.1 s, Greedy RBM build 3–8 s, optimizer 0.2–0.65 s, `deal.II` verification ~1.4 s. Keep the milestones short and truthful:

1. **Building your 3D room** (`meshing/`)
2. **Simulating bass waves** (`solver/` + `rom/`)
3. **Testing N panel layouts** (`optimization/`)
4. **Double-checking the winner** (`deal.II` closed-loop verification)

Removed: "Checking seating reflections". The pipeline has no reflection or ray-tracing stage.

---

## 4. Diagnostic View

### 4.1 Headline metrics: seat-based and in dB

Replace the absolute "Acoustic Comfort Score 58/100", which has no calibrated basis, with concrete seat-based statements:

- **"Worst bass boom at your seat: +11 dB at 43 Hz"**
- **"Bass evenness at your seat: ±7 dB"** (spread of SPL over the bass band at the You Are Here probe)

A 0–100 score may return later as a secondary badge once it is anchored to these dB quantities. Seat-accurate metrics need probe-focused ROM accuracy (`ISS-06`) and a seat-based objective (`ISS-07`). Tracked as `ISS-14`.

### 4.2 Heatmap

- Horizontal slice at **seated ear height** (~1.1–1.2 m), as already produced by `optimization/render_heatmaps.py --z-slice`.
- **Band presets:** *Deep bass (30–80 Hz)* · *Upper bass (80–150 Hz)*. The free frequency slider lives in the Engineer View.
- **Confidence styling:** above ~75–80 Hz, the heatmap is faded or labeled *Approximate* unless the room has been calibrated (`ISS-17`).
- Echo / dialogue pain points show RT60 and flutter flags as a separate card, not as a simulated heatmap (`ISS-13`).

### 4.3 Plain-English summary

Top 2–3 hotspots, for example: *"Bass builds up in the back-left corner and along the rear wall. Your seat sits near a boom at 43 Hz caused by the room's length."*

Where material confidence is low, give a range instead of a point value, e.g. *"−2 to −4 dB depending on whether this wall is drywall or concrete"* (`ISS-12`).

---

## 5. Action Plan: Presets + Live Editing

### 5.1 Presets (starting points, not the only choices)

| Option | What it does | Current support | Gap |
| --- | --- | --- | --- |
| **A: Zero-Budget** | 1) **Best seat position** (free: the existing field is re-read at other points). 2) **Speaker position** (new source term + ROM residual check). 3) Furniture moves (re-mesh + ROM rebuild). | Seat: trivially supported. Speaker: needs RHS swap + enrichment. | `ISS-18` |
| **B: Subtle** | Thin fabric-wrapped porous panels + rug | Miki `porous_efm` panels and carpets are validated (Tests 02, 08, 10) | Wood-slat / perforated panels are **not modeled**. Do not offer them until a resonant-absorber material model exists. |
| **C: Strongest Treatment** | Corner bass traps + wall panels | Wall panels: supported. Corner traps: can be modeled as porous furniture volumes (as `main_sofa` in Test 08) | Auto-placement of corner trap volumes (`ISS-15`) |

**Expectation setting:** validated peak reductions so far are about **2–2.6 dB** (Tests 06, 10). The copy must not imply silence. "Maximum Quiet" is renamed **"Strongest Treatment"**.

**Exact placement instructions** require treatable zones generated automatically from the floorplan (`ISS-15`). Today they must be hand-authored as `treatable` `wall_patches` in `room.json`.

### 5.2 Live editing

The ROM evaluates a layout over the full band in well under a millisecond per frequency (all 15 layouts × 131 frequencies in 647 ms, Test 06). So:

- The user **taps candidate zones** to toggle panels on/off and the heatmap and seat metrics update **instantly**. Panels snap to zones, because boundary zones are fixed Physical IDs; free-form placement is not possible.
- A **"Verify"** button re-runs full `deal.II` on the chosen layout and shows a **"Checked by full simulation"** badge. Residual-triggered enrichment (`--enrich-tol`, Test 11) keeps ROM and verification within ~0.03 dB.
- Before/after is a single toggle or swipe slider over the heatmap.

Tracked as `ISS-16`.

---

## 6. UX Principles

1. **Progressive disclosure.** SPL curves, admittance $\beta$ values, `.vtu` downloads, and ROM/verification error reports live behind an **Advanced / Engineer View** toggle. All of these artifacts already exist.
2. **Design for doubt, in both directions.**
   - *Perception doubt:* highlight low-confidence VLM wall/material guesses for one-tap confirmation.
   - *Physics doubt:* show confidence styling above the validated band and ranges for uncertain materials.
3. **Coarse first, refine on demand.** There is no 2D solver and none is needed. Run a coarse 3D mesh first (seconds), with an optional finer 3D refinement. ("Fast 2D sweeps" from v1 is dropped.)
4. **Verified, not just predicted.** Every recommended layout can be re-checked by the full solver, and the UI says so.
5. **Bass first.** Lead with what the wave solver does best; label everything else as an estimate.

---

## 7. Changes from v1

| v1 idea | v2 change | Reason |
| --- | --- | --- |
| Pain points Echo / Boomy bass / Muddy dialogue on equal footing | Bass is primary; Echo/Dialogue use labeled estimates | FEM validated only to ~200 Hz |
| Presets Low Bass / Voices / Sharp Echo | Deep bass / Upper bass; free slider in Engineer View | "Voices" and "Sharp Echo" are outside the simulated band |
| Comfort Score 58/100 | Seat-based dB statements | Uncalibrated absolute score; optimizer currently uses domain-averaged peak |
| "Checking seating reflections" milestone | Removed | No reflection stage exists |
| Option A rearranges sofa/speakers | Seat → speaker → furniture, by compute cost | Furniture changes require re-meshing |
| Option B wood-slat panels | Fabric porous panels | Slat/perforated absorbers not modeled |
| Option C "Maximum Quiet" | "Strongest Treatment" | Validated gains are ~2–2.6 dB |
| 3 static presets | Presets + live zone toggling + Verify | ROM is fast enough for interactive use |
| Design for doubt (VLM only) | Also physics confidence and material ranges | Sim2Real gap above ~75 Hz (Test 07) |
| Fast 2D sweeps first | Coarse 3D first | No 2D solver; 3D is already fast |
| One scale reference | Reference + confirm length × width | Mode frequencies scale directly with dimensions |

---

## 8. Linked Issues

`ISS-02` (VLM + confidence), `ISS-06` (seat-accurate ROM), `ISS-07` (multi-criteria objective), `ISS-12` (material uncertainty bands), and the new UX issues `ISS-13` – `ISS-19` in `research/progress.md`.
