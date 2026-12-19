# `research/` — Project Roadmap, Benchmarks, ADRs & Literature

Living research hub tracking QuietRoom's scientific foundations, validation results, architecture decisions, and open issues.

## Key Files & Subfolders
- **`progress.md`** — **Start here for project status.** Tracks all completed milestones (`M01–M52+`), subsystem completion percentages, and open issues (`ISS-*`). Always read before editing.
- **`ux-blueprint.md`** — Product & UX architecture blueprint (pain-point routing, consumer microcopy, progressive disclosure, privacy onboarding).
- **`literature-review.md`** — 2020–2026 acoustic FEM, Greedy RBM, VLM room perception, and real-world RIR dataset survey.
- **`decisions/`** — Architecture Decision Records (`001-rom-strategy.md`, `002-environmental-and-building-priors.md`).
- **`benchmarks/`** — Real-world validation scripts & logs:
  - `validation-log.md` — Living quantitative log of analytical, MeshRIR, RAF, and smartphone tests.
  - `smartphone_measure.py` — Farina exponential sine-sweep generator, deconvolution (`farinas_deconvolve`), octave-band $RT_{60}$, and magnitude-only ROM calibration.
  - `validate_meshrir.py` / `calibrate_meshrir.py` / `validate_raf.py` — Real-world acoustic dataset validation harnesses (MeshRIR & CVPR 2024 RAF).
  - `perception-datasets.md` — Indoor 3D/VLM dataset comparison matrix.
  - `iss25_my_living_room_preregistration.md` — Pre-registered real-room intervention predictions.
- **`prompts/`** — Structured task prompts for upcoming features and audits (`iss-42`, `iss-43`, `ux-audit`).
