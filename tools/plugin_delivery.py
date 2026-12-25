"""Generate and validate the portable PSCAD Light Agent Plugin bundle.

The Skill source remains under ``src/pscad_light/skills``.  This script creates
the portable mirror and the small Python runtime mirror used by the plugin's
stdio wrapper.  It never copies experiment data, notes, credentials, or paths.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile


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
STATIC = (PLUGIN_MANIFEST, PLUGIN_MCP, MARKETPLACE, PLUGIN / "bin/serve.cmd", PLUGIN / "README.md")
MODULES = {"__init__", "__main__", "discovery", "freeze", "native", "paths",
           "record", "repl", "review", "setup", "store"}
REFERENCES = {"connection", "editing-and-run", "evidence-and-waveforms", "research-scripts"}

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


def check_layout(files: list[tuple[Path, Path]]) -> list[str]:
    """Check the source inventory and reject unexpected outputs without deleting them."""
    errors = []
    for folder, names in ((PLUGIN_RUNTIME, MODULES), (PLUGIN_REFS, REFERENCES)):
        actual = {target.stem for _, target in files if target.parent == folder}
        if actual != names:
            errors.append(f"unexpected source inventory for {folder.name}: {sorted(actual ^ names)}")
    for path in (*STATIC, *(source for source, _ in files)):
        if not path.is_file() or path.resolve() != path:
            errors.append(f"missing or indirect input {path.relative_to(ROOT)}")
    outputs = set(STATIC) | {target for _, target in files}
    folders = {p for f in outputs for p in f.parents if p.is_relative_to(PLUGIN)}
    cache = PLUGIN_RUNTIME / "__pycache__"
    folders.add(cache)
    for folder in sorted(folders):
        if folder.resolve() != folder:
            errors.append(f"indirect output directory {folder.relative_to(ROOT)}")
        elif folder.is_dir():
            for path in folder.iterdir():
                if folder == cache and path.is_file() and path.suffix == ".pyc":
                    continue
                allowed = folders if path.is_dir() else outputs
                if path.resolve() != path or path not in allowed:
                    errors.append(f"unexpected output {path.relative_to(ROOT)}; move it before syncing")
    return errors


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


def deliver(*, sync: bool, archive: Path | None) -> list[str]:
    files = expected_files()
    errors = check_layout(files)
    if errors:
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
    if errors:
        return errors
    for source, target in files:
        data = source.read_bytes()
        if target.is_file() and target.read_bytes() == data:
            continue
        if sync:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            if target.read_bytes() == data:
                continue
        reason = "generated file differs from source" if target.exists() else "missing generated file"
        errors.append(f"{reason} {target.relative_to(ROOT)}")
    if archive and not errors:
        with ZipFile(archive, "x", compression=ZIP_DEFLATED) as bundle:
            for path in (*STATIC, *(target for _, target in files)):
                bundle.write(path, path.relative_to(PLUGIN).as_posix())
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sync", action="store_true", help="generate and verify the plugin")
    parser.add_argument("--check", action="store_true", help="verify without writing unless combined with --sync")
    parser.add_argument("--zip", type=Path, help="generate, verify and create a new ZIP outside the checkout")
    args = parser.parse_args()
    if not (args.sync or args.check or args.zip):
        parser.error("choose --sync, --check, or --zip")
    if args.zip and (args.sync or args.check):
        parser.error("use --zip alone")
    if args.zip and args.zip.resolve().is_relative_to(ROOT):
        parser.error("choose a ZIP path outside the checkout")
    try:
        errors = deliver(sync=args.sync or args.zip is not None, archive=args.zip)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("PSCAD Light Plugin delivery is consistent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
