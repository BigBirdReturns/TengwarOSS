"""Verify an extracted civilian application through its real HTTP service.

Python's standard library is sufficient. Tests use a disposable local session,
including a process interruption during a committed simulated inspection.
"""
import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def run(root, html, output=None):
    root=Path(root).resolve()
    html=Path(html).resolve() if html else root/"workspace/index.html"
    server=root/"survey_view/serve_workspace.py"
    if not server.exists() or not html.exists():
        raise ValueError("An extracted application with survey_view/ and workspace/index.html is required")
    token=secrets.token_urlsafe(32)
    checks=[]
    process=None
    url=None
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def check(name,condition,detail=None):
        item={"name":name,"passed":bool(condition)}
        if detail is not None:item["detail"]=detail
        checks.append(item)
        if not condition:raise AssertionError(name)
    def start(state):
        nonlocal process,url
        env=os.environ.copy()
        env.update(TENGWAROSS_WORKSPACE_TOKEN=token,PYTHONDONTWRITEBYTECODE="1",PYTHONIOENCODING="utf-8")
        process=subprocess.Popen([sys.executable,"-u",str(server),"--html",str(html),
              "--state",str(state),"--port","0"],env=env,stdout=subprocess.PIPE,
              stderr=subprocess.PIPE,text=True,encoding="utf-8")
        line=process.stdout.readline()
        if not line:
            raise RuntimeError("Server stopped before startup: "+process.stderr.read()[-2000:])
        data=json.loads(line)
        url=data["url"]
        if data["service"]!="tengwaross-survey-workspace":raise RuntimeError("Wrong service")
    def stop():
        nonlocal process
        if process is not None and process.poll() is None:
            process.terminate()
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        if process is not None:
            process.stdout.close();process.stderr.close()
        process=None
    def call(path,value=None,method=None,auth=True,headers=None,raw=False):
        extra={"Authorization":"Bearer "+token} if auth else {}
        if value is not None:extra.update({"Content-Type":"application/json","Origin":url.rstrip("/")})
        extra.update(headers or {})
        req=urllib.request.Request(url+path.lstrip("/"),data=None if value is None else json.dumps(value).encode(),
                                   method=method or ("GET" if value is None else "POST"),headers=extra)
        try:response=opener.open(req,timeout=15)
        except urllib.error.HTTPError as error:response=error
        with response:
            data=response.read()
            body=data if raw or not response.headers.get("Content-Type","").startswith("application/json") else json.loads(data)
            return response.status,body,dict(response.headers)
    started=time.monotonic()
    result={"schema":"tengwaross-recipient-acceptance-v1","html_sha256":hashlib.sha256(html.read_bytes()).hexdigest()}
    try:
        with tempfile.TemporaryDirectory(prefix="tengwaross-acceptance-") as directory:
            state=Path(directory)/"project.json"
            start(state)
            status,health,_=call("/api/health")
            check("Owned service starts the embedded project",status==200 and health["live_simulation"])
            check("Session data requires its access token",call("/api/state",auth=False)[0]==401)
            status,project,headers=call("/api/state")
            check("Published survey layers are available",status==200 and len(project["layers"])>=2,len(project["layers"]))
            first=project["layers"][0]
            status,layer,_=call("/api/layers/"+first["id"])
            check("Source model bytes match their declared digest",status==200 and hashlib.sha256(layer["model_text"].encode()).hexdigest()==first["model_sha256"])
            _,live,_=call("/api/live")
            session=live["session_id"]
            source=live["frames"][0]
            status,image,image_headers=call(source["url"],raw=True)
            check("Camera image bytes match the frame record",status==200 and hashlib.sha256(image).hexdigest()==source["sha256"])
            demo={"request_id":"recipient-demo-001","operator_id":"Recipient A","simulation":True}
            _,feeds,_=call("/api/live/demo",demo)
            check("All nine interface examples enter the same session",feeds.get("count")==9 and all(x["position_enu_m"] is not None for x in feeds["observations"]))
            check("Repeated demo loading retains the same observation identities",call("/api/live/demo",{**demo,"request_id":"recipient-demo-002"})[1]==feeds)
            request={"request_id":"recipient-ambiguous","query":"Inspect hull and pier","operator_id":"Recipient A"}
            status,ambiguous,_=call("/api/live/request",request)
            check("Ambiguous activity asks for an explicit feature",status==200 and ambiguous["status"]=="clarification" and len(ambiguous["candidates"])==2)
            request={"request_id":"recipient-inspect-hull","query":"Inspect hull","operator_id":"Recipient A"}
            status,proposed,_=call("/api/live/request",request)
            check("Inspection request creates a proposal",status==200 and proposed["status"]=="proposed")
            check("Retried request keeps the original proposal",call("/api/live/request",request)[1]==proposed)
            choice={"proposal_id":proposed["proposal"]["id"],"operator_id":"Recipient B"}
            status,approved,_=call("/api/live/commit",choice)
            check("Approval starts a durable activity",status==200 and approved["activity"]["status"]=="running")
            _,pending,_=call("/api/live")
            check("Approval does not prematurely create a finding",not pending["findings"])
            time.sleep(2.2)
            _,capturing,_=call("/api/live")
            check("Activity advances to capture before completion",capturing["activities"][0]["phase"]=="capturing")
            stop()
            # A new process loads the persisted state while the activity is in flight.
            start(state)
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                _,after,_=call("/api/live")
                if after["activities"][0]["status"]=="completed":break
                time.sleep(.25)
            check("Service restart retains the shared session",after["session_id"]==session)
            check("Interrupted inspection completes once",after["activities"][0]["status"]=="completed" and len(after["findings"])==1)
            completed=call("/api/live/commit",choice)[1]
            check("Repeated approval after recovery returns one completed result",completed["finding"]["id"]==after["findings"][0]["id"] and len(call("/api/live")[1]["findings"])==1)
            fresh=completed["frame"]
            check("Completion uses a new frame captured after approval",fresh["id"]!=proposed["proposal"]["frame_id"] and fresh["captured_utc"]>approved["activity"]["started_utc"])
            status,image,_=call(fresh["url"],raw=True)
            check("Recovered finding binds exact new image and reading",status==200 and hashlib.sha256(image).hexdigest()==completed["finding"]["provenance"]["frame_sha256"] and completed["finding"]["reading"]==fresh["reading"])
            _,current,_=call("/api/state")
            note={"id":"recipient-shared-note","layer_id":first["id"],"position_enu_m":[0,0,0],
                  "label":"Recipient shared observation","text":"Saved through the public service",
                  "created_utc":"2026-12-01T00:00:00Z","updated_utc":"2026-12-01T00:00:00Z"}
            prior=current["version"]
            status,changed,_=call("/api/annotations",{"annotations":[note]},method="PUT",headers={"If-Match":'"'+str(prior)+'"'})
            check("Shared survey annotation persists beside the live inspection",status==200 and changed["annotations"]==[note])
            check("A stale survey edit is rejected",call("/api/annotations",{"annotations":[]},method="PUT",headers={"If-Match":'"'+str(prior)+'"'})[0]==409)
            status,events,_=call("/api/live/events")
            kinds=[event["event"] for event in events["events"]]
            check("Event export retains approval, capture and completion",status==200 and all(x in kinds for x in ["committed","activity_capturing","activity_completed"]))
            result["session_id"]=session
            result["finding_id"]=completed["finding"]["id"]
            result["frame_sha256"]=fresh["sha256"]
    except Exception as error:
        result["error"]=str(error)
    finally:
        stop()
    result.update(checks=checks,passed=sum(x["passed"] for x in checks),failed=sum(not x["passed"] for x in checks),
                  elapsed_s=round(time.monotonic()-started,3))
    if result.get("error") and result["failed"]==0:result["failed"]=1
    result["status"]="passed" if not result["failed"] else "failed"
    if output:
        target=Path(output);target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(result,indent=2),flush=True)
    if result["failed"]:raise RuntimeError(result.get("error","Recipient acceptance failed"))
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace",default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--html")
    parser.add_argument("--out")
    args=parser.parse_args()
    run(args.workspace,args.html,args.out)
