"""A trusted author publishes one note per directory. Reviewers pin its digest."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from .paths import archive_stat, read_archive_file


NOTE_FIELDS = {"question", "change", "observations", "interpretation", "unknowns"}
NOTE_REF_FIELDS = ("job_id", "run_id", "snapshot_id", "input_id")


def _valid_note_fields(fields):
    return isinstance(fields, dict) and fields.keys() == NOTE_FIELDS and all(
        isinstance(value, str) for value in fields.values()
    )


def _valid_blob_id(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def is_published_note(note, *, check_input_id=True):
    """Recognize the publish envelope before following its record reference."""
    if (not isinstance(note, dict) or "revision" in note or "previous" not in note
            or not _valid_note_fields(note.get("fields")) or not _valid_blob_id(note.get("record"))):
        return False
    ref = note.get("ref")
    previous = note["previous"]
    return (isinstance(ref, dict) and ref.keys() == set(NOTE_REF_FIELDS)
            and all(isinstance(value, str) and value for value in ref.values())
            and _valid_blob_id(ref["snapshot_id"])
            and (not check_input_id or _valid_blob_id(ref["input_id"]))
            and (previous is None or _valid_blob_id(previous)))


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def digest(data):
    return sha256(data).hexdigest()


def checked(path, expected=None, *, archive=False):
    """Read a file and optionally compare its SHA-256 digest."""
    path = Path(path)
    data = read_archive_file(path, archive_stat(path)) if archive else path.read_bytes()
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


def blob(root, key, *, archive=False):
    if not _valid_blob_id(key):
        raise ValueError("invalid identifier")
    return checked(root / (key + ".blob"), key, archive=archive)


def put(root, data):
    key = digest(data)
    path = root / (key + ".blob")
    if path.exists():
        blob(root, key)
    else:
        atomic(path, data)
    return key


def decode_text(data):
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    raise ValueError("unsupported text encoding (expected utf-8 or gb18030)")


def publish(root, fields, previous=None):
    """Local writer only. Pin the final job, not the author's claims."""
    root = Path(root)
    lock = root / "writing"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise FileExistsError(
            f"publish lock exists: {lock}; if no concurrent publish is running, delete this writing file to recover"
        ) from exc
    try:
        note = root / "note.json"
        current = digest(checked(note)) if note.exists() else None
        if previous != current:
            raise ValueError("note conflict")
        if set(fields) != NOTE_FIELDS or not all(isinstance(v, str) for v in fields.values()):
            raise ValueError("invalid note fields")
        raw = checked(root / "job.json")
        job = json.loads(raw)
        if job.get("status") not in {"closed", "posthoc"} or not job.get("finished"):
            raise ValueError("job unresolved or rejected")
        if current and json.loads(checked(note, current))["record"] != digest(raw):
            raise ValueError("job changed")
        ref = {k: job[k] for k in NOTE_REF_FIELDS}
        data = encode(dict(fields=fields, ref=ref, record=put(root, raw), previous=current))
        atomic(note, data)
        return digest(data)
    finally:
        lock.unlink()
