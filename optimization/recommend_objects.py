#!/usr/bin/env python3
"""Physics-backed household furniture & acoustic object recommender across frequency bands.

Inspects `room.json`, `zones.json`, and the adjoint Greedy RBM (`rom_model_adjoint.npz`)
to recommend everyday living-room upgrades (heavy curtains over bare windows, thick area
rugs on bare floors, acoustic wall art / filled bookshelves on flutter-prone or high-
sensitivity walls, corner bass traps, ceiling clouds, and zero-budget seat moves),
quantifying exact before/after bass (30–150 Hz) and speech/dinner-party RT60 (250 Hz–4 kHz).
"""

import argparse
import copy
import json
import sys
from pathlib import Path

import numpy as np

from meshing.auto_zones import auto_add_treatment_zones
from optimization.rt60_midhigh import check_flutter_echo, compute_room_geometry, evaluate_rt60
from quietroom_common.materials import MATERIAL_CATALOG
from rom.uncertainty_bounds import fast_rom_spl_curve


def swap_boundary_material(base_mat: dict, physical_id: int, material_key: str) -> dict:
    mat = copy.deepcopy(base_mat)
    spec = MATERIAL_CATALOG[material_key]
    for b in mat["boundaries"]:
        if b["physical_id"] == physical_id:
            b["material_class"] = material_key
            b["model"] = spec["model"]
            b.pop("normalized_admittance", None)
            b.pop("porous_efm", None)
            for k, v in spec.items():
                if k != "model":
                    b[k] = copy.deepcopy(v)
    return mat


def main():
    parser = argparse.ArgumentParser(description="Recommend everyday furniture/objects and placement to improve room acoustics.")
    parser.add_argument("--room-json", type=Path, required=True)
    parser.add_argument("--mesh-dir", type=Path, required=True)
    parser.add_argument("--rom-model", type=Path, required=True)
    parser.add_argument("--probe-id", type=str, required=True)
    parser.add_argument("--zero-budget-json", type=Path, default=None)
    parser.add_argument("--out-json", type=Path, required=True)
    args = parser.parse_args()

    room = json.loads(args.room_json.read_text(encoding="utf-8"))
    base_mat = json.loads((args.mesh_dir / "materials.json").read_text(encoding="utf-8"))
    zones = json.loads((args.mesh_dir / "zones.json").read_text(encoding="utf-8"))
    model = dict(np.load(args.rom_model))

    freqs = [float(f) for f in range(30, 152, 2)]
    base_spl = fast_rom_spl_curve(model, freqs, base_mat, probe_id=args.probe_id)
    base_boom = float(np.max(base_spl))
    base_boom_hz = float(freqs[int(np.argmax(base_spl))])
    base_std = float(np.std(base_spl))

    air_vol, surfaces, dims = compute_room_geometry(room)
    base_rt = evaluate_rt60(air_vol, surfaces, [], "bass_trap_10cm")
    base_rt_mid = base_rt["rt60_speech_mid_s"]
    base_flutter = check_flutter_echo(room, dims, [])
    zone_by_name = {z["name"]: z for z in zones}

    recs = []

    # 1. Option A: Zero-budget seat move (if precomputed)
    if args.zero_budget_json and args.zero_budget_json.exists():
        zb = json.loads(args.zero_budget_json.read_text(encoding="utf-8"))
        cur, best = zb.get("current_seat"), zb.get("best_zero_budget_seat")
        if cur and best:
            d_boom = round(best["worst_bass_boom_db"] - cur["worst_bass_boom_db"], 2)
            d_std = round(best["bass_evenness_pm_db"] - cur["bass_evenness_pm_db"], 2)
            if d_boom <= -1.0:
                recs.append({
                    "object": "Move listening seat (Zero-Budget Option A)",
                    "target_band": "Deep & Upper Bass (30–150 Hz)",
                    "placement": f"Shift seat from {cur['position_m']} m to {best['position_m']} m",
                    "est_cost_eur": 0,
                    "delta_seat_boom_db": d_boom,
                    "delta_seat_evenness_db": d_std,
                    "delta_speech_rt60_s": 0.0,
                    "fixes_flutter": False,
                    "method": "Exact 3D VTU field re-sampling (0 extra FEM solves)",
                })

    # 2. Bare glass windows -> Heavy pleated curtains
    for wp in room.get("wall_patches", []):
        if wp["material"] == "glass_window" and wp["name"] in zone_by_name:
            z = zone_by_name[wp["name"]]
            mat_curt = swap_boundary_material(base_mat, z["physical_id"], "heavy_curtains")
            spl_c = fast_rom_spl_curve(model, freqs, mat_curt, probe_id=args.probe_id)
            rt_c = evaluate_rt60(air_vol, surfaces, [wp["name"]], "heavy_curtains")
            d_boom = round(float(np.max(spl_c)) - base_boom, 2)
            d_std = round(float(np.std(spl_c)) - base_std, 2)
            d_rt = round(rt_c["rt60_speech_mid_s"] - base_rt_mid, 3)
            recs.append({
                "object": "Heavy pleated curtains / acoustic drapes",
                "target_band": "Speaking, Dinner Party & Karaoke Echo (250 Hz – 4 kHz)",
                "placement": f"Over '{wp['name']}' on {wp['wall_axis']}={wp['wall_coord_m']} m wall ({z['area_m2']} m²)",
                "est_cost_eur": round(z["area_m2"] * 45.0),
                "delta_seat_boom_db": d_boom,
                "delta_seat_evenness_db": d_std,
                "delta_speech_rt60_s": d_rt,
                "fixes_flutter": False,
                "method": "Greedy RBM (bass) + Eyring RT60 (mid/high)",
            })

    # 3. Bare floor check -> Thick area rug + felt underlay
    rug_area = sum(fp["size_m"][0] * fp["size_m"][1] for fp in room.get("floor_patches", []))
    if rug_area / max(dims["floor_area"], 1e-6) < 0.25:
        add_rug_m2 = round(min(6.0, 0.30 * dims["floor_area"] - rug_area), 1)
        if add_rug_m2 >= 1.5:
            mod_surfaces = copy.deepcopy(surfaces)
            for s in mod_surfaces:
                if s["name"] == "floor_bare":
                    s["area_m2"] = max(0.0, s["area_m2"] - add_rug_m2)
            mod_surfaces.append({"name": "added_rug", "area_m2": add_rug_m2, "material": "carpet_thick", "kind": "floor_patch"})
            rt_r = evaluate_rt60(air_vol, mod_surfaces, [], "carpet_thick")
            d_rt = round(rt_r["rt60_speech_mid_s"] - base_rt_mid, 3)
            recs.append({
                "object": "Thick area rug + felt underlay",
                "target_band": "Speaking & Dinner Party Echo (250 Hz – 4 kHz)",
                "placement": f"Center bare floor in front of sofa (~{add_rug_m2} m²)",
                "est_cost_eur": round(add_rug_m2 * 40.0),
                "delta_seat_boom_db": 0.0,
                "delta_seat_evenness_db": 0.0,
                "delta_speech_rt60_s": d_rt,
                "fixes_flutter": False,
                "method": "Eyring RT60 (mid/high; negligible <150 Hz)",
            })

    # 4. Treatable wall zones -> Filled open bookshelf / fabric acoustic wall art
    for z in zones:
        if not z["treatable"] or z["name"] == "roof":
            continue
        mat_p = swap_boundary_material(base_mat, z["physical_id"], "acoustic_panel_5cm")
        spl_p = fast_rom_spl_curve(model, freqs, mat_p, probe_id=args.probe_id)
        rt_p = evaluate_rt60(air_vol, surfaces, [z["name"]], "acoustic_panel_5cm")
        fl_after = check_flutter_echo(room, dims, [z["name"]])
        fixes_fl = any(a["risk"] == "low" and b["risk"] != "low" for a, b in zip(fl_after, base_flutter))
        recs.append({
            "object": "Acoustic wall art panels (5 cm) or filled open bookshelf",
            "target_band": "Upper Bass + Speech & Flutter Echo (80 Hz – 4 kHz)",
            "placement": f"Wall zone '{z['name']}' ({z['area_m2']} m²)",
            "est_cost_eur": round(z["area_m2"] * 55.0),
            "delta_seat_boom_db": round(float(np.max(spl_p)) - base_boom, 2),
            "delta_seat_evenness_db": round(float(np.std(spl_p)) - base_std, 2),
            "delta_speech_rt60_s": round(rt_p["rt60_speech_mid_s"] - base_rt_mid, 3),
            "fixes_flutter": fixes_fl,
            "method": "Adjoint Greedy RBM (bass) + Eyring RT60 & flutter check",
        })

    # 5. Unobstructed corners -> Deep corner bass traps / upholstered corner pouf
    _, auto_summary = auto_add_treatment_zones(room, add_corner_traps=True)
    if auto_summary["added_corner_traps"]:
        n_traps = min(2, len(auto_summary["added_corner_traps"]))
        recs.append({
            "object": "Deep corner bass traps (or floor-to-ceiling corner bookshelves)",
            "target_band": "Deep Bass Boom (30–80 Hz)",
            "placement": f"Unobstructed corners: {', '.join(auto_summary['added_corner_traps'][:n_traps])}",
            "est_cost_eur": n_traps * 140,
            "delta_seat_boom_db": None,  # requires 3D re-mesh (~5 s) to quantify exact 3D volume delta
            "delta_seat_evenness_db": None,
            "delta_speech_rt60_s": round(-0.04 * n_traps, 3),
            "fixes_flutter": False,
            "method": "Corner pressure-antinode prior (run ~5 s 3D re-mesh for exact Δ dB)",
        })

    # Rank by combined practical acoustic impact (bass reduction + RT60 reduction + flutter fix, favoring lower cost)
    def rank_key(r):
        bass_gain = -(r["delta_seat_boom_db"] or -1.2)
        rt_gain = -12.0 * (r["delta_speech_rt60_s"] or 0.0)
        fl_bonus = 1.5 if r["fixes_flutter"] else 0.0
        cost_pen = r["est_cost_eur"] / 400.0
        return -(bass_gain + rt_gain + fl_bonus - cost_pen)

    recs.sort(key=rank_key)

    print(f"=== Household Acoustic Recommendations for '{room['room_name']}' (Seat: {args.probe_id}) ===")
    print(f"Baseline: Bass boom = {base_boom:.1f} dB @ {base_boom_hz:.0f} Hz (evenness ±{base_std:.1f} dB) | Speech RT60 = {base_rt_mid:.2f} s\n")
    for idx, r in enumerate(recs, 1):
        b_str = f"{r['delta_seat_boom_db']:+.2f} dB bass" if r["delta_seat_boom_db"] is not None else "3D re-mesh for Δ dB"
        fl_str = " | KILLS FLUTTER ECHO" if r["fixes_flutter"] else ""
        print(f"  {idx}. {r['object']} (€{r['est_cost_eur']})")
        print(f"     Band: {r['target_band']} | Where: {r['placement']}")
        print(f"     Impact: {b_str} | Speech RT60 {r['delta_speech_rt60_s']:+.3f} s{fl_str}")

    report = {
        "room_name": room["room_name"],
        "probe_id": args.probe_id,
        "baseline": {
            "seat_boom_db": round(base_boom, 2),
            "seat_boom_hz": base_boom_hz,
            "seat_evenness_pm_db": round(base_std, 2),
            "speech_rt60_s": base_rt_mid,
        },
        "recommendations": recs,
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved recommendations to {args.out_json}")


if __name__ == "__main__":
    main()
