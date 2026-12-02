/* Encode the verified image sequence already displayed by the civilian camera panel. */
(function () {
    "use strict";

    const FPS = 10;
    const MAX_DURATION_MS = 60_000;
    const MAX_BYTES = 8 * 1024 * 1024;
    const MAX_FRAMES = 128;
    const MIME = "video/webm";

    async function sha256(bytes) {
        const result = await globalThis.crypto.subtle.digest("SHA-256", bytes);
        return Array.from(new Uint8Array(result), value => value.toString(16).padStart(2, "0")).join("");
    }

    globalThis.createLiveVideoCapture = function ({
        image, recordButton, stopButton, status, playback, download, receipt, digest = sha256, onRecording
    }) {
        if (![image, recordButton, stopButton, status, playback, download].every(Boolean)) return null;

        const source = document.createElement("canvas");
        const output = document.createElement("canvas");
        const sourceContext = source.getContext("2d", {alpha:false});
        const outputContext = output.getContext("2d", {alpha:false});
        const codec = typeof MediaRecorder !== "undefined" && typeof output.captureStream === "function" &&
            ["video/webm;codecs=vp8", "video/webm;codecs=vp9", MIME].find(type => MediaRecorder.isTypeSupported(type));

        let current = null, active = null, lastRecording = null;
        let observation = 0, videoUrl = null, receiptUrl = null;

        function controls(message) {
            recordButton.disabled = !codec || !current || !!active;
            stopButton.disabled = !active || active.finishing;
            if (message !== undefined) status.textContent = message;
        }

        function stop(reason) {
            if (!active || active.finishing) return;
            const session = active;
            session.finishing = true;
            session.endedUtc = new Date().toISOString();
            session.durationMs = Math.min(MAX_DURATION_MS, Math.round(performance.now() - session.startedMono));
            clearInterval(session.timer);
            clearTimeout(session.deadline);
            controls(reason || "Encoding WebM");
            if (session.recorder.state !== "inactive") session.recorder.stop();
        }

        function draw(session) {
            if (!current || active !== session || session.finishing) return;
            const previous = session.frames.at(-1);
            if (previous?.id !== current.id && session.frames.length >= MAX_FRAMES) {
                stop("Reached the source-frame limit. Encoding WebM");
                return;
            }
            const ratio = Math.min(output.width / source.width, output.height / source.height);
            const width = Math.round(source.width * ratio), height = Math.round(source.height * ratio);
            outputContext.fillStyle = "#000";
            outputContext.fillRect(0, 0, output.width, output.height);
            outputContext.drawImage(source, (output.width-width)/2, (output.height-height)/2, width, height);
            if (previous?.id !== current.id) {
                session.frames.push({
                    id: current.id,
                    captured_utc: current.captured_utc,
                    sha256: current.sha256,
                    video_offset_ms: previous ? Math.round(performance.now() - session.startedMono) : 0
                });
                controls("Recording WebM at 10 fps · " + session.frames.length + " source frame(s)");
            }
        }

        async function finish(session) {
            clearInterval(session.timer);
            clearTimeout(session.deadline);
            for (const track of session.stream.getTracks()) track.stop();
            try {
                if (session.failure) throw Error(session.failure);
                const blob = new Blob(session.chunks, {type:MIME});
                if (!blob.size || !session.frames.length) throw Error("No verified image was encoded");
                if (blob.size > MAX_BYTES) throw Error("WebM exceeded the 8 MiB recording limit");
                const sha = await digest(new Uint8Array(await blob.arrayBuffer()));
                if (active !== session) return;
                const detail = {
                    filename:"tengwaross-" + session.camera.replace(/[^A-Za-z0-9_-]/g, "-") + "-" +
                        session.startedUtc.replace(/[:.]/g, "-") + ".webm",
                    camera_id:session.camera,
                    mime_type:MIME,
                    bytes:blob.size,
                    sha256:sha,
                    started_utc:session.startedUtc,
                    ended_utc:session.endedUtc,
                    duration_ms:session.durationMs,
                    playback_fps:FPS,
                    frames:session.frames,
                    simulation:true
                };
                if (videoUrl) URL.revokeObjectURL(videoUrl);
                if (receiptUrl) URL.revokeObjectURL(receiptUrl);
                videoUrl = URL.createObjectURL(blob);
                playback.src = videoUrl;
                playback.hidden = false;
                playback.load();
                download.href = videoUrl;
                download.download = detail.filename;
                download.hidden = false;
                if (receipt) {
                    const data = JSON.stringify({schema:"civilian-camera-video-receipt-v1", ...detail}, null, 2);
                    receiptUrl = URL.createObjectURL(new Blob([data + "\n"], {type:"application/json"}));
                    receipt.href = receiptUrl;
                    receipt.download = detail.filename.replace(/\.webm$/, ".json");
                    receipt.hidden = false;
                }
                lastRecording = {blob, ...detail};
                controls("WebM ready · 10 fps · " + detail.frames.length + " source frame(s)");
                if (onRecording) onRecording(lastRecording);
            } catch (error) {
                controls(error.message || "WebM recording failed");
            } finally {
                if (active === session) active = null;
                controls();
            }
        }

        function start() {
            if (!codec || !current || active) return;
            const scale = Math.min(1, 640 / source.width, 360 / source.height);
            output.width = Math.max(2, Math.round(source.width * scale));
            output.height = Math.max(2, Math.round(source.height * scale));
            let stream;
            try {
                stream = output.captureStream(FPS);
                const recorder = new MediaRecorder(stream, {mimeType:codec, videoBitsPerSecond:650_000});
                const session = {
                    stream, recorder, camera:current.camera_id, chunks:[], bytes:0, frames:[],
                    startedMono:performance.now(), startedUtc:new Date().toISOString(), finishing:false
                };
                recorder.addEventListener("dataavailable", event => {
                    if (event.data.size === 0 || session.failure) return;
                    session.bytes += event.data.size;
                    if (session.bytes > MAX_BYTES) {
                        session.failure = "WebM exceeded the 8 MiB recording limit";
                        stop();
                    } else {
                        session.chunks.push(event.data);
                    }
                });
                recorder.addEventListener("error", event => {
                    session.failure = event.error?.message || "Browser video encoding failed";
                    stop();
                });
                recorder.addEventListener("stop", () => { void finish(session); });
                recorder.start(250);
                active = session;
                draw(session);
                session.timer = setInterval(() => draw(session), 1000 / FPS);
                session.deadline = setTimeout(() => stop("Reached the 60-second limit. Encoding WebM"), MAX_DURATION_MS);
                controls();
            } catch (error) {
                if (stream) for (const track of stream.getTracks()) track.stop();
                active = null;
                controls(error.message || "Browser could not start WebM recording");
            }
        }

        async function observeFrame(frame) {
            const ticket = ++observation;
            if (!frame || typeof frame.id !== "string" || typeof frame.camera_id !== "string" ||
                !/^[0-9a-f]{64}$/.test(frame.sha256) || !Number.isFinite(Date.parse(frame.captured_utc))) {
                clearFrame();
                return;
            }
            try {
                await image.decode();
                if (ticket !== observation) return;
                if (image.hidden || image.dataset.frameId !== frame.id || !image.naturalWidth || !image.naturalHeight) {
                    clearFrame();
                    return;
                }
                if (active && active.camera !== frame.camera_id) stop("Camera changed. Encoding WebM");
                source.width = image.naturalWidth;
                source.height = image.naturalHeight;
                sourceContext.drawImage(image, 0, 0);
                current = frame;
                controls(!active && !lastRecording ? "Ready to record WebM at 10 fps" : undefined);
            } catch (_) {
                if (ticket === observation) clearFrame();
            }
        }

        function clearFrame() {
            observation++;
            current = null;
            if (active) stop("Verified camera frame unavailable. Encoding WebM");
            else if (!lastRecording && codec) controls("Waiting for a verified camera frame");
            else controls();
        }

        recordButton.addEventListener("click", start);
        stopButton.addEventListener("click", () => stop());
        playback.addEventListener("error", () => {
            if (!playback.hidden) controls("This browser could not play the recorded WebM");
        });
        controls(codec ? "Waiting for a verified camera frame" : "WebM capture is unavailable in this browser");
        return {observeFrame, clearFrame, getRecording:() => lastRecording};
    };
}());
