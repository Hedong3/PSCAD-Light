from pathlib import Path

import pytest

from pscad_light.paths import default_capture_base, default_run_parent, project_file, sidecar_layout
from pscad_light.record import Capture


def test_sidecar_layout_and_synthetic_capture(tmp_path):
    project = tmp_path / "study.pscx"
    project.write_text("original")
    layout = sidecar_layout(project, create=True)
    assert layout["root"] == tmp_path / ".pscad-light"
    assert all((layout[name]).is_dir() for name in ("scripts", "experiments", "runs", "manifests", "reports"))
    assert default_capture_base(project) == layout["experiments"]
    assert default_run_parent(project) == layout["runs"]
    task = Capture.for_project(project, "request-1", "Case", "synthetic")
    assert task.root.parent == layout["experiments"]
    assert project.read_text() == "original"


def test_project_directory_ambiguity_and_original_rejection(tmp_path):
    first = tmp_path / "one.pscx"
    second = tmp_path / "two.pswx"
    first.write_text("one")
    second.write_text("two")
    with pytest.raises(ValueError, match="exactly one"):
        project_file(tmp_path)
    second.unlink()
    task = Capture.for_project(first, "request-2", "Case", "synthetic")
    with pytest.raises(ValueError, match="original PSCAD project"):
        task.snapshot("before", {"project": first}, {})


def test_explicit_archive_remains_usable(tmp_path):
    archive = tmp_path / "archive"
    archive.mkdir()
    task = Capture(archive, "request-3", "Case", "synthetic")
    task.posthoc(archive, {"output_filename": "Case.out"})
    assert task.root.parent == archive
