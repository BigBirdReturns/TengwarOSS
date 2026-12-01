"""Image-only structure-from-motion and dense stereo reconstruction.

Inputs used to solve geometry: JPEG photographs and calibrated intrinsics.
Camera station coordinates enter only after SfM, to align scale/origin; one
fifth are held out of that fit. This module never reads renderer truth.
"""
import argparse, hashlib, json, math, time
from pathlib import Path
import cv2
import numpy as np
import pycolmap
from surface import build_surface
from footprint import footprint, coverage


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def similarity(source, target):
    a=np.asarray(source); b=np.asarray(target); am=a.mean(0); bm=b.mean(0)
    A=a-am; B=b-bm
    u,s,vt=np.linalg.svd(B.T@A/len(a)); diag=np.eye(3); diag[2,2]=np.sign(np.linalg.det(u@vt))
    rot=u@diag@vt; scale=float(np.sum(s*np.diag(diag))/np.mean(np.sum(A*A,axis=1)))
    shift=bm-scale*rot@am
    return scale,rot,shift


def transform(points, sim):
    scale,rot,shift=sim
    return np.asarray(points)@rot.T*scale+shift


def pose(image):
    p=image.cam_from_world()
    return np.asarray(p.rotation.matrix()),np.asarray(p.translation)


def dense_pair(im1,im2,K1,K2,R1,t1,R2,t2,median_depth):
    """Return triangulated world points/color from a matched rectified pair."""
    rel=R2@R1.T; trans=t2-rel@t1
    # SGBM works horizontally. Rotate the optical coordinates for north/south baselines.
    if abs(trans[1])>abs(trans[0]):
        U=np.array([[0.,-1.,0.],[1.,0.,0.],[0.,0.,1.]])
        h,w=im1.shape[:2]
        im1=cv2.rotate(im1,cv2.ROTATE_90_CLOCKWISE); im2=cv2.rotate(im2,cv2.ROTATE_90_CLOCKWISE)
        K1=K1.copy(); K2=K2.copy()
        for K in (K1,K2):
            fx,fy,cx,cy=K[0,0],K[1,1],K[0,2],K[1,2]
            K[0,0],K[1,1],K[0,2],K[1,2]=fy,fx,h-1-cy,cx
        R1,t1=U@R1,U@t1; R2,t2=U@R2,U@t2
        rel=R2@R1.T; trans=t2-rel@t1
    if trans[0]>0:
        im1,im2=im2,im1; K1,K2=K2,K1; R1,R2=R2,R1; t1,t2=t2,t1
        rel=R2@R1.T; trans=t2-rel@t1
    h,w=im1.shape[:2]
    A,B,P1,P2,Q,roi1,roi2=cv2.stereoRectify(K1,None,K2,None,(w,h),rel,trans,flags=cv2.CALIB_ZERO_DISPARITY,alpha=0)
    m1x,m1y=cv2.initUndistortRectifyMap(K1,None,A,P1,(w,h),cv2.CV_32FC1)
    m2x,m2y=cv2.initUndistortRectifyMap(K2,None,B,P2,(w,h),cv2.CV_32FC1)
    a=cv2.remap(im1,m1x,m1y,cv2.INTER_LINEAR); b=cv2.remap(im2,m2x,m2y,cv2.INTER_LINEAR)
    d0=abs(P2[0,3])/max(median_depth,1.e-6)
    low=max(0,int(d0*.4//16)*16); nd=max(64,int(math.ceil((d0*1.65-low)/16))*16); nd=min(nd,256)
    if low+nd>=w-32: return np.empty((0,3)),np.empty((0,3)),{"status":"insufficient overlap"}
    sgbm=cv2.StereoSGBM_create(minDisparity=low,numDisparities=nd,blockSize=5,P1=8*25,P2=32*25,
        disp12MaxDiff=1,uniquenessRatio=12,speckleWindowSize=100,speckleRange=2,mode=cv2.STEREO_SGBM_MODE_SGBM_3WAY)
    disp=sgbm.compute(cv2.cvtColor(a,cv2.COLOR_BGR2GRAY),cv2.cvtColor(b,cv2.COLOR_BGR2GRAY)).astype(np.float32)/16
    med=cv2.medianBlur(disp,5)
    ok=(disp>low)&(disp<low+nd-1)&(np.abs(disp-med)<.8)
    grid=np.zeros((h,w),bool); grid[4:-4:3,4:-4:3]=True; ok&=grid
    pts=cv2.reprojectImageTo3D(disp,Q)[ok]; color=cv2.cvtColor(a,cv2.COLOR_BGR2RGB)[ok]
    good=np.isfinite(pts).all(1)&(pts[:,2]>median_depth*.4)&(pts[:,2]<median_depth*1.7)
    pts=pts[good]; color=color[good]
    cam=pts@A   # inverse rectification, row-vector convention
    world=(cam-t1)@R1
    return world,color,{"status":"complete","points":len(world),"disparity_range":[low,low+nd],"expected_disparity":round(float(d0),2)}


def write_ply(path, points, colors):
    with open(path,"w") as f:
        f.write("ply\nformat ascii 1.0\nelement vertex %d\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"%len(points))
        for p,c in zip(points,colors): f.write("%.5f %.5f %.5f %d %d %d\n"%(*p,*c))


def reconstruct(out, threads=4):
    started=time.time(); out=Path(out); meta=json.loads((out/"capture.json").read_text()); sensor=meta["sensor"]
    cv2.setNumThreads(threads); K=np.array(sensor["K"]); images=out/"images"; db=out/"database.db"; sparse=out/"sparse"; sparse.mkdir(exist_ok=True)
    expected={f["image"]:f for f in meta["frames"]}
    # Immutable image identity check before running geometry.
    for name,f in expected.items():
        if sha(images/name)!=f["sha256"]: raise ValueError("image changed: "+name)
    pycolmap.extract_features(str(db),str(images),camera_mode=pycolmap.CameraMode.SINGLE,camera_model="PINHOLE",
        reader_options={"camera_params":",".join(str(x) for x in [K[0,0],K[1,1],K[0,2],K[1,2]])},
        extraction_options={"num_threads":threads,"max_image_size":sensor["width"],"sift":{"max_num_features":5000}},
        device=pycolmap.Device.cpu)
    pycolmap.match_exhaustive(str(db),matching_options={"num_threads":threads},device=pycolmap.Device.cpu)
    models=pycolmap.incremental_mapping(str(db),str(images),str(sparse),
        options={"num_threads":threads,"random_seed":712,"multiple_models":False,"min_model_size":8,
                 "ba_refine_focal_length":False,"ba_refine_principal_point":False,"ba_refine_extra_params":False,
                 "ba_global_max_num_iterations":35,"max_runtime_seconds":420,
                 "mapper":{"init_min_tri_angle":8,"abs_pose_refine_focal_length":False,"abs_pose_refine_extra_params":False,"num_threads":threads}})
    if not models: raise RuntimeError("COLMAP did not reconstruct an image-connected model")
    rec=max(models.values(),key=lambda r:r.num_reg_images()); (out/"colmap").mkdir(exist_ok=True); rec.write(str(out/"colmap"))
    registered=sorted([im for im in rec.images.values() if im.has_pose],key=lambda x:x.name)
    if len(registered)<max(12,len(expected)*.8): raise RuntimeError("Fewer than 80 percent of cameras registered")
    cams=np.array([im.projection_center() for im in registered])
    stations=np.array([expected[im.name]["center"] for im in registered])
    hold=np.arange(len(cams))%5==0; sim=similarity(cams[~hold],stations[~hold])
    residual=np.linalg.norm(transform(cams,sim)-stations,axis=1)
    pts=np.array([p.xyz for p in rec.points3D.values() if p.error<2.5 and p.track.length()>=3])
    rgb=np.array([p.color for p in rec.points3D.values() if p.error<2.5 and p.track.length()>=3])
    world=transform(pts,sim); write_ply(out/"sparse.ply",world,rgb)
    print("SFM",len(registered),len(world),"holdout RMSE",float(np.sqrt(np.mean(residual[hold]**2))),flush=True)
    camera_results=[]
    for im,xyz,er in zip(registered,transform(cams,sim),residual):
        f=expected[im.name]
        camera_results.append({"image":"images/"+im.name,"t":f["t"],"x":round(float(xyz[0]),5),"y":round(float(xyz[1]),5),"z":round(float(xyz[2]),5),
            "lat":f["lat"],"lon":f["lon"],"rel_alt":f["rel_alt"],"station_residual_m":round(float(er),5)})
    dense=[]; colors=[]; labels=[]; pair_stats=[]; raw_images={}
    # The station coordinates schedule overlap pairs; their camera poses come from image SfM.
    for i in range(len(registered)-1):
        a=registered[i]; j=i+1; b=registered[j]
        baseline=np.linalg.norm(stations[j]-stations[i])
        if baseline<3 or baseline>14: continue
        for im in (a,b):
            if im.name not in raw_images: raw_images[im.name]=cv2.imread(str(images/im.name))
        R1,t1=pose(a); R2,t2=pose(b)
        z=(pts@R1.T+t1)[:,2]; depth=float(np.median(z[z>0]))
        d,c,stat=dense_pair(raw_images[a.name],raw_images[b.name],rec.cameras[a.camera_id].calibration_matrix(),
                          rec.cameras[b.camera_id].calibration_matrix(),R1,t1,R2,t2,depth)
        d=transform(d,sim)
        # Reject stereo points outside the image-derived sparse envelope.
        lo=np.percentile(world,1,axis=0)-[8,8,1.5]; hi=np.percentile(world,99,axis=0)+[8,8,1.5]
        good=np.isfinite(d).all(1)&(d>=lo).all(1)&(d<=hi).all(1)
        d,c=d[good],c[good]
        dense.append(d); colors.append(c); labels.append(np.full(len(d),i,dtype=np.int32))
        pair_stats.append({"first":a.name,"second":b.name,"baseline_m":round(float(baseline),3),**stat,"retained":len(d)})
        print("stereo",i,len(d),flush=True)
        if i>2: raw_images.pop(registered[i-2].name,None)
    if not dense or sum(len(x) for x in dense)<3000: raise RuntimeError("Dense stereo produced too few points")
    dense=np.concatenate(dense); colors=np.concatenate(colors); labels=np.concatenate(labels)
    np.savez_compressed(out/"dense_observations.npz",points=dense,colors=colors,pair_ids=labels)
    # Shared postprocess verifies support after robust filtering.
    cell=.45; surface,surf_color,tri,support=build_surface(dense,colors,labels,cell)
    write_ply(out/"model.ply",surface,surf_color)
    with open(out/"model.obj","w") as f:
        f.write("# Image-derived civilian survey surface, east north up metres\n")
        for p,c in zip(surface,surf_color): f.write("v %.5f %.5f %.5f %.4f %.4f %.4f\n"%(*p,*(c/255)))
        for face in tri: f.write("f %d %d %d\n"%tuple(face+1))
    origin=meta["origin"]
    if "hae" not in origin: origin={**origin,"hae":None}
    model={"schema":"survey3d-model-v1","origin":origin,"axes":"east,north,up metres","source":"COLMAP SIFT/SfM + rectified multi-view OpenCV SGBM; heightfield mesh from image-derived dense cloud",
           "vertices":np.round(surface,4).tolist(),"colors":surf_color.tolist(),"faces":tri.tolist(),"cameras":camera_results,
           "bounds":np.round([surface.min(0),surface.max(0)],4).tolist(),"cell_size_m":cell,"support_pair_count":support.tolist()}
    (out/"model.json").write_text(json.dumps(model,separators=(",",":")))
    sparse_details={"summary":rec.summary(),"alignment":{"scale":sim[0],"rotation":sim[1].tolist(),"translation":sim[2].tolist(),
        "fit_camera_count":int((~hold).sum()),"holdout_camera_count":int(hold.sum()),"holdout_names":[im.name for im,h in zip(registered,hold) if h]},
        "pair_statistics":pair_stats}
    (out/"reconstruction.json").write_text(json.dumps(sparse_details,indent=2))
    roi=footprint(meta)
    coverage_pct,in_roi,coverage_details=coverage(surface,roi)
    manifest={"schema":"survey3d-result-v1","survey_id":meta["survey_id"],"simulation":True,"status":"reconstructed",
       "origin":origin,"survey_roi":roi,"coverage":coverage_details,"counts":{"images":len(expected),"registered_cameras":len(registered),"sparse_points":len(world),
        "dense_points":len(dense),"mesh_vertices":len(surface),"mesh_faces":len(tri),"stereo_pairs":len(pair_stats),"min_retained_pair_support":int(support.min())},
       "metrics":{"reprojection_error_px":float(rec.compute_mean_reprojection_error()),
        "camera_holdout_rmse_m":float(np.sqrt(np.mean(residual[hold]**2))),"survey_coverage_pct":coverage_pct},
       "source_record":meta.get("source_record"),"source_record_sha256":meta.get("source_record_sha256"),
       "trajectory_sha256":meta["trajectory_sha256"],"method":"Image-only COLMAP SfM; calibrated SGBM stereo; >=2 distinct stereo-pair IDs after robust height filtering per surface cell; held-out camera georeferencing",
       "geometry_inputs":["images/*.jpg","capture.json sensor intrinsics"],"georeferencing_input":"recorded simulated camera centers after image-only SfM",
       "ground_truth_used_by_reconstruction":False,
       "limitations":["Synthetic ray-traced photographs of a small static civilian site","Known calibrated ideal pinhole lens and stabilized nadir gimbal",
           "Dense 3D cloud converted to a 2.5D surface mesh; hidden surfaces and interiors absent","Simulation validation is not real-camera accuracy"],
       "software":{"pycolmap":pycolmap.__version__,"opencv":cv2.__version__,"numpy":np.__version__,"backend":"CPU","threads":threads},
       "artifacts":{"model":"model.json","point_cloud":"model.ply","mesh":"model.obj","images":"images/","capture":"capture.json",
        "reconstruction":"reconstruction.json","sparse_cloud":"sparse.ply","trajectory":"trajectory.json","source_record":"source-record.jsonl"},
       "reconstruction_seconds":round(time.time()-started,2)}
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2))
    print(json.dumps(manifest),flush=True)


if __name__=="__main__":
    a=argparse.ArgumentParser(); a.add_argument("--out",required=True); a.add_argument("--threads",type=int,default=4)
    v=a.parse_args(); reconstruct(v.out,v.threads)
