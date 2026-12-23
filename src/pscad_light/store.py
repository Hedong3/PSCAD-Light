"""A trusted author publishes one note per directory. Reviewers pin its digest."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from uuid import uuid4


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def digest(data):
    return sha256(data).hexdigest()


def checked(path, expected=None):
    """Read a file and optionally compare its SHA-256 digest."""
    data = Path(path).read_bytes()
    if expected is not None and digest(data) != expected:
        raise ValueError("digest mismatch")
    return data


def atomic(path, data):
    tmp = path.with_name(uuid4().hex + ".tmp")
    try:
        with tmp.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def blob(root, key):
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("invalid identifier")
    return checked(root / (key + ".blob"), key)


def put(root, data):
    key = digest(data)
    path = root / (key + ".blob")
    if path.exists():
        blob(root, key)
    else:
        atomic(path, data)
    return key


def publish(root, fields, previous=None):
    """Local writer only. Pin the final job, not the author's claims."""
    root = Path(root)
    lock = root / "writing"
    lock.touch(exist_ok=False)
    try:
        note = root / "note.json"
        current = digest(checked(note)) if note.exists() else None
        if previous != current:
            raise ValueError("note conflict")
        if set(fields) != {"question", "change", "observations", "interpretation", "unknowns"} or not all(
            isinstance(v, str) for v in fields.values()
        ):
            raise ValueError("invalid note fields")
        raw = checked(root / "job.json")
        job = json.loads(raw)
        if job.get("status") not in {"closed", "posthoc"} or not job.get("finished"):
            raise ValueError("job unresolved or rejected")
        if current and json.loads(checked(note, current))["record"] != digest(raw):
            raise ValueError("job changed")
        ref = {k: job[k] for k in ("job_id", "run_id", "snapshot_id", "input_id")}
        data = encode(dict(fields=fields, ref=ref, record=put(root, raw), previous=current))
        atomic(note, data)
        return digest(data)
    finally:
        lock.unlink()
