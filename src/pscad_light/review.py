"""A read-only capability for one pinned note. All filenames come from digests."""
import difflib
import json
from pathlib import Path

from . import native
from .record import terminal
from .paths import sidecar_layout
from .store import NOTE_REF_FIELDS, blob, checked, decode_text, digest, encode, is_published_note


class Review:
    def __init__(self, root, pin, *, project_archive=False):
        self.root = Path(root)
        self._project_archive = project_archive
        self.note = json.loads(checked(self.root / "note.json", pin, archive=project_archive))
        # Fixed revisions validate the input ID against the job's recomputed digest below.
        if not is_published_note(self.note, check_input_id=project_archive):
            raise ValueError("invalid note structure")
        self.job = json.loads(self._blob(self.note["record"]))
        j = self.job
        if not isinstance(j, dict):
            raise ValueError("invalid job record structure")
        ref = {k: j.get(k) for k in NOTE_REF_FIELDS}
        if (any(not isinstance(value, str) or not value for value in ref.values())
                or not isinstance(j.get("status"), str)
                or not isinstance(j.get("snapshots"), dict)):
            raise ValueError("invalid job record structure")
        version = j.get("input")
        if (not isinstance(version, dict) or "settings" not in version
                or any(not isinstance(version.get(k), dict) for k in ("files", "dependencies"))):
            raise ValueError("invalid job record structure")
        try:
            input_id = digest(encode(version))
        except ValueError:
            raise ValueError("invalid job record structure") from None
        stage = "posthoc" if j["status"] == "posthoc" else "dispatch"
        if (ref != self.note["ref"] or j["snapshot_id"] != j["snapshots"].get(stage)
                or j["input_id"] != input_id):
            raise ValueError("note/version mismatch")
        events = j.get("events")
        if (any(not isinstance(j.get(k, {}), dict) for k in ("compiled", "outputs"))
                or not isinstance(j.get("gaps"), list) or not isinstance(events, list)
                or any(not isinstance(e, dict) or "name" not in e or "status" not in e for e in events)
                or "solver" not in j or "project" not in j):
            raise ValueError("invalid job record structure")
        self.pin = pin

    def notebook(self) -> dict[str, object]:
        """Start here. Author statements are claims. Use ref.job_id to inspect the evidence."""
        return dict(revision=self.pin, **self.note)

    def _blob(self, key):
        return blob(self.root, key, archive=self._project_archive)

    def _snapshot(self, stage):
        snap = json.loads(self._blob(self.job["snapshots"][stage]))
        if not isinstance(snap, dict) or not isinstance(snap.get("files"), dict):
            raise ValueError("invalid snapshot structure")
        return snap

    def _check(self, job_id):
        if job_id != self.job["job_id"]:
            raise ValueError("outside this note")

    def _inventory(self):
        j = self.job
        missing = []
        stages = {}
        verified = set()
        for stage in j["snapshots"]:
            try:
                snap = self._snapshot(stage)
                stages[stage] = snap
            except (KeyError, ValueError, OSError):
                missing.append(stage)
                continue
            for name, key in snap["files"].items():
                if isinstance(key, str) and key in verified:
                    continue
                try:
                    self._blob(key)
                    verified.add(key)
                except (ValueError, OSError):
                    missing.append(f"{stage}/{name}")
        extra = {name: key for name, key in j.get("outputs", {}).items()
                 if not name.lower().endswith((".inf", ".out"))}
        for name, key in {**j.get("compiled", {}), "logs": j.get("logs"), **extra}.items():
            try:
                if not key:
                    raise ValueError("missing")
                self._blob(key)
            except (ValueError, OSError):
                missing.append(name)
        if not j.get("compiled"):
            missing.append("compiled")
        for required in ("before", "saved", "reopened", "dispatch", "solver_start_disk", "after"):
            if required not in stages and required not in missing:
                missing.append(required)
        return stages, missing

    def experiment(self, job_id: str) -> dict[str, object]:
        """Input and job receipt, observed SDK facts by stage, artifact names, PGB and gaps."""
        self._check(job_id)
        return self._report(native.read(self.job, self._blob)[0])

    def _report(self, native_info):
        j = self.job
        stages, missing = self._inventory()
        if any(k.lower().endswith(".infx") for k in missing):
            native_info["complete"] = False
            native_info["issues"].append("supplementary index missing or changed")
        version = j["input"]
        dispatch = stages.get("dispatch", {}).get("files")
        solver = stages.get("solver_start_disk", {}).get("files")
        after = stages.get("after", {}).get("files")
        attribution = "unverified"
        if (dispatch and dispatch == version["files"] and solver and solver == after
                and version["dependencies"] == j.get("dependencies_after")
                and not j["gaps"] and not missing):
            attribution = "stable_disk" if dispatch == solver else "changed_disk_review_diff"
        owned = (j.get("unexpected") == [] and j["status"] == "closed"
                 and j.get("error") is None and j.get("response") is not False
                 and j["solver"] == terminal(j["events"], j["project"]) == "succeeded")
        return dict(record={k: v for k, v in j.items() if k != "events"},
                    solver_disk_id=digest(encode(solver)) if solver else None,
                    events=len(j["events"]), stages=stages, missing_or_changed=missing,
                    input_status=attribution, native=native_info,
                    waveform_job=j["job_id"] if owned and native_info["complete"] else None)

    def evidence(self, job_id: str, section: str, name: str = "", stage: str = "",
                 compare_to: str = "", offset: int = 0, limit: int = 60) -> dict[str, object]:
        """Numbered text. section is model (stage + file name, optional compare_to stage),
        compiled (name), index (.inf/.infx name), events or logs. Offsets start at zero.
        """
        self._check(job_id)
        j = self.job
        if offset < 0 or not 1 <= limit <= 200:
            raise ValueError("page bounds")
        try:
            if section == "events":
                return dict(total=len(j["events"]), events=j["events"][offset:offset + limit])
            if section == "model":
                key = self._snapshot(stage)["files"][name]
            elif section == "compiled":
                key = j["compiled"][name]
            elif section == "index" and name.lower().endswith((".inf", ".infx")):
                key = j["outputs"][name]
            elif section == "logs":
                key = j["logs"]
            else:
                raise ValueError("unknown section")
            lines = decode_text(self._blob(key)).splitlines()
            ids = [key]
            if compare_to and section == "model":
                other = self._snapshot(compare_to)["files"][name]
                ids.append(other)
                lines = list(difflib.unified_diff(lines, decode_text(self._blob(other)).splitlines(),
                                                  stage, compare_to, lineterm=""))
        except ValueError as exc:
            if str(exc).startswith("unsupported text encoding"):
                raise
            raise ValueError("missing, changed or unauthorized evidence") from None
        except (KeyError, OSError):
            raise ValueError("missing, changed or unauthorized evidence") from None
        return dict(sha256=ids, total_lines=len(lines), first_line=offset + 1,
                    lines=lines[offset:offset + limit])

    def waveform(self, job_id: str, pgb: list[int], offset: int = 0, limit: int = 100,
                 summary: bool = False, step: int = 1) -> dict[str, object]:
        """Time and PGB numbers in requested order as exact native text. Zero-based row offset.
        Null waveform_job means unverified or partial. Check input_status separately.
        """
        self._check(job_id)
        if (offset < 0 or not 1 <= limit <= 1000 or not 1 <= len(pgb) <= 16
                or len(pgb) != len(set(pgb)) or any(type(i) is not int for i in pgb)
                or type(summary) is not bool or type(step) is not int or step < 1):
            raise ValueError("invalid page or PGB selection")
        info, table = native.read(self.job, self._blob)
        report = self._report(info)
        if any(i not in table for i in pgb):
            raise ValueError("unavailable or changed column")
        times = table[pgb[0]][0]
        if any(table[i][0] != times for i in pgb):
            raise ValueError("time axes differ")
        rows = [[table[pgb[0]][1][r][0]] + [table[i][1][r][table[i][2]] for i in pgb]
                for r in range(offset, len(times), step)[:limit]]
        out = dict(total=len(times), offset=offset, pgb=pgb, rows=rows, issues=info["issues"],
                   waveform_job=report["waveform_job"], input_status=report["input_status"])
        if summary:
            out["stats"] = native.channel_stats(table, pgb)
        return out


class ProjectReview:
    """Read reviewable cases beside one project for the current session."""

    def __init__(self, project):
        from .discovery import _list_cases

        self.layout = sidecar_layout(project, create=False)
        listing = _list_cases(self.layout, for_review=True)
        self.project = listing["project"]
        self.sidecar = listing["sidecar"]
        self.issues = list(listing.get("issues", []))
        self.warnings = []
        self._reviews = {}
        self._cases = []
        names = set()
        for item in listing["cases"]:
            case_id = item["id"]
            directory = self.layout["root"] / case_id
            note_path = directory / "note.json"
            try:
                note_pin = digest(checked(note_path, archive=True))
                reader = Review(directory, note_pin, project_archive=True)
            except (OSError, ValueError):
                self.issues.append(f"{case_id}/note.json: unreadable review record")
                continue
            key = item["name"].casefold()
            if key in names:
                self.issues.append(f"duplicate case name: {item['name']}")
                continue
            job_id = reader.job["job_id"]
            if job_id in self._reviews:
                msg = f"{case_id}: duplicate job_id {job_id} skipped"
                self.warnings.append(msg)
                self.issues.append(msg)
                continue
            names.add(key)
            self._reviews[job_id] = reader
            self._cases.append((case_id, reader))

    def notebook(self) -> dict[str, object]:
        """List experiments discoverable beside the current project."""
        cases = []
        for case_id, reader in self._cases:
            note = reader.notebook()
            cases.append({
                "case_id": case_id,
                "job_id": reader.job["job_id"],
                "revision": note["revision"],
                "ref": note["ref"],
                "fields": note["fields"],
            })
        out = {"project": self.project, "sidecar": self.sidecar,
               "cases": cases, "issues": sorted(set(self.issues))}
        if self.warnings:
            out["warnings"] = list(self.warnings)
        return out

    def _reader(self, job_id):
        try:
            return self._reviews[job_id]
        except KeyError:
            raise ValueError("job is outside this project") from None

    def experiment(self, job_id: str) -> dict[str, object]:
        return self._reader(job_id).experiment(job_id)

    def evidence(self, job_id: str, section: str, name: str = "", stage: str = "",
                 compare_to: str = "", offset: int = 0, limit: int = 60) -> dict[str, object]:
        return self._reader(job_id).evidence(job_id, section, name, stage, compare_to, offset, limit)

    def waveform(self, job_id: str, pgb: list[int], offset: int = 0,
                 limit: int = 100, summary: bool = False, step: int = 1) -> dict[str, object]:
        return self._reader(job_id).waveform(job_id, pgb, offset, limit, summary, step)
