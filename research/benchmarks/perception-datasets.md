# QuietRoom Perception Dataset Survey (2020–2026)

Survey of open and academic indoor datasets for benchmarking **Tier 1 (`perception/`)**: turning 1–5 consumer room photos + 1 reference dimension into a validated `schemas/room.schema.json` file.

## Executive Summary

No single open dataset covers all `room.schema.json` fields (consumer photos → L-shaped 2D floor polygons + gable/shed roofs + carpets/windows/doors + 3D furniture boxes + acoustic material classes + real RIRs). Almost all high-value real 3D indoor sets (ScanNet++, ARKitScenes, Matterport3D, ZInD, Structured3D) require gated/non-commercial registration.

QuietRoom therefore uses a **composited benchmark strategy**:
1. **Synthetic / parametric pack:** Own 20–50 room `room.json` → rendered-image pack covering gable/shed roofs, L-shapes, carpets, windows, doors, and furniture (since public indoor RGB-D sets overwhelmingly assume flat ceilings).
2. **Real-photo layout & furniture generalization:** Subsampled multi-view frames from **ScanNet++** and **ARKitScenes** (normalized by 1 reference dimension) + **ZInD** for L-shaped floor plans.
3. **Materials & end-to-end photo-to-acoustics:** **MINC** / **3D CoMPaT** for material labels; **RAF** (paired EyefulTower photos + 3D meshes + real RIRs) and **MeshRIR** for end-to-end physics validation.

---

## Dataset Comparison Matrix

| Dataset Name & Year | Access / Size | What's Included | Key Limitation for QuietRoom | Best Role in QuietRoom |
| --- | --- | --- | --- | --- |
| **ScanNet++** (2023; v2 2025–2026) | Gated academic; ~132 GB–1.5 TB | Real indoor RGB (DSLR & iPhone), LiDAR depth, 6DoF poses, high-res 3D meshes, semantics | No parametric `footprint_m` or roof-pitch schema; no RIRs | Primary real-world VLM layout & furniture-box benchmark (subsample 1–5 frames) |
| **ARKitScenes** (2021; LabelMaker 2025) | Gated / terms-based; large multi-seq | Real home RGB-D, iPad LiDAR/IMU, 3D oriented furniture boxes (17 classes); dense semantics | Pose/gravity quirks; no gable/shed roof tags or RIRs | Cluttered real residential furniture & metric-scale stress test |
| **Matterport3D** (2017; via SoundSpaces) | Gated academic agreement | Real building meshes, RGB-D panoramas, semantics; 16.7M simulated RIRs in SoundSpaces | Panoramas rather than casual phone shots; simulated RIRs | Geometry-to-acoustics baseline with SoundSpaces |
| **Structured3D** (2020) | Agreement form; 3.5K houses / ~22K rooms | Photorealistic renders, 2D/3D room layouts, planes, 3D boxes, semantics, normals | Synthetic domain gap; mostly Manhattan/flat ceilings; no RIRs | VLM schema-compliance training for walls, openings, and boxes |
| **ZInD** (Zillow Indoor, 2021) | Gated non-commercial; ~40 GB | 1,500+ real homes, 360° panoramas, 2D floor plans, doors/windows, cuboid & L-shapes | Mostly unfurnished, flat-ceiling assumption, panoramas; no RIRs | Non-rectangular / L-shaped floor-polygon & opening benchmark |
| **CubiCasa5K** (2019) | Open academic (Zenodo; ~105 GB expanded) | ~5,000 2D architectural floorplan drawings with polygon/object annotations | 2D drawings only—no RGB photos, 3D heights, or RIRs | Secondary 2D polygon-parsing check |
| **OpenRooms** (2021) | Research release | Synthetic indoor renders with layout, CAD furniture, lighting, SVBRDF materials | Synthetic only; no RIRs; limited pitched roofs | SVBRDF-to-admittance ($\beta$) material grounding eval |
| **Hypersim** (2021) & **Room Envelopes** (2025) | Open academic releases | 461 synthetic scenes; RGB, depth, normals, semantics; occluded layout-surface depth | Synthetic only; CAD meshes not bundled in all splits; no RIRs | Occluded wall/boundary completion behind sofas/shelves |
| **HouseLayout3D** | Research release | Real-world RGB sets with structural walls, floors, ceilings, doors, windows, stairs | Narrower furniture/material taxonomy; check RIR availability | Multi-view structural layout & opening benchmark |
| **MINC** & **3D CoMPaT** (2022) | Academic releases | Real surface-material patches (MINC) and multi-material part renders (3D CoMPaT) | No room-scale 3D layouts, metric scale, or RIRs | VLM material-classification calibration (carpet vs. hardwood vs. gypsum) |
| **SoundSpaces 1.0 / 2.0** (2020–2022) | Gated with MP3D / Replica | 17.6M simulated RIRs + configurable acoustic simulator | Simulated (not measured); requires base scene access | Geometry-to-acoustics ranking benchmark alongside RAF & MeshRIR |

---

## Key Constraints & Actionable Takeaways

1. **Sloped / Pitched Roofs:** Public indoor RGB-D datasets overwhelmingly assume flat horizontal ceilings. For `shed` and `gable` roofs, generate a **20–50 room synthetic `room.json` → rendered photo validation pack** directly from QuietRoom's own geometry schema.
2. **Acoustic Material Grounding ($\beta$):** No major 3D layout dataset ships with Sabine/ISO admittance tables. Map VLM material labels via a versioned lookup table (`meshing/build_room.py` `MATERIAL_CATALOG`) and attach confidence scores so `deal.II` / `rom/` can run sensitivity bounds when painted drywall vs. concrete is ambiguous.
3. **End-to-End Photo + 3D + Real RIR:** **RAF** (EyefulTower photos + Metashape meshes + real RIRs) remains the single best ungated end-to-end real-world testbed.

## Staged Evaluation Plan for Tier 1 (`perception/`)

- **Stage 1 (Schema & scale):** Synthetic 20–50 room gable/shed/carpet/furniture pack + Structured3D / ZInD (L-shapes).
- **Stage 2 (Real-photo generalization):** Subsampled views from ScanNet++ and ARKitScenes using 1-reference-dimension scaling.
- **Stage 3 (Materials & end-to-end acoustics):** MINC / 3D CoMPaT for material accuracy; **RAF** (with EyefulTower photos) and **MeshRIR** for full-pipeline physics verification.

## References
- [SoundSpaces](https://soundspaces.org/)
- [ARKitScenes (arXiv:2111.08897)](https://arxiv.org/html/2111.08897v3)
- [Real Acoustic Fields (CVPR 2024)](https://cvpr.thecvf.com/virtual/2024/poster/30612)
