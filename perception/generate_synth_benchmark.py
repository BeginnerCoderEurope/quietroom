#!/usr/bin/env python3
"""ISS-11: Synthetic 24-room sloped-roof & furnished VLM perception benchmark pack.

Public indoor RGB-D datasets (ScanNet++, ARKitScenes, ZInD) overwhelmingly assume
flat horizontal ceilings. This generator creates 24 schema-validated rooms across
flat, shed, and gable roofs (with carpets, windows, curtains, doors, and 3D sofas),
renders 2 multi-view 3D perspective PNGs per room, and provides an evaluation harness
to score VLM predictions against ground truth.
"""

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np

from perception.validate_room import validate_room
from quietroom_common.geometry import roof_height_at


def render_room_views(room: dict, out_dir: Path):
    """Render 2 interior/cutaway 3D perspective PNGs of `room.json`."""
    pts = room["footprint_m"]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    bbox = (xmin, xmax, ymin, ymax)
    h_max = room["roof"]["height_m"] if room["roof"]["type"] == "flat" else room["roof"]["ridge_height_m"]

    def make_box_faces(ox, oy, oz, sx, sy, sz):
        x0, x1 = ox, ox + sx
        y0, y1 = oy, oy + sy
        z0, z1 = oz, oz + sz
        return [
            [[x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]],
            [[x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1]],
            [[x0, y1, z0], [x1, y1, z0], [x1, y1, z1], [x0, y1, z1]],
            [[x0, y0, z0], [x0, y1, z0], [x0, y1, z1], [x0, y0, z1]],
            [[x1, y0, z0], [x1, y1, z0], [x1, y1, z1], [x1, y0, z1]],
        ]

    for v_idx, (elev, azim) in enumerate([(22, -55), (18, 125)], 1):
        fig = plt.figure(figsize=(6.4, 4.8))
        ax = fig.add_subplot(111, projection="3d")

        # Floor
        floor_poly = [[[p[0], p[1], 0.0] for p in pts]]
        ax.add_collection3d(Poly3DCollection(floor_poly, facecolors="#d6b88d", edgecolors="#6b4f2c", alpha=0.85))

        # Back/side wireframe walls up to roof
        n = len(pts)
        wall_faces = []
        for i in range(n):
            p0, p1 = pts[i], pts[(i + 1) % n]
            z0 = roof_height_at(p0[0], p0[1], room, bbox)
            z1 = roof_height_at(p1[0], p1[1], room, bbox)
            wall_faces.append([[p0[0], p0[1], 0.0], [p1[0], p1[1], 0.0], [p1[0], p1[1], z1], [p0[0], p0[1], z0]])
        wall_col = "#e5e7eb" if room.get("default_materials", {}).get("walls") == "painted_gypsum" else "#cbd5e1"
        ax.add_collection3d(Poly3DCollection(wall_faces, facecolors=wall_col, edgecolors="#475569", alpha=0.22))

        # Roof wireframe ridge/eaves
        rtype = room["roof"]["type"]
        if rtype == "gable":
            ymid = 0.5 * (ymin + ymax)
            hr = room["roof"]["ridge_height_m"]
            he = room["roof"]["eaves_height_m"]
            roof_faces = [
                [[xmin, ymin, he], [xmax, ymin, he], [xmax, ymid, hr], [xmin, ymid, hr]],
                [[xmin, ymid, hr], [xmax, ymid, hr], [xmax, ymax, he], [xmin, ymax, he]],
            ]
        elif rtype == "shed":
            hr = room["roof"]["ridge_height_m"]
            he = room["roof"]["eaves_height_m"]
            roof_faces = [[[xmin, ymin, he], [xmax, ymin, he], [xmax, ymax, hr], [xmin, ymax, hr]]]
        else:
            hh = room["roof"]["height_m"]
            roof_faces = [[[xmin, ymin, hh], [xmax, ymin, hh], [xmax, ymax, hh], [xmin, ymax, hh]]]
        ax.add_collection3d(Poly3DCollection(roof_faces, facecolors="#c29b70", edgecolors="#7c4a1d", alpha=0.18))

        # Carpets / rugs
        for fp in room.get("floor_patches", []):
            ox, oy = fp["origin_m"]
            sx, sy = fp["size_m"]
            rug = [[[ox, oy, 0.01], [ox + sx, oy, 0.01], [ox + sx, oy + sy, 0.01], [ox, oy + sy, 0.01]]]
            ax.add_collection3d(Poly3DCollection(rug, facecolors="#7c3aed", edgecolors="#4c1d95", alpha=0.65))

        # Wall patches (windows, curtains, doors)
        for wp in room.get("wall_patches", []):
            axis, wc = wp["wall_axis"], wp["wall_coord_m"]
            u0, z0, w, h = wp["u_origin_m"], wp["z_origin_m"], wp["width_m"], wp["height_m"]
            if axis == "x":
                quad = [[[wc, u0, z0], [wc, u0 + w, z0], [wc, u0 + w, z0 + h], [wc, u0, z0 + h]]]
            else:
                quad = [[[u0, wc, z0], [u0 + w, wc, z0], [u0 + w, wc, z0 + h], [u0, wc, z0 + h]]]
            col = {"glass_window": "#38bdf8", "heavy_curtains": "#be123c", "wood_door": "#92400e"}.get(wp["material"], "#64748b")
            ax.add_collection3d(Poly3DCollection(quad, facecolors=col, edgecolors="#1e293b", alpha=0.75))

        # Furniture
        for furn in room.get("furniture", []):
            ox, oy, oz = furn["origin_m"]
            sx, sy, sz = furn["size_m"]
            ax.add_collection3d(Poly3DCollection(make_box_faces(ox, oy, oz, sx, sy, sz), facecolors="#0f766e", edgecolors="#134e4a", alpha=0.85))

        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)
        ax.set_zlim(0, h_max + 0.2)
        ax.set_xlabel("x (m)")
        ax.set_ylabel("y (m)")
        ax.set_zlabel("z (m)")
        ax.view_init(elev=elev, azim=azim)
        ax.set_title(f"{room['room_name']} ({rtype} roof, Lx={xmax-xmin:.1f}m)", fontsize=10)
        fig.savefig(out_dir / f"view_{v_idx}.png", dpi=110, bbox_inches="tight")
        plt.close(fig)


def evaluate_prediction(pred: dict, gt: dict) -> dict:
    """Score a VLM-extracted room.json against ground truth."""
    errors, _ = validate_room(pred)
    gt_xs = [p[0] for p in gt["footprint_m"]]
    gt_ys = [p[1] for p in gt["footprint_m"]]
    pr_xs = [p[0] for p in pred["footprint_m"]]
    pr_ys = [p[1] for p in pred["footprint_m"]]

    lx_err_pct = abs((max(pr_xs) - min(pr_xs)) - (max(gt_xs) - min(gt_xs))) / max(max(gt_xs) - min(gt_xs), 1e-6) * 100.0
    ly_err_pct = abs((max(pr_ys) - min(pr_ys)) - (max(gt_ys) - min(gt_ys))) / max(max(gt_ys) - min(gt_ys), 1e-6) * 100.0
    roof_match = pred["roof"]["type"] == gt["roof"]["type"]
    mat_matches = sum(
        1 for k in ("floor", "walls", "roof")
        if pred.get("default_materials", {}).get(k) == gt.get("default_materials", {}).get(k)
    )
    return {
        "schema_valid": len(errors) == 0,
        "lx_error_pct": round(lx_err_pct, 2),
        "ly_error_pct": round(ly_err_pct, 2),
        "roof_type_correct": roof_match,
        "material_accuracy": round(mat_matches / 3.0, 3),
    }


def main():
    parser = argparse.ArgumentParser(description="Generate 24-room synthetic sloped-roof perception benchmark pack.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=BASE / "data/01_inputs/synth_perception_pack",
    )
    parser.add_argument("--n-rooms", type=int, default=24)
    parser.add_argument("--seed", type=int, default=123)
    args = parser.parse_args()

    rng = np.random.default_rng(args.seed)
    roof_types = ["flat", "shed", "gable"]
    wall_mats = ["painted_gypsum", "brick_concrete"]
    window_mats = ["glass_window", "heavy_curtains"]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    valid_count = 0

    for idx in range(args.n_rooms):
        rtype = roof_types[idx % 3]
        lx = round(float(rng.uniform(4.2, 6.8)), 2)
        ly = round(float(rng.uniform(3.4, 5.2)), 2)
        wmat = wall_mats[idx % 2]
        win_mat = window_mats[(idx // 3) % 2]
        rname = f"synth_{idx+1:02d}_{rtype}"

        if rtype == "flat":
            roof = {"type": "flat", "height_m": round(float(rng.uniform(2.4, 3.1)), 2)}
            h_eaves = roof["height_m"]
        else:
            he = round(float(rng.uniform(2.0, 2.4)), 2)
            hr = round(he + float(rng.uniform(0.7, 1.4)), 2)
            roof = {"type": rtype, "eaves_height_m": he, "ridge_height_m": hr, "slope_axis": "y"}
            h_eaves = he

        # Place rug in front half, sofa in back half (guaranteed non-overlapping)
        rug_w = round(min(2.2, lx * 0.40), 2)
        rug_d = round(min(2.0, ly * 0.50), 2)
        sofa_x = round(lx - 1.35, 2)
        sofa_y = round(0.5 * (ly - min(2.0, ly * 0.50)), 2)
        sofa_l = round(min(2.0, ly * 0.50), 2)

        win_h = round(min(1.2, h_eaves - 0.95), 2)
        door_h = round(min(1.95, h_eaves - 0.10), 2)

        room = {
            "room_name": rname,
            "mesh_element_size_m": 0.35,
            "footprint_m": [[0.0, 0.0], [lx, 0.0], [lx, ly], [0.0, ly]],
            "default_materials": {
                "floor": "hardwood_floor",
                "walls": wmat,
                "roof": "timber_roof" if rtype != "flat" else "painted_gypsum",
            },
            "wall_construction": "brick_concrete" if wmat == "brick_concrete" else "drywall",
            "roof": roof,
            "floor_patches": [
                {"name": "area_rug", "material": "carpet_thick", "origin_m": [0.8, round(0.5 * (ly - rug_d), 2)], "size_m": [rug_w, rug_d]}
            ],
            "wall_patches": [
                {
                    "name": "main_window",
                    "material": win_mat,
                    "wall_axis": "x",
                    "wall_coord_m": 0.0,
                    "u_origin_m": round(0.5 * (ly - 1.6), 2),
                    "z_origin_m": 0.75,
                    "width_m": 1.6,
                    "height_m": win_h,
                    "treatable": False,
                },
                {
                    "name": "entry_door",
                    "material": "wood_door",
                    "wall_axis": "y",
                    "wall_coord_m": 0.0,
                    "u_origin_m": 0.35,
                    "z_origin_m": 0.0,
                    "width_m": 0.85,
                    "height_m": door_h,
                    "treatable": False,
                },
            ],
            "furniture": [
                {"name": "main_sofa", "material": "upholstered_sofa", "origin_m": [sofa_x, sofa_y, 0.0], "size_m": [0.90, sofa_l, 0.85]}
            ],
            "sources": [{"id": "speaker_1", "position_m": [0.55, round(ly - 0.55, 2), 0.5], "volume_velocity_m3_s": 0.001, "gaussian_sigma_m": 0.2}],
            "probes": [{"id": "seat_1", "position_m": [round(sofa_x - 0.25, 2), round(0.5 * ly, 2), 1.15]}],
        }

        errs, _ = validate_room(room)
        if errs:
            raise RuntimeError(f"Synthetic room {rname} failed validation: {errs}")
        valid_count += 1

        rdir = args.out_dir / rname
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "room_gt.json").write_text(json.dumps(room, indent=2) + "\n", encoding="utf-8")
        render_room_views(room, rdir)

        manifest.append({
            "room_name": rname,
            "roof_type": rtype,
            "wall_material": wmat,
            "window_material": win_mat,
            "ref_length_m": lx,
            "gt_json": str(rdir / "room_gt.json"),
            "views": [str(rdir / "view_1.png"), str(rdir / "view_2.png")],
        })

    (args.out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Generated & validated {valid_count}/{args.n_rooms} synthetic rooms ({args.n_rooms * 2} rendered views) in {args.out_dir}")


if __name__ == "__main__":
    main()
