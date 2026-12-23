import hashlib
import json
from pathlib import Path

import pytest

from pscad_light.discovery import list_cases
from pscad_light import __main__ as cli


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
