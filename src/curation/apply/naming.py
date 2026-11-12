"""Tag and file names made safe as one path component on every supported file system (T-013b).

The rules are the file systems' own, not content rules: Windows refuses `<>:"/\\|?*` and the control characters 1 to 31
in a name, drops a trailing dot or space, and reserves the device names (CON, PRN, AUX, NUL, COM1 to COM9, LPT1 to LPT9
and their superscript-digit forms) whatever the extension; `/` is the POSIX separator and NUL ends a C string.
NTFS allows 255 UTF-16 code units per name and ext4 255 bytes. One mapping is used on every platform so a plan is the
same on Linux and on Windows. Collisions are compared with `str.casefold` on every platform, which refuses more than
a case-sensitive file system needs and never fewer than NTFS needs.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass

# protocol-bound: characters Windows refuses in a file name (and `/`, the POSIX separator)
INVALID_CHARS = frozenset('<>:"/\\|?*')
# protocol-bound: Windows device names, reserved with any extension and any case
DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {
        f"{p}{d}"
        for p in ("COM", "LPT")
        for d in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "¹", "²", "³")
    }
)
# protocol-bound: longest name, in UTF-16 code units (NTFS) and in UTF-8 bytes (ext4)
MAX_NAME_UNITS = 255


@dataclass(frozen=True, slots=True)
class SafeName:
    original: str
    name: str  # the safe component; equal to `original` when nothing was replaced
    problem: str | None  # set when no safe name exists (too long); `name` is then meaningless

    @property
    def replaced(self) -> bool:
        return self.name != self.original


def _bad_char(c: str) -> bool:
    return c in INVALID_CHARS or ord(c) < 32


def _too_long(name: str) -> bool:
    return len(name.encode("utf-16-le")) // 2 > MAX_NAME_UNITS or len(name.encode("utf-8")) > MAX_NAME_UNITS


def is_safe_replacement(text: str) -> bool:
    """A replacement keeps every mapped name safe: non-empty, no refused character, no trailing dot or space."""
    return bool(text) and not any(_bad_char(c) for c in text) and text[-1] not in ". "


def safe_name(original: str, replacement: str) -> SafeName:
    """Map `original` to a safe component; `replacement` must satisfy `is_safe_replacement`."""
    if not is_safe_replacement(replacement):
        raise ValueError(f"unsafe replacement {replacement!r}")
    out = "".join(replacement if _bad_char(c) else c for c in original)
    stripped = out.rstrip(". ")
    out = stripped + replacement * (len(out) - len(stripped))  # each trailing dot or space is one replacement
    base, dot, rest = out.partition(".")
    if base.rstrip(" ").upper() in DEVICE_NAMES:
        out = base + replacement + dot + rest
    if not out:
        return SafeName(original, out, "the name is empty")
    if _too_long(out):
        return SafeName(original, out, f"longer than {MAX_NAME_UNITS} UTF-16 units or UTF-8 bytes")
    return SafeName(original, out, None)


def collision_key(name: str) -> str:
    return name.casefold()


def with_suffix(name: str, suffix: str) -> str:
    """`stem~suffix.ext` (the extension is the last dot-part, as `posixpath.splitext` defines it)."""
    stem, ext = posixpath.splitext(name)
    return f"{stem}~{suffix}{ext}"


def too_long(name: str) -> bool:
    return _too_long(name)
