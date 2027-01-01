import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import shutil
import subprocess
import sys

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
import pytest

from pscad_light.paths import sidecar_layout
from pscad_light.store import publish, put
from sample import fields, sample


TOOLS = ("notebook", "experiment", "evidence", "waveform")
COMMAND = [sys.executable, "-B", "-m", "pscad_light"]
SOURCE_ENV = {"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}


def project_at(directory, name):
    directory.mkdir(exist_ok=True)
    project = directory / name
    project.write_text("synthetic project", encoding="utf-8")
    return project


@asynccontextmanager
async def review_session(cwd, *args):
    params = StdioServerParameters(command=COMMAND[0], args=[*COMMAND[1:], *args], cwd=cwd, env=SOURCE_ENV)
    async with asyncio.timeout(20), stdio_client(params) as (receive, send):
        async with ClientSession(receive, send) as session:
            await session.initialize()
            yield session


async def result(session, tool, **args):
    response = await session.call_tool(tool, args)
    assert not response.is_error, response.content
    return response.structured_content


def test_projects_stdio_isolates_and_refreshes_records(tmp_path):
    a = project_at(tmp_path / "A", "Alpha.pscx")
    b = project_at(tmp_path / "B", "Beta.pswx")
    c = project_at(tmp_path / "C", "Gamma.pslx")
    first, pin = sample(sidecar_layout(a, create=True)["experiments"], condition="alpha")
    experiments_b = sidecar_layout(b, create=True)["experiments"]
    second, _ = sample(experiments_b, condition="beta", auto_write=True)
    only_b, _ = sample(experiments_b, name="only-b")

    job_id = first.job["job_id"]
    # Finalize a distinct synthetic record with the same job ID and a different native signal.
    second.job["job_id"] = job_id
    second.job["outputs"]["Demo.if12/Data_02.out"] = put(second.root, b"0 41\n0.00025 42\n")
    second.flush()
    (second.root / "note.json").unlink()
    publish(second.root, {**fields(), "question": "beta"})

    args_by_tool = {
        "notebook": {}, "experiment": {"job_id": job_id},
        "evidence": {"job_id": job_id, "section": "compiled", "name": "Demo.if12/main.f"},
        "waveform": {"job_id": job_id, "pgb": [11]},
    }

    async def verify():
        async with review_session(a.parent, "serve-project") as single:
            original = {tool.name: tool for tool in (await single.list_tools()).tools}
            assert tuple(original) == TOOLS
            assert (await result(single, "notebook"))["cases"][0]["revision"] == pin

        async with review_session(tmp_path, "serve-projects", "--project", "01", "A/Alpha.pscx",
                                  "--project", "02", str(b), "--project", "05B", str(c)) as session:
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert tuple(tools) == TOOLS
            for name, tool in tools.items():
                assert tool.description == original[name].description
                assert tool.output_schema == original[name].output_schema
                assert tool.annotations == original[name].annotations
                assert tool.annotations.read_only_hint and not tool.annotations.open_world_hint
                schema = tool.input_schema
                properties = dict(schema["properties"])
                selector = properties.pop("project")
                assert selector["enum"] == ["01", "02", "05B"] and selector["type"] == "string"
                assert properties == original[name].input_schema["properties"]
                assert schema["required"] == ["project", *original[name].input_schema.get("required", [])]
                for invalid in ({}, {"project": "unknown"}, {"project": str(a)}, {"project": 1}, {"project": None}):
                    response = await session.call_tool(name, {**args_by_tool[name], **invalid})
                    assert response.is_error and response.structured_content is None
                if name != "notebook":
                    response = await session.call_tool(name, {
                        **args_by_tool[name], "job_id": only_b.job["job_id"], "project": "01",
                    })
                    assert response.is_error and "outside this project" in response.content[0].text

            async def check_project(code, project, condition, expected_lines, expected_signal):
                notebook, experiment, evidence, waveform = await asyncio.gather(*(
                    result(session, name, project=code, **args) for name, args in args_by_tool.items()
                ))
                assert notebook["project"]["path"] == str(project)
                assert {case["job_id"] for case in notebook["cases"]} == (
                    {job_id} if code == "01" else {job_id, only_b.job["job_id"]}
                )
                assert experiment["record"]["job_id"] == waveform["waveform_job"] == job_id
                assert experiment["record"]["input"]["settings"]["condition"] == condition
                assert evidence["lines"] == [expected_lines]
                assert waveform["rows"][0] == ["0", expected_signal]

            await asyncio.gather(
                check_project("02", b, "beta", "G = 1.5", "41"),
                check_project("01", a, "alpha", "G = 0.5", "21"),
                check_project("02", b, "beta", "G = 1.5", "41"),
            )
            assert (await result(session, "notebook", project="05B"))["cases"] == []
            assert not sidecar_layout(c)["root"].exists()
            new, new_pin = sample(sidecar_layout(c, create=True)["experiments"], name="new")
            updated_pin = publish(first.root, {**fields(), "question": "revised"}, previous=pin)
            case, = (await result(session, "notebook", project="05B"))["cases"]
            assert (case["job_id"], case["revision"]) == (new.job["job_id"], new_pin)
            assert (await result(session, "experiment", project="05B", job_id=case["job_id"]))["waveform_job"] == case["job_id"]
            case, = (await result(session, "notebook", project="01"))["cases"]
            assert (case["revision"], case["fields"]["question"]) == (updated_pin, "revised")
            c.rename(c.with_suffix(".moved"))
            project_at(c, "Replacement.pscx")
            response = await session.call_tool("notebook", {"project": "05B"})
            assert response.is_error and "mapped project file" in response.content[0].text

        async with review_session(tmp_path, "serve", str(first.root), updated_pin) as pinned:
            notebook = (await pinned.list_tools()).tools[0]
            assert notebook.name == "notebook" and not notebook.input_schema["properties"]
            assert (await result(pinned, "notebook"))["revision"] == updated_pin

    asyncio.run(verify())


def test_projects_stdio_accepts_one_custom_code(tmp_path):
    project = project_at(tmp_path, "Demo.pscx")

    async def verify():
        async with review_session(tmp_path, "serve-projects", "--project", "true", str(project)) as session:
            notebook = (await session.list_tools()).tools[0]
            assert notebook.input_schema["properties"]["project"]["enum"] == ["true"]
            assert (await result(session, "notebook", project="true"))["project"]["name"] == project.name
            assert (await session.call_tool("notebook", {"project": True})).is_error

    asyncio.run(verify())


def test_projects_stdio_skips_archive_links_added_after_startup(tmp_path):
    a = project_at(tmp_path / "A", "Alpha.pscx")
    b = project_at(tmp_path / "B", "Beta.pscx")
    experiments_a = sidecar_layout(a, create=True)["experiments"]
    local, _ = sample(experiments_a)
    external, _ = sample(sidecar_layout(b, create=True)["experiments"])
    local_job = local.job["job_id"]
    foreign_job = external.job["job_id"]
    compiled = "Demo.if12/main.f"
    native = "Demo.if12/Data_02.out"

    async def verify():
        async with review_session(tmp_path, "serve-projects", "--project", "A", str(a),
                                  "--project", "B", str(b)) as session:
            assert (await result(session, "notebook", project="A"))["cases"][0]["job_id"] == local_job
            linked_note = experiments_a / "experiment-linked-note"
            linked_note.mkdir()
            for blob in external.root.glob("*.blob"):
                shutil.copyfile(blob, linked_note / blob.name)
            try:
                (experiments_a / "experiment-linked-dir").symlink_to(external.root, target_is_directory=True)
                (linked_note / "note.json").symlink_to(external.root / "note.json")
            except (OSError, NotImplementedError):
                pytest.skip("symbolic links are unavailable")
            for role, path in (("compiled", compiled), ("outputs", native)):
                name = local.job[role][path] + ".blob"
                assert name == external.job[role][path] + ".blob"
                (local.root / name).unlink()
                (local.root / name).symlink_to(external.root / name)

            assert [case["job_id"] for case in (await result(session, "notebook", project="A"))["cases"]] == [local_job]
            for tool, args in (("experiment", {}), ("evidence", {"section": "compiled", "name": compiled}),
                               ("waveform", {"pgb": [11]})):
                response = await session.call_tool(tool, {"project": "A", "job_id": foreign_job, **args})
                assert response.is_error and "outside this project" in response.content[0].text
            evidence = await session.call_tool("evidence", {
                "project": "A", "job_id": local_job, "section": "compiled", "name": compiled,
            })
            assert evidence.is_error and "unauthorized evidence" in evidence.content[0].text
            waveform = await session.call_tool("waveform", {"project": "A", "job_id": local_job, "pgb": [11]})
            assert waveform.is_error and "unavailable or changed column" in waveform.content[0].text
            assert (await result(session, "waveform", project="A", job_id=local_job, pgb=[1]))["rows"]
            assert (await result(session, "waveform", project="B", job_id=foreign_job, pgb=[11]))["waveform_job"] == foreign_job

    asyncio.run(verify())


def test_invalid_project_mappings_fail_before_stdio(tmp_path):
    a = project_at(tmp_path / "A", "Alpha.pscx")
    b = project_at(tmp_path / "B", "Beta.pscx")
    sibling = project_at(a.parent, "Sibling.pscx")
    invalid = project_at(b.parent, "invalid.txt")
    (a.parent / "nested").mkdir()
    mappings = [
        ([], "required"),
        (["--project", "code"], "expected 2 arguments"),
        (["--project", "code", str(tmp_path / "missing.pscx")], "project path is missing"),
        (["--project", "code", str(invalid)], "project path"),
        (["--project", " ", str(a)], "nonempty project code"),
        (["--project", "../A", str(a)], "without a path"),
        (["--project", "01", str(a), "--project", "01", str(b)], "duplicate project code"),
        (["--project", "01", str(a), "--project", "02", str(sibling)], "shares an archive root"),
        (["--project", "01", str(a), "--project", "02", "A/nested/../Alpha.pscx"], "shares an archive root"),
    ]
    for args, hint in mappings:
        rejected_mapping(tmp_path, args, hint)
    assert not sidecar_layout(a)["root"].exists()
    assert not sidecar_layout(b)["root"].exists()


def rejected_mapping(cwd, args, hint):
    process = subprocess.run([*COMMAND, "serve-projects", *args], cwd=cwd, capture_output=True,
                             env={**os.environ, **SOURCE_ENV}, timeout=10)
    assert process.returncode == 2 and not process.stdout
    assert hint.encode() in process.stderr and b"Traceback" not in process.stderr


def test_indirect_project_archive_is_rejected(tmp_path):
    a = project_at(tmp_path / "A", "Alpha.pscx")
    b = project_at(tmp_path / "B", "Beta.pscx")
    root = sidecar_layout(a, create=True)["root"]
    try:
        (b.parent / root.name).symlink_to(root, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable")
    rejected_mapping(tmp_path, ["--project", "a", str(a), "--project", "b", str(b)], "indirect project path")
