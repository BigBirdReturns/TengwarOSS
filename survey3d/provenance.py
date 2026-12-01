"""Retain portable capture inputs without mutating hardlinked predecessors."""
import hashlib,json,os
from pathlib import Path


def _put(path,data):
    path=Path(path)
    if path.exists() and path.read_bytes()==data: return
    temp=path.with_name(path.name+".writing"); temp.write_bytes(data); temp.replace(path)


def retain_capture(meta,out,source_dir=None):
    out=Path(out); source=Path(meta.get("source_trajectory_path",meta["trajectory_file"]))
    if source_dir is not None and (Path(source_dir)/"trajectory.json").is_file():
        source=Path(source_dir)/"trajectory.json"
    elif not source.is_file() and (out/"trajectory.json").is_file():
        source=out/"trajectory.json"
    elif not source.is_absolute(): source=out/source
    raw=source.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=meta["trajectory_sha256"]: raise ValueError("Trajectory identity changed")
    trajectory=json.loads(raw); meta=dict(meta)
    meta["planned_points"]=trajectory["planned_points"]; meta["source_trajectory_path"]=str(source)
    meta["trajectory_file"]="trajectory.json"; _put(out/"trajectory.json",raw)
    record=Path(trajectory["source_record"])
    if not record.is_absolute(): record=source.parent/record
    data=record.read_bytes()
    if hashlib.sha256(data).hexdigest()!=meta["source_record_sha256"]: raise ValueError("Source record identity changed")
    _put(out/"source-record.jsonl",data); meta["source_record"]="source-record.jsonl"
    _put(out/"capture.json",json.dumps(meta,indent=2).encode())
    return meta
