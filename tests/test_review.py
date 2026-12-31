import json
import os
from xml.etree import ElementTree

import pytest

from pscad_light.record import BuildLog, Capture, lookup, terminal
from pscad_light.paths import sidecar_layout
from pscad_light.review import ProjectReview, Review
from pscad_light.store import digest, encode, publish, put
from sample import fields, sample


def test_claim_is_not_evidence(tmp_path):
    task, pin = sample(tmp_path)
    reader = Review(task.root, pin)
    note = reader.notebook()
    assert "5.5" in note["fields"]["change"]
    job = note["ref"]["job_id"]
    data = reader.experiment(job)
    assert data["record"]["solver"] == "succeeded"
    assert data["stages"]["reopened"]["facts"]["Main/1"]["G"] == "0.5"
    assert reader.evidence(job, "compiled", "Demo.if12/main.f")["lines"] == ["G = 0.5"]
    assert data["input_status"] == "stable_disk"
    assert len({ch["name"] for ch in data["native"]["channels"]}) == 1
    result = reader.waveform(job, [11, 1, 10])
    assert result["rows"] == [["0", "21", "1", "10"], ["0.00025", "22", "2", "11"]]
    assert result["waveform_job"] == job
    for selection in ([11, 11], [0], [True], [], [12]):
        with pytest.raises(ValueError):
            reader.waveform(job, selection)


def test_compare_failures_and_missing(tmp_path):
    t, pin = sample(tmp_path, lost_label=True, partial=True)
    r = Review(t.root, pin)
    job = t.job["job_id"]
    diff = r.evidence(job, "model", "case.txt", "before", "reopened")
    assert "-label #4" in diff["lines"]
    stages = r.experiment(job)["stages"]
    assert stages["reopened"]["facts"]["Main/1"] == {"G": "0.5", "T": "0.2"}
    (t.root / (t.job["snapshots"]["reopened"] + ".blob")).unlink()
    result = r.experiment(job)
    assert "reopened" in result["missing_or_changed"]
    assert result["input_status"] == "unverified"
    assert "reopened" not in result["stages"]


def test_project_review_rejects_a_hardlinked_blob(tmp_path):
    project = tmp_path / "Demo.pscx"
    project.write_text("synthetic project", encoding="utf-8")
    task, pin = sample(sidecar_layout(project, create=True)["experiments"])
    reader = ProjectReview(project)
    compiled = "Demo.if12/main.f"
    path = task.root / (task.job["compiled"][compiled] + ".blob")
    try:
        (tmp_path / "linked-compiled").hardlink_to(path)
    except (OSError, NotImplementedError):
        pytest.skip("hard links are unavailable")

    with pytest.raises(ValueError, match="unauthorized evidence"):
        reader.evidence(task.job["job_id"], "compiled", compiled)
    assert reader.evidence(task.job["job_id"], "logs")["lines"] == ["synthetic"]
    assert Review(task.root, pin).evidence(task.job["job_id"], "compiled", compiled)["lines"] == ["G = 0.5"]


@pytest.mark.parametrize("opts", [{"failed": True}, {"error": "disconnected"}])
def test_old_files_do_not_prove_success(tmp_path, opts):
    t, pin = sample(tmp_path, **opts)
    r = Review(t.root, pin)
    assert t.job["solver"] == ("failed" if "failed" in opts else "unknown")
    page = r.waveform(t.job["job_id"], [11])
    assert page["rows"] and not page["waveform_job"]


@pytest.mark.parametrize("remove", [True, False])
def test_missing_or_swapped_shard(tmp_path, remove):
    t, pin = sample(tmp_path)
    r = Review(t.root, pin)
    job = t.job["job_id"]
    assert r.waveform(job, [11])["waveform_job"]
    path = t.root / (t.job["outputs"]["Demo.if12/Data_02.out"] + ".blob")
    if remove:
        path.unlink()
    else:
        path.write_bytes(b"0 99\n0.00025 98\n")
        os.utime(path)
    data = r.experiment(job)
    assert not data["native"]["complete"] and "Data_02" in str(data["native"]["issues"])
    assert data["native"]["shards"][1]["pgb"] == [11]
    with pytest.raises(ValueError):
        r.waveform(job, [11])
    assert r.waveform(job, [1])["rows"] and not data["waveform_job"]


REPORT = b" " + b"=" * 53 + b"\r\n  PSCAD LINE CONSTANTS PROGRAM OUTPUT FILE (*.out)\r\n\r\n"


def namespace_case(base, *, filename="$(Namespace).out", stem="Demo", failed=False):
    task = Capture(base, "default", "Demo", "synthetic")
    model = task.root / "model"
    model.mkdir()
    case = model / "case.txt"
    case.write_text("before")
    inputs = {"case": case}
    for stage in ("before", "saved", "reopened"):
        task.snapshot(stage, inputs, {})
    settings = dict(sample_step="250", time_duration="0.00025", output_filename=filename)
    task.prepare(inputs, settings, {}, model, {})
    out = model / "Demo.if12"
    out.mkdir()
    task.event("Workspace", "BEGIN", None, "true")
    case.write_text("changed")
    (out / "main.f").write_text("synthetic")
    task.event("EMTDC RUN", "BEGIN", "Demo", "true")
    (out / f"{stem}.inf").write_text('PGB(1) Output Desc="x"\n')
    (out / f"{stem}_01.out").write_text("0 1.00\n0.00025 2.00\n")
    (out / "extra.out").write_bytes(REPORT)
    task.event("EMTDC RUN", "END", "Demo", "false" if failed else "true")
    task.event("Workspace", "END", None, "true")
    task.finish()
    return Review(task.root, publish(task.root, fields()))


def test_namespace_preserves_input_and_native_text(tmp_path):
    r = namespace_case(tmp_path, stem="DEMO")
    job = r.job["job_id"]
    result = r.experiment(job)
    page = r.waveform(job, [1])
    assert result["waveform_job"] == page["waveform_job"] == job
    assert result["input_status"] == page["input_status"] == "changed_disk_review_diff"
    assert result["native"]["index"] == "Demo.if12/DEMO.inf"
    assert page["rows"] == [["0", "1.00"], ["0.00025", "2.00"]]
    assert r.job["input"]["settings"]["output_filename"] == "$(Namespace).out"
    assert digest(encode(r.job["input"])) == r.note["ref"]["input_id"]
    with pytest.raises(ValueError, match="outside this note"):
        r.waveform(r.job["run_id"], [1])


@pytest.mark.parametrize("filename,stem", [
    ("$(Namespace).out", "Other"), ("$(Namespace).out", "$(Namespace)"),
    ("Other.out", "Demo"), ("$(Namespace)_A.out", "Demo_A"),
    ("$(Other).out", "$(Other)"), ("dir/$(Namespace).out", "Demo"),
])
def test_no_index_or_directory_guess(tmp_path, filename, stem):
    r = namespace_case(tmp_path, filename=filename, stem=stem)
    result = r.experiment(r.job["job_id"])
    assert result["waveform_job"] is None and not result["native"]["complete"]


@pytest.mark.parametrize("problem", ["ambiguous", "missing", "number", "scope", "failed"])
def test_namespace_requires_complete_job(tmp_path, problem):
    r = namespace_case(tmp_path, failed=problem == "failed")
    outputs = r.job["outputs"]
    if problem == "ambiguous":
        outputs["Demo.if12/other.inf"] = outputs["Demo.if12/Demo.inf"]
    elif problem == "missing":
        del outputs["Demo.if12/Demo_01.out"]
    elif problem == "number":
        outputs["Demo.if12/Demo_02.out"] = outputs.pop("Demo.if12/Demo_01.out")
    elif problem == "scope":
        r.job["events"][1]["project"] = "Other"
    job = r.job["job_id"]
    result = r.experiment(job)
    assert result["waveform_job"] is None
    assert result["native"]["complete"] == (problem in {"scope", "failed"})
    if result["native"]["complete"]:
        assert r.waveform(job, [1])["waveform_job"] is None


@pytest.mark.parametrize("failed", [False, True])
def test_extra_line_reports(tmp_path, failed):
    t, pin = sample(tmp_path, auto_write=True, failed=failed)
    reader = Review(t.root, pin)
    job = t.job["job_id"]
    before = reader.waveform(job, [11, 1])
    key = put(t.root, REPORT)
    reports = {"Demo.if12/TL_1.out": key, "Demo.if12/other.OUT": key}
    reader.job["outputs"].update(reports)
    result = reader.experiment(job)
    assert result["native"]["complete"], result["native"]["issues"]
    assert reports.items() <= result["record"]["outputs"].items()
    assert result["waveform_job"] == (None if failed else job)
    assert result["input_status"] == "changed_disk_review_diff"
    assert reader.waveform(job, [11, 1]) == before


@pytest.mark.parametrize("name,content", [
    ("TL_2.out", b"0 1\n0.00025 2\n"),
    ("unknown.OUT", b"unrecognized"),
    ("short.out", REPORT.replace(b" (*.out)", b"")),
    ("similar.out", REPORT.replace(b"(*.out)", b"(*.out) extra")),
    ("separator.out", REPORT.replace(b"==", b"=", 1)),
    ("Data_02.out", REPORT),
    ("Data_02.out", b"0 21\n0.0002 22\n"),
    ("Data_02.out", None),
])
def test_report_does_not_mask_other_output_errors(tmp_path, name, content):
    t, pin = sample(tmp_path)
    reader = Review(t.root, pin)
    outputs = reader.job["outputs"]
    outputs["Demo.if12/TL_1.out"] = put(t.root, REPORT)
    if content is None:
        del outputs["Demo.if12/" + name]
    else:
        outputs["Demo.if12/" + name] = put(t.root, content)
    page = reader.waveform(t.job["job_id"], [1])
    assert page["rows"] and page["issues"] and page["waveform_job"] is None


@pytest.mark.parametrize("missing", [True, False])
def test_missing_or_changed_report(tmp_path, missing):
    t, pin = sample(tmp_path)
    reader = Review(t.root, pin)
    key = put(t.root, REPORT)
    reader.job["outputs"]["Demo.if12/TL_1.out"] = key
    path = t.root / (key + ".blob")
    if missing:
        path.unlink()
    else:
        path.write_bytes(REPORT + b"changed")
    result = reader.experiment(t.job["job_id"])
    assert "output set mismatch" in result["native"]["issues"]
    assert not result["native"]["complete"] and result["waveform_job"] is None


def test_new_job_same_pid_changed_inputs(tmp_path):
    cases = [sample(tmp_path, str(i), **kw)[0] for i, kw in enumerate(
        ({}, {"lib": "other"}, {"condition": "other"}, {"failed": True}))]
    assert len({t.job["pid"] for t in cases}) == 1
    assert len({t.job["input"]["files"]["case.txt"] for t in cases}) == 1
    assert len({t.job["input_id"] for t in cases}) == 3
    for key in ("job_id", "run_id", "snapshot_id"):
        assert len({t.job[key] for t in cases}) == 4
    assert [t.job["solver"] for t in cases] == ["succeeded"] * 3 + ["failed"]


def test_auto_write(tmp_path):
    t, pin = sample(tmp_path, auto_write=True)
    r = Review(t.root, pin)
    assert r.experiment(t.job["job_id"])["input_status"] == "changed_disk_review_diff"
    assert t.job["disk_changes"] == ["case.txt"]


def test_disconnect_never_redelivers(tmp_path):
    with pytest.raises(ConnectionError):
        sample(tmp_path, interrupt=True)
    first = lookup(tmp_path, "test")
    assert first["status"] == "dispatched" and first["solver"] == "unknown"
    with pytest.raises(FileExistsError):
        sample(tmp_path)
    assert lookup(tmp_path, "test") == first
    with pytest.raises(ValueError):
        publish(tmp_path / "experiment-test", fields())


def test_dirty_rejected_and_events(tmp_path):
    dirty = tmp_path / "dir"
    dirty.mkdir()
    (dirty / "old.out").write_bytes(b"0 1")
    t = Capture(tmp_path, "refuse", "Demo", "synthetic")
    with pytest.raises(ValueError):
        t.prepare({}, {}, {}, dirty, {})
    assert lookup(tmp_path, "refuse")["status"] == "rejected"
    assert not t.job["events"]
    events = sample(tmp_path)[0].job["events"]
    assert terminal(events[:-1], "Demo") == terminal(events, "Other") == "unknown"


def test_pin_conflict_and_scope(tmp_path):
    t, pin = sample(tmp_path)
    r = Review(t.root, pin)
    with pytest.raises(ValueError):
        r.experiment("wrong")
    for name in ("../job.json", "C:/Windows/win.ini", "note.json", "case.txt:stream"):
        with pytest.raises(ValueError):
            r.evidence(t.job["job_id"], "model", name, "before")
    newer = publish(t.root, {**fields(), "question": "revision"}, pin)
    with pytest.raises(ValueError):
        publish(t.root, fields(), pin)
    with pytest.raises(ValueError):
        Review(t.root, pin)
    assert Review(t.root, newer).notebook()["previous"] == pin
    forged = {**r.note, "ref": {**r.note["ref"], "input_id": "other"}}
    (t.root / "note.json").write_bytes(encode(forged))
    with pytest.raises(ValueError, match="version"):
        Review(t.root, digest(encode(forged)))


def test_hardlink_is_read_as_a_file(tmp_path):
    t, pin = sample(tmp_path)
    other = tmp_path / "other"
    other.hardlink_to(t.root / "note.json")
    assert other.read_bytes() == (t.root / "note.json").read_bytes()
    assert Review(t.root, pin).notebook()["ref"]["job_id"] == t.job["job_id"]


def test_files_alone_and_broken_time_axis(tmp_path):
    original, _ = sample(tmp_path)
    model = original.root / "model"
    shard = model / "Demo.if12/Data_02.out"
    shard.write_text("0 21\n0.0002 22\n")
    task = Capture(tmp_path, "files", "Demo", "recovered")
    task.posthoc(model, original.job["input"]["settings"])
    pin = publish(task.root, fields())
    reader = Review(task.root, pin)
    job = task.job["job_id"]
    result = reader.waveform(job, [1])
    assert result["rows"] and not result["waveform_job"]
    assert result["input_status"] == "unverified" and task.job["solver"] == "unknown"
    assert "time coverage" in str(result["issues"])
    with pytest.raises(ValueError, match="axes"):
        reader.waveform(job, [11, 1])


def test_wire_scope_and_failed_directory_with_copied_output(tmp_path):
    import shutil
    old, _ = sample(tmp_path)
    wire = BuildLog()
    task = Capture(tmp_path, "second", "Demo", "controlled")
    model = task.root / "work"
    model.mkdir()
    case = model / "case.txt"
    case.write_text("G=99")
    task.prepare({"case": case}, old.job["input"]["settings"], {}, model, {})

    def packet(phase, state, num, success="true"):
        wire.rx_log(ElementTree.fromstring(
            f'<msg success="{success}"><event type="BuildEvent"><type name="{phase}" '
            f'status="{state}" Task="{num}"/><project name="Demo"/></event></msg>'))

    packet("Workspace", "END", 99)
    assert not task.job["events"]
    wire.task = task
    packet("Workspace", "BEGIN", 1)
    packet("EMTDC RUN", "BEGIN", 2)
    packet("EMTDC RUN", "END", 3)
    packet("Workspace", "END", 1)
    assert terminal(task.job["events"], "Demo") == "unknown"
    packet("Project Builder", "END", 4, "false")
    wire.task = None
    shutil.copytree(old.root / "model/Demo.if12", model / "Demo.if12")
    task.finish()
    assert task.job["solver"] == "failed" and task.job["outputs"] == old.job["outputs"]
    reader = Review(task.root, publish(task.root, fields()))
    assert reader.waveform(task.job["job_id"], [11])["waveform_job"] is None


def test_reject_changed_record_and_index(tmp_path):
    task, pin = sample(tmp_path)
    r = Review(task.root, pin)
    (task.root / (task.job["outputs"]["Demo.if12/Data.inf"] + ".blob")).write_bytes(b"x")
    assert not r.experiment(task.job["job_id"])["native"]["complete"]
    (task.root / "job.json").write_bytes(encode({**task.job, "job_id": "other"}))
    with pytest.raises(ValueError, match="job changed"):
        publish(task.root, fields(), pin)


def test_recovered_receipt_and_model_tamper(tmp_path):
    t, pin = sample(tmp_path)
    assert lookup(tmp_path, "test")["job_id"] == t.job["job_id"]
    with pytest.raises(FileExistsError):
        sample(tmp_path)
    r = Review(t.root, pin)
    job = r.notebook()["ref"]["job_id"]
    key = t.job["input"]["files"]["case.txt"]
    (t.root / (key + ".blob")).write_bytes(b"other version")
    result = r.experiment(job)
    assert result["input_status"] == "unverified"
    assert "dispatch/case.txt" in result["missing_or_changed"]
    with pytest.raises(ValueError):
        r.evidence(job, "model", "case.txt", "dispatch")


def test_waveform_summary_returns_channel_stats_without_breaking_default(tmp_path):
    t, pin = sample(tmp_path)
    r = Review(t.root, pin)
    job = t.job["job_id"]
    default = r.waveform(job, [11, 1])
    assert set(default) == {"total", "offset", "pgb", "rows", "issues", "waveform_job", "input_status"}
    assert "stats" not in default
    with_stats = r.waveform(job, [11, 1], summary=True)
    assert {k: v for k, v in with_stats.items() if k != "stats"} == default
    stats = with_stats["stats"]
    assert stats["t_start"] == 0.0 and stats["t_end"] == 0.00025
    assert stats["channels"]["11"] == {"count": 2, "min": 21.0, "max": 22.0, "mean": 21.5, "first": 21.0, "last": 22.0}
    assert stats["channels"]["1"] == {"count": 2, "min": 1.0, "max": 2.0, "mean": 1.5, "first": 1.0, "last": 2.0}
    for bad in ({"summary": 1}, {"step": 0}, {"step": True}, {"step": 1.5}):
        with pytest.raises(ValueError):
            r.waveform(job, [1], **bad)
    from pscad_light import native
    assert native.channel_stats({1: ([], [], 1)}, [1]) == {
        "t_start": None, "t_end": None,
        "channels": {"1": {"count": 0, "min": None, "max": None, "mean": None, "first": None, "last": None}},
    }
    with pytest.raises(ValueError, match="non-finite"):
        native.channel_stats({1: ([0.0], [["0.0", "nan"]], 1)}, [1])


def test_waveform_step_decimation_respects_offset_and_limit(tmp_path):
    t, pin = sample(tmp_path)
    t.job["input"]["settings"].update(sample_step="100", time_duration="0.0005")
    t.job["outputs"]["Demo.if12/Data_01.out"] = put(
        t.root, "".join(f"{i * 0.0001:.4f} " + " ".join(str(i * 10 + c) for c in range(1, 11)) + "\n" for i in range(6)).encode()
    )
    r = Review(t.root, pin)
    r.job = t.job
    res = r.waveform(t.job["job_id"], [1], offset=1, limit=2, step=2, summary=True)
    assert res["total"] == 6 and res["rows"] == [["0.0001", "11"], ["0.0003", "31"]]
    assert res["stats"]["channels"]["1"] == {"count": 6, "min": 1.0, "max": 51.0, "mean": 26.0, "first": 1.0, "last": 51.0}
    past = r.waveform(t.job["job_id"], [1], offset=6, limit=2, step=2, summary=True)
    assert past["rows"] == [] and past["stats"] == res["stats"]


def test_mcp_waveform_tool_exposes_summary_and_step(tmp_path, monkeypatch):
    from inspect import signature
    from pscad_light import __main__ as cli
    from pscad_light.review import ProjectReview

    for cls in (Review, ProjectReview):
        params = signature(cls.waveform).parameters
        assert params["summary"].default is False and params["summary"].annotation is bool
        assert params["step"].default == 1 and params["step"].annotation is int

    t, pin = sample(tmp_path)
    r = Review(t.root, pin)
    registered = {}

    class FakeServer:
        def __init__(self, name): pass
        def tool(self, **kw):
            def deco(fn): registered[fn.__name__] = fn; return fn
            return deco
        def run(self, **kw): pass

    import mcp.server
    monkeypatch.setattr(mcp.server, "MCPServer", FakeServer)
    cli.serve(r)
    params = signature(registered["waveform"]).parameters
    assert "summary" in params and "step" in params
    out = registered["waveform"](job_id=t.job["job_id"], pgb=[1], summary=True, step=1)
    assert out["stats"]["channels"]["1"]["mean"] == 1.5


def test_evidence_and_inf_fallback_to_gb18030_and_report_decode_error_distinctly(tmp_path):
    from pscad_light import native
    t, pin = sample(tmp_path)
    r = Review(t.root, pin)
    job = t.job["job_id"]
    gb_text = "电压信号 = 220V\n"
    r.job["compiled"]["Demo.if12/main.f"] = put(t.root, gb_text.encode("gb18030"))
    assert r.evidence(job, "compiled", "Demo.if12/main.f")["lines"] == ["电压信号 = 220V"]
    gb_inf = 'PGB(1) Output Desc="电压"\n'.encode("gb18030")
    assert native.index(gb_inf)[0]["name"] == "电压"
    bad = b"\x80\xff\xfe"
    r.job["compiled"]["Demo.if12/main.f"] = put(t.root, bad)
    with pytest.raises(ValueError, match="unsupported text encoding"):
        r.evidence(job, "compiled", "Demo.if12/main.f")
    with pytest.raises(ValueError, match="unsupported text encoding"):
        native.index(bad)
    r.job["outputs"]["Demo.if12/Data.inf"] = put(t.root, bad)
    with pytest.raises(ValueError, match="unsupported text encoding"):
        r.experiment(job)
