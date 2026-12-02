"""Normalize explicitly synthetic, inspection-only sensor fixtures."""

import base64
import binascii
import math
import re
import struct
import zlib
import xml.etree.ElementTree as ET

ID = re.compile(r"[A-Za-z0-9_.:-]{1,80}")
HEX = re.compile(r"[0-9A-Fa-f]{6}")
WGS84_A_M = 6378137.0
WGS84_E2 = 6.6943799901413165e-3
MARINE_FIXTURE_ORIGIN = {"lat": 33.0, "lon": -97.1}
LOCAL_REPLAY_RANGE_M = 5000


def number(value, minimum, maximum):
    if type(value) not in (int, float) or not minimum <= value <= maximum:
        raise ValueError("Numeric fixture field outside supported range")
    return value


def xyz(source):
    return [number(source[axis], -100_000, 100_000) for axis in "xyz"]


def named(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError("Fixture identifier must use 1–80 letters, digits or ._:-")
    return value


def wgs84(lat, lon, height=None, height_reference="unknown"):
    return {
        "lat": number(lat, -90, 90),
        "lon": number(lon, -180, 180),
        "height_m": None if height is None else number(height, -20_000, 100_000),
        "height_reference": "unknown" if height is None else height_reference,
    }


def earth_cartesian(lat, lon):
    lat, lon = math.radians(lat), math.radians(lon)
    prime_vertical = WGS84_A_M / math.sqrt(1 - WGS84_E2 * math.sin(lat) ** 2)
    return (
        prime_vertical * math.cos(lat) * math.cos(lon),
        prime_vertical * math.cos(lat) * math.sin(lon),
        prime_vertical * (1 - WGS84_E2) * math.sin(lat),
    )


def place_observation(observation, frame):
    """Place WGS84 replay on the tangent reference plane; retain its original height datum."""
    coordinate = observation.get("coordinate_wgs84")
    origin = frame.get("origin") if frame["kind"] == "survey-relative-enu" else frame.get("fixture_origin_wgs84", MARINE_FIXTURE_ORIGIN)
    position = observation["position_enu_m"]
    if not coordinate or not origin:
        return {
            "coordinate_frame": frame,
            "placement": {"status": "scene-local" if position is not None else "unlocated"},
        }
    origin_xyz = earth_cartesian(origin["lat"], origin["lon"])
    xyz = earth_cartesian(coordinate["lat"], coordinate["lon"])
    dx, dy, dz = (point - reference for point, reference in zip(xyz, origin_xyz))
    latitude, longitude = math.radians(origin["lat"]), math.radians(origin["lon"])
    east = -math.sin(longitude) * dx + math.cos(longitude) * dy
    north = -math.sin(latitude) * (math.cos(longitude) * dx + math.sin(longitude) * dy) + math.cos(latitude) * dz
    reference_distance = math.sqrt(dx * dx + dy * dy + dz * dz)
    local = reference_distance <= LOCAL_REPLAY_RANGE_M
    return {
        "position_enu_m": [round(east, 3), round(north, 3), 0] if local else None,
        "coordinate_frame": frame,
        "placement": {
            "status": "reference-plane" if local else "outside-local-envelope",
            "method": "WGS84 ECEF to local East/North",
            "reference_origin_wgs84": {"lat": origin["lat"], "lon": origin["lon"]},
            "distance_m": round(reference_distance, 2),
            "local_envelope_m": LOCAL_REPLAY_RANGE_M,
            "vertical": "visual reference plane; source height retained separately",
        },
    }


def grayscale_png(width, height, stride, pixels):
    def chunk(name, payload):
        return (
            struct.pack(">I", len(payload))
            + name
            + payload
            + struct.pack(">I", zlib.crc32(name + payload))
        )

    rows = b"".join(b"\0" + pixels[row * stride:row * stride + width] for row in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def ros_image(msg, scenario, details):
    width, height, stride = (msg[key] for key in ("width", "height", "step"))
    if (
        any(type(size) is not int for size in (width, height, stride))
        or not 1 <= width <= stride <= 320
        or not 1 <= height <= 240
        or msg.get("encoding") != "mono8"
        or msg.get("is_bigendian") not in (0, 1)
    ):
        raise ValueError("Expected a bounded sensor_msgs/Image fixture in mono8 encoding")
    data = msg["data"]
    if isinstance(data, str):
        pixels = base64.b64decode(data, validate=True)
    elif isinstance(data, list):
        pixels = bytes(data)
    else:
        raise ValueError("ROS image data must use base64 or a byte array")
    if len(pixels) != height * stride:
        raise ValueError("ROS image byte count differs from step × height")
    active = [pixels[row * stride:row * stride + width] for row in range(height)]
    return {
        "label": "ROS 2 grayscale frame fixture",
        "scenario": scenario,
        "position_enu_m": None,
        "details": {**details, "width": width, "height": height, "step": stride, "encoding": "mono8"},
        "_image": grayscale_png(width, height, stride, pixels),
        "_grayscale_mean": round(sum(sum(row) for row in active) / (width * height), 1),
    }


def rosbridge(payload):
    topic = payload.get("topic")
    match = re.fullmatch(r"/simulation/(site|marine)/(odometry|pose|image)", topic or "")
    if payload.get("op") != "publish" or not match:
        raise ValueError("Expected a rosbridge publish on a simulation odometry, pose, or image topic")
    scenario, message = match.groups()
    msg = payload["msg"]
    header = msg.get("header", {})
    frame_id = named(header.get("frame_id", "enu"))
    details = {"topic": topic, "header_stamp": header.get("stamp"), "frame_id": frame_id}
    if message == "image":
        return ros_image(msg, scenario, details)
    if frame_id != "enu":
        raise ValueError("The ROS pose and odometry fixture use an ENU frame")
    pose = msg["pose"]["pose"] if message == "odometry" else msg["pose"]
    return {
        "label": "ROS 2 odometry fixture" if message == "odometry" else "ROS 2 pose fixture",
        "scenario": scenario,
        "position_enu_m": xyz(pose["position"]),
        "details": details,
    }


def mavlink(payload, family="ArduSub", scenario="marine"):
    message = payload.get("mavpackettype")
    details = {"message_type": message}
    position = None
    coordinate = None
    if message == "LOCAL_POSITION_NED":
        north, east, down = xyz(payload)
        position = [east, north, -down]
    elif message == "ATTITUDE":
        details["heading_deg"] = round(math.degrees(number(payload["yaw"], -math.pi, math.pi)) % 360, 3)
    elif message == "VFR_HUD":
        details["altitude_m"] = number(payload["alt"], -1000, 1000)
        details["heading_deg"] = number(payload["heading"], 0, 360) % 360
    elif message == "GLOBAL_POSITION_INT":
        coordinate = wgs84(
            number(payload["lat"], -900_000_000, 900_000_000) / 10_000_000,
            number(payload["lon"], -1_800_000_000, 1_800_000_000) / 10_000_000,
            number(payload["alt"], -20_000_000, 100_000_000) / 1000,
            "mean-sea-level",
        )
        if "relative_alt" in payload:
            details["relative_altitude_m"] = number(payload["relative_alt"], -20_000_000, 100_000_000) / 1000
        if "hdg" in payload and payload["hdg"] != 65535:
            details["heading_deg"] = number(payload["hdg"], 0, 35999) / 100
    else:
        raise ValueError("Supported MAVLink fixtures are LOCAL_POSITION_NED, GLOBAL_POSITION_INT, ATTITUDE and VFR_HUD")
    if "time_boot_ms" in payload:
        details["time_boot_ms"] = number(payload["time_boot_ms"], 0, (1 << 32) - 1)
    return {
        "label": family + " " + message,
        "scenario": scenario,
        "position_enu_m": position,
        "coordinate_wgs84": coordinate,
        "details": {**details, "family": family},
    }


def ais(payload):
    sentence = payload["sentence"] if isinstance(payload, dict) else payload
    if not isinstance(sentence, str):
        raise ValueError("AIVDM sentence must be a string")
    sentence = sentence.strip()
    match = re.fullmatch(r"!((?:AIVDM|AIVDO),1,1,,[AB12]?,([0-W\x60-w]{28}),0)\*([0-9A-Fa-f]{2})", sentence)
    if not match:
        raise ValueError("Expected a single-fragment, 168-bit AIVDM/AIVDO position sentence")
    body, armored, check = match.groups()
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    if checksum != int(check, 16):
        raise ValueError("AIVDM checksum mismatch")
    values = [ord(char) - (48 if ord(char) <= 87 else 56) for char in armored]
    bits = "".join(format(value, "06b") for value in values)

    def field(start, width, signed=False):
        code = int(bits[start:start + width], 2)
        if signed and code & (1 << (width - 1)):
            return code - (1 << width)
        return code

    kind = field(0, 6)
    if kind in (1, 2, 3):
        lon_start, lat_start = 61, 89
    elif kind == 18:
        lon_start, lat_start = 57, 85
    else:
        raise ValueError("Supported AIS position report types are 1, 2, 3 and 18")
    coordinate = wgs84(
        field(lat_start, 27, signed=True) / 600_000,
        field(lon_start, 28, signed=True) / 600_000,
    )
    return {
        "label": "AIS position fixture",
        "scenario": "marine",
        "position_enu_m": None,
        "coordinate_wgs84": coordinate,
        "details": {"message_type": kind, "fixture_mmsi": str(field(8, 30)).zfill(9)},
    }


def radar(payload):
    if payload.get("schema") != "civilian-radar-sample-v1" or payload.get("scenario") not in ("site", "marine"):
        raise ValueError("Expected a civilian-radar-sample-v1 fixture for site or marine")
    radius = number(payload["range_m"], 0, 100_000)
    angle = number(payload["bearing_deg"], 0, 360)
    heading = math.radians(angle)
    confidence = number(payload.get("confidence", 1), 0, 1)
    return {
        "label": "Radar return " + named(payload["id"]),
        "scenario": payload["scenario"],
        "position_enu_m": [round(radius * math.sin(heading), 3), round(radius * math.cos(heading), 3), 0],
        "details": {
            "range_m": radius, "bearing_deg": angle, "confidence": confidence,
            "sensor_origin_enu_m": [0, 0, 0], "bearing_reference": "clockwise from north",
        },
    }


def adsb(payload):
    identity = payload["hex"]
    if not isinstance(identity, str) or not HEX.fullmatch(identity):
        raise ValueError("An ADS-B record requires a six-digit hex fixture identifier")
    altitude = payload["alt_baro"]
    meters = 0 if altitude == "ground" else round(number(altitude, -2000, 100000) * 0.3048, 3)
    flight = payload.get("flight", "").strip()
    if flight and not re.fullmatch(r"[A-Z0-9]{1,8}", flight, re.I):
        raise ValueError("Invalid ADS-B fixture flight label")
    return {
        "label": "ADS-B replay" + (" " + flight if flight else ""),
        "scenario": "site",
        "position_enu_m": None,
        "coordinate_wgs84": wgs84(
            payload["lat"], payload["lon"], None if altitude == "ground" else meters,
            "barometric",
        ),
        "details": {"fixture_hex": identity.lower(), "alt_baro_ft": altitude},
    }


def tak(payload):
    raw = payload["cot"] if isinstance(payload, dict) else payload
    if not isinstance(raw, str) or len(raw) > 4096 or re.search(r"<!", raw):
        raise ValueError("Invalid static Cursor-on-Target fixture")
    event = ET.fromstring(raw)
    point = event.find("point")
    if event.tag != "event" or point is None or event.get("type") != "b-m-p-s-p-i":
        raise ValueError("Only stationary point-of-interest CoT fixtures are accepted")
    hae = float(point.attrib["hae"])
    return {
        "label": "Static observation " + named(event.get("uid")),
        "scenario": "site",
        "position_enu_m": None,
        "coordinate_wgs84": wgs84(
            float(point.attrib["lat"]), float(point.attrib["lon"]),
            None if hae == 9999999 else hae, "ellipsoidal",
        ),
        "details": {"event_type": event.get("type"), "event_utc": event.get("time")},
    }


def skydio_demo(payload):
    # Public demo/replay subset of Skydio Live Telemetry. These fields are
    # observations only; this adapter has no websocket or RTSP connection.
    if payload.get("type") != "status":
        raise ValueError("Expected a documented Skydio status replay event")
    serial = named(payload["serial"])
    timestamp = number(payload["tm"], 0, 4102444800000)
    if type(timestamp) is not int:
        raise ValueError("Skydio demo timestamp must use integer Unix milliseconds")
    coordinate = wgs84(payload["lat"], payload["lon"], payload.get("alt_msl"), "mean-sea-level")
    details = {"status_type": "status", "device_time_unix_ms": timestamp, "demo_serial": serial}
    for field, (label, low, high) in {
        "alt_above_launch": ("height_above_launch_m", -20000, 20000),
        "alt_agl": ("height_above_ground_m", -20000, 20000),
        "speed": ("speed_m_s", 0, 1000),
        "battery": ("battery_fraction", 0, 1),
    }.items():
        if payload.get(field) is not None:
            details[label] = number(payload[field], low, high)
    return {
        "label": "Skydio telemetry demo " + serial,
        "scenario": "site",
        "position_enu_m": None,
        "coordinate_wgs84": coordinate,
        "details": details,
    }


def skydio_mock(payload):
    if payload.get("schema") != "skydio-provider-fixture-v1":
        raise ValueError("Expected the local skydio-provider-fixture-v1 schema")
    return {
        "label": "Skydio provider mock " + named(payload["id"]),
        "scenario": "site",
        "position_enu_m": xyz(payload["position_enu_m"]),
        "details": {"fixture_id": payload["id"], "schema": payload["schema"]},
    }


PARSERS = {
    "ros2": rosbridge,
    "ardusub": mavlink,
    "px4": lambda payload: mavlink(payload, "PX4", "site"),
    "ardupilot": lambda payload: mavlink(payload, "ArduPilot", "site"),
    "ais": ais,
    "radar": radar,
    "adsb": adsb,
    "tak": tak,
    "skydio-demo": skydio_demo,
    "skydio-mock": skydio_mock,
}


def normalize_fixture(protocol, payload):
    if not isinstance(protocol, str) or protocol not in PARSERS:
        raise ValueError("Unsupported synthetic fixture protocol")
    try:
        return PARSERS[protocol](payload)
    except (AttributeError, KeyError, TypeError, ET.ParseError, binascii.Error) as exc:
        raise ValueError("Malformed " + protocol + " fixture") from exc


def _synthetic_wgs_offset(origin, east_m, north_m):
    # Place nearby demo points at illustrative distances in a latitude/longitude fixture.
    latitude = min(89.9999, max(-89.9999, origin["lat"] + north_m / 111_132))
    longitude = ((origin["lon"] + east_m / (111_320 * max(.001, math.cos(math.radians(origin["lat"])))) + 180) % 360) - 180
    return latitude, longitude


def _demo_ais_sentence(lat, lon):
    fields = ["0"] * 168
    # Class B position report (type 18) uses 1/10000 arcminute signed coordinates.
    for start, width, value in (
        (0, 6, 18), (8, 30, 990000001), (57, 28, round(lon * 600000)), (85, 27, round(lat * 600000))
    ):
        fields[start:start + width] = format(value % (1 << width), f"0{width}b")
    armor = ""
    for start in range(0, 168, 6):
        value = int("".join(fields[start:start + 6]), 2)
        armor += chr(value + (48 if value < 40 else 56))
    body = f"AIVDM,1,1,,A,{armor},0"
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    return f"!{body}*{checksum:02X}"


def demo_fixtures(site_origin, marina_origin, now):
    """Produce local replay observations in the same wire-shaped schemas as imports."""
    def navigation(east, north, altitude):
        lat, lon = _synthetic_wgs_offset(site_origin, east, north)
        return {
            "mavpackettype": "GLOBAL_POSITION_INT",
            "time_boot_ms": 4000,
            "lat": round(lat * 1e7),
            "lon": round(lon * 1e7),
            "alt": altitude * 1000,
            "relative_alt": 12000,
            "hdg": 65535,
        }

    ais_lat, ais_lon = _synthetic_wgs_offset(marina_origin, -10, 15)
    air_lat, air_lon = _synthetic_wgs_offset(site_origin, 17, 31)
    cot_lat, cot_lon = _synthetic_wgs_offset(site_origin, -15, -6)
    skydio_lat, skydio_lon = _synthetic_wgs_offset(site_origin, 12, 5)
    return [
        ("ros2", {
            "op": "publish",
            "topic": "/simulation/site/pose",
            "msg": {"header": {"frame_id": "enu"}, "pose": {"position": {"x": -4, "y": 18, "z": 9}}},
        }),
        ("px4", navigation(-12, 17, 210)),
        ("ardupilot", navigation(20, -15, 218)),
        ("adsb", {"hex": "000001", "flight": "SIM101", "lat": air_lat, "lon": air_lon, "alt_baro": 1200}),
        ("tak", f'<event uid="sim-service-access" type="b-m-p-s-p-i"><point lat="{cot_lat}" lon="{cot_lon}" hae="9999999.0"/></event>'),
        ("skydio-demo", {
            "type": "status", "serial": "SIM-DEMO-01", "tm": int(now * 1000),
            "lat": skydio_lat, "lon": skydio_lon, "alt_msl": 220, "alt_above_launch": 25,
            "alt_agl": 23, "battery": .83, "speed": 1.4,
        }),
        ("ais", _demo_ais_sentence(ais_lat, ais_lon)),
        ("ardusub", {"mavpackettype": "LOCAL_POSITION_NED", "time_boot_ms": 4000, "x": 7, "y": -5, "z": 2.8}),
        ("radar", {"schema": "civilian-radar-sample-v1", "scenario": "marine", "id": "fixture-buoy", "range_m": 22, "bearing_deg": 62, "confidence": .86}),
    ]
