"""Build and validate the checked-in PSCAD Light Agent Plugin bundle.

The Skill source remains under ``src/pscad_light/skills``.  This script creates
the portable mirror and the small Python runtime mirror used by the plugin's
stdio wrapper.  It never copies experiment data, notes, credentials, or paths.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tomllib


ROOT = Path(__file__).resolve().parents[1]
SOURCE_PACKAGE = ROOT / "src" / "pscad_light"
SOURCE_SKILL = SOURCE_PACKAGE / "skills" / "pscad-sdk-edit" / "SKILL.md"
SOURCE_REFS = SOURCE_SKILL.parent / "references"
PLUGIN = ROOT / "packaging" / "plugin"
PLUGIN_SKILL = PLUGIN / "skills" / "pscad-sdk-edit" / "SKILL.md"
PLUGIN_REFS = PLUGIN_SKILL.parent / "references"
PLUGIN_RUNTIME = PLUGIN / "runtime" / "pscad_light"
PLUGIN_MANIFEST = PLUGIN / "plugin.json"
PLUGIN_MCP = PLUGIN / "mcp.json"
MARKETPLACE = PLUGIN / ".agents" / "plugins" / "marketplace.json"

def project_version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as stream:
        return tomllib.load(stream)["project"]["version"]


def load_json(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def expected_files() -> list[tuple[Path, Path]]:
    return [
        (SOURCE_SKILL, PLUGIN_SKILL),
        *[(source, PLUGIN_REFS / source.name) for source in sorted(SOURCE_REFS.glob("*.md"))],
        *[(source, PLUGIN_RUNTIME / source.name) for source in sorted(SOURCE_PACKAGE.glob("*.py"))],
    ]


def sync() -> None:
    PLUGIN_REFS.mkdir(parents=True, exist_ok=True)
    PLUGIN_RUNTIME.mkdir(parents=True, exist_ok=True)
    files = expected_files()
    for source, target in files:
        shutil.copyfile(source, target)
    for directory in (PLUGIN_REFS, PLUGIN_RUNTIME):
        expected_names = {target.name for _, target in files if target.parent == directory}
        for target in directory.iterdir():
            if target.is_file() and target.name not in expected_names:
                target.unlink()
            elif target.is_dir():
                shutil.rmtree(target)


def _check_mcp(manifest: dict[str, object]) -> list[str]:
    errors: list[str] = []
    if manifest.get("$schema") != "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json":
        errors.append("plugin.json must target Agent Plugins schema 1.0.0")
    if manifest.get("name") != "pscad-light":
        errors.append("plugin.json name must be pscad-light")
    if manifest.get("version") != project_version():
        errors.append("plugin.json version must match pyproject.toml")

    mcp = load_json(PLUGIN_MCP)
    if mcp.get("$schema") != "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json":
        errors.append("mcp.json must target Agent Plugins schema 1.0.0")
    server = (mcp.get("mcpServers") or {}).get("review")
    if not isinstance(server, dict):
        errors.append("mcp.json must define the review server")
        return errors
    if server.get("type") != "stdio" or server.get("command") != "./bin/serve.cmd":
        errors.append("review must use the plugin-relative stdio wrapper")
    if server.get("args") != []:
        errors.append("review must use the session project working directory")
    if (server.get("env") or {}).get("PYTHONPATH") != "${PLUGIN_ROOT}/runtime":
        errors.append("review PYTHONPATH must point at PLUGIN_ROOT runtime")
    if re.search(r"(?i)(?:[A-Z]:\\|/Users/|/home/|\\Users\\)", json.dumps(mcp, ensure_ascii=False)):
        errors.append("mcp.json contains an absolute user path")
    return errors


def check() -> list[str]:
    errors: list[str] = []
    for source, target in expected_files():
        if not target.is_file():
            errors.append(f"missing generated file {target.relative_to(ROOT)}")
        elif source.read_bytes() != target.read_bytes():
            errors.append(f"generated file differs from source {source.relative_to(ROOT)}")
    if not PLUGIN_MANIFEST.is_file() or not PLUGIN_MCP.is_file() or not MARKETPLACE.is_file():
        errors.append("plugin manifest, mcp.json, or marketplace metadata is missing")
        return errors
    errors.extend(_check_mcp(load_json(PLUGIN_MANIFEST)))
    marketplace = load_json(MARKETPLACE)
    if marketplace.get("name") != "pscad-light":
        errors.append("marketplace name must be pscad-light")
    plugins = marketplace.get("plugins")
    if not isinstance(plugins, list) or len(plugins) != 1:
        errors.append("marketplace must contain exactly one plugin")
    else:
        entry = plugins[0]
        if entry.get("name") != "pscad-light" or entry.get("source", {}).get("path") != "./":
            errors.append("marketplace must point at the plugin root")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sync", action="store_true", help="refresh generated plugin mirrors")
    parser.add_argument("--check", action="store_true", help="validate generated plugin mirrors")
    args = parser.parse_args()
    if not args.sync and not args.check:
        parser.error("choose --sync or --check")
    if args.sync:
        sync()
    errors = check()
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("PSCAD Light Plugin delivery is consistent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
