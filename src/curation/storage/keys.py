"""Storage keys: validation that is identical on every platform, locations, local-path mapping, shard ids.

A key is `/`-separated, relative to the backend root. The same rules apply on Linux and Windows so that data
written on one machine is readable on the other (AGENTS.md section 4). Original `relative_path` values of images
are never used as keys: a stage derives a shard id with `shard_id_for`.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from .. import fspath
from .errors import StorageKeyError

# Limits, each from the platform that sets it (class protocol-bound / artifact-bound in the Configuration audit):
MAX_KEY_BYTES = 1024  # S3 key limit (N059 family; AWS object key naming rules)
MAX_COMPONENT_BYTES = 255  # common file-name limit of NTFS, ext4 and the like
WINDOWS_MAX_PATH_CHARS = 259  # MAX_PATH (260) minus the terminating NUL; long-path support is not assumed
# Names that Windows treats as devices, with or without an extension (CON.txt is still CON).
_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
)
_FORBIDDEN_CHARS = re.compile(r'[\x00-\x1f\x7f\\:<>"|?*]')
_URI = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*)://(.*)", re.DOTALL)
ATTEMPT_ID = re.compile(r"[0-9a-f]{32}")
# Reserved head of the key space: state files, probes and run records live under it.
REGISTRY = "registry"
SHARDS = "shards"  # shard attempts and committed results
# Top-level names the layer owns (state files, probes, run records, shard attempts): stage code never deletes them.
OWNED_ROOTS = frozenset({REGISTRY, SHARDS})


def is_owned_key(key: str) -> bool:
    """True when the first component of `key` names a folder the layer owns, in any case spelling.

    Compared with `casefold` on every platform: NTFS, APFS and SMB mounts resolve `Registry` and `SHARDS` to the
    same folder, and the data root's file system is not known here. On a case-sensitive file system or an object
    store this refuses a harmless key too (a stricter-than-needed refusal, documented in docs/storage-backends.md).
    """
    return key.split("/", 1)[0].casefold() in OWNED_ROOTS


def validate_component(part: str, *, what: str = "key component") -> str:
    """One path segment; returns it unchanged or raises `StorageKeyError`."""
    if not isinstance(part, str) or not part:
        raise StorageKeyError(f"{what} is empty")
    if part in (".", ".."):
        raise StorageKeyError(f"{what} {part!r} is a relative-path segment")
    if "/" in part:
        raise StorageKeyError(f"{what} {part!r} contains '/'")
    if _FORBIDDEN_CHARS.search(part):
        raise StorageKeyError(
            f'{what} {part!r} contains a control character or one of \\ : < > " | ? * (not portable to Windows)'
        )
    if part.endswith((".", " ")):
        raise StorageKeyError(f"{what} {part!r} ends with a dot or a space (Windows drops it)")
    if part.split(".", 1)[0].upper() in _RESERVED:
        raise StorageKeyError(f"{what} {part!r} is a reserved Windows device name")
    if len(part.encode("utf-8", errors="strict")) > MAX_COMPONENT_BYTES:
        raise StorageKeyError(f"{what} {part[:40]!r}... is longer than {MAX_COMPONENT_BYTES} bytes")
    return part


def validate_key(key: str) -> str:
    """A whole key; returns it unchanged or raises `StorageKeyError`."""
    if not isinstance(key, str) or not key:
        raise StorageKeyError("a key must be a non-empty string")
    try:
        encoded = key.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        raise StorageKeyError(f"key {key[:40]!r} is not valid UTF-8 text") from None
    if len(encoded) > MAX_KEY_BYTES:
        raise StorageKeyError(f"key {key[:40]!r}... is longer than {MAX_KEY_BYTES} bytes")
    for part in key.split("/"):
        validate_component(part, what=f"component of key {key[:60]!r}")
    return key


def _input_common(key: str) -> list[str]:
    """What every input key must satisfy on every backend; returns its components.

    This is containment, not portability: a name that is legal on the input backend is accepted. The rules apply
    to reads of an input root only; a write never uses them (the backends call `validate_key` for writes)."""
    if not isinstance(key, str) or not key:
        raise StorageKeyError("a key must be a non-empty string")
    try:
        key.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        raise StorageKeyError(
            f"key {key[:40]!r} is not valid UTF-8 text (a Parquet manifest cannot hold it; a byte-preserving "
            "form is a later design task)"
        ) from None
    if "\x00" in key:
        raise StorageKeyError(f"key {key[:40]!r} contains a NUL character")
    if key.startswith("/"):
        raise StorageKeyError(f"key {key[:40]!r} is absolute")
    parts = key.split("/")
    for part in parts:
        if part == "":
            raise StorageKeyError(
                f"key {key[:60]!r} has an empty component (a leading, doubled or trailing '/')"
            )
        if part in (".", ".."):
            raise StorageKeyError(f"key {key[:60]!r} has the relative-path segment {part!r}")
    return parts


def validate_input_key_object(key: str) -> str:
    """A key of an input root on an object store: any name the store can hold (at most `MAX_KEY_BYTES` bytes)."""
    _input_common(key)
    if len(key.encode("utf-8")) > MAX_KEY_BYTES:
        raise StorageKeyError(f"key {key[:40]!r}... is longer than {MAX_KEY_BYTES} bytes")
    return key


def validate_input_key_posix(key: str, *, windows_rules: bool | None = None) -> str:
    """A key of a local input root. On Linux every name the operating system can hold is accepted. On Windows
    (`windows_rules` None means "this platform is Windows") the portability rules of `validate_component` stay,
    because Windows would open another file or a device under such a name (`a:b` is an alternate data stream of
    `a`, `a.` is `a`, `CON` is a device) and each refusal names its reason."""
    parts = _input_common(key)
    if (os.name == "nt") if windows_rules is None else windows_rules:
        for part in parts:
            validate_component(part, what=f"component of input key {key[:60]!r} (this platform is Windows)")
    return key


def join_key(*parts: str) -> str:
    return validate_key("/".join(parts))


def validate_prefix(prefix: str) -> str:
    """A listing prefix: a key that may be empty (the whole root)."""
    return "" if prefix == "" else validate_key(prefix)


def check_case_collisions(keys: Iterable[str]) -> None:
    """Refuse two keys that differ only by case: they are one file on Windows and macOS."""
    seen: dict[str, str] = {}
    for key in keys:
        folded = key.casefold()
        if folded in seen and seen[folded] != key:
            raise StorageKeyError(f"keys {seen[folded]!r} and {key!r} differ only by case")
        seen[folded] = key


def shard_id_for(*parts: str) -> str:
    """A storable, deterministic shard id from the parts that identify a shard (for example the source id, the
    first relative path and the count). Length-prefixed so that ('a','bc') and ('ab','c') differ."""
    h = hashlib.sha256()
    for part in parts:
        raw = part.encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return h.hexdigest()[:32]


@dataclass(frozen=True, slots=True)
class Location:
    """A configured location: a filesystem path or `scheme://bucket[/prefix]`."""

    kind: str  # "path" or "uri"
    path: str = ""
    scheme: str = ""
    bucket: str = ""
    prefix: str = ""


def parse_location(
    text: str,
    *,
    schemes: tuple[str, ...] = ("s3",),
    prefix_check: Callable[[str], str] = validate_key,
) -> Location:
    """Split a location. A URI needs a registered scheme and a non-empty bucket; anything else is a path. The
    prefix of a URI is checked with `prefix_check` (an input root passes the input rule)."""
    m = _URI.fullmatch(text)
    if m is None:
        if not text.strip():
            raise StorageKeyError("a location must not be empty")
        return Location(kind="path", path=text)
    scheme, rest = m.group(1), m.group(2)
    if scheme not in schemes:
        raise StorageKeyError(f"scheme {scheme!r} is not registered (expected one of {', '.join(schemes)})")
    bucket, _, prefix = rest.partition("/")
    prefix = prefix.strip("/")
    if not bucket:
        raise StorageKeyError(f"location {text!r} names no bucket after the scheme")
    if prefix:
        prefix_check(prefix)
    return Location(kind="uri", scheme=scheme, bucket=bucket, prefix=prefix)


def check_windows_length(path_text: str, reserve: int, key: str) -> None:
    """Refuse a path that Windows without long-path support cannot open (applied on Windows only)."""
    if len(path_text) + reserve > WINDOWS_MAX_PATH_CHARS:
        raise StorageKeyError(
            f"the path for key {key[:60]!r} is {len(path_text) + reserve} characters, over the Windows limit "
            f"of {WINDOWS_MAX_PATH_CHARS}; use a shorter data_root or shorter names"
        )


def local_path(root: Path, key: str, *, reserve: int = 0, check: Callable[[str], str] = validate_key) -> Path:
    """The file a key maps to under `root`, links resolved and containment checked.

    `reserve` is the length of a suffix the caller will add (a temporary name); it counts toward the Windows
    path limit so that the temporary file is refused up front, not halfway through a commit. `check` is the key
    rule: the strict `validate_key`, or the input rule of a read-only input root (`validate_input_key_posix`);
    the containment test after link resolution is the same for both.
    """
    check(key)
    path = root.joinpath(*key.split("/"))
    resolved = fspath.resolve(path)  # one plain form on both sides: a sibling may create the parent now
    if not fspath.is_under(resolved, fspath.resolve(root)):
        raise StorageKeyError(f"key {key!r} resolves (links included) outside the storage root")
    if os.name == "nt":
        check_windows_length(str(resolved), reserve, key)
    return path
