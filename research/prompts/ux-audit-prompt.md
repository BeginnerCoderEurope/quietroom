Act as a Principal Product Designer for complex scientific tools made simple for everyday users (IKEA Planner meets modern audio apps).

## Product
**QuietRoom** turns 1–5 smartphone photos of a living room (+ 1 reference dimension) into a physics-based acoustic simulation and recommends low-effort fixes for booming bass and echo.

Pipeline: Vision-Language Model → validated `room.json` (footprint, roof type/pitch, walls, windows/doors, rugs, furniture boxes, materials + per-surface confidence) → auto-generated treatment zones → 3D mesh → wave-based FEM solver (bass, ~20–200 Hz) + fast reduced model → optimizer → verified recommendation.

## What the engine can and cannot do (design within this)
| Capability | Status | Numbers |
| --- | --- | --- |
| Bass hotspot simulation (20–200 Hz) | Works | Geometry→recommendation ≈ 15 s for a small room |
| Live re-evaluation when toggling a treatment zone | Works | < 1 ms per frequency → instant UI feedback |
| "Verify" with the full solver + badge | Works | ~1–2 s; fast model vs. full solver typically < 0.1 dB |
| Best seat position (no new simulation) | Works | Example: −2.3 dB at the best seat |
| Auto panel zones + corner bass traps | Works | Panels snap to predefined wall zones (no free-form placement) |
| Seat headline metrics | Works | "Worst bass boom: 73 dB @ 84 Hz", "Evenness ±7 dB" |
| Uncertainty range from uncertain materials | Works | Can show a range in dB, e.g. "−1 to −3 dB" |
| Which surface matters most at the seat | Works | Ranked % impact per surface — use it to decide what to ask the user |
| Echo / dialogue / voice calls | Estimate only | Statistical RT60 + flutter check (125 Hz–4 kHz), not simulated |
| Prediction accuracy in real rooms | Measured | Good below ~70–75 Hz; less reliable above unless calibrated |
| Calibration via smartphone sweep | Planned | User plays a sweep through their own speaker, records at 4–8 spots |
| Typical improvement from treatment | Measured | ~1–2.6 dB at the worst peak: noticeable, not silence |
| Wood-slat / perforated panels | Not modeled | Only porous (fabric/foam) panels, rugs, upholstered furniture |
| Geometry sensitivity | Physics fact | A 3% dimension error shifts every bass resonance ~3% |

## Current flow (critique this, don't just restate it)
1. **Capture:** 2–4 corner photos, 1 reference dimension + confirm room length × width, pain point (Boomy bass · Echo · Muddy TV dialogue · Voice calls).
2. **Sanity check:** top-down floorplan + side strip for ceiling height/roof type; drag furniture, Speaker and "You Are Here"; tap surfaces to confirm materials; live layout checks flag overlaps.
3. **Progress:** 4 short milestones (~15 s total).
4. **Diagnosis:** seat-based dB metrics, ear-height heatmap with "Deep bass" / "Upper bass" presets, 2–3 plain-English takeaways; echo shown as a separate estimate card.
5. **Action plan:** presets (Zero-Budget: seat → speaker → furniture; Subtle: fabric panels + rug; Strongest Treatment: corner traps + panels), live zone toggling, before/after slider, Verify button.

## Existing blueprint
The team's current UX blueprint is included below between the `<existing_blueprint>` tags. Challenge it where you disagree. Notes for reading it:
- `ISS-xx` references are internal issue IDs. Several gaps it lists have since been implemented: seat metrics, auto zones and bass traps, live zone toggling with Verify, best-seat search, the RT60/flutter estimator, and material uncertainty ranges. Use the capability table above as the current source of truth.
- File and test references (`validation-log.md`, `render_heatmaps.py`, Test 01–16) point to internal engineering documents you do not need.

<existing_blueprint>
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
</existing_blueprint>

## Deployment reality (planned, not built)
- Static landing page + interactive demo (precomputed room) on GitHub Pages.
- Real runs use a local Docker container with the solver on the user's laptop. Photos are taken on a phone.
- The photo model runs either in the cloud (Gemini/OpenAI: needs an API key; photos leave the device) or locally (Ollama: private, slower, needs setup).

## Your task
Audit critically and propose concrete improvements on:
1. **Friction & drop-off:** especially phone → laptop photo handoff, API key / Docker setup, floorplan editing, and the calibration sweep.
2. **Trust & uncertainty:** show perception confidence and physics confidence (accuracy above ~75 Hz, material ranges) without overwhelming. Use the per-surface impact ranking to ask at most 1–2 questions.
3. **Physics → action:** make hotspots, frequency bands and tradeoffs (cost, area, looks, dB gained) instantly clear; keep an expandable Advanced / Engineer View (SPL curves, β values, raw files).
4. **Perceived speed & onboarding:** a seamless Pages demo → local Docker transition, including privacy messaging for photos.
5. **Expectation setting:** communicate 1–3 dB improvements honestly but motivatingly.

## Deliverables
1. **Top 5 upgrades** as a table: upgrade · impact (H/M/L) · effort (H/M/L) · backend exists or needs new work (use the capability table) · rationale.
2. **Microcopy table:** screen · element · current → proposed text · reason. Cover button labels, tooltips, empty states, error recovery (bad photos, failed validation, Docker not running, missing API key, calibration failed).
3. **Redesign of the weakest screen:** name it, justify the choice, then give a step-by-step ASCII wireframe with component states (default, low-confidence, error).
4. **Assumptions list:** any capability you rely on that is not in the table above.

## Constraints
- No CAD/FEM jargon in the consumer view (`Helmholtz`, `Robin BC`, `admittance β`, `.msh`, `.vtu`, `ROM`).
- Never imply silence or claim simulated results for echo/dialogue; label estimates as estimates.
- Calm, practical, visual tone. Concrete UI recommendations, not platitudes.
