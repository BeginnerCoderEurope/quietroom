# Prompt — ISS-42: Predict and minimize sound leaking out through open windows and doors

You are working in the **QuietRoom** repository. Read `AGENTS.md` first and follow it, especially:
probabilistic AI stays in `perception/`, deterministic physics in `meshing/`, `solver/` and `rom/`,
and **`schemas/` is updated first** whenever a cross-tier format changes.

## Motivation

QuietRoom currently optimizes for the listener only: lower bass boom at the seat, a smoother
response and a shorter echo. Users also ask the opposite question: **"How do I keep my music, TV or
voice from bothering the neighbours or the rest of the house when the window or door is open?"**
That is a common, concrete complaint: the window is open in summer, a door to the hallway or
bedroom is left open, or someone is working from home while others sleep.

The physics needed for this is mostly already in the repo, but nothing measures it per surface or
optimizes it:

- Treatment changes leakage. Absorbers lower the energy in the room, which lowers the pressure on the
  opening and so the power that escapes. Where the panels go matters, because some layouts quiet the
  modes that load the opening more than others.
- Below roughly 200 Hz (the Schroeder frequency), bass leaks through openings and travels far.
  Neighbours mostly hear the bass, and that is the band where QuietRoom's FEM is strongest.
- This would be a feature no consumer room-acoustics tool offers, and it reuses validated parts:
  a window that radiates out when open was validated in ISS-26, where the measured RT60 dropped
  monotonically from closed to tilted to open.

## What exists today (verify each before relying on it)

| Piece | Where | State |
| --- | --- | --- |
| Open/tilted window boundary that radiates to exterior half-space | `schemas/materials.schema.json` (`radiation_aperture`), `schemas/material_catalog.json` (`tilted_window`, `open_window`), `solver/` (search `radiation_aperture`), `rom/pod_galerkin.py::evaluate_admittance` | Works for windows |
| Power out through window, P_j = Re(β_j)/(2ρ₀c₀) · Re(aᴴ B_r,j a) | `app/server.py` `simulate_rom` (~L556–630): `energy_leaked_pct`, `radiated_lw_db`, `outdoor_spl_5m_db/10m_db` | **Single frequency only**, window only, lives in the web backend rather than a reusable module |
| Closed window | same place | Hard-coded 1e-3 (−30 dB) transmission factor, not modelled |
| Door | `room.json` `wall_patches` (`material: wood_door`) → fixed `normalized_admittance` | **No open/closed state**; never counted as leakage |
| Panel optimizer | `optimization/optimize_panels.py` | Objective = seat peak + flatness + domain peak + cost. **No leakage term.** |
| Statistical RT60 above Schroeder | `optimization/rt60_midhigh.py` | Already knows `window_state` |
| Per-boundary reduced operators `Br_{id}` | `rom/*.npz` (e.g. `data/05_rom/my_living_room_greedy/`, IDs incl. 30 window, 31 door) | Available |

## Scope

### 1. Aperture states for doors as well as windows (schema first)
- Add a per-aperture **state** (`closed | tilted | open`) that applies to **any** window or door
  wall patch, chosen by ID/name, not by the hard-coded `"window" in name` match. Update
  `schemas/room.schema.json`, `schemas/materials.schema.json` and `material_catalog.json` (add
  e.g. `open_door`, sized from the patch), then `meshing/` (Physical IDs unchanged), `solver/`
  and `rom/`.
- **Door physics:** an open interior door leads into a coupled space (a hallway), not free field.
  Implement **phase 1** as a `radiation_aperture` into a half-space and label it clearly as an
  **upper bound on leakage**. Write down **phase 2** (a coupled hallway volume, or an impedance
  tuned to it) as a follow-up issue; do not build it now unless phase 1 is done and tested.
- Closed apertures: replace the bare `1e-3` with a catalog value (sound reduction index per
  octave, with a source comment) and keep it out of the FEM; it is a transmission estimate,
  not a radiation boundary.

### 2. A reusable leakage metric across the band (in `rom/` or `optimization/`, not `app/`)
- Move the boundary-power calculation out of `app/server.py` into a pure function, e.g.
  `aperture_leakage(model, materials, freqs, aperture_ids) -> per-aperture, per-frequency W`,
  and have the server call it.
- Report for each aperture and in total: radiated sound power level L_W (dB re 1 pW) per frequency,
  the band power sum, the peak frequency, % of absorbed power leaked, and the free-field level at
  5 m and 10 m. **Default band 30–150 Hz**, configurable.
- Add an **above-Schroeder estimate** (125 Hz–4 kHz octaves) built on `rt60_midhigh.py`, using the
  diffuse-field level from Eyring and W_out = (p²/4ρ₀c₀)·S_open·τ. Label it "Estimate" in the same
  way the RT60 estimate is labelled.
- Optional, behind a flag: A-weighted totals. Report unweighted as the default, because A-weighting
  hides the bass that actually reaches neighbours.

### 3. Optimizer support
- `optimize_panels.py`: add `--objective {seat,leakage,combined}`, `--apertures <names|ids>`,
  `--aperture-state open|tilted` and `--w-leak`. `leakage` minimizes the band-summed radiated
  power through the chosen apertures. `combined` adds it, normalized, to the existing score with
  weight `--w-leak`. Report leakage for every ranked layout even in `seat` mode.
- Final verification: re-run the winner in `deal.II` (existing step) and also compute leakage from the
  full-order field, so ROM-vs-FEM error is reported for leakage as well as for seat SPL.
- **Out of scope:** moving the speaker. The ROM right-hand side `qr` is built for a fixed source,
  so moving it needs new solves. Note it as a follow-up.

### 4. Surfaces
- Web Studio: the aperture-state toggle covers doors as well as windows, with a leakage card showing
  the band curve and not just one frequency. Expose `--case` on `app/server.py`; it is currently
  hard-coded to `living_room_gable`.
- Fix while you are in `optimize_panels.py`: relative `--out-dir` paths get doubled when writing
  `winning_simulation.json`'s materials path, and the deal.II verification step then crashes.
  Absolute paths work around it.

## Acceptance criteria
1. **Tests** (`python3 -m unittest discover -s tests -v`), extending `tests/test_app_api.py`
   and `tests/test_physics_solver.py`:
   - leakage is ordered open > tilted > closed for **both** a window and a door;
   - adding absorbing panels never increases band-summed leakage for an open aperture (check
     on the shoebox fixture);
   - the boundary-power sum matches the source's input power within 5 % for a lossy test case
     (energy balance: input power = absorbed + radiated);
   - leakage from the ROM is within 0.5 dB of deal.II on the verification frequencies.
2. Running `optimize_panels.py --objective leakage --apertures alcove_window_3pane --aperture-state open`
   on `my_living_room` produces a ranked report with per-layout leakage and a deal.II-verified
   winner.
3. `AGENTS.md` (commands), `research/progress.md` (new `ISS-42` row plus milestone) and
   `research/benchmarks/validation-log.md` (new planned test, see below) are updated.

## Real-world validation to plan (do not claim accuracy before it passes)
Add a planned test: phone **outside** the open window (or in the hallway, door open) at a fixed
1 m distance, with the same sweep and speaker volume, for 2–3 panel conditions (none,
duvet/mattress proxy, best layout). Pre-register the predicted Δ L_W per condition in a file
**before** recording, as for ISS-25. Pass: correct sign of Δ above the noise floor, |error| ≤ 2 dB.
Lessons from ISS-25 that apply here: lock phone gain (turn AGC off), keep the speaker volume fixed,
record three repeats per condition, and compare **per-frequency Δ against the reference
condition** so the speaker and phone response cancels. The raw band peak is dominated by the
speaker's roll-off below about 115 Hz.

## Honesty constraints
- Never describe the result as "soundproofing". Leakage through closed walls and floors (flanking,
  structure-borne sound) is **not modelled**, and the UI must say so.
- Label door results as an upper bound until phase 2 exists.
- Expect modest effects. Panels reduce leakage roughly as they reduce room energy, typically a few dB.
  Do not tune the model to promise more.
