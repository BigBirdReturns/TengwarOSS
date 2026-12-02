"""Build a portable civilian survey workspace from completed reconstruction results."""
import argparse, base64, hashlib, json, mimetypes, os, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def flatten(value,prefix=""):
    out={}
    if isinstance(value,dict):
        for k,v in value.items():
            key=prefix+"."+k if prefix else k
            if isinstance(v,dict): out.update(flatten(v,key))
            else: out[key]=v
    return out

def normal_info(model,manifest):
    f=flatten(manifest)
    def pick(*keys):
        for key in keys:
            if key in f and f[key] is not None:return f[key]
        return None
    # Do not relabel camera-alignment residuals as reconstruction-surface error.
    err=pick("metrics.surface_error_median_m","evaluation.surface_error_median_m","evaluation.surface_median_m","evaluation.surface_height_mae_m","evaluation.height_mae_m","metrics.surface_mae_m","surface_error_median_m")
    label="Median vertical error"
    if not any(k in f for k in ["metrics.surface_error_median_m","evaluation.surface_error_median_m","evaluation.surface_median_m"]) and any(k in f for k in ["evaluation.surface_height_mae_m","evaluation.height_mae_m","metrics.surface_mae_m"]):label="Mean vertical error"
    quality=[]
    for label_,keys in [
        ("Registered images",["counts.registered_cameras","reconstruction.registered_images","sfm.registered_images","metrics.registered_images"]),
        ("Dense observations",["counts.dense_points"]),
        ("Reprojection error (px)",["metrics.reprojection_error_px","reconstruction.mean_reprojection_error","sfm.mean_reprojection_error"]),
        ("Held-out camera RMS (m)",["metrics.camera_holdout_rmse_m","alignment.rmse_m","georeference.camera_rmse_m","metrics.camera_alignment_rmse_m"]),
        ("95th percentile vertical error (m)",["metrics.surface_error_p95_m"]),
        ("Surface height range",["evaluation.height_range_m"]),
        ("1 m footprint cells occupied (%)",["metrics.survey_coverage_pct"]),
    ]:
        value=pick(*keys)
        if value is not None:quality.append(label_+": "+(f"{value:.3g}" if isinstance(value,(int,float)) else str(value)))
    # A result from real photographs says so, and carries its own headline measurement and notes (real_photos.py).
    real=manifest.get("simulation") is False
    headline=manifest.get("headline") or {}
    if real:
        err=headline.get("value_m");label=headline.get("label") or "Height check"
        quality=[q for q in quality if not q.startswith("Held-out camera")]+list(manifest.get("quality_notes") or [])
    return {
        "name":"Real drone photographs · image-derived surface" if real else "Simulated site survey · image-derived surface",
        "capture_label":"REAL DRONE PHOTOGRAPHS" if real else "SIMULATED CAMERA CAPTURE",
        "site_word":"Site at " if real else "Simulated site at ",
        "survey_id":pick("survey_id","id") or "",
        "result_id":pick("result_id") or "",
        "method":pick("method.description","reconstruction.method","method") or model.get("source") or "Image matching reconstructs the surface; camera positions georeference it.",
        "error_m":err,"error_label":label,"quality":"\n".join(quality)+"\n\nSurface mesh: visible height field. Hidden surfaces and interiors are absent.",
        "source_record_sha256":pick("source_record_sha256","input.source_record_sha256","provenance.source_record_sha256") or ""
    }


def atomic_text(path, text):
    path=Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=path.parent,prefix=path.name+".",suffix=".tmp",delete=False) as staged:
        staged.write(text); temporary=staged.name
    os.replace(temporary,path)

def make_layer(result, manifest_override=None, basemap=None, map_bounds=None, map_crs=None):
    result=Path(result).resolve()
    model_path=result/"model.json"
    manifest_path=Path(manifest_override).resolve() if manifest_override else result/"manifest.json"
    model_text=model_path.read_bytes().decode("utf-8")
    manifest_text=manifest_path.read_bytes().decode("utf-8")
    model=json.loads(model_text); manifest=json.loads(manifest_text)
    if manifest.get("status")!="complete":
        raise ValueError("Only a completed, evaluated static survey can be opened")
    if model.get("schema")!="survey3d-model-v1":
        raise ValueError("Unknown survey model schema")
    expected=manifest.get("hashes",{}).get("model.json")
    if expected and expected!=digest(model_path):
        raise ValueError("Model bytes differ from the completed manifest")
    if not model.get("vertices") or not model.get("cameras"):
        raise ValueError("A completed survey needs geometry and source cameras")
    counts=manifest.get("counts",{})
    for key,actual in [("images",len(model["cameras"])),("mesh_vertices",len(model["vertices"])),("mesh_faces",len(model.get("faces",[])))]:
        if key in counts and counts[key]!=actual:
            raise ValueError("Manifest "+key+" differs from model")
    for point in model["vertices"]:
        if len(point)!=3:raise ValueError("A vertex needs east, north, up")
    upstream_manifest_sha256=hashlib.sha256(manifest_text.encode()).hexdigest()
    dataset_manifest_sha256=digest(result/"manifest.json")
    removed=[]
    for path in [("photo_set","folder"),("lidar_check","lidar","raster"),("lidar_report","source","raster"),("predecessor_result","directory")]:
        parent=manifest
        for key in path[:-1]:parent=parent.get(key,{}) if isinstance(parent,dict) else {}
        if isinstance(parent,dict) and path[-1] in parent:
            del parent[path[-1]];removed.append(".".join(path))
    manifest.setdefault("hashes",{})["model.json"]=hashlib.sha256(model_text.encode()).hexdigest()
    manifest["workspace_export"]={"schema":"survey-workspace-provenance-v1","upstream_manifest_sha256":upstream_manifest_sha256,
        "dataset_manifest_sha256":dataset_manifest_sha256,"removed_host_path_fields":removed,"geometry_changed":False,
        "note":"Portable reporting manifest. Its byte hash differs from the upstream manifest; model and image bytes are unchanged."}
    manifest_text=json.dumps(manifest,separators=(",",":"),ensure_ascii=False)
    images={}; image_hashes={}
    for camera in model["cameras"]:
        rel=camera["image"]; path=(result/rel).resolve()
        if result not in path.parents:raise ValueError("Image path leaves result directory")
        if not path.is_file():raise FileNotFoundError(path)
        mime=mimetypes.guess_type(path.name)[0]
        if mime not in ("image/jpeg","image/png","image/webp"):raise ValueError("Unsupported preview image type")
        raw=path.read_bytes()
        images[rel]="data:"+mime+";base64,"+base64.b64encode(raw).decode()
        image_hashes[rel]=hashlib.sha256(raw).hexdigest()
    view_info=normal_info(model,manifest)
    evaluation_path=result/"evaluation.json"
    if evaluation_path.exists():
        evaluation=json.loads(evaluation_path.read_text())
        maximum=evaluation.get("survey_surface",{}).get("max_m")
        if maximum is not None:view_info["quality"]+=f"\nMaximum vertical error: {maximum:.2f} m (building-edge outliers)."
    basemap_data=None
    if basemap:
        if not map_bounds or not map_crs:raise ValueError("Basemap requires four map bounds and a CRS")
        from pyproj import Transformer
        transform=Transformer.from_crs("EPSG:4326",map_crs,always_xy=True)
        east,north=transform.transform(model["origin"]["lon"],model["origin"]["lat"])
        l,b,r,t=map(float,map_bounds.split(","))
        basemap_data={"url":"data:image/jpeg;base64,"+base64.b64encode(Path(basemap).read_bytes()).decode(),"bounds":[l-east,b-north,r-east,t-north],
                      "context":"Geographic locator only; it is not a reconstruction input."}
    manifest["workspace_export"]["preview_sha256"]=image_hashes
    manifest["workspace_export"]["viewer_info"]=view_info
    if basemap_data:
        manifest["workspace_export"]["basemap_image_sha256"]=hashlib.sha256(basemap_data["url"].encode()).hexdigest()
        manifest["workspace_export"]["basemap_bounds"]=basemap_data["bounds"]
        manifest["workspace_export"]["basemap_context"]=basemap_data["context"]
    manifest_text=json.dumps(manifest,separators=(",",":"),ensure_ascii=False)
    source={
        "result_id":manifest.get("result_id") or manifest.get("survey_id") or model.get("result_id") or "survey",
        "model_sha256":hashlib.sha256(model_text.encode()).hexdigest(),
        "manifest_sha256":hashlib.sha256(manifest_text.encode()).hexdigest(),
        "upstream_manifest_sha256":upstream_manifest_sha256,"dataset_manifest_sha256":dataset_manifest_sha256,
        "image_sha256":image_hashes,"origin":model["origin"],"simulation":manifest.get("simulation"),
    }
    source["id"]=source["model_sha256"]+"."+source["manifest_sha256"]
    data={"schema":"survey-layer-v1","source":source,"model_text":model_text,"manifest_text":manifest_text,"images":images,"info":view_info}
    if basemap_data:data["basemap"]=basemap_data
    return data


def render_project(project, output, project_output=None):
    """Rebuild a verified portable project with the current application code."""
    from serve_workspace import validate_project
    validate_project(project)
    output=Path(output).resolve()
    template=(HERE/"viewer.html").read_text().replace("__WORKSPACE_JS__",(HERE/"workspace.js").read_text())
    video_capture=HERE/"video_capture.js"
    template=template.replace("__VIDEO_CAPTURE_JS__",video_capture.read_text() if video_capture.exists() else "")
    live_view=HERE/"live_view.js"
    template=template.replace("__LIVE_VIEW_JS__",live_view.read_text() if live_view.exists() else "")
    three=HERE/"vendor/three.module.min.js"
    module_url="data:text/javascript;base64,"+base64.b64encode(three.read_bytes()).decode()
    data_json=json.dumps(project,separators=(",",":"),ensure_ascii=False)
    text=template.replace("__THREE_DATA_URL__",module_url).replace("__DATA_JSON__",data_json.replace("<","\\u003c"))
    text=text.replace("</head>","<!-- Bundled Three.js 0.160.1 licence\n"+(HERE/"vendor/THREE-LICENSE.txt").read_text().replace("--","- -")+"\n-->\n</head>",1)
    atomic_text(output,text)
    project_path=Path(project_output) if project_output else output.with_suffix(".project.json")
    atomic_text(project_path,data_json)
    first=project["layers"][0]; model=json.loads(first["model_text"])
    receipt={"schema":"survey-view-build-v3","output":output.name,"output_sha256":digest(output),"output_bytes":output.stat().st_size,
             "project":project_path.name,"project_sha256":digest(project_path),
             "model_sha256":first["source"]["model_sha256"],"manifest_sha256":first["source"]["manifest_sha256"],
             "vertices":len(model["vertices"]),"faces":len(model.get("faces",[])),"photographs":len(first["images"]),
             "layers":[{"id":x["source"]["id"],"result_id":x["source"]["result_id"],"model_sha256":x["source"]["model_sha256"],"manifest_sha256":x["source"]["manifest_sha256"]} for x in project["layers"]],
             "three_version":"0.160.1","three_sha256":digest(three),"offline":True,
             "live_service":"Optional Python service shares simulated inspection state and frames.",
             "xr":"Standard immersive-vr WebXR path; qualification states the tested emulator."}
    atomic_text(output.with_suffix(".build.json"),json.dumps(receipt,indent=2))
    return receipt

def build(result,output,basemap=None,map_bounds=None,map_crs=None,layers=(),manifest_override=None,project_output=None,layer_output=None):
    first=make_layer(result,manifest_override,basemap,map_bounds,map_crs)
    bundles=[first]+[make_layer(path) for path in layers]
    if len({layer["source"]["id"] for layer in bundles})!=len(bundles):
        raise ValueError("Duplicate survey layer")
    project={"schema":"survey-workspace-v1","project_id":hashlib.sha256(("survey:"+first["source"]["id"]).encode()).hexdigest()[:24],
             "name":"Civilian inspection workspace","version":0,"layers":bundles,"annotations":[]}
    if layer_output:
        atomic_text(layer_output,json.dumps(first,separators=(",",":"),ensure_ascii=False))
    return render_project(project,output,project_output)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    source=p.add_mutually_exclusive_group(required=True)
    source.add_argument("--result");source.add_argument("--project",help="Rebuild an existing exported project with current UI code")
    p.add_argument("--output");p.add_argument("--layer",action="append",default=[])
    p.add_argument("--manifest",help="Reporting-only manifest override; model hashes must still match")
    p.add_argument("--project-output");p.add_argument("--layer-output")
    p.add_argument("--basemap");p.add_argument("--map-bounds");p.add_argument("--map-crs")
    a=p.parse_args()
    if a.project:
        if not a.output:p.error("--project requires --output")
        project=json.loads(Path(a.project).read_text(encoding="utf-8"))
        project["layers"].extend(make_layer(path) for path in a.layer)
        result=render_project(project,a.output,a.project_output)
    else:
        result=build(a.result,a.output or str(Path(a.result)/"index.html"),a.basemap,a.map_bounds,a.map_crs,a.layer,a.manifest,a.project_output,a.layer_output)
    print(json.dumps(result,indent=2))
