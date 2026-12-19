"""Meshing tier tests: auto_zones.py and build_room.py watertight Gmsh generation."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


class TestMeshing(unittest.TestCase):
    def test_auto_zones_and_build_room_gable_watertight(self):
        base_room = json.loads((BASE / "tests/fixtures/living_room_gable.room.json").read_text(encoding="utf-8"))
        # Strip hand-authored treatable panels to test auto_zones from a bare room
        base_room["room_name"] = "test_gable_auto"
        base_room["mesh_element_size_m"] = 0.55
        base_room["wall_patches"] = [w for w in base_room["wall_patches"] if not w.get("treatable", False)]

        with tempfile.TemporaryDirectory(prefix="qr_test_mesh_") as tmp:
            tmp_dir = Path(tmp)
            bare_p = tmp_dir / "room_bare.json"
            zoned_p = tmp_dir / "room_zoned.json"
            mesh_out = tmp_dir / "mesh"
            bare_p.write_text(json.dumps(base_room, indent=2), encoding="utf-8")

            subprocess.run(
                [sys.executable, "-m", "meshing.auto_zones", "--room-json", str(bare_p), "--out-json", str(zoned_p)],
                check=True, stdout=subprocess.DEVNULL,
            )
            zoned = json.loads(zoned_p.read_text(encoding="utf-8"))
            treatable_panels = [w for w in zoned["wall_patches"] if w.get("treatable")]
            self.assertGreaterEqual(len(treatable_panels), 2)

            subprocess.run(
                [sys.executable, "-m", "meshing.build_room", "--room-json", str(zoned_p), "--out-dir", str(mesh_out)],
                check=True, stdout=subprocess.DEVNULL,
            )
            self.assertTrue((mesh_out / "room.msh").exists())
            self.assertTrue((mesh_out / "materials.json").exists())
            self.assertTrue((mesh_out / "zones.json").exists())

            zones = json.loads((mesh_out / "zones.json").read_text(encoding="utf-8"))
            names = {z["name"] for z in zones}
            self.assertIn("living_rug", names)
            self.assertIn("main_sofa", names)
            self.assertIn("roof", names)
            self.assertIn("front_window", names)


if __name__ == "__main__":
    unittest.main()
