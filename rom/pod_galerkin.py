#!/usr/bin/env python3
"""Mesh-agnostic POD-Galerkin Reduced Order Model (ROM) for QuietRoom.

Reads affine FEM operators (K, M, B_j, source_shape_rhs) and complex solution
snapshots exported by the deal.II solver, constructs a real orthonormal POD
basis V, projects the operators into an r x r reduced system, and validates
against held-out full-order deal.II simulations (including unseen frequencies
and modified wall absorber impedances).
"""

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np
from scipy.io import mmread

from quietroom_common.paths import resolve_sim_path


def evaluate_admittance(boundary: dict, freq_hz: float, rho0: float, c0: float) -> complex:
    model = boundary["model"]
    if model == "rigid":
        return 0.0 + 0.0j
    if model == "normalized_admittance":
        adm = boundary["normalized_admittance"]
        return complex(adm["real"], adm["imag"])
    if model == "frequency_table":
        table = boundary["frequency_table"]
        if not table:
            return 0.0 + 0.0j
        if freq_hz <= table[0]["freq_hz"]:
            return complex(table[0]["admittance_real"], table[0]["admittance_imag"])
        if freq_hz >= table[-1]["freq_hz"]:
            return complex(table[-1]["admittance_real"], table[-1]["admittance_imag"])
        for i in range(len(table) - 1):
            f0, f1 = table[i]["freq_hz"], table[i + 1]["freq_hz"]
            if f0 <= freq_hz <= f1:
                t = (freq_hz - f0) / (f1 - f0)
                a0 = complex(table[i]["admittance_real"], table[i]["admittance_imag"])
                a1 = complex(table[i + 1]["admittance_real"], table[i + 1]["admittance_imag"])
                return (1.0 - t) * a0 + t * a1
    if model == "porous_efm":
        sigma = boundary["porous_efm"]["flow_resistivity_pa_s_m2"]
        thickness = boundary["porous_efm"]["thickness_m"]
        x = freq_hz / sigma
        z_r = 1.0 + 0.070 * (x ** -0.632)
        z_i = -0.107 * (x ** -0.632)
        zc = rho0 * c0 * complex(z_r, z_i)
        k0 = 2.0 * math.pi * freq_hz / c0
        alpha = k0 * 0.160 * (x ** -0.618)
        beta = k0 * (1.0 + 0.109 * (x ** -0.618))
        gamma = complex(alpha, beta)
        gd = gamma * thickness
        coth_gd = np.cosh(gd) / np.sinh(gd)
        zs = zc * coth_gd
        return (rho0 * c0) / zs
    if model == "slotted_resonant":
        sr = boundary["slotted_resonant"]
        eps = sr["open_area_ratio"]
        t_slat = sr["slat_thickness_m"]
        w_slot = sr["slot_width_m"]
        sigma = sr["backing_flow_resistivity_pa_s_m2"]
        thickness = sr["backing_thickness_m"]

        omega = 2.0 * math.pi * freq_hz
        eta = 1.81e-5
        t_eff = t_slat + 0.85 * w_slot
        r_slot = math.sqrt(2.0 * omega * rho0 * eta) * (t_slat / w_slot + 2.0)
        z_slat = complex(r_slot / eps, (omega * rho0 * t_eff) / eps)

        x = freq_hz / sigma
        z_r = 1.0 + 0.070 * (x ** -0.632)
        z_i = -0.107 * (x ** -0.632)
        zc = rho0 * c0 * complex(z_r, z_i)
        k0 = omega / c0
        alpha = k0 * 0.160 * (x ** -0.618)
        beta = k0 * (1.0 + 0.109 * (x ** -0.618))
        gd = complex(alpha, beta) * thickness
        z_back = zc * (np.cosh(gd) / np.sinh(gd))
        return (rho0 * c0) / (z_slat + z_back)
    if model == "radiation_aperture":
        ra = boundary["radiation_aperture"]
        eps = ra["open_area_ratio"]
        a_eff = ra["effective_radius_m"]
        gap_d = ra["gap_depth_m"]
        gap_w = ra["gap_width_m"]

        omega = 2.0 * math.pi * freq_hz
        k0 = omega / c0
        x = k0 * a_eff
        r1 = (x * x) / (2.0 + x * x)
        x1 = ((8.0 / (3.0 * math.pi)) * x) / (1.0 + (16.0 / (3.0 * math.pi * math.pi)) * x * x)
        z_rad = rho0 * c0 * complex(r1, x1)

        z_slit = 0.0 + 0.0j
        if eps < 0.999 and gap_d > 0.0 and gap_w > 0.0:
            eta = 1.81e-5
            t_eff = gap_d + 0.85 * gap_w
            r_visc = math.sqrt(2.0 * omega * rho0 * eta) * (gap_d / gap_w + 2.0)
            z_slit = complex(r_visc / eps, (omega * rho0 * t_eff) / eps)
        return (rho0 * c0) / (z_slit + z_rad)
    return 0.0 + 0.0j


def compute_domain_rms_spl(p_complex: np.ndarray) -> float:
    p_rms = float(np.sqrt(np.mean(0.5 * (np.abs(p_complex) ** 2))))
    return 20.0 * math.log10(max(p_rms, 1.0e-12) / 20.0e-6)


def load_snapshots(fem_dir: Path) -> np.ndarray:
    p_real = np.loadtxt(fem_dir / "snapshots_real.csv", delimiter=",")
    p_imag = np.loadtxt(fem_dir / "snapshots_imag.csv", delimiter=",")
    if p_real.ndim == 1:
        p_real = p_real[None, :]
        p_imag = p_imag[None, :]
    return p_real + 1j * p_imag  # shape: (n_freqs, n_dofs)


def build_rom(fem_dir: Path, out_dir: Path, energy_tol: float, max_modes: int | None):
    t0 = time.perf_counter()
    ops_dir = fem_dir / "rom_operators"
    K = mmread(ops_dir / "K.mtx").tocsr()
    M = mmread(ops_dir / "M.mtx").tocsr()
    q_rhs = np.loadtxt(ops_dir / "source_shape_rhs.csv")

    B_mats = {}
    for b_path in sorted(ops_dir.glob("B_*.mtx")):
        bid = int(b_path.stem.split("_")[1])
        B_mats[bid] = mmread(b_path).tocsr()

    snaps = load_snapshots(fem_dir)  # (n_snaps, n_dofs)
    # Build real orthonormal POD basis from [Re(P)^T, Im(P)^T]
    S = np.hstack([snaps.real.T, snaps.imag.T])  # (n_dofs, 2 * n_snaps)
    U, svals, _ = np.linalg.svd(S, full_matrices=False)

    energy = np.cumsum(svals ** 2) / np.sum(svals ** 2)
    rank = int(np.searchsorted(energy, 1.0 - energy_tol) + 1)
    if max_modes is not None:
        rank = min(rank, max_modes)
    rank = min(rank, U.shape[1])

    V = U[:, :rank]  # (n_dofs, rank)

    # Project affine operators into r x r reduced space
    Kr = V.T @ (K @ V)
    Mr = V.T @ (M @ V)
    qr = V.T @ q_rhs
    Br_dict = {bid: V.T @ (B @ V) for bid, B in B_mats.items()}

    out_dir.mkdir(parents=True, exist_ok=True)
    save_payload = {
        "V": V,
        "Kr": Kr,
        "Mr": Mr,
        "qr": qr,
        "singular_values": svals,
        "boundary_ids": np.array(sorted(Br_dict.keys()), dtype=np.int32),
    }
    for bid, Br in Br_dict.items():
        save_payload[f"Br_{bid}"] = Br

    model_path = out_dir / "rom_model.npz"
    np.savez(model_path, **save_payload)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    print(f"Built POD-Galerkin ROM in {elapsed_ms:.1f} ms")
    print(f"  Full DoFs: {V.shape[0]} -> Reduced rank: {rank} (retained energy: {energy[rank - 1] * 100:.6f}%)")
    print(f"  Boundary IDs: {sorted(Br_dict.keys())}")
    print(f"  Saved to: {model_path}")


def solve_rom(model: dict, freqs_hz: list[float], materials: dict) -> tuple[np.ndarray, float]:
    V = model["V"]
    Kr = model["Kr"]
    Mr = model["Mr"]
    qr = model["qr"]
    bids = [int(b) for b in model["boundary_ids"]]
    Br_dict = {bid: model[f"Br_{bid}"] for bid in bids}

    c0 = materials["air"]["speed_of_sound_m_s"]
    rho0 = materials["air"]["density_kg_m3"]
    air_alpha = materials["air"].get("attenuation_alpha_np_per_m_hz", 0.0)
    b_map = {b["physical_id"]: b for b in materials["boundaries"]}

    t0 = time.perf_counter()
    preds_reduced = []
    for f in freqs_hz:
        omega = 2.0 * math.pi * f
        kr = omega / c0
        ki = air_alpha * f
        k_tilde_sq = complex(kr, -ki) ** 2

        Ar = Kr - k_tilde_sq * Mr
        for bid in bids:
            if bid in b_map:
                beta = evaluate_admittance(b_map[bid], f, rho0, c0)
                if beta != 0.0:
                    Ar = Ar + (1j * kr * beta) * Br_dict[bid]

        rhs_r = -1j * omega * rho0 * qr
        a = np.linalg.solve(Ar, rhs_r)
        preds_reduced.append(a)
    solve_ms = (time.perf_counter() - t0) * 1000.0

    A_mat = np.vstack(preds_reduced)  # (n_freqs, rank)
    preds_full = A_mat @ V.T          # (n_freqs, n_dofs)
    return preds_full, solve_ms


def validate_rom(model_path: Path, ref_sim_json: Path, report_path: Path):
    model = dict(np.load(model_path))
    sim_cfg = json.loads(ref_sim_json.read_text(encoding="utf-8"))
    materials = json.loads(resolve_sim_path(ref_sim_json, sim_cfg["materials_path"]).read_text(encoding="utf-8"))
    ref_dir = resolve_sim_path(ref_sim_json, sim_cfg["output_dir"])

    freqs = [float(f) for f in sim_cfg["frequencies_hz"]]
    p_fem = load_snapshots(ref_dir)
    p_rom, rom_ms = solve_rom(model, freqs, materials)

    rel_l2_errors = []
    spl_errors_db = []
    for i, f in enumerate(freqs):
        l2_err = float(np.linalg.norm(p_rom[i] - p_fem[i]) / max(np.linalg.norm(p_fem[i]), 1.0e-12))
        spl_fem = compute_domain_rms_spl(p_fem[i])
        spl_rom = compute_domain_rms_spl(p_rom[i])
        spl_err = abs(spl_rom - spl_fem)
        rel_l2_errors.append(l2_err)
        spl_errors_db.append(spl_err)

    report = {
        "case_name": sim_cfg["case_name"],
        "rom_rank": int(model["V"].shape[1]),
        "full_dofs": int(model["V"].shape[0]),
        "n_frequencies": len(freqs),
        "rom_total_solve_ms": round(rom_ms, 3),
        "rom_ms_per_freq": round(rom_ms / len(freqs), 4),
        "mean_rel_l2_error": float(np.mean(rel_l2_errors)),
        "max_rel_l2_error": float(np.max(rel_l2_errors)),
        "mean_spl_error_db": float(np.mean(spl_errors_db)),
        "max_spl_error_db": float(np.max(spl_errors_db)),
        "per_frequency": [
            {
                "freq_hz": freqs[i],
                "rel_l2_error": rel_l2_errors[i],
                "spl_error_db": spl_errors_db[i],
            }
            for i in range(len(freqs))
        ],
    }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"\nValidation [{sim_cfg['case_name']}] (rank={report['rom_rank']} / {report['full_dofs']} DoFs):")
    print(f"  ROM solve time:   {report['rom_total_solve_ms']:.2f} ms total ({report['rom_ms_per_freq']:.3f} ms/freq)")
    print(f"  Mean / Max L2:    {report['mean_rel_l2_error']*100:.3f}% / {report['max_rel_l2_error']*100:.3f}%")
    print(f"  Mean / Max SPL:   {report['mean_spl_error_db']:.4f} dB / {report['max_spl_error_db']:.4f} dB")
    print(f"  Saved report to:  {report_path}")


def main():
    parser = argparse.ArgumentParser(description="Build and validate QuietRoom POD-Galerkin ROM.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build", help="Build POD-Galerkin ROM from deal.II outputs.")
    p_build.add_argument("--fem-dir", type=Path, required=True)
    p_build.add_argument("--out-dir", type=Path, required=True)
    p_build.add_argument("--energy-tol", type=float, default=1.0e-8)
    p_build.add_argument("--max-modes", type=int, default=None)

    p_val = sub.add_parser("validate", help="Validate ROM against a full-order deal.II run.")
    p_val.add_argument("--model", type=Path, required=True)
    p_val.add_argument("--ref-sim", type=Path, required=True)
    p_val.add_argument("--report", type=Path, required=True)

    args = parser.parse_args()
    if args.cmd == "build":
        build_rom(args.fem_dir, args.out_dir, args.energy_tol, args.max_modes)
    elif args.cmd == "validate":
        validate_rom(args.model, args.ref_sim, args.report)


if __name__ == "__main__":
    main()
