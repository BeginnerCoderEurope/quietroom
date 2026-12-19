#!/usr/bin/env python3
"""Closed-loop acoustic panel placement optimizer using Greedy RBM + deal.II verification.

Evaluates all combinations of `n_panels` treatable boundary zones (Gmsh Physical IDs)
across a dense 1 Hz frequency sweep using the fast Greedy RBM, ranks layouts by
modal-peak reduction & flatness, and automatically re-simulates the winning layout
in `deal.II` to physically verify the prediction.
"""

import argparse
import itertools
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from scipy.io import mmread

from quietroom_common.paths import resolve_sim_path
from rom.greedy_rbm import evaluate_residuals, project_operators
from rom.pod_galerkin import compute_domain_rms_spl, load_snapshots, solve_rom


def apply_panel_treatment(
    base_materials: dict,
    treated_ids: tuple[int, ...],
    flow_resistivity: float,
    thickness_m: float,
) -> dict:
    mat = json.loads(json.dumps(base_materials))
    for b in mat["boundaries"]:
        if b["physical_id"] in treated_ids:
            b["material_class"] = f"porous_efm_{int(thickness_m * 100)}cm"
            b["model"] = "porous_efm"
            b.pop("normalized_admittance", None)
            b["porous_efm"] = {
                "flow_resistivity_pa_s_m2": flow_resistivity,
                "thickness_m": thickness_m,
            }
    return mat


def evaluate_spl_curve(
    model: dict,
    freqs: list[float],
    materials: dict,
    probe_id: str | None = None,
) -> tuple[np.ndarray, np.ndarray | None, float]:
    p_rom, solve_ms = solve_rom(model, freqs, materials)
    dom_spls = np.array([compute_domain_rms_spl(p_rom[i]) for i in range(len(freqs))], dtype=np.float64)
    seat_spls = None
    if probe_id and f"gr_{probe_id}" in model:
        # Evaluate probe via exact projected functional gr_probe = V^T g_probe
        gr = model[f"gr_{probe_id}"]
        V = model["V"]
        # p_rom = A @ V.T -> A = p_rom @ V -> p_seat = A @ gr
        A_mat = p_rom @ V
        p_seat = np.abs(A_mat @ gr)
        seat_spls = 20.0 * np.log10(np.maximum(p_seat / np.sqrt(2.0), 1.0e-12) / 20.0e-6)
    return dom_spls, seat_spls, solve_ms


def enrich_rom_if_needed(
    model: dict,
    K,
    M,
    B_mats: dict,
    q_rhs: np.ndarray,
    base_sim: dict,
    solver_bin: Path,
    cand_materials: dict,
    check_freqs: list[float],
    tol: float,
    batch_size: int = 4,
) -> tuple[dict, float, int]:
    """ISS-05: Compute a posteriori residual for a treated layout; if max_res > tol,
    query deal.II at the worst-case frequencies and enrich the ROM basis on the fly."""
    bids = [int(b) for b in model["boundary_ids"]]
    Br_dict = {bid: model[f"Br_{bid}"] for bid in bids}
    res = evaluate_residuals(
        model["V"], K, M, B_mats, q_rhs,
        model["Kr"], model["Mr"], Br_dict, model["qr"],
        check_freqs, cand_materials,
    )
    max_res = float(np.max(res))
    if max_res <= tol:
        return model, max_res, 0

    # Pick top `batch_size` well-separated worst-case frequencies
    order = np.argsort(res)[::-1]
    worst_freqs = []
    for idx in order:
        if res[idx] <= tol:
            break
        f = check_freqs[idx]
        if any(abs(f - s) < 5.0 for s in worst_freqs):
            continue
        worst_freqs.append(f)
        if len(worst_freqs) >= batch_size:
            break
    worst_freqs.sort()
    if not worst_freqs:
        return model, max_res, 0

    with tempfile.TemporaryDirectory(prefix="quietroom_enrich_") as tmp:
        tmp_dir = Path(tmp)
        mat_p = tmp_dir / "mat.json"
        mat_p.write_text(json.dumps(cand_materials, indent=2), encoding="utf-8")
        sim_p = tmp_dir / "sim.json"
        sim_c = dict(base_sim)
        sim_c["case_name"] = "rom_enrich"
        sim_c["materials_path"] = str(mat_p)
        sim_c["output_dir"] = str(tmp_dir / "out")
        sim_c["frequencies_hz"] = worst_freqs
        sim_c["export"] = {"write_vtu": False, "export_rom_snapshots": True}
        sim_p.write_text(json.dumps(sim_c, indent=2), encoding="utf-8")
        subprocess.run([str(solver_bin), str(sim_p)], check=True, stdout=subprocess.DEVNULL)
        new_snaps = load_snapshots(tmp_dir / "out")

    # Orthonormalize new real/imag snapshots against existing V via SVD
    V_old = model["V"]
    S_new = np.hstack([V_old, new_snaps.real.T, new_snaps.imag.T])
    U, svals, _ = np.linalg.svd(S_new, full_matrices=False)
    V_new = U[:, svals > 1.0e-10 * svals[0]]

    Kr, Mr, Br_new, qr = project_operators(V_new, K, M, B_mats, q_rhs)
    enriched = dict(model)
    enriched["V"] = V_new
    enriched["Kr"] = Kr
    enriched["Mr"] = Mr
    enriched["qr"] = qr
    for bid, Br in Br_new.items():
        enriched[f"Br_{bid}"] = Br

    res_after = evaluate_residuals(
        V_new, K, M, B_mats, q_rhs, Kr, Mr, Br_new, qr, check_freqs, cand_materials
    )
    return enriched, float(np.max(res_after)), len(worst_freqs)


def main():
    parser = argparse.ArgumentParser(description="Optimize acoustic panel placement with ROM + deal.II verification.")
    parser.add_argument("--mesh-dir", type=Path, required=True)
    parser.add_argument("--rom-model", type=Path, required=True)
    parser.add_argument("--solver-bin", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--n-panels", type=int, default=2, help="Number of treatable zones to activate")
    parser.add_argument("--f-min", type=float, default=25.0)
    parser.add_argument("--f-max", type=float, default=155.0)
    parser.add_argument("--f-step", type=float, default=1.0)
    parser.add_argument("--flow-resistivity", type=float, default=10000.0, help="Panel flow resistivity (Pa*s/m^2)")
    parser.add_argument("--thickness-m", type=float, default=0.10, help="Panel thickness (m)")
    parser.add_argument("--enrich-tol", type=float, default=0.05, help="Residual threshold triggering live deal.II ROM enrichment (0 to disable)")
    parser.add_argument("--probe-id", type=str, default=None, help="Target listening seat probe ID for multi-criteria scoring (ISS-07)")
    parser.add_argument("--cost-per-m2", type=float, default=60.0, help="Estimated panel cost in EUR/m^2")
    parser.add_argument("--w-cost", type=float, default=0.15, help="Weight on normalized panel cost in multi-criteria objective")
    args = parser.parse_args()

    model = dict(np.load(args.rom_model))
    base_sim_path = args.mesh_dir / "simulation.json"
    base_sim = json.loads(base_sim_path.read_text(encoding="utf-8"))
    base_sim["mesh_path"] = str(resolve_sim_path(base_sim_path, base_sim["mesh_path"]))
    base_sim["materials_path"] = str(resolve_sim_path(base_sim_path, base_sim["materials_path"]))
    base_sim["output_dir"] = str(resolve_sim_path(base_sim_path, base_sim["output_dir"]))
    base_mat = json.loads((args.mesh_dir / "materials.json").read_text(encoding="utf-8"))
    zones = json.loads((args.mesh_dir / "zones.json").read_text(encoding="utf-8"))

    zone_by_id = {z["physical_id"]: z for z in zones}
    treatable_ids = [z["physical_id"] for z in zones if z["treatable"]]
    freqs = [round(args.f_min + i * args.f_step, 6)
             for i in range(int(round((args.f_max - args.f_min) / args.f_step)) + 1)]

    # 1. Baseline (untreated) evaluation on ROM
    base_spl, base_seat_spl, base_ms = evaluate_spl_curve(model, freqs, base_mat, args.probe_id)
    base_peak = float(np.max(base_spl))
    base_mean = float(np.mean(base_spl))
    base_std = float(np.std(base_spl))
    use_seat = base_seat_spl is not None
    base_seat_peak = float(np.max(base_seat_spl)) if use_seat else base_peak
    base_seat_std = float(np.std(base_seat_spl)) if use_seat else base_std

    def compute_mc_score(peak: float, seat_peak: float, seat_std: float, cost_eur: float, max_cost: float) -> float:
        # Lower is better: combines listening-seat peak + flatness + domain peak + normalized cost
        norm_cost = cost_eur / max(max_cost, 1.0)
        if use_seat:
            return round(0.45 * seat_peak + 0.30 * seat_std + 0.25 * peak + args.w_cost * 10.0 * norm_cost, 3)
        return round(0.70 * peak + 0.30 * seat_std + args.w_cost * 10.0 * norm_cost, 3)

    # 2. Exhaustive A/B search over all combinations of n_panels treatable zones
    combos = list(itertools.combinations(treatable_ids, args.n_panels))
    max_area = max(sum(zone_by_id[pid]["area_m2"] for pid in c) for c in combos)
    max_cost = max_area * args.cost_per_m2
    t0 = time.perf_counter()
    results = []
    for combo in combos:
        mat = apply_panel_treatment(base_mat, combo, args.flow_resistivity, args.thickness_m)
        spl, seat_spl, _ = evaluate_spl_curve(model, freqs, mat, args.probe_id)
        area = sum(zone_by_id[pid]["area_m2"] for pid in combo)
        cost_eur = area * args.cost_per_m2
        peak = float(np.max(spl))
        mean = float(np.mean(spl))
        std = float(np.std(spl))
        s_peak = float(np.max(seat_spl)) if seat_spl is not None else peak
        s_std = float(np.std(seat_spl)) if seat_spl is not None else std
        peak_drop = base_peak - peak
        mean_drop = base_mean - mean
        results.append({
            "zone_ids": list(combo),
            "zone_names": [zone_by_id[pid]["name"] for pid in combo],
            "total_area_m2": round(area, 2),
            "est_cost_eur": round(cost_eur, 0),
            "peak_spl_db": round(peak, 3),
            "mean_spl_db": round(mean, 3),
            "std_spl_db": round(std, 3),
            "seat_peak_spl_db": round(s_peak, 3),
            "seat_std_spl_db": round(s_std, 3),
            "seat_peak_reduction_db": round(base_seat_peak - s_peak, 3),
            "peak_reduction_db": round(peak_drop, 3),
            "mean_reduction_db": round(mean_drop, 3),
            "peak_reduction_per_m2": round(peak_drop / max(area, 1e-6), 4),
            "mc_score": compute_mc_score(peak, s_peak, s_std, cost_eur, max_cost),
        })

    search_ms = (time.perf_counter() - t0) * 1000.0
    # Rank by multi-criteria score (ISS-07: seat peak + flatness + domain peak + cost)
    results.sort(key=lambda r: (r["mc_score"], r["peak_spl_db"]))

    # 2b. ISS-05: Live residual-triggered ROM enrichment on top-3 candidates
    enriched_snaps_added = 0
    if args.enrich_tol > 0.0:
        ops_dir = Path(base_sim["output_dir"]) / "rom_operators"
        if ops_dir.exists():
            K = mmread(ops_dir / "K.mtx").tocsr()
            M = mmread(ops_dir / "M.mtx").tocsr()
            q_rhs = np.loadtxt(ops_dir / "source_shape_rhs.csv")
            B_mats = {int(p.stem.split("_")[1]): mmread(p).tocsr() for p in sorted(ops_dir.glob("B_*.mtx"))}
            check_freqs = freqs[::5]  # 5 Hz check grid across band
            for cand in results[:3]:
                cand_mat = apply_panel_treatment(base_mat, tuple(cand["zone_ids"]), args.flow_resistivity, args.thickness_m)
                model, res_val, n_added = enrich_rom_if_needed(
                    model, K, M, B_mats, q_rhs, base_sim, args.solver_bin,
                    cand_mat, check_freqs, args.enrich_tol,
                )
                if n_added > 0:
                    enriched_snaps_added += n_added
                    print(
                        f"  [ISS-05] Residual > {args.enrich_tol} on {' + '.join(cand['zone_names'])}: "
                        f"added {n_added} deal.II snapshots -> rank {model['V'].shape[1]}, max_res={res_val:.3e}"
                    )
            if enriched_snaps_added > 0:
                # Re-project probe vector if present
                if args.probe_id and (ops_dir / f"probe_{args.probe_id}_rhs.csv").exists():
                    g_vec = np.loadtxt(ops_dir / f"probe_{args.probe_id}_rhs.csv")
                    model[f"gr_{args.probe_id}"] = model["V"].T @ g_vec
                for r in results:
                    mat = apply_panel_treatment(base_mat, tuple(r["zone_ids"]), args.flow_resistivity, args.thickness_m)
                    spl, seat_spl, _ = evaluate_spl_curve(model, freqs, mat, args.probe_id)
                    peak = float(np.max(spl))
                    s_peak = float(np.max(seat_spl)) if seat_spl is not None else peak
                    s_std = float(np.std(seat_spl)) if seat_spl is not None else float(np.std(spl))
                    r["peak_spl_db"] = round(peak, 3)
                    r["mean_spl_db"] = round(float(np.mean(spl)), 3)
                    r["std_spl_db"] = round(float(np.std(spl)), 3)
                    r["seat_peak_spl_db"] = round(s_peak, 3)
                    r["seat_std_spl_db"] = round(s_std, 3)
                    r["seat_peak_reduction_db"] = round(base_seat_peak - s_peak, 3)
                    r["peak_reduction_db"] = round(base_peak - peak, 3)
                    r["mean_reduction_db"] = round(base_mean - float(np.mean(spl)), 3)
                    r["mc_score"] = compute_mc_score(peak, s_peak, s_std, r["est_cost_eur"], max_cost)
                results.sort(key=lambda r: (r["mc_score"], r["peak_spl_db"]))

    winner = results[0]

    print(f"\nEvaluated {len(combos)} layouts x {len(freqs)} freqs ({len(combos)*len(freqs)} solves) in {search_ms:.1f} ms")
    print(f"Baseline untreated: domain peak = {base_peak:.2f} dB | seat peak = {base_seat_peak:.2f} dB | seat std = {base_seat_std:.2f} dB\n")
    print("Top 5 candidate layouts (ranked by multi-criteria score: seat peak + flatness + domain peak + cost):")
    for rank, r in enumerate(results[:5], 1):
        print(
            f"  {rank}. {' + '.join(r['zone_names']):34s} | {r['total_area_m2']:4.1f} m2 (€{r['est_cost_eur']:4.0f}) "
            f"| seat={r['seat_peak_spl_db']:5.2f} dB (std {r['seat_std_spl_db']:4.2f}) "
            f"| dom={r['peak_spl_db']:5.2f} dB | score={r['mc_score']:.2f}"
        )

    # 3. Closed-loop verification: re-simulate winning layout in deal.II at key frequencies
    args.out_dir.mkdir(parents=True, exist_ok=True)
    win_mat = apply_panel_treatment(base_mat, tuple(winner["zone_ids"]), args.flow_resistivity, args.thickness_m)
    win_mat_path = args.out_dir / "winning_materials.json"
    win_mat_path.write_text(json.dumps(win_mat, indent=2) + "\n", encoding="utf-8")

    # Verify at 10 representative frequencies including analytical room modes
    verify_freqs = [34.3, 42.88, 54.91, 61.25, 68.6, 75.0, 90.0, 110.0, 130.0, 150.0]
    win_fem_dir = args.out_dir / "dealii_verification"
    win_sim = dict(base_sim)
    win_sim["case_name"] = f"{base_sim['case_name']}_winner"
    win_sim["materials_path"] = str(win_mat_path)
    win_sim["output_dir"] = str(win_fem_dir)
    win_sim["frequencies_hz"] = verify_freqs
    win_sim["export"] = {"write_vtu": True, "export_rom_snapshots": True}
    win_sim_path = args.out_dir / "winning_simulation.json"
    win_sim_path.write_text(json.dumps(win_sim, indent=2) + "\n", encoding="utf-8")

    print(f"\nRe-simulating winning layout ({' + '.join(winner['zone_names'])}) in deal.II for physical verification...")
    t_ver = time.perf_counter()
    subprocess.run([str(args.solver_bin), str(win_sim_path)], check=True, stdout=subprocess.DEVNULL)
    ver_s = time.perf_counter() - t_ver

    p_fem = load_snapshots(win_fem_dir)
    p_rom, _ = solve_rom(model, verify_freqs, win_mat)
    spl_fem = [compute_domain_rms_spl(p_fem[i]) for i in range(len(verify_freqs))]
    spl_rom = [compute_domain_rms_spl(p_rom[i]) for i in range(len(verify_freqs))]
    spl_errs = [abs(spl_rom[i] - spl_fem[i]) for i in range(len(verify_freqs))]

    print(f"deal.II verification finished in {ver_s:.2f} s:")
    print(f"  ROM vs deal.II mean SPL error: {float(np.mean(spl_errs)):.3f} dB | max: {float(np.max(spl_errs)):.3f} dB")
    print(f"  Verified deal.II .vtu fields written to: {win_fem_dir}")

    report = {
        "baseline": {"peak_spl_db": round(base_peak, 3), "mean_spl_db": round(base_mean, 3), "std_spl_db": round(base_std, 3)},
        "panel_spec": {"model": "porous_efm", "flow_resistivity_pa_s_m2": args.flow_resistivity, "thickness_m": args.thickness_m},
        "n_panels": args.n_panels,
        "n_layouts_evaluated": len(combos),
        "n_frequencies_per_layout": len(freqs),
        "rom_search_ms": round(search_ms, 2),
        "winner": winner,
        "dealii_verification": {
            "frequencies_hz": verify_freqs,
            "fem_spl_db": [round(x, 3) for x in spl_fem],
            "rom_spl_db": [round(x, 3) for x in spl_rom],
            "mean_spl_error_db": round(float(np.mean(spl_errs)), 4),
            "max_spl_error_db": round(float(np.max(spl_errs)), 4),
            "runtime_s": round(ver_s, 2),
        },
        "ranked_layouts": results,
    }
    report_path = args.out_dir / "optimization_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Saved optimization report to {report_path}")


if __name__ == "__main__":
    main()
