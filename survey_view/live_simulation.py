"""Deterministic civilian inspection scenes, instruments, and synthetic camera images."""

import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timezone

if __package__:
    from .live_fixtures import MARINE_FIXTURE_ORIGIN
else:
    from live_fixtures import MARINE_FIXTURE_ORIGIN

TICK_SECONDS = 4
RENDERER = "civilian-inspection-svg-v1"
CAMERAS = [
    {"id": "site-rgb", "label": "Site inspection camera", "scenario": "site", "mode": "rgb"},
    {"id": "site-thermal", "label": "Site thermal sensor", "scenario": "site", "mode": "thermal"},
    {"id": "marine-camera", "label": "Marine inspection camera", "scenario": "marine", "mode": "optical"},
    {"id": "marine-sonar", "label": "Marine sonar simulation", "scenario": "marine", "mode": "sonar"},
]
CAMERA_BY_ID = {camera["id"]: camera for camera in CAMERAS}
SITE_TARGETS = ("roof", "hot-area", "service-yard")
MARINE_TARGETS = ("hull", "pier", "cable")


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def site_surface_targets(vertices):
    extents = [(min(v[axis] for v in vertices), max(v[axis] for v in vertices)) for axis in (0, 1)]
    midpoint = [(lo + hi) / 2 for lo, hi in extents]
    width, length = (max(hi - lo, 1) for lo, hi in extents)
    grid = max(width, length) * .07
    tiles = defaultdict(list)
    for vertex in vertices:
        x, y, _ = vertex
        if abs(x - midpoint[0]) <= width * .38 and abs(y - midpoint[1]) <= length * .38:
            tile = (math.floor((x - midpoint[0]) / grid), math.floor((y - midpoint[1]) / grid))
            tiles[tile].append(vertex)

    # A dense, relatively flat elevated patch forms a better simulation anchor
    # than an unconstrained extent midpoint, which can fall on a road or in a gap.
    def percentile(values, fraction):
        return values[int((len(values) - 1) * fraction)]

    def support(vertices_in_tile):
        heights = sorted(point[2] for point in vertices_in_tile)
        spread = percentile(heights, .9) - percentile(heights, .1)
        return percentile(heights, .5) - .55 * spread

    def nearest(candidates, x, y):
        return min(candidates, key=lambda point: (point[0] - x) ** 2 + (point[1] - y) ** 2)

    minimum = max(3, len(vertices) // 4000)
    supported_tiles = [tile for tile in tiles.values() if len(tile) >= minimum]
    if supported_tiles:
        patch = max(supported_tiles, key=support)
        center = [sum(point[axis] for point in patch) / len(patch) for axis in (0, 1)]
        heights = sorted(point[2] for point in patch)
        top = [point for point in patch if point[2] >= percentile(heights, .45)]
        roof = nearest(top, *center)
        hotspot = nearest(top, center[0] + grid * .26, center[1] + grid * .18)
    else:
        roof = max(vertices, key=lambda point: point[2])
        hotspot = roof

    ground_cutoff = percentile(sorted(point[2] for point in vertices), .6)
    yard = nearest(
        [point for point in vertices if point[2] <= ground_cutoff],
        midpoint[0] - width * .24, midpoint[1] - length * .19,
    )
    return roof, hotspot, yard


def scenario_config(primary_layer):
    model = json.loads(primary_layer["model_text"])
    roof, hotspot, yard = site_surface_targets(model["vertices"])

    def target(identity, label, point):
        return {"id": identity, "label": label, "position_enu_m": [round(n, 2) for n in point]}

    return [
        {
            "id": "site",
            "label": "Civilian site inspection simulation",
            "coordinate_frame": {
                "kind": "survey-relative-enu",
                "layer_id": primary_layer["source"]["id"],
                "origin": model["origin"],
                "units": "m",
            },
            "targets": [
                target("roof", "Roof", roof),
                target("hot-area", "Hot area", hotspot),
                target("service-yard", "Service yard", yard),
            ],
        },
        {
            "id": "marine",
            "label": "Fictional marina inspection simulation",
            "coordinate_frame": {
                "kind": "fictional-local-enu",
                "layer_id": None,
                "origin": None,
                "units": "m",
                "fixture_origin_wgs84": MARINE_FIXTURE_ORIGIN,
                "fixture_origin_scope": "synthetic projection reference; no real marina implied",
            },
            "targets": [
                target("hull", "Vessel hull", [-8, 12, -2.5]),
                target("pier", "Pier footing", [14, 21, -4]),
                target("cable", "Service cable", [9, -13, -8]),
            ],
        },
    ]


def vehicle_state(scenario, sequence):
    targets = scenario["targets"]
    anchor = targets[0]["position_enu_m"]
    marine = scenario["id"] == "marine"
    radius = max(4, min(32, math.dist(anchor[:2], targets[-1]["position_enu_m"][:2]) * .6))
    phase = sequence * .21 + (1.2 if marine else 0)
    heading = (math.degrees(phase) + 180) % 360
    position = [
        anchor[0] + radius * math.cos(phase),
        anchor[1] + radius * math.sin(phase),
        anchor[2] + (.9 if marine else 16) + math.sin(phase * .8) * (.4 if marine else 4),
    ]
    return {
        "id": scenario["id"] + "-inspector",
        "scenario": scenario["id"],
        "label": "Virtual ROV" if marine else "Virtual site inspector",
        "position_enu_m": [round(n, 2) for n in position],
        "heading_deg": round(heading, 1),
        "simulation": True,
    }


def sensor_sample(mode, target, sequence):
    phase = sequence * .38
    variation = math.sin(phase)
    if mode == "thermal":
        baseline = {"roof": 32, "hot-area": 59, "service-yard": 26}[target]
        metric, value, unit, threshold = "Peak surface temperature", baseline + 4.5 * variation, "°C", 48
    elif mode == "sonar":
        baseline = {"hull": 2.0, "pier": 4.1, "cable": 7.5}[target]
        metric, value, unit, threshold = "Sonar return variation", baseline + .8 * variation, "dB", 5.5
    elif mode == "optical":
        baseline = {"hull": 5.2, "pier": 6.1, "cable": 3.4}[target]
        metric, value, unit, threshold = "Surface discontinuity score", baseline + 1.2 * variation, "/10", 5
    else:
        metric, value, unit, threshold = "Surface contrast score", 3.7 + 1.1 * variation, "/10", 6
    value = round(value, 1)
    return {
        "metric": metric,
        "value": value,
        "unit": unit,
        "threshold": threshold,
        "comparison": "gte",
        "flagged": value >= threshold,
    }


def frame_svg(frame):
    """Render the recorded measurement with fixed, self-contained SVG primitives."""
    mode = CAMERA_BY_ID[frame["camera_id"]]["mode"]
    target = frame["target_id"]
    lens = frame["sequence"]
    reading = frame["reading"]
    dx = round(15 * math.sin(lens * .31))
    dy = round(9 * math.cos(lens * .41))
    gauge = min(185, round(118 * reading["value"] / reading["threshold"]))
    alarm = "#ff9060" if reading["flagged"] else "#70e0ca"
    if mode in ("rgb", "thermal"):
        ground, roof, edge = ("#264368", "#5e378a", "#253366") if mode == "thermal" else ("#758777", "#adb4ad", "#687571")
        radius = max(8, round(reading["value"] * .8))
        structure = f'''
        <rect width="640" height="360" fill="{ground}"/>
        <path d="M0 264 L394 65 L640 135 V182 L0 335Z" fill="#18292e" opacity=".36"/>
        <path d="M0 316 L640 188" stroke="#bad3ab" stroke-dasharray="17 14" opacity=".42"/>
        <g transform="translate({dx} {dy})">
        <path d="M165 146 L356 56 544 136 309 250Z" fill="{roof}" stroke="{edge}" stroke-width="5"/>
        <path d="M165 146 L309 250 V286 L165 185Z M309 250 L544 136 V174 L309 286Z" fill="{edge}"/>
        <path d="M195 150 L357 75 502 136 308 228Z" fill="none" stroke="#dce3e0" opacity=".34"/>
        <path d="M250 122 L394 190 M307 96 L452 163 M255 189 L449 99" stroke="#ecefea" opacity=".19"/>
        <path d="M297 145 L335 128 374 145 334 165Z" fill="#4a5d62" stroke="#bfc4b0" stroke-width="2"/>
        <path d="M310 144 L332 134 358 145 335 156Z" fill="{alarm}" opacity=".22"/>
        </g>'''
        if mode == "thermal":
            color = "#ffd779" if reading["flagged"] else "#b07ce3"
            center = {"roof": (285, 115), "hot-area": (347, 143), "service-yard": (124, 245)}[target]
            cx, cy = center[0] + dx, center[1] + dy
            structure += f'''
            <ellipse cx="{cx}" cy="{cy}" rx="{radius + 24}" ry="{round((radius + 24)*.64)}" fill="{color}" opacity=".16"/>
            <ellipse cx="{cx}" cy="{cy}" rx="{radius}" ry="{round(radius*.64)}" fill="{color}" opacity=".48"/>
            <ellipse cx="{cx}" cy="{cy}" rx="{round(radius*.43)}" ry="{round(radius*.29)}" fill="{color}" opacity=".82"/>
            <path d="M{cx - 15} {cy}h30 M{cx} {cy - 15}v30" stroke="#fcf2d1" stroke-width="1.3"/>'''
    else:
        background = "#112d3a" if mode == "optical" else "#081e25"
        edge = "#6b9c92" if mode == "optical" else "#39ba91"
        parts = {
            "hull": '<path d="M80 125 Q310 90 555 138 Q496 235 441 244 H230 Q155 231 80 125Z" fill="#305158" stroke-width="5"/><path d="M114 158 L514 158 M175 206 H480" opacity=".64"/>',
            "pier": '<path d="M92 111 H549 V150 H92Z M147 150 H193 V271 H147Z M302 150 H348 V275 H302Z M455 150 H501 V264 H455Z" fill="#315951" stroke-width="5"/>',
            "cable": '<path d="M48 248 C211 243 238 127 353 132 S496 265 610 165" stroke-width="10"/><path d="M48 248 C211 243 238 127 353 132 S496 265 610 165" stroke="#b5b785" stroke-width="3"/>',
        }
        disturbance = round(reading["value"] * 4)
        structure = f'''
        <rect width="640" height="360" fill="{background}"/>
        <path d="M0 293 Q219 205 458 260 L640 230 V360H0Z" fill="#123e42" opacity=".8"/>
        <g stroke="{edge}" fill="none" opacity=".32">
            <path d="M0 320 Q175 240 414 284 T640 250 M0 290 Q175 210 414 254 T640 220"/>
            <path d="M0 260 Q175 180 414 224 T640 190 M0 230 Q175 150 414 194 T640 160"/>
        </g>
        <g transform="translate({dx} {dy})" stroke="{edge}" fill="none">
            {parts[target]}
            <path d="M310 159 l8 12 7 -4 13 {disturbance} 8 -10" stroke="{alarm}" stroke-width="3"/>
            <ellipse cx="330" cy="180" rx="{disturbance + 12}" ry="{disturbance}" stroke="{alarm}" stroke-dasharray="5 6"/>
        </g>'''
        if mode == "sonar":
            structure += '<g fill="none" stroke="#45c69a" opacity=".32"><path d="M100 310A220 220 0 0 1 540 310 M160 310A160 160 0 0 1 480 310 M220 310A100 100 0 0 1 420 310"/><path d="M320 310 400 92 M320 310 239 92"/></g>'
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360" width="640" height="360" role="img">
    <title>Synthetic {mode} inspection frame for {target}</title>
    {structure}
    <path d="M30 76V42h38 M572 42h38v34 M30 287v32h38 M572 319h38v-32" fill="none" stroke="#dceceb" stroke-width="1.5" opacity=".64"/>
    <rect width="640" height="31" fill="#08131b" opacity=".88"/>
    <rect y="324" width="640" height="36" fill="#08131b" opacity=".88"/>
    <g fill="#e9f4f2" font-family="monospace" font-size="12">
        <text x="25" y="21">SIMULATION / {mode.upper()} / {target.upper()}</text>
        <text x="395" y="21">{frame["captured_utc"]}</text>
        <text x="25" y="346">{reading["metric"]} {reading["value"]} {reading["unit"]}</text>
    </g>
    <rect x="413" y="338" width="185" height="8" rx="4" fill="#415658"/>
    <rect x="413" y="338" width="{gauge}" height="8" rx="4" fill="{alarm}"/>
    </svg>'''.encode("utf-8")


def activity_standoff(scenario, target):
    east, north, up = target["position_enu_m"]
    return [east - 1.5, north - 2, up + (1 if scenario["id"] == "marine" else 12)]


def frame_sample(scenario, camera, epoch, sequence, activity=None, captured_at=None):
    if activity:
        target = next(item for item in scenario["targets"] if item["id"] == activity["target_id"])
        identity = activity["id"] + "-frame"
        observer = activity_standoff(scenario, target)
    else:
        target = scenario["targets"][sequence % len(scenario["targets"])]
        identity = f'{camera["id"]}-{sequence:08d}'
        observer = vehicle_state(scenario, sequence)["position_enu_m"]
    frame = {
        "id": identity,
        "camera_id": camera["id"],
        "scenario": scenario["id"],
        "target_id": target["id"],
        "captured_utc": utc(epoch + sequence * TICK_SECONDS if captured_at is None else captured_at),
        "sequence": sequence,
        "position_enu_m": target["position_enu_m"],
        "observer_position_enu_m": observer,
        "reading": sensor_sample(camera["mode"], target["id"], sequence),
        "url": "/api/live/frames/" + identity,
        "renderer": RENDERER,
        "simulation": True,
    }
    if activity:
        frame["activity_id"] = activity["id"]
    frame["_image_svg"] = frame_svg(frame).decode("utf-8")
    frame["sha256"] = hashlib.sha256(frame["_image_svg"].encode("utf-8")).hexdigest()
    return frame
