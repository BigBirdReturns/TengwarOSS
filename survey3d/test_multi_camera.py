"""Tests for camera source custody and joint observation accounting."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from multi_camera import overlap_statistics, source_registration
from release.multi_camera_fixture import create_fixture


class MultiCameraFixtureTests(unittest.TestCase):
    def test_fixture_preserves_distinct_station_sets_and_exact_digest(self):
        with tempfile.TemporaryDirectory() as root:
            first = create_fixture(Path(root) / "first")
            second = create_fixture(Path(root) / "second")
            self.assertEqual(first.read_bytes(), second.read_bytes())
            trajectory = json.loads(first.read_bytes())
            raw = (first.parent / trajectory["source_record"]).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), trajectory["source_record_sha256"])
            rows = [json.loads(line) for line in raw.splitlines()]
            camera_ids = set(trajectory["source_cameras"])
            self.assertEqual(camera_ids, {"camera-east", "camera-west"})
            self.assertEqual(len(rows), len(trajectory["frames"]))
            for camera_id in camera_ids:
                frames = [row for row in rows if row["camera_id"] == camera_id]
                self.assertEqual([row["camera_frame"] for row in frames], list(range(25)))
                self.assertEqual(len({row["rel_alt"] for row in frames}), 1)
            self.assertEqual(len({(row["lat"], row["lon"]) for row in rows}), 50)
            self.assertEqual({row["rel_alt"] for row in rows}, {40.0, 44.0})
            with self.assertRaises(ValueError):
                create_fixture(first.parent)


class MultiCameraMetricTests(unittest.TestCase):
    def test_registration_tracks_each_source_and_holdout_separately(self):
        frames = {name: {"camera_id": name[0]} for name in ("a1", "a2", "b1", "b2")}
        registered = {name: {"station_residual_m": error}
                      for name, error in (("a1", 0.2), ("a2", 0.9), ("b1", 0.3))}
        stats = source_registration(frames, registered, {"a1", "b1", "b2"})
        self.assertEqual(stats["a"]["registered_fraction"], 1)
        self.assertEqual(stats["a"]["held_out_station_rmse_m"], 0.2)
        self.assertEqual(stats["b"]["registered_fraction"], 0.5)
        self.assertEqual(stats["b"]["held_out_stations"], 1)
        self.assertEqual(stats["b"]["held_out_station_rmse_m"], 0.3)

    def test_overlap_distinguishes_mixed_tracks_from_separate_solves(self):
        sources = {"a1": "a", "a2": "a", "b1": "b", "b2": "b"}
        tracks = [("a1", "a2"), ("b1", "b2"), ("a1", "b1", "b2"), ("a1", "b1")]
        pairs = [
            {"first": "a1", "second": "b1", "retained": 25},
            {"first": "a1", "second": "a2", "retained": 10},
            {"first": "a1", "second": "b2", "retained": 0},
        ]
        stats = overlap_statistics(sources, tracks, pairs)
        self.assertEqual(stats["cross_camera_sparse_landmarks"], 2)
        self.assertEqual(stats["cross_camera_registered_image_pairs_with_common_landmarks"], 2)
        self.assertEqual(stats["retained_stereo_pairs"], 2)
        self.assertEqual(stats["cross_camera_retained_stereo_pairs"], 1)
        self.assertEqual(stats["cross_camera_dense_observations"], 25)
        self.assertFalse(stats["all_retained_stereo_pairs_cross_camera"])


if __name__ == "__main__":
    unittest.main()
