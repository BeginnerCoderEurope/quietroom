"""Contract, schema, material-catalog, and geometry validation tests."""

import copy
import json
import sys
import unittest
from pathlib import Path

import jsonschema

BASE = Path(__file__).resolve().parents[1]

from perception.validate_room import validate_room
from quietroom_common.materials import ABSORPTION_CATALOG, MATERIAL_CATALOG


class TestSchemasAndGeometry(unittest.TestCase):
    def test_room_schema_validates_fixture(self):
        schema = json.loads((BASE / "schemas/room.schema.json").read_text(encoding="utf-8"))
        room = json.loads((BASE / "tests/fixtures/living_room_gable.room.json").read_text(encoding="utf-8"))
        jsonschema.validate(instance=room, schema=schema)

    def test_materials_and_simulation_schemas(self):
        mat_schema = json.loads((BASE / "schemas/materials.schema.json").read_text(encoding="utf-8"))
        sim_schema = json.loads((BASE / "schemas/simulation.schema.json").read_text(encoding="utf-8"))
        mat = json.loads((BASE / "tests/fixtures/shoebox.materials.json").read_text(encoding="utf-8"))
        sim = json.loads((BASE / "tests/fixtures/shoebox.simulation.json").read_text(encoding="utf-8"))
        jsonschema.validate(instance=mat, schema=mat_schema)
        jsonschema.validate(instance=sim, schema=sim_schema)

    def test_material_catalog_parity(self):
        catalog = json.loads((BASE / "schemas/material_catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(set(MATERIAL_CATALOG.keys()), set(catalog["materials"].keys()))
        self.assertEqual(
            set(MATERIAL_CATALOG.keys()),
            set(ABSORPTION_CATALOG.keys()),
            "MATERIAL_CATALOG (meshing) and ABSORPTION_CATALOG (rt60_midhigh) keys must stay in sync.",
        )

    def test_validate_room_positive_and_negative_cases(self):
        base = json.loads((BASE / "tests/fixtures/living_room_gable.room.json").read_text(encoding="utf-8"))
        errs, _ = validate_room(base)
        self.assertEqual(errs, [])

        # 0. Schema violation caught automatically (ISS-31)
        c0 = copy.deepcopy(base)
        c0["roof"]["type"] = "dome"
        errs_c0, _ = validate_room(c0)
        self.assertTrue(any("Schema violation" in e for e in errs_c0))

        # 1. Self-intersecting bowtie polygon
        c1 = copy.deepcopy(base)
        c1["footprint_m"] = [[0, 0], [5.5, 4.2], [5.5, 0], [0, 4.2]]
        self.assertTrue(len(validate_room(c1)[0]) >= 1)

        # 2. Probe inside sofa
        c2 = copy.deepcopy(base)
        c2["probes"][0]["position_m"] = [4.0, 2.0, 0.5]
        self.assertTrue(len(validate_room(c2)[0]) >= 1)

        # 3. Rug overlapping sofa
        c3 = copy.deepcopy(base)
        c3["floor_patches"][0]["size_m"] = [3.0, 2.2]
        self.assertTrue(len(validate_room(c3)[0]) >= 1)

        # 4. Door taller than gable eaves
        c4 = copy.deepcopy(base)
        c4["wall_patches"][1]["height_m"] = 2.5
        self.assertTrue(len(validate_room(c4)[0]) >= 1)

        # 5. Sofa piercing sloped roof
        c5 = copy.deepcopy(base)
        c5["furniture"][0]["size_m"] = [0.95, 2.2, 3.3]
        self.assertTrue(len(validate_room(c5)[0]) >= 1)

    def test_all_example_rooms_valid(self):
        example_files = sorted((BASE / "examples").glob("*/room.json"))
        self.assertGreaterEqual(len(example_files), 6)
        for p in example_files:
            room = json.loads(p.read_text(encoding="utf-8"))
            errs, _ = validate_room(room)
            self.assertEqual(errs, [], f"Example {p} failed validation: {errs}")


if __name__ == "__main__":
    unittest.main()
