# Civilian simulation interfaces

TengwarOSS accepts inspection observations from explicitly synthetic sources. Use **Load simulated sensor feeds** in the shared workspace to exercise all nine families at once. The service places those samples in the site and fictional marina scenes and records the parser, payload digest and operator label for each observation. The sensor inputs supply shared scene context. Inspection activities and findings use the separate simulated camera and measurement workflow.

## Submit an observation

Send an authenticated, same-origin JSON request to **POST /api/live/ingest**. Set the **Origin** header to the workspace URL's scheme and exact allowed Host authority. With the packaged launcher, send the session token in **Authorization: Bearer <token>**. Keep credentials outside payloads, stored fixtures and evidence receipts. A direct loopback service that the operator starts without a token still requires the allowed Host and matching Origin.

Use an ID of 8–80 ASCII letters, digits, underscores or hyphens. Set **simulation** to the JSON boolean **true**. The request body limit is 64 KiB, including the envelope and any encoded pixels. The optional **operator_id** and **source_label** fields describe the submitting client and its claimed source. A bearer grants session access. The labels and simulation flag retain the sender's declarations, with no independent identity, equipment or location attestation.

~~~json
{
  "request_id": "demo_radar_01",
  "simulation": true,
  "protocol": "radar",
  "operator_id": "Workshop client",
  "source_label": "Synthetic marina fixture",
  "payload": {
    "schema": "civilian-radar-sample-v1",
    "scenario": "marine",
    "id": "service-buoy",
    "range_m": 22,
    "bearing_deg": 62,
    "confidence": 0.86
  }
}
~~~

HTTP 200 returns **status** set to **recorded**, with the normalized **observation**, source payload SHA-256 and provenance. The SHA-256 covers compact, UTF-8 JSON with sorted object keys, including the JSON string encoding for a sentence or XML payload. Reuse the request identity and same effective payload and labels when retrying an uncertain submission. A request identity linked to different operation data returns HTTP 409. Invalid or unsupported fixtures return HTTP 400. Use **GET /api/live** to read the shared observations and camera list, and **GET /api/live/events** to retrieve the audit.

## Input families

Use each example below as the **payload** value in the envelope above and substitute the stated protocol. Field names and units below describe the supported subset.

### ROS 2

Protocol **ros2** accepts rosbridge-style **publish** objects with **op**, **topic** and **msg**. The allowed topic patterns are **/simulation/site/{pose,odometry,image}** and **/simulation/marine/{pose,odometry,image}**. Position uses east, north and up in metres and **header.frame_id** must be **enu** when supplied for pose or odometry. Pose reads **msg.pose.position**, while odometry reads **msg.pose.pose.position**. The optional **header.stamp** remains source metadata. [ROS 2 rosbridge protocol specification](https://github.com/RobotWebTools/rosbridge_suite/blob/ros2/ROSBRIDGE_PROTOCOL.md)

~~~json
{"op":"publish","topic":"/simulation/site/pose","msg":{"header":{"frame_id":"enu","stamp":{"sec":1720000000,"nanosec":0}},"pose":{"position":{"x":-4,"y":18,"z":9}}}}
~~~

For images, send **mono8** with integer width, height and row step. The parser accepts **1 ≤ width ≤ step ≤ 320**, **1 ≤ height ≤ 240**, and **is_bigendian** equal to **0** or **1**. Send exactly **step × height** bytes as a base64 string or a JSON byte array, within the request body limit. The service creates a digest-bound PNG from the active pixels and exposes it as a selectable ROS 2 grayscale camera. The PNG is assigned a server ingest time and carries the image header as observation metadata. It has no calibrated scene position or thermal interpretation.

~~~json
{"op":"publish","topic":"/simulation/site/image","msg":{"header":{"frame_id":"camera_optical"},"height":2,"width":2,"encoding":"mono8","is_bigendian":0,"step":2,"data":"ACBA/w=="}}
~~~

### PX4, ArduPilot and ArduSub

Use **px4**, **ardupilot** or **ardusub** with one decoded MAVLink telemetry message. PX4 and ArduPilot observations belong to the site scene. ArduSub observations belong to the marina. The backend consumes these JSON records through HTTP. The native forwarding helper uses a loopback workspace URL and a private token file. [MAVLink common message definitions](https://mavlink.io/en/messages/common.html) and [ArduSub MAVLink messages](https://ardupilot.org/sub/docs/ArduSub_MAVLink_Messages.html)

| Message | Fields the service uses |
|---|---|
| **LOCAL_POSITION_NED** | **x**, **y**, **z** in north/east/down metres, converted to east/north/up |
| **GLOBAL_POSITION_INT** | **lat** and **lon** in degrees scaled by 10,000,000, **alt** in millimetres above mean sea level, optional **relative_alt** in millimetres and **hdg** in centidegrees, with **65535** meaning unavailable |
| **ATTITUDE** | **yaw** in radians, published as degrees modulo a full turn |
| **VFR_HUD** | **alt** in metres and **heading** in degrees |

The optional **time_boot_ms** remains source time in milliseconds. Decode binary telemetry using the native qualification helpers or a compatible decoder before constructing this JSON record. The native helper records the original bytes and converts unavailable, nonfinite optional numbers to JSON null. It skips samples whose required numeric fields are unavailable. The examples below describe simulated observations.

~~~json
{"mavpackettype":"LOCAL_POSITION_NED","time_boot_ms":4000,"x":7,"y":-5,"z":2.8}
~~~

~~~json
{"mavpackettype":"GLOBAL_POSITION_INT","time_boot_ms":4000,"lat":330001000,"lon":-970999000,"alt":220000,"relative_alt":12000,"hdg":65535}
~~~

### AIS

Protocol **ais** accepts one NMEA **!AIVDM** or **!AIVDO** sentence as a JSON string or a **sentence** object. The parser accepts single-fragment 168-bit position reports of types 1, 2, 3 and 18, validates the XOR checksum and rejects unavailable or out-of-range positions. It retains the synthetic identifier, report type and decoded signed coordinates and places eligible points on the marina reference plane. The tested interface starts at the supplied sentence. [GPSD AIVDM protocol and decoder reference](https://gpsd.io/AIVDM.html)

~~~json
{"sentence":"!AIVDM,1,1,,A,B>h8kP@006@p<>4f7wh000000000,0*3F"}
~~~

### Radar

Protocol **radar** uses the release-defined **civilian-radar-sample-v1** JSON schema shown in the request example. **scenario** is **site** or **marine**. **range_m** measures distance in metres from ENU **[0, 0, 0]** and **bearing_deg** measures degrees clockwise from north. **confidence** is an optional fraction from 0 to 1 and defaults to 1. The service projects the observation to the horizontal local plane. ASTERIX, radar hardware exchange and track fusion lie outside this interface.

### ADS-B

Protocol **adsb** accepts one synthetic, positioned, readsb-shaped JSON record. Supply a six-digit hexadecimal **hex** identifier, latitude and longitude in decimal degrees, and **alt_baro** in feet or the text **ground**. The optional **flight** field accepts up to eight alphanumeric characters after trimming. Numeric altitude is converted to metres and labelled barometric. **ground** retains the source state and leaves height unknown. The release qualifies JSON fixture ingestion. [readsb JSON field reference](https://github.com/wiedehopf/readsb/blob/dev/README-json.md)

~~~json
{"hex":"000001","flight":"SIM101","lat":33.0001,"lon":-97.0999,"alt_baro":1200}
~~~

### TAK / Cursor-on-Target

Protocol **tak** accepts one static synthetic point-of-interest event of type **b-m-p-s-p-i** as an XML string or a **cot** object. It reads the event **uid** and optional **time**, plus **point** attributes **lat**, **lon** and **hae**. HAE is height above the ellipsoid in metres. The value **9999999** represents unknown height. The input is bounded to 4,096 characters and rejects markup beginning with **<!**, including DTDs. The release qualifies workspace fixture ingestion. The earlier static native ATAK import has its own evidence boundary. [Prior native static qualification](NATIVE-QUALIFICATION.md)

~~~json
{"cot":"<event uid=\"sim-service-access\" type=\"b-m-p-s-p-i\" time=\"2026-12-01T12:00:00Z\"><point lat=\"33.0001\" lon=\"-97.0999\" hae=\"9999999.0\"/></event>"}
~~~

### Skydio

Protocol **skydio-demo** accepts a synthetic record shaped like the documented Live Telemetry **status** event. Supply **type**, **serial**, **tm** as integer Unix milliseconds, and **lat** and **lon** in decimal degrees. The service retains optional **alt_msl**, **alt_above_launch** and **alt_agl** as three distinct metre-based quantities, along with **speed** in metres per second and **battery** as a fraction. The local **skydio-mock** protocol also accepts the original **skydio-provider-fixture-v1** payload with an **id** and a **position_enu_m** object containing **x**, **y** and **z**. [Skydio Live Telemetry status schema and public demo](https://apidocs.skydio.com/reference/live-telemetry)

~~~json
{"type":"status","serial":"SIM-DEMO-01","tm":1785500000000,"lat":33.0001,"lon":-97.0999,"alt_msl":220,"alt_above_launch":25,"alt_agl":23,"battery":0.83,"speed":1.4}
~~~

Qualification of this adapter covers the published schema subset and local synthetic records. Two bounded read attempts against Skydio's unauthenticated public demo timed out after about 20 seconds each with zero telemetry records. The second opened the WebSocket and observed zero frames. Credentialed cloud telemetry, RTSP video and customer equipment remain unqualified.

## Placement and evidence

All scene coordinates are metres in east, north and up order. The site uses the exact origin and layer identity of the primary survey. The fictional marina has a separate local frame with a synthetic geographic reference of latitude **33°**, longitude **−97.1°** for replay placement. This reference supplies an origin for arithmetic and carries no claim of a real marina.

For geographic observations the service derives east and north from WGS84 Earth-centred coordinates and displays in-envelope samples at reference-plane up **0**. It uses 5,000 metres of origin chord distance to bound that local overlay. More distant samples remain recorded with their original coordinates and an **outside-local-envelope** placement status. It preserves reported barometric, mean-sea-level, ellipsoidal, launch-relative and ground-relative quantities according to the input, with the reference-plane height kept separate. Rendered fixtures provide context for inspection. They carry no independent georeferencing, vertical-survey or sensor-calibration claim. [ESA ECEF and ENU transformation reference](https://gssc.esa.int/navipedia/index.php/Transformations_between_ECEF_and_ENU_coordinates)

| Evidence | Qualified boundary |
|---|---|
| Native ROS 2 Jazzy | Separate rclpy processes exchanged 12 synthetic pose messages and 12 synthetic image messages over loopback DDS. The receiver delivered all 24 to the authenticated workspace. All 12 archived PNG images decoded to the original active grayscale pixels and were exposed under the selectable **ros2-site-image** camera. |
| Native PX4 SITL | PX4 v1.18.0 ran unarmed on loopback. All 258 collected telemetry records entered the workspace, including eight valid global positions. Native packet checks verified 17 records with unavailable wire values represented in strict JSON as null. |
| Native ArduPilot SITL | ArduPilot Copter 4.7.3 ran unarmed on loopback. The collector recorded 113 messages and delivered 83 after excluding startup records without a qualified position. The workspace retained eight valid global positions. |
| Native ArduSub SITL | ArduSub 4.7.3 ran unarmed on loopback. The collector recorded 116 messages and delivered 85 after excluding startup records without a qualified position. The workspace retained eight valid global positions in the fictional marina frame. |
| Format and fixture qualification | AIS sentence parsing, custom radar JSON, readsb-shaped ADS-B JSON, static CoT XML and Skydio status-shaped JSON are qualified by their accepted synthetic observations. |

An independent read of the shared service matched the 450 forwarded payload digests in these receipts to retained observation identities and audit events. Coordinate checks covered the retained ROS 2 poses, MAVLink NED conversion and all 24 qualifying geographic position reports. The MAVLink qualification used loopback firmware telemetry, GCS heartbeats and telemetry-rate negotiation. Its receipts record zero flight-control commands. See [QUALIFICATION.json](QUALIFICATION.json) for the build and accepted test boundaries, and the packaged **simulation/** recipes for the native emitters and workspace forwarding helper.
