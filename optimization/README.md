# `optimization/` — Tier 4: Acoustic Treatment, Seating & Echo Optimization

Turns 3D FEM/ROM physics into concrete, consumer-friendly recommendations across both **low-frequency bass (`30–250 Hz`)** and **mid/high-frequency speech & music (`125 Hz – 4 kHz`)**.

## Files
- **`optimize_panels.py`** — Multi-criteria panel placement optimizer (seat bass peak, bass flatness, domain peak, budget) with live residual-triggered ROM enrichment and automatic `deal.II` verification.
- **`recommend_objects.py`** — Everyday household furniture & acoustic object recommender (bookshelves, wall art/panels, wood-slat panels, rugs, curtains, corner bass traps) combining adjoint ROM bass impact, Eyring $RT_{60}$, and flutter-echo detection.
- **`zero_budget.py`** — Zero-budget best listening-seat finder (`€0`) scanning ear-height ROM fields with zero extra FEM solves.
- **`rt60_midhigh.py`** — Octave-band Sabine & Eyring reverberation time ($RT_{60}$), Schroeder crossover frequency, parallel-wall flutter-echo check, and pain-point routing (`ISS-13`).
- **`seat_metrics.py`** — Combines low-frequency ROM seat metrics and mid/high $RT_{60}$ into plain-English headline scores.
- **`render_heatmaps.py`** — Automated headless before/after/delta 2D SPL slice renderer (horizontal XY and vertical YZ/gable views).
