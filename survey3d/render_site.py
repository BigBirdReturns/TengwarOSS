"""Calibrated CPU ray-traced civilian survey photographs.

Ground-truth geometry lives only in this renderer and its evaluation file.
The reconstruction module never imports this module or reads that file.
"""
import argparse, hashlib, json, math, os, time
from pathlib import Path
import cv2
import numpy as np
import trimesh
from trimesh.ray.ray_pyembree import RayMeshIntersector
from provenance import retain_capture

WIDTH, HEIGHT = 800, 600
FOCAL = 580.0
R_CW = np.diag([1., -1., -1.])  # ENU world -> right/down/forward optical frame


def height(x, y):
    return (0.45*np.sin(x/18)*np.cos(y/23)
            + 2.6*np.exp(-((x-19)**2+(y-11)**2)/90)
            + 0.7*np.exp(-((x+32)**2+(y+24)**2)/180))


def scene():
    axis = np.linspace(-75, 75, 301)
    xx, yy = np.meshgrid(axis, axis)
    verts = np.c_[xx.ravel(), yy.ravel(), height(xx, yy).ravel()].tolist()
    n = len(axis)
    ii, jj = np.meshgrid(np.arange(n-1), np.arange(n-1))
    a = (jj*n+ii).ravel(); b=a+1; c=a+n; d=c+1
    faces = np.vstack([np.c_[a,b,d],np.c_[a,d,c]]).tolist()
    mats = [0]*len(faces)
    buildings = []
    for name, x, y, sx, sy, z, material in [
        ("survey workshop",-12,10,16,12,5.5,1),
        ("equipment shed",14,-16,11,8,3.4,2),
        ("concrete platform",-23,-18,10,9,1.1,3),
    ]:
        base=float(height(x,y)); top=base+z; o=len(verts)
        v=[[x-sx/2,y-sy/2,base],[x+sx/2,y-sy/2,base],[x+sx/2,y+sy/2,base],[x-sx/2,y+sy/2,base],
           [x-sx/2,y-sy/2,top],[x+sx/2,y-sy/2,top],[x+sx/2,y+sy/2,top],[x-sx/2,y+sy/2,top]]
        f=[[4,5,6],[4,6,7],[0,1,5],[0,5,4],[1,2,6],[1,6,5],[2,3,7],[2,7,6],[3,0,4],[3,4,7]]
        verts.extend(v); faces.extend([[o+k for k in tri] for tri in f]); mats.extend([material]*2+[4]*8)
        buildings.append(dict(name=name,center=[x,y],size=[sx,sy],base=base,roof_z=top))
    mesh=trimesh.Trimesh(vertices=np.array(verts),faces=np.array(faces),process=False)
    return mesh,np.asarray(mats),buildings


def make_texture(seed, base, n=2048):
    rng=np.random.default_rng(seed)
    fine=rng.normal(0,20,(n,n,1)).astype(np.float32)
    medium=cv2.resize(rng.normal(0,28,(256,256)).astype(np.float32),(n,n),interpolation=cv2.INTER_CUBIC)[...,None]
    broad=cv2.resize(rng.normal(0,14,(40,40)).astype(np.float32),(n,n),interpolation=cv2.INTER_CUBIC)[...,None]
    im=np.clip(np.asarray(base)+fine+medium+broad,0,255).astype(np.uint8)
    for k in range(3500):
        x,y=rng.integers(0,n,2); r=int(rng.integers(2,9))
        col=tuple(int(v) for v in np.clip(np.array(base)+rng.normal(0,40),0,255))
        cv2.circle(im,(int(x),int(y)),r,col,-1,cv2.LINE_AA)
    return im


def textures():
    out=[make_texture(413,(118,135,86)),make_texture(414,(151,110,77)),
         make_texture(415,(93,124,139)),make_texture(416,(162,163,151)),
         make_texture(417,(157,144,122))]
    # Small patches, gravel and paving seams provide image evidence, not hidden fiducials.
    g=out[0]; n=len(g)
    cv2.rectangle(g,(930,0),(1120,n-1),(146,139,119),-1)
    noise=np.random.default_rng(983).normal(0,12,g[:,930:1121].shape)
    g[:,930:1121]=np.clip(g[:,930:1121].astype(float)+noise,0,255)
    for mi in (1,2):
        for x in range(0,n,90): cv2.line(out[mi],(x,0),(x,n-1),(64,68,65),2)
        for y in range(0,n,270): cv2.line(out[mi],(0,y),(n-1,y),(90,88,78),2)
    for x in range(0,n,250): cv2.line(out[3],(x,0),(x,n-1),(105,107,100),3)
    for y in range(0,n,250): cv2.line(out[3],(0,y),(n-1,y),(105,107,100),3)
    return out


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def render(trajectory, out, spacing=6, max_frames=100):
    out=Path(out); out.mkdir(parents=True,exist_ok=True); images=out/"images"; images.mkdir(exist_ok=True)
    tr=json.loads(Path(trajectory).read_text()); origin=tr["origin"]
    frames=[]; last=None
    for f in tr["frames"]:
        x=(f["lon"]-origin["lon"])*111320*math.cos(math.radians(origin["lat"]))
        y=(f["lat"]-origin["lat"])*111320
        c=np.array([x,y,float(f["rel_alt"])])
        if c[2]<15: continue
        if last is not None and np.linalg.norm(c[:2]-last[:2])<spacing: continue
        frames.append({**f,"center":c.tolist()}); last=c
    if len(frames)>max_frames:
        frames=[frames[i] for i in np.linspace(0,len(frames)-1,max_frames).astype(int)]
    if len(frames)<12: raise ValueError("At least 12 separated airborne camera stations are required")
    mesh,mats,buildings=scene(); rays=RayMeshIntersector(mesh); tex=textures()
    np.savez_compressed(out/"ground_truth.npz",vertices=mesh.vertices,faces=mesh.faces)
    (out/"scene_truth.json").write_text(json.dumps({"buildings":buildings,"ground_truth_for":"render and evaluation only"},indent=2))
    uu,vv=np.meshgrid(np.arange(WIDTH)+.5,np.arange(HEIGHT)+.5)
    optical=np.c_[(uu.ravel()-WIDTH/2)/FOCAL,(vv.ravel()-HEIGHT/2)/FOCAL,np.ones(WIDTH*HEIGHT)]
    directions=optical@R_CW
    sunlight=np.array([-.5,-.35,1.]); sunlight/=np.linalg.norm(sunlight)
    camera_meta=[]
    start=time.time()
    for i,f in enumerate(frames):
        C=np.asarray(f["center"]); origins=np.repeat(C[None,:],len(directions),axis=0)
        locations,ray_index,tri_index=rays.intersects_location(origins,directions,multiple_hits=False)
        hitmat=mats[tri_index]; rgb=np.full((len(directions),3),(178,189,200),dtype=np.uint8)
        normals=mesh.face_normals[tri_index]
        for mi in range(len(tex)):
            sel=np.where(hitmat==mi)[0]
            if not len(sel): continue
            pts=locations[sel]; nn=normals[sel]
            if mi==0: tx=(pts[:,0]+75)/150; ty=(pts[:,1]+75)/150
            elif mi==4:
                tx=np.where(np.abs(nn[:,0])>.5,pts[:,1],pts[:,0])/18
                ty=pts[:,2]/12
            else: tx=pts[:,0]/26; ty=pts[:,1]/26
            im=tex[mi]; xx=((tx%1)*(im.shape[1]-1)).astype(np.float32); yy=((ty%1)*(im.shape[0]-1)).astype(np.float32)
            x0=xx.astype(int); y0=yy.astype(int); fx=(xx-x0)[:,None]; fy=(yy-y0)[:,None]
            x1=np.minimum(x0+1,im.shape[1]-1); y1=np.minimum(y0+1,im.shape[0]-1)
            col=im[y0,x0]*(1-fx)*(1-fy)+im[y0,x1]*fx*(1-fy)+im[y1,x0]*(1-fx)*fy+im[y1,x1]*fx*fy
            light=(.65+.35*np.maximum(0,nn@sunlight))[:,None]
            rgb[ray_index[sel]]=np.clip(col*light,0,255).astype(np.uint8)
        # Fixed calibrated lens; noise and JPEG quantization are part of the synthetic camera.
        frame=rgb.reshape(HEIGHT,WIDTH,3); noise=np.random.default_rng(10000+i).normal(0,.5,frame.shape)
        frame=np.clip(frame.astype(float)+noise,0,255).astype(np.uint8)
        name=f"{i:05d}.jpg"; cv2.imwrite(str(images/name),cv2.cvtColor(frame,cv2.COLOR_RGB2BGR),[cv2.IMWRITE_JPEG_QUALITY,94])
        camera_meta.append({**f,"image":name,"sha256":sha(images/name)})
        print(f"render {i+1}/{len(frames)} {name}",flush=True)
    meta={"schema":"survey3d-photographs-v1","survey_id":tr.get("survey_id","survey"),
          "origin":origin,"sensor":{"width":WIDTH,"height":HEIGHT,"K":[[FOCAL,0,WIDTH/2],[0,FOCAL,HEIGHT/2],[0,0,1]],"distortion":[0,0,0,0,0],"gimbal":"stabilized nadir"},
          "frames":camera_meta,"planned_points":tr.get("planned_points"),"trajectory_file":str(trajectory),"trajectory_sha256":sha(trajectory),
          "source_record":tr.get("source_record"),"source_record_sha256":tr.get("source_record_sha256"),
          "simulation":"CPU ray-traced 3D terrain, workshop, shed and concrete platform; no physical camera",
          "render_seconds":round(time.time()-start,2),"ground_truth_sha256":sha(out/"ground_truth.npz")}
    meta=retain_capture(meta,out)
    print(json.dumps({"images":len(frames),"seconds":meta["render_seconds"]}),flush=True)


if __name__=="__main__":
    a=argparse.ArgumentParser(); a.add_argument("--trajectory",required=True); a.add_argument("--out",required=True)
    a.add_argument("--spacing",type=float,default=6); a.add_argument("--max-frames",type=int,default=100)
    v=a.parse_args(); render(v.trajectory,v.out,v.spacing,v.max_frames)
