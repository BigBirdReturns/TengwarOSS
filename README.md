# TengwarOSS Civilian 0.2

TengwarOSS Civilian combines completed photographic surveys, shared live inspection simulations, camera recordings, operator findings and interface evidence in one local application. Independent computers connect to the same persistent session. Desktop and WebXR render the same scene.

The application includes three image-derived surfaces: the 172-photo Sheffield Cross survey, the earlier 50-photo simulated site, and a new joint reconstruction from two distinct 25-photo camera traversals. Live inspection uses explicitly simulated site and marina scenes. Native ROS 2 and firmware simulator receipts identify their tested transport boundary. The named vendor-cloud adapter exercises Skydio's documented status envelope with a local fixture; credentialed cloud exchange remains unqualified.

## Start an inspection

Install Python 3.10 or later, extract the application archive, and run:

~~~sh
python launch_workspace.py
~~~

On Windows, double-click **Open-Workspace.cmd**. The launcher opens the workspace, keeps its service in the terminal, and saves the session under your user application-data directory. Close the terminal with Ctrl+C to stop the service. Starting the same package again resumes its project, activities, findings and recordings.

In **Live inspection**, select the site or marina, choose a camera, and describe an activity. For example:

- “Inspect the roof for heat loss”
- “Inspect the pier”
- “Inspect the cable”
- “Mark the hot area”
- “Show recent findings”

Review the proposal, source and measurement before approving it. An inspection approval starts a recorded activity and acquires a new simulated frame before producing a finding. Marking a selected historical observation preserves that frame. Ambiguous requests ask for a specific feature. Findings bind the frame identity, capture time, byte digest, sensor reading and position.

The camera controls select a source, return to the latest sample, replay retained frames and record an encoded WebM clip. Captured video and its source-frame receipt remain inspectable. Source camera cadence and encoded video cadence are different quantities; the built-in simulated sensors produce discrete samples.

**Completed survey** opens the photographic layers, original image previews, model inspection, surface annotations, project exchange and model export. The two-camera layer identifies the camera and sample for each photograph. Opening **workspace/index.html** directly provides offline survey review; the live shared service starts through the launcher.

## Connect another computer

Run the launcher with this computer's private LAN address:

~~~sh
python launch_workspace.py --host 192.168.1.20
~~~

The startup output gives the workspace address and the location of **Open-this-session.html**. That local connection file contains the access token in the URL fragment. Share it only with the people who should enter this session. API requests use the token; it does not travel in a URL query or server access log. Operator labels describe the connected client and do not establish a verified personal identity.

The server validates the exact Host, origin, content type and request identity. Conflicting survey edits require explicit refresh and retry. Retrying the same live request returns its retained result. Its API documents bounded recording and request sizes. A disconnected browser retains its current view; reconnecting retrieves the service's current state.

HTTP over a trusted private LAN works for desktop clients. WebXR requires a secure browser context. For an existing SSH-enabled server, forward the loopback service and use the token-bearing localhost link:

~~~sh
ssh -L 8932:127.0.0.1:8932 user@server
~~~

A deployment with a trusted HTTPS certificate can instead use:

~~~sh
python launch_workspace.py --host 192.168.1.20 --public-host inspection.example:8932 --tls-cert certificate.pem --tls-key private-key.pem --ca trusted-ca.pem
~~~

The launcher keeps the workspace token outside the application archive. Preserve the project state, its companion **.live.json** file and adjacent **.live.clips/** directory together when moving a session; the clip directory holds the immutable WebM bytes. Keep the **.access-token** file private. The service creates a private connection file beside the chosen state. Use **--state** to select an existing session explicitly.

## Interfaces and evidence

[INTERFACES.md](INTERFACES.md) defines each supported input, its units and the exact qualification boundary. All bundled feeds and active inspections are synthetic. The published application contains no legacy aircraft command bridge, private repository history or account credentials.

| Family | Included boundary |
|---|---|
| PX4, ArduPilot, ArduSub | Synthetic MAVLink telemetry normalization; repeatable qualification using native unarmed firmware simulators |
| ROS 2 | Pose, odometry and grayscale image envelopes; native DDS exchange between separate producer and receiver processes |
| AIS | Selected NMEA AIVDM position reports, checksum and unavailable-field validation |
| Radar | Documented synthetic range/bearing interface with an explicit local frame |
| ADS-B | Synthetic geographic position observations using the documented JSON envelope |
| TAK / CoT | Static synthetic observation import; prior native static survey qualification remains separately identified |
| Skydio | Documented status-envelope fixture; two public-demo connections received no samples, and authenticated Cloud exchange remains unqualified |

The runtime places compatible observations in the shared coordinate frame and keeps the original source coordinates and height datum. Fictional marine geometry has its own declared frame. Simulated sensor positions are fixture metadata; the live findings do not establish image-only localization on real footage.

## Reproduce the joint reconstruction

Reconstruction uses a separate Python 3.12 environment:

~~~sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r survey3d/requirements.txt
python survey3d/multi_camera.py --out ./work/multi-camera --threads 4
python survey_view/build.py --result ./work/multi-camera/result --output ./work/multi-camera/index.html
~~~

The producer renders distinct overlapping camera paths. COLMAP jointly solves image geometry; OpenCV performs cross-camera dense stereo. Camera stations georeference the result. Renderer truth remains outside the reconstruction input and enters only the evaluator.

The recorded fixture registered both sets of 25 images. It produced 22,257 cross-source sparse landmarks, 508 cross-source image pairs, and 49 dense stereo pairs containing both cameras. The single mesh contains 23,993 vertices and 47,288 faces. Within the evaluated footprint, its median vertical error is 0.01381 m and its 95th percentile is 0.04819 m. Maximum error is 5.338 m at a discontinuous structure edge. These measurements describe ideal synthetic optics and this fixture, including the retained error tail.

The shipped surfaces use a 2.5D height-field representation. Source manifests retain the scope of each real and simulated result, including fitted datum offsets and unmeasured absolute-height accuracy.

## Verify the release

Before launching or editing an extracted archive:

~~~sh
python release/verify_bundle.py .
python release/acceptance.py --workspace .
~~~

The bundle verifier checks every payload member, byte length, digest and public source identity. The acceptance script exercises the actual service and persistent inspection path in a temporary session. Browser qualification scripts under **survey_view/** exercise visual interaction and the emulated immersive session. Native interface recipes are under **simulation/**. The release's **QUALIFICATION.json** identifies the exact tested build and evidence boundaries.

The 0.1.0 tag and assets remain available with their original hashes. The prior native static ATAK import receipt is linked in [NATIVE-QUALIFICATION.md](NATIVE-QUALIFICATION.md). The new release does not convert that static point import into a native ATAK mesh or live streaming-video claim.

## Licence and attribution

Original source uses the [MIT License](LICENSE). [NOTICE.md](NOTICE.md) preserves third-party source and dataset provenance. The included source snapshot descends from the earlier public civilian snapshot, with no private repository ancestors. Native simulator and ROS 2 images are built or fetched separately under their upstream licences.

Authenticated vendor-cloud exchange, Lattice interoperability, software-origin self-certification and comparative performance against TengwarOS require their own external evidence. No such assertion follows from a local simulation fixture.
