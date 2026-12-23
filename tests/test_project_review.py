import shutil

import pytest

from pscad_light.paths import sidecar_layout
from pscad_light.review import ProjectReview
from sample import sample


def test_project_review_lists_and_resolves_multiple_cases(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "Demo.pscx").write_text("synthetic project")
    layout = sidecar_layout(project, create=True)

    (tmp_path / "source-a").mkdir()
    (tmp_path / "source-b").mkdir()
    source_a, _ = sample(tmp_path / "source-a", name="a")
    source_b, _ = sample(tmp_path / "source-b", name="b")
    shutil.copytree(source_a.root, layout["root"] / "experiments" / "experiment-a")
    shutil.copytree(source_b.root, layout["root"] / "experiments" / "experiment-b")

    reader = ProjectReview(project)
    notebook = reader.notebook()
    assert notebook["project"]["name"] == "Demo.pscx"
    assert len(notebook["cases"]) == 2
    jobs = {case["job_id"] for case in notebook["cases"]}
    assert jobs == {source_a.job["job_id"], source_b.job["job_id"]}
    for job_id in jobs:
        assert reader.experiment(job_id)["record"]["job_id"] == job_id
    with pytest.raises(ValueError, match="outside this project"):
        reader.experiment("missing-job")


def test_project_review_does_not_cross_project(tmp_path):
    project_a = tmp_path / "a"
    project_b = tmp_path / "b"
    project_a.mkdir()
    project_b.mkdir()
    (project_a / "A.pscx").write_text("a")
    (project_b / "B.pscx").write_text("b")
    layout = sidecar_layout(project_a, create=True)
    (tmp_path / "source").mkdir()
    source, _ = sample(tmp_path / "source", name="a")
    shutil.copytree(source.root, layout["root"] / "experiments" / "experiment-a")

    assert ProjectReview(project_b).notebook()["cases"] == []
    assert ProjectReview(project_a).notebook()["cases"]
