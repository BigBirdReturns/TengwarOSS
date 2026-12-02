"""Generate overlapping inert camera traversals for a static civilian site."""

import argparse
import hashlib
import json
import math
from pathlib import Path


CAMERAS = {
    "camera-west": {"offset_east_m": -1.5, "height_m": 40.0},
    "camera-east": {"offset_east_m": 1.5, "height_m": 44.0},
}


def create_fixture(out):
    """Write a portable trajectory and its exact per-camera source record."""
    out = Path(out).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose a new empty fixture directory")
    out.mkdir(parents=True, exist_ok=True)
    origin = {
        "lat": 38.7880489,
        "lon": -99.9663742,
        "hae": None,
        "height_datum": "synthetic local up; absolute vertical datum unknown",
    }

    def coordinate(east, north):
        return [
            origin["lat"] + north / 111320,
            origin["lon"] + east / (111320 * math.cos(math.radians(origin["lat"]))),
        ]

    frames = []
    source_counts = dict.fromkeys(CAMERAS, 0)
    for lane in range(5):
        east = -28 + 14 * lane
        norths = [-31.5 + 7 * index for index in range(10)]
        if lane % 2:
            norths.reverse()
        for index, north in enumerate(norths):
            camera_id = "camera-west" if index % 2 == 0 else "camera-east"
            camera = CAMERAS[camera_id]
            lat, lon = coordinate(east + camera["offset_east_m"], north)
            frames.append({
                "index": len(frames),
                "camera_id": camera_id,
                "camera_frame": source_counts[camera_id],
                "t": 2.0 * len(frames),
                "lat": lat,
                "lon": lon,
                "rel_alt": camera["height_m"],
                "yaw": 0.0,
                "source": "static synthetic multi-camera fixture",
            })
            source_counts[camera_id] += 1

    rows = [
        {"schema": "civilian-camera-station-v1", "simulation": True, **frame}
        for frame in frames
    ]
    record = "".join(
        json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n"
        for row in rows
    ).encode("utf-8")
    (out / "source-record.jsonl").write_bytes(record)
    trajectory = {
        "schema": "tengwaross-simulated-survey-v1",
        "survey_id": "civilian-multi-camera-fixture-v1",
        "simulation": True,
        "source": "two calibrated virtual cameras observing the same static site",
        "origin": origin,
        "planned_points": [coordinate(e, n) for e in (-29.5, 29.5) for n in (-31.5, 31.5)],
        "source_cameras": {
            camera_id: {**camera, "frames": source_counts[camera_id],
                        "calibration": "shared fixed nadir pinhole model"}
            for camera_id, camera in CAMERAS.items()
        },
        "frames": frames,
        "source_record": "source-record.jsonl",
        "source_record_sha256": hashlib.sha256(record).hexdigest(),
    }
    target = out / "trajectory.json"
    with target.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(trajectory, indent=2) + "\n")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    print(create_fixture(args.out))
