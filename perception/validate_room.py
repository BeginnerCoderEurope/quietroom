#!/usr/bin/env python3
"""ISS-03: Schema & geometric sanity validator for QuietRoom `room.json` files.

Validates `room.json` (produced by Tier 1 VLM perception or hand-authored) before
handing it to `meshing/build_room.py` so malformed polygons, overlapping patches,
roof-piercing furniture, or sources/probes inside furniture never crash Gmsh or deal.II.
"""

import argparse
import json
import sys
from pathlib import Path

try:
    import jsonschema
except ImportError:
    jsonschema = None

from quietroom_common.geometry import (
    boxes_overlap_2d,
    boxes_overlap_3d,
    point_in_polygon,
    polygon_signed_area,
    roof_height_at,
    segments_intersect,
)
from quietroom_common.materials import MATERIAL_CATALOG

BASE = Path(__file__).resolve().parents[1]
_ROOM_SCHEMA = json.loads((BASE / "schemas/room.schema.json").read_text(encoding="utf-8"))


def validate_room(room: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    # 0. Formal JSON Schema validation against schemas/room.schema.json (ISS-31)
    if jsonschema is not None:
        validator_cls = jsonschema.validators.validator_for(_ROOM_SCHEMA)
        validator = validator_cls(_ROOM_SCHEMA)
        for err in sorted(validator.iter_errors(room), key=lambda e: list(e.path)):
            loc = ".".join(str(p) for p in err.path) or "<root>"
            errors.append(f"Schema violation at {loc}: {err.message}")

    # 1. Required top-level keys
    for key in ("room_name", "footprint_m", "roof"):
        if key not in room:
            errors.append(f"Missing required field '{key}'.")
    if any(k not in room for k in ("room_name", "footprint_m", "roof")):
        return errors, warnings

    # 2. Floor polygon sanity
    pts = room["footprint_m"]
    if not isinstance(pts, list) or len(pts) < 3:
        errors.append("footprint_m must be a list of at least 3 [x, y] vertices.")
        return errors, warnings

    area = polygon_signed_area(pts)
    if abs(area) < 0.25:
        errors.append(f"footprint_m area ({area:.3f} m^2) is degenerate or too small.")
    elif area < 0:
        warnings.append("footprint_m is clockwise; CCW winding is recommended.")

    n = len(pts)
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if segments_intersect(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]):
                errors.append(f"footprint_m self-intersects between edges {i} and {j}.")

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    bbox = (min(xs), max(xs), min(ys), max(ys))
    xmin, xmax, ymin, ymax = bbox

    # 3. Roof checks
    roof = room["roof"]
    rtype = roof.get("type")
    if rtype not in ("flat", "shed", "gable"):
        errors.append(f"Invalid roof.type '{rtype}' (expected flat, shed, or gable).")
    elif rtype == "flat":
        if roof.get("height_m", 0) <= 0:
            errors.append("roof.height_m must be > 0 for flat roof.")
    else:
        he = roof.get("eaves_height_m", 0)
        hr = roof.get("ridge_height_m", 0)
        if he <= 0 or hr <= he:
            errors.append(f"Invalid roof heights: eaves={he}, ridge={hr} (need 0 < eaves < ridge).")

    # 4. Mesh size sanity
    h_mesh = room.get("mesh_element_size_m", 0.35)
    if h_mesh <= 0:
        errors.append("mesh_element_size_m must be > 0.")
    elif h_mesh > 0.40:
        warnings.append(f"mesh_element_size_m={h_mesh} m is coarse (supports < {343.0/(6*h_mesh):.0f} Hz at 6 elem/lambda).")

    # 5. Default materials check
    for surf, mat in room.get("default_materials", {}).items():
        if mat not in MATERIAL_CATALOG:
            warnings.append(f"default_materials.{surf}='{mat}' not in MATERIAL_CATALOG (will fall back to painted_gypsum).")

    # 6. Furniture checks
    furn_boxes_3d = []
    furn_floor_boxes = []
    for item in room.get("furniture", []):
        name = item["name"]
        ox, oy, oz = item["origin_m"]
        sx, sy, sz = item["size_m"]
        if sx <= 0 or sy <= 0 or sz <= 0 or oz < 0:
            errors.append(f"Furniture '{name}' has non-positive size or negative z origin.")
            continue
        if item.get("material") not in MATERIAL_CATALOG:
            warnings.append(f"Furniture '{name}' material '{item.get('material')}' not in MATERIAL_CATALOG.")

        for cx in (ox, ox + sx):
            for cy in (oy, oy + sy):
                if not point_in_polygon(cx, cy, pts):
                    errors.append(f"Furniture '{name}' corner ({cx:.2f}, {cy:.2f}) lies outside room footprint.")
                elif not errors:
                    z_roof = roof_height_at(cx, cy, room, bbox)
                    if oz + sz >= z_roof - 0.05:
                        errors.append(
                            f"Furniture '{name}' top z={oz+sz:.2f} m pierces or touches roof ({z_roof:.2f} m) at ({cx:.2f}, {cy:.2f})."
                        )
        box3 = (ox, oy, oz, ox + sx, oy + sy, oz + sz)
        for prev_name, prev_box in furn_boxes_3d:
            if boxes_overlap_3d(box3, prev_box):
                errors.append(f"Furniture '{name}' overlaps with '{prev_name}'.")
        furn_boxes_3d.append((name, box3))
        if oz <= 1e-3:
            furn_floor_boxes.append((name, (ox, oy, ox + sx, oy + sy)))

    # 7. Floor patches (carpets/rugs)
    floor_boxes = []
    for patch in room.get("floor_patches", []):
        name = patch["name"]
        ox, oy = patch["origin_m"]
        sx, sy = patch["size_m"]
        if sx <= 0 or sy <= 0:
            errors.append(f"Floor patch '{name}' must have positive size.")
            continue
        if patch.get("material") not in MATERIAL_CATALOG:
            warnings.append(f"Floor patch '{name}' material '{patch.get('material')}' not in MATERIAL_CATALOG.")
        for cx in (ox, ox + sx):
            for cy in (oy, oy + sy):
                if not point_in_polygon(cx, cy, pts):
                    errors.append(f"Floor patch '{name}' corner ({cx:.2f}, {cy:.2f}) lies outside room footprint.")
        box2 = (ox, oy, ox + sx, oy + sy)
        for prev_name, prev_box in floor_boxes:
            if boxes_overlap_2d(box2, prev_box):
                errors.append(f"Floor patch '{name}' overlaps with floor patch '{prev_name}'.")
        for fname, fbox in furn_floor_boxes:
            if boxes_overlap_2d(box2, fbox):
                errors.append(f"Floor patch '{name}' overlaps floor-resting furniture '{fname}' (split or adjust rug bounds).")
        floor_boxes.append((name, box2))

    # 8. Wall patches (windows, doors, candidate panels)
    wall_boxes = []
    for wp in room.get("wall_patches", []):
        name = wp["name"]
        axis = wp["wall_axis"]
        wc = wp["wall_coord_m"]
        u0, z0 = wp["u_origin_m"], wp["z_origin_m"]
        w, h = wp["width_m"], wp["height_m"]
        if wp.get("material") not in MATERIAL_CATALOG:
            warnings.append(f"Wall patch '{name}' material '{wp.get('material')}' not in MATERIAL_CATALOG.")
        if axis == "x":
            if abs(wc - xmin) > 1e-3 and abs(wc - xmax) > 1e-3:
                errors.append(f"Wall patch '{name}' wall_coord_m={wc} does not lie on x={xmin} or x={xmax}.")
            if u0 < ymin - 1e-3 or u0 + w > ymax + 1e-3:
                errors.append(f"Wall patch '{name}' horizontal span [{u0}, {u0+w}] exceeds wall y=[{ymin}, {ymax}].")
            for u_chk in (u0, u0 + w):
                z_roof = roof_height_at(wc, u_chk, room, bbox)
                if z0 + h > z_roof + 1e-3:
                    errors.append(f"Wall patch '{name}' top z={z0+h:.2f} m exceeds roof height ({z_roof:.2f} m) at y={u_chk:.2f}.")
        else:
            if abs(wc - ymin) > 1e-3 and abs(wc - ymax) > 1e-3:
                errors.append(f"Wall patch '{name}' wall_coord_m={wc} does not lie on y={ymin} or y={ymax}.")
            if u0 < xmin - 1e-3 or u0 + w > xmax + 1e-3:
                errors.append(f"Wall patch '{name}' horizontal span [{u0}, {u0+w}] exceeds wall x=[{xmin}, {xmax}].")
            for u_chk in (u0, u0 + w):
                z_roof = roof_height_at(u_chk, wc, room, bbox)
                if z0 + h > z_roof + 1e-3:
                    errors.append(f"Wall patch '{name}' top z={z0+h:.2f} m exceeds roof height ({z_roof:.2f} m) at x={u_chk:.2f}.")

        wkey = (axis, round(wc, 4))
        wbox = (u0, z0, u0 + w, z0 + h)
        for prev_name, prev_key, prev_box in wall_boxes:
            if prev_key == wkey and boxes_overlap_2d(wbox, prev_box):
                errors.append(f"Wall patch '{name}' overlaps with '{prev_name}' on wall {axis}={wc}.")
        wall_boxes.append((name, wkey, wbox))

    # 9. Sources & probes must lie strictly inside air volume (not inside furniture!)
    for group_name in ("sources", "probes"):
        for item in room.get(group_name, []):
            pid = item.get("id", "unnamed")
            px, py, pz = item["position_m"]
            if not point_in_polygon(px, py, pts):
                errors.append(f"{group_name[:-1].title()} '{pid}' at ({px}, {py}, {pz}) lies outside room footprint.")
                continue
            z_roof = roof_height_at(px, py, room, bbox)
            if pz <= 0.02 or pz >= z_roof - 0.02:
                errors.append(f"{group_name[:-1].title()} '{pid}' z={pz} m is outside vertical air bounds (0, {z_roof:.2f}).")
            for fname, fb in furn_boxes_3d:
                if fb[0] <= px <= fb[3] and fb[1] <= py <= fb[4] and fb[2] <= pz <= fb[5]:
                    errors.append(f"{group_name[:-1].title()} '{pid}' lies inside furniture '{fname}'.")

    return errors, warnings


def main():
    parser = argparse.ArgumentParser(description="Validate QuietRoom room.json before meshing.")
    parser.add_argument("room_json", type=Path)
    args = parser.parse_args()

    room = json.loads(args.room_json.read_text(encoding="utf-8"))
    errors, warnings = validate_room(room)

    for w in warnings:
        print(f"WARNING: {w}")
    for e in errors:
        print(f"ERROR:   {e}")

    if errors:
        print(f"\nFAILED: {len(errors)} error(s), {len(warnings)} warning(s) in {args.room_json}")
        sys.exit(1)
    print(f"PASSED: {args.room_json} is valid ({len(warnings)} warning(s)).")


if __name__ == "__main__":
    main()
