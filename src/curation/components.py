"""The one rule for a single path segment that must be a legal name on every supported platform (storage keys, run ids).

A leaf module: it imports nothing from this package, so `curation.storage` and `curation.profile` can both use it without
an import cycle. `storage.keys.validate_component` raises `StorageKeyError` from `component_problem`; the command line
refuses a run id with the same function at argument time, so an id the command accepts is never refused by the storage layer.
"""

from __future__ import annotations

import re

MAX_COMPONENT_BYTES = 255  # artifact-bound: common file-name limit of NTFS, ext4 and the like
# Names that Windows treats as devices, with or without an extension (CON.txt is still CON).
_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
)
_FORBIDDEN_CHARS = re.compile(r'[\x00-\x1f\x7f\\:<>"|?*]')


def component_problem(part: object, *, what: str = "key component") -> str | None:
    """Why `part` is not one portable path segment, else None."""
    if not isinstance(part, str) or not part:
        return f"{what} is empty"
    if part in (".", ".."):
        return f"{what} {part!r} is a relative-path segment"
    if "/" in part:
        return f"{what} {part!r} contains '/'"
    if _FORBIDDEN_CHARS.search(part):
        return f'{what} {part!r} contains a control character or one of \\ : < > " | ? * (not portable to Windows)'
    if part.endswith((".", " ")):
        return f"{what} {part!r} ends with a dot or a space (Windows drops it)"
    if part.split(".", 1)[0].upper() in _RESERVED:
        return f"{what} {part!r} is a reserved Windows device name"
    try:
        size = len(part.encode("utf-8", errors="strict"))
    except UnicodeEncodeError:
        return f"{what} {part[:40]!r} is not valid UTF-8 text"
    if size > MAX_COMPONENT_BYTES:
        return f"{what} {part[:40]!r}... is longer than {MAX_COMPONENT_BYTES} bytes"
    return None
