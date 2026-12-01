"""Derive a stricter surface revision without rerunning capture or SfM."""
import argparse,hashlib,json,os,time
from pathlib import Path
import numpy as np
from surface import build_surface
from reconstruct import write_ply
from footprint import footprint,coverage
from provenance import retain_capture

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def revise(source,out,result_id):
    source=Path(source); out=Path(out)
    if out.exists() and any(out.iterdir()): raise ValueError("Revision output must be new")
    out.mkdir(parents=True,exist_ok=True); started=time.time()
    for name in ("images","capture.json","ground_truth.npz","scene_truth.json","dense_observations.npz","sparse.ply","reconstruction.json"):
        src=source/name
        if src.is_dir():
            (out/name).mkdir(exist_ok=True)
            for p in src.iterdir():
                if p.is_file(): os.link(p,out/name/p.name)
        else: os.link(src,out/name)
    data=np.load(out/"dense_observations.npz")
    vertices,colors,faces,support=build_surface(data["points"],data["colors"],data["pair_ids"])
    model=json.loads((source/"model.json").read_text())
    model.update(vertices=np.round(vertices,4).tolist(),colors=colors.tolist(),faces=faces.tolist(),
        bounds=np.round([vertices.min(0),vertices.max(0)],4).tolist(),support_pair_count=support.tolist(),
        result_id=result_id)
    (out/"model.json").write_text(json.dumps(model,separators=(",",":")))
    write_ply(out/"model.ply",vertices,colors)
    with open(out/"model.obj","w") as f:
        f.write("# Image-derived civilian survey surface, east north up metres\n")
        for p,c in zip(vertices,colors): f.write("v %.5f %.5f %.5f %.4f %.4f %.4f\n"%(*p,*(c/255)))
        for face in faces: f.write("f %d %d %d\n"%tuple(face+1))
    meta=retain_capture(json.loads((out/"capture.json").read_text()),out,source_dir=source); roi=footprint(meta); pct,inside,coverage_details=coverage(vertices,roi)
    manifest=json.loads((source/"manifest.json").read_text())
    manifest.update(status="reconstructed",result_id=result_id,survey_roi=roi,coverage=coverage_details,
        method="Image-only COLMAP SfM; calibrated SGBM stereo; >=2 distinct stereo-pair IDs among retained observations of every surface cell after robust height filtering; held-out camera georeferencing",
        predecessor_result={"directory":str(source),"manifest_sha256":sha(source/"manifest.json"),
            "model_sha256":sha(source/"model.json"),"removed_vertices":len(json.loads((source/"model.json").read_text())["vertices"])-len(vertices)},
        refinement={"seconds":round(time.time()-started,2),"reran_capture":False,"reran_render":False,"reran_sfm":False,
            "used_retained_dense_observations_sha256":sha(out/"dense_observations.npz")})
    manifest["artifacts"].update(trajectory="trajectory.json",source_record="source-record.jsonl")
    manifest["counts"].update(mesh_vertices=len(vertices),mesh_faces=len(faces),min_retained_pair_support=int(support.min()))
    manifest["metrics"]["survey_coverage_pct"]=pct
    manifest["support"]={"minimum_pairs":int(support.min()),"maximum_pairs":int(support.max()),"verified_vertices":len(support),
        "model_field":"support_pair_count","criterion":"distinct stereo-pair IDs retained after robust height filter"}
    manifest.pop("acceptance",None); manifest.pop("hashes",None)
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2))
    print(json.dumps({"result_id":result_id,"vertices":len(vertices),"faces":len(faces),"min_support":int(support.min()),"out":str(out)},indent=2))


if __name__=="__main__":
    a=argparse.ArgumentParser(); a.add_argument("--source",required=True); a.add_argument("--out",required=True); a.add_argument("--result-id",required=True)
    v=a.parse_args(); revise(v.source,v.out,v.result_id)
