"""Exercise the delivered survey viewer through real browser input."""
import argparse,json,time
from pathlib import Path
from playwright.sync_api import sync_playwright

def run(html,out):
    html=Path(html).resolve();out=Path(out).resolve();out.mkdir(parents=True,exist_ok=True)
    checks=[];errors=[];network=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True,chromium_sandbox=True,args=["--use-angle=swiftshader"])
        context=browser.new_context(viewport={"width":1440,"height":1000},device_scale_factor=1,accept_downloads=True)
        page=context.new_page()
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.on("request",lambda r:network.append(r.url) if r.url.startswith(("http://","https://")) else None)
        page.goto(html.as_uri(),wait_until="load");page.wait_for_function("window.SURVEY_VIEW && window.SURVEY_VIEW.ready",timeout=45000)
        decoded=page.evaluate("async()=>{const urls=Array.from(document.querySelectorAll('.thumb img')).map(x=>x.src);await Promise.all(urls.map(async src=>{const im=new Image();im.src=src;await im.decode();if(!im.naturalWidth)throw Error('Empty photo');}));return urls.length;}")
        initial=page.evaluate("window.SURVEY_VIEW");initial_north=page.locator(".north svg").evaluate("x=>x.style.transform")
        def check(name,cond,detail=None):
            checks.append({"name":name,"pass":bool(cond),"detail":detail})
            if not cond:raise AssertionError(name)
        check("3D model renders on first open",initial["renderer"]["triangles"]>0 or initial["renderer"]["points"]>0,initial["renderer"])
        check("Source photographs decode",decoded==initial["frames"],initial["frames"])
        (out/"survey-3d.png").write_bytes(page.screenshot(full_page=True))
        rect=page.locator("#view canvas").bounding_box();x=rect["x"]+rect["width"]*.55;y=rect["y"]+rect["height"]*.55
        page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+100,y+35,steps=8);page.mouse.up()
        moved=page.evaluate("window.SURVEY_VIEW")
        check("Orbit responds to pointer drag",abs(moved["view"]["theta"]-initial["view"]["theta"])>.2)
        check("Compass follows geographic north while orbiting",page.locator(".north svg").evaluate("x=>x.style.transform")!=initial_north)
        r=moved["view"]["radius"];page.mouse.wheel(0,-220);page.wait_for_timeout(150)
        check("Wheel changes zoom",page.evaluate("window.SURVEY_VIEW.view.radius")<r)
        page.locator("#top").click()
        check("Map view is nadir",page.evaluate("window.SURVEY_VIEW.view.phi")<.01)
        (out/"survey-map.png").write_bytes(page.screenshot(full_page=True))
        page.locator("#cameras").click();check("Camera overlay can be hidden",page.evaluate("!window.SURVEY_VIEW.cameras"))
        page.locator("#cameras").click();page.locator("#points").click();check("Reconstructed surface points can be inspected",page.evaluate("window.SURVEY_VIEW.points"))
        page.locator("#points").click();page.locator("#home").click()
        i=min(7,initial["frames"]-1);page.locator(".thumb").nth(i).click()
        page.wait_for_function("document.getElementById('photo').complete && document.getElementById('photo').naturalWidth>0")
        check("Selecting a photograph selects its camera",page.evaluate("window.SURVEY_VIEW.selected")==i)
        check("Photo selection updates metadata",str(i+1).zfill(2) in page.locator("#photoTitle").inner_text(),page.locator("#photoTitle").inner_text())
        recorded_t=page.evaluate("(i)=>{const d=JSON.parse(document.getElementById('survey-data').textContent);const m=d.model||JSON.parse(d.layers.find(x=>x.source.id===window.SURVEY_VIEW.activeLayer).model_text);return m.cameras[i].t;}",i)
        check("Photo time preserves recorded flight time",page.locator("#photoTime").inner_text()==f"Flight +{recorded_t:.1f} s",recorded_t)
        (out/"survey-photo.png").write_bytes(page.screenshot(full_page=True))
        with page.expect_download() as downloaded:page.locator("#downloadModel").click()
        target=out/"downloaded-survey-model.json";downloaded.value.save_as(str(target))
        model=json.loads(target.read_text())
        check("Model download preserves actual geometry",len(model["vertices"])==initial["vertices"] and len(model.get("faces",[]))==initial["faces"])
        page.set_viewport_size({"width":390,"height":844});page.wait_for_timeout(200)
        (out/"survey-mobile.png").write_bytes(page.screenshot(full_page=True))
        check("Narrow layout has no horizontal overflow",page.evaluate("document.documentElement.scrollWidth<=window.innerWidth+1"))
        check("No page errors",not errors,errors);check("No network dependencies",not network,network)
        state=page.evaluate("window.SURVEY_VIEW")
        result={"schema":"survey-view-qa-v1","html":str(html),"checks":checks,"passed":sum(c["pass"] for c in checks),"failed":sum(not c["pass"] for c in checks),"initial":initial,"final":state,"errors":errors,"network":network,"captures":["survey-3d.png","survey-map.png","survey-photo.png","survey-mobile.png"]}
        (out/"QA.json").write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2));browser.close()
    return result

if __name__=="__main__":
    a=argparse.ArgumentParser(description=__doc__);a.add_argument("--html",required=True);a.add_argument("--out",required=True);x=a.parse_args();run(x.html,x.out)
