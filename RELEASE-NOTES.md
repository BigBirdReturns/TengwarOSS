# TengwarOSS Civilian 0.2.0

This edition combines photographic surveys, live civilian inspection simulations, shared findings, recorded camera evidence and bounded sensor interfaces in one persistent application. The public source continues from the 0.1.0 civilian snapshot. The earlier tag, release assets and native ATAK qualification retain their original identities.

## Delivered behavior

The same Three.js workspace displays three completed photographic layers and live site or marina inspections. Independent authenticated browser clients share session state, observations, activities, annotations, findings and recordings while keeping their own viewpoint. The WebXR path renders that same geometry and evidence under headset emulation.

A civilian request creates a reviewable proposal. Approval starts an activity, moves its virtual inspector to the feature, acquires a new simulated frame and records the resulting finding. Conflicting or ambiguous descriptions ask for a feature choice. Operators can stop an activity. Restarting the service resumes retained work, and repeated requests or approvals preserve the original result.

Camera controls provide current samples, retained-frame review, encoded WebM capture, exact source-frame receipts and authenticated peer playback. Site thermal readings and marina hull, pier and cable observations produce explicitly simulated findings with positions, image digests and measurement context. Source camera cadence remains distinct from video encoding cadence.

The input layer accepts bounded ROS 2, PX4, ArduPilot, ArduSub, AIS, radar, ADS-B, TAK and Skydio demonstration envelopes. Native ROS 2 DDS and unarmed firmware simulator runs exercise the respective receive paths. Every ingestion requires a simulation declaration. The included fixture producers expose inspection observations and telemetry negotiation; the published application contains no flight-control bridge.

## Reconstruction

The new joint result comes from two separate 25-photo simulated camera traversals. All 50 images registered in one solve, with 22,257 cross-source sparse landmarks, 508 cross-source image pairs and 49 dense pairs involving both cameras. Its single surface has 23,993 vertices and 47,288 faces, with 97.52% evaluated footprint coverage.

The retained synthetic comparison measures median vertical error of 0.01381 m, 95th-percentile error of 0.04819 m and maximum error of 5.338 m. The maximum occurs at a structure edge; one of 17,599 evaluated footprint vertices exceeds one metre. These results qualify this controlled fixture. The earlier real-photo reconstruction retains its original alignment, height-datum and surface-representation limits.

## Qualification and installation

Extract the application archive and run `python launch_workspace.py`, or double-click `Open-Workspace.cmd` on Windows. The default port is 8932. The launcher stores a persistent session and a private connection file in the user's application-data directory. A private-LAN bind permits other computers to join with that connection file; HTTPS or a localhost tunnel supplies the secure context required by WebXR.

Run `python release/verify_bundle.py .` before editing the package, then `python release/acceptance.py --workspace .` for the actual-service acceptance sequence. The latter checks source integrity, authentication, interface examples, proposal/approval behavior, interruption recovery, exact fresh image evidence, shared annotations and stale-edit rejection. Browser and native simulator recipes accompany the source. QUALIFICATION.json records exact build identities and scoped evidence; the release evidence archive preserves the underlying reports.

## Explicit boundaries

The named cloud provider for this edition is Skydio. Its documented status envelope passes the local fixture path. Two bounded connections to its public demonstration stream opened but delivered no messages. Credentialed Skydio Cloud interoperability remains unqualified.

AIS qualification covers the documented selected NMEA position reports. The radar adapter uses the published synthetic range/bearing schema. The current ADS-B and TAK input checks use synthetic records; the separately linked native ATAK record establishes the historical static import and prerecorded-file result.

The live camera scenes use procedural imagery and sensor values. ROS 2 transports actual generated grayscale image bytes. Findings do not establish arbitrary visual understanding or image-only localization on real footage. Geographic inputs preserve their original height datum and render on the declared reference plane when a shared vertical datum is unavailable.

Simulation and headset emulation are the accepted execution standard for this release. Physical aircraft, cameras, headsets and handsets have no new field qualification. Lattice service exchange, software-origin self-certification and comparative superiority over another product remain separate unsupported claims.
