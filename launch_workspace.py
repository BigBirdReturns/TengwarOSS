"""Launch the local civilian survey workspace with persistent project state."""
import argparse
import hashlib
import json
import os
import re
import queue
import socket
import threading
import subprocess
import sys
import time
import urllib.error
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


def health(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url + "api/health", timeout=1) as response:
        return json.load(response)



def capture_output(child, url):
    """Drain owned-child output and report its post-bind startup line."""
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
                    if (isinstance(value, dict) and value.get("url") == url
                            and type(value.get("version")) is int
                            and type(value.get("layers")) is int
                            and value.get("scope") == "completed civilian surveys; loopback only"):
                        events.put(True)
                        started = True
                print(line, end="", flush=True)
        finally:
            if not started:
                events.put(False)
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    return events, reader


def exit_status(code):
    return code if code >= 0 else 128 - code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    here = Path(__file__).resolve().parent
    parser.add_argument("--html", default=str(here / "workspace/index.html"))
    parser.add_argument("--state")
    parser.add_argument("--port", type=int, default=8931)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a local port from 1024 through 65535")
    html = Path(args.html).resolve()
    data = html.read_bytes()
    match = re.search(r'<script id="survey-data" type="application/json">(.*?)</script>',
                      data.decode("utf-8"), re.S)
    if not match:
        raise ValueError("The HTML contains no survey workspace")
    project_id = json.loads(match.group(1))["project_id"]
    state = Path(args.state).resolve() if args.state else default_state(data)
    url = "http://127.0.0.1:" + str(args.port) + "/"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            elif os.name != "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", args.port))
    except OSError as error:
        parser.error("Port " + str(args.port) + " is already in use or unavailable (" + str(error) + "). "
                     "If it is your existing workspace, open " + url +
                     " directly; choose --port with a different port to start this workspace or use a different --state.")
    state.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    child = None
    reader = None
    try:
        child = subprocess.Popen(
            [sys.executable, "-u", str(here / "survey_view/serve_workspace.py"),
             "--html", str(html), "--state", str(state), "--port", str(args.port)],
            env=env, stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace"
        )
        events, reader = capture_output(child, url)
        deadline = time.monotonic() + 30
        started = False
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError("Workspace server stopped during startup (exit " + str(child.returncode) + ")")
            try:
                started = events.get(timeout=min(0.2, max(0.01, deadline - time.monotonic())))
                if not started:
                    raise RuntimeError("Server output ended before its bind/start confirmation")
                break
            except queue.Empty:
                pass
        if not started:
            raise RuntimeError("Owned server did not confirm a successful bind/start")
        ready = None
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError("Workspace server stopped during startup (exit " + str(child.returncode) + ")")
            try:
                ready = health(url)
                break
            except (OSError, ValueError, urllib.error.URLError):
                time.sleep(0.15)
        if not isinstance(ready, dict) or ready.get("service") != "tengwaross-survey-workspace":
            raise RuntimeError("Workspace server did not become ready")
        if ready.get("project_id") != project_id:
            raise RuntimeError("Server returned a different project identity")
        print("Workspace: " + url, flush=True)
        print("Saved project: " + str(state), flush=True)
        print("Keep this window open. Ctrl+C stops this server.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        code = child.wait()
        if code:
            print("Workspace server exited with status " + str(code), file=sys.stderr, flush=True)
        return exit_status(code)
    except KeyboardInterrupt:
        return 0
    except RuntimeError as error:
        print("Workspace launch failed: " + str(error), file=sys.stderr, flush=True)
        code = child.poll() if child is not None else None
        return exit_status(code) if code else 1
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
