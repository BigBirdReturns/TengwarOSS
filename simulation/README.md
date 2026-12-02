# Native civilian simulation inputs

The application runs without Docker or scientific Python. Its **Load simulated sensor feeds** button exercises nine bounded input families. These optional recipes add native middleware and firmware evidence to the same running session.

The adapters publish explicitly synthetic observations. Native firmware remains unarmed. The MAVLink receiver emits a GCS heartbeat and stream/message-interval requests to obtain telemetry. It sends zero flight-control commands and accepts no hardware endpoint argument. The forwarding helper accepts a loopback workspace URL and reads its bearer token from a private file. The service still applies its Host, Origin, authentication and schema checks.

## Native firmware

Create a separate test environment and build the required official-source image:

~~~sh
python3 -m venv .simulation-venv
. .simulation-venv/bin/activate
python -m pip install pymavlink==2.4.50
docker build -f simulation/Dockerfile.px4 -t tengwaross-px4:v1.18.0 .
docker build -f simulation/Dockerfile.ardupilot -t tengwaross-ardupilot:Copter-4.7.3 .
docker build -f simulation/Dockerfile.ardusub -t tengwaross-ardusub:Sub-4.7.3 .
~~~

Start the workspace through its launcher. Find the access-token file beside the saved project path printed by the launcher, and run the producer for one family:

~~~sh
python simulation/mavlink_inspection.py --family px4 --out ./work/px4-live.json --workspace-url http://127.0.0.1:8932 --token-file /absolute/project.state.access-token
~~~

Repeat with **ardupilot** or **ardusub** and a separate output filename. Run these bounded tests sequentially because simulator internals may share listening ports. Omitting both forwarding options retains a local native telemetry receipt without writing into an application. Each run records the exact local image identity, native message fields, unarmed heartbeats, telemetry negotiation count and application response for every forwarded observation.

PX4 and Copter use the bundled site region. ArduSub uses the fictional marina's declared geographic origin. GLOBAL_POSITION_INT retains mean-sea-level altitude separately from its reference-plane display. LOCAL_POSITION_NED is converted to east/north/up. The inspection scene does not infer an ellipsoidal height from a different altitude datum.

## Native ROS 2

The included **ros2_inspection.py** runs a publisher and subscriber in separate native ROS 2 Jazzy processes. They exchange changing geometry_msgs/PoseStamped and sensor_msgs/Image messages through DDS. The receiver converts those messages to the documented inspection envelopes and forwards them as they arrive when workspace options are supplied.

For a Linux host running the workspace locally, mount the source, an output directory and the private token file into the official ROS container:

~~~sh
mkdir -p work
docker run --rm --network host --cpus 2 \
  -e ROS_LOCALHOST_ONLY=1 -e ROS_DOMAIN_ID=94 \
  -v "$PWD/simulation:/work:ro" -v "$PWD/work:/evidence" \
  -v "/absolute/project.state.access-token:/workspace-token:ro" \
  ros:jazzy-ros-base python3 /work/ros2_inspection.py \
  --out /evidence/ros2-live.json \
  --workspace-url http://127.0.0.1:8932 --token-file /workspace-token
~~~

The host network permits the receiver to reach the loopback HTTP service. DDS remains configured for localhost and the specified test domain. The script has no hardware devices or outbound command topics. To test only native DDS, use **--network none** and omit the token mount and both workspace forwarding options. Container networking on other operating systems requires its own supported loopback arrangement.

The received image bytes form a 32 × 24 changing monochrome sample in the qualification fixture. The application converts bounded mono8 images to PNG, records their digests and exposes a **ROS 2 grayscale sample** camera in the ordinary shared camera selector. The image's original ROS timestamp remains in observation details; the displayed capture-time basis is explicitly fixture ingestion.

## Named vendor demonstration

Node.js 22 or later can run the read-only Skydio public demonstration probe:

~~~sh
mkdir -p work
node simulation/skydio_demo.mjs ./work/skydio-demo.json
~~~

The probe bounds its duration and retains the documented status fields and connection outcome. The release's two attempts opened the endpoint but received zero frames. Local documented-schema ingestion is qualified separately. A successful empty connection does not establish live vendor telemetry or authenticated Skydio Cloud compatibility.

## Reproducibility boundary

Build recipes pin upstream release tags and record firmware source identity in their images. Operating-system packages and image tags can change, so release qualification also retains the actual tested image digests. Simulator startup, native middleware, JSON normalization, live HTTP delivery and browser display are distinct checks in the evidence ledger. Physical machines, production accounts and field performance require different evidence.
