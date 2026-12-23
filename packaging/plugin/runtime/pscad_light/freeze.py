"""Private script freeze and read-only association checks."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import shutil
from uuid import uuid4

from .paths import sidecar_layout
from .store import atomic, digest, encode

SCHEMA = "pscad-light.freeze.v1"
VERIFY_SCHEMA = "pscad-light.freeze-verify.v1"
FACT_KEYS = (
    "job_id", "request_id", "source_revision", "input_digest",
    "run_manifest_sha256", "analysis_parameters", "parameters",
    "record_sha256", "record_revision", "status",
)
__all__ = ["freeze", "verify", "SCHEMA", "VERIFY_SCHEMA"]


def _abs(path) -> Path:
    return Path(os.path.abspath(os.fspath(path)))


def _rel(path: Path, root: Path) -> str:
    try:
        rel = _abs(path).relative_to(_abs(root))
    except ValueError:
        raise ValueError("path outside work directory") from None
    if not rel.parts or any(p in {"", ".", ".."} for p in rel.parts):
        raise ValueError("invalid relative path")
    return rel.as_posix()


def _text(value, name: str, *, required=False, is_id=False) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip() or (is_id and ("/" in value or "\\" in value or value in {".", ".."})):
        raise ValueError(f"invalid {name}")
    return value


def _json_obj(path: Path) -> tuple[dict, bytes]:
    try:
        raw = path.read_bytes()
        val = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise ValueError("invalid JSON record") from exc
    if not isinstance(val, dict):
        raise ValueError("JSON object required")
    return val, raw


def _expand(value, workdir: Path, role: str) -> list[tuple[Path, str, str]]:
    items = [] if value is None else ([value] if isinstance(value, (str, os.PathLike)) else list(value))
    out = []
    for item in items:
        p = Path(item)
        path = _abs(p if p.is_absolute() else workdir / p)
        children = sorted((c for c in path.rglob("*") if c.is_file()), key=lambda c: c.as_posix().casefold()) if path.is_dir() else [path]
        for child in children:
            rel = _rel(child, workdir)
            if not child.is_file():
                raise ValueError("file missing")
            out.append((child, rel, role))
    return out


def _flat_facts(value: dict) -> dict:
    ref = value.get("ref") if isinstance(value.get("ref"), dict) else {}
    out = {}
    for k in FACT_KEYS:
        v = value.get(k)
        if v in (None, ""):
            v = ref.get(k)
        if v not in (None, ""):
            out[k] = v
    return out


def _archive_facts(archive) -> dict:
    root = _abs(archive)
    if not root.is_dir():
        raise ValueError("archive directory missing")
    def read_blob(key):
        blob = root / f"{key}.blob" if isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key) else None
        return _json_obj(blob) if blob and blob.is_file() else (None, None)
    facts: dict = {}
    for name in ("job.json", "note.json"):
        path = root / name
        if not path.is_file():
            continue
        record, raw = _json_obj(path)
        if name == "note.json":
            record, raw = read_blob(record.get("record"))
            if record is None:
                continue
        facts.update(_flat_facts(record))
        facts.setdefault("record_sha256", digest(raw))
        snaps = record.get("snapshots")
        snap, _ = read_blob(snaps.get("dispatch") if isinstance(snaps, dict) else None)
        if snap is not None:
            facts.update(_flat_facts(snap))
    return facts


def _result(root, manifest_path, manifest_sha, files, checks, issues, status):
    issues = sorted(set(map(str, issues)), key=str.casefold)
    ok = not issues
    return {
        "schema": VERIFY_SCHEMA, "ok": ok, "matched": ok,
        "summary": "matched" if ok else f"failed: {issues[0]}",
        "freeze": {"root": str(root), "manifest": str(manifest_path)},
        "manifest_sha256": manifest_sha, "files": files,
        "association": {"status": status if ok else "failed", "checks": checks, "issues": issues},
        "issues": issues,
        "execution": {"executed": False, "sdk_imported": False, "pscad_started": False},
    }


def freeze(
    project_path, workdir, entrypoint, modules=None, configs=None, *,
    private_root=None, freeze_id=None, job_id=None, request_id=None,
    source_revision=None, input_summary=None, input_digest=None,
    parameters=None, purpose="research", mode=None, metadata=None,
) -> dict[str, object]:
    """Copy declared files to a private sidecar and write a manifest."""
    workdir = _abs(workdir)
    if not workdir.is_dir():
        raise ValueError("work directory missing")
    source_revision, purpose = _text(source_revision, "source_revision", required=True), _text(purpose, "purpose", required=True)
    job_id, request_id = _text(job_id, "job_id", is_id=True), _text(request_id, "request_id", is_id=True)
    mode = _text(mode, "mode") if mode is not None else ("simulation" if job_id else "analysis")
    metadata, input_summary, parameters = metadata or {}, input_summary or {}, parameters or {}
    input_digest = _text(input_digest, "input_digest") or digest(encode(input_summary))
    if not re.fullmatch(r"[0-9a-fA-F]{64}", input_digest):
        raise ValueError("invalid input_digest")

    layout = sidecar_layout(project_path, create=False)
    sidecar, proj_dir = layout["root"], _abs(layout["project"].parent)
    if workdir == proj_dir:
        raise ValueError("work directory cannot be the project directory")
    base = sidecar / "freeze" / "experiments" if private_root is None else _abs(private_root)
    if base.is_relative_to(proj_dir) and not base.is_relative_to(sidecar):
        raise ValueError("private root must use the sidecar or an external archive root")
    target = base / (_text(freeze_id, "freeze_id", is_id=True) or f"freeze-{uuid4().hex}")
    if target.exists() or target.is_relative_to(workdir) or workdir.is_relative_to(target):
        raise ValueError("freeze destination already exists or overlaps work directory")

    entries = [*_expand(entrypoint, workdir, "entrypoint"), *_expand(modules, workdir, "module"), *_expand(configs, workdir, "config")]
    if not entries:
        raise ValueError("no files declared")
    seen_rel = set()
    for _, rel, _ in entries:
        if rel.casefold() in seen_rel:
            raise ValueError("duplicate file")
        seen_rel.add(rel.casefold())
    ep = Path(entrypoint)
    entry = _rel(_abs(ep if ep.is_absolute() else workdir / ep), workdir)
    if entry.casefold() not in seen_rel:
        raise ValueError("entrypoint must be a declared file")

    target.mkdir(parents=True, exist_ok=False)
    try:
        files_root = target / "files"
        file_map = {}
        for src, rel, role in sorted(entries, key=lambda item: item[1].casefold()):
            data = src.read_bytes()
            dst = files_root / Path(rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            atomic(dst, data)
            file_map[rel] = {"sha256": digest(data), "size": len(data), "role": role}
        manifest: dict[str, object] = {
            "schema_version": 1, "kind": SCHEMA, "freeze_id": target.name,
            "created_at": datetime.now(UTC).isoformat(), "purpose": purpose, "mode": mode,
            "entrypoint": entry, "files": file_map, "source_revision": source_revision,
            "input_digest": input_digest, "input_summary": input_summary, "parameters": parameters,
            **({"job_id": job_id} if job_id is not None else {}),
            **({"request_id": request_id} if request_id is not None else {}),
            **({"metadata": metadata} if metadata else {}),
        }
        manifest_path, raw = target / "manifest.json", encode(manifest)
        atomic(manifest_path, raw)
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return {
        "schema": SCHEMA, "freeze_dir": str(target), "manifest": str(manifest_path),
        "manifest_sha256": digest(raw), "freeze_id": target.name,
        "entrypoint": entry, "files": list(file_map),
        "job_id": job_id, "request_id": request_id, "source_revision": source_revision, "mode": mode,
    }


def verify(
    freeze_path, facts=None, *, archive=None, run_manifest_sha256=None,
    manifest_sha256=None, expected_job_id=None, expected_request_id=None,
    expected_source_revision=None, expected_input_digest=None,
    analysis_parameters=None, record_sha256=None, expected_record_revision=None,
) -> dict[str, object]:
    """Verify a frozen directory without executing or importing anything."""
    cand = _abs(freeze_path)
    manifest_path = cand / "manifest.json" if cand.is_dir() else cand
    if not manifest_path.is_file():
        raise ValueError("manifest missing")
    root = manifest_path.parent
    try:
        manifest, raw = _json_obj(manifest_path)
    except ValueError as exc:
        return _result(root, manifest_path, None, {"expected": 0, "checked": 0, "missing": [], "changed": [], "extra": []}, {}, [str(exc)], "failed")

    current_sha, issues = digest(raw), []
    if manifest.get("schema_version") != 1 or manifest.get("kind") != SCHEMA:
        issues.append("manifest schema mismatch")
    if manifest_sha256 is not None and manifest_sha256 != current_sha:
        issues.append("manifest digest mismatch")
    file_map = manifest.get("files")
    if not isinstance(file_map, dict) or not all(isinstance(k, str) and isinstance(v, dict) for k, v in file_map.items()):
        raise ValueError("invalid manifest files")

    files_root, expected_names, missing, changed, checked = root / "files", set(), [], [], 0
    for rel_key, info in sorted(file_map.items(), key=lambda item: item[0].casefold()):
        try:
            path = files_root / Path(rel_key)
            rel = _rel(path, files_root)
            if rel != Path(rel_key).as_posix() or Path(rel_key).is_absolute():
                raise ValueError("invalid manifest path")
            expected_names.add(rel)
            if not path.is_file():
                missing.append(rel_key)
            elif not isinstance(info.get("sha256"), str) or digest(path.read_bytes()) != info["sha256"]:
                changed.append(rel)
            else:
                checked += 1
        except (OSError, ValueError):
            missing.append(rel_key)
    extras = sorted(p.relative_to(files_root).as_posix() for p in files_root.rglob("*")
                    if p.is_file() and p.relative_to(files_root).as_posix() not in expected_names) if files_root.exists() else []
    issues += [msg for flagged, msg in ((missing, "missing frozen file"), (changed, "changed frozen file"), (extras, "unexpected frozen file")) if flagged]
    if not isinstance(manifest.get("entrypoint"), str) or manifest["entrypoint"] not in expected_names:
        issues.append("entrypoint missing from manifest")

    merged: dict = {}
    if facts is not None:
        if not isinstance(facts, dict):
            raise ValueError("facts must be a JSON object")
        merged.update(_flat_facts(facts))
    if archive is not None:
        for k, v in _archive_facts(archive).items():
            if k in merged and merged[k] != v:
                issues.append(f"conflicting archive fact: {k}")
            merged.setdefault(k, v)

    expected_values = {
        "job_id": expected_job_id if expected_job_id is not None else manifest.get("job_id"),
        "request_id": expected_request_id if expected_request_id is not None else manifest.get("request_id"),
        "source_revision": expected_source_revision if expected_source_revision is not None else manifest.get("source_revision"),
        "input_digest": expected_input_digest if expected_input_digest is not None else manifest.get("input_digest"),
        "record_sha256": record_sha256, "record_revision": expected_record_revision,
        "run_manifest_sha256": run_manifest_sha256,
    }
    checks = {}
    for key, exp in expected_values.items():
        if exp in (None, ""):
            continue
        act = current_sha if key == "run_manifest_sha256" else merged.get(key, manifest.get(key))
        checks[key] = {"expected": exp, "actual": act, "matched": act == exp}
        if act != exp:
            issues.append(f"{key} mismatch" if act is not None else f"missing {key} fact")
    if analysis_parameters is not None:
        exp = analysis_parameters
        act = merged.get("analysis_parameters", merged.get("parameters", manifest.get("analysis_parameters", manifest.get("parameters"))))
        checks["analysis_parameters"] = {"expected": exp, "actual": act, "matched": act == exp}
        if act != exp:
            issues.append("analysis_parameters mismatch")
    if manifest.get("job_id") is not None and not merged and expected_job_id is None and run_manifest_sha256 is None:
        issues.append("missing Light facts for job association")
    if merged.get("status") in {"rejected", "expired", "stale"}:
        issues.append("record is not current")

    status = "local-only" if not merged and not any(v not in (None, "") for v in expected_values.values()) else "matched"
    stats = {"expected": len(file_map), "checked": checked, "missing": sorted(set(missing)), "changed": sorted(set(changed)), "extra": extras}
    return _result(root, manifest_path, current_sha, stats, checks, issues, status)
