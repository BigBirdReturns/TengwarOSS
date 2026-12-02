# Third-party notices and data provenance

Original TengwarOSS civilian source is available under the MIT License in LICENSE. That licence does not replace the terms of third-party software or data.

## Included browser library

Three.js 0.160.1 is included in survey_view/vendor/. Its MIT licence is preserved in THREE-LICENSE.txt; SOURCE.json retains the upstream URL and SHA-256 identity. Upstream: https://github.com/mrdoob/three.js/tree/r160

## Reconstruction dependencies

The Python dependencies are installed separately from the exact versions in survey3d/requirements.txt. Their own licences apply. COLMAP's BSD licence explicitly distinguishes its separately licensed dependencies: https://colmap.github.io/license.html. OpenCV, NumPy, SciPy, Pillow, trimesh and Embreex retain their upstream terms. This archive includes no compiled scientific packages, GPU model weights or vendor SDK binaries.

## Sheffield Cross photographs

The real-photo demonstration derives from the public Sheffield Cross dataset distributed by Piero Toffanin at https://github.com/pierotofy/drone_dataset_sheffield_cross, source commit 143f556ea3128835ab46cd694714f8f78319699b. Its original Unlicense text is preserved in data-licenses/Sheffield-Cross-Unlicense.txt. The upstream set contains 172 GPS-tagged drone photographs. Embedded previews and the reconstructed surface derive from those photographs; the release contains no new physical camera capture.

## Comparison elevation data

The retained measurement report compares reconstructed smooth cells with USGS 3DEP bare-earth elevation data identified as FL_Peninsular_2018_D18. The comparison raster and raw lidar source are not included. Its fitted vertical offset, smooth-cell selection, residual filtering and fitted plane are described separately in the report. These comparison statistics do not establish independently surveyed absolute height accuracy.

## Synthetic scene

The synthetic renderer creates static terrain, a workshop, a shed and a concrete platform procedurally. The public camera fixture contains inert camera stations and no connection to a vehicle. The historical demonstration's camera stations originated from an earlier simulated survey; all displayed geometry and images remain explicitly labelled as simulated.

## Optional native client

ATAK-CIV and Android emulator binaries are not distributed in this archive. Their official distribution and any applicable terms remain separate from the TengwarOSS source licence. The native-client qualification record states the exact test boundary; installation alone does not establish imported or rendered survey compatibility.

## Native simulation recipes

The optional Docker recipes fetch PX4, ArduPilot Copter, ArduSub and ROS 2 from their official upstream repositories or container registry. They retain the upstream licence files where firmware binaries are copied between build stages. The release distributes recipes and original inspection adapters; it distributes no PX4, ArduPilot, ROS 2, Docker, Chrome, Android or ATAK binaries. The native qualification used separately installed pymavlink 2.4.50 and ROS 2 Jazzy. Those packages and their transitive dependencies retain their own terms. Rebuilding a recipe resolves operating-system packages at build time, so the recorded image identity is more specific than its release tag.

Upstream sources: https://github.com/PX4/PX4-Autopilot, https://github.com/ArduPilot/ardupilot, https://github.com/ArduPilot/pymavlink, https://github.com/ros2/ros2 and https://hub.docker.com/_/ros.

## Live inspection fixtures

The site thermal scene, marina geometry, sonar cross-sections, generated camera frames and sample interface records are original procedural fixtures. Their positions, measurements and findings describe fictional civilian inspections. The optional Skydio reader uses the documented public demonstration endpoint and retains only listed telemetry fields. Skydio software and account access are separate; this release includes neither credentials nor a vendor SDK.
