"""Reading a provider key and keeping it out of every record.

Only project Python reads a key file, at run time, and hands the text to the HTTP transport (AGENTS.md section 6).
`Secret` has no readable `repr`, `str` or pickle form; `scrub` removes a key from any text or JSON tree before it
is stored, logged or put in an error. The loader (T-005) already validated the profile path as a file under
`.secrets/`; the containment is checked again here after links are resolved, because the file is opened here."""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Any, NoReturn

from curation import fspath

from .errors import CredentialError

SECRETS_DIR = ".secrets"  # protocol-bound: AGENTS.md section 6
MAX_KEY_FILE_BYTES = 65536  # safety-bound: a key file is one short line; a large file is not a key
# safety-bound: the longest piece of provider or server text that may enter an error, a warning or a record. One
# constant for every such place (client, transport, scoring), cut only after the whole text was scrubbed.
ERROR_TEXT_CHARS = 200
REDACTED = "***"


class Secret:
    """A credential in memory. The only way out is `reveal()`, called by the transport when it builds a header."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return f"Secret({REDACTED})"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return REDACTED

    def __reduce__(self) -> NoReturn:
        raise TypeError("a Secret is never pickled or copied to another process")

    def __eq__(self, other: object) -> bool:
        return NotImplemented

    __hash__ = None  # type: ignore[assignment]


def read_key_file(project_root: Path, path_text: str, *, profile_path: str) -> Secret:
    """The key in `<root>/<path_text>`, which must resolve (links included) under `<root>/.secrets/`.

    Errors name `profile_path` and the file name the profile gave, never the content."""
    root = fspath.resolve(Path(project_root))
    secrets = fspath.resolve(root / SECRETS_DIR)
    target = fspath.resolve(root / path_text)
    outside = f"{profile_path}: {path_text!r} does not resolve to a file under {SECRETS_DIR}/"
    if not fspath.is_under(target, secrets):
        raise CredentialError(outside)
    try:
        if not target.is_file():
            raise CredentialError(f"{profile_path}: the key file {path_text!r} does not exist")
        with target.open("rb") as handle:
            # TOCTOU: a link may be swapped between the check above and the open. Resolve again now that the
            # handle exists and require that the same file is still the target and that the handle is that file.
            again = fspath.resolve(root / path_text)
            if again != target or not fspath.is_under(again, secrets):
                raise CredentialError(outside)
            opened = os.fstat(handle.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(opened, os.stat(again)):
                raise CredentialError(outside)
            if opened.st_size > MAX_KEY_FILE_BYTES:
                raise CredentialError(f"{profile_path}: the key file {path_text!r} is too large to be a key")
            raw = handle.read(MAX_KEY_FILE_BYTES + 1)
        if len(raw) > MAX_KEY_FILE_BYTES:
            raise CredentialError(f"{profile_path}: the key file {path_text!r} is too large to be a key")
    except OSError as exc:
        # `exc` can name only the path; the chain is cut so no later formatter can reach a handle or buffer
        raise CredentialError(
            f"{profile_path}: the key file {path_text!r} cannot be read ({type(exc).__name__})"
        ) from None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CredentialError(f"{profile_path}: the key file {path_text!r} is not UTF-8 text") from None
    value = text.strip()
    if not value:
        raise CredentialError(f"{profile_path}: the key file {path_text!r} is empty")
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in value):
        # a control character or a second line would split a header (header injection) or mean the wrong file
        raise CredentialError(f"{profile_path}: the key file {path_text!r} holds more than one line of text")
    return Secret(value)


def scrub(value: Any, secret: Secret | None) -> Any:
    """`value` with every occurrence of the key replaced, in strings, in map keys and in nested containers."""
    if secret is None:
        return value
    needle = secret.reveal()
    if not needle:
        return value
    return _scrub(value, needle)


def redact_cut(text: str, secret: Secret | None, limit: int = ERROR_TEXT_CHARS) -> str:
    """`text` made safe to put in an error, a warning or a record: the WHOLE text is scrubbed first, then cut to
    `limit` characters, then a trailing piece that is the start of the key is dropped (a server may echo only part
    of a key, and a cut made before the scrub could split a key so that it no longer matches: P1-1)."""
    clean = str(scrub(text, secret))[:limit]
    if secret is None:
        return clean
    needle = secret.reveal()
    for size in range(min(len(needle) - 1, len(clean)), 0, -1):
        if clean.endswith(needle[:size]):
            return clean[:-size]
    return clean


def _scrub(value: Any, needle: str) -> Any:
    if isinstance(value, str):
        return value.replace(needle, REDACTED) if needle in value else value
    if isinstance(value, dict):
        return {_scrub(k, needle): _scrub(v, needle) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_scrub(v, needle) for v in value]
    return value
