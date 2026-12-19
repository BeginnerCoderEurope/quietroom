# ISS-25 — Seat-move predictions, `my_living_room`

## Timeline (honest record)

| Event | Time (CET, 2026-12-19) |
| --- | --- |
| Predictions produced by the zero-budget seat search (shown in chat) | before 13:50 |
| Recordings `M_Bestsofa.m4a`, `M4_best_room.m4a` landed in `data/01_inputs/my_living_room/` | 13:50:55 |
| This file written (no new recording analyzed yet) | 13:52 |

The predictions were set before the recordings were made. They were written to this file
after the recordings arrived but before any of them was deconvolved or looked at. Values
are copied exactly as first reported; nothing was retuned.

## Source of predictions

- Model: deal.II FEM fields `data/04_fem_results/my_living_room/field_*.vtu`
  (30–150 Hz, 10 Hz steps), re-sampled at ear height by `optimization/zero_budget.py` logic.
- Source: `tv_speaker_left` at [1.65, 3.15, 0.85] m.
- Reference seat: `M1_sofa_seat` [1.60, 1.25, 1.12] m.

## Metrics (as defined in `optimization/zero_budget.py`)

- **Peak bass boom** = max over band frequencies of SPL (dB).
- **Bass smoothness** = standard deviation of SPL across band frequencies (±dB).
- Δ = candidate − M1 (negative = better).
- Scoring band: **80–150 Hz** (the TV speaker's usable band; cutoff ≈ 115 Hz per ISS-21,
  below 80 Hz the phone/speaker SNR is poor).

## Predictions

| Seat | Position (x, y, z) m | Recording | Δ peak boom | Δ smoothness |
| --- | --- | --- | --- | --- |
| `M_best_sofa` (chaise corner) | [2.50, 0.75, 1.15] | `M_Bestsofa.m4a` | **−3.0 dB** | **−2.3 dB** (±5.4 → ±3.0) |
| `M_best_room` (dining table, cabinet end) | [5.25, 1.75, 1.15] | `M4_best_room.m4a` | **−5.2 dB** | **−2.1 dB** (±5.4 → ±3.2) |
| `M1_duvet` (absorber proxy) | [1.60, 1.25, 1.12] | not recorded | — | — |

## Pass criteria (Test 21)

- Correct sign of Δ wherever the measured |Δ| exceeds the noise floor
  (noise floor = spread of the three M1 repeat takes `M1-1/2/3`).
- |measured Δ − predicted Δ| ≤ 1.5 dB.

## Measurement scoring method (fixed before analysis)

1. `m4a` → 48 kHz mono wav (ffmpeg), Farina deconvolution with
   `data/01_inputs/smartphone_sweep/quietroom_inv_filter.npy` (1.5 s IR).
2. Magnitude spectrum; energy-average in 10 Hz bins centred on 80, 90, …, 150 Hz
   (matching the FEM frequency grid).
3. Peak = max bin level, smoothness = std across the 8 bins.
4. M1 reference = mean over `M1-1`, `M1-2`, `M1-3`; noise floor = their spread.
5. Absolute levels assume the same speaker volume and phone gain for all takes;
   any phone auto-gain shows up as a level offset and affects only the peak Δ,
   not the smoothness Δ.

---

## Results (scored 2026-12-19, after this file was written)

Scoring script: `/tmp/claude-1000/s/222229010263/scratchpad/score_iss25.py` (method as above, 10 Hz bins).

M1 reference (mean of 3 takes): peak −26.3 dB rel. @ 130 Hz, smoothness ±8.8 dB.
**Noise floor** (spread across M1 takes): peak 4.6 dB, smoothness 1.1 dB, per-bin 2.9–7.1 dB.

| Seat | Δ peak meas / pred | Verdict | Δ smoothness meas / pred | Verdict |
| --- | --- | --- | --- | --- |
| `M_best_sofa` | **+4.7** / −3.0 dB | ✗ wrong sign (just above 4.6 dB noise floor) | **−2.8** / −2.3 dB | ✓ sign, err 0.5 dB |
| `M_best_room` | **+3.5** / −5.2 dB | ✗ wrong sign (inside noise floor) | **−1.3** / −2.1 dB | ✓ sign, err 0.8 dB (near noise floor) |

**Overall: FAIL on peak bass boom, PASS on smoothness.**

### Caveats found during scoring
- In both new takes the measured "peak" is the 150 Hz band edge, while M1's is at 130 Hz.
  All measured curves rise 20+ dB from 80 → 150 Hz (TV speaker roll-off, ISS-21 cutoff
  ≈ 115 Hz). The FEM source is flat, so the peak metric on raw phone data mostly tracks the
  speaker and phone response, not the room. Smoothness has the same tilt in it.
- The M1 repeat takes differ by up to 4.6 dB in overall level. Speaker volume or phone gain
  was probably not held constant, which limits every absolute-level Δ.
- Re-probing the FEM fields gives Δ peak −3.9 / Δ std −1.1 dB for the sofa seat
  (pre-registered −3.0 / −2.3), and −5.4 / −2.2 for the room seat (pre-registered −5.2 / −2.1).
  The sofa number differs from what was reported and the cause is not known yet. The scoring
  above uses the pre-registered values.

### Exploratory (post-hoc, not pre-registered): per-bin Δ vs M1
Comparing each bin with M1 cancels the speaker and phone response.
- Sofa: measured mean Δ +6.0 dB vs FEM −1.2 dB; shape r = 0.31, shape RMSE 4.9 dB.
- Room: measured mean Δ +0.3 dB vs FEM −5.1 dB; shape r = 0.63, shape RMSE 5.3 dB.
- FEM predicts deep nulls (−10 to −16 dB at 90 and 130 Hz) that the measurements do not show.

### Next run
Lock speaker volume and phone gain (use a recorder app with AGC off), take 3 sweeps per spot,
and repeat M1 in the same session as the candidate seats.
