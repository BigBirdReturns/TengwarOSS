"""Characterize evaluated edge outliers without changing accepted model/manifest."""
import argparse,json
from pathlib import Path
import numpy as np
import trimesh
from trimesh.ray.ray_pyembree import RayMeshIntersector
from footprint import footprint,coverage


def run(out):
    out=Path(out); model=json.loads((out/"model.json").read_text()); cap=json.loads((out/"capture.json").read_text())
    p=np.array(model["vertices"]); spec=footprint(cap); _,inside,_=coverage(p,spec); p=p[inside]
    t=np.load(out/"ground_truth.npz"); mesh=trimesh.Trimesh(vertices=t["vertices"],faces=t["faces"],process=False)
    origins=p.copy(); origins[:,2]=float(mesh.vertices[:,2].max()+30); rays=np.zeros_like(origins); rays[:,2]=-1
    loc,ix,tri=RayMeshIntersector(mesh).intersects_location(origins,rays,multiple_hits=False)
    p=p[ix]; e=np.abs(p[:,2]-loc[:,2])
    buildings=json.loads((out/"scene_truth.json").read_text())["buildings"]
    edge=np.full(len(p),np.inf)
    for b in buildings:
        c=np.array(b["center"]); half=np.array(b["size"])/2; d=np.abs(p[:,:2]-c)-half
        outside=np.maximum(d,0); dist=np.linalg.norm(outside,axis=1)
        interior=(d<=0).all(1); dist[interior]=np.min(-d[interior],axis=1)
        edge=np.minimum(edge,dist)
    worst=np.argsort(e)[-20:][::-1]
    report={"survey_vertices":len(e),"error_definition":"absolute vertical height error against withheld top surface",
        "vertices_over_0_5m":int((e>.5).sum()),"vertices_over_1m":int((e>1).sum()),
        "percent_over_0_5m":float((e>.5).mean()*100),"percent_over_1m":float((e>1).mean()*100),
        "over_0_5m_within_0_5m_of_building_edge":int(((e>.5)&(edge<.5)).sum()),
        "over_1m_within_0_5m_of_building_edge":int(((e>1)&(edge<.5)).sum()),
        "worst":[{"enu_m":p[i].tolist(),"true_top_z_m":float(loc[i,2]),"vertical_error_m":float(e[i]),"distance_to_building_edge_m":float(edge[i])} for i in worst],
        "accepted_geometry_changed":False}
    (out/"tail-analysis.json").write_text(json.dumps(report,indent=2)); print(json.dumps(report,indent=2))


if __name__=="__main__":
    a=argparse.ArgumentParser(); a.add_argument("--out",required=True); v=a.parse_args(); run(v.out)
