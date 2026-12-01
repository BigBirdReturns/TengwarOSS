# Civilian survey workspace

The workspace opens completed photographic reconstructions in one Three.js scene. Desktop and WebXR use the same source mesh, recorded camera path, photo selection and annotation objects. It accepts static survey results and exported projects. It contains no live feed, flight-control or tactical task interface.

## Open and work

A built **index.html** is self-contained. Open it directly for offline use. The first survey appears after source verification, with its reconstructed surface and recorded cameras visible. Drag to orbit, Shift-drag or right-drag to pan, and scroll to zoom. Map view looks down the geographic frame. Select a camera or photo to inspect its source preview and original capture time.

Select a layer name to focus that survey. Checkboxes control additional visible layers. Every layer retains its latitude/longitude origin and local east/north/up coordinates. The scene converts origins through WGS84 Earth-centred coordinates and rebases around the focused survey; distant sites become visible when focused. Local height datums remain explicit. Overlaying layers does not establish absolute vertical alignment when either lacks measured ellipsoidal height.

Choose **Annotate surface**, click the reconstructed mesh, and write an observation. Its position binds to the exact model/manifest identity. Select a marker or annotation entry to inspect, edit or delete it. Offline projects persist in IndexedDB. Concurrent tabs compare versions inside a single read/write transaction; a stale write retains its draft and requires explicit retry against the current version.

**Export project** saves complete JSON including every model, portable manifest, hashed photo preview and annotation. **Import layer / project** verifies source digests, adds completed layers, and merges compatible annotations. Conflicting annotation identities are rejected. Raw model downloads preserve the source JSON bytes.

## Shared state on one computer

Python 3.10 or later and its standard library are sufficient:

~~~sh
python survey_view/serve_workspace.py --html /absolute/index.html --state /absolute/user-state.json --port 8931
~~~

Open http://127.0.0.1:8931/ in two browser windows or profiles. The server extracts the initial project from the HTML. Optional **--project /absolute/exported.project.json** selects a separate starting project. An existing state file takes precedence and is validated at startup.

The server binds only to 127.0.0.1 and stores the complete project by atomic replacement. Browser clients exchange small annotation/version records and fetch a full layer only when missing locally. Views and photo selections remain local. Completed layers and annotations are shared, with polling every 1.5 seconds.

Writes require a same-origin JSON request and the exact current **If-Match** version. Stale writes return HTTP 409. A delayed read cannot roll a client back. Drafts survive conflicts; **Use current version** explicitly selects the new baseline. If the server disconnects, the source scene remains viewable and shared writes pause.

- GET /api/health: service identifier, project ID and version.
- GET /api/state: source catalog, annotations and version.
- GET /api/layers/source-id: one verified static layer.
- PUT /api/annotations: annotation JSON with If-Match.
- POST /api/import: completed layer/project bundle with If-Match.

This local server provides neither accounts nor remote-network authentication. Loopback binding and origin/Host checks define its local scope.

## Build from a completed result

~~~sh
python survey_view/build.py --result /absolute/result --output /absolute/workspace/index.html
~~~

Add completed results with repeatable **--layer /absolute/second-result**. **--layer-output /absolute/result.survey-layer.json** exports the first result as an importable layer. Every build emits an **index.project.json** companion and **index.build.json** receipt. Standalone HTML embeds the project, so distribution does not require the companion file.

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

The delivered application includes no emulator. Qualification can inject Meta's pinned IWER 2.9.0 runtime into an isolated browser context, explicitly installing it over desktop Chrome's XR API. It requests an emulated session, renders both eye views, changes headset pose and uses a controller select event to exit. This verifies application/API integration. Physical Quest optics, tracking, performance and ergonomics require separate headset qualification.

Primary references: [Three.js r160 WebXRManager](https://github.com/mrdoob/three.js/blob/r160/src/renderers/webxr/WebXRManager.js), [IWER runtime guide](https://meta-quest.github.io/immersive-web-emulation-runtime/getting-started.html), [IWER device API](https://meta-quest.github.io/immersive-web-emulation-runtime/api/xr-device.html), [IWER controller API](https://meta-quest.github.io/immersive-web-emulation-runtime/api/xr-controller.html).

## Qualification

The desktop regression script remains available:

~~~sh
python survey_view/qa.py --html /absolute/index.html --out /absolute/desktop-qa
~~~

Complete acceptance uses real browser input, a local server and independent browser contexts:

~~~sh
python survey_view/qa_workspace.py --html /absolute/index.html --out /absolute/workspace-qa --iwer /absolute/node_modules/iwer/build/iwer.min.js
~~~

Use Playwright 1.57.0 and installed Chrome, optionally selected with **--chrome**. Install the QA-only emulator with **npm install --ignore-scripts iwer@2.9.0**. The script records artifact/emulator hashes, browser/backend information, screenshots, import/export and persistence, concurrent conflict handling, integrity rejection, and XR session/pose/exit results.

The harness preserves the browser sandbox and uses ANGLE SwiftShader to preserve GPU capacity. On Linux it bounds its own CPU affinity to four available cores, reducing renderer thread pressure without changing host limits. Run browser qualification sequentially.

Three.js 0.160.1 is pinned in vendor under MIT. The vendor SOURCE.json records upstream provenance and digest. Standalone HTML embeds its full licence text.
