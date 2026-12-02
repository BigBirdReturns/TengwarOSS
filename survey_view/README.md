# Civilian inspection workspace

The workspace opens completed photographic reconstructions in one Three.js scene. Desktop and WebXR use the same source mesh, recorded camera path, photo selection and annotation objects. It accepts completed survey results and exported projects. Its optional persistent service adds shared civilian inspection simulations, camera samples and recordings, bounded observation inputs, proposals and recorded findings.

## Open and work

A built **index.html** is self-contained. Open it directly for offline use. The first survey appears after source verification, with its reconstructed surface and recorded cameras visible. Drag to orbit, Shift-drag or right-drag to pan, and scroll to zoom. Map view looks down the geographic frame. Select a camera or photo to inspect its source preview and original capture time.

Select a layer name to focus that survey. Checkboxes control additional visible layers. Every layer retains its latitude/longitude origin and local east/north/up coordinates. The scene converts origins through WGS84 Earth-centred coordinates and rebases around the focused survey; distant sites become visible when focused. Local height datums remain explicit. Overlaying layers does not establish absolute vertical alignment when either lacks measured ellipsoidal height.

Choose **Annotate surface**, click the reconstructed mesh, and write an observation. Its position binds to the exact model/manifest identity. Select a marker or annotation entry to inspect, edit or delete it. Offline projects persist in IndexedDB. Concurrent tabs compare versions inside a single read/write transaction; a stale write retains its draft and requires explicit retry against the current version.

**Export project** saves complete JSON including every model, portable manifest, hashed photo preview and annotation. **Import layer / project** verifies source digests, adds completed layers, and merges compatible annotations. Conflicting annotation identities are rejected. Raw model downloads preserve the source JSON bytes.

## Shared inspection session

The packaged launcher uses Python 3.10 or later and its standard library:

~~~sh
python launch_workspace.py
~~~

The default service listens at http://127.0.0.1:8932/. The launcher creates a persistent project and companion live-state file, a private access-token file and a local connection page. Reopening the package resumes that session. Use **--state** to select another saved session or **--host** with a private LAN address to allow independent computers to join. Share the generated connection page with authorized participants. The top-level README describes certificate and localhost-tunnel options for WebXR.

For development, the service can also run directly:

~~~sh
python survey_view/serve_workspace.py --html /absolute/index.html --state /absolute/user-state.json --port 8932
~~~

Direct loopback-only operation may omit a token. Any non-loopback binding requires an access token in **TENGWAROSS_WORKSPACE_TOKEN**; binding all interfaces also requires explicit **--public-host hostname:port** entries. The server validates Host and Origin and uses bearer authentication when a token is configured. Operator labels remain client-reported labels, rather than verified personal identities.

Browser clients exchange small annotation/version records and fetch a full layer only when missing locally. Viewpoint and photo selection remain local. Shared survey writes require the exact current **If-Match** version; stale writes return HTTP 409 and preserve the client's draft for explicit retry. If the service disconnects, retained geometry stays viewable and writes pause.

**Live inspection** switches the same scene to the source-bound site or the fictional marina. Camera controls show current samples and retained history, record WebM video and share source-bound clips. Proposals identify the feature and evidence. An approved inspection advances through approach and capture before it commits a new finding. Cancellation stops unfinished work. Persistent request receipts prevent duplicate results after retries and service restart.

The main API surface is:

- GET /api/health: service identifier, project ID and version.
- GET /api/state: source catalog, annotations and version.
- GET /api/layers/source-id: one verified static layer.
- PUT /api/annotations: annotation JSON with If-Match.
- POST /api/import: completed layer/project bundle with If-Match.
- GET /api/live: shared simulation, activities, findings, frames and observations.
- POST /api/live/request: a civilian request or a clarification choice.
- POST /api/live/commit and /api/live/cancel: approve or stop the identified proposal.
- POST /api/live/demo: load the documented interface examples once per session.
- POST /api/live/ingest: a bounded observation envelope requiring simulation: true.
- GET /api/live/frames/frame-id: exact recorded image bytes.
- POST /api/live/recordings: shared WebM bytes and verified source-frame references.
- GET /api/live/recordings/recording-id: immutable recorded clip bytes.
- GET /api/live/events: retained simulation event records.

See **INTERFACES.md** in the public package for payloads, units, size limits and the tested native producer boundaries. Geographic observations preserve their source height datum; their map placement explicitly uses a reference plane when absolute vertical alignment is unavailable.

## Build from a completed result

~~~sh
python survey_view/build.py --result /absolute/result --output /absolute/workspace/index.html
~~~

Use **--project /absolute/saved.project.json** instead of **--result** to rebuild an existing verified project with the current viewer. Add completed results with repeatable **--layer /absolute/second-result**. **--layer-output /absolute/result.survey-layer.json** exports the first result as an importable layer. Every build emits an **index.project.json** companion and **index.build.json** receipt. Standalone HTML embeds the project, so distribution does not require the companion file.

**--manifest /absolute/corrected-manifest.json** accepts a reporting-only override. Geometry and declared counts must still match. The builder creates a portable reporting manifest that removes known host-only path fields. It records both the supplied reporting-manifest SHA-256 and the original dataset-manifest SHA-256, then computes a distinct hash for the portable manifest. It never labels that manifest as byte-identical to its predecessor.

The portable manifest binds the model hash, preview digest map and displayed measurement summary. Layer identity combines model and portable-manifest hashes. Imports reject display/preview mutations under that identity. Optional locator imagery is also bound and labelled as geographic context.

An optional locator build requires pyproj:

~~~sh
python survey_view/build.py --result /absolute/result --output /absolute/index.html --basemap /absolute/locator.jpg --map-bounds LEFT,BOTTOM,RIGHT,TOP --map-crs EPSG:26914
~~~

## Measurement and source scope

The survey3d-model-v1 schema stores geographic origin, local east/north/up vertices, RGB colours, triangle indices and recorded cameras. Camera time retains elapsed capture time without rebasing to the first photo. The viewer distinguishes real and simulated photographs and preserves result IDs and model/manifest hashes.

The real-photo demonstration's LiDAR headline is the median residual on the untrimmed smooth subset after fitting a constant vertical offset. Nearby UI states subset coverage and the absence of independent absolute-height accuracy. Residual-filtered and plane-adjusted comparisons remain separately labelled in the manifest. A 2.5D height field omits hidden surfaces, undersides and interiors; camera alignment residuals are not surface-accuracy measurements.

## WebXR

**Enter XR** becomes available when the browser reports support for an immersive-vr session in a secure context. The application requests local-floor reference space and passes the session to Three.js WebXRManager. The site appears at table scale, using the same scene and mesh as desktop. Controller selection inspects cameras/annotations, switches layers or selects the scene's **Exit XR** control. Browser system exit also ends the session. Desktop controls and scale are restored afterward.

The delivered application includes the standard browser XR path; the qualification environment supplies its emulator separately. Qualification can inject Meta's pinned IWER 2.9.0 runtime into an isolated browser context, explicitly installing it over desktop Chrome's XR API. It requests an emulated session, renders both eye views, changes headset pose and uses a controller select event to exit. This verifies application/API integration. Physical Quest optics, tracking, performance and ergonomics require separate headset qualification.

Primary references: [Three.js r160 WebXRManager](https://github.com/mrdoob/three.js/blob/r160/src/renderers/webxr/WebXRManager.js), [IWER runtime guide](https://meta-quest.github.io/immersive-web-emulation-runtime/getting-started.html), [IWER device API](https://meta-quest.github.io/immersive-web-emulation-runtime/api/xr-device.html), [IWER controller API](https://meta-quest.github.io/immersive-web-emulation-runtime/api/xr-controller.html).

## Qualification

The desktop regression script remains available:

~~~sh
python survey_view/qa.py --html /absolute/index.html --out /absolute/desktop-qa
~~~

Completed-survey acceptance uses real browser input, a local service and independent browser contexts:

~~~sh
python survey_view/qa_workspace.py --html /absolute/index.html --out /absolute/workspace-qa --iwer /absolute/node_modules/iwer/build/iwer.min.js
~~~

Use Playwright 1.57.0 and installed Chrome, optionally selected with **--chrome**. Install the QA-only emulator with **npm install --ignore-scripts iwer@2.9.0**. The script records artifact/emulator hashes, browser/backend information, screenshots, import/export and persistence, concurrent conflict handling, integrity rejection, and XR session/pose/exit results.

The harness preserves the browser sandbox and uses ANGLE SwiftShader to preserve GPU capacity. On Linux it bounds its own CPU affinity to four available cores, reducing renderer thread pressure without changing host limits. Run browser qualification sequentially.

Live workflow qualification is implemented in **qa_live.py**. It exercises authentication, fresh inspection captures, peer findings and video, source integrity, mobile layout, reconnect and emulated stereo. **qa_remote.mjs** uses an owned Chrome profile on a separate computer and records the shared session through a service interruption. The release evidence identifies the exact machines' roles and artifact hashes; a pair of contexts on one computer alone does not establish independent-computer coverage.

Three.js 0.160.1 is pinned in vendor under MIT. The vendor SOURCE.json records upstream provenance and digest. Standalone HTML embeds its full licence text.

## Repeat the two-computer check

Start the shared service on a private LAN with the built workspace, a fresh persistent state file, an explicit browser host and a bearer token. On a second computer with Node.js 22 and sandboxed Chrome, run `node survey_view/qa_remote.mjs --url http://lan-host:8932/ --token-file /path/to/session-token.txt --out /path/to/peer-evidence --seconds 90`. The token file contains the service's bearer token. The peer creates a surface annotation named **Two-computer acceptance** and prints its ready event. In the browser on the service computer, confirm that the annotation appears, then review and approve an inspection such as **Check the roof for heat loss**. Stop the service when the activity shows **Capturing a new sensor frame**. Wait about five seconds, then rerun the same service command with the same HTML, host, port, bearer token and state. Require a passing peer report with an offline observation followed by reconnection, the same session and annotation IDs, and exactly one completed finding. Open that finding on both computers and compare its retained frame ID and SHA-256 using the shared activity and frame records. Its capture time must follow approval. The peer saves `PEER-BROWSER.json` and screenshots in the output directory.
