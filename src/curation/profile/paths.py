"""Path and location checks for configured paths (AGENTS.md section 6, decision 56, decision 59).

Rules, shared by Windows and Linux (nothing here depends on the current directory: the project root is always
an argument):

* a relative path is written with `/`; a backslash in a relative path is refused on every platform (it would
  be a separator on Windows and part of a file name on Linux); `..` is refused (also with `\\`, to be strict);
* a relative path is joined to the project root; after resolving links the result must stay under the root
  (a link that leaves the project is refused);
* an absolute path is allowed only where the profile may point anywhere (`data_path`, `location_*`), and an
  absolute path of another operating system is refused;
* a credential path is only ever examined as text plus the resolved directory part: the file itself is never
  opened, stat-ed, listed or read, and its existence is not checked.
"""

from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

_SEPARATORS = re.compile(r"[\\/]+")
_URI = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*)://(.*)", re.DOTALL)
SECRETS_DIR = ".secrets"  # protocol-bound: AGENTS.md section 6 and .secrets/README.md


def schema_dir(root: Path) -> Path:
    """Where the JSON Schema files of the contracts live (contracts/README.md#schemas)."""
    return root / "contracts" / "schemas"


def segments(text: str) -> list[str]:
    return [s for s in _SEPARATORS.split(text) if s not in ("", ".")]


def has_parent_segment(text: str) -> bool:
    return ".." in segments(text)


def looks_absolute(text: str) -> bool:
    win = PureWindowsPath(text)
    return PurePosixPath(text).is_absolute() or win.is_absolute() or bool(win.root) or bool(win.drive)


def uri_parts(text: str) -> tuple[str, str] | None:
    """(scheme, rest) when the text is written as `scheme://rest`, else None."""
    m = _URI.fullmatch(text)
    return (m.group(1), m.group(2)) if m else None


def _norm(path: Path) -> Path:
    return Path(os.path.normcase(str(path)))


def is_under(child: Path, parent: Path) -> bool:
    c, p = _norm(child), _norm(parent)
    return c == p or p in c.parents


def resolve_location(root: Path, text: str) -> Path:
    """The absolute location of a configured path: relative to the project root, links resolved."""
    p = Path(text)
    return (p if p.is_absolute() else root / p).resolve(strict=False)


def _foreign_absolute(text: str) -> str | None:
    if looks_absolute(text) and not Path(text).is_absolute():
        return f"{text!r} is an absolute path of another operating system (or a drive-less rooted path)"
    return None


def _backslash(text: str) -> str | None:
    """A relative path is written with `/` on every platform: `\\` is one file name on Linux and a separator on
    Windows, so the same text would name two places. Absolute paths are native and are not examined here."""
    if "\\" in text and not looks_absolute(text):
        return (
            f"{text!r} is a relative path with a backslash; write relative paths with '/' on every platform"
        )
    return None


def check_relative(root: Path, text: str) -> str | None:
    """A relative path under the project (links resolved)."""
    if looks_absolute(text):
        return f"{text!r} must be a relative path"
    if has_parent_segment(text):
        return f"{text!r} must not contain a '..' segment"
    if (message := _backslash(text)) is not None:
        return message
    if not is_under(resolve_location(root, text), root.resolve()):
        return f"{text!r} resolves (links included) to a location outside the project root"
    return None


def check_parent_profile(text: str) -> str | None:
    """`extends` / `overlay_of`: relative to the naming file (`..` allowed), never a backslash, contained later."""
    return _backslash(text)


def check_project_dir(root: Path, text: str) -> str | None:
    """A directory that must lie inside the project (models, gold subset)."""
    foreign = _foreign_absolute(text)
    if foreign:
        return foreign
    if not looks_absolute(text) and has_parent_segment(text):
        return f"{text!r} must not contain a '..' segment"
    if (message := _backslash(text)) is not None:
        return message
    if not is_under(resolve_location(root, text), root.resolve()):
        return f"{text!r} resolves (links included) to a location outside the project root"
    return None


def check_data_path(root: Path, text: str) -> str | None:
    """A writable path: any absolute location is allowed (decision 56); a relative one must stay inside."""
    foreign = _foreign_absolute(text)
    if foreign:
        return foreign
    if looks_absolute(text):
        return None
    if has_parent_segment(text):
        return f"{text!r} must not contain a '..' segment"
    if (message := _backslash(text)) is not None:
        return message
    if not is_under(resolve_location(root, text), root.resolve()):
        return f"{text!r} resolves (links included) to a location outside the project root; use an absolute path to leave it"
    return None


def check_secret_path(root: Path, text: str) -> str | None:
    """A credential file path: under `<root>/.secrets/`, no `..`, the file itself is never touched."""
    if has_parent_segment(text):
        return f"{text!r} must not contain a '..' segment"
    if text.endswith(("/", "\\")) or not segments(text):
        return f"{text!r} does not name a file"
    foreign = _foreign_absolute(text)
    if foreign:
        return foreign
    if (message := _backslash(text)) is not None:
        return message
    secrets = root.resolve() / SECRETS_DIR
    if looks_absolute(text):
        parent = Path(text).parent.resolve(strict=False)  # the directory part only, never the file
        ok = is_under(parent, secrets)
    else:
        segs = segments(text)
        ok = len(segs) >= 2 and os.path.normcase(segs[0]) == os.path.normcase(SECRETS_DIR)
        if ok:
            parent = (root / Path(*segs[:-1])).resolve(strict=False)
            ok = is_under(parent, secrets)
    if not ok:
        return f"{text!r} is not a file under the project's {SECRETS_DIR}/ folder"
    return None
