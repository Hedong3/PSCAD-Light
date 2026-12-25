import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib
from zipfile import ZipFile

import pytest


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "packaging" / "plugin"


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "source"
    (root / "tools").mkdir(parents=True)
    shutil.copy(ROOT / "tools/plugin_delivery.py", root / "tools")
    shutil.copy(ROOT / "pyproject.toml", root)
    shutil.copytree(ROOT / "src/pscad_light", root / "src/pscad_light")
    shutil.copytree(PLUGIN, root / "packaging/plugin", ignore=shutil.ignore_patterns("skills", "runtime"))
    return root


def run_delivery(root, *args):
    return subprocess.run(
        [sys.executable, "-B", "tools/plugin_delivery.py", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_generated_plugin_mirrors_and_manifest_are_consistent(checkout):
    plugin = checkout / "packaging/plugin"
    assert run_delivery(checkout, "--check").returncode != 0
    assert not (plugin / "runtime").exists() and not (plugin / "skills").exists()
    result = run_delivery(checkout, "--sync", "--check")
    assert result.returncode == 0, result.stderr
    assert run_delivery(checkout, "--sync").returncode == 0
    assert run_delivery(checkout, "--check").returncode == 0
    assert (plugin / "skills/pscad-sdk-edit/SKILL.md").read_bytes() == (
        ROOT / "src/pscad_light/skills/pscad-sdk-edit/SKILL.md"
    ).read_bytes()
    src_refs = sorted((ROOT / "src/pscad_light/skills/pscad-sdk-edit/references").glob("*.md"))
    assert len(src_refs) == 4
    for source in src_refs:
        target = plugin / "skills/pscad-sdk-edit/references" / source.name
        assert target.is_file()
        assert target.read_bytes() == source.read_bytes()
    with (ROOT / "pyproject.toml").open("rb") as stream:
        version = tomllib.load(stream)["project"]["version"]
    manifest = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
    assert manifest == {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
        "name": "pscad-light",
        "version": version,
        "description": "PSCAD Light read-only review MCP and Skill",
    }

    source = checkout / "src/pscad_light/discovery.py"
    target = plugin / "runtime/pscad_light/discovery.py"
    source.write_bytes(source.read_bytes() + b"\n")
    assert run_delivery(checkout, "--check").returncode != 0
    assert target.read_bytes() != source.read_bytes()
    assert run_delivery(checkout, "--sync").returncode == 0
    assert target.read_bytes() == source.read_bytes()


def test_plugin_delivery_rejects_incomplete_or_extra_files(checkout):
    assert run_delivery(checkout, "--sync").returncode == 0
    plugin = checkout / "packaging/plugin"
    stale = plugin / "runtime/pscad_light/old.py"
    stale.write_bytes(b"keep")
    for option in ("--check", "--sync"):
        result = run_delivery(checkout, option)
        assert result.returncode != 0 and "old.py" in result.stderr
        assert stale.read_bytes() == b"keep"
    stale.unlink()
    name = "skills/pscad-sdk-edit/references/connection.md"
    (plugin / name).unlink()
    assert run_delivery(checkout, "--check").returncode != 0
    (checkout / "src/pscad_light" / name).unlink()
    assert run_delivery(checkout, "--sync").returncode != 0


def test_portable_zip_matches_delivery(checkout, tmp_path):
    bundle = tmp_path / "pscad-light-plugin.zip"
    plugin = checkout / "packaging/plugin"
    cache = plugin / "runtime/pscad_light/__pycache__"
    cache.mkdir(parents=True)
    (cache / "setup.pyc").write_bytes(b"ignore")
    result = run_delivery(checkout, "--zip", bundle)
    assert result.returncode == 0, result.stderr
    with ZipFile(bundle) as archive:
        assert len(archive.namelist()) == len(set(archive.namelist())) == 21
        assert ".agents/plugins/marketplace.json" in archive.namelist()
        for name in archive.namelist():
            assert "__pycache__" not in name and archive.read(name) == (plugin / name).read_bytes()


def test_mcp_uses_session_project_discovery():
    mcp = json.loads((PLUGIN / "mcp.json").read_text(encoding="utf-8"))
    server = mcp["mcpServers"]["review"]
    assert server["type"] == "stdio"
    assert server["command"] == "./bin/serve.cmd"
    assert server["args"] == []
    assert server["env"] == {"PYTHONPATH": "${PLUGIN_ROOT}/runtime"}
    placeholders = set(re.findall(r"\$\{[^}]+\}", json.dumps(mcp)))
    assert placeholders <= {"${PLUGIN_ROOT}", "${PLUGIN_DATA}"}
    assert not re.search(r"(?i)(?:[A-Z]:\\|/Users/|/home/|\\Users\\)", json.dumps(mcp))


def test_marketplace_is_local_and_points_at_this_plugin_root():
    marketplace = json.loads(
        (PLUGIN / ".agents/plugins/marketplace.json").read_text(encoding="utf-8")
    )
    assert marketplace["name"] == "pscad-light"
    assert marketplace["plugins"] == [
        {
            "name": "pscad-light",
            "source": {"source": "local", "path": "./"},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
            "category": "Productivity",
        }
    ]


def test_installer_has_explicit_actions_and_conflict_guards():
    text = (ROOT / "tools/pscad-light-plugin.ps1").read_text(encoding="utf-8")
    for action in ("install", "upgrade", "uninstall", "status"):
        assert action in text
    assert "-CodexHome is required" in text
    assert "marketplace conflict" in text
    assert '"plugin", "marketplace"' in text
    assert '"plugin", "remove"' in text
    assert '"--marketplace", $marketplaceName' in text
    assert 'import mcp' in text
    assert 'if ($Action -in @("install", "upgrade"))' in text
    assert "--sync" in text and "--check" not in text
    assert "mcp add review --env" in text and "PSCAD_LIGHT_REVIEW_VERSION=" in text
    assert "review registration conflict" in text and "reviewRegistration" in text
    assert "mcp remove review" in text
