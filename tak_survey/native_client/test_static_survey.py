"""Boundary checks for the offline completed-survey exporter."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

spec = importlib.util.spec_from_file_location("static_survey", Path(__file__).with_name("static_survey.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class StaticSurveyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.model = b'{"vertices":[0,0,0]}'
        (self.root / "model.json").write_bytes(self.model)
        self.manifest = {
            "schema": "survey3d-result-v1", "result_id": "civil-test-r01",
            "status": "complete", "simulation": True,
            "acceptance": {"producer_checks_passed": True},
            "origin": {"lat": 38.7880489, "lon": -99.9663742, "alt_msl": 663.89,
                       "height_datum": "simulated mean sea level"},
            "counts": {"images": 3, "registered_cameras": 3, "mesh_vertices": 1, "mesh_faces": 0},
            "artifacts": {"model": "model.json"},
            "hashes": {"model.json": module.sha256(self.model)},
            "trajectory": {"must_not_be_exported": True},
            "source_record": "/private/runtime/source.jsonl",
        }
        self.path = self.root / "manifest.json"

    def export(self):
        self.path.write_text(json.dumps(self.manifest))
        return module.prepare(self.path, self.root / "output", datetime(2026, 12, 1, tzinfo=timezone.utc))

    def test_one_static_marker_preserves_identity_and_digest(self):
        result = self.export()
        data = (self.root / "output/survey.cot").read_bytes()
        event = ET.fromstring(data)
        self.assertEqual(event.get("uid"), "tengwaross-survey-civil-test-r01")
        self.assertEqual(event.get("type"), "b-m-p-s-m")
        self.assertEqual(float(event.find("point").get("lat")), 38.7880489)
        self.assertEqual(event.find("point").get("hae"), "9999999.0")
        self.assertEqual(result["result"]["model_sha256"], module.sha256(self.model))
        self.assertEqual(result["cot_sha256"], module.sha256(data))
        self.assertEqual(len(event.findall("point")), 1)
        self.assertIsNone(event.find(".//track"))
        self.assertIsNone(event.find(".//task"))
        self.assertNotIn(b"must_not_be_exported", data)
        self.assertNotIn(b"/private/runtime", data)

    def test_failed_acceptance_prevents_export(self):
        self.manifest["acceptance"]["producer_checks_passed"] = False
        with self.assertRaisesRegex(ValueError, "acceptance"):
            self.export()
        self.assertFalse((self.root / "output/survey.cot").exists())

    def test_changed_model_prevents_export(self):
        (self.root / "model.json").write_bytes(self.model + b"\n")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.export()

    def test_escaping_model_path_prevents_export(self):
        self.manifest["artifacts"]["model"] = "../outside.json"
        with self.assertRaisesRegex(ValueError, "belong"):
            self.export()

    def test_nonfinite_coordinates_prevent_export(self):
        self.manifest["origin"]["lat"] = float("nan")
        with self.assertRaisesRegex(ValueError, "latitude"):
            self.export()


if __name__ == "__main__":
    unittest.main()
