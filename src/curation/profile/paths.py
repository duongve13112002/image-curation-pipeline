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
from collections.abc import Sequence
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


def against_cwd(path: Path) -> Path:
    """A command-line path argument as the user typed it: a relative path is read against the current directory (as
    docs/run-guide.md says), never against `--project-root` (which `load_profile` would otherwise do)."""
    return path if path.is_absolute() else Path.cwd() / path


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


def source_root_conflicts(root: Path, sources: Sequence[tuple[object, object]]) -> list[tuple[int, str]]:
    """Every pair of input sources whose `root`s overlap (T-ROOTOVERLAP, decision 284): equal, or one inside the other,
    compared after resolving links (`locations_overlap`: case-normalized where the file system folds case; URIs by scheme
    and whole path segments). Files under both roots would be listed once per source. `sources` are (id, root) in profile
    order, folder-mode and free-style alike; an entry whose id or root is not a non-empty text (a sentinel, a failed
    value) is skipped. Returns (index of the later source of the pair, message naming both ids and both roots as
    configured), each pair once. The profile rule `source_roots_disjoint` and the S0 check both call this function."""
    named = [
        (n, sid, r)
        for n, (sid, r) in enumerate(sources)
        if isinstance(sid, str) and sid and isinstance(r, str) and r
    ]
    out: list[tuple[int, str]] = []
    for i, (_, first_id, first_root) in enumerate(named):
        for n, second_id, second_root in named[i + 1 :]:
            if locations_overlap(root, first_root, second_root):
                out.append(
                    (
                        n,
                        f"input.sources[{second_id}].root ({second_root}) overlaps input.sources[{first_id}].root "
                        f"({first_root}): the roots are equal or one lies inside the other, so the same files would be "
                        "listed once per source; give each source its own folder",
                    )
                )
    return out


def source_data_root_conflicts(
    root: Path, sources: Sequence[tuple[object, object]], data_root: object
) -> list[tuple[int, str]]:
    """Every input source whose `root` overlaps `storage.data_root` (T-P3SRC P3-01): equal, one inside the other, or a source
    root that contains the working data. The listing walks a source root, so pipeline output (thumbnails, tables,
    manifests) under it could be listed as input images; input roots are read only and the data root is written. Same
    comparison as `source_root_conflicts` (`locations_overlap`: links resolved, URIs by scheme and whole path segments,
    a path and a URI never overlap, decisions 56 and 366). `sources` are (id, root) in profile order; an entry whose id or
    root is not a non-empty text, or a `data_root` that is not (a sentinel, a failed value), is skipped. Returns (index of
    the source, message naming the source id, both locations as configured)."""
    if not isinstance(data_root, str) or not data_root:
        return []
    return [
        (
            n,
            f"input.sources[{sid}].root ({r}) overlaps storage.data_root ({data_root}): the data root holds the "
            "pipeline's own output and is written, a source root is read-only input, so output could be listed "
            "as input images; give them separate folders",
        )
        for n, (sid, r) in enumerate(sources)
        if isinstance(sid, str) and sid and isinstance(r, str) and r and locations_overlap(root, r, data_root)
    ]


def info_root_conflicts(
    root: Path,
    sources: Sequence[tuple[str, object, object]],
    data_root: object,
) -> list[tuple[str, str]]:
    """Every overlap of an info tree with a place it must stay apart from (T-REFINFO B2, QA item): any source's `root`
    (its own and the others': a source that lists another's info tree would turn its reference images into image rows),
    any other source's `info_root`, and the data root. `sources` are (label, root, info_root) with the label the key path
    of the source (`input.sources[0]` or `input.sources[crawl]`); a non-text or empty location is skipped (a sentinel or
    a free-style source without a root). Returns (label of the info tree's source, message naming both sources and both
    paths), each pair once; comparison after resolving links (`locations_overlap`)."""
    named = [
        (label, r if isinstance(r, str) and r else None, i if isinstance(i, str) and i else None)
        for label, r, i in sources
    ]
    out: list[tuple[str, str]] = []

    def clash(label: str, info: str, what: str, other: str) -> None:
        if locations_overlap(root, info, other):
            out.append(
                (
                    label,
                    f"{label}.info_root ({info}) overlaps {what} ({other}): an info tree is a separate read-only "
                    "folder, never inside or around any source's images, another info tree or the working data",
                )
            )

    for n, (label, _, info) in enumerate(named):
        if info is None:
            continue
        for other_label, other_root, _ in named:
            if other_root is not None:
                clash(label, info, f"{other_label}.root", other_root)
        for other_label, _, other_info in named[n + 1 :]:
            if other_info is not None:
                clash(label, info, f"{other_label}.info_root", other_info)
        if isinstance(data_root, str) and data_root:
            clash(label, info, "storage.data_root", data_root)
    return out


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
