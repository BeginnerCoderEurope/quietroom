# ADR 001: Reduced Order Model (ROM) Strategy

- **Date:** 2026-12-19
- **Status:** Accepted
- **Scope:** `rom/`, `solver/` ↔ `rom/` ↔ `optimization/` interface

## Context

QuietRoom solves the 3D frequency-domain Helmholtz PDE in `deal.II` for low-frequency room acoustics (≤ 300–900 Hz) to evaluate standing waves and optimize acoustic panel placement. Running full-order `deal.II` inside an optimization loop (~0.9 s/freq on 4.3k DoFs, scaling up on finer/complex meshes) is too slow for interactive sweeps and multi-panel A/B testing.

In **Test 03** (`research/benchmarks/validation-log.md`), a uniform 5 Hz POD-Galerkin ROM achieved ~5,000× speedup (0.14 ms/freq) and `< 0.06 dB` SPL error below 80 Hz even under unseen Miki `porous_efm` wall treatments, but exhibited up to 62% $L_2$ error (1.34 dB SPL) between 110–192.5 Hz because uniform 5 Hz sampling misses modes as 3D modal density scales with $f^3$.

## Decision

1. **Primary ROM method — Parametric Reduced Basis Method (RBM) with Greedy Sampling:**
   - Leverage the exact affine decomposition exported by `deal.II`:
     $$A(\omega, \boldsymbol{\beta}) = K - \tilde{k}^2 M + i k \sum_j \beta_j(\omega) B_j$$
   - Because each Gmsh `Physical Surface` ID carries a uniform impedance/EFM model per patch, the affine split is exact and requires **no EIM/DEIM**.
   - Drive snapshot selection using a **residual-based *a posteriori* error indicator**:
     $$\eta(\omega, \boldsymbol{\beta}) = \frac{\|\mathbf{f}(\omega) - A(\omega, \boldsymbol{\beta})\, V \mathbf{a}\|_2}{\|\mathbf{f}(\omega)\|_2}$$
     evaluating $\eta$ over a dense frequency grid and querying `deal.II` only at worst-case residual peaks until $\max \eta < \tau$.

2. **Verification Gate:**
   - Because Helmholtz is indefinite, $\eta$ is a reliable *a posteriori* error indicator rather than a strict upper bound (without computing the inf-sup constant).
   - Therefore, any candidate layout exceeding $\tau$ during `optimization/` triggers on-the-fly `deal.II` enrichment, and the **final winning layout is always re-simulated in `deal.II`** for physical verification.

3. **Future Optimization Upgrade (Deferred to `optimization/`):**
   - Subdivide walls/ceiling into candidate panel zones (`Physical IDs`) and add **adjoint/goal-oriented enrichment** for target listener probes when needed.

## Explicitly Deferred / Rejected for Now

- **Time-Domain / Port-Hamiltonian MOR:** Not needed while optimization runs in the frequency domain.
- **DeepONet / Neural Operators:** High per-room training cost and no error certificates; revisit only if optimizing movable 3D furniture geometry (changing the mesh).
- **EIM / DEIM:** Unnecessary while boundary impedance is piecewise-constant per Gmsh Physical ID.
