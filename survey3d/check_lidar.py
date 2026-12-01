"""Compare a reconstructed surface with public lidar heights.

Smoothness is selected from the reconstruction, then limited to cells with finite
lidar support. This is a smooth-surface subset, not an independent classification
of open ground: flat roofs and vegetation can also satisfy the rule.

A fitted constant model-minus-lidar offset removes datum differences and any
constant bias together. The resulting residuals do not measure absolute vertical
accuracy. The untrimmed smooth-subset comparison is the primary result; residual
filtering and a fitted plane produce separately labelled diagnostics.

Compute a new check:
    python -I check_lidar.py --out /abs/result --dem /abs/dem.tif --bounds XMIN,YMIN,XMAX,YMAX --source "lidar product"

--dem is a north-up float height raster in the survey's UTM zone.

Revise reporting from retained measurements without changing the source result:
    python -I check_lidar.py --out /abs/retained-result --report-only --metadata-output /abs/new-metadata
"""
import argparse
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

STATISTIC_FIELDS = ("n", "median_abs_m", "p68_abs_m", "p95_abs_m", "rms_m",
                    "percentiles_5_16_50_84_95_m")
PRIMARY_MEASUREMENT = "smooth_offset_only"


def _finite_number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("%s must be a finite number" % label)
    return value


def _count(value, label):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("%s must be a positive integer" % label)
    return value


def _statistics(result, key):
    source = result[key]
    values = {field: deepcopy(source[field]) for field in STATISTIC_FIELDS}
    _count(values["n"], key + ".n")
    for field in ("median_abs_m", "p68_abs_m", "p95_abs_m", "rms_m"):
        if _finite_number(values[field], key + "." + field) < 0:
            raise ValueError("%s.%s must be nonnegative" % (key, field))
    percentiles = values["percentiles_5_16_50_84_95_m"]
    if not isinstance(percentiles, list) or len(percentiles) != 5:
        raise ValueError("%s must contain five signed percentiles" % key)
    for value in percentiles:
        _finite_number(value, key + ".percentiles")
    return values


def build_lidar_report(result, reference_points=None):
    """Build labelled evidence from v1 measurements; never fit or alter a surface."""
    if result.get("schema") != "survey3d-lidar-check-v1":
        raise ValueError("Unsupported lidar measurement schema")
    total = _count(result["surface_cells"], "surface_cells")
    smooth = _count(result["smooth_cells"], "smooth_cells")
    if smooth > total:
        raise ValueError("smooth_cells exceeds surface_cells")
    primary = _statistics(result, "as_placed")
    filtered = _statistics(result, "as_placed_within_1m")
    adjusted = _statistics(result, "after_removing_tilt_within_1m")
    if primary["n"] != smooth:
        raise ValueError("Primary comparison must include every smooth cell")
    if filtered["n"] > smooth or adjusted["n"] > smooth:
        raise ValueError("Diagnostic selection exceeds the smooth subset")
    offset = _finite_number(result["takeoff_elevation_m"], "takeoff_elevation_m")
    tilt = {field: _finite_number(result["tilt"][field], "tilt." + field)
            for field in ("east_cm_per_100m", "north_cm_per_100m")}
    bowl = {field: _finite_number(result["bowl"][field], "bowl." + field)
            for field in ("edge_radius_m", "height_at_edge_cm")}

    def selection(n, residual_limit=None, domain=None):
        return dict(n=n, surface_cells=total, smooth_cells=smooth,
                    share_of_surface=n / total, share_of_smooth=n / smooth,
                    excluded_from_surface=total - n, excluded_from_smooth=smooth - n,
                    residual_limit_m=residual_limit, residual_operator="<" if residual_limit else None,
                    residual_domain=domain)

    report = dict(
        schema="survey3d-lidar-report-v2",
        primary_measurement_id=PRIMARY_MEASUREMENT,
        source=deepcopy(result["lidar"]),
        geometry_changed=False,
        absolute_vertical_accuracy_measured=False,
        scope=dict(
            selection="Reconstruction-derived smoothness plus finite lidar support",
            recorded_smooth_rule=result["smooth_rule"],
            independently_ground_classified=False,
            caveat="Flat roofs and vegetation can satisfy smoothness; these cells do not represent the entire surface.",
            surface_cells=total, smooth_cells=smooth, share_of_surface=smooth / total,
            coverage_basis="Cell counts, not independently measured ground area"),
        datum_adjustment=dict(
            fitted_model_minus_lidar_offset_m=offset,
            retained_value_precision_m=0.01,
            legacy_source_key="takeoff_elevation_m",
            legacy_key_is_surveyed_takeoff_elevation=False,
            residual_definition="model_height - lidar_height - fitted_offset",
            estimator="Median on smooth cells, then three median refinements using absolute residual < 1 m",
            estimator_residual_limit_m=1.0, estimator_refinement_iterations=3,
            interpretation="The fit removes constant datum difference and constant bias together.",
            independent_absolute_height_truth_available=False,
            absolute_height_caveat="Independent absolute vertical accuracy remains unmeasured."),
        measurements={
            PRIMARY_MEASUREMENT: dict(
                source_key="as_placed", role="primary",
                label="Smooth subset, fitted constant offset only, no residual trimming",
                statistics=primary, selection=selection(smooth),
                adjustments=["fitted_constant_offset"],
                summary_residual_filter_applied=False,
                offset_estimator_uses_residual_filter=True),
            "smooth_residual_lt_1m": dict(
                source_key="as_placed_within_1m", role="secondary_filtered",
                label="Smooth subset with absolute offset-adjusted residual < 1 m",
                statistics=filtered,
                selection=selection(filtered["n"], 1.0, "after_fitted_constant_offset"),
                adjustments=["fitted_constant_offset"],
                summary_residual_filter_applied=True),
            "smooth_plane_adjusted_residual_lt_1m": dict(
                source_key="after_removing_tilt_within_1m", role="diagnostic_adjusted",
                label="Smooth subset reselected after fitted plane subtraction, absolute residual < 1 m",
                statistics=adjusted,
                selection=selection(adjusted["n"], 1.0, "after_fitted_constant_offset_and_plane"),
                adjustments=["fitted_constant_offset", "fitted_plane_including_intercept"],
                summary_residual_filter_applied=True,
                plane_fit_selection="smooth_residual_lt_1m",
                plane_fit_cells=filtered["n"],
                selection_recomputed_after_plane=True,
                subset_of_original_filtered_selection_guaranteed=False,
                plane_intercept_retained_in_v1=False)
        },
        fitted_spatial_trends=dict(
            tilt=tilt, bowl=bowl,
            interpretation="Comparison diagnostics; no correction was applied to geometry and no cause was established.",
            plane_fit="Least-squares intercept and east/north slopes fitted on the offset-adjusted < 1 m subset",
            bowl_fit="Quadratic radial term fitted to offset-adjusted residuals on the plane-adjusted selection",
            bowl_radius="95th percentile radius about the original filtered selection's mean position"),
        legacy_record=dict(
            key="lidar_check", quantitative_values_preserved=True,
            interpretation="Original measurement record retained; this report supplies corrected selection and datum qualifications.")
    )
    if reference_points is not None:
        report["reference_comparison"] = dict(
            point_count=len(reference_points["points"]) if "points" in reference_points else None,
            whole_shift_length_m=reference_points["whole_shift_length_m"],
            after_removing_shift_rms_m=reference_points["after_removing_shift_rms_m"],
            distances=deepcopy(reference_points["distances"]),
            independent_survey_control_verified=False,
            interpretation="Comparison with dataset reference coordinates; their control accuracy is unverified.")
    return report


def apply_lidar_reporting(manifest, result, reference_points=None):
    """Return revised metadata without mutating inputs or replacing measurements."""
    report = build_lidar_report(result, reference_points)
    revised = deepcopy(manifest)
    p = report["measurements"][PRIMARY_MEASUREMENT]
    f = report["measurements"]["smooth_residual_lt_1m"]
    a = report["measurements"]["smooth_plane_adjusted_residual_lt_1m"]
    ps, fs, ass = p["statistics"], f["statistics"], a["statistics"]
    selected = report["scope"]
    revised["headline"] = dict(
        value_m=ps["median_abs_m"], p95_abs_m=ps["p95_abs_m"], rms_m=ps["rms_m"], n=ps["n"],
        measurement_id=PRIMARY_MEASUREMENT,
        label="Median lidar residual, untrimmed smooth subset, fitted offset removed")
    revised["quality_notes"] = [
        "Compared with %s on %d of %d surface cells (%.3f%%). Smoothness plus finite lidar support selects this subset; flat roofs and vegetation can qualify." %
        (result["lidar"]["source"], selected["smooth_cells"], selected["surface_cells"], 100 * selected["share_of_surface"]),
        "Primary comparison, all %d selected smooth cells without residual trimming: median absolute residual %.3f m, 95th percentile %.3f m, RMS %.3f m after a fitted constant offset." %
        (ps["n"], ps["median_abs_m"], ps["p95_abs_m"], ps["rms_m"]),
        "Fitted model-minus-lidar offset %.2f m: a smooth-cell median refined three times using absolute residual < 1 m. This removes constant datum difference and bias together; independent absolute vertical accuracy remains unmeasured." %
        result["takeoff_elevation_m"],
        "Secondary filtered comparison, absolute offset-adjusted residual < 1 m: %d cells (%.3f%% of the smooth subset, %d excluded); median %.3f m, 95th percentile %.3f m, RMS %.3f m." %
        (fs["n"], 100 * f["selection"]["share_of_smooth"], f["selection"]["excluded_from_smooth"],
         fs["median_abs_m"], fs["p95_abs_m"], fs["rms_m"]),
        "Plane-adjusted diagnostic: fit an intercept and slopes on the %d filtered cells, then reselect from all smooth cells using absolute adjusted residual < 1 m. The resulting %d cells (%.3f%% of smooth cells) have median %.3f m, 95th percentile %.3f m and RMS %.3f m. Selection can differ in both directions; geometry remains unchanged." %
        (fs["n"], ass["n"], 100 * a["selection"]["share_of_smooth"],
         ass["median_abs_m"], ass["p95_abs_m"], ass["rms_m"]),
        "Fitted spatial trends: east %.1f cm per 100 m, north %.1f cm per 100 m; radial term %.1f cm at %.1f m radius. These describe the comparison and establish no cause." %
        (result["tilt"]["east_cm_per_100m"], result["tilt"]["north_cm_per_100m"],
         result["bowl"]["height_at_edge_cm"], result["bowl"]["edge_radius_m"])
    ]
    if reference_points is not None:
        r = reference_points
        count = str(len(r["points"])) if "points" in r else "the available"
        revised["quality_notes"].append(
            "Dataset reference comparison: %.3f m fitted horizontal shift across %s reference points; pairwise distance differences RMS %.3f m. Independent survey-control accuracy is unverified." %
            (r["whole_shift_length_m"], count, r["distances"]["difference_rms_m"]))
        revised["reference_points"] = {
            k: deepcopy(r[k]) for k in
            ("whole_shift_m", "whole_shift_length_m", "after_removing_shift_rms_m", "distances")}
    revised["lidar_check"] = deepcopy(result)
    revised["lidar_report"] = report
    return revised


def write_reporting_revision(source_dir, output_dir):
    """Write a new metadata-only package; source files are read as retained evidence."""
    source = Path(source_dir).resolve()
    destination = Path(output_dir).resolve()
    if destination == source or source in destination.parents:
        raise ValueError("Metadata output must be outside the retained result directory")
    if destination.exists():
        raise FileExistsError("Metadata output already exists; choose a new directory")
    source_bytes = {name: (source / name).read_bytes()
                    for name in ("manifest.json", "lidar-check.json")}
    reference_path = source / "reference-points.json"
    if reference_path.exists():
        source_bytes["reference-points.json"] = reference_path.read_bytes()
    reference = json.loads(source_bytes["reference-points.json"]) if "reference-points.json" in source_bytes else None
    revised = apply_lidar_reporting(json.loads(source_bytes["manifest.json"]),
                                    json.loads(source_bytes["lidar-check.json"]), reference)
    output_bytes = {
        "manifest.json": (json.dumps(revised, indent=1, allow_nan=False) + "\n").encode(),
        "original-manifest.json": source_bytes["manifest.json"],
        "lidar-check.json": source_bytes["lidar-check.json"]
    }
    if "reference-points.json" in source_bytes:
        output_bytes["reference-points.json"] = source_bytes["reference-points.json"]
    digest = lambda value: hashlib.sha256(value).hexdigest()
    receipt = dict(
        schema="survey3d-reporting-revision-v1", source_result=str(source),
        measurement_source="Retained lidar-check.json; no measurements recomputed",
        primary_measurement_id=PRIMARY_MEASUREMENT,
        source_sha256={name: digest(value) for name, value in source_bytes.items()},
        output_sha256={name: digest(value) for name, value in output_bytes.items()},
        reporting_code_sha256=digest(Path(__file__).read_bytes()),
        original_manifest_copy="original-manifest.json",
        geometry_changed=False, source_files_written=False,
        use="Overlay manifest.json onto a new copy of the retained result; preserve original-manifest.json and this receipt.",
        retained_measurement_descriptions="Original lidar-check.json bytes retained; lidar_report provides corrected scope and qualifications.")
    destination.mkdir(parents=True, exist_ok=False)
    for name, value in output_bytes.items():
        with (destination / name).open("xb") as handle:
            handle.write(value)
    with (destination / "REPORTING-REVISION.json").open("x", encoding="utf-8") as handle:
        json.dump(receipt, handle, indent=1, allow_nan=False)
        handle.write("\n")
    return receipt


def spread(v):
    import numpy as np
    p = np.percentile(v, [5, 16, 50, 84, 95]); a = np.abs(v)
    return dict(n=int(len(v)), median_abs_m=round(float(np.median(a)), 3), p68_abs_m=round(float(np.percentile(a, 68)), 3), p95_abs_m=round(float(np.percentile(a, 95)), 3),
                rms_m=round(float(np.sqrt(np.mean(v ** 2))), 3), percentiles_5_16_50_84_95_m=[round(float(x), 3) for x in p])


def main(a):
    import cv2
    import numpy as np
    out = Path(a.out).resolve(); model = json.loads((out / "model.json").read_text()); manifest = json.loads((out / "manifest.json").read_text())
    v = np.array(model["vertices"]); cell = float(model["cell_size_m"]); origin = model["origin"]
    dem = cv2.imread(str(a.dem), cv2.IMREAD_UNCHANGED)
    if dem is None or dem.ndim != 2: raise ValueError("The lidar raster could not be read as one band of heights")
    dem = dem.astype(np.float64); dem[(dem < -1000) | (dem > 9000)] = np.nan; x0, y0, x1, y1 = [float(s) for s in a.bounds.split(",")]; H, W = dem.shape
    east = v[:, 0] + origin["utm_east"]; north = v[:, 1] + origin["utm_north"]
    col = (east - x0) / (x1 - x0) * W - 0.5; row = (y1 - north) / (y1 - y0) * H - 0.5
    inside = (col >= 0) & (col < W - 1) & (row >= 0) & (row < H - 1)
    ground = np.full(len(v), np.nan); c0 = np.floor(col[inside]).astype(int); r0 = np.floor(row[inside]).astype(int); fc = col[inside] - c0; fr = row[inside] - r0
    ground[inside] = (dem[r0, c0] * (1 - fc) * (1 - fr) + dem[r0, c0 + 1] * fc * (1 - fr) + dem[r0 + 1, c0] * (1 - fc) * fr + dem[r0 + 1, c0 + 1] * fc * fr)   # between the four lidar cells around each point
    # smooth cells, from the reconstruction alone
    ij = np.floor(v[:, :2] / cell).astype(int); ij -= ij.min(0); shape = tuple(ij.max(0) + 1)
    z = np.full(shape, np.nan); z[ij[:, 0], ij[:, 1]] = v[:, 2]; have = np.isfinite(z).astype(np.float32); zf = np.nan_to_num(z).astype(np.float32)
    n = cv2.blur(have, (3, 3)); mean = cv2.blur(zf, (3, 3)) / np.maximum(n, 1e-6); var = cv2.blur(zf * zf, (3, 3)) / np.maximum(n, 1e-6) - mean ** 2
    rough = np.sqrt(np.maximum(var, 0)); full = n > 0.99                      # all eight neighbours present
    smooth = full[ij[:, 0], ij[:, 1]] & (rough[ij[:, 0], ij[:, 1]] < a.smooth) & np.isfinite(ground)
    if smooth.sum() < 500: raise RuntimeError("Too little smooth surface inside the lidar raster (%d cells)" % int(smooth.sum()))
    dz = v[:, 2] - ground; offset = float(np.median(dz[smooth]))
    for _ in range(3): offset = float(np.median(dz[smooth & (np.abs(dz - offset) < 1.0)]))      # robust refinement; this also removes any constant bias
    peak = offset; d = dz - peak; x = v[:, 0]; y = v[:, 1]; sel = smooth & (np.abs(d) < 1.0)
    A = np.c_[np.ones(sel.sum()), x[sel], y[sel]]; coef, *_ = np.linalg.lstsq(A, d[sel], rcond=None); flat = d - (coef[0] + coef[1] * x + coef[2] * y)
    r2 = (x - x[sel].mean()) ** 2 + (y - y[sel].mean()) ** 2; sel2 = smooth & (np.abs(flat) < 1.0)
    B = np.c_[np.ones(sel2.sum()), x[sel2], y[sel2], r2[sel2]]; c2, *_ = np.linalg.lstsq(B, d[sel2], rcond=None); reach = float(np.sqrt(np.percentile(r2[sel2], 95)))
    result = dict(schema="survey3d-lidar-check-v1", lidar=dict(source=a.source, raster=str(a.dem), bounds_utm=[x0, y0, x1, y1], pixel_m=round((x1 - x0) / W, 3)),
                  smooth_rule="a cell with all eight neighbours whose 3x3 height spread is under %.2f m; chosen before reading lidar" % a.smooth,
                  surface_cells=int(len(v)), smooth_cells=int(smooth.sum()), smooth_share=round(float(smooth.mean()), 3),
                  takeoff_elevation_m=round(peak, 2),
                  as_placed=dict(note="one constant offset removed, nothing else", **spread(d[smooth])),
                  as_placed_within_1m=dict(note="absolute offset-adjusted residual < 1 m; excluded cells are not independently classified", share_of_smooth=round(float(sel.sum() / smooth.sum()), 3), **spread(d[sel])),
                  tilt=dict(east_cm_per_100m=round(float(coef[1] * 1e4), 1), north_cm_per_100m=round(float(coef[2] * 1e4), 1),
                            note="fitted residual plane on the offset-adjusted < 1 m subset; cause is unverified"),
                  after_removing_tilt_within_1m=spread(flat[sel2]),
                  bowl=dict(edge_radius_m=round(reach, 1), height_at_edge_cm=round(float(c2[3] * reach * reach * 100), 1),
                            note="fitted quadratic radial residual term on the plane-adjusted selection; cause is unverified"))
    (out / "lidar-check.json").write_text(json.dumps(result, indent=1))
    reference_path = out / "reference-points.json"
    reference = json.loads(reference_path.read_text()) if reference_path.exists() else None
    revised = apply_lidar_reporting(manifest, result, reference)
    (out / "manifest.json").write_text(json.dumps(revised, indent=1, allow_nan=False))
    print(json.dumps(result, indent=1), flush=True)


def cli(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dem")
    ap.add_argument("--bounds")
    ap.add_argument("--source", default="public lidar")
    ap.add_argument("--smooth", type=float, default=0.08,
                    help="largest 3x3 height spread, metres, for a cell to count as smooth")
    ap.add_argument("--report-only", action="store_true",
                    help="build corrected metadata from retained JSON without recomputing measurements")
    ap.add_argument("--metadata-output", help="new directory outside the retained result")
    args = ap.parse_args(argv)
    if args.report_only:
        if not args.metadata_output:
            ap.error("--report-only requires --metadata-output")
        if args.dem or args.bounds:
            ap.error("--report-only reads retained measurements; omit --dem and --bounds")
        print(json.dumps(write_reporting_revision(args.out, args.metadata_output), indent=1), flush=True)
    else:
        if args.metadata_output:
            ap.error("--metadata-output requires --report-only")
        if not args.dem or not args.bounds:
            ap.error("computing a check requires --dem and --bounds")
        main(args)


if __name__ == "__main__":
    cli()
