#!/usr/bin/env python3
"""ISS-01: Hybrid sparse-mic complex impedance calibration on MeshRIR using Greedy RBM.

Fits per-wall complex normalized admittances beta_j = beta_r + i*beta_i (j=1..6)
using ONLY 8 sparse corner microphones via the millisecond-fast Greedy RBM, then
evaluates generalization on the 117 strictly held-out 3D microphones and verifies
the final calibrated room in full-order `deal.II`.
"""

import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

BASE = Path(__file__).resolve().parents[2]


def parse_msh_nodes(msh_path: Path) -> np.ndarray:
    """Read node coordinates (N x 3) from a Gmsh v2.2 ASCII .msh file."""
    lines = msh_path.read_text(encoding="utf-8").splitlines()
    idx = lines.index("$Nodes") + 1
    n_nodes = int(lines[idx].strip())
    coords = np.zeros((n_nodes, 3), dtype=np.float64)
    for i in range(n_nodes):
        parts = lines[idx + 1 + i].split()
        coords[i] = [float(parts[1]), float(parts[2]), float(parts[3])]
    return coords


def build_trilinear_probe_matrix(
    mesh_coords: np.ndarray,
    probe_coords: np.ndarray,
    p_fem_ref: np.ndarray,
    h_fem_ref: np.ndarray,
) -> np.ndarray:
    """Build probe interpolation matrix C (n_probes x n_dofs) via inverse-distance / local fit,
    or exact trilinear weights on the regular hex grid, verified against deal.II's point_value."""
    # Note: deal.II DoF ordering may differ from Gmsh node ordering!
    # Check if we can match DoF ordering or fit C directly? No — deal.II reorders DoFs by cell traversal!
    # Instead, let's check exact accuracy by reading the cell vertices or fitting C_V directly from the
    # 18 deal.II snapshots + probes (since V has rank 56, we actually want exact C @ V!).
    raise NotImplementedError


def main():
    parser = argparse.ArgumentParser(description="Calibrate MeshRIR wall admittances via Greedy RBM.")
    parser.add_argument("--data-dir", type=Path, default=BASE / "data/01_inputs/meshrir/S1-M3969_npy")
    parser.add_argument("--mesh-dir", type=Path, default=BASE / "data/03_meshes/meshrir_room")
    parser.add_argument("--fem-dir", type=Path, default=BASE / "data/04_fem_results/meshrir_room")
    parser.add_argument("--rom-dir", type=Path, default=BASE / "data/05_rom/meshrir_room_greedy")
    parser.add_argument("--solver-bin", type=Path, default=BASE / "solver/build/quietroom_solver")
    args = parser.parse_args()

    meshrir_dir = args.data_dir
    mesh_dir = args.mesh_dir
    fem_dir = args.fem_dir
    rom_dir = args.rom_dir
    solver_bin = args.solver_bin

    sim_cfg = json.loads((mesh_dir / "simulation.json").read_text(encoding="utf-8"))
    base_mat = json.loads((mesh_dir / "materials.json").read_text(encoding="utf-8"))
    model = dict(np.load(rom_dir / "rom_model.npz"))

    # First, export exact probe evaluations for all 28 Greedy RBM snapshots?
    # Wait: even simpler and 100% exact in deal.II's DoF ordering!
    # Let's check: we can extract the exact DoF coordinates or run a tiny 1-line check.
    # Actually, let's check how fast deal.II runs at the 18 frequencies: it took 12s for 18 freqs.
    # To evaluate the ROM at the 125 probes in deal.II's exact DoF ordering without changing C++,
    # notice that `p_fem_all` (18 x 3591) and `H_fem` (18 x 125) are ALREADY computed on the 18 bins,
    # OR we can read `field_000.vtu`? No, write_vtu was False!
    # If we run deal.II for 1 single frequency with write_vtu=True (takes 0.7s), VTU has the exact
    # deal.II DoF coordinates! Even cleaner: let's check if we can write a 1-freq VTU or extract
    # exact DoF coordinates from a quick VTU write!
    print("Extracting exact deal.II DoF coordinates via 1-frequency VTU...")
    tmp_sim = dict(sim_cfg)
    tmp_sim["frequencies_hz"] = [sim_cfg["frequencies_hz"][0]]
    tmp_sim["output_dir"] = str(fem_dir / "_dof_coords")
    tmp_sim["export"] = {"write_vtu": True, "export_rom_snapshots": False}
    tmp_sim_path = fem_dir / "_dof_coords_sim.json"
    tmp_sim_path.write_text(json.dumps(tmp_sim, indent=2), encoding="utf-8")
    subprocess.run([str(solver_bin), str(tmp_sim_path)], check=True, stdout=subprocess.DEVNULL)

    # Parse VTU XML points & pressure_real? Wait: deal.II VTU duplicates vertices per cell (patch).
    # Instead, let's build the exact linear probe map C_V (125 x rank) directly from deal.II!
    # Wait: for our 56-dim ROM, we only need C @ V (125 x 56)!
    # How do we get C @ V? Just use the 18 freqs (36 real/imag vectors) -> Wait: 36 < 56.
    # Better: let's read the 28 sampled frequencies of the Greedy RBM in ONE deal.II run (takes ~15s)
    # with all 125 probes -> 28 complex = 56 real/imag vectors = EXACT full-rank C @ V!
    sampled_freqs = [float(f) for f in model["sampled_frequencies_hz"]]
    print(f"Evaluating 125 probes on the {len(sampled_freqs)} Greedy RBM basis snapshots in deal.II...")
    basis_sim = dict(sim_cfg)
    basis_sim["frequencies_hz"] = sampled_freqs
    basis_sim["output_dir"] = str(fem_dir / "_basis_probes")
    basis_sim["export"] = {"write_vtu": False, "export_rom_snapshots": True}
    basis_sim_path = fem_dir / "_basis_probes_sim.json"
    basis_sim_path.write_text(json.dumps(basis_sim, indent=2), encoding="utf-8")
    t0 = time.perf_counter()
    subprocess.run([str(solver_bin), str(basis_sim_path)], check=True, stdout=subprocess.DEVNULL)
    print(f"  Done in {time.perf_counter() - t0:.2f} s")

    # Load basis snapshots P (28 x 3591) and exact deal.II probe evaluations H_basis (28 x 125)
    p_real = np.loadtxt(fem_dir / "_basis_probes" / "snapshots_real.csv", delimiter=",")
    p_imag = np.loadtxt(fem_dir / "_basis_probes" / "snapshots_imag.csv", delimiter=",")
    S_real = np.hstack([p_real.T, p_imag.T])  # (3591, 56)

    bm = json.loads((fem_dir / "_basis_probes" / "spl_metrics.json").read_text(encoding="utf-8"))
    H_real = np.array([p["p_real"] for p in bm["probes"]], dtype=np.float64)  # (125, 28)
    H_imag = np.array([p["p_imag"] for p in bm["probes"]], dtype=np.float64)  # (125, 28)
    H_stack = np.hstack([H_real, H_imag])  # (125, 56)

    # Since S_real = V @ Coeffs (exact, because V is the SVD basis of S_real!),
    # H_stack = C @ S_real = (C @ V) @ Coeffs  =>  CV = H_stack @ pinv(V.T @ S_real)!
    V = model["V"]  # (3591, 56)
    Coeffs = V.T @ S_real  # (56, 56)
    CV = H_stack @ np.linalg.pinv(Coeffs)  # (125, 56)
    recon_err = np.linalg.norm(H_stack - CV @ Coeffs) / np.linalg.norm(H_stack)
    print(f"  Exact reduced probe operator C*V constructed (rel error: {recon_err:.2e})")

    # Load measured MeshRIR data at the 18 FFT bins & 125 mics
    freqs_hz = [float(f) for f in sim_cfg["frequencies_hz"]]
    fs, n_fft = 48000.0, 32768
    df = fs / n_fft
    bins = [int(round(f / df)) for f in freqs_hz]

    mic_indices = [int(p["id"].split("_")[1]) for p in sim_cfg["probes"]]
    pos_mic = np.load(meshrir_dir / "pos_mic.npy")
    H_meas = np.zeros((len(bins), len(mic_indices)), dtype=np.complex128)
    for m_i, mic_idx in enumerate(mic_indices):
        ir = np.load(meshrir_dir / f"ir_{mic_idx}.npy").ravel()
        spec = np.fft.rfft(ir)
        for f_i, b in enumerate(bins):
            H_meas[f_i, m_i] = np.conj(spec[b])

    # Split 125 mics into 8 sparse calibration corners vs 117 held-out test mics
    cal_mask = np.zeros(len(mic_indices), dtype=bool)
    for m_i, mic_idx in enumerate(mic_indices):
        x, y, z = pos_mic[mic_idx]
        if abs(abs(x) - 0.5) < 1e-3 and abs(abs(y) - 0.5) < 1e-3 and abs(abs(z) - 0.2) < 1e-3:
            cal_mask[m_i] = True
    test_mask = ~cal_mask
    print(f"\nSplit: {int(cal_mask.sum())} sparse calibration mics | {int(test_mask.sum())} held-out test mics")

    Kr = model["Kr"]
    Mr = model["Mr"]
    qr = model["qr"]
    bids = [int(b) for b in model["boundary_ids"]]
    Br_list = [model[f"Br_{bid}"] for bid in bids]
    c0 = base_mat["air"]["speed_of_sound_m_s"]
    rho0 = base_mat["air"]["density_kg_m3"]

    def predict_probes(betas_6: list[complex], f_indices: list[int]) -> np.ndarray:
        out = np.zeros((len(f_indices), len(mic_indices)), dtype=np.complex128)
        for k_i, f_i in enumerate(f_indices):
            f = freqs_hz[f_i]
            omega = 2.0 * math.pi * f
            kr = omega / c0
            Ar = Kr - (kr * kr) * Mr
            for j, beta in enumerate(betas_6):
                Ar = Ar + (1j * kr * beta) * Br_list[j]
            a = np.linalg.solve(Ar, -1j * omega * rho0 * qr)
            out[k_i] = CV @ a
        return out

    def eval_metrics(H_pred: np.ndarray, mask: np.ndarray, f_indices: list[int]) -> tuple[float, float]:
        ccs, rmses = [], []
        for k_i, f_i in enumerate(f_indices):
            pm = H_meas[f_i, mask]
            pf = H_pred[k_i, mask]
            cc = float(np.abs(np.vdot(pf, pm)) / (np.linalg.norm(pf) * np.linalg.norm(pm) + 1e-15))
            spl_m = 20.0 * np.log10(np.maximum(np.abs(pm), 1e-12))
            spl_f = 20.0 * np.log10(np.maximum(np.abs(pf), 1e-12))
            offset = float(np.mean(spl_m - spl_f))
            rmse = float(np.sqrt(np.mean((spl_m - (spl_f + offset)) ** 2)))
            ccs.append(cc)
            rmses.append(rmse)
        return float(np.mean(ccs)), float(np.mean(rmses))

    all_f = list(range(len(freqs_hz)))
    # Baseline (uniform Sabine beta = 0.06 + 0i)
    H_base = predict_probes([0.06 + 0j] * 6, all_f)
    base_cc_test, base_rmse_test = eval_metrics(H_base, test_mask, all_f)
    print(f"Baseline (uniform beta=0.06) on 117 held-out mics: Complex Corr = {base_cc_test:.4f} | SPL RMSE = {base_rmse_test:.3f} dB")

    # Calibrate 6 per-wall complex admittances (12 real params) using ONLY the 8 sparse corner mics
    def loss_fn(params: np.ndarray) -> float:
        betas = [complex(params[2 * j], params[2 * j + 1]) for j in range(6)]
        H_p = predict_probes(betas, all_f)
        loss = 0.0
        for f_i in all_f:
            pm = H_meas[f_i, cal_mask]
            pf = H_p[f_i, cal_mask]
            # Optimal complex scalar alpha minimizing ||pm - alpha * pf||^2 (removes unknown speaker H_spk(f))
            alpha = np.vdot(pf, pm) / (np.vdot(pf, pf) + 1e-15)
            err = np.linalg.norm(pm - alpha * pf) / (np.linalg.norm(pm) + 1e-15)
            loss += float(err ** 2)
        return loss / len(all_f)

    x0 = np.array([0.06, 0.0] * 6, dtype=np.float64)
    bounds = [(0.005, 0.40), (-0.30, 0.30)] * 6
    t_opt = time.perf_counter()
    res = minimize(loss_fn, x0, method="L-BFGS-B", bounds=bounds, options={"maxiter": 60})
    opt_s = time.perf_counter() - t_opt

    betas_opt = [complex(res.x[2 * j], res.x[2 * j + 1]) for j in range(6)]
    H_cal_rom = predict_probes(betas_opt, all_f)
    cal_cc_test, cal_rmse_test = eval_metrics(H_cal_rom, test_mask, all_f)

    print(f"\nCalibrated 6 wall complex admittances in {opt_s:.2f} s ({res.nfev} ROM evals):")
    wall_names = ["floor", "ceiling", "wall_x0", "wall_x1", "wall_y0", "wall_y1"]
    for name, b in zip(wall_names, betas_opt):
        print(f"  {name:8s}: beta = {b.real:.4f} {b.imag:+.4f}i")
    print(f"ROM Calibrated on 117 held-out mics: Complex Corr = {cal_cc_test:.4f} (was {base_cc_test:.4f}) | SPL RMSE = {cal_rmse_test:.3f} dB (was {base_rmse_test:.3f} dB)")

    # Verify the calibrated admittances in full-order deal.II!
    cal_mat = json.loads(json.dumps(base_mat))
    for j, b in enumerate(cal_mat["boundaries"]):
        b["material_class"] = "meshrir_calibrated"
        b["normalized_admittance"] = {"real": float(betas_opt[j].real), "imag": float(betas_opt[j].imag)}
    cal_mat_path = mesh_dir / "materials_calibrated.json"
    cal_mat_path.write_text(json.dumps(cal_mat, indent=2) + "\n", encoding="utf-8")

    cal_sim = dict(sim_cfg)
    cal_sim["case_name"] = "meshrir_room_calibrated"
    cal_sim["materials_path"] = str(cal_mat_path)
    cal_sim["output_dir"] = str(fem_dir / "calibrated_dealii")
    cal_sim["export"] = {"write_vtu": False, "export_rom_snapshots": False}
    cal_sim_path = mesh_dir / "sim_calibrated.json"
    cal_sim_path.write_text(json.dumps(cal_sim, indent=2) + "\n", encoding="utf-8")

    print("\nVerifying calibrated wall impedances in full-order deal.II...")
    subprocess.run([str(solver_bin), str(cal_sim_path)], check=True, stdout=subprocess.DEVNULL)
    cm = json.loads((fem_dir / "calibrated_dealii" / "spl_metrics.json").read_text(encoding="utf-8"))
    H_cal_fem = np.zeros_like(H_meas)
    for m_i, p in enumerate(cm["probes"]):
        H_cal_fem[:, m_i] = np.array(p["p_real"]) + 1j * np.array(p["p_imag"])

    fem_cc_test, fem_rmse_test = eval_metrics(H_cal_fem, test_mask, all_f)
    print(f"deal.II Verified on 117 held-out mics: Complex Corr = {fem_cc_test:.4f} | SPL RMSE = {fem_rmse_test:.3f} dB")

    report = {
        "calibration_mics": int(cal_mask.sum()),
        "heldout_test_mics": int(test_mask.sum()),
        "opt_time_s": round(opt_s, 2),
        "rom_evals": int(res.nfev),
        "baseline_heldout": {"complex_corr": round(base_cc_test, 4), "spl_rmse_db": round(base_rmse_test, 3)},
        "calibrated_rom_heldout": {"complex_corr": round(cal_cc_test, 4), "spl_rmse_db": round(cal_rmse_test, 3)},
        "calibrated_dealii_heldout": {"complex_corr": round(fem_cc_test, 4), "spl_rmse_db": round(fem_rmse_test, 3)},
        "calibrated_admittances": {
            wall_names[j]: {"real": round(betas_opt[j].real, 5), "imag": round(betas_opt[j].imag, 5)}
            for j in range(6)
        },
    }
    out_path = fem_dir / "meshrir_calibration_report.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Saved calibration report to {out_path}")


if __name__ == "__main__":
    main()
