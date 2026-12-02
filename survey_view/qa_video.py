"""Exercise real Chromium WebM encoding and decoding of changing camera pixels."""

import argparse
import base64
import hashlib
import json
from pathlib import Path

from playwright.sync_api import sync_playwright


HTML = """<!doctype html><img id="image" hidden>
<button id="record">Record</button><button id="stop">Stop</button>
<p id="status"></p><video id="playback" muted controls preload="auto" hidden></video>
<a id="download" hidden>Download</a><a id="receipt" hidden>Receipt</a>"""


def sample(identity, color, captured):
    raw = (f'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80">'
           f'<rect width="120" height="80" fill="{color}"/></svg>').encode()
    url = "data:image/svg+xml;base64," + base64.b64encode(raw).decode()
    return {"id": identity, "camera_id": "camera-qa", "captured_utc": captured,
            "sha256": hashlib.sha256(raw).hexdigest(), "url": url}


def measure(chrome):
    first = sample("camera-qa-frame-1", "#d80c22", "2026-12-01T10:00:00.000Z")
    second = sample("camera-qa-frame-2", "#1bc28a", "2026-12-01T10:00:04.000Z")
    with sync_playwright() as tools:
        browser = tools.chromium.launch(executable_path=chrome, headless=True, chromium_sandbox=True)
        page = browser.new_page()
        page.route("http://127.0.0.1:9876/", lambda route: route.fulfill(
            content_type="text/html", body=HTML))
        page.goto("http://127.0.0.1:9876/")
        page.add_script_tag(path=Path(__file__).with_name("video_capture.js"))
        page.evaluate("""() => {
            const e = id => document.getElementById(id);
            window.qaCapture = createLiveVideoCapture({
                image:e("image"), recordButton:e("record"), stopButton:e("stop"),
                status:e("status"), playback:e("playback"), download:e("download"), receipt:e("receipt")
            });
            window.qaPresent = async frame => {
                const image = e("image");
                image.src = frame.url;
                image.dataset.frameId = frame.id;
                image.hidden = false;
                await window.qaCapture.observeFrame(frame);
            };
        }""")
        assert page.locator("#record").is_disabled()
        page.evaluate("qaPresent", first)
        page.locator("#record").click()
        page.wait_for_timeout(1200)
        page.evaluate("qaPresent", second)
        page.wait_for_timeout(1400)
        page.locator("#stop").click()
        page.wait_for_function("() => !!qaCapture.getRecording()")
        result = page.evaluate("""async () => {
            const {blob, ...metadata} = qaCapture.getRecording();
            const video = document.getElementById("playback");
            const canvas = document.createElement("canvas");
            canvas.width = canvas.height = 1;
            const context = canvas.getContext("2d", {willReadFrequently:true});
            const switchAt = metadata.frames[1].video_offset_ms / 1000;
            await video.play();
            const samples = await new Promise((resolve, reject) => {
                let before, after;
                const timestamps = [];
                const timeout = setTimeout(() => reject(Error("Playback did not decode both camera frames")), 8000);
                function frame(_, time) {
                    timestamps.push(time.mediaTime);
                    context.drawImage(video, Math.floor(video.videoWidth/2), Math.floor(video.videoHeight/2),
                                      1, 1, 0, 0, 1, 1);
                    const rgb = Array.from(context.getImageData(0,0,1,1).data).slice(0,3);
                    if (time.mediaTime >= .2 && time.mediaTime < switchAt - .15) before ||= rgb;
                    if (time.mediaTime > switchAt + .2) after ||= rgb;
                    if (before && after && time.mediaTime > metadata.duration_ms / 1000 - .35) {
                        clearTimeout(timeout);
                        resolve({before, after, decoded_frames:timestamps.length,
                                 decoded_fps:(timestamps.length - 1) / (timestamps.at(-1) - timestamps[0])});
                    }
                    else video.requestVideoFrameCallback(frame);
                }
                video.requestVideoFrameCallback(frame);
            });
            video.pause();
            const bytes = new Uint8Array(await blob.arrayBuffer());
            const receipt = await (await fetch(document.getElementById("receipt").href)).json();
            const digest = await crypto.subtle.digest("SHA-256", bytes);
            return {metadata, receipt, samples, codec:video.canPlayType("video/webm"),
                header:Array.from(bytes.slice(0,4)),
                digest:Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2,"0")).join("")};
        }""")
        browser.close()

    recording = result["metadata"]
    assert recording["mime_type"] == "video/webm"
    assert recording["playback_fps"] == 10
    assert 2000 <= recording["duration_ms"] <= 5000
    assert result["codec"] in ("maybe", "probably")
    assert result["header"] == [0x1A, 0x45, 0xDF, 0xA3]
    assert recording["sha256"] == result["digest"] == result["receipt"]["sha256"]
    assert result["receipt"]["frames"] == recording["frames"]
    assert 8 <= result["samples"]["decoded_fps"] <= 12
    assert len(recording["frames"]) == 2
    assert recording["frames"][0]["video_offset_ms"] == 0
    assert 950 <= recording["frames"][1]["video_offset_ms"] < 2200
    for recorded, expected in zip(recording["frames"], (first, second)):
        assert all(recorded[key] == expected[key] for key in ("id", "captured_utc", "sha256"))
    for key, expected in (("before", (216, 12, 34)), ("after", (27, 194, 138))):
        assert max(abs(actual - channel) for actual, channel in zip(result["samples"][key], expected)) < 30
    return {key: result[key] for key in ("metadata", "samples", "header", "digest")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chrome")
    args = parser.parse_args()
    print(json.dumps(measure(args.chrome), indent=2))
