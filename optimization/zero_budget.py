#!/usr/bin/env python3
"""ISS-18: Zero-budget placement optimizer (Option A: Best Listening Seat).

Re-samples the already-solved 3D deal.II `.vtu` fields across a dense ear-height
candidate seating grid (excluding walls and furniture) with ZERO extra FEM solves,
identifying the room position with the lowest bass boom and flattest response.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy

from quietroom_common.geometry import point_in_polygon


def probe_vtu_points(vtu_path: Path, pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    reader = vtk.vtkXMLUnstructuredGridReader()
    reader.SetFileName(str(vtu_path))
    reader.Update()
    ugrid = reader.GetOutput()

    vtk_pts = vtk.vtkPoints()
    for p in pts:
        vtk_pts.InsertNextPoint(float(p[0]), float(p[1]), float(p[2]))
    poly = vtk.vtkPolyData()
    poly.SetPoints(vtk_pts)

    probe = vtk.vtkProbeFilter()
    probe.ComputeToleranceOff()
    probe.SetTolerance(1.0e-3)
    probe.SetInputData(poly)
    probe.SetSourceData(ugrid)
    probe.Update()

    out = probe.GetOutput()
    spl = vtk_to_numpy(out.GetPointData().GetArray("spl_db")).astype(np.float64)
    valid = vtk_to_numpy(out.GetPointData().GetArray("vtkValidPointMask")).astype(bool)
    return spl, valid


def main():
    parser = argparse.ArgumentParser(description="Zero-budget best listening seat search from existing VTU fields.")
    parser.add_argument("--fem-dir", type=Path, required=True, help="Directory containing deal.II field_*.vtu files")
    parser.add_argument("--room-json", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--seat-z", type=float, default=1.15, help="Ear height in meters")
    parser.add_argument("--grid-step", type=float, default=0.35, help="Candidate seat spacing (m)")
    parser.add_argument("--wall-margin", type=float, default=0.60, help="Min distance from walls (m)")
    args = parser.parse_args()

    t0 = time.perf_counter()
    room = json.loads(args.room_json.read_text(encoding="utf-8"))
    pts_poly = room["footprint_m"]
    xs = [p[0] for p in pts_poly]
    ys = [p[1] for p in pts_poly]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)

    furn_boxes = []
    for f in room.get("furniture", []):
        ox, oy, oz = f["origin_m"]
        sx, sy, sz = f["size_m"]
        if oz <= args.seat_z <= oz + sz:
            furn_boxes.append((ox - 0.1, oy - 0.1, ox + sx + 0.1, oy + sy + 0.1))

    # Build candidate ear-height seating positions
    cand_pts = []
    for x in np.arange(xmin + args.wall_margin, xmax - args.wall_margin + 1e-6, args.grid_step):
        for y in np.arange(ymin + args.wall_margin, ymax - args.wall_margin + 1e-6, args.grid_step):
            if not point_in_polygon(float(x), float(y), pts_poly):
                continue
            if any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in furn_boxes):
                continue
            cand_pts.append([float(x), float(y), args.seat_z])

    # Include current user probe(s) for direct comparison
    cur_probes = room.get("probes", [])
    cur_start = len(cand_pts)
    for p in cur_probes:
        cand_pts.append([float(v) for v in p["position_m"]])
    cand_arr = np.array(cand_pts, dtype=np.float64)

    vtu_files = sorted(args.fem_dir.glob("field_*.vtu"))
    if not vtu_files:
        raise FileNotFoundError(f"No field_*.vtu files found in {args.fem_dir}")

    freqs = []
    spl_matrix = []
    valid_all = np.ones(len(cand_arr), dtype=bool)
    for vf in vtu_files:
        # Filename format: field_000_30Hz.vtu
        f_str = vf.stem.split("_")[-1].replace("Hz", "")
        freqs.append(float(f_str))
        spl, valid = probe_vtu_points(vf, cand_arr)
        spl_matrix.append(spl)
        valid_all &= valid

    spl_mat = np.vstack(spl_matrix)  # (n_freqs, n_pts)

    # Evaluate current seat (first probe)
    cur_info = None
    if cur_probes:
        cur_spl = spl_mat[:, cur_start]
        p_idx = int(np.argmax(cur_spl))
        cur_info = {
            "id": cur_probes[0]["id"],
            "position_m": [round(v, 2) for v in cur_probes[0]["position_m"]],
            "worst_bass_boom_db": round(float(cur_spl[p_idx]), 2),
            "worst_bass_boom_hz": freqs[p_idx],
            "bass_evenness_pm_db": round(float(np.std(cur_spl)), 2),
            "score": round(0.6 * float(cur_spl[p_idx]) + 0.4 * float(np.std(cur_spl)), 3),
        }

    # Rank all valid candidate seats
    ranked = []
    for i in range(cur_start):
        if not valid_all[i]:
            continue
        s = spl_mat[:, i]
        p_idx = int(np.argmax(s))
        boom = float(s[p_idx])
        std = float(np.std(s))
        ranked.append({
            "position_m": [round(float(cand_arr[i, 0]), 2), round(float(cand_arr[i, 1]), 2), round(args.seat_z, 2)],
            "worst_bass_boom_db": round(boom, 2),
            "worst_bass_boom_hz": freqs[p_idx],
            "bass_evenness_pm_db": round(std, 2),
            "score": round(0.6 * boom + 0.4 * std, 3),
        })
    ranked.sort(key=lambda r: r["score"])
    best = ranked[0]
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    print(f"Evaluated {len(ranked)} candidate seats x {len(freqs)} freqs (0 extra FEM solves) in {elapsed_ms:.1f} ms")
    if cur_info:
        print(f"  Current seat {cur_info['position_m']}: boom = {cur_info['worst_bass_boom_db']:.1f} dB @ {cur_info['worst_bass_boom_hz']:.0f} Hz | evenness = ±{cur_info['bass_evenness_pm_db']:.1f} dB")
        d_boom = best["worst_bass_boom_db"] - cur_info["worst_bass_boom_db"]
        d_std = best["bass_evenness_pm_db"] - cur_info["bass_evenness_pm_db"]
        print(f"  Best seat    {best['position_m']}: boom = {best['worst_bass_boom_db']:.1f} dB @ {best['worst_bass_boom_hz']:.0f} Hz ({d_boom:+.1f} dB) | evenness = ±{best['bass_evenness_pm_db']:.1f} dB ({d_std:+.1f} dB)")

    report = {
        "n_candidate_seats": len(ranked),
        "n_frequencies": len(freqs),
        "runtime_ms": round(elapsed_ms, 1),
        "current_seat": cur_info,
        "best_zero_budget_seat": best,
        "top_5_seats": ranked[:5],
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Saved zero-budget placement report to {args.out_json}")


if __name__ == "__main__":
    main()
