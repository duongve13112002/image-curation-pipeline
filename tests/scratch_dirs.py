"""Scratch directories for tests and tooling that the user account can always delete (T-N209, decision 463).

`tempfile.mkdtemp` calls `os.mkdir(path, 0o700)`. On Windows (CPython 3.12) that mode produces an owner-only DACL without
the parent's inherited entries, so a directory made by a sandboxed run's identity cannot be deleted by the user account
(`docs/note/N209-windows-mkdtemp-owner-only-directory.md`). `Path.mkdir` with its default mode makes an ordinary directory
that inherits the ACL of its parent, and the parent below the project's `.tmp` is the user's own.

`make_scratch_dir` keeps what `mkdtemp` gave: a fresh unique name, and creation that fails on a collision instead of
reusing a directory (`mkdir` is atomic, so two processes or threads never get the same name). It adds a refusal: the base
must resolve, after links, inside the project root (AGENTS.md section 6).

Platform note (Linux, Windows, Python 3.11 and 3.12): `os`, `pathlib`, `secrets` and `shutil` only. On POSIX the mode is the
default 0o777 reduced by the umask, so the result is as private as any other file the user makes."""

from __future__ import annotations

import contextlib
import secrets
import shutil
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# protocol-bound: a lowercase alphanumeric alphabet is valid in a file name on every supported file system
_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
# test-only: collisions among 36**8 names are near impossible; the cap only ends a runaway loop (mkdtemp uses 10000)
MAX_ATTEMPTS = 10_000


class ScratchRefused(ValueError):
    """The base is outside the project root, or no free name was found; nothing was created outside the root."""


def make_scratch_dir(base: Path, *, project_root: Path = REPO, prefix: str = "", name_chars: int = 8) -> Path:
    """Create `<base>/<prefix><name_chars random characters>` and return its absolute path.

    The base (and missing parents) is created when absent, only after it was found inside `project_root`.
    `name_chars` is a parameter because path length matters on Windows: a fixture that builds deep key paths wants a short name."""
    if name_chars < 1:
        raise ScratchRefused(f"name_chars must be at least 1, got {name_chars}")
    if not prefix.isprintable() or any(sep in prefix for sep in ("/", "\\", ":")) or prefix in (".", ".."):
        raise ScratchRefused(f"prefix is not a plain file-name part: {prefix!r}")
    root = project_root.resolve(strict=True)
    resolved = base.resolve()
    if not resolved.is_relative_to(root):
        raise ScratchRefused(f"scratch base {resolved} is outside the project root {root}")
    resolved.mkdir(parents=True, exist_ok=True)
    for _ in range(MAX_ATTEMPTS):
        candidate = resolved / (prefix + "".join(secrets.choice(_ALPHABET) for _ in range(name_chars)))
        try:
            candidate.mkdir()  # default mode: the directory inherits the ACL of its parent on Windows
        except FileExistsError:
            continue
        return candidate
    raise ScratchRefused(f"no free name below {resolved} after {MAX_ATTEMPTS} attempts")


@contextlib.contextmanager
def scratch_dir(
    base: Path, *, project_root: Path = REPO, prefix: str = "", name_chars: int = 8
) -> Iterator[Path]:
    """`make_scratch_dir`, removed with its content at exit (best effort: a held file does not mask the test's own error)."""
    path = make_scratch_dir(base, project_root=project_root, prefix=prefix, name_chars=name_chars)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)
