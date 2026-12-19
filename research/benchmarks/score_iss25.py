#!/usr/bin/env python3
"""ISS-25 / ISS-46: Reproducible scoring script for pre-registered real-room seat-move tests.

Scores 48 kHz mono WAV sweep recordings against the pre-registered protocol in
`research/benchmarks/iss25_my_living_room_preregistration.md`:
  - Farina deconvolution (1.5 s IR)
  - Energy-averaged 10 Hz bins centered on 80, 90, ..., 150 Hz
  - Peak bass boom (max bin level) & smoothness (std across 8 bins) vs. M1 reference repeats
"""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy.io import wavfile

from research.benchmarks.smartphone_measure import farinas_deconvolve

BINS_HZ = [80.0, 90.0, 100.0, 110.0, 120.0, 130.0, 140.0, 150.0]


def load_wav_mono(path: Path) -> tuple[int, np.ndarray]:
    fs, rec = wavfile.read(path)
    if rec.ndim > 1:
        rec = rec.mean(axis=1)
    if np.issubdtype(rec.dtype, np.integer):
        scale = float(np.iinfo(rec.dtype).max)
        rec = rec.astype(np.float64) / scale
    else:
        rec = rec.astype(np.float64)
    return int(fs), rec


def score_recording(wav_path: Path, inv_filter: np.ndarray, half_bw_hz: float = 5.0) -> dict:
    fs, rec = load_wav_mono(wav_path)
    ir = farinas_deconvolve(rec, inv_filter, fs=fs, ir_duration_s=1.5)
    freqs = np.fft.rfftfreq(len(ir), d=1.0 / fs)
    power = np.abs(np.fft.rfft(ir)) ** 2

    bin_db = []
    for fc in BINS_HZ:
        mask = (freqs >= fc - half_bw_hz) & (freqs < fc + half_bw_hz)
        mean_p = float(np.mean(power[mask])) if np.any(mask) else 1e-24
        bin_db.append(10.0 * np.log10(max(mean_p, 1e-24)))

    arr = np.asarray(bin_db, dtype=np.float64)
    return {
        "file": wav_path.name,
        "bins_hz": BINS_HZ,
        "bin_db": [round(float(x), 3) for x in arr],
        "peak_db": round(float(np.max(arr)), 3),
        "smoothness_std_db": round(float(np.std(arr)), 3),
        "peak_over_median_db": round(float(np.max(arr) - np.median(arr)), 3),
    }


def main():
    parser = argparse.ArgumentParser(description="Score pre-registered ISS-25 real-room seat-move WAVs.")
    parser.add_argument("--wav-dir", type=Path, required=True, help="Directory with 48 kHz WAVs (M1-1..3, M_Bestsofa, M4_best_room)")
    parser.add_argument("--inv-filter", type=Path, required=True, help="Path to quietroom_inv_filter.npy")
    parser.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args()

    inv = np.load(args.inv_filter)
    ref_files = sorted(args.wav_dir.glob("M1-*.wav"))
    if not ref_files:
        raise FileNotFoundError(f"No reference M1-*.wav files found in {args.wav_dir}")

    refs = [score_recording(p, inv) for p in ref_files]
    ref_peak_mean = float(np.mean([r["peak_db"] for r in refs]))
    ref_std_mean = float(np.mean([r["smoothness_std_db"] for r in refs]))
    ref_pom_mean = float(np.mean([r["peak_over_median_db"] for r in refs]))
    noise_peak = float(np.ptp([r["peak_db"] for r in refs]))
    noise_std = float(np.ptp([r["smoothness_std_db"] for r in refs]))

    candidates = []
    for cand_name in ("M_Bestsofa.wav", "M4_best_room.wav"):
        p = args.wav_dir / cand_name
        if not p.exists():
            continue
        sc = score_recording(p, inv)
        sc["delta_peak_db"] = round(sc["peak_db"] - ref_peak_mean, 3)
        sc["delta_smoothness_db"] = round(sc["smoothness_std_db"] - ref_std_mean, 3)
        sc["delta_peak_over_median_db"] = round(sc["peak_over_median_db"] - ref_pom_mean, 3)
        candidates.append(sc)

    report = {
        "reference_m1": {
            "n_takes": len(refs),
            "mean_peak_db": round(ref_peak_mean, 3),
            "mean_smoothness_std_db": round(ref_std_mean, 3),
            "noise_floor_peak_spread_db": round(noise_peak, 3),
            "noise_floor_std_spread_db": round(noise_std, 3),
            "takes": refs,
        },
        "candidates": candidates,
    }
    print(json.dumps(report, indent=2))
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
