"""Strict parser and read-only validator for production-provenance v1 manifests (T-022P, R-001/R-004/R-007/R-031)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal

from curation import fspath

from .errors import GroundTruthError
from .plan import GOLD_EXACT, GOLD_PARTIAL, KEEP, REJECT_NO_MATCH, TASK_CONCEPT
from .split import DEV, TEST

Sha256 = str
Outcome = Literal["keep", "reject", "no_match"]
Split = Literal["dev", "test"]
Certainty = Literal["gold_exact", "gold_partial"]

SCHEMA_VERSION = 1  # protocol-bound: v1 manifest contract version
MAX_MANIFEST_BYTES = 16 * 1024 * 1024  # protocol-bound: per-document 16 MiB parser bound
MAX_JSON_DEPTH = 8  # protocol-bound: per-document JSON nesting depth limit
MAX_INT64 = 9223372036854775807  # protocol-bound: signed 64-bit integer upper bound
SHA256_PREFIX = "sha256:"  # protocol-bound: content hash and digest prefix
_HASH_CHUNK_BYTES = 1 << 20  # artifact-bound: 1 MiB streaming read buffer (matches ground_truth/gold.py)

_UTF8_BOM = b"\xef\xbb\xbf"  # protocol-bound: forbidden UTF-8 BOM prefix
_SHA256_RE = re.compile(r"\Asha256:[0-9a-f]{64}\Z")  # protocol-bound
_WHEN_RE = re.compile(
    r"\A([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})Z\Z"
)  # protocol-bound
_URI_PATH_RE = re.compile(r"\A[A-Za-z][A-Za-z0-9+.-]+:/")  # protocol-bound: scheme:// converted by Path

_ROOT_KEYS = frozenset({"schema_version", "source_snapshot", "sampling", "attestation", "items"})
_SOURCE_SNAPSHOT_KEYS = frozenset({"source_id", "snapshot_id"})
_SAMPLING_KEYS = frozenset({"method", "population_count", "sample_count"})
_ATTESTATION_KEYS = frozenset({"who", "when", "statement", "confirmed"})
_ITEM_KEYS = frozenset({"relative_path", "content_sha256", "labeller", "split", "split_group", "labels"})
_LABEL_KEYS = frozenset(
    {
        "task",
        "expected_outcome",
        "forbidden_outcomes",
        "expected_tags",
        "known_present_tags",
        "unknown_tags",
        "label_certainty",
        "annotator",
    }
)
_OUTCOMES = frozenset({KEEP, *REJECT_NO_MATCH})

__all__ = [
    "Certainty",
    "Item",
    "Labels",
    "MAX_INT64",
    "MAX_JSON_DEPTH",
    "MAX_MANIFEST_BYTES",
    "Outcome",
    "ProductionManifest",
    "SCHEMA_VERSION",
    "SHA256_PREFIX",
    "Sha256",
    "Split",
    "ValidatedProductionInputs",
    "parse_manifest",
    "validate_manifests",
]


@dataclass(frozen=True, slots=True)
class Labels:
    task: Literal["concept"]
    expected_outcome: Outcome | None
    forbidden_outcomes: tuple[Outcome, ...]
    expected_tags: tuple[str, ...]
    known_present_tags: tuple[str, ...]
    unknown_tags: tuple[str, ...]
    label_certainty: Certainty
    annotator: str


@dataclass(frozen=True, slots=True)
class Item:
    relative_path: str
    content_sha256: Sha256
    labeller: str
    split: Split
    split_group: str
    labels: Labels


@dataclass(frozen=True, slots=True)
class ProductionManifest:
    schema_version: Literal[1]
    source_id: str
    snapshot_id: str
    sampling_method: str
    population_count: int | None
    sample_count: int
    attestation_who: str
    attestation_when: str
    attestation_statement: str
    attestation_confirmed: Literal[True]
    items: tuple[Item, ...]
    canonical_bytes: bytes
    production_provenance_digest: Sha256


@dataclass(frozen=True, slots=True)
class ValidatedProductionInputs:
    source_id: str
    snapshot_id: str
    source_root: Path
    manifests: tuple[ProductionManifest, ...]
    items: tuple[Item, ...]
    provenance_digests: tuple[Sha256, ...]


class _DuplicateKey(ValueError):
    """A JSON object names one key twice (copied pattern from storage/state.py and review/answer.py)."""


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise _DuplicateKey(key)
        out[key] = value
    return out


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-finite number {name!r} is not allowed in manifest")


def _reject_float(raw: str) -> Any:
    raise ValueError(f"floating-point number {raw!r} is not allowed in manifest")


def _check_json_depth(text: str) -> None:
    """Reject JSON nesting deeper than `MAX_JSON_DEPTH` before `json.loads` can recurse."""
    in_string = False
    escaped = False
    depth = 0
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise GroundTruthError(f"manifest JSON nesting depth exceeds maximum of {MAX_JSON_DEPTH}")
        elif ch in "}]":
            depth -= 1
            if depth < 0:
                raise GroundTruthError("manifest is not valid JSON (unexpected closing bracket)")


def _require_dict(obj: object, where: str, expected_keys: frozenset[str]) -> dict[str, Any]:
    if not isinstance(obj, dict):
        raise GroundTruthError(f"{where} must be a JSON object")
    out: dict[str, Any] = {}
    for key, value in obj.items():
        if not isinstance(key, str):
            raise GroundTruthError(f"{where} keys must be strings")
        out[key] = value
    actual = set(out)
    if actual != expected_keys:
        missing = sorted(expected_keys - actual)
        extra = sorted(actual - expected_keys)
        raise GroundTruthError(f"{where} fields differ from schema (missing {missing}, unexpected {extra})")
    return out


def _require_scalar_str(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise GroundTruthError(f"{where} must be a string")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        raise GroundTruthError(f"{where} contains an unpaired surrogate code point") from None
    if "\x00" in value:
        raise GroundTruthError(f"{where} contains a NUL character")
    return value


def _require_nonempty_str(value: object, where: str) -> str:
    text = _require_scalar_str(value, where)
    if not text.strip():
        raise GroundTruthError(f"{where} must be a nonempty string with non-whitespace characters")
    return text


def _require_int(value: object, where: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise GroundTruthError(f"{where} must be a JSON integer")
    if value < minimum or value > MAX_INT64:
        raise GroundTruthError(f"{where} must be in [{minimum}, {MAX_INT64}]")
    return value


def _require_sha256(value: object, where: str) -> Sha256:
    text = _require_scalar_str(value, where)
    if _SHA256_RE.fullmatch(text) is None:
        raise GroundTruthError(f"{where} must be '{SHA256_PREFIX}<64 lowercase hex>'")
    return text


def _require_when(value: object, where: str) -> str:
    text = _require_scalar_str(value, where)
    match = _WHEN_RE.fullmatch(text)
    if match is None:
        raise GroundTruthError(f"{where} must match YYYY-MM-DDTHH:MM:SSZ")
    year, month, day, hour, minute, second = (int(part) for part in match.groups())
    try:
        datetime(year, month, day, hour, minute, second, tzinfo=UTC)
    except ValueError as exc:
        raise GroundTruthError(f"{where} is not a valid Gregorian UTC timestamp: {exc}") from None
    return text


def _require_relative_path(value: object, where: str) -> str:
    rel = _require_nonempty_str(value, where)
    if "\\" in rel:
        raise GroundTruthError(f"{where} must not contain a backslash")
    win = PureWindowsPath(rel)
    if PurePosixPath(rel).is_absolute() or win.is_absolute() or bool(win.root) or bool(win.drive):
        raise GroundTruthError(f"{where} must be a relative path without drive or UNC prefix")
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise GroundTruthError(f"{where} must not contain empty, '.' or '..' components")
    return rel


def _parse_outcome(value: object, where: str) -> Outcome:
    if isinstance(value, str):
        if value == KEEP:
            return "keep"
        if value == "reject":
            return "reject"
        if value == "no_match":
            return "no_match"
    raise GroundTruthError(f"{where} must be one of {sorted(_OUTCOMES)}")


def _parse_split(value: object, where: str) -> Split:
    if isinstance(value, str):
        if value == DEV:
            return "dev"
        if value == TEST:
            return "test"
    raise GroundTruthError(f"{where} must be {DEV!r} or {TEST!r}")


def _parse_certainty(value: object, where: str) -> Certainty:
    if isinstance(value, str):
        if value == GOLD_EXACT:
            return "gold_exact"
        if value == GOLD_PARTIAL:
            return "gold_partial"
    raise GroundTruthError(f"{where} must be {GOLD_EXACT!r} or {GOLD_PARTIAL!r}")


def _require_unique_str_list(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise GroundTruthError(f"{where} must be a JSON array")
    seen: set[str] = set()
    out: list[str] = []
    for idx, elem in enumerate(value):
        text = _require_nonempty_str(elem, f"{where}[{idx}]")
        if text in seen:
            raise GroundTruthError(f"{where} contains duplicate entry at index {idx}")
        seen.add(text)
        out.append(text)
    return tuple(out)


def _parse_forbidden_outcomes(value: Any, where: str) -> tuple[Outcome, ...]:
    if not isinstance(value, list):
        raise GroundTruthError(f"{where} must be a JSON array")
    seen: set[Outcome] = set()
    out: list[Outcome] = []
    for idx, elem in enumerate(value):
        outcome = _parse_outcome(elem, f"{where}[{idx}]")
        if outcome in seen:
            raise GroundTruthError(f"{where} contains duplicate outcome {outcome!r}")
        seen.add(outcome)
        out.append(outcome)
    return tuple(out)


def _parse_labels(raw: Any, where: str) -> Labels:
    obj = _require_dict(raw, where, _LABEL_KEYS)
    if obj["task"] != TASK_CONCEPT:
        raise GroundTruthError(f"{where}.task must be {TASK_CONCEPT!r}")
    task: Literal["concept"] = "concept"

    raw_expected = obj["expected_outcome"]
    expected_outcome: Outcome | None = (
        None if raw_expected is None else _parse_outcome(raw_expected, f"{where}.expected_outcome")
    )
    forbidden_outcomes = _parse_forbidden_outcomes(obj["forbidden_outcomes"], f"{where}.forbidden_outcomes")
    if expected_outcome is not None and expected_outcome in forbidden_outcomes:
        raise GroundTruthError(
            f"{where}.expected_outcome {expected_outcome!r} cannot also appear in forbidden_outcomes"
        )

    expected_tags = _require_unique_str_list(obj["expected_tags"], f"{where}.expected_tags")
    known_present_tags = _require_unique_str_list(obj["known_present_tags"], f"{where}.known_present_tags")
    unknown_tags = _require_unique_str_list(obj["unknown_tags"], f"{where}.unknown_tags")
    if expected_outcome == "no_match":
        for field, tags in (("expected_tags", expected_tags), ("known_present_tags", known_present_tags)):
            if tags:
                raise GroundTruthError(f"{where}.expected_outcome no_match conflicts with {field}")
    if set(expected_tags) & set(unknown_tags):
        raise GroundTruthError(f"{where}.expected_tags and unknown_tags must be disjoint")
    overlap = set(known_present_tags) & set(unknown_tags)
    if overlap:
        raise GroundTruthError(
            f"{where}.known_present_tags and unknown_tags must be disjoint (overlap: {sorted(overlap)[:5]})"
        )

    label_certainty = _parse_certainty(obj["label_certainty"], f"{where}.label_certainty")
    annotator = _require_nonempty_str(obj["annotator"], f"{where}.annotator")
    return Labels(
        task=task,
        expected_outcome=expected_outcome,
        forbidden_outcomes=forbidden_outcomes,
        expected_tags=expected_tags,
        known_present_tags=known_present_tags,
        unknown_tags=unknown_tags,
        label_certainty=label_certainty,
        annotator=annotator,
    )


def _parse_item(raw: Any, index: int) -> Item:
    where = f"items[{index}]"
    obj = _require_dict(raw, where, _ITEM_KEYS)
    relative_path = _require_relative_path(obj["relative_path"], f"{where}.relative_path")
    content_sha256 = _require_sha256(obj["content_sha256"], f"{where}.content_sha256")
    labeller = _require_nonempty_str(obj["labeller"], f"{where}.labeller")
    split = _parse_split(obj["split"], f"{where}.split")
    split_group = _require_nonempty_str(obj["split_group"], f"{where}.split_group")
    labels = _parse_labels(obj["labels"], f"{where}.labels")
    return Item(
        relative_path=relative_path,
        content_sha256=content_sha256,
        labeller=labeller,
        split=split,
        split_group=split_group,
        labels=labels,
    )


def parse_manifest(data: bytes) -> ProductionManifest:
    """Strictly parse and validate one UTF-8 JSON production-provenance manifest without any file I/O."""
    if not isinstance(data, bytes):
        raise GroundTruthError("manifest input must be bytes")
    if len(data) > MAX_MANIFEST_BYTES:
        raise GroundTruthError(f"manifest exceeds maximum size of {MAX_MANIFEST_BYTES} bytes")
    if data.startswith(_UTF8_BOM):
        raise GroundTruthError("manifest must not begin with a UTF-8 BOM")
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise GroundTruthError(f"manifest is not valid UTF-8: {exc}") from None

    _check_json_depth(text)

    try:
        doc = json.loads(
            text,
            object_pairs_hook=_no_duplicates,
            parse_float=_reject_float,
            parse_constant=_reject_constant,
        )
    except _DuplicateKey as exc:
        raise GroundTruthError(f"duplicate key {exc.args[0]!r} in manifest") from None
    except (ValueError, RecursionError) as exc:
        raise GroundTruthError(f"manifest is not valid JSON ({type(exc).__name__}: {exc})") from None

    root = _require_dict(doc, "manifest", _ROOT_KEYS)

    raw_sv = root["schema_version"]
    if isinstance(raw_sv, bool) or raw_sv != SCHEMA_VERSION:
        raise GroundTruthError(f"schema_version must be integer {SCHEMA_VERSION}")
    schema_version: Literal[1] = 1

    snap = _require_dict(root["source_snapshot"], "source_snapshot", _SOURCE_SNAPSHOT_KEYS)
    source_id = _require_nonempty_str(snap["source_id"], "source_snapshot.source_id")
    snapshot_id = _require_nonempty_str(snap["snapshot_id"], "source_snapshot.snapshot_id")

    sampling = _require_dict(root["sampling"], "sampling", _SAMPLING_KEYS)
    sampling_method = _require_nonempty_str(sampling["method"], "sampling.method")
    raw_pop = sampling["population_count"]
    population_count = None if raw_pop is None else _require_int(raw_pop, "sampling.population_count")
    sample_count = _require_int(sampling["sample_count"], "sampling.sample_count", minimum=1)

    att = _require_dict(root["attestation"], "attestation", _ATTESTATION_KEYS)
    attestation_who = _require_nonempty_str(att["who"], "attestation.who")
    attestation_when = _require_when(att["when"], "attestation.when")
    attestation_statement = _require_nonempty_str(att["statement"], "attestation.statement")
    if att["confirmed"] is not True:
        raise GroundTruthError("attestation.confirmed must be boolean true")
    attestation_confirmed: Literal[True] = True

    raw_items = root["items"]
    if not isinstance(raw_items, list) or not raw_items:
        raise GroundTruthError("items must be a nonempty JSON array")
    items = tuple(_parse_item(raw_item, idx) for idx, raw_item in enumerate(raw_items))

    if sample_count != len(items):
        raise GroundTruthError(
            f"sampling.sample_count ({sample_count}) does not equal len(items) ({len(items)})"
        )
    if population_count is not None and sample_count > population_count:
        raise GroundTruthError(
            f"sampling.sample_count ({sample_count}) exceeds sampling.population_count ({population_count})"
        )

    seen_paths: dict[str, str] = {}
    seen_hashes: dict[str, Split] = {}
    seen_groups: dict[str, Split] = {}
    for item in items:
        folded = item.relative_path.casefold()
        if folded in seen_paths:
            raise GroundTruthError(
                f"duplicate or case-colliding relative_path {item.relative_path!r} "
                f"(conflicts with {seen_paths[folded]!r})"
            )
        seen_paths[folded] = item.relative_path

        prev_hash_split = seen_hashes.get(item.content_sha256)
        if prev_hash_split is not None and prev_hash_split != item.split:
            raise GroundTruthError(
                f"content_sha256 {item.content_sha256} for {item.relative_path!r} "
                "appears in both dev and test splits"
            )
        seen_hashes[item.content_sha256] = item.split

        prev_group_split = seen_groups.get(item.split_group)
        if prev_group_split is not None and prev_group_split != item.split:
            raise GroundTruthError(
                f"split_group {item.split_group!r} for {item.relative_path!r} "
                "appears in both dev and test splits"
            )
        seen_groups[item.split_group] = item.split

    canonical_bytes = json.dumps(
        doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
    digest = f"{SHA256_PREFIX}{hashlib.sha256(canonical_bytes).hexdigest()}"

    return ProductionManifest(
        schema_version=schema_version,
        source_id=source_id,
        snapshot_id=snapshot_id,
        sampling_method=sampling_method,
        population_count=population_count,
        sample_count=sample_count,
        attestation_who=attestation_who,
        attestation_when=attestation_when,
        attestation_statement=attestation_statement,
        attestation_confirmed=attestation_confirmed,
        items=items,
        canonical_bytes=canonical_bytes,
        production_provenance_digest=digest,
    )


def _reject_uri_or_non_path(path: Any, where: str) -> Path:
    if isinstance(path, str) and "://" in path:
        raise GroundTruthError(f"{where} must be a local path, not an object URI")
    if not isinstance(path, Path):
        raise GroundTruthError(f"{where} must be a pathlib.Path")
    posix = path.as_posix()
    if _URI_PATH_RE.match(posix) is not None or "://" in str(path):
        raise GroundTruthError(f"{where} must be a local path, not an object URI")
    return path


def _resolve_against(base: Path, path: Path, where: str) -> Path:
    try:
        target = path if path.is_absolute() else base / path
        return fspath.resolve(target)
    except (OSError, ValueError) as exc:
        raise GroundTruthError(f"{where} cannot be resolved: {exc}") from None


def _read_manifest_file(resolved: Path, display_path: Path) -> bytes:
    try:
        st = resolved.stat()
    except OSError as exc:
        raise GroundTruthError(
            f"manifest file {display_path.as_posix()!r} cannot be stat-ed: {exc}"
        ) from None
    if not stat.S_ISREG(st.st_mode):
        raise GroundTruthError(f"manifest path {display_path.as_posix()!r} is not a regular file")
    try:
        with open(resolved, "rb") as handle:
            fst = os.fstat(handle.fileno())
            if not stat.S_ISREG(fst.st_mode):
                raise GroundTruthError(f"manifest path {display_path.as_posix()!r} is not a regular file")
            raw = handle.read(MAX_MANIFEST_BYTES + 1)
    except GroundTruthError:
        raise
    except OSError as exc:
        raise GroundTruthError(f"manifest file {display_path.as_posix()!r} cannot be read: {exc}") from None
    if len(raw) > MAX_MANIFEST_BYTES:
        raise GroundTruthError(
            f"manifest file {display_path.as_posix()!r} exceeds maximum size of {MAX_MANIFEST_BYTES} bytes"
        )
    return raw


def _hash_regular_file(resolved: Path, relative_path: str) -> Sha256:
    try:
        st = resolved.stat()
    except OSError as exc:
        raise GroundTruthError(f"source item {relative_path!r} cannot be stat-ed: {exc}") from None
    if not stat.S_ISREG(st.st_mode):
        raise GroundTruthError(f"source item {relative_path!r} is not a regular file")
    try:
        with open(resolved, "rb") as handle:
            fst = os.fstat(handle.fileno())
            if not stat.S_ISREG(fst.st_mode):
                raise GroundTruthError(f"source item {relative_path!r} is not a regular file")
            digest = hashlib.sha256()
            while chunk := handle.read(_HASH_CHUNK_BYTES):
                digest.update(chunk)
    except GroundTruthError:
        raise
    except OSError as exc:
        raise GroundTruthError(f"source item {relative_path!r} cannot be read: {exc}") from None
    return f"{SHA256_PREFIX}{digest.hexdigest()}"


def validate_manifests(
    manifest_paths: tuple[Path, ...],
    *,
    project_root: Path,
    data_root: Path,
    source_root: Path,
    expected_source_id: str,
    expected_snapshot_id: str,
) -> ValidatedProductionInputs:
    """Read-only validation of one snapshot's production manifests against local roots and source bytes."""
    if not isinstance(manifest_paths, tuple) or not manifest_paths:
        raise GroundTruthError("manifest_paths must be a nonempty tuple of Path objects")
    expected_src = _require_nonempty_str(expected_source_id, "expected_source_id")
    expected_snap = _require_nonempty_str(expected_snapshot_id, "expected_snapshot_id")

    proj_in = _reject_uri_or_non_path(project_root, "project_root")
    data_in = _reject_uri_or_non_path(data_root, "data_root")
    src_in = _reject_uri_or_non_path(source_root, "source_root")

    try:
        resolved_project = fspath.resolve(proj_in)
    except (OSError, ValueError) as exc:
        raise GroundTruthError(f"project_root cannot be resolved: {exc}") from None
    if not resolved_project.is_dir():
        raise GroundTruthError("project_root must be an existing directory")

    resolved_data = _resolve_against(resolved_project, data_in, "data_root")
    if not data_in.is_absolute() and not fspath.is_under(resolved_data, resolved_project):
        raise GroundTruthError("relative data_root resolves outside project_root")
    if resolved_data.exists() and not resolved_data.is_dir():
        raise GroundTruthError("data_root exists and is not a directory")

    resolved_source = _resolve_against(resolved_project, src_in, "source_root")
    if not (
        fspath.is_under(resolved_source, resolved_project) or fspath.is_under(resolved_source, resolved_data)
    ):
        raise GroundTruthError("source_root resolves outside project_root and data_root")
    if not resolved_source.is_dir():
        raise GroundTruthError("source_root must be an existing directory")

    seen_manifest_paths: set[str] = set()
    seen_digests: set[Sha256] = set()
    parsed_manifests: list[ProductionManifest] = []

    for idx, raw_mpath in enumerate(manifest_paths):
        mpath = _reject_uri_or_non_path(raw_mpath, f"manifest_paths[{idx}]")
        resolved_mpath = _resolve_against(resolved_project, mpath, f"manifest_paths[{idx}]")
        if not (
            fspath.is_under(resolved_mpath, resolved_project)
            or fspath.is_under(resolved_mpath, resolved_data)
        ):
            raise GroundTruthError(
                f"manifest_paths[{idx}] ({mpath.as_posix()!r}) resolves outside project_root and data_root"
            )
        norm_mpath = os.path.normcase(str(resolved_mpath))
        if norm_mpath in seen_manifest_paths:
            raise GroundTruthError(f"duplicate manifest path {mpath.as_posix()!r}")
        seen_manifest_paths.add(norm_mpath)

        raw_bytes = _read_manifest_file(resolved_mpath, mpath)
        manifest = parse_manifest(raw_bytes)
        if manifest.source_id != expected_src:
            raise GroundTruthError(
                f"manifest {mpath.as_posix()!r} source_id {manifest.source_id!r} != expected {expected_src!r}"
            )
        if manifest.snapshot_id != expected_snap:
            raise GroundTruthError(
                f"manifest {mpath.as_posix()!r} snapshot_id {manifest.snapshot_id!r} "
                f"!= expected {expected_snap!r}"
            )
        if manifest.production_provenance_digest in seen_digests:
            raise GroundTruthError(
                f"duplicate manifest digest {manifest.production_provenance_digest} at {mpath.as_posix()!r}"
            )
        seen_digests.add(manifest.production_provenance_digest)
        parsed_manifests.append(manifest)

    seen_folded_paths: dict[str, str] = {}
    seen_host_paths: dict[str, str] = {}
    seen_content_split: dict[Sha256, Split] = {}
    seen_group_split: dict[str, Split] = {}
    all_items: list[Item] = []

    for manifest in parsed_manifests:
        for item in manifest.items:
            folded = item.relative_path.casefold()
            if folded in seen_folded_paths:
                raise GroundTruthError(
                    f"duplicate or case-colliding relative_path {item.relative_path!r} "
                    f"(conflicts with {seen_folded_paths[folded]!r})"
                )
            seen_folded_paths[folded] = item.relative_path

            prev_content_split = seen_content_split.get(item.content_sha256)
            if prev_content_split is not None and prev_content_split != item.split:
                raise GroundTruthError(
                    f"content_sha256 {item.content_sha256} for {item.relative_path!r} crosses dev/test split"
                )
            seen_content_split[item.content_sha256] = item.split

            prev_group_split = seen_group_split.get(item.split_group)
            if prev_group_split is not None and prev_group_split != item.split:
                raise GroundTruthError(
                    f"split_group {item.split_group!r} for {item.relative_path!r} crosses dev/test split"
                )
            seen_group_split[item.split_group] = item.split

            candidate = resolved_source.joinpath(*item.relative_path.split("/"))
            host_key = os.path.normcase(str(candidate))
            if host_key in seen_host_paths:
                raise GroundTruthError(
                    f"host path collision for {item.relative_path!r} "
                    f"(conflicts with {seen_host_paths[host_key]!r})"
                )
            seen_host_paths[host_key] = item.relative_path

            try:
                resolved_item = fspath.resolve(candidate)
            except (OSError, ValueError) as exc:
                raise GroundTruthError(
                    f"source item {item.relative_path!r} cannot be resolved: {exc}"
                ) from None
            if resolved_item == resolved_source or not fspath.is_under(resolved_item, resolved_source):
                raise GroundTruthError(f"source item {item.relative_path!r} resolves outside source_root")

            actual_sha256 = _hash_regular_file(resolved_item, item.relative_path)
            if actual_sha256 != item.content_sha256:
                raise GroundTruthError(
                    f"source item {item.relative_path!r} SHA-256 mismatch: "
                    f"expected {item.content_sha256}, got {actual_sha256}"
                )
            all_items.append(item)

    sorted_manifests = tuple(sorted(parsed_manifests, key=lambda m: m.production_provenance_digest))
    sorted_items = tuple(sorted(all_items, key=lambda it: it.relative_path))
    provenance_digests = tuple(m.production_provenance_digest for m in sorted_manifests)

    return ValidatedProductionInputs(
        source_id=expected_src,
        snapshot_id=expected_snap,
        source_root=resolved_source,
        manifests=sorted_manifests,
        items=sorted_items,
        provenance_digests=provenance_digests,
    )
