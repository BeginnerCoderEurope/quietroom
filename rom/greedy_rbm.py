#!/usr/bin/env python3
"""Greedy Reduced Basis Method (RBM) with residual-based a posteriori error indicator.

Starts from an initial deal.II FEM run (operators + coarse snapshots), evaluates
the exact discrete Helmholtz residual across a dense frequency grid, and
adaptively calls `quietroom_solver` at the worst-case frequencies until the max
relative residual falls below `tol` (or `max_rounds` is reached).
"""

import argparse
import json
import math
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
from scipy.io import mmread

from quietroom_common.paths import resolve_sim_path
from rom.pod_galerkin import evaluate_admittance, load_snapshots, validate_rom


def project_operators(V: np.ndarray, K, M, B_mats: dict, q_rhs: np.ndarray):
    Kr = V.T @ (K @ V)
    Mr = V.T @ (M @ V)
    qr = V.T @ q_rhs
    Br_dict = {bid: V.T @ (B @ V) for bid, B in B_mats.items()}
    return Kr, Mr, Br_dict, qr


def build_basis_from_snapshots(snaps: np.ndarray, svd_tol: float = 1.0e-10) -> np.ndarray:
    S = np.hstack([snaps.real.T, snaps.imag.T])
    U, svals, _ = np.linalg.svd(S, full_matrices=False)
    keep = svals > (svd_tol * svals[0])
    return U[:, keep]


def evaluate_residuals(
    V: np.ndarray,
    K,
    M,
    B_mats: dict,
    q_rhs: np.ndarray,
    Kr: np.ndarray,
    Mr: np.ndarray,
    Br_dict: dict,
    qr: np.ndarray,
    cand_freqs: list[float],
    materials: dict,
) -> np.ndarray:
    """Compute exact relative discrete residual ||f - A V a||_2 / ||f||_2 on cand_freqs."""
    c0 = materials["air"]["speed_of_sound_m_s"]
    rho0 = materials["air"]["density_kg_m3"]
    air_alpha = materials["air"].get("attenuation_alpha_np_per_m_hz", 0.0)
    b_map = {b["physical_id"]: b for b in materials["boundaries"]}
    bids = sorted(B_mats.keys())

    # Precompute full-space operator-basis products KV, MV, B_j V once per round!
    # This makes residual evaluation O(N * r) without sparse matvecs per frequency.
    KV = K @ V
    MV = M @ V
    BV = {bid: B_mats[bid] @ V for bid in bids}
    q_norm = float(np.linalg.norm(q_rhs))

    residuals = np.zeros(len(cand_freqs), dtype=np.float64)
    for i, f in enumerate(cand_freqs):
        omega = 2.0 * math.pi * f
        kr = omega / c0
        ki = air_alpha * f
        k_tilde_sq = complex(kr, -ki) ** 2

        Ar = Kr - k_tilde_sq * Mr
        betas = {}
        for bid in bids:
            if bid in b_map:
                beta = evaluate_admittance(b_map[bid], f, rho0, c0)
                if beta != 0.0:
                    betas[bid] = beta
                    Ar = Ar + (1j * kr * beta) * Br_dict[bid]

        rhs_r = -1j * omega * rho0 * qr
        a = np.linalg.solve(Ar, rhs_r)

        # Exact full-space residual: r = f - (K V a - k_tilde^2 M V a + sum i*k*beta B_j V a)
        Ap = (KV @ a) - k_tilde_sq * (MV @ a)
        for bid, beta in betas.items():
            Ap = Ap + (1j * kr * beta) * (BV[bid] @ a)
        f_vec = (-1j * omega * rho0) * q_rhs
        f_norm = omega * rho0 * q_norm
        residuals[i] = float(np.linalg.norm(f_vec - Ap) / max(f_norm, 1.0e-15))

    return residuals


def select_batch_frequencies(
    cand_freqs: list[float],
    residuals: np.ndarray,
    already_sampled: set[float],
    batch_size: int,
    min_sep_hz: float,
    tol: float,
) -> list[float]:
    order = np.argsort(residuals)[::-1]
    selected = []
    for idx in order:
        if residuals[idx] < tol:
            break
        f = cand_freqs[idx]
        if any(abs(f - s) < 1.0e-6 for s in already_sampled):
            continue
        if any(abs(f - s) < min_sep_hz for s in selected):
            continue
        selected.append(f)
        if len(selected) >= batch_size:
            break
    return sorted(selected)


def run_dealii_batch(solver_bin: Path, base_sim_cfg: dict, freqs: list[float]) -> np.ndarray:
    with tempfile.TemporaryDirectory(prefix="quietroom_greedy_") as tmp:
        tmp_dir = Path(tmp)
        sim_cfg = dict(base_sim_cfg)
        sim_cfg["case_name"] = "greedy_batch"
        sim_cfg["output_dir"] = str(tmp_dir / "out")
        sim_cfg["frequencies_hz"] = freqs
        sim_cfg["export"] = {"write_vtu": False, "export_rom_snapshots": True}

        sim_path = tmp_dir / "sim_batch.json"
        sim_path.write_text(json.dumps(sim_cfg, indent=2), encoding="utf-8")

        subprocess.run(
            [str(solver_bin), str(sim_path)],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        return load_snapshots(tmp_dir / "out")


def main():
    parser = argparse.ArgumentParser(description="Build Greedy RBM with a posteriori residual control.")
    parser.add_argument("--base-sim", type=Path, required=True, help="Initial deal.II simulation.json")
    parser.add_argument("--solver-bin", type=Path, required=True, help="Path to quietroom_solver binary")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory for greedy ROM")
    parser.add_argument("--f-min", type=float, default=20.0)
    parser.add_argument("--f-max", type=float, default=200.0)
    parser.add_argument("--f-step", type=float, default=1.0)
    parser.add_argument("--tol", type=float, default=1.0e-2, help="Target max relative residual")
    parser.add_argument("--batch-size", type=int, default=6, help="Worst-case freqs added per round")
    parser.add_argument("--min-sep-hz", type=float, default=3.0, help="Min spacing inside one batch")
    parser.add_argument("--max-rounds", type=int, default=8)
    args = parser.parse_args()

    t_start = time.perf_counter()
    base_sim = json.loads(args.base_sim.read_text(encoding="utf-8"))
    base_sim["mesh_path"] = str(resolve_sim_path(args.base_sim, base_sim["mesh_path"]))
    base_sim["materials_path"] = str(resolve_sim_path(args.base_sim, base_sim["materials_path"]))
    materials = json.loads(Path(base_sim["materials_path"]).read_text(encoding="utf-8"))
    fem_dir = resolve_sim_path(args.base_sim, base_sim["output_dir"])
    ops_dir = fem_dir / "rom_operators"

    K = mmread(ops_dir / "K.mtx").tocsr()
    M = mmread(ops_dir / "M.mtx").tocsr()
    q_rhs = np.loadtxt(ops_dir / "source_shape_rhs.csv")
    B_mats = {int(p.stem.split("_")[1]): mmread(p).tocsr() for p in sorted(ops_dir.glob("B_*.mtx"))}

    snaps = load_snapshots(fem_dir)
    sampled_freqs = set(float(f) for f in base_sim["frequencies_hz"])
    cand_freqs = [round(args.f_min + i * args.f_step, 6)
                  for i in range(int(round((args.f_max - args.f_min) / args.f_step)) + 1)]

    history = []
    V = build_basis_from_snapshots(snaps)
    Kr, Mr, Br_dict, qr = project_operators(V, K, M, B_mats, q_rhs)

    for rnd in range(args.max_rounds + 1):
        t_res = time.perf_counter()
        residuals = evaluate_residuals(V, K, M, B_mats, q_rhs, Kr, Mr, Br_dict, qr, cand_freqs, materials)
        res_ms = (time.perf_counter() - t_res) * 1000.0

        max_idx = int(np.argmax(residuals))
        max_res = float(residuals[max_idx])
        max_freq = cand_freqs[max_idx]
        mean_res = float(np.mean(residuals))

        print(
            f"Round {rnd:2d} | snaps={len(sampled_freqs):3d} | rank={V.shape[1]:3d} "
            f"| max_res={max_res:.3e} @ {max_freq:5.1f} Hz | mean_res={mean_res:.3e} "
            f"(res eval: {res_ms:.1f} ms)"
        )
        history.append({
            "round": rnd,
            "n_snapshots": len(sampled_freqs),
            "rank": int(V.shape[1]),
            "max_rel_residual": max_res,
            "max_residual_freq_hz": max_freq,
            "mean_rel_residual": mean_res,
        })

        if max_res <= args.tol or rnd == args.max_rounds:
            break

        batch = select_batch_frequencies(
            cand_freqs, residuals, sampled_freqs, args.batch_size, args.min_sep_hz, args.tol
        )
        if not batch:
            break

        print(f"   -> Querying deal.II at {len(batch)} freqs: {batch}")
        new_snaps = run_dealii_batch(args.solver_bin, base_sim, batch)
        snaps = np.vstack([snaps, new_snaps])
        sampled_freqs.update(batch)

        V = build_basis_from_snapshots(snaps)
        Kr, Mr, Br_dict, qr = project_operators(V, K, M, B_mats, q_rhs)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    save_payload = {
        "V": V,
        "Kr": Kr,
        "Mr": Mr,
        "qr": qr,
        "boundary_ids": np.array(sorted(Br_dict.keys()), dtype=np.int32),
        "sampled_frequencies_hz": np.array(sorted(sampled_freqs), dtype=np.float64),
    }
    for bid, Br in Br_dict.items():
        save_payload[f"Br_{bid}"] = Br

    model_path = args.out_dir / "rom_model.npz"
    np.savez(model_path, **save_payload)

    meta = {
        "total_build_s": round(time.perf_counter() - t_start, 2),
        "tol": args.tol,
        "final_rank": int(V.shape[1]),
        "final_n_snapshots": len(sampled_freqs),
        "sampled_frequencies_hz": sorted(sampled_freqs),
        "history": history,
    }
    (args.out_dir / "greedy_history.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved Greedy RBM to {model_path} (total time: {meta['total_build_s']} s)")


if __name__ == "__main__":
    main()
