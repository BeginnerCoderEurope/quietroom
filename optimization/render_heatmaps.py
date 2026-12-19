#!/usr/bin/env python3
"""ISS-08: Headless SPL heatmap & before-vs-after report renderer from deal.II .vtu files.

Uses VTK (`vtkXMLUnstructuredGridReader` + `vtkProbeFilter`) to sample exact 3D
unstructured FEM fields on horizontal (ear-height) and vertical (roof/sofa) slices,
and renders crisp Before / After / Delta-SPL comparison PNGs via Matplotlib.
"""

import argparse
import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import vtk
from vtk.util.numpy_support import vtk_to_numpy


def read_vtu(path: Path):
    reader = vtk.vtkXMLUnstructuredGridReader()
    reader.SetFileName(str(path))
    reader.Update()
    return reader.GetOutput()


def sample_slice(ugrid, plane: str, coord: float, bounds: tuple, n_grid: int = 200):
    """Sample scalar `spl_db` on an axis-aligned 2D slice using VTK's exact cell locator."""
    xmin, xmax, ymin, ymax, zmin, zmax = bounds
    if plane == "xy":
        u = np.linspace(xmin, xmax, n_grid)
        v = np.linspace(ymin, ymax, n_grid)
        uu, vv = np.meshgrid(u, v)
        pts_arr = np.column_stack([uu.ravel(), vv.ravel(), np.full(uu.size, coord)])
        xlabel, ylabel = "x (m)", "y (m)"
    elif plane == "xz":
        u = np.linspace(xmin, xmax, n_grid)
        v = np.linspace(zmin, zmax, n_grid)
        uu, vv = np.meshgrid(u, v)
        pts_arr = np.column_stack([uu.ravel(), np.full(uu.size, coord), vv.ravel()])
        xlabel, ylabel = "x (m)", "z (m)"
    else:  # yz
        u = np.linspace(ymin, ymax, n_grid)
        v = np.linspace(zmin, zmax, n_grid)
        uu, vv = np.meshgrid(u, v)
        pts_arr = np.column_stack([np.full(uu.size, coord), uu.ravel(), vv.ravel()])
        xlabel, ylabel = "y (m)", "z (m)"

    vtk_pts = vtk.vtkPoints()
    for p in pts_arr:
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
    spl_vtk = out.GetPointData().GetArray("spl_db")
    valid_vtk = out.GetPointData().GetArray("vtkValidPointMask")
    if spl_vtk is None:
        raise RuntimeError("VTU file does not contain point array 'spl_db'.")

    spl = vtk_to_numpy(spl_vtk).reshape(uu.shape).astype(np.float64)
    valid = vtk_to_numpy(valid_vtk).reshape(uu.shape).astype(bool)
    spl_masked = np.ma.masked_where(~valid, spl)
    return uu, vv, spl_masked, xlabel, ylabel


def render_comparison(
    vtu_before: Path,
    vtu_after: Path,
    out_png: Path,
    plane: str,
    coord: float,
    title: str,
    probes: list[dict] | None = None,
    sources: list[dict] | None = None,
):
    ug_b = read_vtu(vtu_before)
    ug_a = read_vtu(vtu_after)
    bounds = ug_b.GetBounds()

    uu, vv, spl_b, xlabel, ylabel = sample_slice(ug_b, plane, coord, bounds)
    _, _, spl_a, _, _ = sample_slice(ug_a, plane, coord, bounds)
    delta = spl_a - spl_b  # negative = SPL reduction (good!)

    vmin = float(min(spl_b.min(), spl_a.min()))
    vmax = float(max(spl_b.max(), spl_a.max()))
    dmax = max(float(np.max(np.abs(delta.compressed()))), 1.0)

    fig, axes = plt.subplots(1, 3, figsize=(15, 4.4), constrained_layout=True)
    cmap_spl = plt.cm.inferno.copy()
    cmap_spl.set_bad(color="#d8dce0")
    cmap_diff = plt.cm.RdBu_r.copy()
    cmap_diff.set_bad(color="#d8dce0")

    im0 = axes[0].pcolormesh(uu, vv, spl_b, shading="auto", cmap=cmap_spl, vmin=vmin, vmax=vmax)
    axes[0].set_title(f"Before (Untreated)\nmax={spl_b.max():.1f} dB")

    im1 = axes[1].pcolormesh(uu, vv, spl_a, shading="auto", cmap=cmap_spl, vmin=vmin, vmax=vmax)
    axes[1].set_title(f"After (Treated)\nmax={spl_a.max():.1f} dB")

    im2 = axes[2].pcolormesh(uu, vv, delta, shading="auto", cmap=cmap_diff, vmin=-dmax, vmax=dmax)
    axes[2].set_title(f"Delta SPL (After - Before)\nmean={delta.mean():+.2f} dB")

    for ax in axes:
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.set_aspect("equal")
        if sources:
            for s in sources:
                pos = s["position_m"]
                pt = (pos[0], pos[1]) if plane == "xy" else ((pos[0], pos[2]) if plane == "xz" else (pos[1], pos[2]))
                ax.scatter([pt[0]], [pt[1]], c="cyan", edgecolors="black", s=65, marker="*", zorder=5, label="Source")
        if probes:
            for p in probes:
                pos = p["position_m"]
                pt = (pos[0], pos[1]) if plane == "xy" else ((pos[0], pos[2]) if plane == "xz" else (pos[1], pos[2]))
                ax.scatter([pt[0]], [pt[1]], c="lime", edgecolors="black", s=35, marker="o", zorder=5, label="Probe")

    cbar_spl = fig.colorbar(im1, ax=axes[:2], shrink=0.88, pad=0.02)
    cbar_spl.set_label("SPL (dB)")
    cbar_diff = fig.colorbar(im2, ax=axes[2], shrink=0.88, pad=0.02)
    cbar_diff.set_label("Δ SPL (dB, blue = quieter)")

    fig.suptitle(title, fontsize=13, fontweight="bold")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=160)
    plt.close(fig)
    print(f"Saved heatmap: {out_png}")


def main():
    parser = argparse.ArgumentParser(description="Render before-vs-after SPL heatmaps from deal.II .vtu files.")
    parser.add_argument("--before-vtu", type=Path, required=True)
    parser.add_argument("--after-vtu", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--sim-json", type=Path, default=None, help="Optional simulation.json for source/probe markers")
    parser.add_argument("--z-slice", type=float, default=1.2, help="Horizontal ear-height slice z (m)")
    parser.add_argument("--freq-label", type=str, default="90 Hz")
    args = parser.parse_args()

    probes = sources = None
    if args.sim_json and args.sim_json.exists():
        sim = json.loads(args.sim_json.read_text(encoding="utf-8"))
        probes = sim.get("probes")
        sources = sim.get("sources")

    ug = read_vtu(args.before_vtu)
    xmin, xmax, ymin, ymax, zmin, zmax = ug.GetBounds()
    ymid = 0.5 * (ymin + ymax)
    xmid = 0.5 * (xmin + xmax)

    tag = args.freq_label.replace(" ", "")
    render_comparison(
        args.before_vtu, args.after_vtu,
        args.out_dir / f"heatmap_xy_z{args.z_slice:.1f}m_{tag}.png",
        plane="xy", coord=args.z_slice,
        title=f"QuietRoom Horizontal SPL Slice (z = {args.z_slice:.2f} m, {args.freq_label})",
        probes=probes, sources=sources,
    )
    render_comparison(
        args.before_vtu, args.after_vtu,
        args.out_dir / f"heatmap_yz_x{xmid:.1f}m_{tag}.png",
        plane="yz", coord=xmid,
        title=f"QuietRoom Vertical Cross-Section (x = {xmid:.2f} m, {args.freq_label})",
        probes=probes, sources=sources,
    )


if __name__ == "__main__":
    main()
