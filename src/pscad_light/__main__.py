import argparse
from functools import wraps
from inspect import Parameter, signature
import json
from pathlib import Path, PureWindowsPath
import stat
import sys
from types import SimpleNamespace
from typing import Annotated

from .discovery import list_cases
from .freeze import freeze, verify
from .paths import project_file, sidecar_layout
from .review import ProjectReview, Review
from .setup import AGENTS, DEFAULT_SOURCE, install_skill, run_setup
from .store import publish

READ = ("notebook", "experiment", "evidence", "waveform")
JOB_HINT = "Use job_id from notebook.ref.job_id for this note."


def serve(review):
    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations

    def expose(query):
        @wraps(query)
        def read(**kwargs):
            try:
                return query(**kwargs)
            except ValueError as exc:
                raise ToolError(str(exc)) from None
        return read

    server = MCPServer("pscad-light")
    hints = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    for name in READ:
        server.tool(structured_output=True, annotations=hints)(expose(getattr(review, name)))
    server.run(transport="stdio")


def serve_project(project=None):
    """Serve all reviewable cases beside the current session project."""
    serve(ProjectReview(project or Path.cwd()))


def _project_paths(entries):
    projects, roots, identities = {}, set(), set()
    for code, path in entries:
        if (not code.strip() or code in {".", ".."} or "/" in code or "\\" in code
                or PureWindowsPath(code).drive):
            raise ValueError("expected a nonempty project code without a path")
        if code in projects:
            raise ValueError(f"duplicate project code {code!r}")

        # Validate the selected file too when the input was a project directory.
        layout = sidecar_layout(project_file(path), create=False)
        root = layout["root"].resolve()
        try:
            info = root.stat()
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("project archive root must be a directory")
            identity = (True, info.st_dev, info.st_ino)
        except FileNotFoundError:
            # Aliases of the same parent also share an archive root that has not been created yet.
            info = root.parent.stat()
            identity = (False, info.st_dev, info.st_ino)
        if root in roots or identity in identities:
            raise ValueError(f"project {code!r} shares an archive root with another project")
        roots.add(root)
        identities.add(identity)
        projects[code] = layout["project"]
    return projects


def serve_projects(projects):
    from pydantic import Field

    project_arg = Parameter(
        "project", Parameter.POSITIONAL_OR_KEYWORD,
        annotation=Annotated[str, Field(strict=True, json_schema_extra={"enum": list(projects)})],
    )

    def route(query):
        @wraps(query)
        def read(project, **kwargs):
            if type(project) is not str or project not in projects:
                raise ValueError("unknown project code")
            path = projects[project]
            if not path.is_file():
                raise ValueError("mapped project file is missing or invalid")
            return query(ProjectReview(path), **kwargs)

        # Publish the original tool signature with its receiver replaced by the project code.
        spec = signature(query)
        read.__signature__ = spec.replace(parameters=[project_arg, *list(spec.parameters.values())[1:]])
        return read

    serve(SimpleNamespace(**{name: route(getattr(ProjectReview, name)) for name in READ}))


def _read(parser, args):
    try:
        params = json.loads(args.arguments)
    except ValueError:
        parser.error("Expected query arguments as a JSON object.")
    if not isinstance(params, dict):
        parser.error("Expected query arguments as a JSON object.")

    try:
        review = Review(args.directory, args.revision)
    except (FileNotFoundError, NotADirectoryError, PermissionError, json.JSONDecodeError, UnicodeDecodeError):
        parser.error("Note or job record missing or unreadable. Check the archive and revision.")
    except ValueError as exc:
        if str(exc) not in {"digest mismatch", "note/version mismatch", "invalid identifier",
                            "invalid note structure", "invalid job record structure", "indirect path",
                            "not a private file", "file changed"}:
            raise
        parser.error("Cannot verify the note or job record. Check the archive and revision.")

    query = getattr(review, args.query)
    spec = signature(query)
    if "job_id" in spec.parameters and not params.get("job_id"):
        parser.error(JOB_HINT)
    try:
        spec.bind(**params)
    except TypeError:
        parser.error(f"Invalid arguments for {args.query}. Expected {spec.replace(return_annotation=spec.empty)}.")
    for name, value in params.items():
        expected = spec.parameters[name].annotation
        if expected == list[int]:
            if not isinstance(value, list) or any(type(i) is not int for i in value):
                parser.error(f"{name} must be an array of integers.")
        elif type(value) is not expected:
            parser.error(f"{name} must be {expected.__name__}.")

    # Keep binding errors separate from exceptions raised inside the query.
    try:
        return query(**params)
    except ValueError as exc:
        if str(exc) == "outside this note":
            parser.error(JOB_HINT)
        if str(exc) in {"page bounds", "missing, changed or unauthorized evidence",
                        "invalid page or PGB selection", "unavailable or changed column", "time axes differ"}:
            parser.error(str(exc))
        raise


def _list(parser, args):
    try:
        return list_cases(args.directory)
    except (FileNotFoundError, NotADirectoryError, PermissionError, OSError, ValueError) as exc:
        parser.error(f"Cannot list cases: {exc}")


def _json_option(parser, value, name):
    try:
        path = Path(value)
        if path.is_file():
            value = path.read_text(encoding="utf-8")
        parsed = json.loads(value)
    except (OSError, TypeError, ValueError):
        parser.error(f"{name} must be a JSON object or JSON file.")
    if not isinstance(parsed, dict):
        parser.error(f"{name} must be a JSON object or JSON file.")
    return parsed


def _freeze(parser, args):
    entrypoint = args.entrypoint_option or args.entrypoint_pos
    if not entrypoint:
        parser.error("freeze requires --entrypoint (or a positional entrypoint).")
    metadata = _json_option(parser, args.metadata, "metadata")
    input_summary = _json_option(parser, args.input_summary, "input-summary")
    parameters = _json_option(parser, args.parameters, "parameters")
    try:
        return freeze(
            args.project,
            args.workdir,
            entrypoint,
            modules=args.module,
            configs=args.config,
            private_root=args.private_root,
            freeze_id=args.freeze_id,
            job_id=args.job_id,
            request_id=args.request_id,
            source_revision=args.source_revision,
            input_summary=input_summary,
            input_digest=args.input_digest,
            parameters=parameters,
            purpose=args.purpose,
            mode=args.mode,
            metadata=metadata,
        )
    except (OSError, ValueError) as exc:
        parser.error(f"Cannot freeze files: {exc}")


def _verify(parser, args):
    facts = None
    if args.facts is not None:
        facts = _json_option(parser, args.facts, "facts")
    try:
        return verify(
            args.target,
            facts=facts,
            archive=args.archive,
            run_manifest_sha256=args.run_manifest_sha256,
            manifest_sha256=args.manifest_sha256,
            expected_job_id=args.job_id,
            expected_request_id=args.request_id,
            expected_source_revision=args.source_revision,
            expected_input_digest=args.input_digest,
            record_sha256=args.record_sha256,
            expected_record_revision=args.record_revision,
            analysis_parameters=_json_option(parser, args.analysis_parameters, "analysis-parameters")
            if args.analysis_parameters is not None else None,
        )
    except (OSError, ValueError) as exc:
        parser.error(f"Cannot verify freeze: {exc}")


def _repl(parser, args):
    from .repl import exec_repl, start_repl, status_repl, stop_repl
    try:
        if args.repl_action == "start":
            return start_repl(args.project, python=args.python, idle_minutes=args.idle_minutes, timeout=args.timeout)
        if args.repl_action == "exec":
            return exec_repl(args.project, code=args.code, file=args.file, timeout=args.timeout)
        return status_repl(args.project, python=args.python) if args.repl_action == "status" else stop_repl(args.project, timeout=args.timeout)
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}


def _install_skill(parser, args):
    try:
        return install_skill(args.target, force=args.force)
    except FileExistsError as exc:
        parser.error(str(exc))


def main():
    parser = argparse.ArgumentParser(prog="pscad-light", usage="pscad-light ACTION ...")
    actions = parser.add_subparsers(dest="action", required=True)
    write = actions.add_parser("publish", help="author only, JSON note fields on stdin")
    write.add_argument("directory", type=Path)
    write.add_argument("--previous")
    listing = actions.add_parser("list", help="read-only local case discovery")
    listing.add_argument("directory", type=Path)
    freezing = actions.add_parser("freeze", help="copy explicitly declared private research files")
    freezing.add_argument("project", type=Path)
    freezing.add_argument("workdir", type=Path)
    freezing.add_argument("entrypoint_pos", nargs="?")
    freezing.add_argument("--entrypoint", "--entry", dest="entrypoint_option")
    freezing.add_argument("--module", "--dependency", action="append", default=[])
    freezing.add_argument("--config", action="append", default=[])
    freezing.add_argument("--private-root", type=Path)
    freezing.add_argument("--freeze-id")
    freezing.add_argument("--job-id")
    freezing.add_argument("--request-id")
    freezing.add_argument("--source-revision", required=True)
    freezing.add_argument("--input-digest")
    freezing.add_argument("--input-summary", default="{}")
    freezing.add_argument("--parameters", default="{}")
    freezing.add_argument("--purpose", default="research")
    freezing.add_argument("--mode")
    freezing.add_argument("--metadata", default="{}")
    verifying = actions.add_parser("verify", help="read-only freeze and Light-facts verification")
    verifying.add_argument("target", type=Path, help="freeze directory or manifest.json")
    verifying.add_argument("--facts", help="JSON object or a JSON file")
    verifying.add_argument("--archive", type=Path, help="read-only Light Capture/archive root")
    verifying.add_argument("--run-manifest-sha256")
    verifying.add_argument("--manifest-sha256")
    verifying.add_argument("--job-id")
    verifying.add_argument("--request-id")
    verifying.add_argument("--source-revision")
    verifying.add_argument("--input-digest")
    verifying.add_argument("--record-sha256")
    verifying.add_argument("--record-revision")
    verifying.add_argument("--analysis-parameters")
    skill = actions.add_parser("install-skill", help="copy bundled pscad-sdk-edit skill to a target directory")
    skill.add_argument("--target", type=Path, required=True)
    skill.add_argument("--force", action="store_true")
    setup_p = actions.add_parser("setup", help="install or remove MCP registration and bundled skill")
    setup_p.add_argument("--agent", choices=AGENTS, required=True)
    setup_p.add_argument("--project", type=Path)
    setup_p.add_argument("--source", default=DEFAULT_SOURCE)
    setup_p.add_argument("--force", action="store_true")
    setup_p.add_argument("--remove", action="store_true")
    setup_p.add_argument("--dry-run", action="store_true")
    repl_sub = actions.add_parser("repl", help="on-demand short-lived ipykernel explorer").add_subparsers(dest="repl_action", required=True)
    for name in ("start", "exec", "status", "stop"):
        r = repl_sub.add_parser(name)
        r.add_argument("--project", type=Path, required=True)
        if name == "start":
            r.add_argument("--python")
            r.add_argument("--idle-minutes", type=float, default=30)
            r.add_argument("--timeout", type=float, default=20)
        elif name == "exec":
            src = r.add_mutually_exclusive_group(required=True)
            src.add_argument("--code")
            src.add_argument("--file", type=Path)
            r.add_argument("--timeout", type=float, default=60)
        elif name == "status":
            r.add_argument("--python")
        elif name == "stop":
            r.add_argument("--timeout", type=float, default=5)
    projects_parser = actions.add_parser("serve-projects", help="read-only review of explicitly mapped projects")
    projects_parser.add_argument("--project", action="append", nargs=2, required=True,
                                 metavar=("CODE", "PROJECT"), help="map a project code to a PSCAD project file")
    for action in ("serve", "serve-project", "read"):
        sub = actions.add_parser(action)
        if action == "serve-project":
            sub.add_argument("project", type=Path, nargs="?")
        else:
            sub.add_argument("directory", type=Path)
            sub.add_argument("revision")
        if action == "read":
            sub.add_argument("query", choices=READ)
            sub.add_argument("arguments", nargs="?", default="{}")
    args = parser.parse_args()
    if args.action == "publish":
        try:
            print(publish(args.directory, json.load(sys.stdin), args.previous))
        except FileExistsError:
            parser.error(
                "publish lock active (writing); if no concurrent publish is running, "
                "remove the 'writing' file in the target archive directory and retry"
            )
        except (RuntimeError, ValueError) as exc:
            parser.error(str(exc))
        return
    if args.action == "list":
        print(json.dumps(_list(parser, args), allow_nan=False, sort_keys=True))
        return
    if args.action == "freeze":
        print(json.dumps(_freeze(parser, args), allow_nan=False, sort_keys=True))
        return
    if args.action == "verify":
        print(json.dumps(_verify(parser, args), allow_nan=False, sort_keys=True))
        return
    if args.action == "install-skill":
        print(json.dumps(_install_skill(parser, args), allow_nan=False, sort_keys=True))
        return
    if args.action == "setup":
        result = run_setup(args.agent, project=args.project, source=args.source, force=args.force, remove=args.remove, dry_run=args.dry_run)
        print(json.dumps(result, allow_nan=False, sort_keys=True))
        raise SystemExit(0 if result.get("ok") else 1)
    if args.action == "repl":
        result = _repl(parser, args)
        print(json.dumps(result, allow_nan=False, sort_keys=True))
        raise SystemExit(0 if result.get("ok") else 1)
    if args.action == "serve":
        serve(Review(args.directory, args.revision))
    elif args.action == "serve-project":
        serve_project(args.project)
    elif args.action == "serve-projects":
        try:
            projects = _project_paths(args.project)
        except (OSError, ValueError) as exc:
            projects_parser.error(str(exc))
        serve_projects(projects)
    else:
        print(json.dumps(_read(parser, args), allow_nan=False))


if __name__ == "__main__":
    main()
