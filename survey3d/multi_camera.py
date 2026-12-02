"""Run and qualify joint static-site reconstruction from two virtual cameras."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
QUALIFICATION_NAME = "multi-camera-qualification.json"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(".writing")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def source_registration(captured, registered, held_out):
    """Count each partition independently, including holdout residuals."""
    groups = {}
    for camera_id in sorted({frame["camera_id"] for frame in captured.values()}):
        images = {name for name, frame in captured.items() if frame["camera_id"] == camera_id}
        accepted = images & registered.keys()
        holdout = accepted & held_out
        rmse = None
        if holdout:
            rmse = math.sqrt(sum(registered[name]["station_residual_m"] ** 2
                                 for name in holdout) / len(holdout))
        groups[camera_id] = {
            "captured": len(images),
            "registered": len(accepted),
            "registered_fraction": len(accepted) / len(images),
            "held_out_stations": len(holdout),
            "held_out_station_rmse_m": rmse,
        }
    return groups


def overlap_statistics(sources, sparse_tracks, dense_pairs):
    mixed_landmarks = 0
    registered_image_pairs = set()
    total_landmarks = 0
    for track in sparse_tracks:
        total_landmarks += 1
        by_source = {}
        for image in track:
            by_source.setdefault(sources[image], []).append(image)
        if len(by_source) < 2:
            continue
        mixed_landmarks += 1
        camera_a, camera_b = sorted(by_source)
        registered_image_pairs.update((a, b) for a in by_source[camera_a]
                                      for b in by_source[camera_b])
    retained = [pair for pair in dense_pairs if pair["retained"] > 0]
    mixed_dense = [pair for pair in retained
                   if sources[pair["first"]] != sources[pair["second"]]]
    return {
        "sparse_landmarks": total_landmarks,
        "cross_camera_sparse_landmarks": mixed_landmarks,
        "cross_camera_registered_image_pairs_with_common_landmarks": len(registered_image_pairs),
        "retained_stereo_pairs": len(retained),
        "cross_camera_retained_stereo_pairs": len(mixed_dense),
        "cross_camera_dense_observations": sum(pair["retained"] for pair in mixed_dense),
        "all_retained_stereo_pairs_cross_camera": bool(retained) and retained == mixed_dense,
    }


def partition_alignment(solved, frames, sources):
    """Fit alignment on one partition and predict the stations in the other."""
    import numpy as np
    from reconstruct import similarity, transform

    result = {}
    for camera_id in sorted(set(sources.values())):
        trained = [name for name in solved if sources[name] == camera_id]
        withheld = [name for name in solved if sources[name] != camera_id]
        inputs = [solved[name].projection_center() for name in trained]
        known = [frames[name]["center"] for name in trained]
        prediction = transform([solved[name].projection_center() for name in withheld],
                               similarity(inputs, known))
        errors = np.linalg.norm(prediction - np.array([frames[name]["center"]
                                                     for name in withheld]), axis=1)
        result[camera_id] = {
            "alignment_fit_stations": len(trained),
            "other_source_held_out_stations": len(withheld),
            "other_source_held_out_rmse_m": float(np.sqrt(np.mean(errors ** 2))),
        }
    return result


def qualify(output):
    import pycolmap
    from evaluate import evaluate

    result = output / "result"
    withheld = output / "withheld" / "ground_truth.npz"
    capture = load(result / "capture.json")
    manifest_path = result / "manifest.json"
    manifest = load(manifest_path)
    if manifest["status"] != "reconstructed":
        raise ValueError("Qualification requires a newly reconstructed result")
    if (result / "ground_truth.npz").exists():
        raise ValueError("Keep renderer truth withheld until evaluation")
    if digest(withheld) != capture["ground_truth_sha256"]:
        raise ValueError("Withheld truth bytes differ from the capture record")

    record = result / "source-record.jsonl"
    if digest(record) != capture["source_record_sha256"]:
        raise ValueError("Camera source record changed")
    stations = {row["index"]: row for row in
                map(json.loads, record.read_text(encoding="utf-8").splitlines())}
    frames = {frame["image"]: frame for frame in capture["frames"]}
    capture_fields = ("index", "camera_id", "camera_frame", "lat", "lon", "rel_alt", "t")
    for frame in frames.values():
        station = stations[frame["index"]]
        if any(frame[field] != station[field] for field in capture_fields):
            raise ValueError("Capture does not match its recorded source station")
    sources = {name: frame["camera_id"] for name, frame in frames.items()}
    if len(set(sources.values())) != 2:
        raise ValueError("Qualification requires two distinct camera sources")

    model_path = result / "model.json"
    model = load(model_path)
    registered = {camera["image"].removeprefix("images/"): camera
                  for camera in model["cameras"]}
    for name, camera in registered.items():
        camera.update({field: frames[name][field] for field in ("camera_id", "camera_frame")})
        camera["source_record_index"] = frames[name]["index"]
        camera["image_sha256"] = frames[name]["sha256"]
    model["camera_intrinsics"] = capture["sensor"]

    details = load(result / "reconstruction.json")
    groups = source_registration(frames, registered, set(details["alignment"]["holdout_names"]))
    rec = pycolmap.Reconstruction(str(result / "colmap"))
    solved = {im.name: im for im in rec.images.values() if im.has_pose}
    if solved.keys() != registered.keys():
        raise ValueError("Registered camera list differs from the joint COLMAP solve")
    names = {im.image_id: im.name for im in solved.values()}
    tracks = ([names[element.image_id] for element in point.track.elements]
              for point in rec.points3D.values())
    overlap = overlap_statistics(sources, tracks, details["pair_statistics"])
    transfer = partition_alignment(solved, frames, sources)
    checks = {
        "at_least_80pct_registered_in_each_camera":
            all(group["registered_fraction"] >= .8 for group in groups.values()),
        "each_camera_holdout_rmse_under_0_5m":
            all(group["held_out_station_rmse_m"] is not None
                and group["held_out_station_rmse_m"] < .5 for group in groups.values()),
        "at_least_100_cross_camera_sparse_landmarks":
            overlap["cross_camera_sparse_landmarks"] >= 100,
        "at_least_10_cross_camera_stereo_pairs":
            overlap["cross_camera_retained_stereo_pairs"] >= 10,
        "both_partition_alignment_transfers_under_0_5m":
            all(record["other_source_held_out_rmse_m"] < .5 for record in transfer.values()),
    }

    write_json(model_path, model)
    evaluation_input = result / "ground_truth.npz"
    shutil.copyfile(withheld, evaluation_input)
    try:
        surface_passed = evaluate(result)
    finally:
        evaluation_input.unlink()
    manifest = load(manifest_path)
    evaluation = load(result / "evaluation.json")
    report = {
        "schema": "survey3d-multi-camera-qualification-v1",
        "survey_id": capture["survey_id"],
        "simulation": True,
        "source_camera_registration": groups,
        "shared_known_intrinsics": capture["sensor"],
        "cross_camera_overlap": overlap,
        "fit_from_one_source_predict_other_source": transfer,
        "surface": {
            "metrics": evaluation["survey_surface"],
            "evaluated_footprint_vertices": evaluation["central_survey_vertices"],
            "coverage_pct": manifest["metrics"]["survey_coverage_pct"],
            "mean_reprojection_error_px": manifest["metrics"]["reprojection_error_px"],
            "mesh_vertices": manifest["counts"]["mesh_vertices"],
            "mesh_faces": manifest["counts"]["mesh_faces"],
        },
        "sha256": {
            "capture.json": digest(result / "capture.json"),
            "source-record.jsonl": digest(record),
            "trajectory.json": digest(result / "trajectory.json"),
            "model.json": digest(model_path),
            "reconstruction.json": digest(result / "reconstruction.json"),
            "evaluation.json": digest(result / "evaluation.json"),
            "withheld/ground_truth.npz": digest(withheld),
        },
        "checks": {**evaluation["checks"], **checks},
        "passed": surface_passed and all(checks.values()),
        "limits": [
            "Two virtual cameras share fixed pinhole intrinsics and nadir orientation. "
            "Separate offsets and altitudes create distinct overlapping traversals.",
            "Joint COLMAP uses imagery from both cameras. The per-source transfer holds out "
            "the other camera's station coordinates from the alignment fit, not its images.",
            "Withheld renderer truth assesses vertical surface error for a static heightfield. "
            "Mixed optics, moving objects, hidden surfaces and real-camera accuracy remain untested.",
        ],
    }
    qualification = result / QUALIFICATION_NAME
    write_json(qualification, report)
    manifest["acceptance"].update(checks)
    manifest["artifacts"]["multi_camera_qualification"] = QUALIFICATION_NAME
    manifest["hashes"][QUALIFICATION_NAME] = digest(qualification)
    manifest["multi_camera"] = {
        "source_camera_registration": groups,
        "cross_camera_overlap": overlap,
        "qualification_sha256": manifest["hashes"][QUALIFICATION_NAME],
    }
    manifest["status"] = "complete" if report["passed"] else "evaluation_failed"
    write_json(manifest_path, manifest)
    print(json.dumps(report, indent=2), flush=True)
    return report["passed"]


def run(output, threads):
    if output.exists() and any(output.iterdir()):
        raise ValueError("Choose a new empty output directory")
    env = os.environ.copy()
    env.update(dict.fromkeys(("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                              "NUMEXPR_NUM_THREADS"), str(threads)))
    result = output / "result"
    fixture = output / "fixture"
    for script, arguments in (
        ("release/multi_camera_fixture.py", ["--out", fixture]),
        ("survey3d/render_site.py", ["--trajectory", fixture / "trajectory.json",
                                    "--out", result, "--spacing", 6]),
    ):
        subprocess.run([sys.executable, "-u", str(ROOT / script), *map(str, arguments)],
                       env=env, check=True)
    withheld = output / "withheld"
    withheld.mkdir()
    for name in ("ground_truth.npz", "scene_truth.json"):
        (result / name).replace(withheld / name)
    subprocess.run([sys.executable, "-u", str(ROOT / "survey3d/reconstruct.py"),
                    "--out", str(result), "--threads", str(threads)], env=env, check=True)
    return qualify(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--threads", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--qualify-existing", action="store_true",
                        help="Qualify a completed reconstruction with truth already withheld")
    args = parser.parse_args()
    # Bound affinity when available, including libraries that ignore thread environment settings.
    if hasattr(os, "sched_getaffinity") and hasattr(os, "sched_setaffinity"):
        available = sorted(os.sched_getaffinity(0))
        os.sched_setaffinity(0, available[:args.threads])
    output = args.out.resolve()
    passed = qualify(output) if args.qualify_existing else run(output, args.threads)
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
