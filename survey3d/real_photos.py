"""Reconstruct a site from real drone photographs.

The simulated path (render_site.py, reconstruct.py) knows its camera exactly. Real photographs do not: the lens is
unknown and the only positions are each photograph's own GPS tag. This module

  prepare      reads each photograph's tags, writes working copies and small previews, and places every camera
               station in metres (UTM east and north, height above the take-off point);
  reconstruct  lets COLMAP solve the cameras AND the lens (focal length, distortion) from the photographs, removes the
               lens distortion, places the result on the map with the GPS stations (one in five held out), then runs
               the same rectified stereo and surface steps as reconstruct.py and writes the same result files, so
               survey_view/build.py can show it;
  points       if the photo set comes with reference ground points marked in its photographs (an OpenDroneMap
               gcp file), triangulates them from the solved cameras and compares.

Nothing here reads a ground-truth scene: with real photographs there is none.

    python -I real_photos.py prepare --photos /abs/photos --out /abs/result --survey-id NAME
    python -I real_photos.py reconstruct --out /abs/result --threads 10
    python -I real_photos.py points --out /abs/result --gcp /abs/photos/gcp_file.txt
"""
import argparse, hashlib, json, math, re, sys, time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))      # run with -I: name this folder ourselves
import numpy as np


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def utm(lat, lon, zone=None):
    """WGS84 latitude and longitude to UTM east and north in metres (Krueger series; checked against PROJ to under 1 mm)."""
    zone = zone or int((lon + 180) // 6) + 1
    a, f = 6378137.0, 1 / 298.257223563; n = f / (2 - f); A = a / (1 + n) * (1 + n * n / 4 + n ** 4 / 64)
    al = (n / 2 - 2 * n * n / 3 + 5 * n ** 3 / 16, 13 * n * n / 48 - 3 * n ** 3 / 5, 61 * n ** 3 / 240)
    phi, lam = math.radians(lat), math.radians(lon - (zone * 6 - 183)); c = 2 * math.sqrt(n) / (1 + n)
    t = math.sinh(math.atanh(math.sin(phi)) - c * math.atanh(c * math.sin(phi)))
    xi, eta = math.atan2(t, math.cos(lam)), math.atanh(math.sin(lam) / math.sqrt(1 + t * t))
    east = 500000 + 0.9996 * A * (eta + sum(al[j] * math.cos(2 * (j + 1) * xi) * math.sinh(2 * (j + 1) * eta) for j in range(3)))
    north = 0.9996 * A * (xi + sum(al[j] * math.sin(2 * (j + 1) * xi) * math.cosh(2 * (j + 1) * eta) for j in range(3)))
    return east, north + (0 if lat >= 0 else 10000000), zone


# ------------------------------------------------------------------------------------------------ prepare
def tags(path):
    from PIL import Image
    im = Image.open(path); ex = im.getexif(); ifd = ex.get_ifd(0x8769); gps = ex.get_ifd(0x8825)
    head = open(path, "rb").read(262144).decode("latin1")          # DJI writes flight facts as XMP text near the start

    def xmp(key):
        m = re.search(key + r'="([-+0-9.]+)"', head); return float(m.group(1)) if m else None
    dms = lambda v, ref: (float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600) * (-1 if ref in ("S", "W") else 1)
    if 2 not in gps or 4 not in gps: raise ValueError("%s carries no GPS position" % path.name)
    return im, dict(original_size=list(im.size), camera=str(ex.get(0x0110) or "").strip("\x00 "), focal_mm=float(ifd.get(0x920A) or 0) or None,
                    focal35_mm=float(ifd.get(0xA405) or 0) or None, taken=ifd.get(0x9003), lat=dms(gps[2], gps[1]), lon=dms(gps[4], gps[3]),
                    gps_alt=float(gps[6]) if 6 in gps else None, rel_alt=xmp("drone-dji:RelativeAltitude"),
                    gimbal_pitch=xmp("drone-dji:GimbalPitchDegree"), yaw=xmp("drone-dji:FlightYawDegree"))


def prepare(a):
    from PIL import Image
    src = Path(a.photos).resolve(); out = Path(a.out).resolve(); (out / "images").mkdir(parents=True, exist_ok=True); (out / "thumbs").mkdir(exist_ok=True)
    files = sorted(p for p in src.iterdir() if p.suffix.lower() in (".jpg", ".jpeg"))
    if len(files) < 12: raise ValueError("At least 12 photographs are needed")
    rows = []
    for i, p in enumerate(files):
        im, t = tags(p); w = a.width; h = round(im.size[1] * w / im.size[0])
        work = im.resize((w, h), Image.LANCZOS)                   # the GPS and lens tags travel with the working copy
        work.save(out / "images" / (p.stem + ".jpg"), quality=93, exif=im.info.get("exif", b""))
        work.resize((512, round(h * 512 / w)), Image.LANCZOS).save(out / "thumbs" / (p.stem + ".jpg"), quality=78)
        t.update(image=p.stem + ".jpg", original=p.name, original_sha256=sha(p), sha256=sha(out / "images" / (p.stem + ".jpg"))); rows.append(t)
        if i % 20 == 0: print("prepare %d/%d" % (i + 1, len(files)), flush=True)
    lat0 = float(np.mean([r["lat"] for r in rows])); lon0 = float(np.mean([r["lon"] for r in rows])); e0, n0, zone = utm(lat0, lon0)
    have_rel = all(r["rel_alt"] is not None for r in rows); base = 0.0 if have_rel else min(r["gps_alt"] or 0.0 for r in rows)
    t0 = datetime.strptime(rows[0]["taken"], "%Y:%m:%d %H:%M:%S") if rows[0]["taken"] else None
    for r in rows:
        e, n, _ = utm(r["lat"], r["lon"], zone); up = r["rel_alt"] if have_rel else (r["gps_alt"] or 0.0) - base
        r["center"] = [round(e - e0, 4), round(n - n0, 4), round(up, 3)]
        r["t"] = (datetime.strptime(r["taken"], "%Y:%m:%d %H:%M:%S") - t0).total_seconds() if (t0 and r["taken"]) else None
    w, h = a.width, round(rows[0]["original_size"][1] * a.width / rows[0]["original_size"][0])
    meta = dict(schema="survey3d-photographs-v1", survey_id=a.survey_id, simulation=False,
                source="Real drone photographs. Camera positions are the photographs' own GPS tags; the lens is solved from the photographs.",
                photo_set=dict(name=a.set_name, url=a.set_url, licence=a.set_licence, folder=str(src)),
                origin=dict(lat=lat0, lon=lon0, utm_zone=zone, utm_east=e0, utm_north=n0, hae=None,
                            height_datum="metres above the take-off point (DJI relative altitude)" if have_rel else "metres above the lowest GPS altitude in the set"),
                sensor=dict(width=w, height=h, camera=rows[0]["camera"], focal_mm=rows[0]["focal_mm"], focal35_mm=rows[0]["focal35_mm"],
                            original_size=rows[0]["original_size"], lens="unknown: solved in reconstruction"),
                frames=rows)
    (out / "capture.json").write_text(json.dumps(meta, indent=1))
    span = np.ptp(np.array([r["center"] for r in rows]), axis=0)
    print(json.dumps(dict(photographs=len(rows), camera=rows[0]["camera"], working_size=[w, h], stations_span_m=[round(float(v), 1) for v in span],
                          minutes=round((rows[-1]["t"] or 0) / 60, 1))), flush=True)


# ------------------------------------------------------------------------------------------------ reconstruct
def reconstruct(a):
    import cv2, pycolmap
    from concurrent.futures import ThreadPoolExecutor
    from reconstruct import dense_pair, pose, similarity, transform, write_ply      # the simulated path's own stereo and alignment
    from surface import build_surface
    started = time.time(); out = Path(a.out).resolve(); meta = json.loads((out / "capture.json").read_text()); threads = a.threads
    images = out / "images"; db = out / "database.db"; sparse = out / "sparse"; sparse.mkdir(exist_ok=True); frames = {f["image"]: f for f in meta["frames"]}
    for name, f in frames.items():
        if sha(images / name) != f["sha256"]: raise ValueError("photograph changed: " + name)
    cv2.setNumThreads(threads)
    if not (out / "colmap" / "images.bin").exists():
        if db.exists(): db.unlink()
        # One physical camera for the whole flight; the lens model has two radial and two tangential terms, all solved.
        pycolmap.extract_features(str(db), str(images), camera_mode=pycolmap.CameraMode.SINGLE, camera_model="OPENCV",
                                  extraction_options={"num_threads": threads, "max_image_size": meta["sensor"]["width"], "sift": {"max_num_features": 8000}},
                                  device=pycolmap.Device.cpu)
        print("features done %.0f s" % (time.time() - started), flush=True)
        pycolmap.match_exhaustive(str(db), matching_options={"num_threads": threads}, device=pycolmap.Device.cpu)
        print("matching done %.0f s" % (time.time() - started), flush=True)
        models = pycolmap.incremental_mapping(str(db), str(images), str(sparse), options={
            "num_threads": threads, "random_seed": 712, "multiple_models": False, "min_model_size": 10,
            "ba_refine_focal_length": True, "ba_refine_principal_point": False, "ba_refine_extra_params": True,
            "ba_global_max_num_iterations": 40, "max_runtime_seconds": 3000, "mapper": {"num_threads": threads}})
        if not models: raise RuntimeError("COLMAP found no connected model in these photographs")
        rec = max(models.values(), key=lambda r: r.num_reg_images()); (out / "colmap").mkdir(exist_ok=True); rec.write(str(out / "colmap"))
        print("cameras solved %.0f s" % (time.time() - started), flush=True)
    rec = pycolmap.Reconstruction(str(out / "colmap"))
    cam = next(iter(rec.cameras.values())); lens = dict(model=str(cam.model).split(".")[-1], params=[float(v) for v in cam.params], width=cam.width, height=cam.height)
    if not (out / "undist" / "sparse" / "images.bin").exists():
        pycolmap.undistort_images(str(out / "undist"), str(out / "colmap"), str(images))
    und = pycolmap.Reconstruction(str(out / "undist" / "sparse"))
    registered = sorted([im for im in und.images.values() if im.has_pose], key=lambda x: x.name)
    if len(registered) < max(12, 0.5 * len(frames)): raise RuntimeError("Fewer than half of the photographs were placed (%d of %d)" % (len(registered), len(frames)))
    cams = np.array([im.projection_center() for im in registered]); stations = np.array([frames[im.name]["center"] for im in registered])
    hold = np.arange(len(cams)) % 5 == 0; sim = similarity(cams[~hold], stations[~hold]); placed = transform(cams, sim)
    residual = np.linalg.norm(placed - stations, axis=1); horizontal = np.linalg.norm((placed - stations)[:, :2], axis=1)
    keep = [p for p in und.points3D.values() if p.error < 2.5 and p.track.length() >= 3]
    pts = np.array([p.xyz for p in keep]); rgb = np.array([p.color for p in keep]); world = transform(pts, sim); write_ply(out / "sparse.ply", world, rgb)
    print("placed %d of %d photographs; GPS hold-out RMS %.2f m (horizontal %.2f m); scale %.5f" % (
        len(registered), len(frames), float(np.sqrt(np.mean(residual[hold] ** 2))), float(np.sqrt(np.mean(horizontal[hold] ** 2))), sim[0]), flush=True)

    # stereo: each photograph with the next one and the one after it on the same pass (little turn between them)
    def seen_depth(im, R, t):
        ids = [p.point3D_id for p in im.points2D if p.has_point3D()]
        xyz = np.array([und.points3D[i].xyz for i in ids if i in und.points3D]) if ids else pts
        z = (xyz @ R.T + t)[:, 2]; z = z[z > 0]
        return float(np.median(z)) if len(z) > 20 else None

    jobs = []
    for i, first in enumerate(registered):
        R1, t1 = pose(first); depth = seen_depth(first, R1, t1)
        if depth is None: continue
        for j in (i + 1, i + 2):
            if j >= len(registered): continue
            second = registered[j]; R2, t2 = pose(second); base = float(np.linalg.norm(placed[j] - placed[i])); metric_depth = depth * sim[0]
            turn = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(R2 @ R1.T) - 1) / 2))))
            if turn > 12 or not (0.05 * metric_depth <= base <= 0.45 * metric_depth): continue
            jobs.append((len(jobs), first, second, R1, t1, R2, t2, depth, base, turn))
    lo = np.percentile(world, 0.5, axis=0) - [10, 10, 3]; hi = np.percentile(world, 99.5, axis=0) + [10, 10, 25]

    def run(job):
        k, first, second, R1, t1, R2, t2, depth, base, turn = job
        im1 = cv2.imread(str(out / "undist" / "images" / first.name)); im2 = cv2.imread(str(out / "undist" / "images" / second.name))
        d, c, stat = dense_pair(im1, im2, und.cameras[first.camera_id].calibration_matrix(), und.cameras[second.camera_id].calibration_matrix(), R1, t1, R2, t2, depth)
        if len(d):
            d = transform(d, sim); good = np.isfinite(d).all(1) & (d >= lo).all(1) & (d <= hi).all(1); d, c = d[good], c[good]
            if len(d) > a.per_pair: pick = np.random.default_rng(712 + k).choice(len(d), a.per_pair, replace=False); d, c = d[pick], c[pick]
        return k, d, c, {"first": first.name, "second": second.name, "baseline_m": round(base, 2), "turn_deg": round(turn, 1), **stat, "retained": len(d)}

    dense = []; colors = []; labels = []; pair_stats = []
    with ThreadPoolExecutor(max_workers=max(1, min(8, threads))) as pool:
        for n, (k, d, c, stat) in enumerate(pool.map(run, jobs)):
            pair_stats.append(stat)
            if len(d): dense.append(d.astype(np.float32)); colors.append(c.astype(np.uint8)); labels.append(np.full(len(d), k, dtype=np.int32))
            if n % 25 == 0: print("stereo %d/%d %s" % (n + 1, len(jobs), stat.get("status")), flush=True)
    if not dense or sum(len(x) for x in dense) < 20000: raise RuntimeError("Stereo produced too few points")
    dense = np.concatenate(dense).astype(np.float64); colors = np.concatenate(colors); labels = np.concatenate(labels)
    np.savez_compressed(out / "dense_observations.npz", points=dense.astype(np.float32), colors=colors, pair_ids=labels)
    print("stereo done: %d pairs, %d points, %.0f s" % (len(jobs), len(dense), time.time() - started), flush=True)
    span = np.percentile(dense[:, :2], 98, axis=0) - np.percentile(dense[:, :2], 2, axis=0)
    cell = float(np.clip(math.sqrt(span[0] * span[1] / a.target_vertices), 0.3, 2.0)) if not a.cell else a.cell
    surface, surf_color, tri, support = build_surface(dense, colors, labels, cell)
    write_ply(out / "model.ply", surface, surf_color)
    with open(out / "model.obj", "w") as f:
        f.write("# Surface from real drone photographs, east north up metres from the survey origin\n")
        for p, c in zip(surface, surf_color): f.write("v %.4f %.4f %.4f %.4f %.4f %.4f\n" % (*p, *(c / 255)))
        for face in tri: f.write("f %d %d %d\n" % tuple(face + 1))
    origin = meta["origin"]; method = ("COLMAP solves cameras and lens from the photographs alone; lens distortion removed; rectified OpenCV stereo on "
                                       "neighbouring photographs; a surface cell needs two stereo pairs; placed on the map by the photographs' GPS tags")
    cameras = [{"image": "thumbs/" + im.name, "name": frames[im.name]["original"], "t": frames[im.name]["t"], "x": round(float(p[0]), 3), "y": round(float(p[1]), 3), "z": round(float(p[2]), 3),
                "lat": frames[im.name]["lat"], "lon": frames[im.name]["lon"], "rel_alt": frames[im.name]["center"][2], "station_residual_m": round(float(r), 3)}
               for im, p, r in zip(registered, placed, residual)]
    model = {"schema": "survey3d-model-v1", "origin": origin, "axes": "east,north,up metres", "source": method,
             "vertices": np.round(surface, 3).tolist(), "colors": surf_color.tolist(), "faces": tri.tolist(), "cameras": cameras,
             "bounds": np.round([surface.min(0), surface.max(0)], 3).tolist(), "cell_size_m": round(cell, 3), "support_pair_count": support.tolist()}
    (out / "model.json").write_text(json.dumps(model, separators=(",", ":")))
    (out / "reconstruction.json").write_text(json.dumps({"summary": rec.summary(), "lens": lens,
        "alignment": {"scale": sim[0], "rotation": sim[1].tolist(), "translation": sim[2].tolist(), "fit_camera_count": int((~hold).sum()), "holdout_camera_count": int(hold.sum())},
        "unplaced": sorted(set(frames) - {im.name for im in registered}), "pair_statistics": pair_stats}, indent=1))
    manifest = {"schema": "survey3d-result-v1", "survey_id": meta["survey_id"], "result_id": meta["survey_id"], "simulation": False, "status": "complete",
                "origin": origin, "photo_set": meta.get("photo_set"), "sensor": meta["sensor"], "lens_solved": lens,
                "counts": {"photographs": len(frames), "images": len(registered), "registered_cameras": len(registered), "sparse_points": len(world), "dense_points": int(len(dense)),
                           "mesh_vertices": len(surface), "mesh_faces": len(tri), "stereo_pairs": len(jobs), "min_retained_pair_support": int(support.min())},
                "metrics": {"reprojection_error_px": float(rec.compute_mean_reprojection_error()),
                            "camera_holdout_rmse_m": float(np.sqrt(np.mean(residual[hold] ** 2))), "camera_holdout_horizontal_rmse_m": float(np.sqrt(np.mean(horizontal[hold] ** 2))),
                            "surface_extent_m": [round(float(v), 1) for v in (surface.max(0) - surface.min(0))], "cell_size_m": round(cell, 3)},
                "method": method, "geometry_inputs": ["images/*.jpg"], "georeferencing_input": "each photograph's own GPS tag (consumer GPS: metres, not centimetres)",
                "ground_truth_used_by_reconstruction": False,
                "limitations": ["Position on the map is only as good as the drone's own GPS", "No surveyed heights: vertical accuracy is not measured by this file",
                                "A 2.5D surface: walls, undersides and the inside of tree crowns are absent", "Water and moving leaves match poorly and leave holes"],
                "software": {"pycolmap": pycolmap.__version__, "opencv": cv2.__version__, "numpy": np.__version__, "backend": "CPU", "threads": threads},
                "artifacts": {"model": "model.json", "point_cloud": "model.ply", "mesh": "model.obj", "images": "images/", "previews": "thumbs/", "capture": "capture.json",
                              "reconstruction": "reconstruction.json", "sparse_cloud": "sparse.ply"},
                "reconstruction_seconds": round(time.time() - started, 1)}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps({k: manifest[k] for k in ("counts", "metrics", "lens_solved", "reconstruction_seconds")}), flush=True)


# ------------------------------------------------------------------------------------------------ reference points
def points(a):
    import pycolmap
    from reconstruct import transform
    out = Path(a.out).resolve(); meta = json.loads((out / "capture.json").read_text()); details = json.loads((out / "reconstruction.json").read_text())
    al = details["alignment"]; sim = (al["scale"], np.array(al["rotation"]), np.array(al["translation"]))
    rec = pycolmap.Reconstruction(str(out / "colmap")); by_name = {im.name: im for im in rec.images.values() if im.has_pose}
    lines = Path(a.gcp).read_text().strip().splitlines(); zone = re.search(r"\+zone=(\d+)", lines[0])
    if not zone or int(zone.group(1)) != meta["origin"]["utm_zone"]: raise ValueError("Reference points are not in this survey's UTM zone: " + lines[0])
    scale = meta["sensor"]["width"] / meta["sensor"]["original_size"][0]; groups = {}
    for line in lines[1:]:
        e, n, z, px, py, name = line.split()[:6]; groups.setdefault((float(e), float(n)), []).append((float(px) * scale, float(py) * scale, Path(name).stem + ".jpg"))
    rows = []
    for (e, n), obs in groups.items():
        A = np.zeros((3, 3)); b = np.zeros(3); used = 0
        for px, py, name in obs:
            im = by_name.get(name)
            if im is None: continue
            p = im.cam_from_world(); R = np.asarray(p.rotation.matrix()); t = np.asarray(p.translation); cam = rec.cameras[im.camera_id]
            ray = R.T @ np.array([*cam.cam_from_img(np.array([px, py])), 1.0]); ray /= np.linalg.norm(ray); C = -R.T @ t
            M = np.eye(3) - np.outer(ray, ray); A += M; b += M @ C; used += 1
        if used < 2: continue
        X = transform(np.linalg.solve(A, b)[None, :], sim)[0]
        rows.append(dict(reference=[e, n], photographs=used, found=[round(float(X[0] + meta["origin"]["utm_east"]), 3), round(float(X[1] + meta["origin"]["utm_north"]), 3)], height_above_takeoff_m=round(float(X[2]), 2)))
    if len(rows) < 2: raise RuntimeError("Fewer than two reference points could be located")
    ref = np.array([r["reference"] for r in rows]); got = np.array([r["found"] for r in rows]); off = got - ref; shift = off.mean(0)
    for r, o in zip(rows, off): r["offset_m"] = [round(float(o[0]), 3), round(float(o[1]), 3)]
    pairs = [(i, j) for i in range(len(rows)) for j in range(i + 1, len(rows))]
    dd = np.array([np.linalg.norm(got[i] - got[j]) - np.linalg.norm(ref[i] - ref[j]) for i, j in pairs]); ref_d = np.array([np.linalg.norm(ref[i] - ref[j]) for i, j in pairs])
    result = dict(schema="survey3d-reference-points-v1", file=str(a.gcp), points=rows,
                  whole_shift_m=[round(float(shift[0]), 3), round(float(shift[1]), 3)], whole_shift_length_m=round(float(np.linalg.norm(shift)), 3),
                  after_removing_shift_rms_m=round(float(np.sqrt(np.mean(np.sum((off - shift) ** 2, axis=1)))), 3),
                  distances=dict(pairs=len(pairs), reference_range_m=[round(float(ref_d.min()), 1), round(float(ref_d.max()), 1)],
                                 difference_rms_m=round(float(np.sqrt(np.mean(dd ** 2))), 3), difference_max_m=round(float(np.abs(dd).max()), 3),
                                 scale_ratio=round(float(np.sum((ref_d + dd) * ref_d) / np.sum(ref_d * ref_d)), 5)),
                  note="The whole shift is the drone GPS against the reference points. Distances between points test scale and shape and do not depend on that shift.")
    (out / "reference-points.json").write_text(json.dumps(result, indent=1)); print(json.dumps(result, indent=1), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = ap.add_subparsers(dest="step", required=True)
    p = sub.add_parser("prepare"); p.add_argument("--photos", required=True); p.add_argument("--out", required=True); p.add_argument("--survey-id", required=True)
    p.add_argument("--width", type=int, default=1600); p.add_argument("--set-name", default=""); p.add_argument("--set-url", default=""); p.add_argument("--set-licence", default="")
    p = sub.add_parser("reconstruct"); p.add_argument("--out", required=True); p.add_argument("--threads", type=int, default=8)
    p.add_argument("--per-pair", type=int, default=60000, help="stereo points kept from each pair"); p.add_argument("--target-vertices", type=int, default=110000)
    p.add_argument("--cell", type=float, default=0.0, help="surface cell in metres (default: sized from the site)")
    p = sub.add_parser("points"); p.add_argument("--out", required=True); p.add_argument("--gcp", required=True)
    args = ap.parse_args(); {"prepare": prepare, "reconstruct": reconstruct, "points": points}[args.step](args)
