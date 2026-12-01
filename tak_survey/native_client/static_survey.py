"""Create an offline native-client import for one completed civilian survey.

The generated file contains one static site marker and result provenance.
It contains no track, sensor stream, route, task or command payload and makes
no network connection. Only the model and completion acceptance are consumed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def prepare(manifest_path: str | Path, output: str | Path, now=None) -> dict:
    source = Path(manifest_path).resolve()
    raw = source.read_bytes()
    manifest = json.loads(raw)
    require(manifest.get("schema") == "survey3d-result-v1", "Unsupported result schema")
    require(manifest.get("status") == "complete", "Survey result is incomplete")
    checks = manifest.get("acceptance", {})
    require(bool(checks) and all(value is True for value in checks.values()),
            "Survey acceptance must pass before export")
    require(isinstance(manifest.get("simulation"), bool), "Simulation provenance is required")

    result_id = manifest.get("result_id", manifest.get("survey_id", ""))
    require(isinstance(result_id, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", result_id),
            "Result identity must be 1-96 portable filename characters")
    model = (source.parent / manifest["artifacts"]["model"]).resolve()
    require(model.is_relative_to(source.parent), "Model must belong to the result directory")
    model_digest = sha256(model.read_bytes())
    require(model_digest == manifest["hashes"]["model.json"], "Model digest differs from acceptance")

    origin = manifest["origin"]
    lat, lon = float(origin["lat"]), float(origin["lon"])
    require(math.isfinite(lat) and -90 <= lat <= 90, "Invalid latitude")
    require(math.isfinite(lon) and -180 <= lon <= 180, "Invalid longitude")
    simulation = manifest["simulation"]
    counts = manifest["counts"]
    record = {
        "schema": "civilian-survey-static-import-v1",
        "result_id": result_id,
        "status": "completed",
        "simulation": simulation,
        "latitude": lat,
        "longitude": lon,
        "hae": None,
        "height_datum": origin.get("height_datum", "unspecified"),
        "image_count": counts["images"],
        "registered_cameras": counts["registered_cameras"],
        "mesh_vertices": counts["mesh_vertices"],
        "mesh_faces": counts["mesh_faces"],
        "manifest_sha256": sha256(raw),
        "model_sha256": model_digest,
        "limitations": manifest.get("limitations", []),
        "qualification_scope": "static completed civilian survey marker and provenance",
    }
    uid = "tengwaross-survey-" + result_id
    label = ("SIMULATED" if simulation else "COMPLETED") + " civilian survey | " + result_id
    stamp = now or datetime.now(timezone.utc)
    require(stamp.tzinfo is not None, "Timestamp must be timezone aware")
    iso = lambda value: value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    event = ET.Element("event", version="2.0", uid=uid, type="b-m-p-s-m",
                       how="h-e", time=iso(stamp), start=iso(stamp),
                       stale=iso(stamp + timedelta(days=30)))
    ET.SubElement(event, "point", lat=repr(lat), lon=repr(lon),
                  hae="9999999.0", ce="9999999.0", le="9999999.0")
    detail = ET.SubElement(event, "detail")
    ET.SubElement(detail, "contact", callsign=label)
    ET.SubElement(detail, "archive")
    ET.SubElement(detail, "precisionlocation",
                  altsrc="UNKNOWN ELLIPSOID HEIGHT",
                  geopointsrc="SIMULATED CIVILIAN SURVEY" if simulation else "COMPLETED CIVILIAN SURVEY")
    ET.SubElement(detail, "remarks").text = json.dumps(record, sort_keys=True, separators=(",", ":"))
    cot = ET.tostring(event, encoding="utf-8", xml_declaration=True)
    require(b"<point" in cot[:384], "Event exceeds native import probe boundary")
    destination = Path(output)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "survey.cot").write_bytes(cot)
    receipt = {
        "schema": "civilian-survey-static-export-v1",
        "uid": uid,
        "label": label,
        "result": record,
        "cot_sha256": sha256(cot),
        "event_time": iso(stamp),
        "event_stale": iso(stamp + timedelta(days=30)),
    }
    (destination / "survey.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", help="Accepted survey3d manifest.json")
    parser.add_argument("output", help="Directory receiving survey.cot and survey.json")
    args = parser.parse_args()
    print(json.dumps(prepare(args.manifest, args.output), indent=2))


if __name__ == "__main__":
    main()
