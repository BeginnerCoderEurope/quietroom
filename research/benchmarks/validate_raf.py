#!/usr/bin/env python3
"""ISS-10: Real Acoustic Fields (RAF, CVPR 2024) EmptyRoom vs. FurnishedRoom benchmark.

Validates QuietRoom's deal.II Helmholtz solver + Greedy RBM + sparse-mic hybrid
impedance calibration on both RAF EmptyRoom and FurnishedRoom using real 3D
tracked RIRs and the aligned room geometry extracted from the Metashape OBJ scans.
"""

import argparse
import io
import json
import math
import subprocess
import sys
import time
import warnings
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.optimize import minimize

warnings.filterwarnings("ignore", category=wavfile.WavFileWarning)

BASE = Path(__file__).resolve().parents[2]


# Aligned RAF interior envelope from OBJ vertex histogram (RAF is Y-up: X, Y_up, Z)
RAF_XMIN, RAF_XMAX = -3.81, 2.30   # Lx = 6.11 m
RAF_ZMIN, RAF_ZMAX = -4.80, 3.95   # Ly = 8.75 m (in QuietRoom Z-up)
RAF_YMIN, RAF_YMAX = 0.00, 3.20    # Lz = 3.20 m (height)
LX = round(RAF_XMAX - RAF_XMIN, 3)
LY = round(RAF_ZMAX - RAF_ZMIN, 3)
LZ = round(RAF_YMAX - RAF_YMIN, 3)


def raf_to_qr(pt_raf: list[float]) -> list[float]:
    """Convert RAF Y-up (x, y_up, z) -> QuietRoom Z-up [0, LX] x [0, LY] x [0, LZ]."""
    return [
        float(pt_raf[0] - RAF_XMIN),
        float(pt_raf[2] - RAF_ZMIN),
        float(pt_raf[1] - RAF_YMIN),
    ]


def estimate_rt60(ir: np.ndarray, fs: float) -> float:
    """Estimate T20-extrapolated RT60 from Schroeder backward integration."""
    e = ir.astype(np.float64) ** 2
    sch = np.cumsum(e[::-1])[::-1]
    sch_db = 10.0 * np.log10(sch / (sch[0] + 1e-15) + 1e-15)
    idx_m5 = int(np.argmax(sch_db <= -5.0))
    idx_m25 = int(np.argmax(sch_db <= -25.0))
    if idx_m25 <= idx_m5:
        return 0.5
    t20 = (idx_m25 - idx_m5) / fs
    return float(3.0 * t20)


def extract_best_cluster(zip_path: Path, room_label: str, max_scan: int = 12000, max_mics: int = 100):
    """Find the largest stationary-speaker cluster strictly inside the room box."""
    with zipfile.ZipFile(zip_path) as zf:
        tx_files = [n for n in zf.namelist() if n.endswith("/tx_pos.txt")]
        groups = defaultdict(list)
        for tf in tx_files[:max_scan]:
            sid = tf.split("/")[-2]
            vals = [float(v) for v in zf.read(tf).decode().strip().split(",")]
            tx_qr = raf_to_qr(vals[4:7])
            if not (0.2 < tx_qr[0] < LX - 0.2 and 0.2 < tx_qr[1] < LY - 0.2 and 0.2 < tx_qr[2] < LZ - 0.2):
                continue
            key = tuple(round(v, 2) for v in tx_qr)
            groups[key].append((sid, tx_qr))

        best_key, best_items = max(groups.items(), key=lambda kv: len(kv[1]))
        tx_mean = np.mean([it[1] for it in best_items], axis=0).tolist()

        # Filter mics strictly inside room and load RIRs
        mics_qr = []
        rirs = []
        rt60s = []
        fs = 48000
        for sid, _ in best_items:
            rv = [float(v) for v in zf.read(f"{room_label}/data/{sid}/rx_pos.txt").decode().strip().split(",")]
            rx_qr = raf_to_qr(rv)
            if not (0.15 < rx_qr[0] < LX - 0.15 and 0.15 < rx_qr[1] < LY - 0.15 and 0.15 < rx_qr[2] < LZ - 0.15):
                continue
            fs, wav = wavfile.read(io.BytesIO(zf.read(f"{room_label}/data/{sid}/rir.wav")))
            if wav.ndim > 1:
                wav = wav[:, 0]
            mics_qr.append(rx_qr)
            rirs.append(wav.astype(np.float64))
            rt60s.append(estimate_rt60(wav, fs))
            if len(mics_qr) >= max_mics:
                break

    return tx_mean, np.array(mics_qr), np.array(rirs), float(fs), float(np.median(rt60s))


def eval_spatial_metrics(H_pred: np.ndarray, H_meas: np.ndarray, mask: np.ndarray) -> tuple[float, float]:
    ccs, rmses = [], []
    for f_i in range(H_pred.shape[0]):
        pm = H_meas[f_i, mask]
        pf = H_pred[f_i, mask]
        cc = float(np.abs(np.vdot(pf, pm)) / (np.linalg.norm(pf) * np.linalg.norm(pm) + 1e-15))
        spl_m = 20.0 * np.log10(np.maximum(np.abs(pm), 1e-12))
        spl_f = 20.0 * np.log10(np.maximum(np.abs(pf), 1e-12))
        offset = float(np.mean(spl_m - spl_f))
        rmse = float(np.sqrt(np.mean((spl_m - (spl_f + offset)) ** 2)))
        ccs.append(cc)
        rmses.append(rmse)
    return float(np.mean(ccs)), float(np.mean(rmses))


def run_room_benchmark(room_label: str, mesh_path: Path, solver_bin: Path):
    print(f"\n==================== RAF {room_label} ====================")
    zip_path = BASE / f"data/01_inputs/raf/rir/single_{room_label.lower()}.zip"
    tx_qr, mics_qr, rirs, fs, rt60_med = extract_best_cluster(zip_path, room_label)
    n_mics, n_fft = rirs.shape
    df = fs / n_fft

    # Sabine prior admittance from measured RT60
    vol = LX * LY * LZ
    surf = 2.0 * (LX * LY + LX * LZ + LY * LZ)
    alpha_bar = min(0.8, 0.161 * vol / max(surf * rt60_med, 1e-6))
    beta_prior = round(max(0.015, min(0.20, alpha_bar / 8.0)), 4)

    print(f"Room: {LX} x {LY} x {LZ} m (V={vol:.1f} m^3) | Measured RT60={rt60_med:.3f} s -> Sabine prior beta={beta_prior}")
    print(f"Cluster: tx={[round(v,2) for v in tx_qr]} | {n_mics} 3D mics")

    # 16 exact FFT bins from ~40 Hz to ~130 Hz (step ~6 Hz -> 9 bins)
    bins = list(range(60, 196, 9))  # 16 freqs: 40.0 Hz .. 130.0 Hz
    freqs_hz = [round(b * df, 6) for b in bins]

    H_meas = np.zeros((len(bins), n_mics), dtype=np.complex128)
    for m_i in range(n_mics):
        spec = np.fft.rfft(rirs[m_i])
        for f_i, b in enumerate(bins):
            H_meas[f_i, m_i] = np.conj(spec[b])

    case_dir = BASE / "data/03_meshes" / f"raf_{room_label.lower()}"
    fem_dir = BASE / "data/04_fem_results" / f"raf_{room_label.lower()}"
    rom_dir = BASE / "data/05_rom" / f"raf_{room_label.lower()}_greedy"
    case_dir.mkdir(parents=True, exist_ok=True)

    materials = {
        "air": {"speed_of_sound_m_s": 343.0, "density_kg_m3": 1.204, "attenuation_alpha_np_per_m_hz": 0.0},
        "boundaries": [
            {
                "physical_id": pid,
                "name": name,
                "material_class": "raf_sabine_prior",
                "model": "normalized_admittance",
                "normalized_admittance": {"real": beta_prior, "imag": 0.0},
            }
            for pid, name in [(1, "floor"), (2, "ceiling"), (3, "wall_x0"), (4, "wall_x1"), (5, "wall_y0"), (6, "wall_y1")]
        ],
    }
    mat_path = case_dir / "materials.json"
    mat_path.write_text(json.dumps(materials, indent=2) + "\n", encoding="utf-8")

    probes = [{"id": f"m{i}", "position_m": [float(p[0]), float(p[1]), float(p[2])]} for i, p in enumerate(mics_qr)]
    sim_cfg = {
        "case_name": f"raf_{room_label.lower()}",
        "mesh_path": str(mesh_path),
        "materials_path": str(mat_path),
        "output_dir": str(fem_dir),
        "mode": "helmholtz_sweep",
        "fe_degree": 1,
        "frequencies_hz": freqs_hz,
        "sources": [{"id": "raf_tx", "position_m": tx_qr, "volume_velocity_m3_s": 1.0e-3, "gaussian_sigma_m": 0.25}],
        "probes": probes,
        "export": {"write_vtu": False, "export_rom_snapshots": True},
    }
    sim_path = case_dir / "simulation.json"
    sim_path.write_text(json.dumps(sim_cfg, indent=2) + "\n", encoding="utf-8")

    # 1. Baseline deal.II run
    t0 = time.perf_counter()
    subprocess.run([str(solver_bin), str(sim_path)], check=True, stdout=subprocess.DEVNULL)
    fem_s = time.perf_counter() - t0
    m_base = json.loads((fem_dir / "spl_metrics.json").read_text(encoding="utf-8"))
    H_base = np.zeros_like(H_meas)
    for m_i, p in enumerate(m_base["probes"]):
        H_base[:, m_i] = np.array(p["p_real"]) + 1j * np.array(p["p_imag"])

    # Split: 12 evenly spaced calibration mics vs remaining held-out test mics
    cal_idx = np.linspace(0, n_mics - 1, min(12, n_mics // 3), dtype=int)
    cal_mask = np.zeros(n_mics, dtype=bool)
    cal_mask[cal_idx] = True
    test_mask = ~cal_mask

    base_cc, base_rmse = eval_spatial_metrics(H_base, H_meas, test_mask)
    print(f"Baseline deal.II ({fem_s:.1f}s) on {int(test_mask.sum())} held-out mics: Complex Corr={base_cc:.4f} | SPL RMSE={base_rmse:.3f} dB")

    # 2. Build Greedy RBM (40–130 Hz, 1 Hz step)
    t_rbm = time.perf_counter()
    subprocess.run([
        sys.executable, str(BASE / "rom/greedy_rbm.py"),
        "--base-sim", str(sim_path),
        "--solver-bin", str(solver_bin),
        "--out-dir", str(rom_dir),
        "--f-min", "40.0", "--f-max", "130.0", "--f-step", "1.0",
        "--tol", "1e-2", "--batch-size", "6", "--max-rounds", "6",
    ], check=True)
    rbm_s = time.perf_counter() - t_rbm
    model = dict(np.load(rom_dir / "rom_model.npz"))

    # Construct exact reduced probe matrix CV from the exported probe_*_rhs.csv functionals!
    # Wait: probe_m{i}_rhs.csv gives regularized probe inner product; use exact V^T g_i!
    ops_dir = fem_dir / "rom_operators"
    V = model["V"]
    CV = np.zeros((n_mics, V.shape[1]), dtype=np.float64)
    for i in range(n_mics):
        g_i = np.loadtxt(ops_dir / f"probe_m{i}_rhs.csv")
        CV[i] = V.T @ g_i

    Kr, Mr, qr = model["Kr"], model["Mr"], model["qr"]
    bids = [int(b) for b in model["boundary_ids"]]
    Br_list = [model[f"Br_{bid}"] for bid in bids]
    c0, rho0 = 343.0, 1.204

    def predict_probes(betas_6):
        out = np.zeros((len(freqs_hz), n_mics), dtype=np.complex128)
        for f_i, f in enumerate(freqs_hz):
            omega = 2.0 * math.pi * f
            kr = omega / c0
            Ar = Kr - (kr * kr) * Mr
            for j, beta in enumerate(betas_6):
                Ar = Ar + (1j * kr * beta) * Br_list[j]
            a = np.linalg.solve(Ar, -1j * omega * rho0 * qr)
            out[f_i] = CV @ a
        return out

    # 3. Sparse-mic ROM calibration (12 mics only!)
    def loss_fn(params):
        betas = [complex(params[2 * j], params[2 * j + 1]) for j in range(6)]
        Hp = predict_probes(betas)
        loss = 0.0
        for f_i in range(len(freqs_hz)):
            pm = H_meas[f_i, cal_mask]
            pf = Hp[f_i, cal_mask]
            alpha = np.vdot(pf, pm) / (np.vdot(pf, pf) + 1e-15)
            err = np.linalg.norm(pm - alpha * pf) / (np.linalg.norm(pm) + 1e-15)
            loss += float(err ** 2)
        return loss / len(freqs_hz)

    x0 = np.array([beta_prior, 0.0] * 6, dtype=np.float64)
    bounds = [(0.005, 0.45), (-0.30, 0.30)] * 6
    t_opt = time.perf_counter()
    res = minimize(loss_fn, x0, method="L-BFGS-B", bounds=bounds, options={"maxiter": 50})
    opt_s = time.perf_counter() - t_opt
    betas_opt = [complex(res.x[2 * j], res.x[2 * j + 1]) for j in range(6)]

    # 4. Verify calibrated impedances in full-order deal.II
    cal_mat = json.loads(json.dumps(materials))
    for j, b in enumerate(cal_mat["boundaries"]):
        b["material_class"] = "raf_calibrated"
        b["normalized_admittance"] = {"real": float(betas_opt[j].real), "imag": float(betas_opt[j].imag)}
    cal_mat_path = case_dir / "materials_calibrated.json"
    cal_mat_path.write_text(json.dumps(cal_mat, indent=2) + "\n", encoding="utf-8")

    cal_sim = dict(sim_cfg)
    cal_sim["materials_path"] = str(cal_mat_path)
    cal_sim["output_dir"] = str(fem_dir / "calibrated_dealii")
    cal_sim["export"] = {"write_vtu": False, "export_rom_snapshots": False}
    cal_sim_path = case_dir / "sim_calibrated.json"
    cal_sim_path.write_text(json.dumps(cal_sim, indent=2) + "\n", encoding="utf-8")
    subprocess.run([str(solver_bin), str(cal_sim_path)], check=True, stdout=subprocess.DEVNULL)

    m_cal = json.loads((fem_dir / "calibrated_dealii" / "spl_metrics.json").read_text(encoding="utf-8"))
    H_cal_fem = np.zeros_like(H_meas)
    for m_i, p in enumerate(m_cal["probes"]):
        H_cal_fem[:, m_i] = np.array(p["p_real"]) + 1j * np.array(p["p_imag"])

    cal_cc, cal_rmse = eval_spatial_metrics(H_cal_fem, H_meas, test_mask)
    print(f"Calibrated deal.II ({opt_s:.2f}s ROM opt, {res.nfev} evals) on {int(test_mask.sum())} held-out mics: Complex Corr={cal_cc:.4f} (was {base_cc:.4f}) | SPL RMSE={cal_rmse:.3f} dB (was {base_rmse:.3f} dB)")

    return {
        "room": room_label,
        "dims_m": [LX, LY, LZ],
        "measured_rt60_s": round(rt60_med, 3),
        "sabine_beta_prior": beta_prior,
        "n_cal_mics": int(cal_mask.sum()),
        "n_test_mics": int(test_mask.sum()),
        "rom_rank": int(V.shape[1]),
        "rom_build_s": round(rbm_s, 2),
        "rom_cal_s": round(opt_s, 2),
        "baseline_dealii_heldout": {"complex_corr": round(base_cc, 4), "spl_rmse_db": round(base_rmse, 3)},
        "calibrated_dealii_heldout": {"complex_corr": round(cal_cc, 4), "spl_rmse_db": round(cal_rmse, 3)},
    }


def main():
    parser = argparse.ArgumentParser(description="Validate deal.II + Greedy RBM on RAF EmptyRoom & FurnishedRoom.")
    parser.add_argument("--solver-bin", type=Path, default=BASE / "solver/build/quietroom_solver")
    parser.add_argument("--mesh-dir", type=Path, default=BASE / "data/03_meshes/raf_shared_mesh")
    parser.add_argument("--out-dir", type=Path, default=BASE / "data/04_fem_results/raf_benchmark")
    args = parser.parse_args()

    solver_bin = args.solver_bin
    mesh_dir = args.mesh_dir
    subprocess.run([
        sys.executable, "-m", "meshing.generate_shoebox",
        "--lx", str(LX), "--ly", str(LY), "--lz", str(LZ),
        "--h", "0.40", "--element", "hex", "--out-dir", str(mesh_dir),
    ], check=True, stdout=subprocess.DEVNULL)
    mesh_path = mesh_dir / "room.msh"

    results = {}
    for room in ["EmptyRoom", "FurnishedRoom"]:
        results[room] = run_room_benchmark(room, mesh_path, solver_bin)

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "raf_validation_report.json"
    report_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved RAF benchmark report to {report_path}")


if __name__ == "__main__":
    main()
