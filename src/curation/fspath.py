"""Path resolution and containment for every check that compares a resolved path (storage and profile).

Why one module: on Windows `ntpath.realpath` returns the extended-length form `\\\\?\\D:\\x` or the plain form
`D:\\x` depending on what the file system looks like at two moments inside one call (Python 3.12 asks the
operating system twice and keeps the prefix when the answers differ). For a path whose parent does not exist yet,
another process creating that parent at the same moment is enough to flip the form. A containment test that
compares one form with the other then refuses a legal path. Every site therefore resolves with `resolve` and
compares with `is_under` / `is_nested`, which remove the prefix on both sides; a link that leaves the root is still
refused because the comparison is between resolved locations, not names.

The three helpers compare locations only; they never create, follow beyond `Path.resolve`, or write anything.
"""

from __future__ import annotations

import os
from pathlib import Path

EXTENDED_PREFIX = "\\\\?\\"  # the extended-length (`\\?\`) prefix of a Windows path
EXTENDED_UNC_PREFIX = (
    "\\\\?\\UNC\\"  # its form for a network share, which plain paths write as `\\server\share`
)


def strip_extended_prefix(text: str) -> str:
    """The plain form of a drive-letter or UNC path written with the extended-length prefix.

    Other `\\\\?\\` forms (a volume GUID, a device) have no plain equivalent and stay as they are."""
    if text.startswith(EXTENDED_UNC_PREFIX):
        return "\\\\" + text[len(EXTENDED_UNC_PREFIX) :]
    if text.startswith(EXTENDED_PREFIX) and len(text) >= 6 and text[5] == ":" and text[4].isalpha():
        return text[len(EXTENDED_PREFIX) :]
    return text


def plain(path: Path) -> Path:
    """`path` without the extended-length prefix (Windows only; other systems return it unchanged)."""
    return Path(strip_extended_prefix(str(path))) if os.name == "nt" else path


def resolve(path: Path) -> Path:
    """`Path.resolve(strict=False)` in its plain form: links resolved, a missing tail kept, no prefix."""
    return plain(path.resolve(strict=False))


def _key(path: Path) -> Path:
    return Path(os.path.normcase(str(plain(path))))


def is_under(child: Path, parent: Path) -> bool:
    """True when `child` is `parent` or lies below it; both sides in plain form, case as the platform sees it."""
    c, p = _key(child), _key(parent)
    return c == p or p in c.parents


def is_nested(a: Path, b: Path) -> bool:
    """True when one of the two locations is the other or lies below the other."""
    return is_under(a, b) or is_under(b, a)
