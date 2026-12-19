#!/usr/bin/env python3
"""ISS-06: Adjoint / goal-oriented basis enrichment & listening-seat sensitivity ranking.

Uses the exact symmetric Helmholtz affine operators (K, M, B_j) and listener probe
functional g_probe exported by deal.II to:
  1. Solve dual/adjoint snapshots A(omega) * lambda = g_probe at key frequencies
     and enrich the reduced basis V so probe-level SPL accuracy is superconvergent.
  2. Store projected probe functionals `g_<probe_id>` inside `rom_model.npz` so
     `optimization/` can evaluate exact listening-seat SPL in < 0.1 ms.
  3. Compute exact analytical sensitivities |d p_seat / d beta_j| = |i k lambda^T B_j p|
     to rank which wall/roof zones matter most at the listening seat.
"""

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np
from scipy.io import mmread
from scipy.sparse.linalg import spsolve

from rom.greedy_rbm import project_operators
from rom.pod_galerkin import evaluate_admittance


def main():
    parser = argparse.ArgumentParser(description="Enrich Greedy RBM with listener-seat adjoint snapshots.")
    parser.add_argument("--fem-dir", type=Path, required=True, help="deal.II output dir containing rom_operators/")
    parser.add_argument("--materials", type=Path, required=True, help="Baseline materials.json")
    parser.add_argument("--rom-in", type=Path, required=True, help="Input rom_model.npz")
    parser.add_argument("--rom-out", type=Path, required=True, help="Output adjoint-enriched rom_model.npz")
    parser.add_argument("--probe-id", type=str, required=True, help="Target listening probe id")
    parser.add_argument("--n-adjoint-freqs", type=int, default=12, help="Number of frequencies for adjoint snapshots")
    args = parser.parse_args()

    t0 = time.perf_counter()
    ops_dir = args.fem_dir / "rom_operators"
    K = mmread(ops_dir / "K.mtx").tocsc()
    M = mmread(ops_dir / "M.mtx").tocsc()
    q_rhs = np.loadtxt(ops_dir / "source_shape_rhs.csv")
    B_mats = {int(p.stem.split("_")[1]): mmread(p).tocsc() for p in sorted(ops_dir.glob("B_*.mtx"))}

    # Load all probe functionals exported by deal.II
    probe_vecs = {}
    for p_path in sorted(ops_dir.glob("probe_*_rhs.csv")):
        pid = p_path.stem[len("probe_"):-len("_rhs")]
        probe_vecs[pid] = np.loadtxt(p_path)
    if args.probe_id not in probe_vecs:
        raise ValueError(f"Probe '{args.probe_id}' not found in {ops_dir} (available: {list(probe_vecs.keys())})")
    g_target = probe_vecs[args.probe_id]

    model = dict(np.load(args.rom_in))
    materials = json.loads(args.materials.read_text(encoding="utf-8"))
    c0 = materials["air"]["speed_of_sound_m_s"]
    rho0 = materials["air"]["density_kg_m3"]
    air_alpha = materials["air"].get("attenuation_alpha_np_per_m_hz", 0.0)
    b_map = {b["physical_id"]: b for b in materials["boundaries"]}
    bids = sorted(B_mats.keys())

    sampled = sorted(float(f) for f in model["sampled_frequencies_hz"])
    idxs = np.linspace(0, len(sampled) - 1, min(args.n_adjoint_freqs, len(sampled)), dtype=int)
    adj_freqs = [sampled[i] for i in idxs]

    # Solve exact full-order dual/adjoint snapshots A(omega) * lambda = g_target
    adj_snaps = []
    sensitivities = {bid: 0.0 for bid in bids}
    for f in adj_freqs:
        omega = 2.0 * math.pi * f
        kr = omega / c0
        ki = air_alpha * f
        k_tilde_sq = complex(kr, -ki) ** 2

        A = K.astype(np.complex128) - k_tilde_sq * M.astype(np.complex128)
        for bid in bids:
            if bid in b_map:
                beta = evaluate_admittance(b_map[bid], f, rho0, c0)
                if beta != 0.0:
                    A = A + (1j * kr * beta) * B_mats[bid].astype(np.complex128)

        lam = spsolve(A, g_target.astype(np.complex128))
        p_primal = spsolve(A, (-1j * omega * rho0) * q_rhs.astype(np.complex128))
        adj_snaps.append(lam)

        # Analytical sensitivity: |d p_seat / d beta_j| = | -i * k * lambda^T B_j p |
        for bid in bids:
            sens = abs(-1j * kr * np.dot(lam, B_mats[bid] @ p_primal))
            sensitivities[bid] += float(sens)

    adj_mat = np.vstack(adj_snaps)  # (n_adj, n_dofs)
    V_old = model["V"]
    S_aug = np.hstack([V_old, adj_mat.real.T, adj_mat.imag.T])
    U, svals, _ = np.linalg.svd(S_aug, full_matrices=False)
    V_new = U[:, svals > 1.0e-10 * svals[0]]

    Kr, Mr, Br_new, qr = project_operators(V_new, K, M, B_mats, q_rhs)

    payload = dict(model)
    payload["V"] = V_new
    payload["Kr"] = Kr
    payload["Mr"] = Mr
    payload["qr"] = qr
    payload["probe_ids"] = np.array(sorted(probe_vecs.keys()))
    for bid, Br in Br_new.items():
        payload[f"Br_{bid}"] = Br
    for pid, g_vec in probe_vecs.items():
        payload[f"gr_{pid}"] = V_new.T @ g_vec

    args.rom_out.parent.mkdir(parents=True, exist_ok=True)
    np.savez(args.rom_out, **payload)
    elapsed_s = time.perf_counter() - t0

    # Print sensitivity ranking
    name_map = {b["physical_id"]: b["name"] for b in materials["boundaries"]}
    ranked = sorted(sensitivities.items(), key=lambda kv: kv[1], reverse=True)
    total_s = sum(v for _, v in ranked) + 1e-15

    print(f"Adjoint-enriched ROM for probe '{args.probe_id}' in {elapsed_s:.2f} s:")
    print(f"  Rank: {V_old.shape[1]} -> {V_new.shape[1]} (+{len(adj_freqs)} dual/adjoint snapshots)")
    print(f"  Analytical boundary sensitivity ranking at '{args.probe_id}':")
    for bid, val in ranked:
        print(f"    ID {bid:2d} ({name_map.get(bid, str(bid)):16s}): {100.0 * val / total_s:5.1f}% relative impact")
    print(f"  Saved to: {args.rom_out}")


if __name__ == "__main__":
    main()
