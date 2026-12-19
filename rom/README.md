# `rom/` — Tier 3b: Greedy Reduced Basis Method & Adjoint Sensitivity

Accelerates 3D Helmholtz frequency sweeps by **~5,000×** (milliseconds instead of minutes) using the affine FEM matrices (`K`, `M`, `B_<id>`) exported by `solver/`, while maintaining rigorous residual-based error control.

## Files
- **`pod_galerkin.py`** — Core POD-Galerkin projection, `solve_rom()`, and Python implementations of `evaluate_admittance()` (matching `solver/src/main.cc` to `< 1e-8` across `porous_efm`, `slotted_resonant`, and `radiation_aperture`).
- **`greedy_rbm.py`** — Residual-driven Greedy Reduced Basis builder (`build_greedy_rom`) that adaptively selects `deal.II` snapshot frequencies until the dual-norm residual falls below tolerance (`~0.0003 dB` on held-out frequencies).
- **`adjoint_enrich.py`** — Goal-oriented adjoint enrichment at the listening seat (`probe_id`) plus analytical surface sensitivity gradients $|\partial p_{\text{seat}} / \partial \beta_j|$ used to rank walls and guide user questions.
- **`uncertainty_bounds.py`** — Monte Carlo Greedy RBM uncertainty propagator (`ISS-12`) computing 10th–90th percentile SPL confidence bands from material-classification uncertainty (`room.json` `material_confidence`).
