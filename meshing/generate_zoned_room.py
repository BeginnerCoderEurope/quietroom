#!/usr/bin/env python3
"""Generate a watertight 3D tetrahedral room mesh with candidate acoustic panel zones.

Uses Gmsh OpenCASCADE BooleanFragments to conformally subdivide the ceiling
(center vs. border, per DIN 18041) and the 4 walls (lower vs. upper halves) into
distinct Gmsh Physical Surface IDs so `deal.II` and `rom/` can toggle individual
panel zones without remeshing.
"""

import argparse
import json
import subprocess
from pathlib import Path

from quietroom_common.paths import to_relative_path


ZONES = [
    (1, "floor", False),
    (2, "ceiling_center", True),
    (3, "ceiling_border", True),
    (4, "wall_x0_lower", False),
    (5, "wall_x0_upper", True),
    (6, "wall_x1_lower", False),
    (7, "wall_x1_upper", True),
    (8, "wall_y0_lower", False),
    (9, "wall_y0_upper", True),
    (10, "wall_y1_lower", False),
    (11, "wall_y1_upper", True),
]


def build_zoned_geo(lx: float, ly: float, lz: float, h: float, border_m: float = 0.8) -> str:
    z_mid = lz / 2.0
    cx0, cy0 = border_m, border_m
    cx1, cy1 = lx - border_m, ly - border_m
    return f"""// Zoned shoebox room: {lx} m x {ly} m x {lz} m (target h={h} m)
SetFactory("OpenCASCADE");

lx = {lx};
ly = {ly};
lz = {lz};
zm = {z_mid};

// Base room volume
Box(1) = {{0, 0, 0, lx, ly, lz}};

// Cutting rectangles to conformally imprint candidate panel zones on boundaries:
// 1. Ceiling inner rectangle (separates ceiling_center from ceiling_border)
Rectangle(100) = {{{cx0}, {cy0}, lz, {cx1 - cx0}, {cy1 - cy0}}};

// 2. Horizontal split lines at z = zm on the 4 walls
Point(201) = {{0,  0,  zm}};
Point(202) = {{lx, 0,  zm}};
Point(203) = {{lx, ly, zm}};
Point(204) = {{0,  ly, zm}};
Line(201) = {{201, 202}};
Line(202) = {{202, 203}};
Line(203) = {{203, 204}};
Line(204) = {{204, 201}};

BooleanFragments{{ Volume{{1}}; Delete; }}{{ Surface{{100}}; Curve{{201, 202, 203, 204}}; Delete; }}

// Assign deterministic Physical IDs by bounding box
eps = 1e-3;
s_floor[]     = Surface In BoundingBox{{-eps, -eps, -eps, lx+eps, ly+eps, eps}};
s_ceil_all[]  = Surface In BoundingBox{{-eps, -eps, lz-eps, lx+eps, ly+eps, lz+eps}};
s_ceil_ctr[]  = Surface In BoundingBox{{{cx0}-eps, {cy0}-eps, lz-eps, {cx1}+eps, {cy1}+eps, lz+eps}};
s_ceil_bdr[]  = s_ceil_all[];
s_ceil_bdr[] -= s_ceil_ctr[];

s_x0_lo[] = Surface In BoundingBox{{-eps, -eps, -eps, eps, ly+eps, zm+eps}};
s_x0_hi[] = Surface In BoundingBox{{-eps, -eps, zm-eps, eps, ly+eps, lz+eps}};
s_x1_lo[] = Surface In BoundingBox{{lx-eps, -eps, -eps, lx+eps, ly+eps, zm+eps}};
s_x1_hi[] = Surface In BoundingBox{{lx-eps, -eps, zm-eps, lx+eps, ly+eps, lz+eps}};
s_y0_lo[] = Surface In BoundingBox{{-eps, -eps, -eps, lx+eps, eps, zm+eps}};
s_y0_hi[] = Surface In BoundingBox{{-eps, -eps, zm-eps, lx+eps, eps, lz+eps}};
s_y1_lo[] = Surface In BoundingBox{{-eps, ly-eps, -eps, lx+eps, ly+eps, zm+eps}};
s_y1_hi[] = Surface In BoundingBox{{-eps, ly-eps, zm-eps, lx+eps, ly+eps, lz+eps}};

Physical Surface("floor",          1)  = s_floor[];
Physical Surface("ceiling_center", 2)  = s_ceil_ctr[];
Physical Surface("ceiling_border", 3)  = s_ceil_bdr[];
Physical Surface("wall_x0_lower",  4)  = s_x0_lo[];
Physical Surface("wall_x0_upper",  5)  = s_x0_hi[];
Physical Surface("wall_x1_lower",  6)  = s_x1_lo[];
Physical Surface("wall_x1_upper",  7)  = s_x1_hi[];
Physical Surface("wall_y0_lower",  8)  = s_y0_lo[];
Physical Surface("wall_y0_upper",  9)  = s_y0_hi[];
Physical Surface("wall_y1_lower",  10) = s_y1_lo[];
Physical Surface("wall_y1_upper",  11) = s_y1_hi[];
Physical Volume("air", 100) = {{1}};

Mesh.CharacteristicLengthMin = {h * 0.85};
Mesh.CharacteristicLengthMax = {h};
Mesh.MshFileVersion = 2.2;
"""


def main():
    parser = argparse.ArgumentParser(description="Generate zoned tetrahedral room mesh for panel optimization.")
    parser.add_argument("--lx", type=float, default=5.0)
    parser.add_argument("--ly", type=float, default=4.0)
    parser.add_argument("--lz", type=float, default=2.8)
    parser.add_argument("--h", type=float, default=0.35)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "03_meshes" / "shoebox_zoned",
    )
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    geo_path = args.out_dir / "room.geo"
    msh_path = args.out_dir / "room.msh"
    materials_path = args.out_dir / "materials.json"
    sim_path = args.out_dir / "simulation.json"
    zones_path = args.out_dir / "zones.json"

    geo_path.write_text(build_zoned_geo(args.lx, args.ly, args.lz, args.h), encoding="utf-8")
    subprocess.run(
        ["gmsh", "-3", "-format", "msh2", str(geo_path), "-o", str(msh_path)],
        check=True,
    )

    materials = {
        "air": {
            "speed_of_sound_m_s": 343.0,
            "density_kg_m3": 1.204,
            "attenuation_alpha_np_per_m_hz": 0.0,
        },
        "boundaries": [
            {
                "physical_id": pid,
                "name": name,
                "material_class": "painted_gypsum_reference",
                "model": "normalized_admittance",
                "normalized_admittance": {"real": 0.01, "imag": 0.0},
            }
            for pid, name, _ in ZONES
        ],
    }
    materials_path.write_text(json.dumps(materials, indent=2) + "\n", encoding="utf-8")

    # Compute zone areas for cost/area awareness in optimization
    b = 0.8
    area_map = {
        1: args.lx * args.ly,
        2: (args.lx - 2 * b) * (args.ly - 2 * b),
        3: args.lx * args.ly - (args.lx - 2 * b) * (args.ly - 2 * b),
        4: args.ly * (args.lz / 2.0),
        5: args.ly * (args.lz / 2.0),
        6: args.ly * (args.lz / 2.0),
        7: args.ly * (args.lz / 2.0),
        8: args.lx * (args.lz / 2.0),
        9: args.lx * (args.lz / 2.0),
        10: args.lx * (args.lz / 2.0),
        11: args.lx * (args.lz / 2.0),
    }
    zones_meta = [
        {"physical_id": pid, "name": name, "treatable": treatable, "area_m2": round(area_map[pid], 2)}
        for pid, name, treatable in ZONES
    ]
    zones_path.write_text(json.dumps(zones_meta, indent=2) + "\n", encoding="utf-8")

    # Coarse 10 Hz baseline sweep (Greedy RBM will fill in modal peaks automatically)
    freqs = [float(f) for f in range(25, 165, 10)]
    sim_config = {
        "case_name": args.out_dir.name,
        "mesh_path": to_relative_path(args.out_dir, msh_path),
        "materials_path": to_relative_path(args.out_dir, materials_path),
        "output_dir": to_relative_path(args.out_dir, Path(__file__).resolve().parents[1] / "data" / "04_fem_results" / args.out_dir.name),
        "mode": "helmholtz_sweep",
        "fe_degree": 1,
        "frequencies_hz": freqs,
        "sources": [
            {
                "id": "subwoofer_corner",
                "position_m": [0.5, 0.5, 0.4],
                "volume_velocity_m3_s": 1.0e-3,
                "gaussian_sigma_m": 0.2,
            }
        ],
        "probes": [
            {"id": "listening_pos", "position_m": [2.5, 2.0, 1.2]},
            {"id": "rear_corner", "position_m": [4.5, 3.5, 1.2]},
        ],
        "export": {
            "write_vtu": False,
            "export_rom_snapshots": True,
        },
    }
    sim_path.write_text(json.dumps(sim_config, indent=2) + "\n", encoding="utf-8")
    print(f"Generated zoned mesh ({len(ZONES)} boundary IDs): {msh_path}")


if __name__ == "__main__":
    main()
