# Prompt — ISS-43: Real-room worked example (`my_living_room`)

You are working in the **QuietRoom** repository. Read `AGENTS.md` first and follow it. Use the
**existing** pipeline scripts and renderers. This issue is about documenting and reproducing, not
new features. If a step cannot be done with existing code, write the gap down in the walkthrough
and in `research/progress.md` rather than building around it.

## Motivation

Every example in `examples/` is synthetic, and the README shows the `living_room_gable` demo. A
potential user cannot see what using QuietRoom on a **real** room actually involves: which photos to
take, what the sweep recording is like, how long each step takes, what comes out, and **how far the
predictions matched reality**. One room has now been through almost the whole pipeline with real
measurements: an L-shaped, concrete-walled living room with a TV speaker (`my_living_room`). Written
up honestly, it is the most convincing thing the project can show. It is also a regression fixture
that tells us when a change breaks a real-world result.

Audience of the walkthrough: **a curious non-expert** deciding whether to try QuietRoom on their own
room. Plain language first; physics and file names in collapsible "Engineer view" notes.

## Privacy gate (do this first, then stop and ask)

The source data is the repo owner's own home. `data/` is git-ignored, and the repo and GitHub Pages
site are public. Before copying **anything** out of `data/`:
1. List exactly which files you plan to publish (photos, recordings, images, coordinates).
2. **Ask the owner to approve each photo individually.** Strip EXIF/GPS metadata from approved
   photos (and check that nothing private is visible). Do not publish raw `.m4a` recordings unless
   approved; derived plots are enough.
3. Refer to the room only as "a real L-shaped living room (6.0 × 5.5 m, concrete walls)". No
   names, addresses or WhatsApp filenames.

## Inputs already on disk (verify before use)

| Step | Location |
| --- | --- |
| Photos (5) | `data/01_inputs/my_living_room/*.jpeg` |
| Phone sweep + inverse filter | `data/01_inputs/smartphone_sweep/` |
| Sweep recordings (M1 ×3, M2, M3, M4 open/tilted, `M_Bestsofa`, `M4_best_room`) | `data/01_inputs/my_living_room/{*.m4a,wav/}` |
| `room.json`, measurement plan, 3D preview | `data/02_perception/my_living_room/` |
| Mesh, materials, zones, simulation | `data/03_meshes/my_living_room/` |
| FEM fields 30–150 Hz, `spl_metrics.json`, `real_vs_predicted.png` | `data/04_fem_results/my_living_room/` |
| ROM (+ adjoint) | `data/05_rom/my_living_room_greedy/` |
| Panel optimization + deal.II verification + 130 Hz heatmaps | `data/06_optimization/my_living_room_2panels/` |
| ISS-25 pre-registration + results | `research/benchmarks/iss25_my_living_room_preregistration.md` |
| Validation results ISS-21/23/26 | `research/benchmarks/validation-log.md`, `research/progress.md` |

## Deliverables

1. **`examples/real_living_room/`**:
   - `README.md`: the walkthrough (structure below).
   - `room.json` (copied and schema-validated), `preview.png` (rendered with
     `examples/render_example_previews.py`; add a caption entry to `ROOM_CAPTIONS`), and only
     approved, EXIF-stripped photos.
   - Curated small figures (each ≤ ~300 KB): measurement plan, measured vs. predicted bass peaks,
     RT60 measured vs. predicted, ISS-25 per-frequency Δ plot, panel ranking, heatmap.
   - `reproduce.sh`: the exact commands, in order, from photos to recommendation, so anyone can re-run
     it. Use `/usr/bin/python3` or a documented env with `PYTHONPATH=.`, and **absolute paths** for
     `optimize_panels.py` (it crashes on relative `--out-dir`; see ISS-42 prompt).
2. Add a gallery entry in `examples/README.md` (first position, marked "Real room, measured") and
   one link from the top-level `README.md`. Optional: a "Real room" tab on the GitHub Pages demo,
   only if `app/export_static_demo.py` supports it without new code.
3. A test in `tests/` that re-runs the cheap steps (schema validation, zero-budget seat, RT60
   estimate) on the copied `room.json` and checks the published headline numbers within tolerance, so
   the walkthrough cannot silently go stale.
4. Update `research/progress.md` (close ISS-43 → milestone) and `AGENTS.md` (the reproduce command).

## Walkthrough structure (`examples/real_living_room/README.md`)

For each step, give **what the user does, how long it took, what QuietRoom produced, and (where measured)
how it compared with reality**.

1. **The room and the problem.** A short description and photo. The complaint is boomy TV bass at the sofa.
2. **Capture.** The photos taken and the one reference dimension. Show the resulting `room.json` as a
   floorplan and 3D preview. Report geometry accuracy against a tape measure if recorded (ISS-22); if it
   wasn't, say so.
3. **Model.** The mesh, materials and FEM run (time, frequency range 30–150 Hz), plus the Schroeder
   frequency (~199 Hz) and what it means for trust.
4. **Measuring with a phone.** The sweep, where the phone and speaker go (measurement plan), and
   the instrument check from ISS-21: repeatability, plus the TV speaker's roll-off around 115 Hz,
   which limits everything below it.
5. **Did the model get the room right?**
   - Bass mode frequencies (ISS-23): 83.5 vs 83.0 Hz, 99.6 vs 97.0, 130 vs 130, 149 vs 148. ✓
   - Echo time (ISS-26): measured 0.51 s vs predicted 0.61 s (17 %, within ±20 %). Window
     closed → tilted → open drops monotonically, as predicted. ✓
6. **Diagnosis.** The seat's worst bass boom and evenness, plus the ear-height heatmap.
7. **Zero-budget fix: move the seat (ISS-25).** The pre-registered predictions and the measured result
   **as they are**: smoothness improved as predicted (−2.8 vs −2.3 dB sofa, −1.3 vs −2.1 dB dining),
   but **peak bass got louder** (+4.7 / +3.5 dB vs −3.0 / −5.2 dB predicted), which is a fail. Explain
   why in plain words: the noise floor of 4.6 dB between repeated M1 takes, the TV speaker's tilt
   dominating the "peak", and the per-frequency comparison. Include the open question about the sofa
   prediction (re-probe gives −3.9 / −1.1 dB, not −3.0 / −2.3 dB). If ISS-25 has been re-run by the
   time you write this, use the newer result and keep the old one as history.
8. **Panels.** Ranked layouts from `optimization_report.json` and the RT60 / flutter table per
   layout. Give the recommendation (sofa back wall + dining wall: echo 0.62 → 0.41 s, both flutter axes
   fixed, ~7.7 m², ~€460) and explain why it is not the optimizer's #1, which treats the whole ceiling
   (34.6 m², ~€2,070). State that panel predictions have **not** been measured in this room yet.
9. **Scorecard.** One table: every claim QuietRoom made for this room, predicted vs. measured,
   ✓ / ✗ / not yet tested. This is the most important part of the page.
10. **What we learned / what to do differently.** Lock the phone gain, fix the volume, take 3 takes per
    spot, and re-record the reference in the same session.

## Honesty rules
- Every number on the page must come from a file in the repo or a command in `reproduce.sh`.
  Do not round failures into successes and do not leave them out. A visible ✗ with an explanation
  builds more trust than a clean page.
- Separate **pre-registered** results from **post-hoc** analysis explicitly.
- Do not generalise from one room; link ISS-27 (multi-room) as the open question.
- Untested claims (panels, leakage in ISS-42) are labelled "predicted, not yet measured".

## Acceptance criteria
- The privacy gate is done, with the owner's approval recorded in the PR description.
- `reproduce.sh` runs end to end on a clean checkout with the published inputs (FEM steps may be
  skipped with a flag if `deal.II` isn't built) and regenerates the figures.
- The new test passes in `python3 -m unittest discover -s tests -v`.
- A reader with no acoustics background can tell from the scorecard alone what QuietRoom got right,
  what it got wrong, and what is untested.
