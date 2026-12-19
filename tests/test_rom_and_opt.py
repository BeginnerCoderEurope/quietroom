"""ROM, RT60, and smartphone signal-processing regression tests."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

BASE = Path(__file__).resolve().parents[1]
SOLVER_BIN = BASE / "solver/build/quietroom_solver"

from optimization.rt60_midhigh import check_flutter_echo, compute_room_geometry, evaluate_rt60
from research.benchmarks.smartphone_measure import farinas_deconvolve, generate_exponential_sweep, octave_band_rt60


class TestRomAndOptimization(unittest.TestCase):
    def test_rt60_volume_and_flutter_echo(self):
        room = json.loads((BASE / "tests/fixtures/living_room_gable.room.json").read_text(encoding="utf-8"))
        vol, surfaces, dims = compute_room_geometry(room)
        # Exact analytical volume of living_room_gable minus sofa = 62.9035 m^3
        self.assertAlmostEqual(vol, 62.9035, places=2)

        rt_base = evaluate_rt60(vol, surfaces, [], "bass_trap_10cm")
        rt_tr = evaluate_rt60(vol, surfaces, ["panel_side_y0", "panel_side_y1"], "bass_trap_10cm")
        self.assertLess(rt_tr["rt60_speech_mid_s"], rt_base["rt60_speech_mid_s"] - 0.10)

        fl_tr = check_flutter_echo(room, dims, ["panel_side_y0", "panel_side_y1"])
        y_flag = [f for f in fl_tr if f["axis"] == "y"][0]
        self.assertEqual(y_flag["risk"], "low")

    def test_farina_sweep_deconvolution_roundtrip(self):
        fs = 48000
        sweep, inv = generate_exponential_sweep(20.0, 4000.0, 3.0, fs)
        rng = np.random.default_rng(11)
        t_ir = np.arange(int(1.2 * fs)) / fs
        true_rt60 = 0.50
        synth_ir = rng.standard_normal(len(t_ir)) * np.exp(-6.907755 * t_ir / true_rt60)
        synth_ir[0] = 5.0
        rec = np.convolve(sweep, synth_ir, mode="full")
        rec_ir = farinas_deconvolve(rec, inv, fs=fs, ir_duration_s=1.2)
        rt = octave_band_rt60(rec_ir, fs=fs)
        self.assertAlmostEqual(rt["1000"], true_rt60, delta=0.05)

    def test_greedy_rbm_vs_dealii_regression(self):
        if not SOLVER_BIN.exists():
            self.skipTest("deal.II solver binary not built")
        with tempfile.TemporaryDirectory(prefix="qr_test_rom_") as tmp:
            tmp_dir = Path(tmp)
            mesh_dir = tmp_dir / "mesh"
            fem_dir = tmp_dir / "fem"
            rom_dir = tmp_dir / "rom"
            ref_dir = tmp_dir / "ref"

            subprocess.run(
                [sys.executable, "-m", "meshing.generate_shoebox",
                 "--h", "0.60", "--element", "hex", "--out-dir", str(mesh_dir)],
                check=True, stdout=subprocess.DEVNULL,
            )
            sim = json.loads((mesh_dir / "simulation.json").read_text(encoding="utf-8"))
            sim["frequencies_hz"] = [25.0, 40.0, 55.0, 70.0, 85.0, 100.0]
            sim["output_dir"] = str(fem_dir)
            sim["export"] = {"write_vtu": False, "export_rom_snapshots": True}
            sim_p = mesh_dir / "simulation.json"
            sim_p.write_text(json.dumps(sim, indent=2), encoding="utf-8")

            subprocess.run([str(SOLVER_BIN), str(sim_p)], check=True, stdout=subprocess.DEVNULL)
            subprocess.run(
                [sys.executable, "-m", "rom.greedy_rbm",
                 "--base-sim", str(sim_p), "--solver-bin", str(SOLVER_BIN), "--out-dir", str(rom_dir),
                 "--f-min", "25.0", "--f-max", "100.0", "--f-step", "2.0", "--tol", "1e-2", "--max-rounds", "5"],
                check=True, stdout=subprocess.DEVNULL,
            )

            # Held-out off-grid frequency validation
            ref_sim = dict(sim)
            ref_sim["case_name"] = "heldout"
            ref_sim["frequencies_hz"] = [34.3, 47.5, 61.25, 92.5]
            ref_sim["output_dir"] = str(ref_dir)
            ref_p = mesh_dir / "sim_ref.json"
            ref_p.write_text(json.dumps(ref_sim, indent=2), encoding="utf-8")
            subprocess.run([str(SOLVER_BIN), str(ref_p)], check=True, stdout=subprocess.DEVNULL)

            rep_p = rom_dir / "val_report.json"
            subprocess.run(
                [sys.executable, "-m", "rom.pod_galerkin", "validate",
                 "--model", str(rom_dir / "rom_model.npz"), "--ref-sim", str(ref_p), "--report", str(rep_p)],
                check=True, stdout=subprocess.DEVNULL,
            )
            rep = json.loads(rep_p.read_text(encoding="utf-8"))
            self.assertLess(rep["max_spl_error_db"], 0.05)


if __name__ == "__main__":
    unittest.main()
