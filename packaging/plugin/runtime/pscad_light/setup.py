"""One-command Skill deployment and official Agent CLI MCP registration."""

from __future__ import annotations

from importlib import resources
import os
from pathlib import Path
import shutil
import subprocess

DEFAULT_SOURCE = "git+https://github.com/Hedong3/PSCAD-Light.git"
SKILL_NAME = "pscad-sdk-edit"
SERVER_NAME = "pscad-light"
AGENTS = ("claude", "codex", "gemini")


def _remove_dest(dest: Path) -> None:
    if dest.is_dir() and not dest.is_symlink():
        shutil.rmtree(dest)
    else:
        dest.unlink()


def install_skill(target: Path, *, force: bool = False) -> dict[str, object]:
    dest = target / SKILL_NAME
    if dest.exists() or dest.is_symlink():
        if not force:
            raise FileExistsError(f"Skill directory already exists: {dest}. Use --force to overwrite.")
        _remove_dest(dest)
    src = resources.files("pscad_light").joinpath("skills", SKILL_NAME)
    copied: list[str] = []

    def copy_tree(node, rel: Path = Path()) -> None:
        for item in node.iterdir():
            item_rel = rel / item.name
            if item.is_dir():
                copy_tree(item, item_rel)
            elif item.is_file():
                target_file = dest / item_rel
                target_file.parent.mkdir(parents=True, exist_ok=True)
                target_file.write_bytes(item.read_bytes())
                copied.append(item_rel.as_posix())

    copy_tree(src)
    return {"skill": SKILL_NAME, "target": str(dest), "files": sorted(copied)}


def skill_root(agent: str, project: Path | None = None) -> Path:
    if project is not None:
        return project / f".{agent}" / "skills"
    if agent == "codex" and (codex_home := os.environ.get("CODEX_HOME")):
        return Path(codex_home) / "skills"
    return Path.home() / f".{agent}" / "skills"


def mcp_command(agent: str, *, source: str = DEFAULT_SOURCE, remove: bool = False) -> list[str]:
    if remove:
        return [agent, "mcp", "remove", SERVER_NAME]
    tail = ["uvx", "--from", source, SERVER_NAME, "serve-project"]
    if agent == "gemini":
        return [agent, "mcp", "add", SERVER_NAME, *tail]
    return [agent, "mcp", "add", SERVER_NAME, "--", *tail]


def _resolve_cli(agent: str) -> str | None:
    if os.name == "nt":
        return shutil.which(f"{agent}.exe") or shutil.which(f"{agent}.cmd") or shutil.which(agent)
    return shutil.which(agent)


def _run_mcp(agent: str, command: list[str]) -> dict[str, object]:
    resolved = _resolve_cli(agent)
    if not resolved:
        return {"status": "skipped", "reason": "cli_not_found", "command": command}
    argv = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", resolved, *command[1:]] if resolved.lower().endswith(".ps1") else [resolved, *command[1:]]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True)
    except OSError as exc:
        return {"status": "error", "command": command, "error": str(exc)}
    if proc.returncode == 0:
        return {"status": "ok", "command": command, "returncode": 0}
    return {"status": "error", "command": command, "returncode": proc.returncode, "stderr": (proc.stderr or "").strip()}


def run_setup(
    agent: str,
    *,
    project: Path | None = None,
    source: str = DEFAULT_SOURCE,
    force: bool = False,
    remove: bool = False,
    dry_run: bool = False,
) -> dict[str, object]:
    if agent not in AGENTS:
        raise ValueError(f"Unsupported agent: {agent}")
    root = skill_root(agent, project)
    dest = root / SKILL_NAME
    command = mcp_command(agent, source=source, remove=remove)
    action = "remove" if remove else "install"
    if dry_run:
        return {"ok": True, "action": action, "agent": agent, "dry_run": True, "skill_target": str(dest), "mcp_command": command}
    if remove:
        if dest.exists() or dest.is_symlink():
            _remove_dest(dest)
            skill = {"status": "removed", "target": str(dest)}
        else:
            skill = {"status": "not_found", "target": str(dest)}
        mcp = _run_mcp(agent, command)
        return {"ok": mcp["status"] != "error", "action": action, "agent": agent, "skill": skill, "mcp": mcp}
    try:
        skill = {"status": "installed", **install_skill(root, force=force)}
    except FileExistsError as exc:
        return {"ok": False, "action": action, "agent": agent, "error": str(exc)}
    mcp = _run_mcp(agent, command)
    return {"ok": mcp["status"] != "error", "action": action, "agent": agent, "skill": skill, "mcp": mcp}
