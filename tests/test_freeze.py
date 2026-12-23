import hashlib
import json
import os
from pathlib import Path

import pytest

from pscad_light.discovery import list_cases
from pscad_light.freeze import freeze, verify


def setup_project(tmp_path):
    project = tmp_path / "study.pscx"
    project.write_text("original", encoding="utf-8")
    work = tmp_path / "private-work"
    work.mkdir()
    (work / "run.py").write_text("SENTINEL = 'do not run'\n", encoding="utf-8")
    (work / "helper.py").write_text("VALUE = 1\n", encoding="utf-8")
    (work / "settings.json").write_text('{"gain": 2}\n', encoding="utf-8")
    return project, work


def test_freeze_and_verify_simulation_is_private_and_associated(tmp_path):
    project, work = setup_project(tmp_path)
    before = (work / "run.py").read_bytes()
    result = freeze(
        project,
        work,
        "run.py",
        modules=["helper.py"],
        configs=["settings.json"],
        freeze_id="job-one",
        job_id="job-1",
        request_id="request-1",
        source_revision="revision-a",
        input_summary={"model": "study.pscx"},
        parameters={"gain": 2},
        purpose="fault comparison",
    )

    root = Path(result["freeze_dir"])
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 1
    assert manifest["entrypoint"] == "run.py"
    assert set(manifest["files"]) == {"run.py", "helper.py", "settings.json"}
    assert (work / "run.py").read_bytes() == before
    assert not list(root.rglob("*.blob"))

    checked = verify(
        root,
        facts={
            "job_id": "job-1",
            "request_id": "request-1",
            "source_revision": "revision-a",
            "input_digest": manifest["input_digest"],
            "run_manifest_sha256": result["manifest_sha256"],
        },
    )
    assert checked["ok"] and checked["matched"]
    assert checked["execution"] == {
        "executed": False,
        "sdk_imported": False,
        "pscad_started": False,
    }


def test_analysis_freeze_has_stable_file_hashes_and_detects_work_and_copy_edits(tmp_path):
    project, work = setup_project(tmp_path)
    marker = tmp_path / "executed-marker"
    (work / "run.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n",
        encoding="utf-8",
    )
    result = freeze(project, work, "run.py", modules=["helper.py"], source_revision="source-1")
    root = Path(result["freeze_dir"])
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    expected = hashlib.sha256((work / "helper.py").read_bytes()).hexdigest()
    assert manifest["files"]["helper.py"]["sha256"] == expected
    assert verify(root)["ok"]
    assert not marker.exists()

    # A changed work version is not silently recopied into the frozen version.
    (work / "run.py").write_text("SENTINEL = 'changed work version'\n", encoding="utf-8")
    assert verify(root)["ok"]
    (root / "files" / "helper.py").chmod(0o644)
    (root / "files" / "helper.py").write_text("VALUE = 2\n", encoding="utf-8")
    failed = verify(root)
    assert not failed["ok"]
    assert "helper.py" in failed["files"]["changed"]
    assert "SENTINEL" not in json.dumps(failed)


def test_verify_reports_wrong_association_missing_file_and_digest(tmp_path):
    project, work = setup_project(tmp_path)
    result = freeze(project, work, "run.py", modules=["helper.py"], job_id="job-1", source_revision="source-1")
    root = Path(result["freeze_dir"])
    os.chmod(root / "files" / "helper.py", 0o644)
    (root / "files" / "helper.py").unlink(missing_ok=True)
    failed = verify(
        root,
        facts={"job_id": "wrong", "source_revision": "source-2"},
        manifest_sha256="0" * 64,
    )
    assert not failed["matched"]
    assert "helper.py" in failed["files"]["missing"]
    assert "manifest digest mismatch" in failed["issues"]
    assert "job_id mismatch" in failed["issues"]
    assert "source_revision mismatch" in failed["issues"]


def test_freeze_keeps_metadata_and_rejects_outside_source(tmp_path):
    project, work = setup_project(tmp_path)
    result = freeze(project, work, "run.py", source_revision="r", metadata={"api_token": "x"})
    assert json.loads((Path(result["freeze_dir"]) / "manifest.json").read_text())["metadata"] == {"api_token": "x"}
    outside = tmp_path / "outside.py"
    outside.write_text("outside", encoding="utf-8")
    with pytest.raises(ValueError, match="outside work directory"):
        freeze(project, work, outside, source_revision="r")


def test_list_exposes_only_freeze_context(tmp_path):
    project, work = setup_project(tmp_path)
    result = freeze(project, work, "run.py", modules=["helper.py"], source_revision="r")
    found = list_cases(project)["cases"]
    assert len(found) == 1
    case = found[0]
    assert case["freeze"]["entrypoint"] == "run.py"
    assert case["freeze"]["file_count"] == 2
    assert "SENTINEL" not in json.dumps(case)
    assert result["manifest_sha256"] == case["freeze"]["manifest_sha256"]
