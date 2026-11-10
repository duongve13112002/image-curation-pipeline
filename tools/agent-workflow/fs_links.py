"""One answer to "is this path a link or a junction", identical on Python 3.11 and 3.12 and on both systems.

`os.path.isjunction` and `Path.is_junction` exist only from Python 3.12 (the supported floor is 3.11), and
`Path.is_symlink` does not see a Windows junction. The answer is read from `lstat`, which never follows the link, and
has the meaning of the two calls it replaces (`Path.is_symlink() or os.path.isjunction()`):

- a symbolic link, from the mode (`S_ISLNK`; a Windows directory or file symlink, a POSIX symlink, broken or not);
- a junction, from the reparse tag (`IO_REPARSE_TAG_MOUNT_POINT`, as `ntpath.isjunction` of Python 3.12 tests it).

A reparse point that is neither (a cloud-sync placeholder, a deduplicated file) is an ordinary entry: it has the
reparse attribute but another tag. Errors follow `Path.is_symlink`: a missing entry (and a NUL in the path) is "not a
link", any other error (a permission or I/O error) propagates so a guard can refuse instead of assuming safety.

Stdlib only, so a tool running as `python -B -I` can load it by file path (see `sibling()` in `cli_worker.py`).
`codex_hooks.py` is trust-pinned and keeps a verbatim copy of `link_kind` and `is_link`; `tests/test_fs_links.py`
holds the two equal.
"""

from __future__ import annotations

import errno
import os
import stat
from typing import Any

# The errors `pathlib` (3.12, `_ignore_error`) reads as "no such entry"; Windows: drive not ready, invalid name,
# a link that cannot be resolved.
MISSING_ERRNOS = (errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP)
MISSING_WINERRORS = (21, 123, 1921)
# artifact-bound: the Windows reparse tag of a junction (`stat.IO_REPARSE_TAG_MOUNT_POINT`, source-verified in the
# installed 3.12 `_stat`); the literal covers a build without the constant.
MOUNT_POINT_TAG = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)


def link_kind(info: Any) -> str | None:
    """`"symlink"`, `"junction"` or None for an `lstat` result (any object with the same attributes)."""
    if stat.S_ISLNK(info.st_mode):
        return "symlink"
    if not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return None
    tag = getattr(info, "st_reparse_tag", None)
    if tag is None:
        # The interpreter does not report the tag, so a junction cannot be told from another reparse point:
        # the stricter reading, a link (callers remove such an entry with `remove_link`, never a bare `rmdir`).
        return "junction"
    return "junction" if tag == MOUNT_POINT_TAG else None


def is_link(path: str | os.PathLike[str]) -> bool:
    """True for a symbolic link or a junction (never followed); False for anything else or a missing entry."""
    try:
        info = os.lstat(path)
    except OSError as exc:
        if getattr(exc, "errno", None) in MISSING_ERRNOS or (
            getattr(exc, "winerror", None) in MISSING_WINERRORS
        ):
            return False
        raise
    except ValueError:  # an embedded NUL character
        return False
    return link_kind(info) is not None


def remove_link(path: str | os.PathLike[str]) -> None:
    """Remove the entry itself, never what it points to: `rmdir` for a junction (its `lstat` mode is a directory),
    `unlink` for a symbolic link and for any non-directory entry (`rmdir` on a file always fails)."""
    if stat.S_ISDIR(os.lstat(path).st_mode):
        os.rmdir(path)
    else:
        os.unlink(path)
