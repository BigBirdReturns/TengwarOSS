"""CPU-only simulation, protocol, persistence and HTTP regression checks."""

import base64
import hashlib
import http.client
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if __package__:
    from .live_fixtures import normalize_fixture
    from .live_simulation import site_surface_targets
    from .live_state import LiveConflict, LiveSession, RECENT_FRAMES
    from .serve_workspace import Server, Workspace, atomic_json, handler_for, sha
else:
    from live_fixtures import normalize_fixture
    from live_simulation import site_surface_targets
    from live_state import LiveConflict, LiveSession, RECENT_FRAMES
    from serve_workspace import Server, Workspace, atomic_json, handler_for, sha


def project():
    raw_image = b"fixture preview image"
    model = {
        "schema": "survey3d-model-v1",
        "result_id": "fixture-survey",
        "origin": {"lat": 12, "lon": 34},
        "vertices": [[-51, -42, 3], [65, 12, 5], [36, 64, 18]],
        "faces": [[0, 1, 2]],
        "cameras": [{"x": 20, "y": 20, "z": 28, "image": "roof"}],
    }
    model_text = json.dumps(model)
    image_hashes = {"roof": hashlib.sha256(raw_image).hexdigest()}
    manifest = {
        "status": "complete",
        "result_id": "fixture-survey",
        "simulation": True,
        "hashes": {"model.json": sha(model_text)},
        "workspace_export": {"preview_sha256": image_hashes, "viewer_info": {}},
    }
    manifest_text = json.dumps(manifest)
    source = {
        "id": sha(model_text) + "." + sha(manifest_text),
        "model_sha256": sha(model_text),
        "manifest_sha256": sha(manifest_text),
        "simulation": True,
        "origin": model["origin"],
        "result_id": model["result_id"],
        "image_sha256": image_hashes,
    }
    layer = {
        "schema": "survey-layer-v1",
        "model_text": model_text,
        "manifest_text": manifest_text,
        "source": source,
        "info": {},
        "images": {"roof": "data:image/png;base64," + base64.b64encode(raw_image).decode("ascii")},
    }
    return {
        "schema": "survey-workspace-v1",
        "project_id": "test-live-project",
        "name": "Fixture workspace",
        "version": 0,
        "layers": [layer],
        "annotations": [],
    }


def ais_position(kind, lon, lat):
    fields = ["0"] * 168

    def enter(start, size, value):
        fields[start:start + size] = format(value % (1 << size), f"0{size}b")

    enter(0, 6, kind)
    enter(8, 30, 990000001)
    offsets = (57, 85) if kind == 18 else (61, 89)
    enter(offsets[0], 28, round(lon * 600000))
    enter(offsets[1], 27, round(lat * 600000))
    values = [int("".join(fields[start:start + 6]), 2) for start in range(0, len(fields), 6)]
    armor = "".join(chr(value + (48 if value < 40 else 56)) for value in values)
    body = "AIVDM,1,1,,A," + armor + ",0"
    checksum = 0
    for char in body:
        checksum ^= ord(char)
    return "!" + body + f"*{checksum:02X}"


class LiveStateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "live.json"
        self.now = 1700000000
        self.live = LiveSession(self.path, project(), atomic_json, clock=lambda: self.now)

    def test_site_targets_use_supported_roof_and_ground_vertices(self):
        ground = [[-40, -40, .1], [40, 40, .2], [-18, -16, .1], [12, 9, .2]]
        roof = [[-15 + dx, 10 + dy, 5] for dx in (0, .4, .8) for dy in (0, .4, .8)]
        roof_anchor, hotspot, yard = site_surface_targets(ground + roof + [[0, 0, 90]])
        self.assertIn(roof_anchor, roof)
        self.assertIn(hotspot, roof)
        self.assertIn(yard, ground)

    def test_frames_advance_without_replacing_pinned_evidence(self):
        before = self.live.snapshot()
        site = before["scenarios"][0]
        self.assertEqual(site["coordinate_frame"]["layer_id"], project()["layers"][0]["source"]["id"])
        self.assertIsNone(before["scenarios"][1]["coordinate_frame"]["origin"])
        self.assertEqual(len(before["frames"]), 36)
        proposal = self.live.request({"request_id": "mark-hot-01", "query": "Mark the hot area", "operator_id": "client-a"})["proposal"]
        frame = next(frame for frame in before["frames"] if frame["id"] == proposal["frame_id"])
        self.assertTrue(frame["reading"]["flagged"])
        self.assertEqual(frame["camera_id"], "site-thermal")
        self.now += 900
        after = self.live.snapshot()
        self.assertGreater(after["version"], before["version"])
        self.assertNotEqual(before["frames"][0]["sha256"], after["frames"][0]["sha256"])
        self.assertNotEqual(before["vehicles"][0]["position_enu_m"], after["vehicles"][0]["position_enu_m"])
        self.assertEqual(len(after["frames"]), RECENT_FRAMES + 1)
        self.assertIn(frame, after["frames"])
        self.assertEqual(self.live.image(frame["id"])[1], frame["sha256"])

    def test_approval_advances_after_restart_and_creates_fresh_evidence(self):
        request = {"request_id": "hull-inspection", "query": "Inspect hull", "operator_id": "client-a"}
        proposed = self.live.request(request)
        self.assertEqual(self.live.snapshot()["findings"], [])
        self.assertEqual(proposed["proposal"]["scenario"], "marine")
        transition = {"proposal_id": proposed["proposal"]["id"], "operator_id": "client-b"}
        approved = self.live.transition(transition, "commit")
        self.assertEqual(approved["activity"]["status"], "running")
        self.assertEqual(approved["activity"]["phase"], "approaching")
        self.assertEqual(approved, self.live.transition(transition, "commit"))
        self.assertEqual(self.live.snapshot()["findings"], [])
        self.assertEqual(proposed, self.live.request(request))
        restored = LiveSession(self.path, project(), atomic_json, clock=lambda: self.now)
        self.assertEqual(approved, restored.transition(transition, "commit"))
        self.now += 2
        self.assertEqual(restored.snapshot()["activities"][0]["phase"], "capturing")
        self.assertEqual(restored.snapshot()["findings"], [])
        self.now += 4
        completed = LiveSession(self.path, project(), atomic_json, clock=lambda: self.now)
        result = completed.transition(transition, "commit")
        self.assertEqual(result["activity"]["status"], "completed")
        self.assertEqual(result["finding"]["provenance"]["operator_id"], "client-b")
        self.assertNotEqual(result["frame"]["id"], proposed["proposal"]["frame_id"])
        self.assertGreater(result["frame"]["captured_utc"], approved["activity"]["started_utc"])
        self.assertEqual(result["frame"]["activity_id"], approved["activity"]["id"])
        self.assertEqual(result["finding"]["provenance"]["frame_sha256"], result["frame"]["sha256"])
        self.assertEqual(result["finding"]["reading"], result["frame"]["reading"])
        self.assertEqual(result["finding"]["position_enu_m"], result["frame"]["position_enu_m"])
        self.assertEqual(result["finding"]["provenance"]["proposal_frame_sha256"], proposed["proposal"]["frame_sha256"])
        self.assertEqual(len(completed.snapshot()["findings"]), 1)
        self.assertEqual(result, completed.transition(transition, "commit"))
        self.assertEqual(proposed, completed.request(request))
        with self.assertRaises(LiveConflict):
            completed.transition(transition, "cancel")
        with self.assertRaises(LiveConflict):
            completed.request({**request, "query": "Inspect cable"})
        self.assertEqual([item["event"] for item in completed.events()["events"]], ["request", "committed", "activity_capturing", "activity_completed"])
        self.assertEqual(completed.events()["events"][-1]["operator_identity"], "service")

    def test_cancel_activity_or_pending_proposal_leaves_no_finding(self):
        pending = self.live.request({"request_id": "pending-cancel", "query": "Inspect pier"})["proposal"]
        self.assertEqual(self.live.transition({"proposal_id": pending["id"]}, "cancel")["status"], "cancelled")
        with self.assertRaises(LiveConflict):
            self.live.transition({"proposal_id": pending["id"]}, "commit")
        active = self.live.request({"request_id": "running-cancel", "query": "Inspect cable"})["proposal"]
        choice = {"proposal_id": active["id"]}
        self.live.transition(choice, "commit")
        stopped = self.live.transition({**choice, "operator_id": "inspection-simulator"}, "cancel")
        self.assertEqual(self.live.events()["events"][-1]["operator_identity"], "client-reported")
        self.assertEqual(stopped["activity"]["status"], "cancelled")
        self.assertEqual(stopped, self.live.transition(choice, "cancel"))
        self.now += 20
        restored = LiveSession(self.path, project(), atomic_json, clock=lambda: self.now)
        self.assertEqual(stopped, restored.transition(choice, "cancel"))
        self.assertEqual(restored.snapshot()["findings"], [])

    def test_corrupt_proposal_evidence_interrupts_an_approved_activity(self):
        pending = self.live.request({"request_id": "invalid-evidence", "query": "Inspect pier"})["proposal"]
        self.live.transition({"proposal_id": pending["id"]}, "commit")
        original = self.live._frame(pending["frame_id"])
        original["_image_svg"] = "damaged"
        atomic_json(self.path, self.live.data)
        self.now += 8
        restored = LiveSession(self.path, project(), atomic_json, clock=lambda: self.now)
        self.assertEqual(restored.snapshot()["activities"][0]["status"], "interrupted")
        self.assertEqual(restored.snapshot()["findings"], [])
        self.assertEqual(restored.events()["events"][-1]["event"], "activity_interrupted")

    def test_projected_fixture_retains_vertical_datum_and_rejects_far_placement(self):
        position = {"hex": "000001", "flight": "SIM111", "lat": 12.0001, "lon": 34.0001, "alt_baro": 1000}
        ingest = {"request_id": "adsb-local-01", "simulation": True, "protocol": "adsb", "payload": position}
        local = self.live.ingest(ingest)["observation"]
        self.assertGreater(local["position_enu_m"][0], 10)
        self.assertGreater(local["position_enu_m"][1], 10)
        self.assertEqual(local["position_enu_m"][2], 0)
        self.assertEqual(local["coordinate_wgs84"]["height_reference"], "barometric")
        self.assertEqual(local["coordinate_wgs84"]["height_m"], 304.8)
        far = self.live.ingest({**ingest, "request_id": "adsb-far-001", "payload": {**position, "lat": 30}})["observation"]
        self.assertIsNone(far["position_enu_m"])
        self.assertEqual(far["placement"]["status"], "outside-local-envelope")
        ais = self.live.ingest({"request_id": "ais-local-01", "protocol": "ais", "payload": ais_position(18, -97.0999, 33.0001), "simulation": True})["observation"]
        self.assertGreater(ais["position_enu_m"][0], 9)
        self.assertEqual(ais["placement"]["status"], "reference-plane")
        self.assertIsNone(ais["coordinate_wgs84"]["height_m"])

    def test_ambiguity_requires_explicit_resolution_and_can_describe_frames(self):
        request = {"request_id": "ambiguous-1", "query": "Inspect roof and service yard", "scenario": "site"}
        clarification = self.live.request(request)
        self.assertEqual(clarification["status"], "clarification")
        self.assertEqual({item["id"] for item in clarification["candidates"]}, {"roof", "service-yard"})
        resolved = self.live.request({**request, "request_id": "resolved-001", "target_id": "service-yard"})
        self.assertEqual(resolved["proposal"]["target_id"], "service-yard")
        contradiction = self.live.request({"request_id": "contradict-01", "query": "Inspect hull", "target_id": "pier"})
        self.assertEqual(contradiction["status"], "clarification")
        self.assertEqual(contradiction["candidates"][0]["id"], "hull")
        negative = self.live.request({"request_id": "negative-1", "query": "Do not mark the hot area"})
        self.assertEqual(negative["status"], "clarification")
        frame = resolved["proposal"]["frame_id"]
        describe = self.live.request({"request_id": "describe-01", "query": "What do you see?", "frame_id": frame})
        self.assertEqual(describe["status"], "answered")
        self.assertIn("Service yard", describe["message"])
        below = self.live.request({"request_id": "mark-below-1", "query": "Mark this", "frame_id": frame})
        self.assertEqual(below["status"], "clarification")
        roof = self.live.request({"request_id": "thermal-roof", "query": "Inspect roof thermal reading"})
        self.assertEqual(roof["proposal"]["reading"]["unit"], "°C")

    def test_failed_write_leaves_no_proposal(self):
        def fail(path, value):
            raise OSError("test failure")
        self.live.atomic_write = fail
        with self.assertRaises(OSError):
            self.live.request({"request_id": "failed-request", "query": "Inspect cable"})
        self.assertEqual(self.live.data["proposals"], {})
        self.assertEqual(self.live.events()["events"], [])
        recovered = LiveSession(self.path, project(), atomic_json, clock=lambda: self.now)
        self.assertEqual(recovered.data["proposals"], {})


class ProtocolTests(unittest.TestCase):
    def test_normalized_civilian_fixtures(self):
        for kind in (1, 2, 3, 18):
            sentence = ais_position(kind, -97.1, 33.0)
            observation = normalize_fixture("ais", sentence)
            self.assertEqual(observation["coordinate_wgs84"], {"lat": 33, "lon": -97.1, "height_m": None, "height_reference": "unknown"})
            self.assertEqual(observation["details"]["message_type"], kind)
            corrupted = sentence[:-1] + ("1" if sentence[-1] == "0" else "0")
            with self.assertRaisesRegex(ValueError, "checksum"):
                normalize_fixture("ais", corrupted)

        point = {"x": 2, "y": 3, "z": 4}
        ros2 = {
            "op": "publish",
            "topic": "/simulation/site/odometry",
            "msg": {"header": {"frame_id": "enu"}, "pose": {"pose": {"position": point}}},
        }
        self.assertEqual(normalize_fixture("ros2", ros2)["position_enu_m"], [2, 3, 4])
        ros2["topic"] = "/simulation/site/pose"
        ros2["msg"]["pose"] = {"position": point}
        self.assertEqual(normalize_fixture("ros2", ros2)["position_enu_m"], [2, 3, 4])
        ros2["topic"] = "/mavros/cmd"
        with self.assertRaises(ValueError):
            normalize_fixture("ros2", ros2)
        nav = {"mavpackettype": "LOCAL_POSITION_NED", **point}
        self.assertEqual(normalize_fixture("ardusub", nav)["position_enu_m"], [3, 2, -4])
        global_position = {"mavpackettype": "GLOBAL_POSITION_INT", "lat": 330000000, "lon": -970000000, "alt": 123000, "hdg": 65535}
        self.assertEqual(normalize_fixture("px4", global_position)["coordinate_wgs84"]["height_m"], 123)
        self.assertEqual(normalize_fixture("ardupilot", global_position)["details"]["family"], "ArduPilot")
        self.assertEqual(normalize_fixture("ardusub", global_position)["details"]["family"], "ArduSub")
        with self.assertRaises(ValueError):
            normalize_fixture("ardusub", {"mavpackettype": "COMMAND_LONG"})
        radar = {"schema": "civilian-radar-sample-v1", "scenario": "marine", "id": "buoy", "range_m": 11, "bearing_deg": 90}
        self.assertEqual(normalize_fixture("radar", radar)["position_enu_m"], [11, 0, 0])
        adsb = {"hex": "000001", "flight": "SIM111", "lat": 33, "lon": -97, "alt_baro": 1000}
        self.assertEqual(normalize_fixture("adsb", adsb)["coordinate_wgs84"]["height_m"], 304.8)
        cot = '<event uid="sim-pier" type="b-m-p-s-p-i"><point lat="33" lon="-97" hae="12"/></event>'
        self.assertEqual(normalize_fixture("tak", cot)["details"]["event_type"], "b-m-p-s-p-i")
        unknown = normalize_fixture("tak", cot.replace('hae="12"', 'hae="9999999.0"'))
        self.assertIsNone(unknown["coordinate_wgs84"]["height_m"])
        skydio = {"schema": "skydio-provider-fixture-v1", "id": "sim-test", "position_enu_m": point}
        self.assertEqual(normalize_fixture("skydio-mock", skydio)["position_enu_m"], [2, 3, 4])


class HttpTests(unittest.TestCase):
    token = "test-fixture-bearer-with-enough-length"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.html = root / "index.html"
        self.static_state = root / "workspace.json"
        self.html.write_text('<script id="survey-data" type="application/json">' + json.dumps(project()) + '</script>')
        self.workspace = Workspace(None, self.static_state, self.html)
        self.start_server()

    def start_server(self):
        self.server = Server(("127.0.0.1", 0), handler_for(self.workspace, self.token))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.host = "127.0.0.1:" + str(self.server.server_port)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def call(self, method, path, request=None, origin=None, host=None, token=True, **extra):
        headers = dict(extra)
        headers["Host"] = host or self.host
        if token:
            headers["Authorization"] = "Bearer " + self.token
        if request is not None:
            headers["Content-Type"] = "application/json"
            headers["Origin"] = origin or "http://" + self.host
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            connection.request(method, path, body=json.dumps(request) if request is not None else None, headers=headers)
            response = connection.getresponse()
            raw = response.read()
            content = json.loads(raw) if response.getheader("Content-Type", "").startswith("application/json") else raw
            return response.status, content, dict(response.getheaders())
        finally:
            connection.close()

    def test_authenticated_static_and_live_boundaries(self):
        status, html, _ = self.call("GET", "/index.html", token=False)
        self.assertEqual(status, 200)
        self.assertIn(b'"protected":true', html)
        self.assertNotIn(b"fixture-survey", html)
        self.assertEqual(self.call("GET", "/api/health", token=False)[0], 401)
        self.assertEqual(self.call("GET", "/api/state", host="different-host")[0], 421)
        self.assertEqual(self.call("GET", "/api/live", Origin="http://different-host")[0], 403)
        self.assertEqual(self.call("GET", "/api/health")[1]["project_id"], "test-live-project")
        status, state, headers = self.call("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(headers["ETag"], '"0"')
        self.assertEqual(state["layers"][0]["id"], project()["layers"][0]["source"]["id"])
        self.assertEqual(self.call("PUT", "/api/annotations", {"annotations": []}, **{"If-Match": '"0"'})[0], 200)
        self.assertEqual(self.call("PUT", "/api/annotations", {"annotations": []}, **{"If-Match": '"0"'})[0], 409)
        request = {"request_id": "request-1234", "query": "Inspect pier"}
        self.assertEqual(self.call("POST", "/api/live/request", request, origin="http://different-host")[0], 403)
        self.assertEqual(self.call("POST", "/api/live/request", request, token=False)[0], 401)
        self.assertEqual(self.call("PUT", "/api/live/request", request)[0], 405)
        self.assertEqual(self.call("POST", "/api/live/request", request)[1]["status"], "proposed")
        _, live, _ = self.call("GET", "/api/live")
        status, image, headers = self.call("GET", live["frames"][0]["url"])
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "image/svg+xml")
        self.assertEqual(hashlib.sha256(image).hexdigest(), live["frames"][0]["sha256"])

    def test_two_client_terminal_race_and_png_fixture_replay(self):
        request = {"request_id": "request-race-01", "query": "Mark the hot area", "operator_id": "Window A"}
        proposal = self.call("POST", "/api/live/request", request)[1]["proposal"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = [
                pool.submit(self.call, "POST", "/api/live/" + action, {"proposal_id": proposal["id"], "operator_id": operator})
                for action, operator in (("commit", "Window A"), ("cancel", "Window B"))
            ]
            self.assertEqual(sorted(call.result()[0] for call in result), [200, 409])
        events = self.call("GET", "/api/live/events")[1]["events"]
        self.assertEqual(len(events), 2)
        self.assertEqual(len(self.call("GET", "/api/live")[1]["findings"]), int(events[1]["event"] == "committed"))

        payload = {
            "op": "publish",
            "topic": "/simulation/site/image",
            "msg": {"header": {"frame_id": "camera_optical"}, "width": 2, "height": 2, "step": 3, "encoding": "mono8", "is_bigendian": 0},
        }
        payload["msg"]["data"] = base64.b64encode(bytes([0, 10, 255, 20, 30, 255])).decode("ascii")
        ingest = {"request_id": "ros-image-001", "protocol": "ros2", "payload": payload, "source_label": "ROS2 rclpy DDS"}
        self.assertEqual(self.call("POST", "/api/live/ingest", ingest)[0], 400)
        ingest["simulation"] = True
        status, result, _ = self.call("POST", "/api/live/ingest", ingest)
        self.assertEqual(status, 200)
        self.assertEqual(self.call("POST", "/api/live/ingest", ingest)[1], result)
        image_id = result["observation"]["frame_id"]
        frame_path = "/api/live/frames/" + image_id
        self.assertEqual(self.call("GET", frame_path, token=False)[0], 401)
        _, png, headers = self.call("GET", frame_path)
        self.assertEqual(headers["Content-Type"], "image/png")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(hashlib.sha256(png).hexdigest(), result["observation"]["frame_sha256"])
        live = self.call("GET", "/api/live")[1]
        frame = next(item for item in live["frames"] if item["id"] == image_id)
        self.assertEqual(frame["reading"]["value"], 15)
        self.assertIsNone(frame["target_id"])
        self.assertFalse(frame["reading"]["flagged"])
        reloaded = Workspace(None, self.static_state, self.html)
        self.assertEqual(reloaded.live.image(image_id)[0], png)


    def test_demo_feeds_appear_once_in_both_scenarios(self):
        values = {"request_id": "demo-load-001", "simulation": True, "operator_id": "Window A"}
        self.assertEqual(self.call("POST", "/api/live/demo", {**values, "simulation": False})[0], 400)
        status, payload, _ = self.call("POST", "/api/live/demo", values)
        self.assertEqual(status, 200)
        self.assertEqual(payload["count"], 9)
        self.assertEqual(self.call("POST", "/api/live/demo", values)[1], payload)
        self.assertEqual(self.call("POST", "/api/live/demo", {**values, "request_id": "demo-load-002", "operator_id": "Window B"})[1], payload)
        state = self.call("GET", "/api/live")[1]
        self.assertTrue(state["demo_loaded"])
        self.assertEqual(state["observations"], payload["observations"])
        sources = {item["protocol"]: item for item in payload["observations"]}
        self.assertEqual(set(sources), {"ros2", "ais", "ardupilot", "ardusub", "radar", "adsb", "tak", "px4", "skydio-demo"})
        self.assertTrue(all(item["position_enu_m"] is not None for item in sources.values()))
        self.assertEqual(sources["skydio-demo"]["coordinate_wgs84"]["height_reference"], "mean-sea-level")
        self.assertEqual(sources["skydio-demo"]["details"]["battery_fraction"], .83)
        self.assertEqual(sources["ais"]["scenario"], "marine")
        self.assertEqual(sources["radar"]["details"]["sensor_origin_enu_m"], [0, 0, 0])
        self.assertEqual(self.call("GET", "/api/live/events")[1]["events"][0]["event"], "demo_fixtures_loaded")
        restarted = Workspace(None, self.static_state, self.html)
        self.assertTrue(restarted.live.snapshot()["demo_loaded"])
        self.assertEqual(restarted.live.load_demo(values), payload)

    def test_shared_webm_content_address_and_source_evidence(self):
        # Minimal bounded container shape exercises the server's upload boundary.
        # Browser playback QA supplies independently encoded playable footage.
        clip = b"\x1aE\xdf\xa3\x87\x42\x82\x84webm\x18\x53\x80\x67\x80"
        frames = self.call("GET", "/api/live")[1]["frames"]
        frame = frames[0]
        submitted = {
            "request_id": "video-replay-01",
            "simulation": True,
            "mime_type": "video/webm",
            "camera_id": frame["camera_id"],
            "duration_ms": 6000,
            "frames": [{**{key: frame[key] for key in ("id", "captured_utc", "sha256")}, "video_offset_ms": 0}],
            "data_base64": base64.b64encode(clip).decode("ascii"),
            "sha256": hashlib.sha256(clip).hexdigest(),
            "operator_id": "Window A",
        }
        malformed = {**submitted, "frames": [{**submitted["frames"][0], "sha256": "foreign"}]}
        self.assertEqual(self.call("POST", "/api/live/recordings", malformed)[0], 400)
        status, response, _ = self.call("POST", "/api/live/recordings", submitted)
        self.assertEqual(status, 200)
        self.assertEqual(self.call("POST", "/api/live/recordings", submitted)[1], response)
        recording = response["recording"]
        self.assertEqual(self.call("GET", recording["url"], token=False)[0], 401)
        status, content, headers = self.call("GET", recording["url"])
        self.assertEqual(status, 200)
        self.assertEqual(content, clip)
        self.assertEqual(headers["Content-Type"], "video/webm")
        self.assertEqual(headers["ETag"], '"' + recording["sha256"] + '"')
        self.assertEqual(self.call("GET", "/api/live")[1]["recordings"], [recording])
        with self.workspace.lock:
            self.workspace.live.clock = lambda: self.workspace.live.data["epoch"] + 900
            restored = Workspace(None, self.static_state, self.html)
            self.workspace.live.advance()
            self.assertIsNotNone(self.workspace.live.image(frame["id"]))
        self.assertEqual(restored.live.recording(recording["id"])[0], clip)


if __name__ == "__main__":
    unittest.main()
