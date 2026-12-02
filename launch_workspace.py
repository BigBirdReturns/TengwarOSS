"""Launch the persistent civilian inspection workspace."""
import argparse
import hashlib
import json
import os
import queue
import re
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path


def default_state(html_bytes):
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    identity = hashlib.sha256(html_bytes).hexdigest()[:20]
    return base / "TengwarOSS" / "workspaces" / identity / "project.state.json"


def token_for(state):
    path = state.with_suffix(".access-token")
    if path.exists():
        token = path.read_text(encoding="utf-8").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,160}", token):
            raise ValueError("Stored workspace access token is invalid: " + str(path))
        return token
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(token + "\n")
    return token


def health(url, token, ca=None):
    context = ssl.create_default_context(cafile=ca)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
    req = urllib.request.Request(url + "api/health", headers={"Authorization": "Bearer " + token})
    with opener.open(req, timeout=2) as response:
        return json.load(response)


def capture_output(child):
    events = queue.Queue()

    def read():
        started = False
        try:
            for line in child.stdout:
                if not started:
                    try:
                        value = json.loads(line)
                    except ValueError:
                        value = None
                    if (isinstance(value, dict) and isinstance(value.get("url"), str)
                            and type(value.get("version")) is int
                            and type(value.get("layers")) is int):
                        events.put(value)
                        started = True
                print(line, end="", flush=True)
        finally:
            if not started:
                events.put(None)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    return events, reader


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    here = Path(__file__).resolve().parent
    parser.add_argument("--html", default=str(here / "workspace/index.html"))
    parser.add_argument("--state", help="Existing session to resume, or a new project state file")
    parser.add_argument("--port", type=int, default=8932)
    parser.add_argument("--host", default="127.0.0.1", help="Bind address; use a private LAN address to share")
    parser.add_argument("--public-host", action="append", default=[], help="Allowed hostname:port, repeatable")
    parser.add_argument("--tls-cert", help="PEM server certificate for HTTPS")
    parser.add_argument("--tls-key", help="PEM private key for HTTPS")
    parser.add_argument("--ca", help="CA PEM for launcher health check, if using a private CA")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a port from 1024 through 65535")
    if bool(args.tls_cert) != bool(args.tls_key):
        parser.error("--tls-cert and --tls-key are required together")
    html = Path(args.html).resolve()
    data = html.read_bytes()
    match = re.search(r'<script id="survey-data" type="application/json">(.*?)</script>',
                      data.decode("utf-8"), re.S)
    if not match:
        raise ValueError("The HTML contains no survey workspace")
    project_id = json.loads(match.group(1))["project_id"]
    state = Path(args.state).resolve() if args.state else default_state(data)
    state.parent.mkdir(parents=True, exist_ok=True)
    token = token_for(state)
    authority = args.public_host[0] if args.public_host else (
        ("127.0.0.1" if args.host == "0.0.0.0" else args.host) + ":" + str(args.port))
    url = ("https://" if args.tls_cert else "http://") + authority + "/"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            elif os.name != "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((args.host, args.port))
    except OSError as error:
        parser.error("Port is in use or unavailable: " + str(error) +
                     ". Open the running workspace, or choose another --port.")
    env = os.environ.copy()
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
               TENGWAROSS_WORKSPACE_TOKEN=token)
    cmd = [sys.executable, "-u", str(here / "survey_view/serve_workspace.py"),
           "--html", str(html), "--state", str(state), "--port", str(args.port),
           "--host", args.host, "--token-env", "TENGWAROSS_WORKSPACE_TOKEN"]
    authorities = args.public_host or [authority]
    for name in authorities:
        cmd += ["--public-host", name]
    if args.tls_cert:
        cmd += ["--tls-cert", args.tls_cert, "--tls-key", args.tls_key]
    child = reader = None
    try:
        child = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE,
                                 text=True, encoding="utf-8", errors="replace")
        events, reader = capture_output(child)
        deadline = time.monotonic() + 30
        started = None
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError("Server stopped during startup, exit " + str(child.returncode))
            try:
                started = events.get(timeout=0.2)
                if started is None:
                    raise RuntimeError("Server ended before confirming its successful bind")
                break
            except queue.Empty:
                pass
        if started is None:
            raise RuntimeError("Server did not confirm a successful bind")
        url = started["url"].rstrip("/") + "/"
        ready = health(url, token, args.ca)
        if ready.get("service") != "tengwaross-survey-workspace" or ready.get("project_id") != project_id:
            raise RuntimeError("Server identity differs from this application")
        private_url = url + "index.html?shared=1#token=" + urllib.parse.quote(token, safe="")
        link = state.with_name("Open-this-session.html")
        # This local file is intentionally private: its fragment carries access to this session.
        document = '<!doctype html><meta charset="utf-8"><title>Open civilian workspace</title>'
        document += '<h1>Civilian inspection workspace</h1><p><a href="' + private_url + '">Open this session</a></p>'
        document += "<p>Keep this connection file private. Close the server terminal to stop sharing.</p>"
        fd = os.open(link, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(document)
        print("Workspace: " + url, flush=True)
        print("Connection file: " + str(link), flush=True)
        print("Saved project: " + str(state), flush=True)
        print("Keep this window open. Ctrl+C stops this server.", flush=True)
        if not args.no_browser:
            webbrowser.open(private_url)
        code = child.wait()
        return code if code >= 0 else 128 - code
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, RuntimeError, urllib.error.URLError) as error:
        print("Workspace launch failed: " + str(error), file=sys.stderr, flush=True)
        return 1
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if reader is not None:
            reader.join(timeout=2)


if __name__ == "__main__":
    raise SystemExit(main())
