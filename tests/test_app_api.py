"""Live HTTP API smoke tests for the interactive QuietRoom web app (app/server.py)."""

import base64
import json
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


class TestAppAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # ISS-44: Start server against a completely EMPTY --data-root to verify fresh-clone/Docker auto-bootstrap!
        cls.tmp_dir = tempfile.TemporaryDirectory(prefix="qr_test_app_bootstrap_")
        cls.port = 8779
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.proc = subprocess.Popen(
            [
                sys.executable, "-m", "app.server",
                "--port", str(cls.port),
                "--data-root", cls.tmp_dir.name,
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        # Allow up to 60 s for cold bootstrap (Gmsh + deal.II + Greedy RBM + adjoint)
        for _ in range(240):
            if cls.proc.poll() is not None:
                out, err = cls.proc.communicate()
                raise RuntimeError(f"app/server.py exited early:\n{out}\n{err}")
            try:
                with urllib.request.urlopen(f"{cls.base_url}/api/state", timeout=1) as r:
                    if r.status == 200:
                        return
            except Exception:
                time.sleep(0.25)
        cls.proc.terminate()
        raise RuntimeError("app/server.py failed to start after cold bootstrap")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)
        cls.tmp_dir.cleanup()

    def _post(self, path: str, payload: dict, expected_status: int = 200) -> dict:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                self.assertEqual(r.status, expected_status)
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, expected_status)
            return json.loads(exc.read().decode("utf-8"))

    def test_endpoints(self):
        with urllib.request.urlopen(f"{self.base_url}/", timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertIn("QuietRoom", r.read().decode("utf-8"))

        with urllib.request.urlopen(f"{self.base_url}/mobile-upload", timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertIn("Phone Capture", r.read().decode("utf-8"))

        with urllib.request.urlopen(f"{self.base_url}/api/sweep.wav", timeout=10) as r:
            self.assertEqual(r.status, 200)
            sweep_bytes = r.read()
            self.assertEqual(sweep_bytes[:4], b"RIFF")

        # ISS-45: Calling /api/calibrate-sweep with < 2 positioned sweeps must NOT mock calibration (400)
        cal_fail = self._post("/api/calibrate-sweep", {"calibrated": True}, expected_status=400)
        self.assertFalse(cal_fail["calibrated"])
        self.assertIn("error", cal_fail)

        # Upload 2 positioned sweeps and verify Farina deconvolution + REAL magnitude-only ROM calibration
        sweep_b64 = base64.b64encode(sweep_bytes).decode("ascii")
        audio_res_1 = self._post("/api/upload-audio", {
            "label": "spot_1",
            "position_m": [1.2, 1.0, 1.15],
            "data_b64": sweep_b64,
        })
        self.assertEqual(audio_res_1["filename"], "spot_1.wav")
        self.assertIn("octave_rt60_s", audio_res_1)
        self.assertIn("cal_spl_db", audio_res_1)

        self._post("/api/upload-audio", {
            "label": "spot_2",
            "position_m": [3.3, 2.2, 1.15],
            "data_b64": sweep_b64,
        })

        cal_ok = self._post("/api/calibrate-sweep", {"calibrated": True}, expected_status=200)
        self.assertTrue(cal_ok["calibrated"])
        self.assertIn("calibration_stats", cal_ok)
        self.assertEqual(cal_ok["calibration_stats"]["n_spots"], 2)
        self.assertGreater(cal_ok["calibration_stats"]["rom_evals"], 0)
        self.assertGreater(len(cal_ok["calibration_stats"]["fitted_admittances"]), 0)

        cal_reset = self._post("/api/calibrate-sweep", {"calibrated": False}, expected_status=200)
        self.assertFalse(cal_reset["calibrated"])

        with urllib.request.urlopen(f"{self.base_url}/api/state", timeout=5) as r:
            state = json.loads(r.read().decode("utf-8"))
        self.assertEqual(state["case_name"], "living_room_gable")
        self.assertIn("room", state)
        self.assertGreater(state["rom_rank"], 10)
        self.assertIn("vlm_status", state)
        self.assertGreaterEqual(len(state["sensitivity_questions"]), 1)
        self.assertLessEqual(len(state["sensitivity_questions"]), 2)

        val = self._post("/api/validate-room", {"room": state["room"]})
        self.assertTrue(val["valid"])

        sim = self._post("/api/simulate-rom", {
            "treated_zone_ids": [33, 34], "freq_hz": 90.0, "panel_material": "wood_slat_panel"
        })
        self.assertTrue(sim["high_freq_warning"])
        self.assertLess(sim["headline"]["after_rt60_s"], sim["headline"]["before_rt60_s"])
        # ISS-49: Heatmap must default to seated ear height (probe z = 1.15 m), not 0.60 m
        self.assertAlmostEqual(sim["heatmap"]["z_m"], 1.15, places=2)

        # Open window must leak significantly more energy outside than closed window
        sim_closed = self._post("/api/simulate-rom", {"treated_zone_ids": [], "freq_hz": 90.0, "window_state": "closed"})
        sim_tilted = self._post("/api/simulate-rom", {"treated_zone_ids": [], "freq_hz": 90.0, "window_state": "tilted"})
        sim_open = self._post("/api/simulate-rom", {"treated_zone_ids": [], "freq_hz": 90.0, "window_state": "open"})
        self.assertGreater(sim_tilted["window_leakage"]["outdoor_spl_5m_db"], sim_closed["window_leakage"]["outdoor_spl_5m_db"] + 10.0)
        self.assertGreater(sim_open["window_leakage"]["energy_leaked_pct"], sim_tilted["window_leakage"]["energy_leaked_pct"])
        self.assertLess(sim_open["headline"]["after_rt60_s"], sim_closed["headline"]["after_rt60_s"])

        # ISS-45: Verify async /api/build-room (dry-run perception -> Gmsh -> deal.II -> Greedy RBM -> hot-reload)
        job = self._post("/api/build-room", {
            "room_name": "test_dryrun_room",
            "provider": "dry-run",
            "ref_length_m": 4.8,
            "wall_type": "drywall",
        }, expected_status=202)
        self.assertEqual(job["status"], "running")

        final_status = None
        for _ in range(240):
            with urllib.request.urlopen(f"{self.base_url}/api/build-status", timeout=5) as r:
                final_status = json.loads(r.read().decode("utf-8"))
            if final_status["status"] in ("done", "error"):
                break
            time.sleep(0.25)
        self.assertEqual(final_status["status"], "done", f"Build job failed: {final_status}")

        with urllib.request.urlopen(f"{self.base_url}/api/state", timeout=5) as r:
            new_state = json.loads(r.read().decode("utf-8"))
        self.assertEqual(new_state["case_name"], "test_dryrun_room")
        self.assertGreater(new_state["rom_rank"], 10)


if __name__ == "__main__":
    unittest.main()
