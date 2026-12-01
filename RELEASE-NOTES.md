# Release 0.1.0: civilian survey workspace

This edition reconstructs and reviews completed static civilian surveys. The application includes two georeferenced survey layers, their source photograph previews, recorded camera stations, surface annotations, project exchange, local shared state and WebXR rendering from the desktop scene. The source archive contains the reconstruction and viewer tools under the MIT License, with separate third-party notices.

## What changed

The workspace now imports completed layers, preserves their model and manifest identities, anchors annotations to a selected surface, and exports a complete portable project. Offline tabs use one transactional version check; shared clients use explicit expected versions and retain a conflicting draft until the user refreshes and retries. Persistent shared state survives a server restart.

The launcher tests port availability by binding, confirms its own child server's successful startup, and propagates failure status. Windows servers hold exclusive ownership of their listening port. These changes address the receiving desktop's closed-port connection timeout and its observed address-reuse race.

The measurement report now separates an untrimmed smooth-cell lidar comparison from residual-filtered and plane-adjusted variants. The real-photo headline is 0.190 m median and 0.953 m 95th-percentile absolute residual after a fitted constant offset, over 78,765 cells, 50.6876% of the surface by cell count. Absolute vertical accuracy remains unmeasured. The correction changes reporting and metadata; original model geometry remains unchanged.

A new public fixture generates 50 inert simulated camera stations and reconstructs their rendered images. Its recorded run registered all 50 images, produced 45,514 vertices and 90,540 triangles, and passed eight acceptance checks in 256.58 seconds with four CPU threads. That run measures the public fixture, separately from the historical synthetic layer embedded in the demonstration.

## Qualification boundary

Read QUALIFICATION.json for the current application hash, source hashes, named checks, runtime backends and numerical evidence. Desktop and emulated WebXR use the same mesh. Emulated headset checks establish application/API behavior; physical optics, tracking, performance and ergonomics remain unqualified.

The local sharing server binds to 127.0.0.1 and shares state among browser clients on that computer. It provides no multi-host deployment, remote authentication or internet service.

The static survey exporter has five passing tests. Official ATAK-CIV installed and reached its first-launch agreement in an isolated Android emulator. Native import, marker rendering, coordinates, mesh display and WinTAK remain unqualified pending the vendor-agreement decision. The native qualification file retains the premature agreement click and subsequent reset as separate observed events.

This edition does not establish whole-product parity with TengwarOS. The historical private project and its live control integrations are outside this source snapshot.
