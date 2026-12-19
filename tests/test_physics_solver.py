"""Physics core (deal.II) regression tests: analytical modes, GMRES vs UMFPACK, tet vs hex, Miki EFM."""

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy.io import mmread

BASE = Path(__file__).resolve().parents[1]
SOLVER_BIN = BASE / "solver/build/quietroom_solver"
from rom.pod_galerkin import evaluate_admittance, load_snapshots


class TestPhysicsSolver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not SOLVER_BIN.exists():
            raise unittest.SkipTest(f"deal.II solver binary not built at {SOLVER_BIN}")

    def _run_case(self, tmp_dir: Path, element: str, linear_solver: str, freqs: list[float], treated: bool = False):
        mesh_dir = tmp_dir / f"mesh_{element}_{linear_solver}_{treated}"
        out_dir = tmp_dir / f"out_{element}_{linear_solver}_{treated}"
        subprocess.run(
            [sys.executable, "-m", "meshing.generate_shoebox",
             "--lx", "5.0", "--ly", "4.0", "--lz", "2.8", "--h", "0.40",
             "--element", element, "--out-dir", str(mesh_dir)],
            check=True, stdout=subprocess.DEVNULL,
        )
        if treated:
            mat = json.loads((mesh_dir / "materials.json").read_text(encoding="utf-8"))
            for b in mat["boundaries"]:
                if b["physical_id"] == 2:
                    b["model"] = "porous_efm"
                    b.pop("normalized_admittance", None)
                    b["porous_efm"] = {"flow_resistivity_pa_s_m2": 20000.0, "thickness_m": 0.05}
                elif b["physical_id"] == 4:
                    b["model"] = "slotted_resonant"
                    b.pop("normalized_admittance", None)
                    b["slotted_resonant"] = {
                        "open_area_ratio": 0.35,
                        "slat_thickness_m": 0.012,
                        "slot_width_m": 0.013,
                        "backing_flow_resistivity_pa_s_m2": 15000.0,
                        "backing_thickness_m": 0.045,
                    }
                elif b["physical_id"] == 6:
                    b["model"] = "radiation_aperture"
                    b.pop("normalized_admittance", None)
                    b["radiation_aperture"] = {
                        "open_area_ratio": 0.22,
                        "effective_radius_m": 0.85,
                        "gap_depth_m": 0.14,
                        "gap_width_m": 0.12,
                    }
            (mesh_dir / "materials.json").write_text(json.dumps(mat, indent=2), encoding="utf-8")

        sim = json.loads((mesh_dir / "simulation.json").read_text(encoding="utf-8"))
        sim["frequencies_hz"] = freqs
        sim["linear_solver"] = linear_solver
        sim["output_dir"] = str(out_dir)
        sim["export"] = {"write_vtu": False, "export_rom_snapshots": False}
        (mesh_dir / "simulation.json").write_text(json.dumps(sim, indent=2), encoding="utf-8")

        subprocess.run([str(SOLVER_BIN), str(mesh_dir / "simulation.json")], check=True, stdout=subprocess.DEVNULL)
        return json.loads((out_dir / "spl_metrics.json").read_text(encoding="utf-8"))

    def test_analytical_mode_and_gmres_parity(self):
        # Analytical (1,0,0) mode for 5.0 m room at c=343 m/s is 34.30 Hz
        freqs = [28.0, 34.3, 40.0, 55.0]
        with tempfile.TemporaryDirectory(prefix="qr_test_fem_") as tmp:
            m_umf = self._run_case(Path(tmp), "hex", "umfpack", freqs)
            m_gmr = self._run_case(Path(tmp), "hex", "gmres", freqs)
            m_tet = self._run_case(Path(tmp), "tet", "umfpack", freqs)
            m_efm = self._run_case(Path(tmp), "hex", "umfpack", freqs, treated=True)

            spl_umf = np.array(m_umf["domain_rms_spl_db"])
            spl_gmr = np.array(m_gmr["domain_rms_spl_db"])
            spl_tet = np.array(m_tet["domain_rms_spl_db"])
            spl_efm = np.array(m_efm["domain_rms_spl_db"])

            # 1. Peak at 34.3 Hz must exceed neighboring 28 Hz and 40 Hz by > 8 dB
            self.assertGreater(spl_umf[1] - spl_umf[0], 8.0)
            self.assertGreater(spl_umf[1] - spl_umf[2], 8.0)

            # 2. GMRES vs UMFPACK exact parity
            self.assertLess(float(np.max(np.abs(spl_umf - spl_gmr))), 1.0e-4)

            # 3. Tet vs Hex agreement within 1.5 dB on coarse mesh
            self.assertLess(float(np.max(np.abs(spl_umf - spl_tet))), 1.5)

            # 4. Miki porous_efm absorber must damp the 34.3 Hz and 55 Hz modal peaks
            self.assertLess(spl_efm[1], spl_umf[1] - 2.0)
            self.assertLess(spl_efm[3], spl_umf[3] - 2.0)

    def test_cpp_python_miki_efm_parity(self):
        """Verify C++ deal.II Miki porous_efm matches Python rom/pod_galerkin.py to machine precision (ISS-30)."""
        freqs = [40.0, 80.0, 120.0]
        with tempfile.TemporaryDirectory(prefix="qr_test_miki_") as tmp:
            tmp_dir = Path(tmp)
            mesh_dir = tmp_dir / "mesh"
            out_dir = tmp_dir / "out"
            subprocess.run(
                [sys.executable, "-m", "meshing.generate_shoebox",
                 "--lx", "5.0", "--ly", "4.0", "--lz", "2.8", "--h", "0.50",
                 "--element", "hex", "--out-dir", str(mesh_dir)],
                check=True, stdout=subprocess.DEVNULL,
            )
            mat = json.loads((mesh_dir / "materials.json").read_text(encoding="utf-8"))
            for b in mat["boundaries"]:
                if b["physical_id"] == 2:
                    b["model"] = "porous_efm"
                    b.pop("normalized_admittance", None)
                    b["porous_efm"] = {"flow_resistivity_pa_s_m2": 20000.0, "thickness_m": 0.05}
                elif b["physical_id"] == 4:
                    b["model"] = "slotted_resonant"
                    b.pop("normalized_admittance", None)
                    b["slotted_resonant"] = {
                        "open_area_ratio": 0.35,
                        "slat_thickness_m": 0.012,
                        "slot_width_m": 0.013,
                        "backing_flow_resistivity_pa_s_m2": 15000.0,
                        "backing_thickness_m": 0.045,
                    }
                elif b["physical_id"] == 6:
                    b["model"] = "radiation_aperture"
                    b.pop("normalized_admittance", None)
                    b["radiation_aperture"] = {
                        "open_area_ratio": 0.22,
                        "effective_radius_m": 0.85,
                        "gap_depth_m": 0.14,
                        "gap_width_m": 0.12,
                    }
            (mesh_dir / "materials.json").write_text(json.dumps(mat, indent=2), encoding="utf-8")

            # Run solver from /tmp with relative mesh_path / materials_path to verify ISS-32 portability
            sim = json.loads((mesh_dir / "simulation.json").read_text(encoding="utf-8"))
            self.assertFalse(Path(sim["mesh_path"]).is_absolute())
            self.assertFalse(Path(sim["materials_path"]).is_absolute())
            sim["frequencies_hz"] = freqs
            sim["linear_solver"] = "umfpack"
            sim["output_dir"] = "../out"
            sim["export"] = {"write_vtu": False, "export_rom_snapshots": True}
            (mesh_dir / "simulation.json").write_text(json.dumps(sim, indent=2), encoding="utf-8")

            subprocess.run([str(SOLVER_BIN), str(mesh_dir / "simulation.json")], cwd="/tmp", check=True, stdout=subprocess.DEVNULL)

            ops_dir = out_dir / "rom_operators"
            K = mmread(ops_dir / "K.mtx").tocsr()
            M = mmread(ops_dir / "M.mtx").tocsr()
            q_rhs = np.loadtxt(ops_dir / "source_shape_rhs.csv")
            B_mats = {int(p.stem.split("_")[1]): mmread(p).tocsr() for p in ops_dir.glob("B_*.mtx")}
            snaps = load_snapshots(out_dir)

            c0 = mat["air"]["speed_of_sound_m_s"]
            rho0 = mat["air"]["density_kg_m3"]
            air_alpha = mat["air"].get("attenuation_alpha_np_per_m_hz", 0.0)
            b_map = {b["physical_id"]: b for b in mat["boundaries"]}

            for idx, f in enumerate(freqs):
                omega = 2.0 * math.pi * f
                kr = omega / c0
                ki = air_alpha * f
                k_tilde_sq = complex(kr, -ki) ** 2
                A = (K - k_tilde_sq * M).astype(np.complex128)
                for bid, B_mat in B_mats.items():
                    if bid in b_map:
                        beta = evaluate_admittance(b_map[bid], f, rho0, c0)
                        if beta != 0.0:
                            A = A + (1j * kr * beta) * B_mat
                rhs = -1j * omega * rho0 * q_rhs
                rel_res = float(np.linalg.norm(A @ snaps[idx] - rhs) / np.linalg.norm(rhs))
                self.assertLess(rel_res, 1.0e-8, f"C++ vs Python Miki EFM residual too high at {f} Hz: {rel_res}")


if __name__ == "__main__":
    unittest.main()
