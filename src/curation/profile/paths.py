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

import ipaddress
import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import urlsplit

from .. import fspath
from ..components import component_problem

_SEPARATORS = re.compile(r"[\\/]+")
_URI = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*)://(.*)", re.DOTALL)
SECRETS_DIR = ".secrets"  # protocol-bound: AGENTS.md section 6 and .secrets/README.md


def schema_dir(root: Path) -> Path:
    """Where the JSON Schema files of the contracts live (contracts/README.md#schemas)."""
    return root / "contracts" / "schemas"


def run_id_problem(run_id: str) -> str | None:
    """Why `run_id` cannot name a run (a folder under `registry/` and `review/`): the message, or None when it can. One rule for the
    command line, the review stages and the storage layer: the character set of a run id, then the portable-name rule of
    `curation.components` that `Storage.open` applies (`a.`, `CON`, `nul.txt` and a 300-byte id fail it too), so an id
    the command accepts is not refused later by a name rule."""
    if not run_id or not all(c.isalnum() or c in "-_." for c in run_id) or run_id.startswith("."):
        return f"run_id {run_id!r} must be letters, digits, '-', '_' or '.' (it names a folder)"
    return component_problem(run_id, what="run_id")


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


def is_under(child: Path, parent: Path) -> bool:
    return fspath.is_under(child, parent)  # one plain form on both sides, see curation.fspath


def resolve_location(root: Path, text: str) -> Path:
    """The absolute location of a configured path: relative to the project root, links resolved."""
    p = Path(text)
    return fspath.resolve(p if p.is_absolute() else root / p)


def locations_overlap(root: Path, a: str, b: str) -> bool:
    """True when two configured locations are the same place or one lies below the other: paths after resolving links
    against the project root (`root`), URIs by scheme and whole path segments; a path and a URI never overlap."""
    ua, ub = uri_parts(a), uri_parts(b)
    if ua is None and ub is None:
        return fspath.is_nested(resolve_location(root, a), resolve_location(root, b))
    if ua is None or ub is None or ua[0] != ub[0]:
        return False
    sa = [s for s in ua[1].split("/") if s]
    sb = [s for s in ub[1].split("/") if s]
    n = min(len(sa), len(sb))
    return sa[:n] == sb[:n]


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
    if not is_under(resolve_location(root, text), fspath.resolve(root)):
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
    if not is_under(resolve_location(root, text), fspath.resolve(root)):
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
    if not is_under(resolve_location(root, text), fspath.resolve(root)):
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
    secrets = fspath.resolve(root) / SECRETS_DIR
    if looks_absolute(text):
        parent = fspath.resolve(Path(text).parent)  # the directory part only, never the file
        ok = is_under(parent, secrets)
    else:
        segs = segments(text)
        ok = len(segs) >= 2 and os.path.normcase(segs[0]) == os.path.normcase(SECRETS_DIR)
        if ok:
            parent = fspath.resolve(root / Path(*segs[:-1]))
            ok = is_under(parent, secrets)
    if not ok:
        return f"{text!r} is not a file under the project's {SECRETS_DIR}/ folder"
    return None


def secret_may_travel(url: str) -> bool:
    """Whether a bearer token may be sent to `url`: only over https, or to a loopback host (a test server on this
    machine, nothing leaves it). A plain-http endpoint elsewhere would send the token in clear text."""
    parts = urlsplit(url)
    if parts.scheme == "https":
        return True
    if parts.scheme != "http":
        return False
    host = parts.hostname or ""
    if host == "localhost":  # protocol-bound: the reserved loopback name (RFC 6761)
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
