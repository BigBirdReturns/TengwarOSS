"""Exercise the live operator workflow against a real server and a real Chromium renderer."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import tempfile
import threading

from playwright.sync_api import sync_playwright

from serve_workspace import Server, Workspace, handler_for


@contextmanager
def test_server(html, root, token, url):
    if url:
        yield url
        return
    workspace = Workspace(None, root / "workspace.json", html)
    server = Server(("127.0.0.1", 0), handler_for(workspace, token=token))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/index.html?shared=1"
    finally:
        server.shutdown()
        server.server_close()


def run(html, out, iwer=None, chrome=None, url=None, token=None):
    html = Path(html).resolve()
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if hasattr(os, "sched_getaffinity"):
        os.sched_setaffinity(0, sorted(os.sched_getaffinity(0))[:4])
    results = []
    errors = []
    captures = []
    token = token or secrets.token_urlsafe(32)

    def check(label, condition, detail=None):
        item = {"check": label, "passed": bool(condition), "detail": detail}
        results.append(item)
        print(json.dumps(item), flush=True)
        if not condition:
            raise AssertionError(label)

    def capture(page, name):
        page.screenshot(path=str(out / name), animations="disabled")
        captures.append(name)

    def live(page):
        return page.evaluate("window.SURVEY_VIEW.live")

    def wait_frame(page, camera=None):
        page.wait_for_function(
            """camera => {
                const view = window.SURVEY_VIEW?.live;
                return view?.frame && view.frame === view.displayedFrame &&
                    (!camera || view.camera === camera) &&
                    document.getElementById('liveImage').naturalWidth > 0;
            }""",
            arg=camera,
            timeout=30000,
        )

    def opened(page, url, live_ready=True):
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url, wait_until="load", timeout=90000)
        if live_ready:
            page.wait_for_function(
                "window.SURVEY_VIEW?.ready && window.SURVEY_VIEW.live.open && window.SURVEY_VIEW.live.connection==='online'",
                timeout=60000,
            )
            wait_frame(page)

    def request(page, prompt):
        page.locator("#liveQuery").fill(prompt)
        page.locator("#liveSubmit").click()

    with tempfile.TemporaryDirectory(prefix="workspace-live-qa-", dir=out) as root, test_server(html, Path(root), token, url) as endpoint:
        join = endpoint + "#token=" + token
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    executable_path=chrome or shutil.which("google-chrome"),
                    chromium_sandbox=True,
                    headless=True,
                    args=["--use-angle=swiftshader","--renderer-process-limit=1","--num-raster-threads=1","--disable-background-networking"],
                )
                first = browser.new_context(viewport={"width":1440,"height":1000})
                try:
                    a = first.new_page()
                    b = first.new_page()
                    opened(a, endpoint, live_ready=False)
                    a.locator("#liveAuth").wait_for(state="visible", timeout=20000)
                    check("Unauthenticated landing has no source data",
                          a.evaluate("JSON.parse(document.getElementById('survey-data').textContent).layers.length") == 0)
                    a.locator("#liveToken").fill(token)
                    a.locator("#liveAuth button").click()
                    a.wait_for_function("window.SURVEY_VIEW?.live?.connection === 'online'", timeout=60000)
                    wait_frame(a)
                    opened(b, join)
                    original = live(a)
                    check("Authenticated operators see the same session, with independent view labels",
                          original["session"] == live(b)["session"] and original["operator"] != live(b)["operator"])
                    check("Session token removed from browser address", "#token=" not in a.url and "#token=" not in b.url)
                    check("Site sensors follow exact bound survey and ENU transform",
                          original["aligned"] and original["coordinates"]["layer_id"] ==
                          a.evaluate("window.SURVEY_VIEW.activeLayer") and original["markers"] and
                          all(m["xyz"] == [m["enu"][0], m["enu"][2], -m["enu"][1]] for m in original["markers"]))
                    capture(a, "site-live.png")

                    a.locator("#liveCamera").select_option("site-thermal")
                    wait_frame(a, "site-thermal")
                    latest = live(a)["frame"]
                    a.locator("#liveBack").click()
                    a.locator("#liveBack").click()
                    wait_frame(a, "site-thermal")
                    prior = live(a)["frame"]
                    check("Camera source and retained history select real alternate images",
                          prior != latest and not live(a)["following"] and "°C" in a.locator("#liveReading").inner_text(),
                          {"live_before_navigation":latest,"replayed":prior})
                    a.locator("#livePlay").click()
                    a.wait_for_function("(prior) => window.SURVEY_VIEW.live.frame !== prior", arg=prior)
                    a.locator("#liveFollow").click()
                    check("Live-follow resumes the selected source", live(a)["following"])
                    a.wait_for_function("(latest) => window.SURVEY_VIEW.live.frame !== latest", arg=latest, timeout=12000)
                    wait_frame(a, "site-thermal")

                    request(a, "Inspect the roof and the service yard")
                    a.locator("#liveClarification button").first.wait_for(state="visible")
                    check("Ambiguous request requires an explicit choice", a.locator("#liveClarification button").count() == 2)
                    a.locator("#liveClarification button").get_by_text("Roof", exact=True).click()
                    a.locator("#liveProposal").wait_for(state="visible")
                    a.locator("#liveCancel").click()
                    a.wait_for_function("document.getElementById('liveProposal').hidden")
                    check("Cancellation leaves zero committed findings", live(a)["findings"] == 0 and live(b)["findings"] == 0)

                    a.locator("#liveFollow").click()
                    request(a, "Check the roof for heat loss")
                    a.locator("#liveProposal").wait_for(state="visible")
                    wait_frame(a, "site-thermal")
                    proposal_frame_id = live(a)["frame"]
                    a.locator("#liveCommit").click()
                    a.wait_for_function("window.SURVEY_VIEW.live.activity?.status === 'running'")
                    check("Confirmed inspection displays active progress", a.locator("#liveActivityPhase").is_visible())
                    a.locator("#liveFindings button").first.wait_for(state="visible")
                    a.wait_for_function("window.SURVEY_VIEW.live.activity?.status === 'completed'")
                    evidence_id = live(a)["activity"]["frame_id"]
                    check("Completed inspection has a fresh post-approval frame", evidence_id != proposal_frame_id)
                    b.locator("#liveFindings button").first.wait_for(state="visible")
                    b.locator("#liveFindings button").first.click()
                    wait_frame(b, "site-thermal")
                    check("A confirmed finding reaches the second operator and reopens the exact frame",
                          live(b)["frame"] == evidence_id and live(b)["findings"] == 1)
                    check("Image-linked finding has a 3D marker", any(m["key"].startswith("finding:") for m in live(b)["markers"]))
                    capture(b, "shared-thermal-finding.png")

                    a.locator("#liveRecordDetails summary").click()
                    a.locator("#liveFollow").click()
                    wait_frame(a,"site-thermal")
                    recording_start = live(a)["frame"]
                    a.locator("#liveRecord").click()
                    a.wait_for_function("(frame) => window.SURVEY_VIEW.live.displayedFrame !== frame",arg=recording_start,timeout=15000)
                    a.wait_for_timeout(500)
                    a.locator("#liveRecordStop").click()
                    a.locator("#liveRecordingPlayback").wait_for(state="visible")
                    check("Camera video exposes native WebM playback and source receipt",
                          a.locator("#liveRecordingDownload").is_visible() and a.locator("#liveRecordingReceipt").is_visible())
                    a.locator("#liveShareRecording").click()
                    b.locator("#liveSharedRecordings").wait_for(state="visible")
                    b.locator("#liveSharedRecordings summary").click()
                    b.locator("#liveRecordingList button").first.click()
                    b.locator("#liveSharedPlayback").wait_for(state="visible")
                    b.wait_for_function("document.getElementById('liveSharedPlayback').videoWidth > 0")
                    check("Peer operator can decode and play the verified shared WebM", live(b)["recordings"] == 1)
                    capture(b,"shared-recorded-video.png")

                    b.route("**/api/live", lambda route: route.abort())
                    b.wait_for_function("window.SURVEY_VIEW.live.connection === 'offline'")
                    check("Disconnect pauses changes and retains shared finding", b.locator("#liveSubmit").is_disabled() and live(b)["findings"] == 1)
                    b.unroute("**/api/live")
                    if live(b)["connection"] == "offline":
                        b.locator("#liveRetry").click()
                    b.wait_for_function("window.SURVEY_VIEW.live.connection === 'online'")

                    a.locator("#liveScenario").select_option("marine")
                    wait_frame(a, "marine-camera")
                    check("Marine simulation uses a detached frame and keeps peer on site",
                          live(a)["coordinates"]["kind"] == "fictional-local-enu" and
                          live(a)["coordinates"]["layer_id"] is None and live(b)["scenario"] == "site")
                    request(a, "Inspect the pier")
                    a.locator("#liveProposal").wait_for(state="visible")
                    a.locator("#liveCommit").click()
                    a.locator("#liveFindings button").first.wait_for(state="visible")
                    capture(a, "marine-finding.png")
                    a.set_viewport_size({"width":390,"height":844})
                    check("Live workspace fits mobile width", a.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"))
                    capture(a, "live-mobile.png")

                    a.reload(wait_until="load", timeout=90000)
                    a.wait_for_function("window.SURVEY_VIEW?.live?.connection === 'online'")
                    check("Session reconnects after reload without a fragment", "#token=" not in a.url)
                    a.locator("#liveScenario").select_option("marine")
                    a.locator("#liveFindings button").first.wait_for(state="visible")
                    check("Marine finding survives frontend reload", live(a)["findings"] == 1)
                    a.locator("#modeSurvey").click()
                    check("Completed survey and original photographs remain inspectable",
                          a.locator("#surveyPanel").is_visible() and a.locator("#film").is_visible() and
                          a.locator("#addNote").is_visible())
                    a.locator("#modeLive").click()
                    a.locator("#liveDemoFeeds").click()
                    a.wait_for_function("window.SURVEY_VIEW.live.observations > 0")
                    b.wait_for_function("window.SURVEY_VIEW.live.observations > 0")
                    check("Shared simulated feeds populate live source lists and 3D markers",
                          a.locator("#liveObservations button").count() > 0 and
                          b.locator("#liveObservations button").count() > 0 and
                          any(m["key"].startswith("protocol:") for m in live(a)["markers"]))
                except Exception:
                    try:
                        details = a.evaluate("""() => Object.fromEntries(['liveAuth','livePanel','liveStatus','modePicker'].map(id => {
                            const el = document.getElementById(id), r = el.getBoundingClientRect();
                            return [id,{hidden:el.hidden,text:el.textContent.trim().slice(0,120),display:getComputedStyle(el).display,size:[r.width,r.height]}];
                        }))""")
                        print(json.dumps({"failure_state": details, "javascript_errors": errors}), flush=True)
                        capture(a,"live-browser-failure.png")
                    except Exception:
                        pass
                    raise
                finally:
                    first.close()

                if iwer:
                    xr = browser.new_context(viewport={"width":1100,"height":850})
                    xr.add_init_script(script=Path(iwer).read_text() + """
                        window.__qaXR = new IWER.XRDevice(IWER.metaQuest3,{stereoEnabled:true});
                        window.__qaXR.installRuntime({forceInstall:true});
                        window.__qaXR.position.set(0,1.65,0);
                        window.__qaXR.quaternion.set(-Math.sin(.15),0,0,Math.cos(.15));
                    """)
                    try:
                        page = xr.new_page()
                        opened(page,join)
                        page.wait_for_function("window.SURVEY_VIEW.xr.supported")
                        page.locator("#liveFindings button").first.click()
                        wait_frame(page,"site-thermal")
                        page.locator("#xr").click()
                        page.wait_for_function("window.SURVEY_VIEW.xr.active && window.SURVEY_VIEW.xr.frames >= 3",timeout=60000)
                        state = page.evaluate("window.SURVEY_VIEW")
                        check("Emulated headset renders stereo live geometry and paired evidence image",
                              state["xr"]["views"] == 2 and state["live"]["aligned"] and
                              state["xr"]["liveFrame"] == state["live"]["frame"] and
                              any(m["key"].startswith("finding:") for m in state["live"]["markers"]),
                              state["xr"])
                        capture(page, "live-xr-emulated.png")
                        page.evaluate("""() => {
                            window.__qaXR.controllers.right.position.set(.7,1.62,0);
                            window.__qaXR.controllers.right.quaternion.set(0,0,0,1);
                        }""")
                        page.wait_for_timeout(300)
                        page.evaluate("window.__qaXR.controllers.right.updateButtonValue('trigger',1)")
                        page.wait_for_timeout(300)
                        page.evaluate("window.__qaXR.controllers.right.updateButtonValue('trigger',0)")
                        page.wait_for_function("!window.SURVEY_VIEW.xr.active && window.SURVEY_VIEW.xr.ends === 1")
                        check("XR exit restores the desktop shared scene", live(page)["open"] and live(page)["aligned"])
                    finally:
                        xr.close()

                sha_context = browser.new_context(viewport={"width":1024,"height":760})
                sha_context.add_init_script("Object.defineProperty(window.crypto,'subtle',{value:undefined})")
                try:
                    page = sha_context.new_page()
                    opened(page,join)
                    check("Browser fallback verifies source and image SHA-256 without SubtleCrypto",
                          page.evaluate("!window.crypto.subtle && window.SURVEY_VIEW.ready") and
                          bool(live(page)["displayedFrame"]))
                finally:
                    sha_context.close()
                check("Browser raises no JavaScript errors", not errors, errors)
                browser.close()
        finally:
            summary = {
                "html_sha256": sha256(html.read_bytes()).hexdigest(),
                "checks": results,
                "captures": captures,
                "javascript_errors": errors,
                "headset_hardware_qualified": False,
            }
            (out / "live-browser-qa.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--iwer")
    parser.add_argument("--chrome")
    parser.add_argument("--url", help="An isolated protected test workspace URL, including ?shared=1")
    parser.add_argument("--token-file", help="Read protected test workspace bearer from this file")
    options = parser.parse_args()
    if bool(options.url) != bool(options.token_file):
        parser.error("--url and --token-file must be supplied together")
    token = Path(options.token_file).read_text().strip() if options.token_file else None
    run(options.html, options.out, options.iwer, options.chrome, options.url, token)
