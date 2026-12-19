#!/usr/bin/env python3
"""General 3D room mesher driven by `schemas/room.schema.json`.

Supports arbitrary 2D floor polygons, flat/shed/gable roofs, 2D imprinted floor
patches (carpets/rugs), and 3D subtracted volumetric furniture (sofas, beds,
bookshelves). Outputs a watertight Gmsh v2.2 tetrahedral `.msh`, `materials.json`,
and `simulation.json` ready for `deal.II` and `rom/`.
"""

import argparse
import json
import subprocess
from pathlib import Path


from quietroom_common.materials import MATERIAL_CATALOG
from quietroom_common.paths import to_relative_path


def resolve_material(material_name: str, physical_id: int, surface_name: str) -> dict:
    spec = MATERIAL_CATALOG.get(material_name, MATERIAL_CATALOG["painted_gypsum"])
    entry = {
        "physical_id": physical_id,
        "name": surface_name,
        "material_class": material_name,
        "model": spec["model"],
    }
    for k, v in spec.items():
        if k != "model":
            entry[k] = v
    return entry


def build_geo(room: dict) -> tuple[str, list[dict]]:
    pts = room["footprint_m"]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)

    roof = room["roof"]
    rtype = roof["type"]
    if rtype == "flat":
        h_eaves = roof["height_m"]
        h_ridge = roof["height_m"]
    else:
        h_eaves = roof["eaves_height_m"]
        h_ridge = roof["ridge_height_m"]
    slope_axis = roof.get("slope_axis", "y")
    h_mesh = room.get("mesh_element_size_m", 0.35)

    lines = [
        f'// QuietRoom general 3D room: {room["room_name"]}',
        'SetFactory("OpenCASCADE");',
        "",
        "// 1. Base 2D floor polygon extruded to max height",
    ]
    n_pts = len(pts)
    for i, (x, y) in enumerate(pts, 1):
        lines.append(f"Point({i}) = {{{x}, {y}, 0}};")
    for i in range(1, n_pts + 1):
        nxt = (i % n_pts) + 1
        lines.append(f"Line({i}) = {{{i}, {nxt}}};")
    loop_ids = ", ".join(str(i) for i in range(1, n_pts + 1))
    lines += [
        f"Curve Loop(1) = {{{loop_ids}}};",
        "Plane Surface(1) = {1};",
        f"ext[] = Extrude {{0, 0, {h_ridge + (0.5 if rtype != 'flat' else 0.0)}}} {{ Surface{{1}}; }};",
        "room_vol = ext[1];",
        "",
    ]

    # 2. Subtract roof slope wedges for shed or gable roofs
    cut_vols = []
    next_id = 100
    pad = 1.0
    z_top = h_ridge + 1.5
    if rtype == "gable":
        if slope_axis == "y":
            ymid = 0.5 * (ymin + ymax)
            dx = (xmax - xmin) + 2 * pad
            # Extrapolate exact slope to ymin-pad and ymax+pad so eaves height is exact at ymin/ymax
            slope = (h_ridge - h_eaves) / max(ymid - ymin, 1e-6)
            h_ext = h_eaves - slope * pad
            lines += [
                "// 2. Gable roof cutting quads (slope along y, exact eaves at ymin/ymax)",
                f"Point({next_id})   = {{{xmin - pad}, {ymin - pad}, {h_ext}}};",
                f"Point({next_id+1}) = {{{xmin - pad}, {ymid},       {h_ridge}}};",
                f"Point({next_id+2}) = {{{xmin - pad}, {ymid},       {z_top}}};",
                f"Point({next_id+3}) = {{{xmin - pad}, {ymin - pad}, {z_top}}};",
                f"Line({next_id})   = {{{next_id}, {next_id+1}}};",
                f"Line({next_id+1}) = {{{next_id+1}, {next_id+2}}};",
                f"Line({next_id+2}) = {{{next_id+2}, {next_id+3}}};",
                f"Line({next_id+3}) = {{{next_id+3}, {next_id}}};",
                f"Curve Loop({next_id}) = {{{next_id}, {next_id+1}, {next_id+2}, {next_id+3}}};",
                f"Plane Surface({next_id}) = {{{next_id}}};",
                f"w1[] = Extrude {{{dx}, 0, 0}} {{ Surface{{{next_id}}}; }};",
            ]
            cut_vols.append("w1[1]")
            next_id += 50
            lines += [
                f"Point({next_id})   = {{{xmin - pad}, {ymid},       {h_ridge}}};",
                f"Point({next_id+1}) = {{{xmin - pad}, {ymax + pad}, {h_ext}}};",
                f"Point({next_id+2}) = {{{xmin - pad}, {ymax + pad}, {z_top}}};",
                f"Point({next_id+3}) = {{{xmin - pad}, {ymid},       {z_top}}};",
                f"Line({next_id})   = {{{next_id}, {next_id+1}}};",
                f"Line({next_id+1}) = {{{next_id+1}, {next_id+2}}};",
                f"Line({next_id+2}) = {{{next_id+2}, {next_id+3}}};",
                f"Line({next_id+3}) = {{{next_id+3}, {next_id}}};",
                f"Curve Loop({next_id}) = {{{next_id}, {next_id+1}, {next_id+2}, {next_id+3}}};",
                f"Plane Surface({next_id}) = {{{next_id}}};",
                f"w2[] = Extrude {{{dx}, 0, 0}} {{ Surface{{{next_id}}}; }};",
            ]
            cut_vols.append("w2[1]")
            next_id += 10
        else:
            xmid = 0.5 * (xmin + xmax)
            dy = (ymax - ymin) + 2 * pad
            slope = (h_ridge - h_eaves) / max(xmid - xmin, 1e-6)
            h_ext = h_eaves - slope * pad
            lines += [
                "// 2. Gable roof cutting quads (slope along x, exact eaves at xmin/xmax)",
                f"Point({next_id})   = {{{xmin - pad}, {ymin - pad}, {h_ext}}};",
                f"Point({next_id+1}) = {{{xmid},       {ymin - pad}, {h_ridge}}};",
                f"Point({next_id+2}) = {{{xmid},       {ymin - pad}, {z_top}}};",
                f"Point({next_id+3}) = {{{xmin - pad}, {ymin - pad}, {z_top}}};",
                f"Line({next_id})   = {{{next_id}, {next_id+1}}};",
                f"Line({next_id+1}) = {{{next_id+1}, {next_id+2}}};",
                f"Line({next_id+2}) = {{{next_id+2}, {next_id+3}}};",
                f"Line({next_id+3}) = {{{next_id+3}, {next_id}}};",
                f"Curve Loop({next_id}) = {{{next_id}, {next_id+1}, {next_id+2}, {next_id+3}}};",
                f"Plane Surface({next_id}) = {{{next_id}}};",
                f"w1[] = Extrude {{0, {dy}, 0}} {{ Surface{{{next_id}}}; }};",
            ]
            cut_vols.append("w1[1]")
            next_id += 50
            lines += [
                f"Point({next_id})   = {{{xmid},       {ymin - pad}, {h_ridge}}};",
                f"Point({next_id+1}) = {{{xmax + pad}, {ymin - pad}, {h_ext}}};",
                f"Point({next_id+2}) = {{{xmax + pad}, {ymin - pad}, {z_top}}};",
                f"Point({next_id+3}) = {{{xmid},       {ymin - pad}, {z_top}}};",
                f"Line({next_id})   = {{{next_id}, {next_id+1}}};",
                f"Line({next_id+1}) = {{{next_id+1}, {next_id+2}}};",
                f"Line({next_id+2}) = {{{next_id+2}, {next_id+3}}};",
                f"Line({next_id+3}) = {{{next_id+3}, {next_id}}};",
                f"Curve Loop({next_id}) = {{{next_id}, {next_id+1}, {next_id+2}, {next_id+3}}};",
                f"Plane Surface({next_id}) = {{{next_id}}};",
                f"w2[] = Extrude {{0, {dy}, 0}} {{ Surface{{{next_id}}}; }};",
            ]
            cut_vols.append("w2[1]")
            next_id += 10
    elif rtype == "shed":
        dx = (xmax - xmin) + 2 * pad
        slope = (h_ridge - h_eaves) / max(ymax - ymin, 1e-6)
        h_lo = h_eaves - slope * pad
        h_hi = h_ridge + slope * pad
        lines += [
            "// 2. Shed roof cutting quad",
            f"Point({next_id})   = {{{xmin - pad}, {ymin - pad}, {h_lo}}};",
            f"Point({next_id+1}) = {{{xmin - pad}, {ymax + pad}, {h_hi}}};",
            f"Point({next_id+2}) = {{{xmin - pad}, {ymax + pad}, {z_top}}};",
            f"Point({next_id+3}) = {{{xmin - pad}, {ymin - pad}, {z_top}}};",
            f"Line({next_id})   = {{{next_id}, {next_id+1}}};",
            f"Line({next_id+1}) = {{{next_id+1}, {next_id+2}}};",
            f"Line({next_id+2}) = {{{next_id+2}, {next_id+3}}};",
            f"Line({next_id+3}) = {{{next_id+3}, {next_id}}};",
            f"Curve Loop({next_id}) = {{{next_id}, {next_id+1}, {next_id+2}, {next_id+3}}};",
            f"Plane Surface({next_id}) = {{{next_id}}};",
            f"w1[] = Extrude {{{dx}, 0, 0}} {{ Surface{{{next_id}}}; }};",
        ]
        cut_vols.append("w1[1]")
        next_id += 10

    # 3. 3D furniture boxes subtracted from air volume
    furniture = room.get("furniture", [])
    furn_meta = []
    for idx, item in enumerate(furniture):
        ox, oy, oz = item["origin_m"]
        sx, sy, sz = item["size_m"]
        box_id = 300 + idx
        lines.append(f"Box({box_id}) = {{{ox}, {oy}, {oz}, {sx}, {sy}, {sz}}};")
        cut_vols.append(str(box_id))
        furn_meta.append((20 + idx, item))

    if cut_vols:
        cuts = ", ".join(cut_vols)
        lines.append(f"air_vols[] = BooleanDifference{{ Volume{{room_vol}}; Delete; }}{{ Volume{{{cuts}}}; Delete; }};")
    else:
        lines.append("air_vols[] = {room_vol};")
    lines.append("")

    # 4. 2D imprinted patches: floor_patches (carpets/rugs) + wall_patches (windows, doors, panel zones)
    floor_patches = room.get("floor_patches", [])
    wall_patches = room.get("wall_patches", [])
    patch_meta = []
    wall_patch_meta = []
    imprint_surf_ids = []

    for idx, patch in enumerate(floor_patches):
        ox, oy = patch["origin_m"]
        sx, sy = patch["size_m"]
        sid = 500 + idx
        lines.append(f"Rectangle({sid}) = {{{ox}, {oy}, 0, {sx}, {sy}}};")
        imprint_surf_ids.append(str(sid))
        patch_meta.append((10 + idx, patch))

    for idx, wp in enumerate(wall_patches):
        axis = wp["wall_axis"]
        wc = wp["wall_coord_m"]
        u0 = wp["u_origin_m"]
        z0 = wp["z_origin_m"]
        w = wp["width_m"]
        h = wp["height_m"]
        base = 600 + idx * 10
        if axis == "x":
            # Wall at x = wc, tangent along y
            lines += [
                f"Point({base})   = {{{wc}, {u0},     {z0}}};",
                f"Point({base+1}) = {{{wc}, {u0 + w}, {z0}}};",
                f"Point({base+2}) = {{{wc}, {u0 + w}, {z0 + h}}};",
                f"Point({base+3}) = {{{wc}, {u0},     {z0 + h}}};",
            ]
        else:
            # Wall at y = wc, tangent along x
            lines += [
                f"Point({base})   = {{{u0},     {wc}, {z0}}};",
                f"Point({base+1}) = {{{u0 + w}, {wc}, {z0}}};",
                f"Point({base+2}) = {{{u0 + w}, {wc}, {z0 + h}}};",
                f"Point({base+3}) = {{{u0},     {wc}, {z0 + h}}};",
            ]
        lines += [
            f"Line({base})   = {{{base}, {base+1}}};",
            f"Line({base+1}) = {{{base+1}, {base+2}}};",
            f"Line({base+2}) = {{{base+2}, {base+3}}};",
            f"Line({base+3}) = {{{base+3}, {base}}};",
            f"Curve Loop({base}) = {{{base}, {base+1}, {base+2}, {base+3}}};",
            f"Plane Surface({base}) = {{{base}}};",
        ]
        imprint_surf_ids.append(str(base))
        wall_patch_meta.append((30 + idx, wp))

    if imprint_surf_ids:
        sids = ", ".join(imprint_surf_ids)
        lines.append(f"BooleanFragments{{ Volume{{air_vols[]}}; Delete; }}{{ Surface{{{sids}}}; Delete; }}")
        lines.append("")

    # 5. Deterministic Physical Surface ID classification
    eps = 1.0e-3
    lines += [
        f"eps = {eps};",
        "s_all[] = Surface{:};",
        f"s_floor_all[] = Surface In BoundingBox{{{xmin-eps}, {ymin-eps}, {-eps}, {xmax+eps}, {ymax+eps}, {eps}}};",
        "s_assigned[] = {};",
    ]

    defaults = room.get("default_materials", {})
    boundaries = []
    zones_meta = []

    # Floor patches (carpets/rugs)
    lines.append("s_floor_bare[] = s_floor_all[];")
    for pid, patch in patch_meta:
        ox, oy = patch["origin_m"]
        sx, sy = patch["size_m"]
        var = f"s_patch_{pid}"
        lines += [
            f"{var}[] = Surface In BoundingBox{{{ox-eps}, {oy-eps}, {-eps}, {ox+sx+eps}, {oy+sy+eps}, {eps}}};",
            f'Physical Surface("{patch["name"]}", {pid}) = {var}[];',
            f"s_floor_bare[] -= {var}[];",
            f"s_assigned[] += {var}[];",
        ]
        boundaries.append(resolve_material(patch["material"], pid, patch["name"]))
        zones_meta.append({
            "physical_id": pid,
            "name": patch["name"],
            "treatable": bool(patch.get("treatable", False)),
            "area_m2": round(sx * sy, 2),
        })

    # Bare floor (ID 1)
    lines += [
        'Physical Surface("floor_bare", 1) = s_floor_bare[];',
        "s_assigned[] += s_floor_bare[];",
    ]
    boundaries.append(resolve_material(defaults.get("floor", "hardwood_floor"), 1, "floor_bare"))
    zones_meta.append({"physical_id": 1, "name": "floor_bare", "treatable": False, "area_m2": round((xmax - xmin) * (ymax - ymin), 2)})

    # Wall patches (windows, doors, candidate panel zones: IDs 30+)
    for pid, wp in wall_patch_meta:
        axis = wp["wall_axis"]
        wc = wp["wall_coord_m"]
        u0 = wp["u_origin_m"]
        z0 = wp["z_origin_m"]
        w = wp["width_m"]
        h = wp["height_m"]
        var = f"s_wpatch_{pid}"
        if axis == "x":
            bbox = f"{wc-eps}, {u0-eps}, {z0-eps}, {wc+eps}, {u0+w+eps}, {z0+h+eps}"
        else:
            bbox = f"{u0-eps}, {wc-eps}, {z0-eps}, {u0+w+eps}, {wc+eps}, {z0+h+eps}"
        lines += [
            f"{var}[] = Surface In BoundingBox{{{bbox}}};",
            f"{var}[] -= s_assigned[];",
            f'Physical Surface("{wp["name"]}", {pid}) = {var}[];',
            f"s_assigned[] += {var}[];",
        ]
        boundaries.append(resolve_material(wp["material"], pid, wp["name"]))
        zones_meta.append({
            "physical_id": pid,
            "name": wp["name"],
            "treatable": bool(wp.get("treatable", False)),
            "area_m2": round(w * h, 2),
        })

    # Furniture cavity faces (IDs 20+)
    for pid, item in furn_meta:
        ox, oy, oz = item["origin_m"]
        sx, sy, sz = item["size_m"]
        var = f"s_furn_{pid}"
        lines += [
            f"{var}[] = Surface In BoundingBox{{{ox-eps}, {oy-eps}, {oz-eps}, {ox+sx+eps}, {oy+sy+eps}, {oz+sz+eps}}};",
            f"{var}[] -= s_assigned[];",
            f'Physical Surface("{item["name"]}", {pid}) = {var}[];',
            f"s_assigned[] += {var}[];",
        ]
        boundaries.append(resolve_material(item["material"], pid, item["name"]))
        zones_meta.append({
            "physical_id": pid,
            "name": item["name"],
            "treatable": False,
            "area_m2": round(sx * sy + 2 * (sx + sy) * sz, 2),
        })

    # Roof faces (ID 2): any remaining surface strictly above z = h_eaves - eps
    lines += [
        f"s_roof[] = Surface In BoundingBox{{{xmin-eps}, {ymin-eps}, {h_eaves-eps}, {xmax+eps}, {ymax+eps}, {h_ridge+eps}}};",
        "s_roof[] -= s_assigned[];",
        'Physical Surface("roof", 2) = s_roof[];',
        "s_assigned[] += s_roof[];",
    ]
    boundaries.append(resolve_material(defaults.get("roof", "timber_roof"), 2, "roof"))
    zones_meta.append({"physical_id": 2, "name": "roof", "treatable": True, "area_m2": round((xmax - xmin) * (ymax - ymin), 2)})

    # Remaining surfaces are walls (ID 3)
    lines += [
        "s_walls[] = s_all[];",
        "s_walls[] -= s_assigned[];",
        'Physical Surface("walls", 3) = s_walls[];',
        'Physical Volume("air", 100) = Volume{:};',
        "",
        f"Mesh.CharacteristicLengthMin = {h_mesh * 0.8};",
        f"Mesh.CharacteristicLengthMax = {h_mesh};",
        "Mesh.MshFileVersion = 2.2;",
    ]
    boundaries.append(resolve_material(defaults.get("walls", "painted_gypsum"), 3, "walls"))
    zones_meta.append({"physical_id": 3, "name": "walls", "treatable": False, "area_m2": 0.0})

    return "\n".join(lines) + "\n", boundaries, zones_meta


def main():
    parser = argparse.ArgumentParser(description="Build 3D watertight Gmsh mesh from room.json.")
    parser.add_argument("--room-json", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    room = json.loads(args.room_json.read_text(encoding="utf-8"))
    args.out_dir.mkdir(parents=True, exist_ok=True)

    geo_text, boundaries, zones_meta = build_geo(room)
    geo_path = args.out_dir / "room.geo"
    msh_path = args.out_dir / "room.msh"
    mat_path = args.out_dir / "materials.json"
    sim_path = args.out_dir / "simulation.json"
    zones_path = args.out_dir / "zones.json"

    geo_path.write_text(geo_text, encoding="utf-8")
    subprocess.run(
        ["gmsh", "-3", "-format", "msh2", str(geo_path), "-o", str(msh_path)],
        check=True,
    )

    zones_path.write_text(json.dumps(zones_meta, indent=2) + "\n", encoding="utf-8")

    materials = {
        "air": {
            "speed_of_sound_m_s": 343.0,
            "density_kg_m3": 1.204,
            "attenuation_alpha_np_per_m_hz": 0.0,
        },
        "boundaries": boundaries,
    }
    mat_path.write_text(json.dumps(materials, indent=2) + "\n", encoding="utf-8")

    base_root = Path(__file__).resolve().parents[1]
    sim_cfg = {
        "case_name": room["room_name"],
        "mesh_path": to_relative_path(args.out_dir, msh_path),
        "materials_path": to_relative_path(args.out_dir, mat_path),
        "output_dir": to_relative_path(args.out_dir, base_root / "data" / "04_fem_results" / room["room_name"]),
        "mode": "helmholtz_sweep",
        "fe_degree": 1,
        "frequencies_hz": [float(f) for f in range(30, 155, 10)],
        "sources": room.get(
            "sources",
            [{"id": "speaker_1", "position_m": [0.6, 0.6, 0.5], "volume_velocity_m3_s": 1.0e-3, "gaussian_sigma_m": 0.2}],
        ),
        "probes": room.get("probes", [{"id": "listening_pos", "position_m": [2.5, 2.0, 1.2]}]),
        "export": {"write_vtu": True, "export_rom_snapshots": True},
    }
    sim_path.write_text(json.dumps(sim_cfg, indent=2) + "\n", encoding="utf-8")

    print(f"\nBuilt 3D room mesh: {msh_path}")
    print("Assigned Physical Surface IDs:")
    for b in boundaries:
        print(f"  ID {b['physical_id']:2d} | {b['name']:18s} | {b['material_class']} ({b['model']})")


if __name__ == "__main__":
    main()
