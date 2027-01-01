"""Read-only discovery of research cases beside one PSCAD project.

Permissive reader for case manifests, notes, or Capture ``job.json``/``note.json``
pairs. Nothing is executed or written during discovery.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import stat

from .paths import SIDECAR_DIRS, archive_stat, read_archive_file, sidecar_layout
from .store import digest, is_published_note


SCHEMA = "pscad-light.case-list.v1"
MANIFEST_NAMES = ("case.json", "manifest.json", "run_manifest.json")
README_NAMES = ("README.md", "README.txt")
NOTE_NAMES = ("note.md", "notes.md")
SCRIPT_SUFFIXES = {".py", ".ps1", ".m", ".bat", ".cmd"}
CONTEXT_NAMES = set(MANIFEST_NAMES + README_NAMES + NOTE_NAMES + ("job.json", "note.json"))
FREEZE_DIR = "freeze"
RUN_SHA = "run_manifest_sha256"
HEX64_RE = re.compile(r"[0-9a-fA-F]{64}")

FIELD_ALIASES = {
    "name": ("name", "case_name", "title"),
    "research_question": ("research_question", "question", "research_goal"),
    "script_entrypoints": ("script_entrypoints", "entrypoints", "entrypoint", "scripts", "script"),
    "dependencies": ("dependencies", "required_modules", "python_dependencies"),
    "project_model_versions": ("project_model_versions", "model_versions", "versions", "model_version"),
    "verification_scope": ("verification_scope", "validation_scope", "verified_scope"),
    "known_pitfalls": ("known_pitfalls", "pitfalls", "known_issues"),
    "job_id": ("job_id",),
    "run_manifest_sha256": ("run_manifest_sha256",),
    "trusted_note_revision": ("trusted_note_revision", "note_revision"),
    "input_sources": ("input_sources", "sources", "inputs"),
    "analysis_basis": ("analysis_basis", "analysis_method", "analysis_approach"),
}
LIST_FIELDS = {"script_entrypoints", "dependencies", "project_model_versions", "input_sources"}
TEXT_LABELS = {
    "research_question": ("research question", "research goal", "question", "研究问题", "研究目标"),
    "script_entrypoints": ("script entrypoint", "script entrypoints", "entrypoint", "scripts", "脚本入口"),
    "dependencies": ("dependencies", "required modules", "依赖", "本地模块依赖"),
    "project_model_versions": ("project/model version", "project model versions", "model version", "适用工程/模型版本"),
    "verification_scope": ("verification scope", "validation scope", "验证范围"),
    "known_pitfalls": ("known pitfalls", "pitfalls", "known issues", "已知陷阱", "已知问题"),
    "input_sources": ("input sources", "inputs", "输入来源"),
    "analysis_basis": ("analysis basis", "analysis method", "分析口径", "分析方法"),
    "job_id": ("job id", "job_id", "作业号"),
    "run_manifest_sha256": ("run manifest sha256", "run_manifest_sha256"),
    "trusted_note_revision": ("trusted note revision", "note revision", "可信笔记修订"),
}
LABEL_TO_FIELD = {a.casefold(): f for f, aliases in TEXT_LABELS.items() for a in aliases}


def _entry(path: Path, root: Path, issues: list[str]):
    try:
        return archive_stat(path)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        issues.append(f"{path.relative_to(root).as_posix()}: unreadable or indirect archive entry")
        return None


def _read_optional(path: Path, root: Path, issues: list[str]) -> bytes | None:
    info = _entry(path, root, issues)
    if info is None or not stat.S_ISREG(info.st_mode):
        return None
    try:
        return read_archive_file(path, info)
    except (OSError, ValueError):
        issues.append(f"{path.relative_to(root).as_posix()}: unreadable file")
        return None


def _json_file(path: Path, root: Path, issues: list[str]) -> tuple[dict | None, bytes | None]:
    raw = _read_optional(path, root, issues)
    if raw is None:
        return None, None
    rel = path.relative_to(root).as_posix()
    try:
        value = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        issues.append(f"{rel}: invalid JSON")
        return None, raw
    if not isinstance(value, dict):
        issues.append(f"{rel}: JSON object required")
        return None, raw
    return value, raw


def _split_list(value) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(x) for x in value if isinstance(x, (str, int, float)) and str(x)]
    if isinstance(value, str):
        text = value.replace("；", ";").replace("，", ",").replace("\n", ",").replace(";", ",")
        return [x.strip() for x in text.split(",") if x.strip()]
    return []


def _lookup(data: dict, field: str):
    return next((data[k] for k in FIELD_ALIASES[field] if data.get(k) not in (None, "")), None)


def _labelled_text(text: str) -> dict[str, object]:
    result: dict[str, object] = {}
    for line in text.splitlines():
        line = line.strip().lstrip("-* ")
        sep = ":" if ":" in line else ("：" if "：" in line else "")
        if not sep:
            continue
        label, value = (part.strip() for part in line.split(sep, 1))
        field = LABEL_TO_FIELD.get(label.casefold())
        if field == RUN_SHA:
            result.setdefault(field, []).append(value)
        elif field in LIST_FIELDS:
            result.setdefault(field, []).extend(_split_list(value))
        elif field is not None and value:
            result[field] = value
    return result


def _entries(directory: Path, sidecar: Path, issues: list[str]) -> list[Path]:
    info = _entry(directory, sidecar, issues)
    if info is None or not stat.S_ISDIR(info.st_mode):
        return []
    try:
        return sorted(directory.iterdir(), key=lambda item: item.name.casefold())
    except OSError:
        issues.append(f"{directory.relative_to(sidecar).as_posix()}: unreadable directory")
        return []


def _children(root: Path, sidecar: Path, issues: list[str]) -> list[Path]:
    dirs = []
    for p in _entries(root, sidecar, issues):
        info = _entry(p, sidecar, issues)
        if info is None:
            continue
        if stat.S_ISDIR(info.st_mode):
            dirs.append(p)
        elif not (root == sidecar and p.name == "README.md" and stat.S_ISREG(info.st_mode)):
            issues.append(f"{p.relative_to(sidecar).as_posix()}: case directory required")
    return dirs


def _candidate_dirs(sidecar: Path, issues: list[str]) -> list[Path]:
    known = set(SIDECAR_DIRS) | {"cases", FREEZE_DIR}
    candidates = list(_children(sidecar / "cases", sidecar, issues))
    candidates.extend(p for p in _children(sidecar / "experiments", sidecar, issues) if p.name.startswith("experiment-"))
    candidates.extend(_children(sidecar / FREEZE_DIR / "experiments", sidecar, issues))
    for path in _children(sidecar, sidecar, issues):
        if path.name in known:
            continue
        if any(c.name in CONTEXT_NAMES or c.name.casefold() == "notes" or c.suffix.casefold() in SCRIPT_SUFFIXES
               for c in _entries(path, sidecar, issues)):
            candidates.append(path)
    return list({p.relative_to(sidecar).as_posix(): p for p in candidates}.values())


def _state(metadata: dict, record_status: str | None) -> dict[str, str]:
    state = {"working": "unknown", "frozen": "unknown", "evidence": "unknown"}
    lifecycle = metadata.get("lifecycle", metadata.get("state"))
    if isinstance(lifecycle, dict):
        state.update({k: "present" if lifecycle[k] not in (False, None, "", "unknown") else "incomplete" for k in state if k in lifecycle})
    if record_status is not None:
        state["evidence"] = "present" if record_status in {"closed", "posthoc"} else "incomplete"
    return state


def _scan_case(case: Path, sidecar: Path) -> tuple[dict[str, object], bool, list[str]]:
    issues, sources, metadata, freeze_context = [], [], {}, None
    manifest_hashes = []
    for name in MANIFEST_NAMES:
        path = case / name
        value, raw = _json_file(path, sidecar, issues)
        if value is None:
            continue
        rel = path.relative_to(sidecar).as_posix()
        sources.append(rel)
        if name == "manifest.json" and value.get("schema_version") == 1 and value.get("kind") == "pscad-light.freeze.v1":
            files = value.get("files")
            freeze_context = {
                "manifest_sha256": digest(raw), "file_count": len(files) if isinstance(files, (dict, list)) else 0,
                **{k: value.get(k, "unknown") for k in ("entrypoint", "job_id", "request_id", "source_revision", "input_digest", "purpose")},
            }
        for key, item in value.items():
            if key == RUN_SHA:
                manifest_hashes.append(item)
            elif key not in metadata:
                metadata[key] = item
            elif metadata[key] != item:
                issues.append(f"{rel}: conflicting {key}")

    text_paths = [case / n for n in README_NAMES + NOTE_NAMES]
    notes_dir = case / "notes"
    text_paths.extend(p for p in _entries(notes_dir, sidecar, issues) if p.suffix.casefold() == ".md")
    text_values: dict[str, object] = {}
    for path in text_paths:
        if (raw := _read_optional(path, sidecar, issues)) is not None:
            sources.append(path.relative_to(sidecar).as_posix())
            labels = _labelled_text(raw.decode("utf-8-sig"))
            manifest_hashes.extend(labels.pop(RUN_SHA, []))
            text_values.update(labels)

    job_path = case / "job.json"
    job, _ = _json_file(job_path, sidecar, issues)
    note_path = case / "note.json"
    note_issues = []
    note, note_raw = _json_file(note_path, sidecar, note_issues)
    published = is_published_note(note)
    record_status = None
    if job is not None:
        rel = job_path.relative_to(sidecar).as_posix()
        sources.append(rel)
        record_status = job.get("status", "unknown")
        if not isinstance(record_status, str):
            issues.append(f"{rel}: status must be a string")
            record_status = "unknown"
        metadata.setdefault("job_id", job.get("job_id"))
        if isinstance(input_files := (job.get("input", {}).get("files") if isinstance(job.get("input"), dict) else None), dict):
            metadata.setdefault("input_sources", sorted(input_files))
        metadata.setdefault("analysis_basis", job.get("analysis_basis"))
        dispatch = job.get("snapshots", {}).get("dispatch") if isinstance(job.get("snapshots"), dict) else None
        if isinstance(dispatch, str) and HEX64_RE.fullmatch(dispatch):
            snapshot, _ = _json_file(case / (dispatch + ".blob"), sidecar, issues)
            if snapshot is not None:
                manifest_hashes.append(snapshot.get(RUN_SHA))
                if isinstance(facts := snapshot.get("facts"), dict):
                    manifest_hashes.append(facts.get(RUN_SHA))
    if note_raw is not None:
        rel = note_path.relative_to(sidecar).as_posix()
        sources.append(rel)
        if note is not None:
            if not published and ("record" in note or {"fields", "ref", "previous"} <= note.keys()):
                note_issues.append(f"{rel}: invalid note structure")
            if isinstance(note.get("ref"), dict):
                metadata.setdefault("job_id", note["ref"].get("job_id"))
            note_fields = note.get("fields") if isinstance(note.get("fields"), dict) else {}
            for field in FIELD_ALIASES:
                if field == RUN_SHA:
                    manifest_hashes.extend((note.get(field), note_fields.get(field)))
                    continue
                value = _lookup(note, field) or (_lookup(note_fields, field) if note_fields else None)
                if value is not None:
                    metadata.setdefault(field, value)

    context = {
        field: (_split_list(val) if val not in (None, "") else []) if field in LIST_FIELDS
        else (str(val) if isinstance(val, (str, int, float, bool)) and val != "" else "unknown")
        for field in FIELD_ALIASES
        for val in (metadata.get(field) if metadata.get(field) not in (None, "") else text_values.get(field, _lookup(metadata, field)),)
    }

    valid = {}
    for sha in manifest_hashes:
        if sha in (None, "", "unknown"):
            continue
        if isinstance(sha, str) and HEX64_RE.fullmatch(sha):
            valid[sha.lower()] = sha
        else:
            issues.append("run_manifest_sha256: invalid digest")
    if len(valid) > 1:
        issues.append("conflicting run_manifest_sha256")
    context[RUN_SHA] = next(iter(valid.values())) if len(valid) == 1 else "unknown"
    if context["trusted_note_revision"] == "unknown" and published:
        context["trusted_note_revision"] = digest(note_raw)
    if not context["script_entrypoints"]:
        context["script_entrypoints"] = [
            p.name for p in _entries(case, sidecar, issues)
            if p.suffix.casefold() in SCRIPT_SUFFIXES
            and (info := _entry(p, sidecar, issues)) is not None and stat.S_ISREG(info.st_mode)
        ]

    raw_name = context.pop("name", None)
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() and raw_name.casefold() != "unknown" else case.name
    issues.extend(note_issues)
    completeness = "complete" if not issues and all(v not in ("unknown", []) for v in context.values()) else "incomplete"
    result = {
        "id": case.relative_to(sidecar).as_posix(), "name": name, "context": context,
        "state": _state(metadata, record_status), "record_status": record_status if record_status is not None else "unknown",
        "sources": sorted(set(sources), key=str.casefold), "completeness": completeness,
        "issues": sorted(set(issues), key=str.casefold),
    }
    if freeze_context is not None:
        result["freeze"] = freeze_context
        result["state"]["frozen"] = "present"
    return result, published, note_issues


def list_cases(project_path) -> dict[str, object]:
    """List local case context beside one PSCAD project without side effects."""
    return _list_cases(sidecar_layout(project_path, create=False))


def _list_cases(layout: dict[str, Path], *, for_review=False) -> dict[str, object]:
    sidecar, issues = layout["root"], []
    candidates = _candidate_dirs(sidecar, issues)
    cases, names = [], set()
    for candidate in candidates:
        case, published, note_issues = _scan_case(candidate, sidecar)
        if for_review:
            issues.extend(note_issues)
            if published:
                cases.append(case)
            continue
        key = case["name"].casefold()
        if key in names:
            issues.append(f"duplicate case name: {case['name']}")
            continue
        names.add(key)
        cases.append(case)
    return {
        "schema": SCHEMA, "project": {"name": layout["project"].name, "path": str(layout["project"])},
        "sidecar": str(sidecar), "cases": cases, "issues": sorted(set(issues), key=str.casefold),
    }
