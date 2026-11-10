"""One answer to "is this path a link or a junction", identical on Python 3.11 and 3.12 and on both systems.

`os.path.isjunction` and `Path.is_junction` exist only from Python 3.12 (the supported floor is 3.11), and
`Path.is_symlink` does not see a Windows junction. The answer is read from `lstat`, which never follows the
link: a POSIX or Windows symbolic link, or any Windows reparse point (a junction is one). Stdlib only, so a
tool running as `python -B -I` can load it by file path (see `sibling()` in `cli_worker.py`).
"""

from __future__ import annotations

import os
import stat


def is_link(path: str | os.PathLike[str]) -> bool:
    """True for a symbolic link, a junction or any other reparse point; False when absent or unreadable."""
    try:
        info = os.lstat(path)
    except (OSError, ValueError):  # ValueError: an embedded NUL character
        return False
    # `st_file_attributes` exists on Windows only; on POSIX the S_ISLNK bit is the whole answer.
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )
