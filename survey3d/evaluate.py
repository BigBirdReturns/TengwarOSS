"""Independent surface evaluation against renderer truth, after reconstruction."""
import argparse, hashlib, json
from pathlib import Path
import numpy as np
import trimesh
from trimesh.ray.ray_pyembree import RayMeshIntersector
from footprint import footprint, coverage


def evaluate(out):
    out=Path(out); model=json.loads((out/"model.json").read_text()); manifest=json.loads((out/"manifest.json").read_text())
    truth=np.load(out/"ground_truth.npz")
    mesh=trimesh.Trimesh(vertices=truth["vertices"],faces=truth["faces"],process=False)
    ray=RayMeshIntersector(mesh); p=np.array(model["vertices"])
    origins=p.copy(); origins[:,2]=float(mesh.vertices[:,2].max()+30)
    dirs=np.zeros_like(origins); dirs[:,2]=-1
    loc,indices,tri=ray.intersects_location(origins,dirs,multiple_hits=False)
    err=np.abs(p[indices,2]-loc[:,2])
    capture=json.loads((out/"capture.json").read_text()); roi_spec=footprint(capture)
    coverage_pct,roi,coverage_details=coverage(p[indices],roi_spec); central=err[roi]
    manifest["survey_roi"]=roi_spec; manifest["coverage"]=coverage_details; manifest["metrics"]["survey_coverage_pct"]=coverage_pct
    manifest["metrics"]["surface_error_definition"]="vertical distance to withheld scene surface at the same east/north coordinate"
    report={"schema":"survey3d-independent-evaluation-v1","method":"Vertical difference between reconstructed surface vertices and nearest downward ray hit on renderer mesh",
        "ground_truth_used_only_after_reconstruction":True,"evaluated_vertices":len(err),"central_survey_vertices":int(roi.sum()),
        "all_surface":{"median_m":float(np.median(err)),"p95_m":float(np.percentile(err,95)),"rmse_m":float(np.sqrt(np.mean(err**2))),"max_m":float(err.max())},
        "survey_surface":{"median_m":float(np.median(central)),"p95_m":float(np.percentile(central,95)),"rmse_m":float(np.sqrt(np.mean(central**2))),"max_m":float(central.max())},
        "truth_sha256":hashlib.sha256((out/"ground_truth.npz").read_bytes()).hexdigest()}
    manifest["metrics"]["surface_error_median_m"]=report["survey_surface"]["median_m"]
    manifest["metrics"]["surface_error_p95_m"]=report["survey_surface"]["p95_m"]
    manifest["metrics"]["surface_error_rmse_m"]=report["survey_surface"]["rmse_m"]
    checks={"two_pairs_retained_every_vertex":len(model.get("support_pair_count",[]))==len(p) and min(model.get("support_pair_count",[0]))>=2,
        "registered_at_least_80pct":manifest["counts"]["registered_cameras"]>=.8*manifest["counts"]["images"],
        "nonflat_surface":float(np.ptp(p[:,2]))>2,"at_least_1000_mesh_vertices":len(p)>=1000,
        "at_least_80pct_survey_coverage":manifest["metrics"]["survey_coverage_pct"]>=80,
        "median_surface_error_under_0_5m":report["survey_surface"]["median_m"]<.5,
        "p95_surface_error_under_1_5m":report["survey_surface"]["p95_m"]<1.5,
        "camera_holdout_rmse_under_0_5m":manifest["metrics"]["camera_holdout_rmse_m"]<.5}
    report["checks"]=checks; report["passed"]=all(checks.values())
    manifest["acceptance"]=checks; manifest["status"]="complete" if report["passed"] else "evaluation_failed"
    manifest["artifacts"]["evaluation"]="evaluation.json"
    manifest["hashes"]={name:hashlib.sha256((out/name).read_bytes()).hexdigest() for name in ("model.json","model.ply","model.obj","capture.json","reconstruction.json")}
    (out/"evaluation.json").write_text(json.dumps(report,indent=2)); (out/"manifest.json").write_text(json.dumps(manifest,indent=2))
    print(json.dumps(report,indent=2),flush=True)
    return report["passed"]


if __name__=="__main__":
    a=argparse.ArgumentParser(); a.add_argument("--out",required=True); v=a.parse_args()
    raise SystemExit(0 if evaluate(v.out) else 2)
