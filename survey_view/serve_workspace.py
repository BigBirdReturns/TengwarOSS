"""Loopback-only shared state for completed civilian survey workspaces.

The server serves one embedded HTML artifact and static survey bundles. Annotation
writes and imports require the exact current version (If-Match). It persists the
complete project by atomic replacement; a stale write returns HTTP 409.
"""
import argparse, base64, copy, hashlib, json, math, os, re, socket, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

MAX_BODY = 160 * 1024 * 1024
MAX_LAYERS = 8
HEX = re.compile(r"^[a-f0-9]{64}$")

def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def finite(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)

def validate_layer(layer):
    if not isinstance(layer,dict) or layer.get("schema")!="survey-layer-v1":
        raise ValueError("Expected a completed survey-layer-v1 bundle")
    source=layer.get("source",{})
    for field,text_key in [("model_sha256","model_text"),("manifest_sha256","manifest_text")]:
        value=source.get(field,"")
        if not isinstance(layer.get(text_key),str) or not HEX.fullmatch(value) or sha(layer[text_key])!=value:
            raise ValueError("Survey source digest mismatch: "+field)
    identity=source["model_sha256"]+"."+source["manifest_sha256"]
    if source.get("id")!=identity:raise ValueError("Survey identity mismatch")
    model=json.loads(layer["model_text"]); manifest=json.loads(layer["manifest_text"])
    provenance=manifest.get("workspace_export",{})
    if source.get("image_sha256")!=provenance.get("preview_sha256") or layer.get("info")!=provenance.get("viewer_info"):
        raise ValueError("Preview digests or display metadata differ from the bound manifest")
    if source.get("result_id")!=(manifest.get("result_id") or manifest.get("survey_id") or model.get("result_id") or "survey") or source.get("origin")!=model.get("origin") or source.get("simulation")!=manifest.get("simulation"):
        raise ValueError("Source metadata differs from the model/manifest")
    for field in ("upstream_manifest_sha256","dataset_manifest_sha256"):
        if source.get(field)!=provenance.get(field):raise ValueError("Upstream manifest identity mismatch")
    basemap=layer.get("basemap")
    if basemap:
        if sha(basemap.get("url",""))!=provenance.get("basemap_image_sha256") or basemap.get("bounds")!=provenance.get("basemap_bounds") or basemap.get("context")!=provenance.get("basemap_context"):
            raise ValueError("Locator data differs from bound manifest")
    elif provenance.get("basemap_image_sha256"):raise ValueError("Bound locator is absent")
    if model.get("schema")!="survey3d-model-v1" or manifest.get("status")!="complete":
        raise ValueError("Only complete static survey models are accepted")
    expected=manifest.get("hashes",{}).get("model.json")
    if expected and expected!=source["model_sha256"]:raise ValueError("Completed manifest does not bind this model")
    origin=model.get("origin",{})
    if not finite(origin.get("lat")) or not -90<=origin["lat"]<=90 or not finite(origin.get("lon")) or not -180<=origin["lon"]<=180:
        raise ValueError("Survey origin is invalid")
    vertices=model.get("vertices",[]); faces=model.get("faces",[]); cameras=model.get("cameras",[])
    if not 1<=len(vertices)<=1000000 or len(faces)>2000000 or not 1<=len(cameras)<=5000:
        raise ValueError("Survey geometry exceeds workspace bounds or is empty")
    if any(not isinstance(v,list) or len(v)!=3 or any(not finite(n) or abs(n)>1000000 for n in v) for v in vertices):
        raise ValueError("Invalid local survey coordinates")
    if any(not isinstance(f,list) or len(f)!=3 or any(type(i) is not int or not 0<=i<len(vertices) for i in f) for f in faces):
        raise ValueError("Invalid survey triangle")
    for key,actual in [("images",len(cameras)),("mesh_vertices",len(vertices)),("mesh_faces",len(faces))]:
        if key in manifest.get("counts",{}) and manifest["counts"][key]!=actual:raise ValueError("Manifest count mismatch")
    images=layer.get("images",{}); hashes=source.get("image_sha256",{})
    for c in cameras:
        if any(not finite(c.get(k)) for k in ("x","y","z")):raise ValueError("Invalid recorded camera")
        key=c.get("image"); uri=images.get(key,"")
        if not isinstance(uri,str) or not re.match(r"^data:image/(jpeg|png|webp);base64,",uri):
            raise ValueError("Each source camera needs an embedded image preview")
        if not HEX.fullmatch(hashes.get(key,"")):raise ValueError("Missing image digest")
        raw=base64.b64decode(uri.split(",",1)[1],validate=True)
        if hashlib.sha256(raw).hexdigest()!=hashes[key]:raise ValueError("Source image digest mismatch")
    return identity

def validate_annotations(annotations,identities):
    if not isinstance(annotations,list) or len(annotations)>10000:raise ValueError("Invalid annotation list")
    ids=set()
    for a in annotations:
        if not isinstance(a,dict):raise ValueError("Invalid annotation")
        aid=a.get("id","")
        if not isinstance(aid,str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}",aid) or aid in ids:raise ValueError("Invalid or duplicate annotation identity")
        ids.add(aid)
        if a.get("layer_id") not in identities:raise ValueError("Annotation source layer is absent")
        p=a.get("position_enu_m")
        if not isinstance(p,list) or len(p)!=3 or any(not finite(n) or abs(n)>1000000 for n in p):raise ValueError("Invalid annotation position")
        for key,limit in [("label",100),("text",4000),("created_utc",40),("updated_utc",40)]:
            if not isinstance(a.get(key),str) or len(a[key])>limit:raise ValueError("Invalid annotation "+key)
        if not a["label"].strip():raise ValueError("An annotation needs a label")
    return annotations

def validate_project(project):
    if not isinstance(project,dict) or project.get("schema")!="survey-workspace-v1":raise ValueError("Unknown project schema")
    if not isinstance(project.get("project_id"),str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}",project["project_id"]):raise ValueError("Invalid project identity")
    layers=project.get("layers",[])
    if not isinstance(layers,list) or not 1<=len(layers)<=MAX_LAYERS:raise ValueError("A project supports one to eight survey layers")
    ids=[validate_layer(layer) for layer in layers]
    if len(set(ids))!=len(ids):raise ValueError("Duplicate model/manifest identity")
    validate_annotations(project.get("annotations",[]),set(ids))
    if type(project.get("version")) is not int or project["version"]<0:raise ValueError("Invalid project version")
    return project

def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=path.parent,prefix=path.name+".",suffix=".tmp",delete=False) as f:
        json.dump(value,f,ensure_ascii=False,separators=(",",":"));f.flush();os.fsync(f.fileno());temp=f.name
    os.replace(temp,path)

class Workspace:
    def __init__(self,project_path,state_path,html_path):
        self.state_path=Path(state_path).resolve();self.html_path=Path(html_path).resolve()
        if self.state_path.exists():
            raw=self.state_path.read_text(encoding="utf-8")
        elif project_path:
            raw=Path(project_path).read_text(encoding="utf-8")
        else:
            match=re.search(r'<script id="survey-data" type="application/json">(.*?)</script>',self.html_path.read_text(encoding="utf-8"),re.S)
            if not match:raise ValueError("HTML does not contain an embedded survey workspace")
            raw=match.group(1)
        self.project=validate_project(json.loads(raw))
        self.lock=threading.Lock()
        if not self.state_path.exists():atomic_json(self.state_path,self.project)
    def state(self):
        p=self.project
        return {"schema":"survey-workspace-state-v1","project_id":p["project_id"],"name":p.get("name","Survey workspace"),
                "version":p["version"],"layers":[layer["source"] for layer in p["layers"]],"annotations":p["annotations"]}
    def commit(self,project):
        project["version"]=self.project["version"]+1
        atomic_json(self.state_path,project);self.project=project

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=os.name!="nt"
    def server_bind(self):
        if os.name=="nt" and hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()

def handler_for(workspace):
    class Handler(BaseHTTPRequestHandler):
        protocol_version="HTTP/1.1"
        def log_message(self,fmt,*args):
            print(self.log_date_time_string(),fmt%args,flush=True)
        def accepted_host(self):
            return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}"}
        def send_bytes(self,code,data,content_type,etag=None):
            self.send_response(code);self.send_header("Content-Type",content_type);self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer");self.send_header("Cross-Origin-Resource-Policy","same-origin")
            self.send_header("Permissions-Policy","xr-spatial-tracking=(self)")
            if etag is not None:self.send_header("ETag",'"'+str(etag)+'"')
            self.end_headers();self.wfile.write(data)
        def send_json(self,code,value,etag=None):
            self.send_bytes(code,json.dumps(value,separators=(",",":"),ensure_ascii=False).encode(),"application/json; charset=utf-8",etag)
        def do_GET(self):
            if not self.accepted_host():return self.send_json(421,{"error":"Loopback Host required"})
            path=urlsplit(self.path).path
            if path=="/":
                self.send_response(302);self.send_header("Location","/index.html?shared=1");self.send_header("Content-Length","0");self.end_headers();return
            if path=="/index.html":return self.send_bytes(200,workspace.html_path.read_bytes(),"text/html; charset=utf-8")
            if path=="/favicon.ico":return self.send_bytes(204,b"","image/x-icon")
            with workspace.lock:
                if path=="/api/health":return self.send_json(200,{"service":"tengwaross-survey-workspace","project_id":workspace.project["project_id"],"version":workspace.project["version"]})
                if path=="/api/state":return self.send_json(200,workspace.state(),workspace.project["version"])
                if path.startswith("/api/layers/"):
                    identity=path.removeprefix("/api/layers/")
                    for layer in workspace.project["layers"]:
                        if layer["source"]["id"]==identity:return self.send_json(200,layer)
            self.send_json(404,{"error":"No such workspace resource"})
        def write(self):
            if not self.accepted_host():return self.send_json(421,{"error":"Loopback Host required"})
            if self.headers.get("Origin")!="http://"+self.headers.get("Host",""):
                return self.send_json(403,{"error":"Same-origin writes required"})
            if self.headers.get("Content-Type","").split(";",1)[0]!="application/json":
                return self.send_json(415,{"error":"JSON writes required"})
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=MAX_BODY:return self.send_json(413,{"error":"Write exceeds workspace limit"})
                value=json.loads(self.rfile.read(length))
                path=urlsplit(self.path).path
                with workspace.lock:
                    version=workspace.project["version"]
                    if self.headers.get("If-Match")!='"'+str(version)+'"':
                        return self.send_json(409,{"error":"Version conflict. Reload current state before explicitly retrying.","current":workspace.state()},version)
                    if path=="/api/annotations":
                        annotations=validate_annotations(value.get("annotations"),{x["source"]["id"] for x in workspace.project["layers"]})
                        updated={**workspace.project,"annotations":annotations}
                    elif path=="/api/import":
                        bundle=value.get("bundle")
                        if bundle.get("schema")=="survey-layer-v1":
                            validate_layer(bundle);layers=[bundle];annotations=[]
                        else:
                            validate_project(bundle);layers=bundle["layers"];annotations=bundle["annotations"]
                        known={x["source"]["id"]:x for x in workspace.project["layers"]}
                        for x in layers:
                            identity=x["source"]["id"]
                            if identity in known and known[identity]!=x:raise ValueError("Same source identity has a different bundle")
                            known[identity]=x
                        if len(known)>MAX_LAYERS:raise ValueError("A project supports eight layers")
                        notes={a["id"]:a for a in workspace.project["annotations"]}
                        for a in annotations:
                            if a["id"] in notes and notes[a["id"]]!=a:raise ValueError("Imported annotation conflicts with an existing identity")
                            notes[a["id"]]=a
                        updated={**workspace.project,"layers":list(known.values()),"annotations":list(notes.values())}
                    else:return self.send_json(404,{"error":"Unknown write route"})
                    workspace.commit(updated)
                    return self.send_json(200,workspace.state(),workspace.project["version"])
            except (ValueError,KeyError,TypeError,AttributeError,json.JSONDecodeError) as e:
                return self.send_json(400,{"error":str(e)})
        def do_PUT(self):self.write()
        def do_POST(self):self.write()
    return Handler

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--html",required=True);p.add_argument("--project",help="Optional exported project; defaults to the HTML embedded project")
    p.add_argument("--state",required=True);p.add_argument("--port",type=int,default=8931)
    a=p.parse_args()
    workspace=Workspace(a.project,a.state,a.html)
    server=Server(("127.0.0.1",a.port),handler_for(workspace))
    print(json.dumps({"url":f"http://127.0.0.1:{server.server_port}/","version":workspace.project["version"],"layers":len(workspace.project["layers"]),"scope":"completed civilian surveys; loopback only"}),flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=="__main__":main()
