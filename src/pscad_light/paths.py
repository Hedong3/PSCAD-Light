"""Project-adjacent storage paths for PSCAD Light research artifacts."""
from pathlib import Path
import stat

PROJECT_SUFFIXES = {".pscx", ".pswx", ".pslx"}
SIDECAR_NAME = ".pscad-light"
SIDECAR_DIRS = ("scripts", "experiments", "runs", "manifests", "reports")


def _safe_path(path: Path) -> Path:
    path = Path(path).absolute()
    for item in (path, *path.parents):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("indirect project path")
    return path


def project_file(path) -> Path:
    """Resolve one PSCAD project/workspace/library file, rejecting ambiguity."""
    path = _safe_path(Path(path))
    if path.is_file():
        if path.suffix.lower() not in PROJECT_SUFFIXES:
            raise ValueError("expected a .pscx, .pswx or .pslx project path")
        return path
    if not path.is_dir():
        raise ValueError("project path is missing")
    candidates = sorted(p for p in path.iterdir()
                        if p.is_file() and p.suffix.lower() in PROJECT_SUFFIXES)
    if len(candidates) != 1:
        raise ValueError("project directory must contain exactly one PSCAD project file")
    return candidates[0]


def sidecar_layout(path, *, create=False) -> dict[str, Path]:
    """Return the project-adjacent research layout without touching the project."""
    project = project_file(path)
    sidecar = _safe_path(project.parent / SIDECAR_NAME)
    result = {"project": project, "root": sidecar}
    result.update({name: sidecar / name for name in SIDECAR_DIRS})
    if create:
        for directory in result.values():
            if directory != project:
                directory.mkdir(parents=True, exist_ok=True)
    return result


def default_capture_base(project_path, *, create=False) -> Path:
    return sidecar_layout(project_path, create=create)["experiments"]


def default_run_parent(project_path, *, create=False) -> Path:
    return sidecar_layout(project_path, create=create)["runs"]


def ensure_isolated(project_path, paths, output_parent=None) -> None:
    """Reject direct use of the selected project and unsafe output placement."""
    project = project_file(project_path)
    sidecar = sidecar_layout(project)["root"]
    for candidate in paths:
        p = _safe_path(Path(candidate))
        if p == project:
            raise ValueError("original PSCAD project cannot be used as an SDK input")
        try:
            p.relative_to(project.parent)
        except ValueError:
            continue
        try:
            p.relative_to(sidecar)
        except ValueError:
            raise ValueError("project inputs must be copied into the sidecar") from None
    if output_parent is not None:
        out = _safe_path(Path(output_parent))
        try:
            out.relative_to(sidecar)
        except ValueError:
            if out == project.parent or project.parent in out.parents:
                raise ValueError("output must use the sidecar or an explicit external archive root")
