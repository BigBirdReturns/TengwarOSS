"""Durable shared state for an explicitly synthetic civilian inspection session."""

import base64
import copy
import hashlib
import json
import re
import time
from pathlib import Path
from uuid import uuid4

if __package__:
    from .live_fixtures import MARINE_FIXTURE_ORIGIN, PARSERS, demo_fixtures, normalize_fixture, place_observation
    from .live_recordings import decode_clip, describe_clip, read_clip, write_clip
    from .live_simulation import CAMERAS, CAMERA_BY_ID, TICK_SECONDS, activity_standoff, frame_sample, scenario_config, utc, vehicle_state
else:
    from live_fixtures import MARINE_FIXTURE_ORIGIN, PARSERS, demo_fixtures, normalize_fixture, place_observation
    from live_recordings import decode_clip, describe_clip, read_clip, write_clip
    from live_simulation import CAMERAS, CAMERA_BY_ID, TICK_SECONDS, activity_standoff, frame_sample, scenario_config, utc, vehicle_state

RECENT_FRAMES = 80
MAX_OPERATIONS = 2000
APPROACH_SECONDS = 2
INSPECTION_SECONDS = 6
REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{8,80}")
OPERATOR_ID = re.compile(r"[ A-Za-z0-9_.@:-]{1,80}")
DURABLE_SCHEMA = "survey-live-store-v1"

ALIASES = {
    "roof": ("roof", "rooftop"),
    "hot-area": ("hot area", "hotspot", "hot spot", "thermal anomaly", "heat signature"),
    "service-yard": ("service yard", "yard"),
    "hull": ("hull", "vessel hull", "boat"),
    "pier": ("pier", "pier footing", "dock", "pilings"),
    "cable": ("cable", "service cable"),
}
PREFERRED_CAMERAS = {
    "roof": "site-rgb",
    "hot-area": "site-thermal",
    "service-yard": "site-rgb",
    "hull": "marine-camera",
    "pier": "marine-camera",
    "cable": "marine-sonar",
}


class LiveConflict(ValueError):
    """The supplied operation conflicts with existing durable state."""


class LiveSession:
    """Call under the workspace lock. Publish mutations only after persistence."""

    def __init__(self, path, project, atomic_write, clock=time.time):
        self.path = Path(path)
        self.clip_directory = self.path.with_name(self.path.stem + ".clips")
        self.atomic_write = atomic_write
        self.clock = clock
        primary_layer = project["layers"][0]
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
            if (
                self.data.get("schema") != DURABLE_SCHEMA
                or self.data.get("project_id") != project["project_id"]
                or self.data.get("source_layer_id") not in {layer["source"]["id"] for layer in project["layers"]}
            ):
                raise ValueError("Live state belongs to a different project or source layer")
        else:
            now = int(self.clock())
            self.data = {
                "schema": DURABLE_SCHEMA,
                "project_id": project["project_id"],
                "source_layer_id": primary_layer["source"]["id"],
                "session_id": "live-" + uuid4().hex,
                "simulation": True,
                "version": 0,
                "epoch": now - 8 * TICK_SECONDS,
                "sequence": -1,
                "selected_scenario": "site",
                "scenarios": scenario_config(primary_layer),
                "frames": [],
                "proposals": {},
                "activities": {},
                "findings": [],
                "observations": [],
                "recordings": {},
                "demo_manifest": None,
                "receipts": {},
                "audit": [],
            }
        self.data.setdefault("activities", {})
        self.data.setdefault("recordings", {})
        self.data.setdefault("demo_manifest", None)
        self.advance()

    def _persist(self, updated):
        updated["version"] += 1
        self.atomic_write(self.path, updated)
        self.data = updated

    def advance(self):
        now = self.clock()
        latest = max(self.data["sequence"], int((now - self.data["epoch"]) // TICK_SECONDS))
        due = [
            key for key, activity in self.data["activities"].items()
            if activity["status"] == "running" and (
                now >= activity["_due_at"] or (activity["phase"] == "approaching" and now >= activity["_capture_at"])
            )
        ]
        if latest == self.data["sequence"] and not due:
            return
        updated = copy.deepcopy(self.data)
        scenarios = {scenario["id"]: scenario for scenario in updated["scenarios"]}
        first = max(updated["sequence"] + 1, latest - RECENT_FRAMES // len(CAMERAS) + 1)
        captured = [
            frame_sample(scenarios[camera["scenario"]], camera, updated["epoch"], sequence)
            for sequence in range(latest, first - 1, -1)
            for camera in CAMERAS
        ]
        updated["sequence"] = latest
        for key in due:
            activity = updated["activities"][key]
            if activity["phase"] == "approaching":
                activity["phase"] = "capturing"
                self._record_activity(updated, "activity_capturing", activity, "inspection-simulator", service=True)
            if now >= activity["_due_at"]:
                frame = self._complete_activity(updated, activity, scenarios[activity["scenario"]], now)
                if frame:
                    captured.insert(0, frame)
        pinned = {proposal["frame_id"] for proposal in updated["proposals"].values()}
        pinned.update(finding["frame_id"] for finding in updated["findings"])
        pinned.update(observation["frame_id"] for observation in updated["observations"] if "frame_id" in observation)
        pinned.update(frame["id"] for clip in updated["recordings"].values() for frame in clip["frames"])
        frames = sorted(captured + updated["frames"], key=lambda frame: frame["captured_utc"], reverse=True)
        updated["frames"] = [frame for index, frame in enumerate(frames) if index < RECENT_FRAMES or frame["id"] in pinned]
        self._persist(updated)

    def _complete_activity(self, updated, activity, scenario, now):
        proposal = updated["proposals"][activity["proposal_id"]]
        try:
            evidence = self.image(proposal["frame_id"])
        except (KeyError, ValueError):
            evidence = None
        if not evidence or evidence[1] != proposal["frame_sha256"]:
            activity.update(
                status="interrupted", phase="stopped", finished_utc=utc(now),
                reason="The proposal evidence is no longer available or failed its content check.",
            )
            self._record_activity(updated, "activity_interrupted", activity, "inspection-simulator", service=True)
            return None

        frame = frame_sample(
            scenario, CAMERA_BY_ID[activity["camera_id"]], updated["epoch"],
            max(updated["sequence"], activity["_start_sequence"] + 1), activity=activity, captured_at=now,
        )
        activity.update(status="completed", phase="complete", finished_utc=utc(now), frame_id=frame["id"])
        finding = self._create_finding(proposal, frame, activity)
        activity["finding_id"] = finding["id"]
        updated["findings"].append(finding)
        self._record_activity(updated, "activity_completed", activity, "inspection-simulator", frame["sha256"], service=True)
        return frame

    def _record_activity(self, updated, event, activity, operator, frame_hash=None, service=False):
        self._record(updated, event, operator, {
            "activity_id": activity["id"],
            "proposal_id": activity["proposal_id"],
            "target_id": activity["target_id"],
            "frame_id": activity.get("frame_id"),
            "frame_sha256": frame_hash,
            "finding_id": activity.get("finding_id"),
            "operator_identity": "service" if service else "client-reported",
        })

    def _vehicles(self):
        now = self.clock()
        data = self.data
        vehicles = []
        for scenario in data["scenarios"]:
            vehicle = vehicle_state(scenario, data["sequence"])
            activity = next(
                (item for item in data["activities"].values() if item["status"] == "running" and item["scenario"] == scenario["id"]),
                None,
            )
            if activity:
                target = next(item for item in scenario["targets"] if item["id"] == activity["target_id"])
                end = activity_standoff(scenario, target)
                start = activity["_start_position_enu_m"]
                fraction = min(1, max(0, (now - activity["_started_at"]) / APPROACH_SECONDS))
                vehicle["position_enu_m"] = [round(a + (b - a) * fraction, 2) for a, b in zip(start, end)]
                vehicle["activity_id"] = activity["id"]
            vehicles.append(vehicle)
        return vehicles

    @staticmethod
    def _public_frame(frame):
        return {key: value for key, value in frame.items() if not key.startswith("_")}

    def snapshot(self):
        self.advance()
        data = self.data
        return {
            "schema": "survey-live-state-v1",
            "simulation": True,
            "version": data["version"],
            "project_id": data["project_id"],
            "session_id": data["session_id"],
            "server_utc": utc(self.clock()),
            "scenarios": data["scenarios"],
            "selected_scenario": data["selected_scenario"],
            "vehicles": self._vehicles(),
            "cameras": CAMERAS + [
                {"id": f'ros2-{scenario["id"]}-image', "scenario": scenario["id"], "label": "ROS 2 grayscale fixture", "mode": "grayscale"}
                for scenario in data["scenarios"]
                if any(frame["camera_id"] == f'ros2-{scenario["id"]}-image' for frame in data["frames"])
            ],
            "frames": [self._public_frame(frame) for frame in data["frames"]],
            "findings": data["findings"],
            "proposals": list(reversed(data["proposals"].values())),
            "activities": [self._public_frame(item) for item in reversed(data["activities"].values())],
            "observations": data["observations"],
            "recordings": list(reversed(data["recordings"].values())),
            "demo_loaded": data["demo_manifest"] is not None,
            "protocols": list(PARSERS),
            "events": data["audit"][-50:],
        }

    def events(self):
        return {
            "schema": "survey-live-audit-v1",
            "session_id": self.data["session_id"],
            "project_id": self.data["project_id"],
            "simulation": True,
            "events": self.data["audit"],
        }

    def _frame(self, identity):
        return next((frame for frame in self.data["frames"] if frame["id"] == identity), None)

    def image(self, identity):
        frame = self._frame(identity)
        if not frame:
            return None
        if "_image_png" in frame:
            image = base64.b64decode(frame["_image_png"], validate=True)
            mime_type = "image/png"
        else:
            image = frame["_image_svg"].encode("utf-8")
            mime_type = "image/svg+xml"
        if hashlib.sha256(image).hexdigest() != frame["sha256"]:
            raise ValueError("Recorded frame checksum mismatch")
        return image, frame["sha256"], mime_type

    @staticmethod
    def _operator(value):
        operator = value.get("operator_id", "anonymous-client")
        if not isinstance(operator, str) or not OPERATOR_ID.fullmatch(operator) or not operator.strip():
            raise ValueError("Invalid operator ID")
        return operator.strip()

    @staticmethod
    def _request_id(value):
        request_id = value.get("request_id")
        if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
            raise ValueError("Request ID must use 8–80 letters, digits, underscores or hyphens")
        return request_id

    def _prior(self, request_id, operation, fingerprint):
        receipt = self.data["receipts"].get(request_id)
        if receipt is None:
            if len(self.data["receipts"]) >= MAX_OPERATIONS:
                raise LiveConflict("This inspection session has reached its retained operation limit")
            return None
        if receipt["operation"] != operation or receipt["fingerprint"] != fingerprint:
            raise LiveConflict("Request ID already identifies different operation data")
        return receipt["result"]

    @staticmethod
    def _fingerprint(value):
        canonical = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _record(self, updated, kind, operator, fields):
        updated["audit"].append({
            "sequence": len(updated["audit"]) + 1,
            "event": kind,
            "recorded_utc": utc(self.clock()),
            "operator_id": operator,
            "operator_identity": "client-reported",
            "simulation": True,
            **fields,
        })

    def request(self, value):
        request_id = self._request_id(value)
        operator = self._operator(value)
        query = value.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > 600:
            raise ValueError("Enter an inspection request of 1–600 characters")
        scenario = value.get("scenario")
        if scenario is not None and scenario not in ("site", "marine"):
            raise ValueError("Unknown simulation scenario")
        target = value.get("target_id")
        if target is not None and (not isinstance(target, str) or target not in ALIASES):
            raise ValueError("Unknown inspection target")
        frame_id = value.get("frame_id")
        if frame_id is not None and (not isinstance(frame_id, str) or len(frame_id) > 80):
            raise ValueError("Invalid frame ID")
        query = query.strip()
        fingerprint = self._fingerprint([query, scenario, target, frame_id, operator])
        prior = self._prior(request_id, "request", fingerprint)
        if prior is not None:
            return prior

        self.advance()
        result = self._interpret(query, scenario, target, frame_id)
        updated = copy.deepcopy(self.data)
        proposal = result.pop("_proposal", None)
        if proposal is not None:
            proposal = {
                "id": "proposal-" + uuid4().hex,
                "request_id": request_id,
                "query": query,
                "status": "proposed",
                "created_utc": utc(self.clock()),
                "operator_id": operator,
                "operator_identity": "client-reported",
                "simulation": True,
                **proposal,
            }
            updated["proposals"][proposal["id"]] = proposal
            result["proposal"] = proposal
        updated["receipts"][request_id] = {"operation": "request", "fingerprint": fingerprint, "result": copy.deepcopy(result)}
        fields = {"request_id": request_id, "query": query, "status": result["status"], "message": result["message"]}
        if proposal is not None:
            fields.update(proposal_id=proposal["id"], frame_id=proposal["frame_id"], frame_sha256=proposal["frame_sha256"])
        self._record(updated, "request", operator, fields)
        self._persist(updated)
        return result

    def _interpret(self, query, scenario, target, frame_id):
        # Match whole words to avoid inferring an action from unrelated substrings.
        normalized = " ".join(re.findall(r"[a-z0-9]+", query.lower()))
        scenarios = {
            entry["id"]: {item["id"]: item for item in entry["targets"]}
            for entry in self.data["scenarios"]
        }
        known = {identity: (where, item) for where, targets in scenarios.items() for identity, item in targets.items()}
        frame = self._frame(frame_id)
        words = set(normalized.split())
        if words.intersection({"not", "never", "without"}) or " don t " in f" {normalized} ":
            return self._clarify("Use Cancel on an open proposal to decline it, or ask for a new inspection in affirmative terms.")
        if ("findings" in words or "observations" in words) and words.intersection({"list", "show", "review", "what", "findings"}):
            findings = [item for item in self.data["findings"] if scenario is None or item["scenario"] == scenario]
            return {"status": "answered", "message": f"{len(findings)} committed inspection finding(s).", "findings": findings}
        if words.intersection({"see", "visible", "seeing", "reading", "reading?"}) and not words.intersection({"mark", "inspect", "check"}):
            if not frame or scenario not in (None, frame["scenario"]):
                return self._clarify("Select a current or replay frame to describe its visible sensor reading.")
            label = known[frame["target_id"]][1]["label"] if frame["target_id"] in known else "ROS 2 grayscale fixture"
            reading = frame["reading"]
            return {
                "status": "answered",
                "message": f'{label}: {reading["metric"]} is {reading["value"]} {reading["unit"]} in this simulated frame.',
                "frame": self._public_frame(frame),
            }

        mark = words.intersection({"mark", "flag", "annotate", "pin"})
        inspect = words.intersection({"inspect", "check", "survey", "examine", "look", "record"})
        if mark and inspect:
            return self._clarify("Choose either an inspection or a marker for this proposal.")
        if not mark and not inspect:
            return self._clarify("Ask to inspect a roof, service yard, hull, pier or cable, mark a hot area, describe the selected frame, or list findings.")
        mentioned = [
            identity for identity, aliases in ALIASES.items()
            if any(f" {alias} " in f" {normalized} " for alias in aliases)
        ]
        if target and mentioned and target not in mentioned:
            return self._clarify("The selected target conflicts with the request. Choose one of the named targets.", [known[item][1] for item in mentioned])
        selected = [target] if target else mentioned
        if len(selected) > 1:
            return self._clarify("Select one inspection target for this proposal.", [known[item][1] for item in selected])
        identity = selected[0] if selected else None
        deictic = words.intersection({"this", "here", "there", "selected", "red", "yellow"})
        if identity is None and deictic and frame and scenario in (None, frame["scenario"]):
            identity = frame["target_id"]
        if identity is None:
            candidates = list(scenarios[scenario].values()) if scenario else [item for _, item in known.values()]
            return self._clarify("Specify one inspection target or select a frame and refer to it explicitly.", candidates)
        where, item = known[identity]
        if scenario is not None and where != scenario:
            return self._clarify("This target belongs to the other simulation scenario. Select its scenario before requesting an action.", [item])
        if deictic and (not frame or frame["scenario"] != where or frame["target_id"] != identity):
            return self._clarify("Select a frame of this target before placing a visual marker on it.", [item])
        prefers_thermal = where == "site" and bool(words.intersection({"heat", "thermal", "temperature"}))
        if not frame or frame["scenario"] != where or frame["target_id"] != identity or (prefers_thermal and not deictic and frame["camera_id"] != "site-thermal"):
            camera = "site-thermal" if prefers_thermal else PREFERRED_CAMERAS[identity]
            frame = next((entry for entry in self.data["frames"] if entry["camera_id"] == camera and entry["target_id"] == identity), None)
        if not frame:
            return self._clarify("Wait for a fresh simulated frame of this target.", [item])
        reading = frame["reading"]
        if mark and not reading["flagged"]:
            return self._clarify("This frame is below its simulated anomaly threshold. Select a flagged frame or request an inspection.", [item])
        action = "mark" if mark else "inspect"
        label = item["label"]
        message = f'Propose to {action} {label.lower()} using {reading["metric"].lower()} {reading["value"]} {reading["unit"]} from the selected simulation frame.'
        return {
            "status": "proposed",
            "message": message,
            "_proposal": {
                "action": action,
                "scenario": where,
                "target_id": identity,
                "frame_id": frame["id"],
                "frame_sha256": frame["sha256"],
                "position_enu_m": frame["position_enu_m"],
                "reading": reading,
                "message": message,
            },
        }

    @staticmethod
    def _clarify(message, candidates=None):
        return {"status": "clarification", "message": message, "candidates": candidates or []}

    def transition(self, value, transition):
        identity = value.get("proposal_id")
        operator = self._operator(value)
        if not isinstance(identity, str) or identity not in self.data["proposals"]:
            raise ValueError("Unknown proposal ID")
        self.advance()
        status = "committed" if transition == "commit" else "cancelled"
        current = self.data["proposals"][identity]
        activity = self.data["activities"].get(identity)
        related = next((finding for finding in self.data["findings"] if finding["proposal_id"] == identity), None)
        if current["status"] == status:
            return self._transition_result(current, related, activity)
        if transition == "cancel" and activity:
            return self._cancel_activity(current, activity, operator)
        if current["status"] != "proposed":
            raise LiveConflict(f'Proposal has already been {current["status"]}')
        updated = copy.deepcopy(self.data)
        proposal = updated["proposals"][identity]
        frame = self._frame(proposal["frame_id"])
        if transition == "commit":
            try:
                evidence = self.image(proposal["frame_id"])
            except (KeyError, ValueError):
                evidence = None
            if not evidence or evidence[1] != proposal["frame_sha256"] or not frame:
                raise LiveConflict("The proposed sensor evidence is unavailable or has changed")
        proposal.update(status=status, terminal_utc=utc(self.clock()), terminal_operator_id=operator)
        updated["selected_scenario"] = proposal["scenario"]
        finding = None
        if transition == "commit" and proposal["action"] == "inspect":
            activity = self._begin_activity(updated, proposal, operator)
        elif transition == "commit":
            finding = self._create_finding(proposal, frame)
            updated["findings"].append(finding)
        self._record(updated, status, operator, {
            "proposal_id": identity,
            "request_id": proposal["request_id"],
            "target_id": proposal["target_id"],
            "frame_id": proposal["frame_id"],
            "frame_sha256": proposal["frame_sha256"],
            "finding_id": finding["id"] if finding else None,
            "activity_id": activity["id"] if activity else None,
        })
        self._persist(updated)
        return self._transition_result(proposal, finding, activity)

    def _begin_activity(self, updated, proposal, operator):
        scenario = next(entry for entry in updated["scenarios"] if entry["id"] == proposal["scenario"])
        if any(item["status"] == "running" and item["scenario"] == scenario["id"] for item in updated["activities"].values()):
            raise LiveConflict("This scenario already has an inspection in progress")
        now = self.clock()
        frame = self._frame(proposal["frame_id"])
        activity = {
            "id": proposal["id"].replace("proposal-", "activity-", 1),
            "proposal_id": proposal["id"],
            "status": "running",
            "phase": "approaching",
            "scenario": proposal["scenario"],
            "target_id": proposal["target_id"],
            "camera_id": frame["camera_id"],
            "operator_id": operator,
            "operator_identity": "client-reported",
            "started_utc": utc(now),
            "due_utc": utc(now + INSPECTION_SECONDS),
            "simulation": True,
            "_started_at": now,
            "_capture_at": now + APPROACH_SECONDS,
            "_due_at": now + INSPECTION_SECONDS,
            "_start_sequence": updated["sequence"],
            "_start_position_enu_m": vehicle_state(scenario, updated["sequence"])["position_enu_m"],
        }
        updated["activities"][proposal["id"]] = activity
        return activity

    def _cancel_activity(self, proposal, activity, operator):
        if activity["status"] == "cancelled":
            return self._transition_result(proposal, None, activity, cancelled=True)
        if activity["status"] != "running":
            raise LiveConflict(f'Inspection has already been {activity["status"]}')
        updated = copy.deepcopy(self.data)
        stopped = updated["activities"][proposal["id"]]
        stopped.update(status="cancelled", phase="stopped", finished_utc=utc(self.clock()), stopped_by=operator)
        self._record_activity(updated, "activity_cancelled", stopped, operator)
        self._persist(updated)
        return self._transition_result(proposal, None, stopped, cancelled=True)

    def _transition_result(self, proposal, finding, activity, cancelled=False):
        status = "cancelled" if cancelled else proposal["status"]
        if activity:
            message = {
                "running": "Simulated inspection approved and running.",
                "completed": "Simulated inspection completed.",
                "cancelled": "Simulated inspection stopped.",
                "interrupted": "Simulated inspection interrupted.",
            }[activity["status"]]
        else:
            message = "Inspection finding committed." if finding else "Proposal cancelled."
        result = {"status": status, "message": message, "proposal": proposal}
        if activity:
            result["activity"] = self._public_frame(activity)
        if finding is not None:
            result.update(finding=finding, frame=self._public_frame(self._frame(finding["frame_id"])))
        return result

    def _create_finding(self, proposal, frame, activity=None):
        scenario = next(entry for entry in self.data["scenarios"] if entry["id"] == frame["scenario"])
        label = next(item["label"] for item in scenario["targets"] if item["id"] == frame["target_id"])
        reading = frame["reading"]
        outcome = "threshold_met" if reading["flagged"] else "below_threshold"
        qualifier = "meets or exceeds" if reading["flagged"] else "is below"
        description = f'{reading["metric"]} measured {reading["value"]} {reading["unit"]} in simulation, which {qualifier} the {reading["threshold"]} {reading["unit"]} inspection threshold.'
        return {
            "id": proposal["id"].replace("proposal-", "finding-", 1),
            "proposal_id": proposal["id"],
            "scenario": frame["scenario"],
            "target_id": frame["target_id"],
            "label": label + (" anomaly" if reading["flagged"] else " inspection"),
            "description": description,
            "outcome": outcome,
            "reading": reading,
            "position_enu_m": frame["position_enu_m"],
            "frame_id": frame["id"],
            "created_utc": activity["finished_utc"] if activity else proposal["terminal_utc"],
            "provenance": {
                "kind": "simulated-inspection-sensor",
                "simulation": True,
                "session_id": self.data["session_id"],
                "request_id": proposal["request_id"],
                "proposal_frame_id": proposal["frame_id"],
                "proposal_frame_sha256": proposal["frame_sha256"],
                "activity_id": activity["id"] if activity else None,
                "operator_id": proposal["terminal_operator_id"],
                "operator_identity": "client-reported",
                "camera_id": frame["camera_id"],
                "captured_utc": frame["captured_utc"],
                "frame_sha256": frame["sha256"],
                "renderer": frame["renderer"],
                "coordinate_frame": scenario["coordinate_frame"],
                "observer_position_enu_m": frame["observer_position_enu_m"],
            },
        }

    def ingest(self, value):
        request_id = self._request_id(value)
        operator = self._operator(value)
        if value.get("simulation") is not True:
            raise ValueError("Fixture ingestion requires simulation: true")
        protocol = value.get("protocol")
        payload = value.get("payload")
        source_label = value.get("source_label")
        if source_label is not None and (not isinstance(source_label, str) or not OPERATOR_ID.fullmatch(source_label) or not source_label.strip()):
            raise ValueError("Invalid source label")
        fingerprint = self._fingerprint([protocol, payload, operator, source_label])
        prior = self._prior(request_id, "ingest", fingerprint)
        if prior is not None:
            return prior
        updated = copy.deepcopy(self.data)
        observation, frame = self._make_observation(protocol, payload, operator, request_id, source_label)
        if frame:
            updated["frames"].insert(0, frame)
        updated["observations"].append(observation)
        result = {"status": "recorded", "observation": observation}
        updated["receipts"][request_id] = {"operation": "ingest", "fingerprint": fingerprint, "result": result}
        self._record(updated, "fixture_recorded", operator, {
            "request_id": request_id,
            "protocol": protocol,
            "observation_id": observation["id"],
            "payload_sha256": observation["provenance"]["payload_sha256"],
            "source_label": source_label,
            "frame_id": observation.get("frame_id"),
            "frame_sha256": observation.get("frame_sha256"),
        })
        self._persist(updated)
        return result

    def _make_observation(self, protocol, payload, operator, request_id, source_label):
        normalized = normalize_fixture(protocol, payload)
        image = normalized.pop("_image", None)
        grayscale = normalized.pop("_grayscale_mean", None)
        coordinate_frame = next(
            scenario["coordinate_frame"] for scenario in self.data["scenarios"] if scenario["id"] == normalized["scenario"]
        )
        observation = {
            "id": "fixture-" + uuid4().hex,
            "protocol": protocol,
            "recorded_utc": utc(self.clock()),
            "simulation": True,
            "provenance": {
                "kind": "synthetic-fixture-replay",
                "request_id": request_id,
                "payload_sha256": self._fingerprint(payload),
                "source_label": source_label,
                "source_label_identity": "client-reported" if source_label else None,
                "operator_id": operator,
                "operator_identity": "client-reported",
            },
            **normalized,
            **place_observation(normalized, coordinate_frame),
        }
        frame = None
        if image is not None:
            frame = self._fixture_frame(observation, image, grayscale)
            observation["frame_id"] = frame["id"]
            observation["frame_sha256"] = frame["sha256"]
        return observation, frame

    def load_demo(self, value):
        request_id = self._request_id(value)
        operator = self._operator(value)
        if value.get("simulation") is not True:
            raise ValueError("Loading sample feeds requires simulation: true")
        fingerprint = self._fingerprint([operator, "civilian-demo-fixtures-v1"])
        prior = self._prior(request_id, "demo", fingerprint)
        if prior is not None:
            return prior
        if self.data["demo_manifest"] is not None:
            return self.data["demo_manifest"]

        frames = {scenario["id"]: scenario["coordinate_frame"] for scenario in self.data["scenarios"]}
        fixtures = demo_fixtures(frames["site"]["origin"], frames["marine"].get("fixture_origin_wgs84", MARINE_FIXTURE_ORIGIN), self.clock())
        observations = []
        updated = copy.deepcopy(self.data)
        for protocol, payload in fixtures:
            observation, frame = self._make_observation(protocol, payload, operator, request_id, "Built-in synthetic sample")
            observation["provenance"]["source_label_identity"] = "server-generated"
            observations.append(observation)
            if frame:
                updated["frames"].insert(0, frame)
        result = {
            "status": "loaded",
            "message": f"Loaded {len(observations)} simulated sensor observations into the shared scene.",
            "count": len(observations),
            "observations": observations,
        }
        updated["observations"].extend(observations)
        updated["demo_manifest"] = result
        updated["receipts"][request_id] = {"operation": "demo", "fingerprint": fingerprint, "result": result}
        self._record(updated, "demo_fixtures_loaded", operator, {
            "request_id": request_id,
            "observations": [
                {
                    "id": observation["id"],
                    "protocol": observation["protocol"],
                    "payload_sha256": observation["provenance"]["payload_sha256"],
                }
                for observation in observations
            ],
        })
        self._persist(updated)
        return result

    def recording(self, identity):
        item = self.data["recordings"].get(identity)
        if item is None:
            return None
        return read_clip(self.clip_directory, item["sha256"], item["size_bytes"]), item["sha256"]

    def store_recording(self, value):
        request_id = self._request_id(value)
        operator = self._operator(value)
        data, digest = decode_clip(value)
        capture_fields = ["camera_id", "duration_ms", "started_utc", "ended_utc", "playback_fps", "frames"]
        fingerprint = self._fingerprint([digest, operator, {key: value.get(key) for key in capture_fields}])
        prior = self._prior(request_id, "record", fingerprint)
        if prior is not None:
            return prior
        metadata = describe_clip(value, self._frame)
        identity = "recording-" + uuid4().hex
        item = {
            "id": identity,
            "url": "/api/live/recordings/" + identity,
            "simulation": True,
            "mime_type": "video/webm",
            "sha256": digest,
            "size_bytes": len(data),
            "recorded_utc": utc(self.clock()),
            "operator_id": operator,
            "operator_identity": "client-reported",
            **metadata,
        }
        # Immutable bytes first. A crash before metadata leaves a reusable
        # digest-addressed file and never publishes a dangling reference.
        write_clip(self.clip_directory, data, digest)
        updated = copy.deepcopy(self.data)
        result = {"status": "recorded", "recording": item}
        updated["recordings"][identity] = item
        updated["receipts"][request_id] = {"operation": "record", "fingerprint": fingerprint, "result": result}
        self._record(updated, "recording_stored", operator, {
            "request_id": request_id,
            "recording_id": identity,
            "camera_id": item["camera_id"],
            "recording_sha256": digest,
            "source_frame_ids": [frame["id"] for frame in item["frames"]],
        })
        self._persist(updated)
        return result

    def _fixture_frame(self, observation, image, grayscale):
        identity = observation["id"] + "-frame"
        return {
            "id": identity,
            "camera_id": f'ros2-{observation["scenario"]}-image',
            "scenario": observation["scenario"],
            "target_id": None,
            "captured_utc": observation["recorded_utc"],
            "capture_time_basis": "fixture-ingest",
            "sequence": self.data["sequence"],
            "position_enu_m": None,
            "observer_position_enu_m": None,
            "reading": {"metric": "Mean grayscale intensity", "value": grayscale, "unit": "DN", "threshold": None, "comparison": None, "flagged": False},
            "url": "/api/live/frames/" + identity,
            "renderer": "ros-image-mono8-png-v1",
            "simulation": True,
            "sha256": hashlib.sha256(image).hexdigest(),
            "_image_png": base64.b64encode(image).decode("ascii"),
        }
