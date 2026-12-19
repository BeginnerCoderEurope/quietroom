#!/usr/bin/env python3
"""ISS-36: Export precomputed real QuietRoom physics data for the static GitHub Pages demo."""

import json
from pathlib import Path

from app.server import QuietRoomBackend

BASE = Path(__file__).resolve().parents[1]


def main():
    backend = QuietRoomBackend("living_room_gable")
    demo_freqs = [40.0, 60.0, 80.0, 90.0, 110.0, 130.0]
    presets = [
        {"id": "untreated", "label": "Untreated Room", "zone_ids": [], "material": "bass_trap_10cm", "cost_per_m2": 65},
        {"id": "wood_slat", "label": "Wood-Slat Panels (Side Walls)", "zone_ids": [33, 34], "material": "wood_slat_panel", "cost_per_m2": 85},
        {"id": "bass_traps", "label": "10 cm Bass Traps (Side Walls)", "zone_ids": [33, 34], "material": "bass_trap_10cm", "cost_per_m2": 65},
        {"id": "full", "label": "Ceiling + Side Wall Treatment", "zone_ids": [34, 2], "material": "bass_trap_10cm", "cost_per_m2": 65},
    ]

    out = {
        "room_name": "Pitched-Roof Living Room (5.5 m × 4.2 m)",
        "sources": backend.room.get("sources", []),
        "probes": backend.room.get("probes", []),
        "zero_budget": backend.zero_budget,
        "demo_freqs_hz": demo_freqs,
        "presets": {},
    }

    for p in presets:
        heatmaps = {}
        headline = None
        cost_eur = 0
        area_m2 = 0.0
        for f in demo_freqs:
            sim = backend.simulate_rom(
                p["zone_ids"], f, panel_material=p["material"], cost_per_m2=p["cost_per_m2"]
            )
            heatmaps[str(int(f))] = sim["heatmap"]
            headline = sim["headline"]
            cost_eur = sim["est_cost_eur"]
            area_m2 = sim["total_area_m2"]
        out["presets"][p["id"]] = {
            "label": p["label"],
            "material": p["material"],
            "est_cost_eur": cost_eur,
            "total_area_m2": area_m2,
            "headline": headline,
            "heatmaps": heatmaps,
        }

    docs_dir = BASE / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    out_path = docs_dir / "demo_data.json"
    out_path.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"Exported {out_path} ({out_path.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
