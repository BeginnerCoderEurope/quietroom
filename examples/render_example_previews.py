#!/usr/bin/env python3
"""Render 2-panel (3D room model + Before/After RT60 physics) preview cards for all examples/."""

import json
import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np

from optimization.rt60_midhigh import OCTAVE_BANDS_HZ, check_flutter_echo, compute_room_geometry, evaluate_rt60
from quietroom_common.geometry import roof_height_at

BASE = Path(__file__).resolve().parents[1]

ROOM_CAPTIONS = {
    "gable_living_room": ("Pitched Gable Living Room", "Side-wall bass traps / wood-slat panels"),
    "l_shaped_open_plan": ("L-Shaped Open-Plan Living + Dining", "Lounge & dining wall panels for chatter echo"),
    "attic_shed_office": ("Sloped-Ceiling Attic Home Office", "Wood-slat accent wall for video-call clarity"),
    "concrete_minimalist_loft": ("Concrete Minimalist Loft", "Wall panels + rug/curtains kill flutter echo"),
    "small_cubic_bedroom": ("Small Near-Cubic Bedroom", "Corner traps + €0 seat move tame 48 Hz boom"),
    "basement_media_den": ("Concrete Basement Media / Karaoke Den", "Wall absorbers balance bass & vocal clarity"),
}


def render_example(room_path: Path):
    room = json.loads(room_path.read_text(encoding="utf-8"))
    name = room_path.parent.name
    pts = room["footprint_m"]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    bbox = (xmin, xmax, ymin, ymax)
    lx, ly = xmax - xmin, ymax - ymin

    roof = room["roof"]
    rtype = roof["type"]
    h_max = float(roof["height_m"] if rtype == "flat" else roof["ridge_height_m"])

    # Compute real Eyring RT60 before & after treating all candidate panel zones
    vol, surfs, dims = compute_room_geometry(room)
    treatable_names = [w["name"] for w in room.get("wall_patches", []) if w.get("treatable")]
    rt_base = evaluate_rt60(vol, surfs, [], "wood_slat_panel")
    rt_slat = evaluate_rt60(vol, surfs, treatable_names, "wood_slat_panel")
    rt_trap = evaluate_rt60(vol, surfs, treatable_names, "bass_trap_10cm")
    fl_base = check_flutter_echo(room, dims, [])
    fl_after = check_flutter_echo(room, dims, treatable_names)

    fig = plt.figure(figsize=(13.5, 5.4), dpi=165, facecolor="#0f172a")
    ax = fig.add_subplot(121, projection="3d", facecolor="#0f172a", computed_zorder=False)
    ax2 = fig.add_subplot(122, facecolor="#111c30")

    def add_quad(verts, fc, ec="#475569", lw=1.0, alpha=0.85, ls="-", zo=2):
        poly = Poly3DCollection([verts], facecolors=[fc], edgecolors=[ec], linewidths=lw, linestyles=ls, zorder=zo)
        poly.set_alpha(alpha)
        ax.add_collection3d(poly)

    def add_wire(verts, ec="#64748b", lw=1.1, ls="--", zo=8):
        ax.plot(
            [v[0] for v in verts] + [verts[0][0]],
            [v[1] for v in verts] + [verts[0][1]],
            [v[2] for v in verts] + [verts[0][2]],
            color=ec, linewidth=lw, linestyle=ls, zorder=zo,
        )

    def add_box(ox, oy, oz, sx, sy, sz, fc, ec="#5eead4", alpha=0.95, zo=6):
        x0, x1, y0, y1, z0, z1 = ox, ox + sx, oy, oy + sy, oz, oz + sz
        faces = [
            [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)],
            [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)],
            [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)],
            [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)],
            [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)],
            [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)],
        ]
        ax.add_collection3d(Poly3DCollection(faces, facecolors=fc, edgecolors=ec, linewidths=0.9, alpha=alpha, zorder=zo))

    # 1. Floor polygon (zo=2)
    floor_verts = [(p[0], p[1], 0.0) for p in pts]
    add_quad(floor_verts, "#332929", "#64748b", lw=1.2, alpha=0.95, zo=2)

    # 2. Walls (back walls solid zo=1, front cutaway edges wireframe zo=8)
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        z1 = roof_height_at(x1, y1, room, bbox)
        z2 = roof_height_at(x2, y2, room, bbox)
        # Include gable ridge vertex if edge crosses y_mid on a gable roof
        verts = [(x1, y1, 0.0), (x2, y2, 0.0), (x2, y2, z2)]
        if rtype == "gable" and abs(x1 - x2) < 1e-6 and min(y1, y2) < 0.5 * (ymin + ymax) < max(y1, y2):
            ymid = 0.5 * (ymin + ymax)
            verts.append((x1, ymid, h_max))
        verts.append((x1, y1, z1))

        # Front cutaway walls: y == ymin or x == xmax
        is_front = (abs(y1 - ymin) < 1e-6 and abs(y2 - ymin) < 1e-6) or (abs(x1 - xmax) < 1e-6 and abs(x2 - xmax) < 1e-6)
        if is_front:
            add_wire(verts, "#64748b", lw=1.0, ls="--", zo=8)
        else:
            wall_col = "#334155" if room.get("wall_construction") == "brick_concrete" else "#1e293b"
            add_quad(verts, wall_col, "#64748b", lw=1.2, alpha=0.72, zo=1)

    # 3. Roof outline / back slope
    if rtype == "gable":
        he = float(roof["eaves_height_m"])
        ymid = 0.5 * (ymin + ymax)
        add_quad([(xmin, ymid, h_max), (xmax, ymid, h_max), (xmax, ymax, he), (xmin, ymax, he)], "#92400e", "#f59e0b", lw=1.2, alpha=0.25, zo=7)
        add_wire([(xmin, ymin, he), (xmax, ymin, he), (xmax, ymid, h_max), (xmin, ymid, h_max)], "#f59e0b", lw=1.1, ls="--", zo=8)
    elif rtype == "shed":
        he = float(roof["eaves_height_m"])
        add_quad([(xmin, ymin, he), (xmax, ymin, he), (xmax, ymax, h_max), (xmin, ymax, h_max)], "#92400e", "#f59e0b", lw=1.2, alpha=0.20, zo=7)
    else:
        roof_verts = [(p[0], p[1], h_max) for p in pts]
        add_wire(roof_verts, "#64748b", lw=1.1, ls="--", zo=8)

    # 4. Rugs (zo=3)
    for fp in room.get("floor_patches", []):
        ox, oy = fp["origin_m"]
        sx, sy = fp["size_m"]
        add_quad([(ox, oy, 0.02), (ox + sx, oy, 0.02), (ox + sx, oy + sy, 0.02), (ox, oy + sy, 0.02)], "#7c3aed", "#ddd6fe", lw=1.3, alpha=0.90, zo=3)

    # 5. Wall patches (zo=4 / zo=9)
    for wp in room.get("wall_patches", []):
        ax_w, wc, u0, z0, w, h = wp["wall_axis"], wp["wall_coord_m"], wp["u_origin_m"], wp["z_origin_m"], wp["width_m"], wp["height_m"]
        eps = 0.025 if (ax_w == "x" and wc == xmin) or (ax_w == "y" and wc == ymin) else -0.025
        if ax_w == "x":
            verts = [(wc + eps, u0, z0), (wc + eps, u0 + w, z0), (wc + eps, u0 + w, z0 + h), (wc + eps, u0, z0 + h)]
        else:
            verts = [(u0, wc + eps, z0), (u0 + w, wc + eps, z0), (u0 + w, wc + eps, z0 + h), (u0, wc + eps, z0 + h)]
        is_front = (ax_w == "y" and abs(wc - ymin) < 1e-6) or (ax_w == "x" and abs(wc - xmax) < 1e-6)
        if wp["material"] == "glass_window":
            add_wire(verts, "#bae6fd", lw=1.5, ls="-", zo=9) if is_front else add_quad(verts, "#38bdf8", "#bae6fd", lw=1.4, alpha=0.65, zo=4)
        elif wp["material"] == "wood_door":
            add_wire(verts, "#fcd34d", lw=1.4, ls="-", zo=9) if is_front else add_quad(verts, "#92400e", "#fcd34d", lw=1.2, alpha=0.85, zo=4)
        elif wp.get("treatable"):
            add_wire(verts, "#fde68a", lw=1.7, ls="--", zo=9) if is_front else add_quad(verts, "#f59e0b", "#fde68a", lw=1.7, alpha=0.58, ls="--", zo=4)

    # 6. 3D Furniture (zo=6)
    for furn in room.get("furniture", []):
        ox, oy, oz = furn["origin_m"]
        sx, sy, sz = furn["size_m"]
        fc = "#0d9488" if "sofa" in furn["material"] else "#854d0e"
        ec = "#5eead4" if "sofa" in furn["material"] else "#fde047"
        add_box(ox, oy, oz, sx, sy, sz, fc, ec, alpha=0.95, zo=6)

    # 7. Speaker & seat probes (zo=15)
    for s in room.get("sources", []):
        p = s["position_m"]
        ax.scatter([p[0]], [p[1]], [p[2]], color="#22d3ee", edgecolors="#000", s=200, marker="*", zorder=15)
    for pr in room.get("probes", []):
        p = pr["position_m"]
        ax.scatter([p[0]], [p[1]], [p[2]], color="#4ade80", edgecolors="#000", s=110, marker="o", zorder=15)

    ax.set_xlim(xmin, xmax); ax.set_ylim(ymin, ymax); ax.set_zlim(0, h_max + 0.15)
    ax.set_box_aspect([lx, ly, h_max + 0.15])
    ax.view_init(elev=24, azim=-55)
    ax.set_xlabel("X (m)", color="#cbd5e1", labelpad=4, fontsize=8.5)
    ax.set_ylabel("Y (m)", color="#cbd5e1", labelpad=4, fontsize=8.5)
    ax.set_zlabel("Z (m)", color="#cbd5e1", labelpad=4, fontsize=8.5)
    ax.tick_params(colors="#94a3b8", labelsize=7.5)
    for pane in (ax.xaxis.pane, ax.yaxis.pane, ax.zaxis.pane):
        pane.fill = False
        pane.set_edgecolor("#1e293b")
    ax.grid(color="#1e293b", linestyle=":", linewidth=0.6)
    ax.set_title(f"3D Room Geometry ({lx:.1f} × {ly:.1f} m · {rtype}, V = {vol:.1f} m³)", color="#f1f5f9", fontsize=10.5, fontweight="bold", pad=6)

    # RIGHT PANEL: Real Eyring RT60 before vs after across 125 Hz - 4 kHz
    x_idx = np.arange(len(OCTAVE_BANDS_HZ))
    y_base = [rt_base["eyring_rt60_s"][str(b)] for b in OCTAVE_BANDS_HZ]
    y_slat = [rt_slat["eyring_rt60_s"][str(b)] for b in OCTAVE_BANDS_HZ]
    y_trap = [rt_trap["eyring_rt60_s"][str(b)] for b in OCTAVE_BANDS_HZ]

    ax2.axhspan(0.40, 0.55, color="#22c55e", alpha=0.16, label="DIN 18041 comfort target (0.40–0.55 s)")
    ax2.plot(x_idx, y_base, "o--", color="#f87171", lw=2.2, ms=6, label=f"Untreated (speech avg {rt_base['rt60_speech_mid_s']:.2f} s)")
    ax2.plot(x_idx, y_slat, "s-", color="#f59e0b", lw=2.2, ms=6, label=f"+ Wood-Slat Panels ({rt_slat['rt60_speech_mid_s']:.2f} s)")
    ax2.plot(x_idx, y_trap, "^-", color="#38bdf8", lw=2.2, ms=6, label=f"+ 10 cm Bass Traps ({rt_trap['rt60_speech_mid_s']:.2f} s)")

    ax2.set_xticks(x_idx)
    ax2.set_xticklabels(["125 Hz", "250 Hz", "500 Hz", "1 kHz", "2 kHz", "4 kHz"], color="#cbd5e1", fontsize=8.5)
    ax2.set_ylabel("Reverberation Time RT60 (s)", color="#cbd5e1", fontsize=9)
    ax2.set_ylim(0.0, max(max(y_base) * 1.18, 0.85))
    ax2.tick_params(colors="#94a3b8", labelsize=8.5)
    ax2.grid(color="#1e293b", linestyle="--", linewidth=0.7)
    for sp in ax2.spines.values():
        sp.set_color("#334155")

    pct_drop = 100.0 * (rt_base["rt60_speech_mid_s"] - rt_trap["rt60_speech_mid_s"]) / max(rt_base["rt60_speech_mid_s"], 1e-6)
    fl_fixed = sum(1 for a, b in zip(fl_base, fl_after) if a["risk"] != "low" and b["risk"] == "low")
    subtitle = f"Echo cut by {pct_drop:.0f}% · Schroeder f_S = {rt_base['schroeder_crossover_hz']:.0f} Hz"
    if fl_fixed > 0:
        subtitle += f" · {fl_fixed} flutter axis fixed"
    ax2.set_title(f"Pipeline Result: {subtitle}", color="#f1f5f9", fontsize=10.2, fontweight="bold", pad=8)
    ax2.legend(loc="upper right", frameon=True, facecolor="#1e293b", edgecolor="#334155", labelcolor="#e2e8f0", fontsize=8.0)

    # Compact legend strip at bottom
    leg_3d = [
        Patch(facecolor="#0d9488", edgecolor="#5eead4", label="Sofa/Bed"),
        Patch(facecolor="#7c3aed", edgecolor="#ddd6fe", label="Rug"),
        Patch(facecolor="#f59e0b", edgecolor="#fde68a", linestyle="--", label="Panel Zones"),
        Patch(facecolor="#38bdf8", edgecolor="#bae6fd", label="Window"),
        Line2D([0], [0], marker="*", color="w", markerfacecolor="#22d3ee", markeredgecolor="#000", markersize=10, linestyle="None", label="Speaker"),
        Line2D([0], [0], marker="o", color="w", markerfacecolor="#4ade80", markeredgecolor="#000", markersize=7, linestyle="None", label="Seat"),
    ]
    fig.legend(handles=leg_3d, loc="lower left", bbox_to_anchor=(0.03, 0.01), ncol=6, frameon=True, facecolor="#1e293b", edgecolor="#334155", labelcolor="#e2e8f0", fontsize=8.0)

    title_main, desc = ROOM_CAPTIONS.get(name, (name, ""))
    fig.suptitle(f"{title_main} — {desc}", color="#f8fafc", fontsize=13.0, fontweight="bold", y=0.97)
    plt.subplots_adjust(left=0.02, right=0.98, top=0.87, bottom=0.14, wspace=0.16)

    out_path = room_path.parent / "preview.png"
    plt.savefig(out_path, dpi=165, facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"Saved {out_path.relative_to(BASE)} ({out_path.stat().st_size / 1024:.1f} KB)")


def main():
    for p in sorted((BASE / "examples").glob("*/room.json")):
        render_example(p)


if __name__ == "__main__":
    main()
