# TengwarOSS Civilian

TengwarOSS Civilian reconstructs static sites from overlapping photographs and presents completed surveys in one shared 3D workspace. It includes a reproducible synthetic camera fixture, a real-photo reconstruction pipeline, source-bound model layers, photographs and camera paths, persistent annotations, project exchange, and desktop/WebXR rendering from the same scene.

This is the civilian survey edition, version 0.1.0. The qualification record describes the exact software, data and test boundary. Whole-product parity with TengwarOS and physical-headset or native-TAK interoperability remain separate claims requiring their own evidence.

## Open the application

The application archive contains a complete offline demonstration at `workspace/index.html`. Open that file directly for local inspection and project export/import. No installation or internet connection is needed for the embedded scene.

For a shared local workspace, install Python 3.10 or later and run:

```sh
python launch_workspace.py
```

On Windows, double-click `Open-Workspace.cmd`. The launcher starts a server bound to 127.0.0.1, opens the workspace in your browser, and stores the project in your user application-data directory. Keep its terminal open while using the shared mode; Ctrl+C stops that server. Multiple tabs connected to that one server share the same versioned annotations. A conflicting edit is rejected and must be refreshed before retrying.

If the selected port already has a listener, the launcher stops with a clear message. Open a known existing workspace directly, or choose another `--port` when starting a different workspace or state file. Startup waits for its own server's successful bind; an unexpected server failure returns a nonzero exit status.

WebXR uses the same model geometry as the desktop view and requires a WebXR-capable secure browser context. Localhost satisfies the browser origin requirement. The qualification record distinguishes emulated XR from physical headset testing.

The source-only archive and repository contain the renderer and tools. Build an application from a completed result as described in [survey_view/README.md](survey_view/README.md).

## Reconstruct a survey

The browser and local sharing server use only embedded JavaScript and Python's standard library. Reconstruction uses a separate Python 3.12 environment:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r survey3d/requirements.txt
python release/synthetic_fixture.py --out ./work/camera-fixture
python survey3d/run.py --trajectory ./work/camera-fixture/trajectory.json --out ./work/synthetic-result --threads 4
python survey_view/build.py --result ./work/synthetic-result --output ./work/synthetic-result/index.html
```

On Windows, activate the environment with `.venv\Scripts\activate`; the reconstruction dependencies still require compatible native wheels. The 50 camera stations in the fixture are inert simulation data. The renderer makes photographs of procedural terrain and buildings, COLMAP estimates image geometry, OpenCV builds dense stereo observations, and the evaluator compares the final surface with withheld renderer geometry. The fixture exercises reconstruction without a vehicle connection.

For real drone photographs, lens estimation, GPS georeferencing and measurement recipes, see [survey3d/README.md](survey3d/README.md). Input photos remain under your control; no cloud processing account is required by this pipeline.

## Included evidence

The demonstration contains two completed historical results with distinct source identities:

| Result | Input | Surface |
|---|---|---|
| Sheffield Cross | 172 public photographs from a DJI FC300S camera; all 172 registered | 155,393 vertices, 308,989 triangles |
| Civil site survey r02 | 50 simulated camera photographs; all 50 registered | 43,682 vertices, 86,832 triangles |

Both results are 2.5D heightfield surfaces. Roofs and exposed terrain can reconstruct; hidden interiors, undersides and overhangs are outside this representation. A photographic input does not establish a complete solid model.

The Sheffield Cross primary lidar comparison uses all 78,765 selected smooth cells, 50.6876% of the surface by cell count. After fitting a constant model-minus-lidar offset, it measures 0.190 m median absolute residual, 0.953 m at the 95th percentile and 0.624 m RMS. The report separately retains the residual-filtered and plane-adjusted variants. That fitted offset absorbs datum difference and constant bias; independently surveyed absolute vertical accuracy remains unmeasured. Smoothness can select flat roofs and vegetation as well as ground.

The historical synthetic result measures 0.025602 m median and 0.081522 m 95th-percentile vertical error within its test footprint. Those figures describe its ideal simulated camera and site conditions. The new public fixture has its own separate result and acceptance record.

The portable qualification file records current checks and remaining gates. Static TAK import preparation is under [tak_survey/native_client/README.md](tak_survey/native_client/README.md); the official client's licence acceptance gate currently bounds that qualification.

## Verify an application archive

Before launching or changing an extracted release, run:

```sh
python release/verify_bundle.py .
```

The verifier checks the exact expected file set, size and SHA-256 of every member. The manifest also identifies the clean public Git tree. Hashes establish byte identity; they do not establish physical truth or measurement accuracy.

## Source layout

| Directory | Purpose |
|---|---|
| `survey3d/` | Static image reconstruction, surface evaluation and measurement reporting |
| `survey_view/` | Offline 3D renderer, model/project exchange and local sharing server |
| `tak_survey/native_client/` | Completed static survey import preparation and qualification boundary |
| `release/` | Inert camera fixture and archive verification |
| `workspace/` | Embedded demonstration in the application archive |

## Licence and attribution

Original project source uses the [MIT License](LICENSE). The shipped edition contains civilian survey components; the licence permits reuse under its stated terms. [NOTICE.md](NOTICE.md) preserves third-party provenance and separates software and dataset licences. The source snapshot has a clean history and contains no private working-repository history, credentials or live control adapters.
