#!/usr/bin/env python3
"""ISS-13: Mid/High-Frequency (125 Hz – 4 kHz) Sabine/Eyring RT60, Flutter-Echo & Pain-Point Router.

Complements the low-frequency (20–200 Hz) deal.II Helmholtz FEM + Greedy RBM engine
by modeling diffuse reverberation (speaking clarity, dinner-party echo, karaoke vocals)
directly from `room.json` surface areas and octave-band absorption coefficients.
"""

import argparse
import json
import math
from pathlib import Path

from quietroom_common.materials import ABSORPTION_CATALOG, OCTAVE_BANDS_HZ

# Pain-point routing map (honest frequency scope per ISS-13)
PAIN_POINT_ROUTING = {
    "deep_bass": {
        "label": "Deep bass boom (30–80 Hz)",
        "engine": "dealii_fem_rom",
        "band_hz": [30, 80],
        "note": "Wave-based 3D Helmholtz FEM + Greedy RBM (standing-wave modal regime).",
    },
    "upper_bass": {
        "label": "Upper bass / male voice warmth (80–150 Hz)",
        "engine": "dealii_fem_rom",
        "band_hz": [80, 150],
        "note": "Wave-based 3D Helmholtz FEM + Greedy RBM (sparse sweep calibration recommended >80 Hz).",
    },
    "speaking_clarity": {
        "label": "Speaking & dialogue clarity (250 Hz – 4 kHz)",
        "engine": "eyring_rt60_flutter",
        "band_hz": [250, 4000],
        "target_rt60_s": 0.45,
        "note": "Statistical Eyring/Sabine octave-band RT60 + parallel-wall flutter check.",
    },
    "dinner_party": {
        "label": "Dinner party / chatter echo (250 Hz – 4 kHz)",
        "engine": "eyring_rt60_flutter",
        "band_hz": [250, 4000],
        "target_rt60_s": 0.50,
        "note": "Diffuse reverberant buildup controlled by total broadband absorption area.",
    },
    "karaoke_music": {
        "label": "Karaoke & living-room music (hybrid 30 Hz – 4 kHz)",
        "engine": "hybrid_fem_plus_eyring",
        "band_hz": [30, 4000],
        "target_rt60_s": 0.45,
        "note": "Bass (30–150 Hz) via deal.II FEM/ROM + vocal echo (250 Hz – 4 kHz) via Eyring RT60.",
    },
}


def compute_room_geometry(room: dict) -> tuple[float, list[dict], dict]:
    """Compute exact air volume (m^3) and per-surface areas/materials from room.json."""
    pts = room["footprint_m"]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    lx = max(xs) - min(xs)
    ly = max(ys) - min(ys)

    # Shoelace floor area
    floor_area = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        floor_area += x1 * y2 - x2 * y1
    floor_area = abs(0.5 * floor_area)

    roof = room["roof"]
    rtype = roof["type"]
    if rtype == "flat":
        h_avg = roof["height_m"]
        roof_area = floor_area
        wall_area_total = 2.0 * (lx + ly) * h_avg
    elif rtype == "gable":
        he, hr = roof["eaves_height_m"], roof["ridge_height_m"]
        h_avg = 0.5 * (he + hr)
        axis = roof.get("slope_axis", "y")
        span = ly if axis == "y" else lx
        run = lx if axis == "y" else ly
        slope_len = math.hypot(0.5 * span, hr - he)
        roof_area = 2.0 * slope_len * run
        # Two eaves walls + two gable-end walls
        wall_area_total = 2.0 * run * he + 2.0 * span * h_avg
    else:  # shed
        he, hr = roof["eaves_height_m"], roof["ridge_height_m"]
        h_avg = 0.5 * (he + hr)
        axis = roof.get("slope_axis", "y")
        span = ly if axis == "y" else lx
        run = lx if axis == "y" else ly
        slope_len = math.hypot(span, hr - he)
        roof_area = slope_len * run
        wall_area_total = run * (he + hr) + 2.0 * span * h_avg

    air_vol = floor_area * h_avg
    defaults = room.get("default_materials", {})

    surfaces = []
    # Floor patches (carpets/rugs)
    used_floor = 0.0
    for fp in room.get("floor_patches", []):
        area = fp["size_m"][0] * fp["size_m"][1]
        used_floor += area
        surfaces.append({"name": fp["name"], "area_m2": area, "material": fp["material"], "kind": "floor_patch"})

    # Furniture (subtract volume and floor footprint; add exposed 5 faces)
    for furn in room.get("furniture", []):
        sx, sy, sz = furn["size_m"]
        air_vol -= sx * sy * sz
        if furn["origin_m"][2] <= 1e-3:
            used_floor += sx * sy
        exposed = sx * sy + 2.0 * (sx + sy) * sz
        surfaces.append({"name": furn["name"], "area_m2": exposed, "material": furn["material"], "kind": "furniture"})

    surfaces.append({
        "name": "floor_bare",
        "area_m2": max(0.0, floor_area - used_floor),
        "material": defaults.get("floor", "hardwood_floor"),
        "kind": "floor",
    })

    # Wall patches (windows, doors, candidate panels)
    used_wall = 0.0
    for wp in room.get("wall_patches", []):
        area = wp["width_m"] * wp["height_m"]
        used_wall += area
        surfaces.append({
            "name": wp["name"],
            "area_m2": area,
            "material": wp["material"],
            "kind": "wall_patch",
            "wall_axis": wp["wall_axis"],
            "wall_coord_m": wp["wall_coord_m"],
        })

    surfaces.append({
        "name": "walls",
        "area_m2": max(0.0, wall_area_total - used_wall),
        "material": defaults.get("walls", "painted_gypsum"),
        "kind": "walls",
    })
    surfaces.append({
        "name": "roof",
        "area_m2": roof_area,
        "material": defaults.get("roof", "timber_roof"),
        "kind": "roof",
    })

    dims = {"lx": lx, "ly": ly, "h_avg": h_avg, "floor_area": floor_area, "total_surface_area": sum(s["area_m2"] for s in surfaces)}
    return air_vol, surfaces, dims


def evaluate_rt60(
    air_vol: float,
    surfaces: list[dict],
    treated_names: list[str],
    panel_material: str,
    window_state: str = "closed",
) -> dict:
    s_total = sum(s["area_m2"] for s in surfaces)
    sabine = {}
    eyring = {}
    alpha_bar = {}
    win_mat_override = {"tilted": "tilted_window", "open": "open_window"}.get(window_state)

    for b_idx, f_hz in enumerate(OCTAVE_BANDS_HZ):
        equiv_area = 0.0
        for s in surfaces:
            mat = panel_material if s["name"] in treated_names else s["material"]
            if mat == "glass_window" and win_mat_override:
                mat = win_mat_override
            alpha = ABSORPTION_CATALOG.get(mat, ABSORPTION_CATALOG["painted_gypsum"])[b_idx]
            equiv_area += s["area_m2"] * alpha
        a_mean = min(0.99, equiv_area / max(s_total, 1e-6))
        alpha_bar[str(f_hz)] = round(a_mean, 4)
        sabine[str(f_hz)] = round(0.161 * air_vol / max(equiv_area, 1e-6), 3)
        eyring[str(f_hz)] = round(0.161 * air_vol / max(-s_total * math.log(1.0 - a_mean), 1e-6), 3)

    rt60_mid = round((eyring["500"] + eyring["1000"] + eyring["2000"]) / 3.0, 3)
    schroeder_hz = round(2000.0 * math.sqrt(rt60_mid / max(air_vol, 1e-6)), 1)
    return {
        "sabine_rt60_s": sabine,
        "eyring_rt60_s": eyring,
        "mean_alpha": alpha_bar,
        "rt60_speech_mid_s": rt60_mid,
        "schroeder_crossover_hz": schroeder_hz,
    }


def check_flutter_echo(room: dict, dims: dict, treated_names: list[str]) -> list[dict]:
    """Rule-based parallel-wall flutter-echo check (opposing hard walls spaced > 2.5 m)."""
    findings = []
    wall_mat = room.get("default_materials", {}).get("walls", "painted_gypsum")
    wall_alpha_mid = sum(ABSORPTION_CATALOG.get(wall_mat, ABSORPTION_CATALOG["painted_gypsum"])[2:5]) / 3.0

    # Check which walls have treated acoustic panels
    treated_axes = {"x": set(), "y": set()}
    for wp in room.get("wall_patches", []):
        if wp["name"] in treated_names:
            treated_axes[wp["wall_axis"]].add(round(wp["wall_coord_m"], 2))

    for axis, span in [("x", dims["lx"]), ("y", dims["ly"])]:
        if span >= 2.5 and wall_alpha_mid < 0.15 and len(treated_axes[axis]) == 0:
            findings.append({
                "axis": axis,
                "spacing_m": round(span, 2),
                "risk": "moderate_to_high",
                "reason": f"Opposing parallel {axis}-walls ({span:.1f} m apart) are bare reflective surfaces (alpha_mid={wall_alpha_mid:.2f}). Add broadband absorption on at least one wall.",
            })
        elif span >= 2.5:
            findings.append({
                "axis": axis,
                "spacing_m": round(span, 2),
                "risk": "low",
                "reason": f"At least one {axis}-wall carries broadband absorption ({len(treated_axes[axis])} treated surface(s)).",
            })
    return findings


def main():
    parser = argparse.ArgumentParser(description="Compute octave-band Sabine/Eyring RT60 and flutter-echo check.")
    parser.add_argument("--room-json", type=Path, required=True)
    parser.add_argument("--treated", nargs="*", default=[], help="Surface/zone names treated with acoustic panels")
    parser.add_argument("--panel-material", type=str, default="bass_trap_10cm")
    parser.add_argument("--out-json", type=Path, default=None)
    args = parser.parse_args()

    room = json.loads(args.room_json.read_text(encoding="utf-8"))
    air_vol, surfaces, dims = compute_room_geometry(room)

    base = evaluate_rt60(air_vol, surfaces, [], args.panel_material)
    base_flutter = check_flutter_echo(room, dims, [])

    result = {
        "room_name": room["room_name"],
        "air_volume_m3": round(air_vol, 2),
        "total_surface_area_m2": round(dims["total_surface_area"], 2),
        "pain_point_routing": PAIN_POINT_ROUTING,
        "untreated": {**base, "flutter_echo": base_flutter},
    }

    print(f"Room: {room['room_name']} | Air Vol = {air_vol:.2f} m^3 | Surface Area = {dims['total_surface_area']:.1f} m^2")
    print(f"Schroeder crossover: ~{base['schroeder_crossover_hz']:.0f} Hz (FEM/ROM below, Eyring RT60 above)")
    print(f"\nUntreated Eyring RT60 (125–4000 Hz): {base['eyring_rt60_s']}")
    print(f"  Speech/Dinner-Party RT60 (500–2k Hz avg): {base['rt60_speech_mid_s']:.3f} s (DIN 18041 living-room target: 0.40–0.55 s)")
    for fl in base_flutter:
        print(f"  Flutter check ({fl['axis']}-axis, {fl['spacing_m']} m): {fl['risk'].upper()}")

    if args.treated:
        tr = evaluate_rt60(air_vol, surfaces, args.treated, args.panel_material)
        tr_flutter = check_flutter_echo(room, dims, args.treated)
        delta_s = round(tr["rt60_speech_mid_s"] - base["rt60_speech_mid_s"], 3)
        pct_drop = round(-100.0 * delta_s / max(base["rt60_speech_mid_s"], 1e-6), 1)
        result["treated"] = {
            "zones": args.treated,
            "panel_material": args.panel_material,
            **tr,
            "delta_rt60_speech_mid_s": delta_s,
            "speech_rt60_reduction_pct": pct_drop,
            "flutter_echo": tr_flutter,
        }
        print(f"\nTreated ({' + '.join(args.treated)}, {args.panel_material}):")
        print(f"  Eyring RT60 (125–4000 Hz): {tr['eyring_rt60_s']}")
        print(f"  Speech/Dinner-Party RT60:  {tr['rt60_speech_mid_s']:.3f} s ({delta_s:+.3f} s / -{pct_drop:.1f}%)")
        for fl in tr_flutter:
            print(f"  Flutter check ({fl['axis']}-axis, {fl['spacing_m']} m): {fl['risk'].upper()}")

    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(f"\nSaved report to {args.out_json}")


if __name__ == "__main__":
    main()
