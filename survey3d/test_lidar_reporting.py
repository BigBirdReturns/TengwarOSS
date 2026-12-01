"""Reporting regressions: selection, fitted adjustments and retained evidence."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import check_lidar


MEASUREMENTS = json.loads(r'''{
 "schema": "survey3d-lidar-check-v1",
 "lidar": {
  "source": "USGS 3DEP lidar (FL_Peninsular_2018_D18, 1 m bare-earth model)",
  "raster": "/retained/dem.tif",
  "bounds_utm": [
   332950,
   3102830,
   333320,
   3103130
  ],
  "pixel_m": 0.5
 },
 "smooth_rule": "a cell with all eight neighbours whose 3x3 height spread is under 0.08 m; chosen before reading lidar",
 "surface_cells": 155393,
 "smooth_cells": 78765,
 "smooth_share": 0.507,
 "takeoff_elevation_m": -3.64,
 "as_placed": {
  "note": "one constant offset removed, nothing else",
  "n": 78765,
  "median_abs_m": 0.19,
  "p68_abs_m": 0.276,
  "p95_abs_m": 0.953,
  "rms_m": 0.624,
  "percentiles_5_16_50_84_95_m": [
   -0.305,
   -0.231,
   0.014,
   0.441,
   0.953
  ]
 },
 "as_placed_within_1m": {
  "note": "same, leaving out smooth cells more than 1 m off (smooth canopy, roofs, reeds)",
  "share_of_smooth": 0.958,
  "n": 75447,
  "median_abs_m": 0.182,
  "p68_abs_m": 0.262,
  "p95_abs_m": 0.689,
  "rms_m": 0.307,
  "percentiles_5_16_50_84_95_m": [
   -0.306,
   -0.236,
   0,
   0.342,
   0.689
  ]
 },
 "tilt": {
  "east_cm_per_100m": 26.4,
  "north_cm_per_100m": -17.6,
  "note": "the whole surface leans this much against lidar; it comes from placing the model with GPS and barometer heights only"
 },
 "after_removing_tilt_within_1m": {
  "n": 75039,
  "median_abs_m": 0.131,
  "p68_abs_m": 0.189,
  "p95_abs_m": 0.52,
  "rms_m": 0.243,
  "percentiles_5_16_50_84_95_m": [
   -0.24,
   -0.194,
   -0.072,
   0.172,
   0.514
  ]
 },
 "bowl": {
  "edge_radius_m": 105.9,
  "height_at_edge_cm": 46.6,
  "note": "how far the edge of the surface curls up (+) or down (-) against lidar: the lens-solving error that nadir grids are prone to"
 }
}''')


def manifest():
    return {
        "schema": "survey3d-result-v1", "result_id": "fixture-result",
        "origin": {"height_datum": "metres above take-off", "hae": None},
        "artifacts": {"model": "model.json"},
        "headline": {"value_m": 0.182, "label": "legacy filtered headline"},
        "quality_notes": ["legacy ambiguous description"],
    }


class LidarReportingTests(unittest.TestCase):
    def test_primary_uses_every_smooth_cell_even_when_diagnostics_are_better(self):
        source = deepcopy(MEASUREMENTS)
        source["as_placed_within_1m"]["median_abs_m"] = 0.002
        source["after_removing_tilt_within_1m"]["median_abs_m"] = 0.001
        result = check_lidar.apply_lidar_reporting(manifest(), source)
        self.assertEqual(result["headline"]["value_m"], 0.190)
        self.assertEqual(result["headline"]["p95_abs_m"], 0.953)
        self.assertEqual(result["headline"]["rms_m"], 0.624)
        self.assertEqual(result["headline"]["n"], 78765)
        self.assertEqual(result["headline"]["measurement_id"], "smooth_offset_only")
        notes = " ".join(result["quality_notes"])
        self.assertIn("without residual trimming", notes)
        self.assertIn("95th percentile 0.953 m", notes)

    def test_raw_measurements_and_unrelated_manifest_fields_are_preserved(self):
        original = manifest()
        source = deepcopy(MEASUREMENTS)
        before = deepcopy((original, source))
        result = check_lidar.apply_lidar_reporting(original, source)
        self.assertEqual((original, source), before)
        self.assertEqual(result["lidar_check"], source)
        self.assertEqual(result["origin"], original["origin"])
        self.assertEqual(result["artifacts"], original["artifacts"])
        for name, raw in (("smooth_offset_only", "as_placed"),
                          ("smooth_residual_lt_1m", "as_placed_within_1m"),
                          ("smooth_plane_adjusted_residual_lt_1m", "after_removing_tilt_within_1m")):
            measure = result["lidar_report"]["measurements"][name]
            self.assertEqual(measure["source_key"], raw)
            for key in check_lidar.STATISTIC_FIELDS:
                self.assertEqual(measure["statistics"][key], source[raw][key])
        result["lidar_check"]["as_placed"]["n"] = 1
        result["lidar_report"]["source"]["source"] = "changed"
        self.assertEqual(source, before[1])

    def test_exact_coverage_comes_from_counts_and_filter_has_a_domain(self):
        source = deepcopy(MEASUREMENTS)
        source["smooth_share"] = 0.1
        source["as_placed_within_1m"]["share_of_smooth"] = 0.1
        report = check_lidar.build_lidar_report(source)
        self.assertEqual(report["scope"]["share_of_surface"], 78765 / 155393)
        primary = report["measurements"]["smooth_offset_only"]["selection"]
        self.assertIsNone(primary["residual_limit_m"])
        self.assertEqual(primary["excluded_from_smooth"], 0)
        filtered = report["measurements"]["smooth_residual_lt_1m"]["selection"]
        self.assertEqual(filtered["n"], 75447)
        self.assertEqual(filtered["share_of_smooth"], 75447 / 78765)
        self.assertEqual(filtered["share_of_surface"], 75447 / 155393)
        self.assertEqual(filtered["excluded_from_smooth"], 3318)
        self.assertEqual(filtered["residual_limit_m"], 1.0)
        self.assertEqual(filtered["residual_operator"], "<")
        self.assertEqual(filtered["residual_domain"], "after_fitted_constant_offset")

    def test_plane_adjusted_selection_is_independent_of_first_filter(self):
        source = deepcopy(MEASUREMENTS)
        source["after_removing_tilt_within_1m"]["n"] = 78000
        report = check_lidar.build_lidar_report(source)
        adjusted = report["measurements"]["smooth_plane_adjusted_residual_lt_1m"]
        self.assertEqual(adjusted["selection"]["n"], 78000)
        self.assertEqual(adjusted["plane_fit_cells"], 75447)
        self.assertTrue(adjusted["selection_recomputed_after_plane"])
        self.assertFalse(adjusted["subset_of_original_filtered_selection_guaranteed"])
        self.assertFalse(adjusted["plane_intercept_retained_in_v1"])
        self.assertIn("fitted_plane_including_intercept", adjusted["adjustments"])

    def test_offset_fit_does_not_establish_absolute_height_accuracy(self):
        report = check_lidar.build_lidar_report(MEASUREMENTS)
        datum = report["datum_adjustment"]
        self.assertFalse(report["absolute_vertical_accuracy_measured"])
        self.assertFalse(report["geometry_changed"])
        self.assertFalse(datum["independent_absolute_height_truth_available"])
        self.assertFalse(datum["legacy_key_is_surveyed_takeoff_elevation"])
        self.assertEqual(datum["fitted_model_minus_lidar_offset_m"], -3.64)
        self.assertEqual(datum["residual_definition"], "model_height - lidar_height - fitted_offset")
        self.assertEqual(datum["estimator_refinement_iterations"], 3)
        self.assertTrue(report["measurements"]["smooth_offset_only"]["offset_estimator_uses_residual_filter"])
        self.assertFalse(report["scope"]["independently_ground_classified"])

    def test_missing_primary_fails_without_falling_back_to_filtered_metric(self):
        source = deepcopy(MEASUREMENTS)
        del source["as_placed"]
        with self.assertRaises(KeyError):
            check_lidar.build_lidar_report(source)

    def test_inconsistent_counts_and_nonfinite_statistics_fail(self):
        variants = []
        source = deepcopy(MEASUREMENTS)
        source["as_placed"]["n"] -= 1
        variants.append(source)
        source = deepcopy(MEASUREMENTS)
        source["after_removing_tilt_within_1m"]["n"] = source["smooth_cells"] + 1
        variants.append(source)
        source = deepcopy(MEASUREMENTS)
        source["as_placed"]["p95_abs_m"] = float("nan")
        variants.append(source)
        for source in variants:
            with self.subTest(source=source), self.assertRaises(ValueError):
                check_lidar.build_lidar_report(source)

    def test_reference_comparison_retains_unverified_control_qualification(self):
        reference = {
            "points": [{}, {}, {}, {}, {}],
            "whole_shift_m": [-1.389, -0.179], "whole_shift_length_m": 1.4,
            "after_removing_shift_rms_m": 0.469,
            "distances": {"difference_rms_m": 0.545, "pairs": 10},
        }
        result = check_lidar.apply_lidar_reporting(manifest(), MEASUREMENTS, reference)
        comparison = result["lidar_report"]["reference_comparison"]
        self.assertEqual(comparison["point_count"], 5)
        self.assertFalse(comparison["independent_survey_control_verified"])
        self.assertIn("Independent survey-control accuracy is unverified", result["quality_notes"][-1])
        self.assertEqual(result["reference_points"]["distances"], reference["distances"])

    def _retained_fixture(self, root):
        source = root / "retained"
        source.mkdir()
        (source / "manifest.json").write_text(json.dumps(manifest(), indent=3))
        (source / "lidar-check.json").write_text(json.dumps(MEASUREMENTS, indent=2))
        (source / "model.json").write_bytes(b'{"vertices":[[1,2,3]],"faces":[]}\n')
        return source

    def test_report_only_cli_preserves_original_bytes_without_scientific_imports(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = self._retained_fixture(root)
            before = {p.name: p.read_bytes() for p in source.iterdir()}
            destination = root / "revised"
            process = subprocess.run(
                [sys.executable, "-I", "-S", str(Path(check_lidar.__file__).resolve()),
                 "--out", str(source), "--report-only", "--metadata-output", str(destination)],
                text=True, capture_output=True, check=False)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual({p.name: p.read_bytes() for p in source.iterdir()}, before)
            self.assertEqual((destination / "original-manifest.json").read_bytes(), before["manifest.json"])
            self.assertEqual((destination / "lidar-check.json").read_bytes(), before["lidar-check.json"])
            self.assertFalse((destination / "model.json").exists())
            revised = json.loads((destination / "manifest.json").read_text())
            self.assertEqual(revised["headline"]["value_m"], 0.190)
            receipt = json.loads((destination / "REPORTING-REVISION.json").read_text())
            self.assertFalse(receipt["source_files_written"])
            for name, expected in receipt["source_sha256"].items():
                self.assertEqual(hashlib.sha256((source / name).read_bytes()).hexdigest(), expected)
            for name, expected in receipt["output_sha256"].items():
                self.assertEqual(hashlib.sha256((destination / name).read_bytes()).hexdigest(), expected)

    def test_revision_refuses_source_or_existing_destinations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = self._retained_fixture(root)
            with self.assertRaises(ValueError):
                check_lidar.write_reporting_revision(source, source)
            with self.assertRaises(ValueError):
                check_lidar.write_reporting_revision(source, source / "new")
            existing = root / "existing"
            existing.mkdir()
            (existing / "keep.txt").write_text("retain")
            with self.assertRaises(FileExistsError):
                check_lidar.write_reporting_revision(source, existing)
            self.assertEqual((existing / "keep.txt").read_text(), "retain")


if __name__ == "__main__":
    unittest.main()
