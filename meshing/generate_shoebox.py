#!/usr/bin/env python3
"""Generate a watertight 3D shoebox room mesh + material/simulation configs.

Uses the installed `gmsh` CLI to output a Gmsh v2.2 ASCII `.msh` file with
deterministic Physical Surface IDs suitable for `deal.II` (`GridIn::read_msh`).
Defaults to a structured hexahedral mesh (natively supported by all deal.II versions).
"""

import argparse
import json
import math
import subprocess
from pathlib import Path

from quietroom_common.paths import to_relative_path


def analytical_modes(lx: float, ly: float, lz: float, c: float = 343.0, n_modes: int = 12):
    modes = []
    for nx in range(0, 6):
        for ny in range(0, 6):
            for nz in range(0, 6):
                if nx == ny == nz == 0:
                    continue
                freq = 0.5 * c * math.sqrt((nx / lx) ** 2 + (ny / ly) ** 2 + (nz / lz) ** 2)
                modes.append((freq, (nx, ny, nz)))
    modes.sort(key=lambda item: item[0])
    return modes[:n_modes]


def build_geo_script(lx: float, ly: float, lz: float, h: float, element: str) -> str:
    nx = max(2, int(round(lx / h))) + 1
    ny = max(2, int(round(ly / h))) + 1
    nz = max(2, int(round(lz / h))) + 1

    lines = [
        f"// Shoebox room: {lx} m x {ly} m x {lz} m (target h={h} m, element={element})",
        f"lx = {lx};",
        f"ly = {ly};",
        f"lz = {lz};",
        f"lc = {h};",
        "",
        "Point(1) = {0,  0,  0,  lc};",
        "Point(2) = {lx, 0,  0,  lc};",
        "Point(3) = {lx, ly, 0,  lc};",
        "Point(4) = {0,  ly, 0,  lc};",
        "Point(5) = {0,  0,  lz, lc};",
        "Point(6) = {lx, 0,  lz, lc};",
        "Point(7) = {lx, ly, lz, lc};",
        "Point(8) = {0,  ly, lz, lc};",
        "",
        "// Bottom edges",
        "Line(1) = {1, 2};",
        "Line(2) = {2, 3};",
        "Line(3) = {3, 4};",
        "Line(4) = {4, 1};",
        "// Top edges",
        "Line(5) = {5, 6};",
        "Line(6) = {6, 7};",
        "Line(7) = {7, 8};",
        "Line(8) = {8, 5};",
        "// Vertical edges",
        "Line(9)  = {1, 5};",
        "Line(10) = {2, 6};",
        "Line(11) = {3, 7};",
        "Line(12) = {4, 8};",
        "",
        "// Surfaces",
        "Curve Loop(1) = {1, 2, 3, 4};        Plane Surface(1) = {1}; // floor (z=0)",
        "Curve Loop(2) = {5, 6, 7, 8};        Plane Surface(2) = {2}; // ceiling (z=lz)",
        "Curve Loop(3) = {4, 9, -8, -12};     Plane Surface(3) = {3}; // wall_x0 (x=0)",
        "Curve Loop(4) = {2, 11, -6, -10};    Plane Surface(4) = {4}; // wall_x1 (x=lx)",
        "Curve Loop(5) = {1, 10, -5, -9};     Plane Surface(5) = {5}; // wall_y0 (y=0)",
        "Curve Loop(6) = {3, 12, -7, -11};    Plane Surface(6) = {6}; // wall_y1 (y=ly)",
        "",
        "Surface Loop(1) = {1, 2, 3, 4, 5, 6};",
        "Volume(1) = {1};",
        "",
        "// Deterministic Physical IDs (mapped to deal.II boundary_ids)",
        'Physical Surface("floor",   1) = {1};',
        'Physical Surface("ceiling", 2) = {2};',
        'Physical Surface("wall_x0", 3) = {3};',
        'Physical Surface("wall_x1", 4) = {4};',
        'Physical Surface("wall_y0", 5) = {5};',
        'Physical Surface("wall_y1", 6) = {6};',
        'Physical Volume("air", 100) = {1};',
    ]

    if element == "hex":
        lines += [
            "",
            "// Structured hexahedral mesh (deal.II native)",
            f"Transfinite Curve {{1, 3, 5, 7}} = {nx};",
            f"Transfinite Curve {{2, 4, 6, 8}} = {ny};",
            f"Transfinite Curve {{9, 10, 11, 12}} = {nz};",
            "Transfinite Surface {1, 2, 3, 4, 5, 6};",
            "Transfinite Volume {1};",
            "Recombine Surface {1, 2, 3, 4, 5, 6};",
            "Recombine Volume {1};",
        ]

    lines += [
        "",
        "Mesh.MshFileVersion = 2.2;",
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Generate analytical shoebox room mesh and configs.")
    parser.add_argument("--lx", type=float, default=5.0, help="Room length in x (m)")
    parser.add_argument("--ly", type=float, default=4.0, help="Room width in y (m)")
    parser.add_argument("--lz", type=float, default=2.8, help="Room height in z (m)")
    parser.add_argument("--h", type=float, default=0.25, help="Target element size (m)")
    parser.add_argument("--element", choices=["hex", "tet"], default="hex", help="Element type")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "03_meshes" / "shoebox_5x4x2p8",
        help="Output directory for mesh and configs",
    )
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    geo_path = args.out_dir / "room.geo"
    msh_path = args.out_dir / "room.msh"
    materials_path = args.out_dir / "materials.json"
    sim_path = args.out_dir / "simulation.json"

    geo_path.write_text(build_geo_script(args.lx, args.ly, args.lz, args.h, args.element), encoding="utf-8")

    subprocess.run(
        ["gmsh", "-3", "-format", "msh2", str(geo_path), "-o", str(msh_path)],
        check=True,
    )

    # Default lightly damped boundaries (small normalized admittance beta = 0.01 + 0i)
    # Set model="rigid" for pure analytical eigenmode verification.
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
            for pid, name in [
                (1, "floor"),
                (2, "ceiling"),
                (3, "wall_x0"),
                (4, "wall_x1"),
                (5, "wall_y0"),
                (6, "wall_y1"),
            ]
        ],
    }
    materials_path.write_text(json.dumps(materials, indent=2) + "\n", encoding="utf-8")

    # 20 Hz to 200 Hz sweep in 5 Hz steps (6+ elements/wavelength at h=0.25m up to ~228 Hz)
    freqs = [float(f) for f in range(20, 205, 5)]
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
            "write_vtu": True,
            "export_rom_snapshots": True,
        },
    }
    sim_path.write_text(json.dumps(sim_config, indent=2) + "\n", encoding="utf-8")

    print(f"\nGenerated: {msh_path}")
    print(f"Materials: {materials_path}")
    print(f"Sim config: {sim_path}")
    print("\nFirst 12 analytical rigid-wall eigenmodes (c = 343 m/s):")
    for idx, (freq, (nx, ny, nz)) in enumerate(analytical_modes(args.lx, args.ly, args.lz), 1):
        print(f"  {idx:2d}. ({nx},{ny},{nz}) -> {freq:6.2f} Hz")


if __name__ == "__main__":
    main()
