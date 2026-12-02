function createLiveView({world, focusLayer, currentLayer, layerById, reframe, redraw, fitScene, locate, getXRActive, showXRFrame, restoreXRPhoto}) {
    const labels = {
        site:["Check the roof for heat loss","Mark the hot area","Show recent findings"],
        marine:["Inspect the pier","Mark the hull observation","Show recent findings"],
    };
    const colors = {sensor:0x58d5b5, finding:0xffc984, protocol:0x9ea8ff};
    const title = value => String(value || "").replace(/[_-]/g, " ");
    const utc = value => value ? value.replace("T", " ").replace(/\.\d+(?:Z|\+00:00)$/, " UTC").replace(/(?:Z|\+00:00)$/, " UTC") : "";
    const enu = point => Array.isArray(point) && point.length === 3 && point.every(finite) ? point : null;
    const xyz = ([e,n,u]) => new THREE.Vector3(e,u,-n);
    const fmtEnu = point => enu(point) ? point.map(v => fmt(v,1)).join(" / ") + " m ENU" : "";
    const labelFor = (frame, area) => area?.targets?.find(item => item.id === frame.target_id)?.label || title(frame.target_id);
    const sceneGroup = new THREE.Group();
    sceneGroup.name = "Simulated live inspection";
    sceneGroup.visible = false;
    world.add(sceneGroup);
    const stage = new THREE.Group(), marks = new THREE.Group();
    const axisGeometry = new THREE.BufferGeometry(), sampleRay = new THREE.Line(axisGeometry,new THREE.LineBasicMaterial({
        color:colors.sensor,transparent:true,opacity:.52,
    }));
    axisGeometry.setAttribute("position",new THREE.BufferAttribute(new Float32Array(6),3));
    sampleRay.frustumCulled = false;
    sampleRay.visible = false;
    sceneGroup.add(stage, marks, sampleRay);
    const markerGeo = {
        sensor: new THREE.OctahedronGeometry(1),
        finding: new THREE.SphereGeometry(1, 12, 8),
        protocol: new THREE.BoxGeometry(1.4, 1.4, 1.4),
    };
    const markerMat = Object.fromEntries(Object.entries(colors).map(([key,value]) => [key, new THREE.MeshBasicMaterial({color:value})]));
    const markers = new Map(), entries = new Map();
    const operatorKey = storageKey + ":operator";
    const videoCapture = window.createLiveVideoCapture?.({
        image:$("liveImage"),recordButton:$("liveRecord"),stopButton:$("liveRecordStop"),
        status:$("liveRecordingStatus"),playback:$("liveRecordingPlayback"),download:$("liveRecordingDownload"),
        receipt:$("liveRecordingReceipt"),digest:hash,onRecording:syncRecordingControls,
    });
    let operator = "Operator " + uid().slice(-6);
    try {
        operator = sessionStorage.getItem(operatorKey) || operator;
        sessionStorage.setItem(operatorKey, operator);
    } catch (_) {}
    let state = null, connection = "connecting", enabled = false, open = false, modeChosen = false, polling = false, busy = false;
    let scenarioId = "site", cameraId = null, frameId = null, imageId = null, imageRequest = 0, imageUrl = null;
    let following = true, playback = null, proposalId = null, pickedFinding = null, pickedObservation = null, attempt = null;
    let stageArea = null, previousLayer = null, trackedActivityId = null, viewedActivityId = null;
    let sharing = false, selectedClip = null, clipUrl = null, clipRequest = 0, demoRequestId = null;
    const sharedIds = new Map(), shareAttempts = new WeakMap();
    const scenario = () => state?.scenarios.find(s => s.id === scenarioId);
    const cameraList = () => state?.cameras.filter(c => c.scenario === scenarioId) || [];
    const frames = () => (state?.frames || []).filter(f => f.scenario === scenarioId && f.camera_id === cameraId).slice().reverse();
    const currentFrame = () => state?.frames.find(f => f.id === frameId);
    const findings = () => state?.findings.filter(f => f.scenario === scenarioId).slice().reverse() || [];
    const observations = () => state?.observations.filter(o => !o.scenario || o.scenario === scenarioId) || [];
    const selectedProposal = () => state?.proposals.find(p => p.id === proposalId);
    const activities = () => state?.activities?.filter(a => a.scenario === scenarioId) || [];
    const selectedActivity = () => activities().find(a => a.id === (viewedActivityId || trackedActivityId)) ||
        activities().find(a => a.status === "running");
    const aligned = () => !!scenario() && (scenario().coordinate_frame?.kind === "fictional-local-enu" ||
        scenario().coordinate_frame?.layer_id === currentLayer()?.id);
    const marine = () => scenario()?.coordinate_frame?.kind === "fictional-local-enu";
    function setConnection(value) {
        connection = value;
        const names = {connecting:"Connecting to shared session", online:"Shared simulation live", offline:"Offline · showing retained data", auth:"Session access required"};
        $("liveStatus").dataset.state = value;
        $("liveStatus").textContent = names[value];
        $("liveRetry").hidden = value !== "offline";
        $("liveRetry").disabled = polling;
        $("liveAuth").hidden = value !== "auth" || !open;
        controls();
    }
    function controls() {
        $("liveSubmit").disabled = busy || connection !== "online";
        $("liveCancel").disabled = busy || connection !== "online";
        $("liveCommit").disabled = $("liveCancel").disabled || frameId !== selectedProposal()?.frame_id ||
            $("liveImage").dataset.frameId !== frameId;
        $("liveStopActivity").disabled = busy || connection !== "online";
        $("liveDemoFeeds").disabled = busy || connection !== "online";
        $("liveCamera").disabled = !cameraList().length;
        $("liveScenario").disabled = !state?.scenarios.length;
        syncRecordingControls();
    }
    function toggle(mode, picked = true) {
        if(picked) modeChosen = true;
        if(mode === open && picked) return;
        if(mode && !open) {
            previousLayer = currentLayer()?.id;
            annotateArmed = false;
            $("addNote").classList.remove("on");
            $("viewInstruction").textContent = "Select a sensor or finding";
        }
        open = mode;
        for(const id of ["livePanel","liveTimeline","liveHud","liveMetricbar"]) $(id).hidden = !open;
        for(const id of ["surveyPanel","surveyFilmHead","film","addNote","surveyMetricbar"]) $(id).hidden = open;
        $("workspaceLayout").classList.toggle("live-active", open);
        $("workspaceTitle").textContent = open ? "Inspection workspace" : "Survey workspace";
        $("fit").textContent = open ? "Fit inspection" : "Fit survey";
        $("modeLive").setAttribute("aria-pressed", open);
        $("modeSurvey").setAttribute("aria-pressed", !open);
        $("liveAuth").hidden = connection !== "auth" || !open;
        $("viewInstruction").textContent = open ? "Select a sensor or finding" : "Select a camera or photograph";
        if(open) {
            const id = scenario()?.coordinate_frame?.layer_id;
            if(id && id !== currentLayer()?.id) focusLayer(id);
            else if(currentLayer()) reframe();
            render();
            fitScene();
        } else {
            stopPlayback();
            videoCapture?.clearFrame();
            imageId = null;
            imageRequest++;
            resetSharedPlayback();
            clearStage();
            sceneGroup.visible = false;
            reframe();
            if(previousLayer && previousLayer !== currentLayer()?.id && layerById(previousLayer)) focusLayer(previousLayer);
            else fitScene();
            if(getXRActive()) restoreXRPhoto();
            for(const id of ["surface","points","cameras"]) $(id).hidden = false;
            const source = currentLayer()?.info;
            $("subtitle").textContent = source?.name || "Image-derived surface and recorded source cameras";
            $("captureBadge").textContent = source?.capture_label || "COMPLETED STATIC SURVEY";
        }
    }
    function switchScenario(id) {
        if(!state?.scenarios.some(s => s.id === id) || id === scenarioId) return;
        scenarioId = id;
        videoCapture?.clearFrame();
        resetSharedPlayback();
        $("liveRecordDetails").open = false;
        $("liveSharedRecordings").open = false;
        viewedActivityId = null;
        cameraId = frameId = pickedFinding = pickedObservation = null;
        proposalId = state.proposals.find(p => p.scenario === id && p.status === "proposed" && p.operator_id === operator)?.id || null;
        following = true;
        stopPlayback();
        clearFeedback();
        if(scenario().coordinate_frame?.layer_id) focusLayer(scenario().coordinate_frame.layer_id);
        reframe();
        render();
        fitScene();
    }
    function setOptions(select, choices, value) {
        const key = JSON.stringify(choices);
        if(select.dataset.options !== key) {
            select.replaceChildren(...choices.map(([id,label]) => {
                const option = document.createElement("option");
                option.value = id; option.textContent = label;
                return option;
            }));
            select.dataset.options = key;
        }
        if(select.value !== value) select.value = value || "";
    }
    function persistedState(next) {
        if(state?.session_id === next.session_id && next.version < state.version) return;
        const first = !state;
        if(state && state.session_id !== next.session_id) {
            cameraId = frameId = proposalId = pickedFinding = pickedObservation = trackedActivityId = viewedActivityId = null;
            following = true;
            stopPlayback();
            clearFeedback();
        }
        state = next;
        if(!scenario()) scenarioId = next.selected_scenario || next.scenarios[0]?.id || "site";
        if(first) {
            proposalId = next.proposals.find(p => p.scenario === scenarioId && p.status === "proposed" && p.operator_id === operator)?.id || null;
            trackedActivityId = next.activities?.find(a => a.scenario === scenarioId && a.status === "running" && a.operator_id === operator)?.id || null;
        }
        setConnection("online");
        if(first && !modeChosen) toggle(true, false);
        else render();
        const tracked = activities().find(a => a.id === trackedActivityId);
        if(open && tracked && tracked.status !== "running") {
            trackedActivityId = null;
            viewedActivityId = tracked.id;
            const finding = findings().find(f => f.id === tracked.finding_id);
            if(finding) {
                feedback("Inspection complete. The new capture is linked to the shared finding.");
                showFinding(finding);
            } else {
                feedback(tracked.status === "interrupted" ? "Inspection interrupted. The activity history retains its status." : "Inspection stopped.");
                renderRecords();
            }
        }
    }
    async function poll() {
        if(polling || !enabled || connection === "auth") return;
        polling = true;
        $("liveRetry").disabled = true;
        try {
            const response = await apiFetch("/api/live", {cache:"no-store", signal:AbortSignal.timeout(5000)});
            if(response.status === 401 || response.status === 403) {
                setConnection("auth");
                if(!modeChosen) toggle(true, false);
                return;
            }
            if(!response.ok) throw Error("Live session unavailable");
            const next = await response.json();
            if(next.schema !== "survey-live-state-v1" || next.simulation !== true ||
                ["scenarios","cameras","frames","findings","proposals","observations","vehicles"].some(key => !Array.isArray(next[key]))) {
                throw Error("Unexpected live session data");
            }
            persistedState(next);
        } catch (_) {
            setConnection("offline");
            if(open) render();
        } finally {
            polling = false;
            $("liveRetry").disabled = false;
        }
    }
    function start() {
        if(enabled) return;
        enabled = true;
        $("modePicker").hidden = false;
        poll();
        setInterval(poll, 1250);
    }
    function clearFeedback() {
        feedback("");
        $("liveClarification").replaceChildren();
    }
    function feedback(text, error = false) {
        $("liveFeedback").textContent = text;
        $("liveFeedback").dataset.error = error;
    }
    function scopeText(context) {
        if(!context) return "Waiting for the shared simulation.";
        if(marine()) return "Fictional marine environment · local east, north and up in metres.";
        const source = layerById(context.coordinate_frame?.layer_id);
        return source ? "Simulated sensors aligned to " + source.bundle.source.result_id + " · local east, north and up in metres." :
            "The bound survey layer is unavailable. Its sensor coordinates remain local to the source.";
    }
    function render() {
        if(!open) return;
        const context = scenario(), sources = cameraList();
        if(!sources.some(c => c.id === cameraId)) cameraId = sources[0]?.id || null;
        setOptions($("liveScenario"), (state?.scenarios || []).map(s => [s.id,s.label]), scenarioId);
        setOptions($("liveCamera"), sources.map(c => [c.id,c.label]), cameraId);
        $("liveSceneScope").textContent = scopeText(context);
        $("liveAreaSummary").textContent = context?.label || "Shared workspace";
        $("liveSummary").textContent = state ? operator + " · " + state.session_id.slice(0,13) + "\n" + utc(state.server_utc) : "";
        $("subtitle").textContent = "Shared camera feeds, sensor observations and confirmed findings";
        $("captureBadge").textContent = "SIMULATED LIVE";
        $("liveHudTitle").textContent = context?.label || "Shared inspection";
        $("liveHudScope").textContent = context ? scopeText(context) : "Open a shared simulation to see live sources.";
        $("liveCameraCount").textContent = sources.length ? sources.length + " sources" : "";
        $("liveLegend").hidden = !aligned();
        for(const id of ["surface","points","cameras"]) $(id).hidden = marine();
        if($("liveExamples").dataset.scenario !== scenarioId) {
            $("liveExamples").dataset.scenario = scenarioId;
            $("liveExamples").replaceChildren(...(labels[scenarioId] || []).map(query => {
                const b = document.createElement("button");
                b.type = "button"; b.textContent = query;
                b.onclick = () => { $("liveQuery").value = query; $("liveQuery").focus(); };
                return b;
            }));
        }
        renderFrame();
        renderRecords();
        controls();
        renderScene();
    }
    function stopPlayback() {
        clearInterval(playback);
        playback = null;
    }
    function setFrame(id) {
        const frame = state?.frames.find(f => f.id === id);
        if(!frame) return;
        if(frame.scenario !== scenarioId) switchScenario(frame.scenario);
        following = false;
        stopPlayback();
        frameId = id;
        cameraId = frame.camera_id;
        render();
    }
    function setCamera(id) {
        if(!cameraList().some(c => c.id === id)) return;
        cameraId = id; frameId = null; following = true;
        pickedFinding = pickedObservation = null;
        stopPlayback();
        render();
    }
    function navigate(delta, fromPlayback = false) {
        const list = frames();
        const index = list.findIndex(f => f.id === frameId);
        const next = list[Math.min(list.length - 1, Math.max(0,index + delta))];
        if(!next) return;
        if(!fromPlayback || index + delta >= list.length - 1) stopPlayback();
        following = false;
        frameId = next.id;
        pickedFinding = pickedObservation = null;
        render();
    }
    function play() {
        if(playback) stopPlayback();
        else {
            const list = frames();
            if(list.length < 2) return;
            following = false;
            if(frameId === list.at(-1)?.id) frameId = list[0].id;
            playback = setInterval(() => navigate(1,true), 550);
        }
        render();
    }
    function renderFrame() {
        const list = frames();
        if(following || !list.some(f => f.id === frameId)) frameId = list.at(-1)?.id || null;
        const frame = currentFrame(), index = list.findIndex(f => f.id === frameId);
        const source = cameraList().find(c => c.id === cameraId);
        $("liveHistory").textContent = frame ? (index + 1) + " / " + list.length + " · " + (following ? "Latest frame" : playback ? "Playing" : "Paused") : "Waiting for frames";
        const range = $("liveScrub");
        range.max = Math.max(0,list.length-1);
        range.value = Math.max(0,index);
        range.setAttribute("aria-valuetext", frame ? utc(frame.captured_utc) : "No frames");
        range.disabled = list.length < 2;
        $("liveBack").disabled = index < 1;
        $("liveNext").disabled = index < 0 || index === list.length - 1;
        $("livePlay").disabled = list.length < 2;
        $("livePlay").textContent = playback ? "Pause" : "Play";
        $("liveFollow").disabled = !frame || following;
        $("liveFollow").setAttribute("aria-pressed", following);
        $("liveFrameLabel").textContent = frame ? (source?.label || cameraId) + " · " + labelFor(frame, scenario()) : "";
        const reading = frame?.reading;
        $("liveReading").textContent = reading && reading.value != null ? title(reading.metric) + " · " + reading.value + " " + reading.unit +
            (reading.threshold != null ? " · reference " + reading.threshold + " " + reading.unit : "") : "";
        $("liveFrameTime").textContent = utc(frame?.captured_utc);
        $("liveFrameTime").dateTime = frame?.captured_utc || "";
        $("liveFrameProvenance").textContent = frame ? ["Simulated",frame.id,enu(frame.position_enu_m) ? fmtEnu(frame.position_enu_m) : "Local position unavailable"].join(" · ") : "";
        $("liveFrameProvenance").title = frame?.sha256 ? "SHA-256 " + frame.sha256 : "";
        $("liveFocus").hidden = !aligned() || !enu(frame?.position_enu_m);
        $("liveFocus").onclick = () => { if(aligned() && enu(currentFrame()?.position_enu_m)) locate(xyz(currentFrame().position_enu_m), bounds()); };
        if(!frame) {
            videoCapture?.clearFrame();
            if(imageId) { imageRequest++; imageId = null; }
            delete $("liveImage").dataset.frameId;
            $("liveImage").hidden = true;
            $("liveImageStatus").hidden = false;
            $("liveImageStatus").textContent = "Waiting for camera frames";
        } else if(imageId !== frame.id) loadImage(frame);
    }
    async function loadImage(frame) {
        const expected = ++imageRequest;
        imageId = frame.id;
        $("liveImageStatus").hidden = false;
        $("liveImageStatus").textContent = "Loading simulated frame";
        let nextUrl = null;
        try {
            const path = new URL(frame.url, location.origin);
            if(path.origin !== location.origin || !path.pathname.startsWith("/api/live/frames/")) throw Error("Invalid frame source");
            const response = await apiFetch(path.pathname,{cache:"no-store",signal:AbortSignal.timeout(5000)});
            const blob = await response.blob();
            if(!response.ok || !blob.type.startsWith("image/")) throw Error("Image unavailable");
            if(frame.sha256 && await hash(new Uint8Array(await blob.arrayBuffer())) !== frame.sha256) throw Error("Frame digest mismatch");
            if(expected !== imageRequest) return;
            nextUrl = URL.createObjectURL(blob);
            const pre = new Image();
            pre.src = nextUrl;
            await pre.decode();
            if(expected !== imageRequest) return;
            const previous = imageUrl;
            imageUrl = nextUrl;
            nextUrl = null;
            $("liveImage").src = imageUrl;
            $("liveImage").dataset.frameId = frame.id;
            $("liveImage").alt = "Simulated " + (cameraList().find(c => c.id === frame.camera_id)?.label || "camera") + " image of " + labelFor(frame,scenario());
            $("liveImage").hidden = false;
            $("liveImageStatus").hidden = true;
            controls();
            if(getXRActive() && open) showXRFrame(pre, $("liveFrameLabel").textContent, utc(frame.captured_utc),frame.id);
            videoCapture?.observeFrame(frame);
            if(previous) URL.revokeObjectURL(previous);
        } catch(e) {
            if(expected !== imageRequest) return;
            $("liveImageStatus").hidden = false;
            $("liveImageStatus").textContent = e.message || "Frame unavailable";
            videoCapture?.clearFrame();
            if(connection === "online") setTimeout(() => {if(frameId === frame.id && imageId === frame.id) imageId = null;}, 2000);
        } finally {
            if(nextUrl) URL.revokeObjectURL(nextUrl);
        }
    }
    function row(key, kind, record, caption, activate) {
        const mapKey = kind + ":" + key;
        let entry = entries.get(mapKey);
        if(!entry) {
            const node = document.createElement(activate ? "button" : "div");
            node.className = "live-entry";
            if(activate) { node.type = "button"; node.onclick = () => entry.activate(entry.record); }
            const heading = document.createElement("strong"), detail = document.createElement("span");
            node.append(heading,detail);
            entry = {node,heading,detail};
            entries.set(mapKey,entry);
        }
        entry.record = record;
        entry.activate = activate;
        entry.heading.textContent = record.label || record.id;
        entry.detail.textContent = caption;
        return entry.node;
    }
    function updateList(id, items) {
        const list = $(id), key = items.map(n => n.dataset.key).join("|");
        if(list.dataset.records === key) return;
        list.dataset.records = key;
        list.replaceChildren(...items);
    }
    function entriesFor(records, kind, detail, callback, selected) {
        return records.map(record => {
            const node = row(record.id,kind,record,detail(record),callback);
            node.dataset.key = record.id;
            if(callback) node.setAttribute("aria-pressed",selected === record.id);
            return node;
        });
    }
    function showFinding(finding) {
        if(finding.scenario !== scenarioId) switchScenario(finding.scenario);
        pickedObservation = null;
        pickedFinding = finding.id;
        if(finding.frame_id) setFrame(finding.frame_id);
        if(aligned() && enu(finding.position_enu_m)) locate(xyz(finding.position_enu_m), bounds());
        render();
    }
    function showObservation(observation) {
        pickedFinding = null;
        pickedObservation = observation.id;
        if(observation.camera_id && cameraList().some(c => c.id === observation.camera_id)) setCamera(observation.camera_id);
        pickedObservation = observation.id;
        if(observation.frame_id) setFrame(observation.frame_id);
        if(aligned() && enu(observation.position_enu_m)) locate(xyz(observation.position_enu_m), bounds());
        render();
    }
    function recordSource(record) {
        const source = record?.provenance;
        if(typeof source === "string") return source;
        return source?.camera_id || source?.source_id || source?.source || record?.source_id || record?.protocol?.toUpperCase() || "";
    }
    function wgsLocation(record) {
        const loc = record.coordinate_wgs84;
        const [lat,lon] = Array.isArray(loc) ? loc : [loc?.lat,loc?.lon];
        if(!finite(lat) || !finite(lon)) return "";
        return fmt(lat,5) + "°, " + fmt(lon,5) + "° WGS84" + (finite(loc?.height_m) ? " · source height " + fmt(loc.height_m,1) + " m" : "");
    }
    function observationLocation(record) {
        if(enu(record.position_enu_m)) return fmtEnu(record.position_enu_m);
        const wgs = wgsLocation(record);
        return wgs ? wgs + " · outside local scene" : "";
    }
    function renderRecords() {
        const verified = findings(), observed = observations();
        $("liveFindingCount").textContent = verified.length ? verified.length : "";
        $("liveFindingsEmpty").hidden = !!verified.length;
        $("liveObservationCount").textContent = observed.length ? observed.length : "";
        $("liveObservationsEmpty").hidden = !!observed.length;
        updateList("liveFindings",entriesFor(verified,"finding",f => [utc(f.created_utc), f.frame_id].filter(Boolean).join(" · "),showFinding,pickedFinding));
        const vehicles = state?.vehicles.filter(v => v.scenario === scenarioId) || [];
        updateList("liveVehicles",entriesFor(vehicles,"vehicle",v => [
            fmtEnu(v.position_enu_m), finite(v.heading_deg) ? fmt(v.heading_deg,0) + "° heading" : ""
        ].filter(Boolean).join(" · "), v => {
            if(aligned() && enu(v.position_enu_m)) locate(xyz(v.position_enu_m),bounds());
        },pickedObservation));
        updateList("liveObservations",entriesFor(observed,"observation",o => [
            o.protocol?.toUpperCase(), recordSource(o), utc(o.recorded_utc || o.received_utc || o.observed_utc || o.captured_utc || o.created_utc), observationLocation(o)
        ].filter((v,i,a) => v && a.indexOf(v) === i).join(" · "),showObservation,pickedObservation));
        const observation = observed.find(o => o.id === pickedObservation);
        $("liveObservationDetail").hidden = !observation;
        $("liveObservationSource").textContent = observation ? [observation.protocol?.toUpperCase(),observation.provenance?.operator_id,"Synthetic fixture",observation.id].filter(Boolean).join(" · ") : "";
        const details = observation?.details;
        $("liveObservationPosition").textContent = observation ? [
            wgsLocation(observation),observationLocation(observation),details?.fixture_mmsi,details?.hex,
            details?.topic,details?.message_type,details?.sensor_id,title(observation.placement?.status)
        ].filter((v,i,a) => v && a.indexOf(v) === i).join(" · ") : "";
        const detail = verified.find(f => f.id === pickedFinding);
        $("liveFindingDetail").hidden = !detail;
        $("liveFindingDescription").textContent = detail?.description || "";
        $("liveFindingProvenance").textContent = detail ? [recordSource(detail), detail.operator_id || detail.provenance?.operator_id, fmtEnu(detail.position_enu_m),detail.frame_id].filter(Boolean).join(" · ") : "";
        const candidates = (state?.proposals || []).filter(p => p.scenario === scenarioId);
        const areas = activities(), history = candidates.map(proposal => {
            const activity = areas.find(item => item.proposal_id === proposal.id);
            return {...proposal,label:proposal.query,activity};
        });
        updateList("liveActivities",entriesFor(history,"activity",p => [
            title(p.activity?.status || p.status), p.operator_id, utc(p.created_utc)
        ].filter(Boolean).join(" · "),p => {
            if(p.status === "proposed") {proposalId = p.id; setFrame(p.frame_id); renderRecords();}
            else if(p.activity) {
                viewedActivityId = p.activity.id;
                if(p.activity.frame_id) setFrame(p.activity.frame_id);
                else renderRecords();
            } else if(p.frame_id) setFrame(p.frame_id);
        },proposalId || selectedActivity()?.proposal_id));
        renderActivity();
        const listedClips = renderRecordings();
        const activeRows = new Set([...listedClips.map(clip => "clip:" + clip.id),...candidates.map(p => "activity:" + p.id),...verified.map(f => "finding:" + f.id),...observed.map(o => "observation:" + o.id),...vehicles.map(v => "vehicle:" + v.id)]);
        for(const key of entries.keys()) if(!activeRows.has(key)) entries.delete(key);
        const selected = selectedProposal();
        $("liveProposal").hidden = selected?.status !== "proposed";
        $("liveProposalText").textContent = selected?.message || "";
        const feature = scenario()?.targets?.find(t => t.id === selected?.target_id);
        $("liveProposalScope").textContent = selected ? [feature?.label,selected.operator_id,"Shared simulation"].filter(Boolean).join(" · ") : "";
        $("liveReviewFrame").hidden = !selected?.frame_id || frameId === selected.frame_id;
        $("liveReviewFrame").onclick = () => setFrame(selected.frame_id);
    }
    function clipLabel(clip) {
        const source = state?.cameras.find(c => c.id === clip.camera_id);
        return (source?.label || clip.camera_id) + " · " + fmt(clip.duration_ms/1000,1) + " s";
    }
    function recordings() {
        const cameras = new Set(cameraList().map(camera => camera.id));
        return (state?.recordings || []).filter(clip => cameras.has(clip.camera_id)).sort((a,b) => b.recorded_utc.localeCompare(a.recorded_utc));
    }
    function renderRecordings() {
        const clips = recordings();
        $("liveSharedRecordings").hidden = !clips.length;
        const records = clips.map(clip => ({...clip,label:clipLabel(clip)}));
        updateList("liveRecordingList",entriesFor(records,"clip",clip => [
            utc(clip.recorded_utc),clip.operator_id, (clip.frames?.length || 0) + " sensor samples"
        ].filter(Boolean).join(" · "),showSharedClip,selectedClip));
        return records;
    }
    function resetSharedPlayback() {
        clipRequest++;
        selectedClip = null;
        $("liveSharedPlayback").pause();
        $("liveSharedPlayback").removeAttribute("src");
        $("liveSharedPlayback").hidden = true;
        $("liveSharedPlaybackStatus").textContent = "";
        if(clipUrl) URL.revokeObjectURL(clipUrl);
        clipUrl = null;
    }
    async function showSharedClip(clip) {
        resetSharedPlayback();
        const expected = clipRequest;
        selectedClip = clip.id;
        renderRecordings();
        $("liveSharedPlaybackStatus").textContent = "Loading shared recording";
        try {
            const path = new URL(clip.url,location.origin);
            if(path.origin !== location.origin || !path.pathname.startsWith("/api/live/recordings/")) throw Error("Invalid recording source");
            const response = await apiFetch(path.pathname,{cache:"no-store",signal:AbortSignal.timeout(12000)});
            const blob = await response.blob();
            if(!response.ok || blob.type !== "video/webm" ||
                (clip.sha256 && await hash(new Uint8Array(await blob.arrayBuffer())) !== clip.sha256)) throw Error("Shared recording verification failed");
            if(expected !== clipRequest) return;
            clipUrl = URL.createObjectURL(blob);
            const player = $("liveSharedPlayback");
            player.src = clipUrl;
            player.hidden = false;
            $("liveSharedPlaybackStatus").textContent = [clipLabel(clip),clip.playback_fps ? clip.playback_fps + " fps playback" : "",clip.id].filter(Boolean).join(" · ");
        } catch(e) {
            if(expected === clipRequest) $("liveSharedPlaybackStatus").textContent = e.message;
        }
    }
    function syncRecordingControls() {
        const clip = videoCapture?.getRecording();
        $("liveShareRecording").disabled = !clip || sharing || connection !== "online" || sharedIds.has(clip.sha256);
        if(clip && sharedIds.has(clip.sha256)) $("liveShareStatus").textContent = "Shared with this session.";
    }
    async function shareRecording() {
        const clip = videoCapture?.getRecording();
        if(!clip || sharing || connection !== "online" || sharedIds.has(clip.sha256)) return;
        sharing = true; syncRecordingControls();
        $("liveShareStatus").textContent = "Saving recording and source receipt";
        try {
            const {blob,camera_id,mime_type,sha256,duration_ms,started_utc,ended_utc,playback_fps,frames} = clip;
            if(blob.size > 8*1024*1024) throw Error("Shared recordings support WebM files up to 8 MiB. The local download is available.");
            let requestId = shareAttempts.get(blob);
            if(!requestId) {requestId = uid();shareAttempts.set(blob,requestId);}
            const data = await new Promise((resolve,reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result.split(",")[1]);
                reader.onerror = () => reject(Error("The recording could not be read"));
                reader.readAsDataURL(blob);
            });
            const result = await mutate("/api/live/recordings",{
                camera_id,mime_type,sha256,duration_ms,started_utc,ended_utc,playback_fps,frames,
                request_id:requestId,operator_id:operator,simulation:true,data_base64:data,
            });
            state.recordings ||= [];
            if(!state.recordings.some(item => item.id === result.recording.id)) state.recordings.push(result.recording);
            sharedIds.set(clip.sha256,result.recording.id);
            renderRecords();
            $("liveSharedRecordings").open = true;
        } catch(e) {$("liveShareStatus").textContent = e.message;}
        finally {sharing = false; syncRecordingControls();}
    }
    async function loadDemoFeeds() {
        if(busy || connection !== "online") return;
        demoRequestId ||= uid();
        busy = true;
        controls();
        const status = $("liveDemoStatus");
        status.hidden = false;
        status.textContent = "Loading simulation feeds";
        try {
            const result = await mutate("/api/live/demo",{request_id:demoRequestId,operator_id:operator,simulation:true});
            status.textContent = result.message || "Simulated observations loaded for this session.";
            if(Array.isArray(result.observations)) {
                const known = new Set(state.observations.map(item => item.id));
                state.observations.push(...result.observations.filter(item => !known.has(item.id)));
            }
            render();
            poll();
        } catch(e) {status.textContent = e.message;}
        finally {busy = false; controls();}
    }
    function renderActivity() {
        const activity = selectedActivity();
        $("liveActivity").hidden = !activity;
        const feature = scenario()?.targets.find(t => t.id === activity?.target_id);
        const phase = {approaching:"Moving virtual sensor to inspection area",capturing:"Capturing a new sensor frame",
            complete:"Inspection complete",stopped:"Inspection stopped"};
        $("liveActivityTitle").textContent = feature ? feature.label + " inspection" : "Inspection";
        $("liveActivityPhase").textContent = activity ? phase[activity.phase] || title(activity.status) : "";
        $("liveActivitySource").textContent = activity ? [
            cameraList().find(c => c.id === activity.camera_id)?.label, utc(activity.started_utc), activity.operator_id
        ].filter(Boolean).join(" · ") : "";
        $("liveStopActivity").hidden = activity?.status !== "running";
        $("liveActivityFrame").hidden = !activity?.frame_id;
        $("liveActivityFrame").onclick = () => {
            const finding = findings().find(f => f.id === activity.finding_id);
            if(finding) showFinding(finding);
            else setFrame(activity.frame_id);
        };
        $("liveStopActivity").onclick = () => decide("cancel",activity);
    }
    async function submit(query, candidate = null) {
        const area = scenarioId;
        if(!query || busy || connection !== "online") return;
        clearFeedback();
        busy = true; controls();
        const body = {query, scenario:area, operator_id:operator};
        const options = typeof candidate === "string" ? {id:candidate} : candidate;
        if(options) {
            body.target_id = options.target_id || options.id;
            body.scenario = options.scenario || state.scenarios.find(s => s.targets.some(t => t.id === body.target_id))?.id || area;
            if(options.frame_id) body.frame_id = options.frame_id;
        } else if(frameId && (!following || /\b(this|here|there|selected|red|yellow|see|visible|seeing|reading)\b/i.test(query))) body.frame_id = frameId;
        const key = JSON.stringify(body);
        if(attempt?.key !== key) attempt = {key, id:uid()};
        try {
            const result = await mutate("/api/live/request", {...body,request_id:attempt.id});
            attempt = null;
            if(result.proposal) {
                if(result.proposal.scenario !== scenarioId) switchScenario(result.proposal.scenario);
                mergeProposal(result.proposal);
                proposalId = result.proposal.id;
                setFrame(result.proposal.frame_id);
            } else if(result.frame) setFrame(result.frame.id);
            feedback(result.message);
            if(result.status === "clarification") {
                $("liveClarification").replaceChildren(...(result.candidates || []).map(candidate => {
                    const b = document.createElement("button");
                    b.type = "button"; b.className = "live-entry";
                    b.textContent = candidate.label || title(candidate.target_id || candidate.id || candidate);
                    b.onclick = () => submit(query,candidate);
                    return b;
                }));
            }
            render();
        } catch(e) {feedback(e.message,true);}
        finally {busy = false; controls();}
    }
    async function mutate(path, body) {
        const reply = await apiFetch(path,{method:"POST",cache:"no-store",headers:{"Content-Type":"application/json"},body:JSON.stringify(body),signal:AbortSignal.timeout(8000)});
        if(reply.status === 401 || reply.status === 403) {setConnection("auth"); throw Error("Session access required");}
        const result = await reply.json();
        if(!reply.ok) {poll(); throw Error(result.error || result.message || "The server could not apply this change");}
        const version = Number((reply.headers.get("ETag") || "").replaceAll('"',""));
        if(state && version > state.version) state.version = version;
        return result;
    }
    function mergeProposal(proposal) {
        const i = state.proposals.findIndex(p => p.id === proposal.id);
        if(i < 0) state.proposals.unshift(proposal);
        else state.proposals[i] = proposal;
    }
    async function decide(action, activity = null) {
        const proposal = selectedProposal();
        if(busy || connection !== "online") return;
        if(activity ? activity.status !== "running" :
            proposal?.status !== "proposed" || action === "commit" && (frameId !== proposal.frame_id || $("liveImage").dataset.frameId !== proposal.frame_id)) return;
        busy = true; controls();
        try {
            const result = await mutate("/api/live/" + action,{proposal_id:activity?.proposal_id || proposal.id,operator_id:operator});
            if(result.proposal) mergeProposal(result.proposal);
            if(!activity) proposalId = null;
            if(result.activity) {
                state.activities ||= [];
                const i = state.activities.findIndex(a => a.id === result.activity.id);
                if(i >= 0) state.activities[i] = result.activity;
                else state.activities.unshift(result.activity);
                viewedActivityId = result.activity.id;
                if(result.activity.status === "running") {
                    trackedActivityId = result.activity.id;
                    setCamera(result.activity.camera_id);
                } else if(trackedActivityId === result.activity.id) trackedActivityId = null;
            }
            feedback(result.message);
            if(result.frame && !state.frames.some(f => f.id === result.frame.id)) {
                state.frames.push(result.frame);
                state.frames.sort((a,b) => b.captured_utc.localeCompare(a.captured_utc));
            }
            if(result.finding) {
                if(!state.findings.some(f => f.id === result.finding.id)) state.findings.push(result.finding);
                showFinding(result.finding);
            } else if(result.frame) setFrame(result.frame.id);
            render();
            poll();
        } catch(e) {feedback(e.message,true);}
        finally {busy = false; controls();}
    }
    function clearStage() {
        for(const child of [...stage.children]) {
            child.geometry?.dispose();
            for(const material of Array.isArray(child.material) ? child.material : [child.material]) material?.dispose();
            stage.remove(child);
        }
        stageArea = null;
    }
    function stageMesh(geometry, color, position, opacity = 1) {
        const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({
            color,transparent:opacity < 1,opacity,roughness:.9,
        }));
        mesh.position.copy(position);
        stage.add(mesh);
        return mesh;
    }
    function marineFeature(feature, point) {
        if(feature.id === "hull") {
            const outline = new THREE.Shape().moveTo(-2.4,-6).lineTo(2.4,-6).lineTo(2.8,1.8)
                .quadraticCurveTo(2.6,5,0,8).quadraticCurveTo(-2.6,5,-2.8,1.8).lineTo(-2.4,-6);
            const hull = stageMesh(new THREE.ExtrudeGeometry(outline,{depth:2.2,bevelEnabled:true,bevelThickness:.55,bevelSize:.38,bevelSegments:2}),0x567f89,point.clone());
            hull.rotation.x = -Math.PI / 2;
            const cabin = point.clone().add(new THREE.Vector3(0,3,1.5));
            stageMesh(new THREE.BoxGeometry(3.3,1.65,4.6),0xabc9c7,cabin);
            stageMesh(new THREE.BoxGeometry(3.38,.24,4.73),0x346275,cabin.clone().add(new THREE.Vector3(0,.95,0)));
        } else if(feature.id === "pier") {
            stageMesh(new THREE.BoxGeometry(5,.5,16),0xb69570,new THREE.Vector3(point.x+1.5,1,point.z-4));
            for(const e of [0,3]) for(const n of [-9,0,3]) {
                stageMesh(new THREE.CylinderGeometry(.29,.32,8,12),0x826850,new THREE.Vector3(point.x+e,-3.2,point.z+n));
            }
        } else if(feature.id === "cable") {
            const path = new THREE.CatmullRomCurve3([[-16,0,-14],[-6,.02,-7],[0,0,0],[7,.03,5],[17,.02,8]]
                .map(offset => point.clone().add(new THREE.Vector3(...offset))));
            stageMesh(new THREE.TubeGeometry(path,32,.21,8,false),0xc69760, new THREE.Vector3());
        }
    }
    function makeStage(area) {
        if(stageArea === area.id) return;
        clearStage();
        stageArea = area.id;
        if(!marine()) return;
        const extents = bounds(), center = extents.getCenter(new THREE.Vector3());
        const size = extents.getSize(new THREE.Vector3());
        const width = Math.ceil(Math.max(size.x,size.z)/10)*10;
        const grid = new THREE.GridHelper(width,Math.max(8,Math.min(32,width/5)),0x416b7b,0x254354);
        grid.position.set(center.x,extents.min.y,center.z);
        stage.add(grid);
        const surface = new THREE.Mesh(new THREE.PlaneGeometry(width,width),new THREE.MeshBasicMaterial({color:0x16425b,opacity:.25,transparent:true,side:THREE.DoubleSide,depthWrite:false}));
        surface.rotation.x = -Math.PI/2;
        surface.position.set(center.x,0,center.z);
        stage.add(surface);
        for(const feature of area.targets || []) {
            if(!enu(feature.position_enu_m)) continue;
            const point = xyz(feature.position_enu_m), radius = Math.max(1.2,width/58);
            marineFeature(feature,point);
            const torus = new THREE.Mesh(new THREE.TorusGeometry(radius,.12,8,24),new THREE.MeshBasicMaterial({color:0x5d99ac,transparent:true,opacity:.78}));
            torus.rotation.x = -Math.PI/2;
            torus.position.copy(point);
            stage.add(torus);
        }
    }
    function bounds() {
        if(!marine()) return null;
        const box = new THREE.Box3().setFromPoints((scenario().targets || []).filter(t => enu(t.position_enu_m)).map(t => xyz(t.position_enu_m)));
        for(const v of state.vehicles) if(v.scenario === scenarioId && enu(v.position_enu_m)) box.expandByPoint(xyz(v.position_enu_m));
        if(box.isEmpty()) box.setFromCenterAndSize(new THREE.Vector3(),new THREE.Vector3(60,20,60));
        return box.expandByScalar(15);
    }
    function addMarker(record, kind, size, userData, heading) {
        const coordinate = enu(record.position_enu_m);
        if(!coordinate) return null;
        const key = kind + ":" + record.id;
        let marker = markers.get(key);
        if(!marker) {
            marker = new THREE.Mesh(markerGeo[kind],markerMat[kind]);
            marks.add(marker);
            markers.set(key,marker);
        }
        marker.userData = {...userData,live:true,key,label:record.label || record.id,enu:coordinate.slice()};
        const point = xyz(coordinate);
        marker.position.copy(point);
        marker.scale.setScalar(size);
        if(kind === "sensor") {marker.scale.z *= 1.35;marker.rotation.y = -(heading || 0)*Math.PI/180;}
        return marker;
    }
    function renderScene() {
        sceneGroup.visible = open && aligned();
        if(!sceneGroup.visible) {redraw();return;}
        makeStage(scenario());
        const span = marine() ? bounds().getSize(new THREE.Vector3()).length() : currentLayer().span;
        const size = Math.max(.48,span/155);
        const live = [];
        for(const v of state.vehicles) {
            if(v.scenario !== scenarioId) continue;
            const cam = cameraList().find(c => c.id === v.camera_id) || cameraList().find(c => c.id === cameraId) || cameraList()[0];
            live.push(addMarker(v,"sensor",size*1.2,{cameraId:cam?.id},v.heading_deg));
        }
        for(const finding of findings()) live.push(addMarker(finding,"finding",size*(pickedFinding === finding.id ? 1.5 : .95),{findingId:finding.id}));
        for(const o of observations()) if(o.scenario === scenarioId) live.push(addMarker(o,"protocol",size*(pickedObservation === o.id ? 1.2 : .75),{observationId:o.id}));
        const frame = currentFrame();
        const captured = enu(frame?.position_enu_m), viewpoint = enu(frame?.observer_position_enu_m);
        if(captured) live.push(addMarker({...frame,id:"sample",label:labelFor(frame,scenario())},"sensor",size*.72,{frameId:frame.id},0));
        sampleRay.visible = !!(captured && viewpoint);
        if(sampleRay.visible) {
            const position = axisGeometry.getAttribute("position");
            position.setXYZ(0,...xyz(viewpoint).toArray());
            position.setXYZ(1,...xyz(captured).toArray());
            position.needsUpdate = true;
        }
        const kept = new Set(live.filter(Boolean).map(m => m.userData.key));
        for(const [key,mesh] of markers) if(!kept.has(key)) {marks.remove(mesh);markers.delete(key);}
        redraw();
    }
    function selectMarker(record) {
        const finding = findings().find(f => f.id === record.findingId);
        const observation = observations().find(o => o.id === record.observationId);
        if(finding) showFinding(finding);
        else if(observation) showObservation(observation);
        else if(record.frameId) setFrame(record.frameId);
        else if(record.cameraId) setCamera(record.cameraId);
    }
    function onXR() {
        const im = $("liveImage"), frame = currentFrame();
        if(open && frame && !im.hidden && im.dataset.frameId === frame.id && im.complete && im.naturalWidth) showXRFrame(im,$("liveFrameLabel").textContent,utc(frame.captured_utc),frame.id);
    }
    $("modeLive").onclick = () => toggle(true);
    $("modeSurvey").onclick = () => toggle(false);
    $("liveRetry").onclick = poll;
    $("liveScenario").onchange = e => switchScenario(e.target.value);
    $("liveCamera").onchange = e => setCamera(e.target.value);
    $("liveBack").onclick = () => navigate(-1);
    $("liveNext").onclick = () => navigate(1);
    $("livePlay").onclick = play;
    $("liveFollow").onclick = () => {
        following = true; pickedFinding = pickedObservation = null; stopPlayback(); render();
    };
    $("liveScrub").oninput = e => {
        pickedFinding = pickedObservation = null;
        setFrame(frames()[Number(e.target.value)]?.id);
    };
    $("liveRequest").onsubmit = e => {
        e.preventDefault();
        submit($("liveQuery").value.trim());
    };
    $("liveCommit").onclick = () => decide("commit");
    $("liveShareRecording").onclick = shareRecording;
    $("liveDemoFeeds").onclick = loadDemoFeeds;
    $("liveCancel").onclick = () => decide("cancel");
    $("liveAuth").onsubmit = e => {
        e.preventDefault();
        saveAccessToken($("liveToken").value.trim());
        location.reload();
    };
    return {
        start, render, bounds, onXR, selectMarker,
        pickables:() => sceneGroup.visible ? [...markers.values()] : [],
        hideStatic:() => open && marine(),
        waitingForAccess:() => connection === "auth",
        active:() => open,
        inspect:() => ({
            open, connection, scenario:scenarioId, camera:cameraId, frame:frameId, displayedFrame:$("liveImage").dataset.frameId,
            findings:findings().length, observations:observations().length, recordings:recordings().length, activity:selectedActivity(), following, operator, session:state?.session_id,
            coordinates:scenario()?.coordinate_frame, aligned:aligned(), markers:sceneGroup.visible ? marks.children.map(m => ({key:m.userData.key,enu:m.userData.enu,xyz:m.position.toArray()})) : [],
        }),
    };
}
