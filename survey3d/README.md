# Civilian 3D survey

This package reconstructs a georeferenced 2.5D site surface from overlapping photographs. COLMAP estimates camera poses and sparse geometry; OpenCV stereo supplies dense observations; surface cells require support from at least two stereo pairs. The two input paths are a static synthetic camera fixture with withheld renderer truth, and existing real photographs with their own GPS tags. Both produce the same model format for the offline survey viewer.

## Environment

Run commands from the repository root. The recorded CPU reconstruction environment used Python 3.12 on Linux. Create a separate environment with the survey package's pins:

```sh
python3.12 -m venv .venv-survey3d
. .venv-survey3d/bin/activate
python -m pip install -r survey3d/requirements.txt
python -m pip check
```

On Windows, activate `.venv-survey3d\Scripts\activate` instead. The pinned runtime packages are pycolmap 3.13.0, opencv-python-headless 4.11.0.86, NumPy 2.2.6, SciPy 1.15.3, Pillow 11.2.1, trimesh 5.2.2 and embreex 4.4.0.post1. These cover the direct imports in the survey pipeline, including Embree ray tracing. Compatible native wheels and system libraries are platform requirements; the package list is not a complete operating-system image. The separate root requirements describe a GPU mapping environment with different NumPy, OpenCV and SciPy versions and should use its own environment.

A quick import check verifies the scientific modules and ray-tracing backend without starting reconstruction:

```sh
python -c "import cv2, numpy, scipy, PIL, pycolmap, trimesh, embreex; from trimesh.ray.ray_pyembree import RayMeshIntersector; print('survey imports OK')"
```

The reporting-only command and `test_lidar_reporting.py` require only the Python standard library. All reconstruction commands below use CPU execution.

## Static synthetic camera fixture

The public fixture writes 50 inert camera stations, their source record and an explicit simulated height datum. It represents a static camera path for rendering and reconstruction. It supplies no evidence of vehicle flight, controller behavior or physical camera operation.

```sh
python release/synthetic_fixture.py --out ./work/camera-fixture
python survey3d/run.py --trajectory ./work/camera-fixture/trajectory.json --out ./work/synthetic-result --threads 4
```

Use a new output directory for each result. The runner preserves completed or interrupted directories and executes rendering, reconstruction and independent evaluation in that order. Evaluation failures retain their artifacts and return a failure exit status. The new fixture run has its own result and source identities; the historical benchmark below describes a separate retained result.

The trajectory contains `survey_id`, `origin`, `planned_points`, `frames`, `source_record` and `source_record_sha256`. Each frame supplies time, latitude, longitude and relative altitude. The renderer selects stations at an approximately 6 m baseline and uses a fixed nadir 800 × 600 camera with 580 px focal length. Coordinates use east, north and up in metres relative to the survey origin. An unavailable ellipsoid height remains null; a stated MSL height retains that datum.

The renderer owns a static scene containing non-flat terrain, a workshop, a shed and a concrete platform. Reconstruction consumes only rendered JPEGs and calibrated intrinsics; it never reads the renderer mesh or camera orientations. Camera centres establish scale and geographic alignment after image reconstruction, with every fifth registered camera held out of that fit. Only the independent evaluator reads `ground_truth.npz`, after the surface has been written.

## Existing real photographs

`real_photos.py` accepts a folder containing at least twelve overlapping JPEGs with GPS tags. Use one camera and consistent image dimensions: the implementation solves a shared lens model for the set. DJI relative-altitude tags establish height above take-off when present throughout the set; otherwise the implementation uses heights relative to the lowest GPS altitude. Usable altitude metadata is necessary to interpret the resulting scale and height datum.

The retained real result used the public [Sheffield Cross photograph set](https://github.com/pierotofy/drone_dataset_sheffield_cross), whose recorded licence is Unlicense: 172 photographs from a DJI FC300S camera, originally 4000 × 3000 pixels and processed at 1600 × 1200. Place the original JPEGs and optional `gcp_file.txt` in `./data/sheffield-cross`, then use a new result directory:

```sh
python -I survey3d/real_photos.py prepare --photos ./data/sheffield-cross --out ./work/sheffield-cross-result --survey-id sheffield-cross-local --width 1600 --set-name "Sheffield Cross" --set-url "https://github.com/pierotofy/drone_dataset_sheffield_cross" --set-licence "Unlicense"
python -I survey3d/real_photos.py reconstruct --out ./work/sheffield-cross-result --threads 4
python -I survey3d/real_photos.py points --out ./work/sheffield-cross-result --gcp ./data/sheffield-cross/gcp_file.txt
```

The `points` step is optional and requires image observations in an OpenDroneMap GCP file whose coordinates use the result's UTM zone and coordinate reference. It triangulates reference locations after camera reconstruction; it does not use them as control in the solve. Its reported distances and horizontal shift compare against the supplied coordinates. Their survey accuracy requires independent evidence.

The preparation step retains original and processed image hashes. Reconstruction verifies processed image identities before solving cameras and the shared lens, undistorts the images, aligns the reconstructed camera centres to photograph GPS stations with a held-out subset, and runs stereo. The GPS hold-out residual measures agreement with those photograph tags, not independently surveyed positional accuracy. Real imagery has no withheld renderer scene, so `evaluate.py` applies only to the synthetic path.

### Lidar comparison for a new result

Supply a north-up, one-band float height raster and its outer bounds in the same projected horizontal coordinate system as the surface. Bounds use `XMIN,YMIN,XMAX,YMAX` in metres. `check_lidar.py` samples the raster by the supplied bounds; it does not reproject the raster or infer its datum from metadata. The source label should identify the actual lidar product and its vertical datum.

For the retained Sheffield Cross comparison, the working raster covered UTM zone 17 bounds `332950,3102830,333320,3103130`. Its 0.5 m sampled pixel spacing represented a USGS 3DEP product described as a 1 m bare-earth model; resampling does not establish finer source accuracy. With a matching locally prepared raster:

```sh
python -I survey3d/check_lidar.py --out ./work/sheffield-cross-result --dem ./data/lidar/dem.tif --bounds 332950,3102830,333320,3103130 --source "USGS 3DEP FL_Peninsular_2018_D18, 1 m bare-earth model"
```

This command computes a new comparison and updates that new result's metadata. The photographs, raster and stated coordinate systems must match the intended comparison. The repository does not download or reproject the lidar raster. A fresh reconstruction may differ numerically across platforms and native-library builds; retained artifact digests identify the specific reported result.

### Correct reporting from retained measurements

Use reporting-only mode when the geometry and measurements already exist. It reads `manifest.json`, `lidar-check.json` and optional `reference-points.json`, then writes a new metadata directory outside the retained result. The destination must not already exist.

```sh
python -I survey3d/check_lidar.py --out ./work/retained-result --report-only --metadata-output ./work/corrected-metadata
```

The output contains a corrected `manifest.json`, an exact `original-manifest.json` copy, unchanged measurement files and `REPORTING-REVISION.json` with source/output hashes and the reporting-code hash. Apply the corrected manifest to a new copy of the result and retain the receipt and original manifest. This operation neither recomputes measurements nor modifies geometry, images or source metadata.

`build_lidar_report` binds three named measurements to their raw source keys. The headline uses the complete smooth-surface subset after a fitted constant offset, while residual-filtered and plane-adjusted comparisons remain separately labelled. Exact selection counts and count-derived coverage accompany each statistic. The reporting tests exercise those distinctions, rejected missing primary evidence, retained-byte preservation and destination protection:

```sh
python -m unittest discover -s survey3d -p test_lidar_reporting.py -v
```

## Retained real result and measurement limits

Result `sheffield-cross-real-20261201` registered all 172 photographs, reconstructed 109,344 sparse points and 19,210,212 retained dense stereo observations from 335 stereo pairs, and produced 155,393 surface vertices with 308,989 triangles. Its approximate extent is 224.3 × 185.0 m, with 0.461 m surface cells. Mean reprojection error is 0.554 px; held-out camera agreement with GPS tags is 0.597 m RMS, including 0.404 m horizontal RMS.

The independent lidar comparison selects cells using reconstruction-derived 3 × 3 smoothness and finite lidar support. Flat roofs and vegetation can satisfy that rule, so the selection is a **smooth-surface subset**, not an independently classified open-ground map. It covers 78,765 of 155,393 surface cells, or 50.6876114% by cell count.

| Comparison | Selected cells | Share of smooth subset | Median absolute residual | 95th percentile | RMS |
|---|---:|---:|---:|---:|---:|
| Primary: fitted constant offset only; no residual trimming | 78,765 | 100% | 0.190 m | 0.953 m | 0.624 m |
| Secondary: absolute offset-adjusted residual < 1 m | 75,447 | 95.7874691% | 0.182 m | 0.689 m | 0.307 m |
| Diagnostic: fitted plane subtracted, then absolute adjusted residual < 1 m | 75,039 | 95.2694725% | 0.131 m | 0.520 m | 0.243 m |

The fitted model-minus-lidar constant offset is **−3.64 m**. The estimator starts with the smooth-cell median and refines it three times using residuals below 1 m in magnitude. The primary summary retains every smooth cell, although that offset estimator uses residual filtering. Removing the fitted offset removes both constant datum difference and constant bias; independent absolute vertical accuracy remains unmeasured. The legacy key `takeoff_elevation_m` stores this fitted offset and does not establish a surveyed take-off elevation.

The secondary comparison excludes 3,318 smooth cells by residual magnitude. The plane diagnostic fits an intercept and slopes on those 75,447 retained cells, then reselects from all smooth cells after subtraction. Its 75,039 cells need not form a subset of the previous selection; the original v1 record did not retain the fitted plane intercept. These adjustments describe the comparison and leave the delivered geometry unchanged.

The fitted trends are +26.4 cm per 100 m east, −17.6 cm per 100 m north, and a +46.6 cm radial term at 105.9 m radius. These observations establish no particular cause. The five dataset reference points yield a 1.4 m fitted horizontal shift, 0.469 m RMS after shift removal and 0.545 m RMS pairwise distance difference across ten pairs. Their independent survey-control accuracy remains unverified.

The model represents one height per surface cell. Walls, undersides, hidden interiors and canopy interiors fall outside that representation; water and moving vegetation can leave holes. The available photographs establish reconstruction from an existing real survey, while the static fixture establishes the rendering and evaluation path.

Retained real evidence identities:

| Artifact | SHA-256 |
|---|---|
| `model.json` | `7b093ca89502cd7a369785e68664cc418b34927572df1e0d360d2509cfe043d1` |
| Original `manifest.json` | `974a1366b2f2a9e4033a53073750bf2f6c728cdf1372bdd92200ba834fbdc09a` |
| Original `lidar-check.json` | `d9067e4795758fb7ca80030cd4d1d5febb8bd17d0054805f86d07e43f3c33d0b` |

The original measurement bytes retain their historical descriptions. The corrected `lidar_report` supplies the selection, offset and accuracy qualifications above without changing the quantitative variants.

## Historical synthetic benchmark

Accepted result `civil-site-survey-20261201-r02` retains source-record identity `civil-site-survey-20261201-r01`. Its 50 camera stations yielded 50 registered images, 26,722 sparse points and 1,660,535 dense stereo observations. The final surface contains 43,682 vertices and 86,832 faces, with at least two distinct stereo-pair observations supporting every retained vertex after robust filtering.

The approximately 60 × 60 m planned footprint has a surface vertex in all 3,600 approximately one-metre cells. This measures cell occupancy. On the withheld synthetic scene, footprint vertical surface error is 0.025602 m median, 0.081522 m at the 95th percentile and 0.153894 m RMSE. Fifty-four of 17,916 footprint vertices exceed 0.5 m, all within 0.5 m of building edges. The maximum 5.18 m vertical difference occurs 0.0247 m beyond a workshop roof edge, where the reference ray hits the ground; it is a discontinuity-sensitive vertical metric rather than a general Euclidean position error. The ten held-out ideal camera stations have 0.005113 m alignment RMSE.

Revision r02 removed 27 boundary cells supported by only one stereo pair after filtering, while reusing the retained photographs, feature matches, camera solution and dense observations. Its eight acceptance checks passed for that recorded synthetic site and sensor. These results and digests belong to r02; the public static-fixture recipe produces a separate result with its own evaluation.

| Retained synthetic artifact | SHA-256 |
|---|---|
| Final `model.json` | `5cff2e94317d51960d96303ebfd0d24c4f7618eac159ee4de6736b89328cfb62` |
| Source record | `ae78688abe0e656563d54c42406165e25be77dfdb24da08b73524a424527e859` |

## Outputs

`manifest.json` records counts, coordinate origin, methods, metrics, limits and artifact names. `model.json` contains the offline viewer's surface, colours and camera stations; `model.obj` contains the coloured mesh; `model.ply` contains the surface points. `dense_observations.npz` retains pre-meshing stereo observations and pair IDs, while `capture.json` binds image identities to stations and `reconstruction.json` records camera alignment and pair-level results. Synthetic results additionally retain the trajectory, source record, withheld scene and independent `evaluation.json`. Real-result comparisons add `reference-points.json` and `lidar-check.json` when those checks run.

See [the offline viewer instructions](../survey_view/README.md) to package a result and its corrected reporting manifest. Algorithm and API references are [COLMAP](https://colmap.github.io/tutorial.html), [pycolmap](https://colmap.github.io/pycolmap/index.html), [OpenCV calibration and stereo](https://docs.opencv.org/4.x/d9/d0c/group__calib3d.html) and [trimesh's Embree ray interface](https://trimesh.org/trimesh.ray.ray_pyembree.html).
