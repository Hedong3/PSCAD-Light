"""In-process evidence capture. The caller owns the private model and SDK."""
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from .paths import default_run_parent, ensure_isolated, sidecar_layout
from .store import atomic, checked, digest, encode, put


def now():
    return datetime.now(UTC).isoformat()


def directory(base, request):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", request):
        raise ValueError("bad request")
    return Path(base) / ("experiment-" + request)


def lookup(base, request):
    root = directory(base, request)
    if not root.exists():
        return {"status": "absent"}
    try:
        return json.loads(checked(root / "job.json"))
    except FileNotFoundError:
        return {"status": "unknown", "request": request}


def terminal(events, project):
    """X4 run() returns None even on failure. Require ordered, scoped wire evidence."""
    if any(e["status"] == "END" and e.get("success") == "false" for e in events):
        return "failed"
    edges = [e for e in events if e["name"] in ("EMTDC RUN", "Workspace")
             and e["status"] in ("BEGIN", "END")]
    if [(e["name"], e["status"]) for e in edges] != [
        ("Workspace", "BEGIN"), ("EMTDC RUN", "BEGIN"),
        ("EMTDC RUN", "END"), ("Workspace", "END"),
    ]:
        return "unknown"
    if any(e.get("project") != project for e in edges[1:3]):
        return "unknown"
    details = [e.get("detail", {}) for e in edges]
    if any(not isinstance(detail, dict) for detail in details):
        return "unknown"
    tasks = [detail.get("Task") for detail in details]
    if tasks != tasks[::-1]:
        return "unknown"
    return "succeeded" if all(e.get("success") == "true" for e in edges) else "unknown"


class BuildLog:
    """X4 rxtx_logger for a task script. Bind only around the single SDK run call."""
    task = None

    def tx_log(self, node):
        pass

    def rx_log(self, node):
        if self.task is None:
            return
        for event in node.findall("event[@type='BuildEvent']"):
            phase = event.find("type")
            project = event.find("project")
            if phase is None:
                self.task.job["gaps"].append(["event", "missing type"])
                continue
            self.task.event(phase.get("name"), phase.get("status"),
                            project.get("name") if project is not None else None,
                            node.get("success"), wire=node.get("sequence-id"),
                            timestamp=node.get("timestamp"), detail=dict(phase.attrib))


class Capture:
    """One request directory per call. A crash leaves a non-reusable claim."""

    def __init__(self, base=None, request=None, project=None, origin=None, *, project_path=None):
        if request is None or project is None or origin is None:
            raise TypeError("request, project and origin are required")
        self.project_path = Path(project_path).absolute() if project_path is not None else None
        self.sidecar = None
        if self.project_path is not None:
            self.sidecar = sidecar_layout(self.project_path, create=True)
            if base is None:
                base = self.sidecar["experiments"]
        if base is None:
            raise TypeError("base or project_path is required")
        self.root = directory(base, request)
        self.root.mkdir()  # Never reopen a claim for writing.
        self.job = dict(request=request, project=project, origin=origin, accepted=now(),
                        job_id=uuid4().hex, run_id=uuid4().hex, pid=os.getpid(),
                        snapshots={}, events=[], gaps=[], solver="unknown", status="accepted")
        self.flush()

    @classmethod
    def for_project(cls, project_path, request, project, origin):
        return cls(None, request, project, origin, project_path=project_path)

    def flush(self):
        atomic(self.root / "job.json", encode(self.job))

    def snapshot(self, stage, inputs, facts):
        if stage in self.job["snapshots"]:
            raise ValueError("repeated stage")
        if self.project_path is not None:
            ensure_isolated(self.project_path, inputs.values())
        files = {name: put(self.root, checked(p)) for name, p in inputs.items()}
        data = encode(dict(files=files, facts=facts, at=now()))
        key = put(self.root, data)
        self.job["snapshots"][stage] = key
        self.flush()
        return files

    def prepare(self, inputs, settings, facts, output_parent=None, dependencies=None):
        if self.job["status"] != "accepted":
            raise ValueError("already dispatched")
        self.inputs = dict(inputs)
        if self.project_path is not None:
            ensure_isolated(self.project_path, inputs.values(), output_parent)
        self.parent = (Path(output_parent) if output_parent is not None else
                       default_run_parent(self.project_path, create=True) if self.project_path is not None else None)
        if self.parent is None:
            raise TypeError("output_parent or project_path is required")
        self.dependencies = dict(dependencies or {})
        self.initial = self.snapshot("dispatch", inputs, facts)
        libs = {k: digest(checked(p)) for k, p in self.dependencies.items()}
        version = dict(files=self.initial, dependencies=libs, settings=settings)
        entries = sorted(p.name for p in self.parent.iterdir())
        unexpected = sorted(set(entries) - {Path(p).name for p in inputs.values()
                                            if Path(p).parent == self.parent})
        self.job.update(input=version, input_id=digest(encode(version)),
                        snapshot_id=self.job["snapshots"]["dispatch"],
                        initial_entries=entries, unexpected=unexpected)
        if (unexpected or not inputs or not settings
                or any(Path(p).suffix.lower() in {".inf", ".infx", ".out"} for p in inputs.values())):
            self.job.update(status="rejected", finished=now())
            self.flush()
            raise ValueError("incomplete inputs or not a clean output location")
        self.job.update(status="dispatched", dispatched=now())
        self.flush()

    def posthoc(self, output_parent, settings):
        """Keep only after-the-fact files, with no dispatch, process or input attribution."""
        if self.job["status"] != "accepted":
            raise ValueError("already dispatched")
        self.parent = Path(output_parent)
        self.snapshot("posthoc", {}, {})
        version = dict(files={}, dependencies={}, settings=settings)
        self.job.update(status="posthoc", input=version, input_id=digest(encode(version)),
                        snapshot_id=self.job["snapshots"]["posthoc"],
                        outputs=self._artifacts({".inf", ".infx", ".out"}), finished=now())
        self.flush()

    def _artifacts(self, extensions):
        result = {}
        for p in self.parent.glob("*/*"):
            if p.suffix.lower() in extensions:
                try:
                    result[p.relative_to(self.parent).as_posix()] = put(self.root, checked(p))
                except (OSError, ValueError) as exc:
                    self.job["gaps"].append([p.name, type(exc).__name__])
        return result

    def event(self, name, status, project, success, **details):
        if self.job["status"] != "dispatched":
            raise ValueError("event outside dispatch")
        self.job["events"].append(dict(name=name, status=status, project=project,
                                       success=success, at=now(), **details))
        if (name, status, project) == ("EMTDC RUN", "BEGIN", self.job["project"]):
            try:
                self.snapshot("solver_start_disk", self.inputs, {})
                self.job["compiled"] = self._artifacts({".f", ".f90", ".dta", ".map", ".mak"})
            except (ValueError, OSError) as exc:
                self.job["gaps"].append(["solver_start", type(exc).__name__])
        self.flush()

    def finish(self, *, error=None, response=None, logs=""):
        if self.job["status"] != "dispatched":
            raise ValueError("not dispatched")
        job = self.job
        job.update(returned=now(), response=response, error=error, logs=put(self.root, logs.encode()))
        if error is None:
            job["solver"] = "failed" if response is False else terminal(job["events"], job["project"])
        self.flush()
        try:
            after = self.snapshot("after", self.inputs, {})
            job["disk_changes"] = sorted(k for k in after if self.initial[k] != after[k])
            job["dependencies_after"] = {k: digest(checked(p)) for k, p in self.dependencies.items()}
        except (ValueError, OSError) as exc:
            job["gaps"].append(["after", type(exc).__name__])
        job["outputs"] = self._artifacts({".inf", ".infx", ".out", ".log", ".msg"})
        job.update(status="closed", finished=now())
        self.flush()
