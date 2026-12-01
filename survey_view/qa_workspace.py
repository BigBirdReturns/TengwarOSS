"""Qualify the real offline/shared workspace through browser input and WebXR.

Install Playwright in a QA environment and provide the installed Chrome path.
--iwer is the pinned IWER 2.9.0 UMD build; it is injected only into the QA context.
A passing emulated session does not qualify physical headset hardware.
"""
import argparse, copy, hashlib, json, os, re, shutil, tempfile, threading, time, traceback
from pathlib import Path
from playwright.sync_api import sync_playwright
from serve_workspace import Workspace, Server, handler_for

def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def run(html,out,iwer=None,chrome=None):
    html=Path(html).resolve();out=Path(out).resolve();out.mkdir(parents=True,exist_ok=True)
    if hasattr(os,"sched_getaffinity"):os.sched_setaffinity(0,sorted(os.sched_getaffinity(0))[:4])
    checks=[];errors=[];net=[];captures=[];extra={}
    def check(name,condition,detail=None):
        record={"name":name,"pass":bool(condition),"detail":detail};checks.append(record)
        print(json.dumps(record),flush=True)
        if not condition:raise AssertionError(name)
    def state(page):return page.evaluate("window.SURVEY_VIEW")
    def opened(page,url):
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(url,wait_until="load",timeout=90000)
        page.wait_for_function("window.SURVEY_VIEW && window.SURVEY_VIEW.ready",timeout=120000)
    def capture(page,name):
        (out/name).write_bytes(page.screenshot(full_page=True));captures.append(name)
    def note(page,label,text):
        page.locator("#top").click();page.locator("#addNote").click()
        pos=state(page)["surfaceProbe"];page.mouse.click(pos["x"],pos["y"])
        page.locator("#noteLabel").wait_for(state="visible",timeout=15000)
        page.locator("#noteLabel").fill(label);page.locator("#noteText").fill(text);page.locator("#saveNote").click()
        page.wait_for_function("(name)=>window.SURVEY_VIEW.annotations.some(x=>x.label===name)",arg=label,timeout=20000)
        return next(a for a in state(page)["annotations"] if a["label"]==label)
    template=html.read_text(encoding="utf-8")
    match=re.search(r'(<script id="survey-data" type="application/json">)(.*?)(</script>)',template,re.S)
    if not match:raise ValueError("No embedded project")
    source=json.loads(match.group(2));model=json.loads(source["layers"][0]["model_text"])
    with tempfile.TemporaryDirectory(prefix="workspace-qa-",dir=out) as temp:
        temp=Path(temp);first={**source,"layers":[source["layers"][0]],"annotations":[],"version":0}
        single=temp/"single-layer.html"
        single.write_text(template[:match.start(2)]+json.dumps(first,separators=(",",":")).replace("<","\\u003c")+template[match.end(2):],encoding="utf-8")
        layer_file=temp/"second-layer.json";layer_file.write_text(json.dumps(source["layers"][1]),encoding="utf-8")
        state_path=temp/"shared-state.json"
        workspace=Workspace(None,state_path,html)
        server=Server(("127.0.0.1",0),handler_for(workspace));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url=f"http://127.0.0.1:{server.server_port}/"
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(executable_path=chrome or shutil.which("google-chrome"),headless=True,chromium_sandbox=True,args=["--use-angle=swiftshader"])
                extra["browser_version"]=browser.version
                try:
                    context=browser.new_context(viewport={"width":1440,"height":1000},device_scale_factor=1,accept_downloads=True)
                    page=context.new_page();page.on("request",lambda r:net.append(r.url) if r.url.startswith(("http://","https://")) else None)
                    start=time.monotonic();opened(page,html.as_uri());initial=state(page);extra["first_open_seconds"]=round(time.monotonic()-start,2);extra["initial"]=initial
                    check("Real reconstruction visible at first open",initial["vertices"]==len(model["vertices"]) and initial["renderer"]["triangles"]>=len(model["faces"]),initial["renderer"])
                    check("All source identities retained",len(initial["layers"])==len(source["layers"]) and initial["layers"][0]["model_sha256"]==source["layers"][0]["source"]["model_sha256"])
                    check("Primary height statistic identifies fitted residual scope","residual" in page.locator("#accuracyLabel").inner_text().lower() and "absolute height unmeasured" in page.locator(".status").inner_text().lower())
                    decoded=page.evaluate("async()=>{const imgs=[...document.querySelectorAll('.thumb img')];for(const el of imgs){const image=new Image();image.src=el.src;await image.decode();if(!image.naturalWidth)throw Error('Empty source preview');}return imgs.length;}")
                    check("All real source photograph previews decode",decoded==len(model["cameras"]),decoded)
                    capture(page,"workspace-desktop.png")
                    canvas=page.locator("#view canvas");r=canvas.bounding_box();x=r["x"]+r["width"]*.53;y=r["y"]+r["height"]*.45
                    north=page.locator(".north svg").evaluate("x=>x.style.transform")
                    page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+85,y+28,steps=6);page.mouse.up()
                    check("Desktop drag orbits mesh and compass",abs(state(page)["view"]["theta"]-initial["view"]["theta"])>.2 and page.locator(".north svg").evaluate("x=>x.style.transform")!=north)
                    before=state(page)["view"];page.keyboard.down("Shift");page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+35,y+20,steps=4);page.mouse.up();page.keyboard.up("Shift")
                    check("Shift-drag pans desktop camera",state(page)["view"]["target"]!=before["target"])
                    before=state(page)["view"]["radius"];page.mouse.wheel(0,-160);page.wait_for_timeout(150)
                    check("Wheel changes zoom",state(page)["view"]["radius"]<before)
                    page.locator("#top").click();check("Map view points down",state(page)["view"]["phi"]<.01)
                    page.locator("#cameras").click();check("Recorded camera path can be hidden",not state(page)["cameras"]);page.locator("#cameras").click()
                    page.locator("#points").click();check("Source surface points can be inspected",state(page)["points"]);page.locator("#points").click()
                    page.locator(".thumb").nth(7).click();page.wait_for_function("document.getElementById('photo').complete && document.getElementById('photo').naturalWidth>0")
                    check("Photo input selects matching recorded camera and time",state(page)["selected"]==7 and page.locator("#photoTime").inner_text()==f"Flight +{model['cameras'][7]['t']:.1f} s")
                    annotation=note(page,"Drainage edge review","Check this reconstructed edge against the source photographs.")
                    check("Surface click creates source-bound ENU annotation",annotation["layer_id"]==initial["activeLayer"] and len(annotation["position_enu_m"])==3)
                    page.locator("#cancelNote").click();page.locator(".noteitem").first.click()
                    check("Annotation can be inspected and edited",state(page)["selectedNote"]==annotation["id"] and page.locator("#noteText").input_value()==annotation["text"])
                    capture(page,"workspace-annotation.png")
                    with page.expect_download() as dl:page.locator("#exportProject").click()
                    exported=out/"qualified-project.json";dl.value.save_as(str(exported));saved=json.loads(exported.read_text())
                    check("Project export preserves all source bytes and notes",len(saved["annotations"])==1 and all(hashlib.sha256(l["model_text"].encode()).hexdigest()==l["source"]["model_sha256"] for l in saved["layers"]))
                    with page.expect_download() as dl:page.locator("#downloadModel").click()
                    model_export=temp/"source-model.json";dl.value.save_as(str(model_export))
                    check("Raw model download retains exact source hash",digest(model_export)==source["layers"][0]["source"]["model_sha256"])
                    page.reload(wait_until="load",timeout=90000);page.wait_for_function("window.SURVEY_VIEW?.ready",timeout=120000)
                    check("Offline browser reopen restores annotation",any(a["id"]==annotation["id"] for a in state(page)["annotations"]))
                    offline_b=context.new_page();opened(offline_b,html.as_uri());offline_b.locator(".noteitem").first.click();offline_b.locator("#noteText").fill("Offline tab B retained draft")
                    page.locator(".noteitem").first.click();page.locator("#noteText").fill("Offline tab A saved revision");page.locator("#saveNote").click()
                    page.wait_for_function("window.SURVEY_VIEW.projectVersion===2",timeout=20000)
                    offline_b.locator("#saveNote").click();offline_b.wait_for_function("window.SURVEY_VIEW.conflict",timeout=20000)
                    check("Offline tabs compare revisions atomically and retain stale draft",offline_b.locator("#noteText").input_value()=="Offline tab B retained draft" and state(offline_b)["annotations"][0]["text"]=="Offline tab A saved revision")
                    offline_b.close()
                    page.set_viewport_size({"width":390,"height":844});page.wait_for_timeout(150);capture(page,"workspace-mobile.png")
                    check("Mobile layout remains within viewport",page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"))
                    check("Offline experience has no network dependency",not net,net)
                    context.close()

                    imported_context=browser.new_context(viewport={"width":1280,"height":900},accept_downloads=True)
                    imported=imported_context.new_page();opened(imported,single.as_uri())
                    check("One-layer project starts with one model",len(state(imported)["layers"])==1)
                    imported.locator("#projectFile").set_input_files(str(layer_file))
                    imported.wait_for_function("window.SURVEY_VIEW.layers.length===2 && window.SURVEY_VIEW.frames===50",timeout=120000)
                    second=state(imported)
                    check("Completed second layer imports and focuses correct geographic site",second["vertices"]==len(json.loads(source["layers"][1]["model_text"])["vertices"]) and abs(second["layers"][1]["origin"]["lon"]+99.9663742)<1e-6)
                    capture(imported,"workspace-second-layer.png")
                    imported.locator("#projectFile").set_input_files(str(exported))
                    imported.wait_for_function("(id)=>window.SURVEY_VIEW.annotations.some(x=>x.id===id)",arg=annotation["id"],timeout=120000)
                    check("Exported project reopens complete observations and source layers",len(state(imported)["layers"])==2 and len(state(imported)["annotations"])==1)
                    bad=copy.deepcopy(source["layers"][1]);bad["model_text"]=bad["model_text"].replace('"schema"','"altered_schema"',1);bad_file=temp/"tampered.json";bad_file.write_text(json.dumps(bad))
                    imported.locator("#projectFile").set_input_files(str(bad_file));imported.wait_for_function("document.getElementById('message').textContent.includes('SHA-256 mismatch')",timeout=30000)
                    check("Import rejects modified source bytes",len(state(imported)["layers"])==2)
                    imported_context.close()

                    c1=browser.new_context(viewport={"width":1280,"height":900});c2=browser.new_context(viewport={"width":1280,"height":900})
                    a=c1.new_page();b=c2.new_page();opened(a,url);opened(b,url)
                    check("Two independent browser clients join same project",state(a)["shared"] and state(b)["shared"] and state(a)["connected"] and state(b)["connected"] and state(a)["projectVersion"]==state(b)["projectVersion"])
                    stale_state=copy.deepcopy(workspace.state())
                    shared_note=note(a,"Shared surface observation","Client A observation")
                    b.wait_for_function("(id)=>window.SURVEY_VIEW.annotations.some(x=>x.id===id)",arg=shared_note["id"],timeout=15000)
                    check("Client B observes client A annotation",state(a)["annotations"]==state(b)["annotations"])
                    stale_returns=[]
                    def delayed_snapshot(route):
                        stale_returns.append(True);route.fulfill(status=200,content_type="application/json",body=json.dumps(stale_state))
                    a.route("**/api/state",delayed_snapshot);a.wait_for_timeout(1800)
                    check("Late stale server snapshot cannot regress local version",bool(stale_returns) and state(a)["projectVersion"]==1 and len(state(a)["annotations"])==1)
                    a.unroute("**/api/state",delayed_snapshot)
                    b.locator(".noteitem").first.click();b.locator("#noteText").fill("Client B retained draft")
                    a.locator(".noteitem").first.click();a.locator("#noteText").fill("Client A revised observation");a.locator("#saveNote").click()
                    a.wait_for_function("window.SURVEY_VIEW.projectVersion===2",timeout=20000)
                    b.locator("#saveNote").click();b.wait_for_function("window.SURVEY_VIEW.conflict",timeout=20000)
                    check("Stale concurrent write is rejected and draft retained",b.locator("#noteText").input_value()=="Client B retained draft" and workspace.project["annotations"][0]["text"]=="Client A revised observation")
                    b.locator("#rebaseNote").click();b.locator("#saveNote").click();b.wait_for_function("window.SURVEY_VIEW.projectVersion===3 && !window.SURVEY_VIEW.conflict",timeout=20000)
                    a.wait_for_function("window.SURVEY_VIEW.projectVersion===3",timeout=10000)
                    check("Explicit conflict retry converges both clients",state(a)["annotations"]==state(b)["annotations"] and state(a)["annotations"][0]["text"]=="Client B retained draft")
                    capture(a,"workspace-shared-a.png");capture(b,"workspace-shared-b.png")
                    b.reload(wait_until="load",timeout=90000);b.wait_for_function("window.SURVEY_VIEW?.ready && window.SURVEY_VIEW.projectVersion===3",timeout=120000)
                    check("Reopened client restores durable shared version",state(b)["annotations"]==workspace.project["annotations"])
                    restored=Workspace(None,state_path,html)
                    check("Server restart reloads exact durable state",restored.project["version"]==3 and restored.project["annotations"]==workspace.project["annotations"])
                    # These requests test the actual write boundary without changing the project.
                    denied=c1.request.put(url+"api/annotations",data=json.dumps({"annotations":[]}),headers={"Content-Type":"application/json","Origin":"https://example.invalid","If-Match":'"3"'})
                    check("Cross-origin state write is rejected",denied.status==403)
                    stale=c1.request.put(url+"api/annotations",data=json.dumps({"annotations":[]}),headers={"Content-Type":"application/json","Origin":url.rstrip("/"),"If-Match":'"0"'})
                    check("Version conflict returns HTTP 409",stale.status==409 and workspace.project["version"]==3)
                    bad_meta=copy.deepcopy(source["layers"][0]);bad_meta["info"]["error_m"]=0.001
                    changed=c1.request.post(url+"api/import",data=json.dumps({"bundle":bad_meta}),headers={"Content-Type":"application/json","Origin":url.rstrip("/"),"If-Match":'"3"'})
                    check("Same-ID display metadata mutation is rejected",changed.status==400 and workspace.project["version"]==3)
                    bad_media=copy.deepcopy(source["layers"][0]);image_key=next(iter(bad_media["images"]));bad_media["images"][image_key]="data:image/jpeg;base64,YWJj";bad_media["source"]["image_sha256"][image_key]=hashlib.sha256(b"abc").hexdigest()
                    changed=c1.request.post(url+"api/import",data=json.dumps({"bundle":bad_media}),headers={"Content-Type":"application/json","Origin":url.rstrip("/"),"If-Match":'"3"'})
                    check("Same-ID preview and digest mutation is rejected",changed.status==400 and workspace.project["version"]==3)
                    extra["shared_final"]={"version":workspace.project["version"],"annotations":workspace.project["annotations"]}
                    c1.close();c2.close()

                    if iwer:
                        iwer=Path(iwer).resolve();extra["xr_emulator"]={"name":"IWER","version":"2.9.0","sha256":digest(iwer),"source":"https://github.com/meta-quest/immersive-web-emulation-runtime","hardware_qualified":False}
                        xrcontext=browser.new_context(viewport={"width":1100,"height":800})
                        xrcontext.add_init_script(script=iwer.read_text()+"\nwindow.__qaXR=new IWER.XRDevice(IWER.metaQuest3,{stereoEnabled:true});window.__qaXR.installRuntime({forceInstall:true});window.__qaXR.position.set(0,1.65,0);window.__qaXR.quaternion.set(-Math.sin(.15),0,0,Math.cos(.15));")
                        xrpage=xrcontext.new_page();opened(xrpage,url);xrpage.wait_for_function("window.SURVEY_VIEW.xr.supported",timeout=15000)
                        pre=state(xrpage);xrpage.locator("#xr").click();xrpage.wait_for_function("window.SURVEY_VIEW.xr.active && window.SURVEY_VIEW.xr.frames>=3",timeout=60000)
                        during=state(xrpage);extra["xr_active"]=during
                        check("Actual immersive-vr session renders two emulated eye views",during["xr"]["views"]==2 and during["renderer"]["triangles"]>=during["faces"] and during["xr"]["starts"]==1,during["xr"])
                        check("XR uses same scene and source mesh as desktop",during["scene"]==pre["scene"] and during["geometry"]==pre["geometry"] and during["activeLayer"]==pre["activeLayer"])
                        capture(xrpage,"workspace-xr-emulated.png")
                        xrpage.evaluate("window.__qaXR.position.set(.2,1.65,0)")
                        xrpage.wait_for_function("window.SURVEY_VIEW.xr.pose.position[0]>.19",timeout=20000)
                        check("XR pose updates reach renderer",state(xrpage)["xr"]["frames"]>during["xr"]["frames"])
                        # A real WebXR select event from the emulated controller aims at the scene's Exit XR control.
                        xrpage.evaluate("window.__qaXR.controllers.right.position.set(.7,1.62,0);window.__qaXR.controllers.right.quaternion.set(0,0,0,1)")
                        xrpage.wait_for_timeout(300)
                        xrpage.evaluate("window.__qaXR.controllers.right.updateButtonValue('trigger',1)")
                        xrpage.wait_for_timeout(300)
                        xrpage.evaluate("window.__qaXR.controllers.right.updateButtonValue('trigger',0)")
                        xrpage.wait_for_function("!window.SURVEY_VIEW.xr.active && window.SURVEY_VIEW.xr.ends===1",timeout=20000)
                        post=state(xrpage);extra["xr_exit"]=post["xr"]
                        check("Controller selection exits XR and restores desktop",post["xr"]["tableScale"]==1 and post["renderer"]["triangles"]>=post["faces"])
                        xrpage.locator("#top").click();check("Desktop controls work after XR exit",state(xrpage)["view"]["phi"]<.01)
                        xrcontext.close()
                    check("No uncaught browser errors",not errors,errors)
                finally:browser.close()
        except Exception as e:
            extra["failure"]=str(e);extra["traceback"]=traceback.format_exc();print(extra["traceback"],flush=True)
        finally:
            server.shutdown();server.server_close()
            result={"schema":"survey-workspace-qa-v1","html_sha256":digest(html),"checks":checks,"passed":sum(c["pass"] for c in checks),"failed":sum(not c["pass"] for c in checks)+(1 if "failure" in extra and all(c["pass"] for c in checks) else 0),"errors":errors,"captures":captures,**extra}
            (out/"QA.json").write_text(json.dumps(result,indent=2),encoding="utf-8");print(json.dumps({"passed":result["passed"],"failed":result["failed"],"captures":captures}),flush=True)
            if result["failed"]:raise RuntimeError("Workspace qualification failed; see QA.json")
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--html",required=True);p.add_argument("--out",required=True);p.add_argument("--iwer");p.add_argument("--chrome")
    a=p.parse_args();run(a.html,a.out,a.iwer,a.chrome)
