import json
import sys

import pytest

from pscad_light import __main__ as cli
from sample import sample


def test_read_cli(tmp_path, monkeypatch, capsys):
    task, pin = sample(tmp_path)
    job = task.job["job_id"]

    def invoke(query, *args, revision=pin):
        monkeypatch.setattr(sys, "argv", [
            "pscad-light", "read", str(task.root), revision, query, *args,
        ])
        cli.main()

    def rejected(hint, *args, **kwargs):
        with pytest.raises(SystemExit) as error:
            invoke(*args, **kwargs)
        assert error.value.code == 2
        out, err = capsys.readouterr()
        assert not out and hint in err and "Traceback" not in err
        assert str(tmp_path) not in err and len(err.splitlines()) <= 2

    rejected("notebook.ref.job_id", "experiment")
    rejected("notebook.ref.job_id", "experiment", '{"job_id":"other"}')
    rejected("JSON object", "notebook", "{")
    rejected("JSON object", "notebook", "[]")
    rejected("Invalid arguments", "notebook", '{"unexpected":true}')
    rejected("pgb", "waveform", json.dumps(dict(job_id=job, pgb=[{}])))
    rejected("revision", "notebook", revision="0" * 64)
    rejected("evidence", "evidence", json.dumps(dict(job_id=job, section="compiled", name="absent")))

    invoke("notebook")
    note = json.loads(capsys.readouterr().out)
    invoke("experiment", json.dumps({"job_id": note["ref"]["job_id"]}))
    out, err = capsys.readouterr()
    assert not err and json.loads(out)["waveform_job"] == job

    (task.root / (note["record"] + ".blob")).unlink()
    rejected("missing", "notebook")


@pytest.mark.parametrize("error", [TypeError, ValueError])
def test_read_propagates_internal_errors(tmp_path, monkeypatch, error):
    task, pin = sample(tmp_path)

    def broken(self):
        raise error("unexpected internal error")

    monkeypatch.setattr(cli.Review, "notebook", broken)
    monkeypatch.setattr(sys, "argv", ["pscad-light", "read", str(task.root), pin, "notebook"])
    with pytest.raises(error, match="unexpected internal error"):
        cli.main()


def test_install_skill_copies_skill_and_references(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["pscad-light", "install-skill", "--target", str(tmp_path)])
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    dest = tmp_path / "pscad-sdk-edit"
    expected_files = sorted([
        "SKILL.md",
        "references/connection.md",
        "references/editing-and-run.md",
        "references/evidence-and-waveforms.md",
        "references/research-scripts.md",
    ])
    assert payload == {"skill": "pscad-sdk-edit", "target": str(dest), "files": expected_files}
    source_root = cli.Path(cli.__file__).parent / "skills" / "pscad-sdk-edit"
    for rel in expected_files:
        assert (dest / rel).read_bytes() == (source_root / rel).read_bytes()


def test_install_skill_requires_force_when_target_exists(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["pscad-light", "install-skill", "--target", str(tmp_path)])
    cli.main()
    capsys.readouterr()

    dest = tmp_path / "pscad-sdk-edit"
    stale = dest / "stale.txt"
    stale.write_text("old", encoding="utf-8")

    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    out, err = capsys.readouterr()
    assert not out and "--force" in err
    assert stale.exists()

    monkeypatch.setattr(sys, "argv", ["pscad-light", "install-skill", "--target", str(tmp_path), "--force"])
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert not stale.exists()
    assert payload["skill"] == "pscad-sdk-edit"
    assert (dest / "SKILL.md").is_file()
    assert (dest / "references" / "connection.md").is_file()


def test_publish_cli_lock_error_exits_cleanly(tmp_path, monkeypatch, capsys):
    import io

    task, _ = sample(tmp_path)
    (task.root / "writing").touch()
    monkeypatch.setattr(sys, "argv", ["pscad-light", "publish", str(task.root)])
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))

    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    out, err = capsys.readouterr()
    assert not out and "publish lock active (writing)" in err and "Traceback" not in err
    assert str(task.root) not in err and "remove the 'writing' file" in err
