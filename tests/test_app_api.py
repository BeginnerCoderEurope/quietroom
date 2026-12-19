"""Live HTTP API smoke tests for the interactive QuietRoom web app (app/server.py)."""

import json
import subprocess
import sys
import time
import unittest
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


class TestAppAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = 8779
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "app.server", "--port", str(cls.port)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        for _ in range(40):
            try:
                with urllib.request.urlopen(f"{cls.base_url}/api/state", timeout=1) as r:
                    if r.status == 200:
                        return
            except Exception:
                time.sleep(0.25)
        cls.proc.terminate()
        raise RuntimeError("app/server.py failed to start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)

    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            self.assertEqual(r.status, 200)
            return json.loads(r.read().decode("utf-8"))

    def test_endpoints(self):
        with urllib.request.urlopen(f"{self.base_url}/", timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertIn("QuietRoom", r.read().decode("utf-8"))

        with urllib.request.urlopen(f"{self.base_url}/mobile-upload", timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertIn("Photo Handoff", r.read().decode("utf-8"))

        with urllib.request.urlopen(f"{self.base_url}/api/state", timeout=5) as r:
            state = json.loads(r.read().decode("utf-8"))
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

        cal = self._post("/api/calibrate-sweep", {"calibrated": True})
        self.assertTrue(cal["calibrated"])


if __name__ == "__main__":
    unittest.main()
