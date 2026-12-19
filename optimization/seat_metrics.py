#!/usr/bin/env python3
"""ISS-14: Seat-based headline dB metrics combining bass FEM/ROM + mid/high Eyring RT60.

Replaces uncalibrated 0-100 comfort scores with transparent, physically grounded
metrics at the user's listening seat (`probe_id`):
  - Worst bass boom at your seat (dB @ Hz)
  - Bass evenness (± dB std across 30–150 Hz)
  - Speech / dinner-party RT60 (s, 500–2k Hz Eyring)
  - Exact Before -> After deltas
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from optimization.rt60_midhigh import compute_room_geometry, evaluate_rt60
from rom.uncertainty_bounds import fast_rom_spl_curve


def compute_seat_headline(
    model: dict,
    freqs: list[float],
    materials: dict,
    probe_id: str,
    room: dict | None = None,
    treated_names: list[str] | None = None,
    panel_material: str = "bass_trap_10cm",
) -> dict:
    spl = fast_rom_spl_curve(model, freqs, materials, probe_id=probe_id)
    peak_idx = int(np.argmax(spl))
    boom_db = float(spl[peak_idx])
    boom_hz = float(freqs[peak_idx])
    evenness_pm = float(np.std(spl))
    mean_db = float(np.mean(spl))

    out = {
        "probe_id": probe_id,
        "band_hz": [freqs[0], freqs[-1]],
        "worst_bass_boom_db": round(boom_db, 2),
        "worst_bass_boom_hz": round(boom_hz, 1),
        "bass_evenness_pm_db": round(evenness_pm, 2),
        "mean_seat_spl_db": round(mean_db, 2),
    }

    if room is not None:
        air_vol, surfaces, _ = compute_room_geometry(room)
        rt = evaluate_rt60(air_vol, surfaces, treated_names or [], panel_material)
        out["speech_rt60_s"] = rt["rt60_speech_mid_s"]
        out["schroeder_crossover_hz"] = rt["schroeder_crossover_hz"]
    return out


def main():
    parser = argparse.ArgumentParser(description="Compute seat-based headline dB metrics (Before vs After).")
    parser.add_argument("--rom-model", type=Path, required=True)
    parser.add_argument("--base-materials", type=Path, required=True)
    parser.add_argument("--treated-materials", type=Path, default=None)
    parser.add_argument("--room-json", type=Path, default=None)
    parser.add_argument("--treated-zones", nargs="*", default=[])
    parser.add_argument("--probe-id", type=str, required=True)
    parser.add_argument("--f-min", type=float, default=30.0)
    parser.add_argument("--f-max", type=float, default=150.0)
    parser.add_argument("--f-step", type=float, default=1.0)
    parser.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args()

    model = dict(np.load(args.rom_model))
    base_mat = json.loads(args.base_materials.read_text(encoding="utf-8"))
    room = json.loads(args.room_json.read_text(encoding="utf-8")) if args.room_json else None
    freqs = [round(args.f_min + i * args.f_step, 6)
             for i in range(int(round((args.f_max - args.f_min) / args.f_step)) + 1)]

    before = compute_seat_headline(model, freqs, base_mat, args.probe_id, room=room, treated_names=[])
    report = {"before": before}

    print(f"=== Seat Headline Metrics at '{args.probe_id}' ({args.f_min:.0f}–{args.f_max:.0f} Hz) ===")
    print(f"  BEFORE: Worst bass boom = {before['worst_bass_boom_db']:.1f} dB @ {before['worst_bass_boom_hz']:.0f} Hz | "
          f"Evenness = ±{before['bass_evenness_pm_db']:.1f} dB" +
          (f" | Speech RT60 = {before['speech_rt60_s']:.2f} s" if "speech_rt60_s" in before else ""))

    if args.treated_materials:
        tr_mat = json.loads(args.treated_materials.read_text(encoding="utf-8"))
        after = compute_seat_headline(model, freqs, tr_mat, args.probe_id, room=room, treated_names=args.treated_zones)
        delta = {
            "delta_boom_db": round(after["worst_bass_boom_db"] - before["worst_bass_boom_db"], 2),
            "delta_evenness_db": round(after["bass_evenness_pm_db"] - before["bass_evenness_pm_db"], 2),
        }
        if "speech_rt60_s" in before and "speech_rt60_s" in after:
            delta["delta_speech_rt60_s"] = round(after["speech_rt60_s"] - before["speech_rt60_s"], 3)
        report["after"] = after
        report["delta"] = delta
        print(f"  AFTER:  Worst bass boom = {after['worst_bass_boom_db']:.1f} dB @ {after['worst_bass_boom_hz']:.0f} Hz "
              f"({delta['delta_boom_db']:+.1f} dB) | Evenness = ±{after['bass_evenness_pm_db']:.1f} dB "
              f"({delta['delta_evenness_db']:+.1f} dB)" +
              (f" | Speech RT60 = {after['speech_rt60_s']:.2f} s ({delta['delta_speech_rt60_s']:+.2f} s)"
               if "delta_speech_rt60_s" in delta else ""))

    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"  Saved seat metrics to {args.out_json}")


if __name__ == "__main__":
    main()
