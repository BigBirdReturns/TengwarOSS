"""Serve verified civilian surveys and an explicitly simulated shared inspection session."""
import argparse, base64, hashlib, hmac, json, math, os, re, socket, ssl, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .live_recordings import MAX_CLIP_BODY
    from .live_state import LiveConflict, LiveSession
else:
    from live_recordings import MAX_CLIP_BODY
    from live_state import LiveConflict, LiveSession

MAX_LIVE_BODY = 64 * 1024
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

PROJECT_SCRIPT = re.compile(r'(<script id="survey-data" type="application/json">)(.*?)(</script>)', re.S)
HTTP_SERVICE = "tengwaross-survey-workspace"
AUTHORITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]*(?::[0-9]{1,5})?")


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class Workspace:
    def __init__(self, project_path, state_path, html_path, live_state_path=None):
        self.state_path = Path(state_path).resolve()
        self.html_path = Path(html_path).resolve()
        self.live_state_path = (
            Path(live_state_path).resolve() if live_state_path
            else self.state_path.with_suffix(".live.json")
        )
        protected_paths = {self.html_path, self.state_path}
        if project_path:
            protected_paths.add(Path(project_path).resolve())
        if self.live_state_path in protected_paths or self.state_path == self.html_path:
            raise ValueError("HTML, workspace state, and live state require separate files")
        if self.state_path.exists():
            raw = self.state_path.read_text(encoding="utf-8")
        elif project_path:
            raw = Path(project_path).read_text(encoding="utf-8")
        else:
            match = PROJECT_SCRIPT.search(self.html_path.read_text(encoding="utf-8"))
            if not match:
                raise ValueError("HTML does not contain an embedded survey workspace")
            raw = match.group(2)
        self.project = validate_project(json.loads(raw))
        self.lock = threading.Lock()
        if not self.state_path.exists():
            atomic_json(self.state_path, self.project)
        self.live = LiveSession(self.live_state_path, self.project, atomic_json)

    def state(self):
        project = self.project
        return {
            "schema": "survey-workspace-state-v1",
            "project_id": project["project_id"],
            "name": project.get("name", "Survey workspace"),
            "version": project["version"],
            "layers": [layer["source"] for layer in project["layers"]],
            "annotations": project["annotations"],
        }

    def html(self, protected):
        if not protected:
            return self.html_path.read_bytes()
        # A shared bearer grants project access through the APIs, so the public
        # bootstrap has no survey content, annotations, or model sources.
        text = self.html_path.read_text(encoding="utf-8")
        bootstrap = {
            "schema": "survey-workspace-v1",
            "project_id": self.project["project_id"],
            "name": self.project.get("name", "Survey workspace"),
            "version": 0,
            "layers": [],
            "annotations": [],
            "protected": True,
        }
        compact = json.dumps(bootstrap, ensure_ascii=True, separators=(",", ":")).replace("<", "\\u003c")
        text, count = PROJECT_SCRIPT.subn(lambda found: found.group(1) + compact + found.group(3), text)
        if count != 1:
            raise ValueError("Could not protect the embedded survey project")
        return text.encode("utf-8")

    def commit(self, project):
        project["version"] = self.project["version"] + 1
        atomic_json(self.state_path, project)
        self.project = project


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def service_actions(self):
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            return
        try:
            with workspace.lock:
                workspace.live.advance()
            self._tick_error = False
        except (OSError, ValueError) as exc:
            if not getattr(self, "_tick_error", False):
                print(f"Live simulation persistence paused: {exc}", flush=True)
                self._tick_error = True

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def host_authority(host, port, scheme):
    if (scheme, port) in (("http", 80), ("https", 443)):
        return host
    return f"{host}:{port}"


def handler_for(workspace, token=None, authorities=(), scheme="http"):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 30

        def log_message(self, fmt, *args):
            print(self.log_date_time_string(), fmt % args, flush=True)

        def single_header(self, key):
            values = self.headers.get_all(key, ())
            return values[0] if len(values) == 1 else None

        def send_bytes(self, code, data, content_type, etag=None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Permissions-Policy", "xr-spatial-tracking=(self)")
            self.send_header("X-Frame-Options", "DENY")
            if content_type == "image/svg+xml":
                self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
            if etag is not None:
                self.send_header("ETag", '"' + str(etag) + '"')
            try:
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def send_json(self, code, value, etag=None):
            data = json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
            self.send_bytes(code, data.encode("utf-8"), "application/json; charset=utf-8", etag)

        def authorized(self, path, writing=False):
            host = self.single_header("Host")
            allowed = authorities or {
                host_authority("127.0.0.1", self.server.server_port, scheme),
                host_authority("localhost", self.server.server_port, scheme),
            }
            if host not in allowed:
                self.close_connection = True
                self.send_json(421, {"error": "Unconfigured workspace host"})
                return False
            if (writing or "Origin" in self.headers) and self.single_header("Origin") != scheme + "://" + host:
                self.close_connection = True
                self.send_json(403, {"error": "Same-origin workspace access required"})
                return False
            if token and path.startswith("/api/"):
                supplied = self.single_header("Authorization") or ""
                if not hmac.compare_digest(supplied.encode("utf-8"), b"Bearer " + token.encode("ascii")):
                    self.close_connection = True
                    self.send_json(401, {"error": "Workspace bearer token required"})
                    return False
            return True

        def do_GET(self):
            path = urlsplit(self.path).path
            if not self.authorized(path):
                return
            try:
                if path == "/":
                    self.send_response(302)
                    self.send_header("Location", "/index.html?shared=1")
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.end_headers()
                    return
                if path == "/index.html":
                    return self.send_bytes(200, workspace.html(bool(token)), "text/html; charset=utf-8")
                if path == "/favicon.ico":
                    return self.send_bytes(204, b"", "image/x-icon")
                if path.startswith("/api/live/frames/"):
                    identity = path.removeprefix("/api/live/frames/")
                    with workspace.lock:
                        image = workspace.live.image(identity)
                    if image:
                        return self.send_bytes(200, image[0], image[2], image[1])
                if path.startswith("/api/live/recordings/"):
                    identity = path.removeprefix("/api/live/recordings/")
                    with workspace.lock:
                        recording = workspace.live.recording(identity)
                    if recording:
                        return self.send_bytes(200, recording[0], "video/webm", recording[1])
                with workspace.lock:
                    data, etag = self.get_resource(path)
                if data is not None:
                    return self.send_json(200, data, etag)
                self.send_json(404, {"error": "No such workspace resource"})
            except (OSError, ValueError):
                self.send_json(500, {"error": "Workspace resource could not be read"})

        def get_resource(self, path):
            if path == "/api/health":
                return {
                    "service": HTTP_SERVICE,
                    "project_id": workspace.project["project_id"],
                    "version": workspace.project["version"],
                    "live_simulation": True,
                }, None
            if path == "/api/state":
                return workspace.state(), workspace.project["version"]
            if path == "/api/live":
                state = workspace.live.snapshot()
                return state, state["version"]
            if path == "/api/live/events":
                return workspace.live.events(), None
            if path.startswith("/api/layers/"):
                identity = path.removeprefix("/api/layers/")
                return next((layer for layer in workspace.project["layers"] if layer["source"]["id"] == identity), None), None
            return None, None

        def write(self):
            path = urlsplit(self.path).path
            if not self.authorized(path, writing=True):
                return
            content_type = self.single_header("Content-Type") or ""
            if content_type.split(";", 1)[0] != "application/json" or "Transfer-Encoding" in self.headers:
                self.close_connection = True
                return self.send_json(415, {"error": "JSON writes with a fixed content length required"})
            live = path.startswith("/api/live/")
            try:
                body_size = self.single_header("Content-Length") or ""
                limit = MAX_CLIP_BODY if path == "/api/live/recordings" else MAX_LIVE_BODY if live else MAX_BODY
                if not body_size.isascii() or not body_size.isdecimal() or len(body_size) > 12 or not 0 < int(body_size) <= limit:
                    self.close_connection = True
                    return self.send_json(413, {"error": "Write exceeds workspace limit or has no valid content length"})
                value = json.loads(self.rfile.read(int(body_size)))
                if not isinstance(value, dict):
                    raise ValueError("Workspace writes require a JSON object")
                with workspace.lock:
                    if live:
                        code, data, etag = self.write_live(path, value)
                    else:
                        code, data, etag = self.write_static(path, value)
                return self.send_json(code, data, etag)
            except LiveConflict as exc:
                return self.send_json(409, {"error": str(exc)})
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
                return self.send_json(400, {"error": str(exc)})
            except OSError:
                self.close_connection = True
                return self.send_json(500, {"error": "Workspace write could not be persisted"})

        def write_live(self, path, value):
            if self.command != "POST":
                return 405, {"error": "Live operations require POST"}, None
            operation = path.removeprefix("/api/live/")
            if operation == "request":
                data = workspace.live.request(value)
            elif operation in ("commit", "cancel"):
                data = workspace.live.transition(value, operation)
            elif operation == "ingest":
                data = workspace.live.ingest(value)
            elif operation == "recordings":
                data = workspace.live.store_recording(value)
            elif operation == "demo":
                data = workspace.live.load_demo(value)
            else:
                return 404, {"error": "Unknown live write route"}, None
            return 200, data, workspace.live.data["version"]

        def write_static(self, path, value):
            version = workspace.project["version"]
            if self.single_header("If-Match") != '"' + str(version) + '"':
                return 409, {
                    "error": "Version conflict. Reload current state before explicitly retrying.",
                    "current": workspace.state(),
                }, version
            if path == "/api/annotations":
                annotations = validate_annotations(value.get("annotations"), {item["source"]["id"] for item in workspace.project["layers"]})
                updated = {**workspace.project, "annotations": annotations}
            elif path == "/api/import":
                updated = self.import_bundle(value.get("bundle"))
            else:
                return 404, {"error": "Unknown write route"}, None
            workspace.commit(updated)
            return 200, workspace.state(), workspace.project["version"]

        def import_bundle(self, bundle):
            if not isinstance(bundle, dict):
                raise ValueError("Expected a survey layer or workspace bundle")
            if bundle.get("schema") == "survey-layer-v1":
                validate_layer(bundle)
                layers, annotations = [bundle], []
            else:
                validate_project(bundle)
                layers, annotations = bundle["layers"], bundle["annotations"]
            known = {item["source"]["id"]: item for item in workspace.project["layers"]}
            for layer in layers:
                identity = layer["source"]["id"]
                if identity in known and known[identity] != layer:
                    raise ValueError("Same source identity has a different bundle")
                known[identity] = layer
            if len(known) > MAX_LAYERS:
                raise ValueError("A project supports eight layers")
            notes = {item["id"]: item for item in workspace.project["annotations"]}
            for annotation in annotations:
                if annotation["id"] in notes and notes[annotation["id"]] != annotation:
                    raise ValueError("Imported annotation conflicts with an existing identity")
                notes[annotation["id"]] = annotation
            return {**workspace.project, "layers": list(known.values()), "annotations": list(notes.values())}

        def do_PUT(self):
            self.write()

        def do_POST(self):
            self.write()

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html", required=True)
    parser.add_argument("--project", help="Optional exported project; defaults to the HTML embedded project")
    parser.add_argument("--state", required=True)
    parser.add_argument("--live-state", help="Optional live state path; defaults to a companion .live.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8931)
    parser.add_argument("--public-host", action="append", default=[], help="Exact browser Host authority, hostname or hostname:port")
    parser.add_argument("--token-env", default="TENGWAROSS_WORKSPACE_TOKEN", help="Environment variable containing the shared bearer")
    parser.add_argument("--tls-cert")
    parser.add_argument("--tls-key")
    args = parser.parse_args()

    local = args.host in {"127.0.0.1", "localhost"}
    token = os.environ.get(args.token_env)
    if token and not re.fullmatch(r"[A-Za-z0-9._~-]{24,256}", token):
        parser.error("Workspace bearer must contain 24–256 URL-safe characters")
    if not local and not token:
        parser.error("A non-loopback bind requires a workspace bearer")
    if args.host == "0.0.0.0" and not args.public_host:
        parser.error("A wildcard bind requires explicit --public-host names")
    if bool(args.tls_cert) != bool(args.tls_key):
        parser.error("Supply both --tls-cert and --tls-key for HTTPS")
    if not 0 <= args.port <= 65535:
        parser.error("Port must be zero or a valid TCP port")
    if any(not AUTHORITY.fullmatch(authority) for authority in args.public_host):
        parser.error("A public host must be an exact hostname, IPv4 address or hostname:port")

    scheme = "https" if args.tls_cert else "http"
    tls = None
    if args.tls_cert:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(args.tls_cert, args.tls_key)
    workspace = Workspace(args.project, args.state, args.html, args.live_state)
    if token:
        workspace.html(True)
    # Resolve the advertised authorities after binding, including an OS-picked port.
    authorities = set()
    with Server((args.host, args.port), handler_for(workspace, token, authorities, scheme)) as server:
        host_names = args.public_host or (["127.0.0.1", "localhost"] if local else [args.host])
        browser_hosts = [
            name.lower() if ":" in name else host_authority(name.lower(), server.server_port, scheme)
            for name in host_names
        ]
        authorities.update(browser_hosts)
        server.workspace = workspace
        if tls:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
        print(json.dumps({
            "service": HTTP_SERVICE,
            "url": f"{scheme}://{browser_hosts[0]}/",
            "version": workspace.project["version"],
            "layers": len(workspace.project["layers"]),
            "scope": "verified civilian surveys and shared inspection simulation",
            "authentication": "bearer" if token else "loopback",
            "live_simulation": True,
        }), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
