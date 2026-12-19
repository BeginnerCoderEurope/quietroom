#!/usr/bin/env python3
"""ISS-15: Auto-generate candidate acoustic panel zones & corner bass traps from any room.json.

Takes a bare `room.json` (footprint, roof, carpets, windows/doors, furniture — NO
hand-authored panel patches), automatically places:
  1. Treatable upper-wall broadband panel zones on unobstructed wall segments
     (respecting windows, doors, and sloped roof eaves), and
  2. Corner bass-trap volumes (0.45 m x 0.45 m floor-to-eaves porous columns)
     in unobstructed room corners,
validates the result with `perception/validate_room.py`, and writes an enriched
`room_zoned.json` ready for `meshing/build_room.py`.
"""

import argparse
import copy
import json
import sys
from pathlib import Path

from perception.validate_room import validate_room
from quietroom_common.geometry import boxes_overlap_2d, roof_height_at


def auto_add_treatment_zones(
    room: dict,
    add_corner_traps: bool = True,
    trap_size_m: float = 0.45,
    panel_height_m: float = 1.0,
    panel_z0_m: float = 0.95,
    margin_m: float = 0.35,
) -> tuple[dict, dict]:
    out = copy.deepcopy(room)
    pts = out["footprint_m"]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    bbox = (xmin, xmax, ymin, ymax)

    existing_wpatches = list(out.get("wall_patches", []))
    existing_furn = list(out.get("furniture", []))
    existing_rugs = list(out.get("floor_patches", []))
    sources = out.get("sources", [])
    probes = out.get("probes", [])

    # 1. Auto-place treatable wall panel zones on the 4 bounding walls (avoiding windows/doors & eaves)
    wall_defs = [
        ("auto_panel_x0", "x", xmin, ymin, ymax),
        ("auto_panel_x1", "x", xmax, ymin, ymax),
        ("auto_panel_y0", "y", ymin, xmin, xmax),
        ("auto_panel_y1", "y", ymax, xmin, xmax),
    ]
    added_panels = []
    for name, axis, wc, u_min, u_max in wall_defs:
        # Find occupied intervals on this wall in [z0, z0 + panel_height]
        occupied = []
        for wp in existing_wpatches:
            if wp["wall_axis"] == axis and abs(wp["wall_coord_m"] - wc) < 1e-3:
                occupied.append((wp["u_origin_m"] - 0.15, wp["u_origin_m"] + wp["width_m"] + 0.15))
        occupied.sort()

        # Find largest free horizontal span on this wall
        free_spans = []
        cur = u_min + margin_m
        for a, b in occupied:
            if a > cur:
                free_spans.append((cur, min(a, u_max - margin_m)))
            cur = max(cur, b)
        if cur < u_max - margin_m:
            free_spans.append((cur, u_max - margin_m))

        best_span = max(free_spans, key=lambda ab: ab[1] - ab[0], default=(0.0, 0.0))
        width = round(best_span[1] - best_span[0], 2)
        if width < 1.2:
            continue

        u0 = round(best_span[0], 2)
        # Clamp top elevation safely below roof height at both ends of the panel
        if axis == "x":
            z_roof_min = min(roof_height_at(wc, u0, out, bbox), roof_height_at(wc, u0 + width, out, bbox))
        else:
            z_roof_min = min(roof_height_at(u0, wc, out, bbox), roof_height_at(u0 + width, wc, out, bbox))

        h = round(min(panel_height_m, z_roof_min - panel_z0_m - 0.15), 2)
        if h < 0.6:
            continue

        patch = {
            "name": name,
            "material": "painted_gypsum",
            "wall_axis": axis,
            "wall_coord_m": wc,
            "u_origin_m": u0,
            "z_origin_m": panel_z0_m,
            "width_m": width,
            "height_m": h,
            "treatable": True,
        }
        existing_wpatches.append(patch)
        added_panels.append(patch)

    out["wall_patches"] = existing_wpatches

    # 2. Auto-place corner bass-trap columns in unobstructed corners
    added_traps = []
    if add_corner_traps:
        corners = [
            ("bass_trap_c00", xmin + 0.02, ymin + 0.02),
            ("bass_trap_c10", xmax - trap_size_m - 0.02, ymin + 0.02),
            ("bass_trap_c11", xmax - trap_size_m - 0.02, ymax - trap_size_m - 0.02),
            ("bass_trap_c01", xmin + 0.02, ymax - trap_size_m - 0.02),
        ]
        for cname, ox, oy in corners:
            cbox = (ox, oy, ox + trap_size_m, oy + trap_size_m)
            # Skip if overlapping furniture, rug, or too close to a source/probe or door
            conflict = False
            for f in existing_furn:
                fx, fy, _ = f["origin_m"]
                fsx, fsy, _ = f["size_m"]
                if boxes_overlap_2d(cbox, (fx - 0.1, fy - 0.1, fx + fsx + 0.1, fy + fsy + 0.1)):
                    conflict = True
            for r in existing_rugs:
                rx, ry = r["origin_m"]
                rsx, rsy = r["size_m"]
                if boxes_overlap_2d(cbox, (rx, ry, rx + rsx, ry + rsy)):
                    conflict = True
            for pt_item in sources + probes:
                px, py, _ = pt_item["position_m"]
                if ox - 0.25 <= px <= ox + trap_size_m + 0.25 and oy - 0.25 <= py <= oy + trap_size_m + 0.25:
                    conflict = True
            for wp in existing_wpatches:
                if wp["z_origin_m"] < 0.3:  # floor-level door
                    if wp["wall_axis"] == "y" and abs(wp["wall_coord_m"] - (ymin if oy < ymin + 1 else ymax)) < 0.1:
                        if wp["u_origin_m"] - 0.15 < ox + trap_size_m and ox < wp["u_origin_m"] + wp["width_m"] + 0.15:
                            conflict = True
                    elif wp["wall_axis"] == "x" and abs(wp["wall_coord_m"] - (xmin if ox < xmin + 1 else xmax)) < 0.1:
                        if wp["u_origin_m"] - 0.15 < oy + trap_size_m and oy < wp["u_origin_m"] + wp["width_m"] + 0.15:
                            conflict = True
            if conflict:
                continue

            z_roof = min(
                roof_height_at(cx, cy, out, bbox)
                for cx in (ox, ox + trap_size_m)
                for cy in (oy, oy + trap_size_m)
            )
            trap_h = round(min(2.0, z_roof - 0.15), 2)
            if trap_h < 1.0:
                continue
            trap = {
                "name": cname,
                "material": "bass_trap_10cm",
                "origin_m": [round(ox, 3), round(oy, 3), 0.0],
                "size_m": [trap_size_m, trap_size_m, trap_h],
            }
            existing_furn.append(trap)
            added_traps.append(trap)
        out["furniture"] = existing_furn

    summary = {
        "added_wall_panels": [p["name"] for p in added_panels],
        "added_corner_traps": [t["name"] for t in added_traps],
    }
    return out, summary


def main():
    parser = argparse.ArgumentParser(description="Auto-generate treatment zones & corner bass traps from room.json.")
    parser.add_argument("--room-json", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--no-corner-traps", action="store_true")
    args = parser.parse_args()

    room = json.loads(args.room_json.read_text(encoding="utf-8"))
    zoned, summary = auto_add_treatment_zones(room, add_corner_traps=not args.no_corner_traps)
    errors, warnings = validate_room(zoned)
    if errors:
        for e in errors:
            print(f"ERROR: {e}")
        sys.exit(1)

    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(zoned, indent=2) + "\n", encoding="utf-8")
    print(f"Auto-generated treatment zones -> {args.out_json}")
    print(f"  Wall panel zones ({len(summary['added_wall_panels'])}): {summary['added_wall_panels']}")
    print(f"  Corner bass traps ({len(summary['added_corner_traps'])}): {summary['added_corner_traps']}")
    print(f"  Validation: PASSED ({len(warnings)} warning(s))")


if __name__ == "__main__":
    main()
