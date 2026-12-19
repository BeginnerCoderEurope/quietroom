#!/usr/bin/env python3
"""ISS-12: Material-uncertainty SPL bounds via Greedy RBM.

Propagates VLM material classification uncertainty (e.g., painted drywall vs.
concrete vs. timber behind paint) through the millisecond-fast Greedy RBM using
Monte Carlo sampling over plausible admittance ranges, outputting 5th/50th/95th
percentile SPL bands (JSON + shaded Matplotlib PNG).
"""

import argparse
import json
import math
import os
import time
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from quietroom_common.materials import UNCERTAINTY_PRIORS
from rom.pod_galerkin import compute_domain_rms_spl, evaluate_admittance


def sample_uncertain_materials(base_materials: dict, rng: np.random.Generator, scale: float = 1.0) -> dict:
    mat = json.loads(json.dumps(base_materials))
    for b in mat["boundaries"]:
        mcls = b.get("material_class", "painted_gypsum")
        prior = UNCERTAINTY_PRIORS.get(mcls)
        if not prior:
            continue
        if b["model"] == "normalized_admittance" and "real" in prior:
            r0 = b["normalized_admittance"]["real"]
            i0 = b["normalized_admittance"]["imag"]
            r_lo, r_hi = prior["real"]
            i_lo, i_hi = prior["imag"]
            r_val = rng.uniform(r0 + scale * (r_lo - r0), r0 + scale * (r_hi - r0))
            i_val = rng.uniform(i0 + scale * (i_lo - i0), i0 + scale * (i_hi - i0))
            b["normalized_admittance"]["real"] = max(0.002, float(r_val))
            b["normalized_admittance"]["imag"] = float(i_val)
        elif b["model"] == "porous_efm" and "sigma_scale" in prior:
            s_lo, s_hi = prior["sigma_scale"]
            t_lo, t_hi = prior["thickness_scale"]
            b["porous_efm"]["flow_resistivity_pa_s_m2"] *= float(rng.uniform(1.0 + scale * (s_lo - 1.0), 1.0 + scale * (s_hi - 1.0)))
            b["porous_efm"]["thickness_m"] *= float(rng.uniform(1.0 + scale * (t_lo - 1.0), 1.0 + scale * (t_hi - 1.0)))
    return mat


def fast_rom_spl_curve(model: dict, freqs: list[float], materials: dict, probe_id: str | None = None) -> np.ndarray:
    Kr = model["Kr"]
    Mr = model["Mr"]
    qr = model["qr"]
    bids = [int(b) for b in model["boundary_ids"]]
    Br_dict = {bid: model[f"Br_{bid}"] for bid in bids}
    gr = model.get(f"gr_{probe_id}") if probe_id else None

    c0 = materials["air"]["speed_of_sound_m_s"]
    rho0 = materials["air"]["density_kg_m3"]
    air_alpha = materials["air"].get("attenuation_alpha_np_per_m_hz", 0.0)
    b_map = {b["physical_id"]: b for b in materials["boundaries"]}

    # Notice: since V has orthonormal columns, ||V a||_2 = ||a||_2!
    # So domain RMS SPL = 20*log10(sqrt(0.5 * ||a||_2^2 / N_dofs) / 20e-6) — ZERO full-space matvec!
    n_dofs = float(model["V"].shape[0])
    spls = np.zeros(len(freqs), dtype=np.float64)
    for idx, f in enumerate(freqs):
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

        a = np.linalg.solve(Ar, -1j * omega * rho0 * qr)
        if gr is not None:
            p_val = abs(complex(np.dot(gr, a)))
            spls[idx] = 20.0 * math.log10(max(p_val / math.sqrt(2.0), 1.0e-12) / 20.0e-6)
        else:
            p_rms = math.sqrt(0.5 * float(np.vdot(a, a).real) / n_dofs)
            spls[idx] = 20.0 * math.log10(max(p_rms, 1.0e-12) / 20.0e-6)
    return spls


def main():
    parser = argparse.ArgumentParser(description="Compute material-uncertainty SPL bands using Greedy RBM.")
    parser.add_argument("--rom-model", type=Path, required=True)
    parser.add_argument("--materials", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--probe-id", type=str, default=None, help="Optional probe ID (uses domain RMS if omitted)")
    parser.add_argument("--f-min", type=float, default=30.0)
    parser.add_argument("--f-max", type=float, default=150.0)
    parser.add_argument("--f-step", type=float, default=2.0)
    parser.add_argument("--n-samples", type=int, default=120, help="Number of Monte Carlo material draws")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    model = dict(np.load(args.rom_model))
    base_mat = json.loads(args.materials.read_text(encoding="utf-8"))
    freqs = [round(args.f_min + i * args.f_step, 6)
             for i in range(int(round((args.f_max - args.f_min) / args.f_step)) + 1)]

    rng = np.random.default_rng(args.seed)
    t0 = time.perf_counter()

    nominal = fast_rom_spl_curve(model, freqs, base_mat, args.probe_id)
    samples = np.zeros((args.n_samples, len(freqs)), dtype=np.float64)
    for s in range(args.n_samples):
        m_draw = sample_uncertain_materials(base_mat, rng)
        samples[s] = fast_rom_spl_curve(model, freqs, m_draw, args.probe_id)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    p05 = np.percentile(samples, 5, axis=0)
    p50 = np.percentile(samples, 50, axis=0)
    p95 = np.percentile(samples, 95, axis=0)
    band_width = p95 - p05

    args.out_dir.mkdir(parents=True, exist_ok=True)
    target_label = f"Probe '{args.probe_id}'" if args.probe_id else "Domain RMS"

    fig, ax = plt.subplots(figsize=(9, 4.2), constrained_layout=True)
    ax.fill_between(freqs, p05, p95, color="#3b82f6", alpha=0.25, label="5th–95th percentile (material uncertainty)")
    ax.plot(freqs, p50, color="#1d4ed8", lw=1.8, label="Median")
    ax.plot(freqs, nominal, color="#111827", lw=1.4, ls="--", label="Nominal VLM material prior")
    ax.set_xlabel("Frequency (Hz)")
    ax.set_ylabel("SPL (dB)")
    ax.set_title(f"Material-Uncertainty SPL Bounds ({target_label}, N={args.n_samples} ROM draws)")
    ax.grid(True, alpha=0.3)
    ax.legend(loc="best")
    png_path = args.out_dir / "spl_uncertainty_band.png"
    fig.savefig(png_path, dpi=150)
    plt.close(fig)

    report = {
        "target": target_label,
        "n_samples": args.n_samples,
        "n_frequencies": len(freqs),
        "total_rom_solves": args.n_samples * len(freqs),
        "runtime_ms": round(elapsed_ms, 1),
        "mean_90pct_band_width_db": round(float(np.mean(band_width)), 3),
        "max_90pct_band_width_db": round(float(np.max(band_width)), 3),
        "max_uncertainty_freq_hz": float(freqs[int(np.argmax(band_width))]),
        "frequencies_hz": freqs,
        "nominal_spl_db": [round(float(x), 3) for x in nominal],
        "p05_spl_db": [round(float(x), 3) for x in p05],
        "p50_spl_db": [round(float(x), 3) for x in p50],
        "p95_spl_db": [round(float(x), 3) for x in p95],
    }
    json_path = args.out_dir / "uncertainty_report.json"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"Computed {report['total_rom_solves']} ROM solves ({args.n_samples} material draws x {len(freqs)} freqs) in {elapsed_ms:.1f} ms")
    print(f"  Mean 90% SPL uncertainty band: {report['mean_90pct_band_width_db']:.2f} dB")
    print(f"  Max  90% SPL uncertainty band: {report['max_90pct_band_width_db']:.2f} dB @ {report['max_uncertainty_freq_hz']:.1f} Hz")
    print(f"  Saved: {png_path} & {json_path}")


if __name__ == "__main__":
    main()
