#!/usr/bin/env python3
"""Validate QuietRoom's deal.II Helmholtz solver + Greedy RBM against real MeshRIR measurements.

Uses the MeshRIR S1-M3969 dataset (7.0 m x 6.4 m x 2.7 m room, RT60 ~ 0.38 s,
T = 26.3 C -> c0 = 347.24 m/s) and compares the 3D spatial sound field across
125 measured microphone grid points (5x5x5 spanning the 1.0m x 1.0m x 0.4m cuboid).
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parents[2]
from rom.pod_galerkin import compute_domain_rms_spl, load_snapshots, solve_rom


def main():
    parser = argparse.ArgumentParser(description="Validate deal.II + Greedy RBM on MeshRIR.")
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

    # Room center offset (MeshRIR origin is at center of measurement cuboid ~ center of 7.0x6.4x2.7m room)
    room_origin = np.array([3.5, 3.2, 1.35])
    pos_mic = np.load(meshrir_dir / "pos_mic.npy")
    pos_src = np.load(meshrir_dir / "pos_src.npy")[0]
    src_world = room_origin + pos_src  # [5.5, 4.7, 1.35]

    # Select 125 evenly spaced 3D microphones (5x5x5 across [-0.5,0.5]x[-0.5,0.5]x[-0.2,0.2])
    xs = [-0.5, -0.25, 0.0, 0.25, 0.5]
    ys = [-0.5, -0.25, 0.0, 0.25, 0.5]
    zs = [-0.2, -0.1, 0.0, 0.1, 0.2]
    mic_indices = []
    probes = []
    for x in xs:
        for y in ys:
            for z in zs:
                idx = int(np.argmin(np.linalg.norm(pos_mic - np.array([x, y, z]), axis=1)))
                mic_indices.append(idx)
                pw = room_origin + pos_mic[idx]
                probes.append({"id": f"mic_{idx}", "position_m": [float(pw[0]), float(pw[1]), float(pw[2])]})

    # Exact FFT frequency bins of MeshRIR (fs=48000, N=32768 -> df = 1.46484375 Hz)
    fs = 48000.0
    n_fft = 32768
    df = fs / n_fft
    # 20 bins from ~44 Hz to ~146.5 Hz (every 3rd or 4th bin)
    bins = list(range(30, 102, 4))  # 18 frequencies: 43.95 Hz .. 143.55 Hz
    freqs_hz = [round(b * df, 6) for b in bins]

    # Extract measured complex frequency response at the 125 mics & 18 FFT bins
    H_meas = np.zeros((len(bins), len(mic_indices)), dtype=np.complex128)
    for m_i, mic_idx in enumerate(mic_indices):
        ir = np.load(meshrir_dir / f"ir_{mic_idx}.npy").ravel()
        spec = np.fft.rfft(ir)
        for f_i, b in enumerate(bins):
            # Conjugate to match e^{+i omega t} time-harmonic convention of Helmholtz solver
            H_meas[f_i, m_i] = np.conj(spec[b])

    # Configure materials.json (T=26.3 C -> c0=347.24 m/s, Sabine RT60=0.38s -> beta_r ~ 0.06)
    materials = {
        "air": {
            "speed_of_sound_m_s": 347.24,
            "density_kg_m3": 1.18,
            "attenuation_alpha_np_per_m_hz": 0.0,
        },
        "boundaries": [
            {
                "physical_id": pid,
                "name": name,
                "material_class": "meshrir_sabine_prior",
                "model": "normalized_admittance",
                "normalized_admittance": {"real": 0.06, "imag": 0.0},
            }
            for pid, name in [
                (1, "floor"),
                (2, "ceiling"),
                (3, "wall_x0"),
                (4, "wall_x1"),
                (5, "wall_y0"),
                (6, "wall_y1"),
            ]
        ],
    }
    mat_path = mesh_dir / "materials.json"
    mat_path.write_text(json.dumps(materials, indent=2) + "\n", encoding="utf-8")

    sim_cfg = {
        "case_name": "meshrir_room",
        "mesh_path": str(mesh_dir / "room.msh"),
        "materials_path": str(mat_path),
        "output_dir": str(fem_dir),
        "mode": "helmholtz_sweep",
        "fe_degree": 1,
        "frequencies_hz": freqs_hz,
        "sources": [
            {
                "id": "meshrir_src_0",
                "position_m": [float(src_world[0]), float(src_world[1]), float(src_world[2])],
                "volume_velocity_m3_s": 1.0e-3,
                "gaussian_sigma_m": 0.20,
            }
        ],
        "probes": probes,
        "export": {"write_vtu": False, "export_rom_snapshots": True},
    }
    sim_path = mesh_dir / "simulation.json"
    sim_path.write_text(json.dumps(sim_cfg, indent=2) + "\n", encoding="utf-8")

    print(f"Running deal.II on MeshRIR room (7.0x6.4x2.7 m, {len(freqs_hz)} freqs, {len(probes)} 3D probes)...")
    subprocess.run([str(solver_bin), str(sim_path)], check=True)

    # Load deal.II probe predictions
    metrics = json.loads((fem_dir / "spl_metrics.json").read_text(encoding="utf-8"))
    H_fem = np.zeros_like(H_meas)
    for m_i, p in enumerate(metrics["probes"]):
        H_fem[:, m_i] = np.array(p["p_real"]) + 1j * np.array(p["p_imag"])

    # Evaluate spatial metrics per frequency (invariant to unknown loudspeaker H_spk(f))
    per_freq = []
    print("\nMeshRIR (Measured) vs deal.II (Sabine prior beta=0.06) across 125 3D microphones:")
    print(f"{'Freq (Hz)':>10s} | {'Complex Corr':>12s} | {'Mag Corr':>9s} | {'Norm SPL RMSE (dB)':>18s}")
    print("-" * 58)
    for f_i, f_hz in enumerate(freqs_hz):
        pm = H_meas[f_i]
        pf = H_fem[f_i]

        # Complex normalized correlation |<pf, pm>| / (||pf|| ||pm||)
        complex_corr = float(np.abs(np.vdot(pf, pm)) / (np.linalg.norm(pf) * np.linalg.norm(pm) + 1e-15))

        # Magnitude Pearson correlation
        mag_m = np.abs(pm)
        mag_f = np.abs(pf)
        mag_corr = float(np.corrcoef(mag_m, mag_f)[0, 1])

        # Scale-invariant spatial SPL RMSE (removes single unknown speaker gain offset per freq)
        spl_m = 20.0 * np.log10(np.maximum(mag_m, 1e-12))
        spl_f = 20.0 * np.log10(np.maximum(mag_f, 1e-12))
        offset = float(np.mean(spl_m - spl_f))
        spl_rmse = float(np.sqrt(np.mean((spl_m - (spl_f + offset)) ** 2)))

        per_freq.append({
            "freq_hz": f_hz,
            "complex_spatial_corr": round(complex_corr, 4),
            "mag_spatial_corr": round(mag_corr, 4),
            "norm_spatial_spl_rmse_db": round(spl_rmse, 3),
        })
        print(f"{f_hz:10.2f} | {complex_corr:12.4f} | {mag_corr:9.4f} | {spl_rmse:18.3f}")

    mean_cc = float(np.mean([r["complex_spatial_corr"] for r in per_freq]))
    mean_mc = float(np.mean([r["mag_spatial_corr"] for r in per_freq]))
    mean_rmse = float(np.mean([r["norm_spatial_spl_rmse_db"] for r in per_freq]))
    print("-" * 58)
    print(f"{'MEAN':>10s} | {mean_cc:12.4f} | {mean_mc:9.4f} | {mean_rmse:18.3f}")

    # Build Greedy RBM on the real MeshRIR room to verify ROM convergence on a larger 121 m^3 room
    print("\nBuilding Greedy RBM on MeshRIR room (44–144 Hz, 1 Hz step)...")
    subprocess.run([
        sys.executable, str(BASE / "rom/greedy_rbm.py"),
        "--base-sim", str(sim_path),
        "--solver-bin", str(solver_bin),
        "--out-dir", str(rom_dir),
        "--f-min", "44.0", "--f-max", "144.0", "--f-step", "1.0",
        "--tol", "1e-2", "--batch-size", "6", "--max-rounds", "8",
    ], check=True)

    # Validate ROM vs deal.II on the 18 measured FFT bins
    model = dict(np.load(rom_dir / "rom_model.npz"))
    p_fem_all = load_snapshots(fem_dir)
    p_rom_all, rom_ms = solve_rom(model, freqs_hz, materials)
    rom_spl_errs = [
        abs(compute_domain_rms_spl(p_rom_all[i]) - compute_domain_rms_spl(p_fem_all[i]))
        for i in range(len(freqs_hz))
    ]

    summary = {
        "dataset": "MeshRIR S1-M3969",
        "room_m": [7.0, 6.4, 2.7],
        "c0_m_s": 347.24,
        "n_probes": len(probes),
        "n_frequencies": len(freqs_hz),
        "mean_complex_spatial_corr": round(mean_cc, 4),
        "mean_mag_spatial_corr": round(mean_mc, 4),
        "mean_norm_spatial_spl_rmse_db": round(mean_rmse, 3),
        "rom_rank": int(model["V"].shape[1]),
        "rom_solve_ms_per_freq": round(rom_ms / len(freqs_hz), 4),
        "rom_vs_fem_max_spl_err_db": round(float(np.max(rom_spl_errs)), 5),
        "per_frequency": per_freq,
    }
    report_path = fem_dir / "meshrir_validation.json"
    report_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved MeshRIR validation summary to {report_path}")


if __name__ == "__main__":
    main()
