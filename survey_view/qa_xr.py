"""Qualify the standard WebXR session path with pinned IWER, without headset claims."""
import argparse,hashlib,json,os,shutil,tempfile,threading,time,traceback
from pathlib import Path
from playwright.sync_api import sync_playwright
from serve_workspace import Workspace,Server,handler_for

def run(html,out,iwer,chrome=None):
    html=Path(html).resolve();out=Path(out).resolve();iwer=Path(iwer).resolve();out.mkdir(parents=True,exist_ok=True)
    if hasattr(os,"sched_getaffinity"):os.sched_setaffinity(0,sorted(os.sched_getaffinity(0))[:4])
    checks=[];errors=[];result={"schema":"survey-workspace-xr-qa-v1","html_sha256":hashlib.sha256(html.read_bytes()).hexdigest(),"emulator":{"name":"IWER","version":"2.9.0","sha256":hashlib.sha256(iwer.read_bytes()).hexdigest()},"hardware_qualified":False}
    def check(name,value,detail=None):
        r={"name":name,"pass":bool(value),"detail":detail};checks.append(r);print(json.dumps(r),flush=True)
        if not value:raise AssertionError(name)
    def state(page):return page.evaluate("window.SURVEY_VIEW")
    with tempfile.TemporaryDirectory(prefix="xr-state-",dir=out) as td:
        ws=Workspace(None,Path(td)/"state.json",html);server=Server(("127.0.0.1",0),handler_for(ws));threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                b=p.chromium.launch(executable_path=chrome or shutil.which("google-chrome"),headless=True,chromium_sandbox=True,args=["--use-angle=swiftshader"])
                result["browser_version"]=b.version
                c=b.new_context(viewport={"width":1100,"height":800})
                c.add_init_script(script=iwer.read_text()+"\nwindow.__qaXR=new IWER.XRDevice(IWER.metaQuest3,{stereoEnabled:true});window.__qaXR.installRuntime({forceInstall:true});window.__qaXR.position.set(0,1.65,0);window.__qaXR.quaternion.set(-Math.sin(.15),0,0,Math.cos(.15));")
                page=c.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
                try:
                    page.goto(f"http://127.0.0.1:{server.server_port}/",wait_until="load",timeout=90000)
                    page.wait_for_function("window.SURVEY_VIEW?.ready && window.SURVEY_VIEW.xr.supported",timeout=60000)
                    pre=state(page);result["before"]=pre
                    check("Pinned emulator exposes immersive-vr support",pre["xr"]["supported"])
                    page.locator("#xr").click()
                    page.wait_for_function("window.SURVEY_VIEW.xr.active && window.SURVEY_VIEW.xr.frames>=3",timeout=45000)
                    during=state(page);result["during"]=during
                    check("Immersive session renders two eye views",during["xr"]["views"]==2 and during["renderer"]["triangles"]>=during["faces"] and during["xr"]["starts"]==1,during["xr"])
                    check("Desktop and XR use identical scene and mesh objects",during["scene"]==pre["scene"] and during["geometry"]==pre["geometry"] and during["activeLayer"]==pre["activeLayer"])
                    (out/"xr-emulated-stereo.png").write_bytes(page.screenshot(full_page=True))
                    page.evaluate("window.__qaXR.position.set(.2,1.65,0)")
                    page.wait_for_function("window.SURVEY_VIEW.xr.pose.position[0]>.19",timeout=15000)
                    check("Headset pose change reaches rendered session",state(page)["xr"]["frames"]>during["xr"]["frames"],state(page)["xr"]["pose"])
                    page.evaluate("window.__qaXR.controllers.right.position.set(.7,1.62,0);window.__qaXR.controllers.right.quaternion.set(0,0,0,1)")
                    page.wait_for_timeout(300);page.evaluate("window.__qaXR.controllers.right.updateButtonValue('trigger',1)")
                    page.wait_for_timeout(300);page.evaluate("window.__qaXR.controllers.right.updateButtonValue('trigger',0)")
                    page.wait_for_function("!window.SURVEY_VIEW.xr.active && window.SURVEY_VIEW.xr.ends===1",timeout=15000)
                    post=state(page);result["after"]=post
                    check("Controller select exits immersive session",post["xr"]["tableScale"]==1 and post["renderer"]["triangles"]>=post["faces"],post["xr"])
                    page.locator("#top").click();check("Desktop input works after XR exit",state(page)["view"]["phi"]<.01)
                    check("No uncaught browser errors",not errors,errors)
                    (out/"xr-restored-desktop.png").write_bytes(page.screenshot(full_page=True))
                except Exception as e:
                    result["failure"]=str(e);result["traceback"]=traceback.format_exc();print(result["traceback"],flush=True)
                    try:result["last_state"]=state(page);result["message"]=page.locator("#message").inner_text()
                    except:pass
                finally:b.close()
        finally:
            server.shutdown();server.server_close()
            result.update(checks=checks,errors=errors,passed=sum(x["pass"] for x in checks),failed=sum(not x["pass"] for x in checks)+(1 if "failure" in result and all(x["pass"] for x in checks) else 0))
            (out/"XR-QA.json").write_text(json.dumps(result,indent=2));print(json.dumps({"passed":result["passed"],"failed":result["failed"],"message":result.get("message")}),flush=True)
    if result["failed"]:raise RuntimeError("XR qualification failed")
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--html",required=True);p.add_argument("--out",required=True);p.add_argument("--iwer",required=True);p.add_argument("--chrome")
    a=p.parse_args();run(a.html,a.out,a.iwer,a.chrome)
