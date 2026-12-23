import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "packaging" / "plugin"


def run_delivery(*args):
    return subprocess.run(
        [sys.executable, "-B", "tools/plugin_delivery.py", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_generated_plugin_mirrors_and_manifest_are_consistent():
    result = run_delivery("--check")
    assert result.returncode == 0, result.stderr
    assert (PLUGIN / "skills/pscad-sdk-edit/SKILL.md").read_bytes() == (
        ROOT / "src/pscad_light/skills/pscad-sdk-edit/SKILL.md"
    ).read_bytes()
    src_refs = sorted((ROOT / "src/pscad_light/skills/pscad-sdk-edit/references").glob("*.md"))
    assert len(src_refs) == 4
    for source in src_refs:
        target = PLUGIN / "skills/pscad-sdk-edit/references" / source.name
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
