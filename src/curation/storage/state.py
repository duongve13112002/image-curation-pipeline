"""The stage state file: the one commit record of a shard (contracts/README.md, commit protocol).

`data_root/registry/state/<stage>/<shard>.json` is written last, after every data file. It lists each file with
its size and sha256; a reader and the resume check trust only listed files. The parser is strict: unknown keys,
duplicate keys, non-finite numbers, wrong types and keys outside the shard's attempt directory are refused.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .errors import StateFileError, StorageKeyError
from .keys import ATTEMPT_ID, REGISTRY, check_case_collisions, validate_component, validate_key

SCHEMA = "storage_state.v1"
# v2 is v1 plus `hash_parts` (T-ADOPTSTALE, decision 265): named component hashes of the stage hash. A writer that gives
# no parts still writes v1 bytes, so every stage that does not take part writes what it always wrote.
SCHEMA_V2 = "storage_state.v2"
SCHEMAS = (SCHEMA, SCHEMA_V2)
STATUS_COMPLETE = "complete"
CHECKSUM_ALGO = "sha256"
# A state file lists the files of one shard; this bounds the parser, not a deployment choice (parser limit).
MAX_STATE_BYTES = 16 * 1024 * 1024
_SHA256 = re.compile(r"[0-9a-f]{64}")
_FIELDS = frozenset(
    {"schema", "stage", "shard", "stage_hash", "input_digest", "attempt_id", "status", "created_at", "files"}
)
_FIELDS_V2 = _FIELDS | {"hash_parts"}
_FILE_FIELDS = frozenset({"key", "size", "checksum"})
# a component name such as `config` or `format.paths.thumb_color`; a hash is `sha256:` and 64 hex digits
_PART_NAME = re.compile(r"[a-z][a-z0-9_]*(\.[A-Za-z0-9_]+)*")
_PART_HASH = re.compile(r"sha256:[0-9a-f]{64}")
# a state names a handful of components; this bounds the parser, not a deployment choice (parser limit)
MAX_HASH_PARTS = 64


@dataclass(frozen=True, slots=True)
class FileEntry:
    key: str
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class ShardState:
    stage: str
    shard: str
    stage_hash: str
    input_digest: str
    attempt_id: str
    created_at: str
    files: tuple[FileEntry, ...]
    status: str = STATUS_COMPLETE
    # (component name, `sha256:` hash) sorted by name; None for a v1 state and for a stage that gives no parts
    hash_parts: tuple[tuple[str, str], ...] | None = None

    def parts(self) -> dict[str, str] | None:
        return None if self.hash_parts is None else dict(self.hash_parts)

    def entry(self, key: str) -> FileEntry | None:
        return next((f for f in self.files if f.key == key), None)


def state_key(stage: str, shard: str) -> str:
    """`registry/state/<stage>/<shard>.json`."""
    validate_component(stage, what="stage name")
    validate_component(shard, what="shard id")
    return f"{REGISTRY}/state/{stage}/{shard}.json"


def dumps(state: ShardState) -> bytes:
    """Canonical bytes: sorted keys, no spaces, UTF-8; files sorted by key."""
    doc: dict[str, Any] = {
        "schema": SCHEMA if state.hash_parts is None else SCHEMA_V2,
        "stage": state.stage,
        "shard": state.shard,
        "stage_hash": state.stage_hash,
        "input_digest": state.input_digest,
        "attempt_id": state.attempt_id,
        "status": state.status,
        "created_at": state.created_at,
        "files": [
            {"key": f.key, "size": f.size, "checksum": {"algo": CHECKSUM_ALGO, "hex": f.sha256}}
            for f in sorted(state.files, key=lambda f: f.key)
        ],
    }
    if state.hash_parts is not None:
        doc["hash_parts"] = dict(state.hash_parts)
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise StateFileError(f"duplicate key {key!r} in the state file")
        out[key] = value
    return out


def _reject_constant(name: str) -> Any:
    raise StateFileError(f"non-finite number {name} in the state file")


def _text(doc: dict[str, Any], name: str) -> str:
    value = doc.get(name)
    if not isinstance(value, str) or not value:
        raise StateFileError(f"state field {name!r} must be a non-empty string")
    return value


def parse_state(data: bytes) -> ShardState:
    """Parse and validate state-file bytes; raise `StateFileError` on any deviation."""
    if len(data) > MAX_STATE_BYTES:
        raise StateFileError(f"the state file is larger than {MAX_STATE_BYTES} bytes")
    try:
        doc = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_reject_constant)
    except StateFileError:
        raise
    except (ValueError, RecursionError) as exc:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        raise StateFileError(f"the state file is not valid JSON text ({type(exc).__name__})") from None
    if not isinstance(doc, dict):
        raise StateFileError("the state file must be a JSON object")
    schema = doc.get("schema")
    if schema not in SCHEMAS:
        raise StateFileError(f"unknown state schema {schema!r}")
    fields = _FIELDS if schema == SCHEMA else _FIELDS_V2
    if set(doc) != fields:
        missing, extra = sorted(fields - set(doc)), sorted(set(doc) - fields)
        raise StateFileError(f"state fields differ from the schema (missing {missing}, unexpected {extra})")
    if doc["status"] != STATUS_COMPLETE:
        raise StateFileError(f"state status must be {STATUS_COMPLETE!r}, got {doc['status']!r}")
    try:
        stage = validate_component(_text(doc, "stage"), what="stage name")
        shard = validate_component(_text(doc, "shard"), what="shard id")
    except StorageKeyError as exc:
        raise StateFileError(str(exc)) from None
    attempt = _text(doc, "attempt_id")
    if not ATTEMPT_ID.fullmatch(attempt):
        raise StateFileError("attempt_id must be 32 lowercase hex digits")
    created = _text(doc, "created_at")
    try:
        datetime.fromisoformat(created)
    except ValueError:
        raise StateFileError(f"created_at {created!r} is not an ISO 8601 time") from None
    raw_files = doc["files"]
    if not isinstance(raw_files, list):
        raise StateFileError("state field 'files' must be a list")
    files: list[FileEntry] = []
    for raw in raw_files:
        files.append(_file_entry(raw, attempt))
    keys = [f.key for f in files]
    if len(set(keys)) != len(keys):
        raise StateFileError("the state file lists one key twice")
    try:
        check_case_collisions(keys)
    except StorageKeyError as exc:
        raise StateFileError(str(exc)) from None
    return ShardState(
        stage=stage,
        shard=shard,
        stage_hash=_text(doc, "stage_hash"),
        input_digest=_text(doc, "input_digest"),
        attempt_id=attempt,
        created_at=created,
        files=tuple(files),
        hash_parts=_hash_parts(doc["hash_parts"]) if schema == SCHEMA_V2 else None,
    )


def check_hash_parts(parts: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    """Validate component names and hashes; return them sorted by name, or raise `StateFileError`."""
    if not parts or len(parts) > MAX_HASH_PARTS:
        raise StateFileError(f"hash_parts must hold 1 to {MAX_HASH_PARTS} components")
    out: list[tuple[str, str]] = []
    for name, value in parts.items():
        if not isinstance(name, str) or not _PART_NAME.fullmatch(name):
            raise StateFileError(f"hash_parts component name {name!r} is not valid")
        if not isinstance(value, str) or not _PART_HASH.fullmatch(value):
            raise StateFileError(
                f"hash_parts component {name!r} must be `sha256:` and 64 lowercase hex digits"
            )
        out.append((name, value))
    return tuple(sorted(out))


def _hash_parts(raw: Any) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw, dict):
        raise StateFileError("state field 'hash_parts' must be an object")
    return check_hash_parts(raw)


def _file_entry(raw: Any, attempt: str) -> FileEntry:
    if not isinstance(raw, dict) or set(raw) != _FILE_FIELDS:
        raise StateFileError(f"a file entry must have exactly the fields {sorted(_FILE_FIELDS)}")
    key, size, checksum = raw["key"], raw["size"], raw["checksum"]
    if not isinstance(key, str):
        raise StateFileError("a file key must be a string")
    try:
        validate_key(key)
    except StorageKeyError as exc:
        raise StateFileError(str(exc)) from None
    parts = key.split("/")
    if parts[0] == REGISTRY or attempt not in parts[:-1]:
        raise StateFileError(f"file key {key!r} is not inside the attempt directory {attempt}")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise StateFileError(f"size of {key!r} must be a non-negative integer")
    if not isinstance(checksum, dict) or set(checksum) != {"algo", "hex"}:
        raise StateFileError(f"checksum of {key!r} must be an object with algo and hex")
    if checksum["algo"] != CHECKSUM_ALGO:
        raise StateFileError(
            f"checksum algorithm of {key!r} must be {CHECKSUM_ALGO!r}, got {checksum['algo']!r}"
        )
    hex_ = checksum["hex"]
    if not isinstance(hex_, str) or not _SHA256.fullmatch(hex_):
        raise StateFileError(f"checksum of {key!r} must be 64 lowercase hex digits")
    return FileEntry(key=key, size=size, sha256=hex_)
