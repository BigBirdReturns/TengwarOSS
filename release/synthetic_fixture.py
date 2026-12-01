"""Generate an inert, reproducible camera-station fixture for the civilian renderer.

This fixture describes virtual photographs of a static site. It has no vehicle
connection, tasking adapter, telemetry receiver, or physical execution path.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path


def create_fixture(out):
    out = Path(out).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose a new empty fixture directory")
    out.mkdir(parents=True, exist_ok=True)
    origin = {"lat": 38.7880489, "lon": -99.9663742, "hae": None,
              "height_datum": "synthetic local up; absolute vertical datum unknown"}
    def coordinate(east, north):
        return (origin["lat"] + north / 111320,
                origin["lon"] + east / (111320 * math.cos(math.radians(origin["lat"]))))
    frames, endpoints = [], []
    for line in range(5):
        east = -30 + 15 * line
        norths = [-30 + 60 * j / 9 for j in range(10)]
        if line % 2:
            norths.reverse()
        endpoints.extend([list(coordinate(east, norths[0])),
                          list(coordinate(east, norths[-1]))])
        for north in norths:
            lat, lon = coordinate(east, north)
            frames.append({"t": len(frames) * 2.0, "lat": lat, "lon": lon,
                           "rel_alt": 40.0, "yaw": 0.0,
                           "source": "static synthetic camera fixture"})
    rows = [{"schema": "civilian-camera-station-v1", "simulation": True,
             "index": i, **frame} for i, frame in enumerate(frames)]
    record = "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n"
                     for row in rows).encode()
    (out / "source-record.jsonl").write_bytes(record)
    trajectory = {
        "schema": "tengwaross-simulated-survey-v1",
        "survey_id": "civilian-camera-fixture-v1",
        "simulation": True,
        "source": "deterministic static camera stations; no aircraft execution",
        "origin": origin, "planned_points": endpoints, "frames": frames,
        "source_record": "source-record.jsonl",
        "source_record_sha256": hashlib.sha256(record).hexdigest()
    }
    target = out / "trajectory.json"
    target.write_text(json.dumps(trajectory, indent=2) + "\n")
    return {"trajectory": str(target), "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "stations": len(frames), "simulation": True, "physical_execution": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    print(json.dumps(create_fixture(args.out), indent=2))
