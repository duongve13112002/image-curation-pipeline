"""Model files: where they may live and how they are verified before any library sees them (docs/model-storage.md).

A model has one folder: `models.<id>.path` when the profile names one (used as is), else the default folder
`<paths.models_dir>/<model id>` (decision 122). The registry's `files[].path` are relative to that folder. A file is
accepted only when it lies under the folder (links resolved, which must stay inside the project) and its size and
SHA-256 equal the registry's values. Fetching missing files is `curation.gpu_pass.modelstore`; this module never
downloads and never overwrites."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from curation import fspath
from curation.profile import paths as profile_paths

from .errors import ArtifactError
from .settings import ArtifactFile, ModelSpec

HASH_BLOCK = 1024 * 1024  # protocol-bound: the read block of the streaming SHA-256


@dataclass(frozen=True, slots=True)
class FileProblem:
    """One thing wrong with one registry file. `kind`: missing, not_a_file, unreadable, size or sha256."""

    model_id: str
    entry: ArtifactFile
    kind: str
    detail: str

    def line(self) -> str:
        return f"models.{self.model_id}.files[{self.entry.path!r}]: {self.detail}"


def models_root(project_root: Path, models_dir: str) -> Path:
    """The resolved models directory; it must lie inside the project (AGENTS.md section 6)."""
    message = profile_paths.check_project_dir(project_root, models_dir)
    if message is not None:
        raise ArtifactError(f"paths.models_dir: {message}")
    return profile_paths.resolve_location(project_root, models_dir)


def model_folder(project_root: Path, models_dir: str, spec: ModelSpec) -> Path:
    """The folder of a model: the profile's `models.<id>.path` as is, else `<models_dir>/<id>`. Both stay inside the
    project once links are resolved."""
    if spec.path is not None:
        message = profile_paths.check_project_dir(project_root, spec.path)
        if message is not None:
            raise ArtifactError(f"models.{spec.model_id}.path: {message}")
        return profile_paths.resolve_location(project_root, spec.path)
    if not spec.model_id or any(ch in spec.model_id for ch in "/\\") or spec.model_id in (".", ".."):
        raise ArtifactError(
            f"models.{spec.model_id}: the key names the default folder, so it must be a plain folder name"
        )
    root = models_root(project_root, models_dir)
    folder = fspath.resolve(root / spec.model_id)
    if not profile_paths.is_under(folder, root):
        raise ArtifactError(
            f"models.{spec.model_id}: the default folder resolves (links included) outside paths.models_dir"
        )
    return folder


def resolve_files(project_root: Path, models_dir: str, spec: ModelSpec) -> dict[str, Path]:
    """Registry path -> absolute path, each contained in the model folder after links are resolved."""
    folder = model_folder(project_root, models_dir, spec)
    out: dict[str, Path] = {}
    for entry in spec.files:
        where = f"models.{spec.model_id}.files[{entry.path!r}]"
        if profile_paths.looks_absolute(entry.path) or profile_paths.has_parent_segment(entry.path):
            raise ArtifactError(f"{where}: the path must be relative to the model folder, without '..'")
        if "\\" in entry.path:
            raise ArtifactError(f"{where}: write the path with '/' on every platform")
        target = fspath.resolve(folder / Path(*profile_paths.segments(entry.path)))
        if not profile_paths.is_under(target, folder):
            raise ArtifactError(f"{where}: the file resolves (links included) outside the model folder")
        out[entry.path] = target
    return out


def inspect_file(model_id: str, entry: ArtifactFile, path: Path, *, deep: bool) -> FileProblem | None:
    """What is wrong with one registry file, or None. `deep` also hashes a file whose size is right (a streaming
    SHA-256); without it only existence and size are looked at."""
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return FileProblem(model_id, entry, "missing", "the file is missing")
    except OSError as exc:
        return FileProblem(
            model_id, entry, "unreadable", f"the file is unreadable ({exc.__class__.__name__})"
        )
    if not path.is_file():
        return FileProblem(model_id, entry, "not_a_file", "not a regular file")
    if size != entry.size_bytes:
        return FileProblem(model_id, entry, "size", f"size is {size}, the registry says {entry.size_bytes}")
    if not deep:
        return None
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            while block := handle.read(HASH_BLOCK):
                digest.update(block)
    except OSError as exc:
        return FileProblem(
            model_id, entry, "unreadable", f"the file cannot be read ({exc.__class__.__name__})"
        )
    if digest.hexdigest() != entry.sha256:
        return FileProblem(model_id, entry, "sha256", "SHA-256 differs from the registry's value")
    return None


def inspect_files(spec: ModelSpec, files: dict[str, Path], *, deep: bool) -> list[FileProblem]:
    """Everything wrong with the files of one model, never raising for a file problem."""
    found = (inspect_file(spec.model_id, entry, files[entry.path], deep=deep) for entry in spec.files)
    return [problem for problem in found if problem is not None]


def verify_files(spec: ModelSpec, files: dict[str, Path]) -> None:
    """Check existence, size and SHA-256 of every file of the model; `ArtifactError` lists every mismatch."""
    problems = inspect_files(spec, files, deep=True)
    if problems:
        raise ArtifactError("; ".join(p.line() for p in problems))
