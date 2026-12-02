"""Validate and retain bounded WebM recordings of synthetic inspection frames."""

import base64
import binascii
import hashlib
import os
import re
import tempfile
from datetime import datetime

MAX_CLIP_BYTES = 8 * 1024 * 1024
MAX_CLIP_DURATION_MS = 60_000
MAX_CLIP_STORAGE_BYTES = 128 * 1024 * 1024
MAX_CLIP_REFERENCES = 128
MAX_CLIP_BODY = 12 * 1024 * 1024
DIGEST = re.compile(r"[a-f0-9]{64}")


def _ebml_length(data, offset):
    first = data[offset]
    if not first:
        raise ValueError("Invalid WebM EBML integer")
    width = 9 - first.bit_length()
    end = offset + width
    if end > len(data):
        raise ValueError("Truncated WebM EBML integer")
    length = int.from_bytes(data[offset:end], "big") ^ (1 << (7 * width))
    return length, end


def _is_webm(data):
    if len(data) < 16 or data[:4] != b"\x1aE\xdf\xa3":
        return False
    try:
        length, content = _ebml_length(data, 4)
    except ValueError:
        return False
    end = content + length
    if end > min(len(data) - 4, 8192):
        return False
    header = data[content:end]
    return b"\x42\x82\x84webm" in header and data[end:end + 4] == b"\x18\x53\x80\x67"


def decode_clip(value):
    if value.get("simulation") is not True or value.get("mime_type") != "video/webm":
        raise ValueError("Recording upload requires simulation:true and video/webm")
    raw = value.get("data_base64")
    if not isinstance(raw, str) or not raw or len(raw) > 4 * ((MAX_CLIP_BYTES + 2) // 3):
        raise ValueError("Recording upload exceeds the 8 MiB clip limit or is empty")
    try:
        binary = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Recording must use valid base64 encoding") from exc
    if len(binary) > MAX_CLIP_BYTES or not _is_webm(binary):
        raise ValueError("Recording must be a WebM container of at most 8 MiB")
    digest = hashlib.sha256(binary).hexdigest()
    if value.get("sha256") not in (None, digest):
        raise ValueError("Recording SHA-256 mismatch")
    return binary, digest


def _utc_timestamp(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 40 or not value.endswith("Z"):
        raise ValueError("Recording timestamps must use an ISO UTC value")
    try:
        return datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError("Recording timestamps must use an ISO UTC value") from exc


def describe_clip(value, get_frame):
    camera = value.get("camera_id")
    fps = value.get("playback_fps")
    duration = value.get("duration_ms")
    if type(duration) is not int or not 1 <= duration <= MAX_CLIP_DURATION_MS:
        raise ValueError("Recording duration must be 1–60000 ms")
    if fps is not None and (type(fps) not in (int, float) or not 1 <= fps <= 60):
        raise ValueError("Recording frame rate must be within 1–60 fps")
    started, ended = (_utc_timestamp(value.get(key)) for key in ("started_utc", "ended_utc"))
    if started and ended and ended < started:
        raise ValueError("Recording end time precedes start time")

    references = value.get("frames")
    if not isinstance(references, list) or not 1 <= len(references) <= MAX_CLIP_REFERENCES:
        raise ValueError("Recording requires 1–128 source frame references")
    last_offset = -1
    evidence = []
    for reference in references:
        if not isinstance(reference, dict):
            raise ValueError("Invalid recording frame reference")
        identity = reference.get("id")
        offset = reference.get("video_offset_ms")
        frame = get_frame(identity) if isinstance(identity, str) else None
        if type(offset) is not int or not last_offset < offset <= duration:
            raise ValueError("Recording frame offsets must increase within the clip's duration")
        last_offset = offset
        if (
            frame is None
            or frame["camera_id"] != camera
            or reference.get("sha256") != frame["sha256"]
            or reference.get("captured_utc") != frame["captured_utc"]
        ):
            raise ValueError("Recording reference differs from the retained camera evidence")
        evidence.append({
            "id": identity,
            "sha256": frame["sha256"],
            "captured_utc": frame["captured_utc"],
            "video_offset_ms": offset,
        })
    return {
        "camera_id": camera,
        "scenario": frame["scenario"],
        "duration_ms": duration,
        "started_utc": value.get("started_utc"),
        "ended_utc": value.get("ended_utc"),
        "playback_fps": fps,
        "capture_timing": "client-reported encoded playback",
        "frames": evidence,
    }


def clip_path(directory, digest):
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ValueError("Invalid recording digest")
    return directory / (digest + ".webm")


def write_clip(directory, data, digest):
    path = clip_path(directory, digest)
    if path.exists():
        read_clip(directory, digest, len(data))
        return
    directory.mkdir(parents=True, exist_ok=True)
    used = sum(clip.stat().st_size for clip in directory.glob("*.webm") if clip.is_file())
    if used + len(data) > MAX_CLIP_STORAGE_BYTES:
        raise ValueError("This session has reached its 128 MiB recording storage limit")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, prefix=path.stem + ".", suffix=".tmp", delete=False) as stream:
            temporary = stream.name
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def read_clip(directory, digest, byte_count):
    path = clip_path(directory, digest)
    if not 1 <= byte_count <= MAX_CLIP_BYTES or path.stat().st_size != byte_count:
        raise ValueError("Recording size differs from its retained metadata")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Recording differs from its retained SHA-256")
    return data
