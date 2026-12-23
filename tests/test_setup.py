import json
import subprocess
import sys

import pytest

from pscad_light import __main__ as cli
from pscad_light.setup import DEFAULT_SOURCE, SKILL_NAME


def _invoke(monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", ["pscad-light", "setup", *args])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    out, err = capsys.readouterr()
    assert not err
    return exc.value.code, json.loads(out)


def test_setup_dry_run_builds_agent_specific_mcp_commands(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: calls.append(a))

    for agent in ("claude", "codex", "gemini"):
        code, data = _invoke(monkeypatch, capsys, "--agent", agent, "--project", str(tmp_path), "--dry-run")
        assert code == 0 and data["ok"] and data["dry_run"]
        assert data["skill_target"] == str(tmp_path / f".{agent}" / "skills" / SKILL_NAME)
        tail = ["uvx", "--from", DEFAULT_SOURCE, "pscad-light", "serve-project"]
        expected = [agent, "mcp", "add", "pscad-light", *([] if agent == "gemini" else ["--"]), *tail]
        assert data["mcp_command"] == expected
        assert not (tmp_path / f".{agent}").exists()

    code, data = _invoke(monkeypatch, capsys, "--agent", "codex", "--project", str(tmp_path), "--remove", "--dry-run")
    assert code == 0 and data["action"] == "remove"
    assert data["mcp_command"] == ["codex", "mcp", "remove", "pscad-light"]
    assert not calls


def test_setup_installs_skill_and_registers_mcp(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr("pscad_light.setup.shutil.which", lambda name: "C:/bin/codex.ps1" if name == "codex" else None)

    def fake_run(argv, capture_output=True, text=True):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr("pscad_light.setup.subprocess.run", fake_run)
    code, data = _invoke(monkeypatch, capsys, "--agent", "codex", "--project", str(tmp_path))
    assert code == 0 and data["ok"] and data["skill"]["status"] == "installed"
    assert (tmp_path / ".codex" / "skills" / SKILL_NAME / "SKILL.md").is_file()
    assert data["mcp"]["status"] == "ok"
    assert calls[0][:6] == ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "C:/bin/codex.ps1"]
    assert calls[0][6:] == ["mcp", "add", "pscad-light", "--", "uvx", "--from", DEFAULT_SOURCE, "pscad-light", "serve-project"]


def test_setup_missing_agent_cli_installs_skill_and_reports_manual_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("pscad_light.setup.shutil.which", lambda _name: None)
    monkeypatch.setattr("pscad_light.setup.subprocess.run", lambda *a, **kw: pytest.fail("should not run"))

    code, data = _invoke(monkeypatch, capsys, "--agent", "gemini", "--project", str(tmp_path))
    assert code == 0 and data["ok"]
    assert (tmp_path / ".gemini" / "skills" / SKILL_NAME / "SKILL.md").is_file()
    assert data["mcp"] == {
        "status": "skipped",
        "reason": "cli_not_found",
        "command": ["gemini", "mcp", "add", "pscad-light", "uvx", "--from", DEFAULT_SOURCE, "pscad-light", "serve-project"],
    }


def test_setup_remove_deletes_only_skill_subdir_and_calls_mcp_remove(tmp_path, monkeypatch, capsys):
    skills_root = tmp_path / ".claude" / "skills"
    other_skill = skills_root / "other-skill"
    other_skill.mkdir(parents=True)
    (other_skill / "keep.txt").write_text("keep", encoding="utf-8")
    target = skills_root / SKILL_NAME
    target.mkdir()
    (target / "SKILL.md").write_text("skill", encoding="utf-8")

    calls = []
    monkeypatch.setattr("pscad_light.setup.shutil.which", lambda name: "/usr/bin/claude" if name.startswith("claude") else None)
    monkeypatch.setattr("pscad_light.setup.subprocess.run", lambda argv, **kw: (calls.append(argv), subprocess.CompletedProcess(argv, 0, "", ""))[1])

    code, data = _invoke(monkeypatch, capsys, "--agent", "claude", "--project", str(tmp_path), "--remove")
    assert code == 0 and data["ok"] and data["skill"]["status"] == "removed"
    assert not target.exists() and (other_skill / "keep.txt").is_file()
    assert calls == [["/usr/bin/claude", "mcp", "remove", "pscad-light"]]


def test_setup_respects_force_for_existing_skill_dir(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr("pscad_light.setup.shutil.which", lambda name: "/usr/bin/claude" if name.startswith("claude") else None)
    monkeypatch.setattr("pscad_light.setup.subprocess.run", lambda argv, **kw: (calls.append(argv), subprocess.CompletedProcess(argv, 0, "", ""))[1])

    dest = tmp_path / ".claude" / "skills" / SKILL_NAME
    dest.mkdir(parents=True)
    stale = dest / "stale.txt"
    stale.write_text("old", encoding="utf-8")

    code, data = _invoke(monkeypatch, capsys, "--agent", "claude", "--project", str(tmp_path))
    assert code == 1 and not data["ok"] and "--force" in data["error"]
    assert stale.exists() and not calls

    code, data = _invoke(monkeypatch, capsys, "--agent", "claude", "--project", str(tmp_path), "--force")
    assert code == 0 and data["ok"] and not stale.exists()
    assert (dest / "SKILL.md").is_file() and len(calls) == 1
