import hashlib
import json
from pathlib import Path

import pytest

from pscad_light.discovery import list_cases
from pscad_light import __main__ as cli
from pscad_light.record import Capture
from pscad_light.review import ProjectReview, Review
from pscad_light.store import encode, publish, put
from sample import fields, sample


def project(tmp_path):
    path = tmp_path / "study.pscx"
    path.write_text("original", encoding="utf-8")
    sidecar = tmp_path / ".pscad-light"
    sidecar.mkdir()
    return path, sidecar


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def test_list_empty_sidecar_does_not_create_layout(tmp_path):
    project_path, sidecar = project(tmp_path)
    result = list_cases(project_path)
    assert result["schema"] == "pscad-light.case-list.v1"
    assert result["cases"] == []
    assert not (sidecar / "runs").exists()


def test_list_complete_case_and_does_not_execute_script(tmp_path):
    project_path, sidecar = project(tmp_path)
    case = sidecar / "cases" / "demo"
    case.mkdir(parents=True)
    marker = tmp_path / "executed"
    write_json(case / "case.json", {
        "name": "Demo",
        "research_question": "Does the controller recover?",
        "script_entrypoints": ["run_case.py"],
        "dependencies": ["local_helper"],
        "project_model_versions": ["PSCAD 4.6.3 / model-v2"],
        "verification_scope": "nominal and fault recovery",
        "known_pitfalls": "state transitions do not prove transmission recovery",
        "job_id": "job-1",
        "run_manifest_sha256": "a" * 64,
        "trusted_note_revision": "rev-1",
        "input_sources": ["model.pscx", "params.json"],
        "analysis_basis": "raw event and waveform evidence",
        "lifecycle": {"working": True, "frozen": True},
    })
    (case / "run_case.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n", encoding="utf-8"
    )
    (case / "README.md").write_text("ignored prose", encoding="utf-8")
    before = hashlib.sha256((case / "case.json").read_bytes()).hexdigest()

    result = list_cases(project_path)

    assert result["issues"] == []
    found = result["cases"][0]
    assert found["name"] == "Demo"
    assert found["completeness"] == "complete"
    assert found["context"]["job_id"] == "job-1"
    assert found["context"]["run_manifest_sha256"] == "a" * 64
    assert found["context"]["script_entrypoints"] == ["run_case.py"]
    assert found["state"] == {"working": "present", "frozen": "present", "evidence": "unknown"}
    assert hashlib.sha256((case / "case.json").read_bytes()).hexdigest() == before
    assert not marker.exists()


def test_list_missing_fields_is_incomplete(tmp_path):
    project_path, sidecar = project(tmp_path)
    case = sidecar / "cases" / "partial"
    case.mkdir(parents=True)
    write_json(case / "case.json", {"name": "Partial", "research_question": "Only this"})

    found = list_cases(project_path)["cases"][0]

    assert found["completeness"] == "incomplete"
    assert found["context"]["research_question"] == "Only this"
    assert found["context"]["job_id"] == "unknown"
    assert found["context"]["dependencies"] == []


def test_list_rejects_corrupt_and_out_of_bounds_metadata(tmp_path):
    project_path, sidecar = project(tmp_path)
    case = sidecar / "cases" / "bad"
    case.mkdir(parents=True)
    (case / "case.json").write_text(
        json.dumps({"script_entrypoints": ["../../outside.py"]}), encoding="utf-8"
    )
    (case / "manifest.json").write_text("{broken", encoding="utf-8")

    result = list_cases(project_path)
    found = result["cases"][0]

    assert found["completeness"] == "incomplete"
    assert found["context"]["script_entrypoints"] == ["../../outside.py"]
    assert any("invalid JSON" in issue for issue in found["issues"])


def test_list_deduplicates_duplicate_case(tmp_path):
    project_path, sidecar = project(tmp_path)
    first = sidecar / "cases" / "one"
    second = sidecar / "cases" / "two"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    write_json(first / "case.json", {"name": "same", "research_question": "q"})
    write_json(second / "case.json", {"name": "same", "research_question": "q"})

    result = list_cases(project_path)

    assert len(result["cases"]) == 1
    assert any("duplicate case name" in issue for issue in result["issues"])


def test_list_does_not_scan_outside_project_sidecar(tmp_path):
    project_path, sidecar = project(tmp_path)
    outside = tmp_path / "outside"
    case = outside / "cases" / "secret"
    case.mkdir(parents=True)
    write_json(case / "case.json", {"name": "secret"})

    result = list_cases(project_path)

    assert result["cases"] == []
    assert "secret" not in json.dumps(result)


def test_list_skips_linked_case_entries_before_reading(tmp_path, monkeypatch):
    project_path, sidecar = project(tmp_path)
    external = tmp_path / "outside"
    external.mkdir()
    write_json(external / "case.json", {"name": "external-only"})
    write_json(external / "dispatch.blob", {"run_manifest_sha256": "b" * 64})
    (external / "note.md").write_text("Research question: external-only", encoding="utf-8")
    local = sidecar / "cases" / "local"
    local.mkdir(parents=True)
    write_json(local / "case.json", {"research_question": "local evidence"})
    write_json(local / "job.json", {"snapshots": {"dispatch": str(external / "dispatch")}})
    (sidecar / "experiments").mkdir()
    (sidecar / "freeze").mkdir()
    try:
        for link in (sidecar / "loose", sidecar / "cases" / "linked",
                     sidecar / "experiments" / "experiment-linked", sidecar / "freeze" / "experiments",
                     local / "notes"):
            link.symlink_to(external, target_is_directory=True)
        (local / "manifest.json").symlink_to(external / "case.json")
        (local / "note.md").symlink_to(external / "note.md")
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are unavailable")

    def guard(operation):
        def local_only(path, *args, **kwargs):
            assert not path.resolve().is_relative_to(external.resolve()), path
            return operation(path, *args, **kwargs)
        return local_only

    monkeypatch.setattr(Path, "open", guard(Path.open))
    monkeypatch.setattr(Path, "iterdir", guard(Path.iterdir))
    case, = list_cases(project_path)["cases"]
    assert case["id"] == "cases/local"
    assert case["context"]["research_question"] == "local evidence"
    assert case["context"]["run_manifest_sha256"] == "unknown"
    assert case["sources"] == ["cases/local/case.json", "cases/local/job.json"]


def test_list_cli_outputs_stable_json(tmp_path, monkeypatch, capsys):
    project_path, sidecar = project(tmp_path)
    case = sidecar / "demo"
    case.mkdir()
    (case / "README.md").write_text("Research question: CLI discovery", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["pscad-light", "list", str(project_path)])

    cli.main()
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result["cases"][0]["context"]["research_question"] == "CLI discovery"


def _file_hashes(root):
    return {p: hashlib.sha256(p.read_bytes()).digest() for p in root.rglob("*") if p.is_file()}


def test_list_capture_run_manifest_sha256(tmp_path):
    project_path, sidecar = project(tmp_path)
    task = Capture.for_project(project_path, "one", "study", "synthetic")
    model = sidecar / "runs" / "model.txt"
    model.write_text("synthetic input")
    key = "run_manifest_sha256"
    sha = hashlib.sha256(b'{"entrypoint":"run.py"}').hexdigest()
    task.prepare({model.name: model}, {"output_filename": "Data.out"}, facts={key: sha})
    task.finish()
    pin = publish(task.root, fields())

    before = _file_hashes(tmp_path)
    job = task.job["job_id"]
    report = Review(task.root, pin).experiment(job)
    experiment, = list_cases(project_path)["cases"]
    assert experiment["context"]["job_id"] == report["record"]["job_id"] == job
    assert experiment["context"][key] == report["stages"]["dispatch"]["facts"][key] == sha
    assert _file_hashes(tmp_path) == before

    # Keep legacy and conflicting inputs separate from the published record.
    cases = sidecar / "cases"
    for name in ("case", "manifest", "run_manifest", "note"):
        (cases / name).mkdir(parents=True)
        write_json(cases / name / f"{name}.json", {key: sha})
    (cases / "text").mkdir()
    (cases / "text" / "README.md").write_text(f"run manifest sha256: {sha}")
    other = "0" * 64
    for name, snapshot in {
        "legacy": {key: sha},
        "same": {key: sha.upper(), "facts": {key: sha}},
        "split": {key: other, "facts": {key: sha}},
        "explicit": {"facts": {key: sha}},
        "missing": {},
        "invalid": {"facts": {key: "bad"}},
    }.items():
        folder = cases / name
        folder.mkdir()
        write_json(folder / "job.json", {"snapshots": {"dispatch": put(folder, encode(snapshot))}})
    write_json(cases / "same" / "case.json", {key: sha})
    write_json(cases / "same" / "manifest.json", {key: sha.upper()})
    write_json(cases / "explicit" / "case.json", {key: other})

    before = _file_hashes(tmp_path)
    rows = {c["name"]: c for c in list_cases(project_path)["cases"]}
    assert _file_hashes(tmp_path) == before
    for name in ("case", "manifest", "run_manifest", "note", "text", "legacy", "same"):
        assert rows[name]["context"][key] == sha
        assert not rows[name]["issues"]
    for name in ("split", "explicit", "missing", "invalid"):
        assert rows[name]["context"][key] == "unknown"
    for name in ("split", "explicit"):
        assert "conflicting run_manifest_sha256" in rows[name]["issues"]
    assert "run_manifest_sha256: invalid digest" in rows["invalid"]["issues"]


def test_list_and_notebook_ignore_sidecar_root_readme(tmp_path):
    project_path, sidecar = project(tmp_path)
    (sidecar / "experiments").mkdir()
    task, _ = sample(sidecar / "experiments")
    topic = sidecar / "cases" / "recovery"
    topic.mkdir(parents=True)
    (topic / "README.md").write_text("Research question: recovery")
    ordinary = sidecar / "demo"
    ordinary.mkdir()
    marker = tmp_path / "executed"
    (ordinary / "run.py").write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()")

    def read():
        before = _file_hashes(tmp_path)
        result = list_cases(project_path), ProjectReview(project_path).notebook()
        assert _file_hashes(tmp_path) == before
        assert not marker.exists()
        return result

    listing, notebook = read()
    sources = {c["id"]: c["sources"] for c in listing["cases"]}
    assert "demo" in sources and "cases/recovery/README.md" in sources["cases/recovery"]
    assert [c["job_id"] for c in notebook["cases"]] == [task.job["job_id"]]
    assert listing["issues"] == notebook["issues"] == []
    (sidecar / "README.md").write_text("Research question: project overview")
    with_home, notes = read()
    assert with_home["issues"] == notes["issues"] == []
    assert (with_home, notes) == (listing, notebook)
    (sidecar / "cases" / "README.md").write_text("unexpected file")
    for result in read():
        assert result["issues"] == ["cases/README.md: case directory required"]
