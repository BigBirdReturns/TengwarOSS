"""Forward samples produced by the included isolated simulators to a local workspace.

The sender accepts loopback HTTP(S) only, sends simulation-labelled observation
records and exposes no vehicle-control API. Keep the token file private.
"""
import hashlib
import ipaddress
import json
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path


class WorkspaceFeed:
    def __init__(self, url=None, token_file=None):
        self.url = url.rstrip("/") if url else None
        self.receipts = []
        self.prefix = "native-" + uuid.uuid4().hex[:16]
        if not self.url:
            if token_file:
                raise ValueError("--token-file requires --workspace-url")
            return
        parsed = urllib.parse.urlsplit(self.url)
        try:
            local = ipaddress.ip_address(parsed.hostname or "").is_loopback
        except ValueError:
            local = parsed.hostname == "localhost"
        if parsed.scheme not in {"http", "https"} or not local or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in {'', '/'}:
            raise ValueError("Native fixture forwarding requires a loopback HTTP(S) workspace URL")
        if not token_file:
            raise ValueError("--workspace-url requires --token-file")
        self.origin = parsed.scheme + '://' + parsed.netloc
        self.token = Path(token_file).read_text(encoding="utf-8").strip()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def send(self, protocol, payload):
        if not self.url:
            return
        source = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        request_id = self.prefix + "-" + str(len(self.receipts))
        body = {"request_id": request_id, "simulation": True,
                "operator_id": "native-simulation-receiver", "protocol": protocol,
                "source_label": "native-" + protocol + "-simulation", "payload": payload}
        started = time.monotonic()
        request = urllib.request.Request(self.url + "/api/live/ingest",
            data=json.dumps(body).encode(), method="POST",
            headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json", "Origin": self.origin})
        with self.opener.open(request, timeout=10) as response:
            result = json.load(response)
        self.receipts.append({"request_id": request_id, "protocol": protocol,
            "payload_sha256": hashlib.sha256(source).hexdigest(),
            "http_elapsed_ms": round((time.monotonic()-started)*1000, 3),
            "response": result})
