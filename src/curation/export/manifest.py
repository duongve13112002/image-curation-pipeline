"""The manifest of one source (contracts/README.md#manifest-s9): building it from stored `decisions`, and reading it back.

`remove` is computed only here (R-002), as a pure function of the outcome, the flags and `export.remove.*`. `tags` is
written with the explicit type `list<string>`: an all-empty column would otherwise infer `list<null>` (N159). pyarrow
accepts a null row in a field declared `nullable=False`, and Parquet then writes it as `[]` without an error while
Arrow IPC keeps the null (experiment on 26.0.1, T-013, N159): the builder refuses null rows before encoding, and the
reader counts nulls itself instead of trusting the schema flag.

The reader is the one every consumer imports (the apply script, the review export, any validator): it refuses a `tags`
column of any other type (a string written before decision 152, `large_list`, `list<null>`), a null row, a null, empty
or repeated element, with a message naming the file, the column and what was found. It never splits an old string."""

from __future__ import annotations

import io
from collections.abc import Iterable, Mapping, Sequence
from os import PathLike
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from curation.aesthetic.settings import COLUMN as AESTHETIC_COLUMN
from curation.profile.enums import FLAGS, MANIFEST_EXTRA_COLUMNS, OUTCOMES, REASON_CODES
from curation.storage.errors import StorageError
from curation.storage.tables import read_table

from .errors import ManifestError
from .settings import ExportSettings

S = pa.string()
# decision 152, N159: the one type of `tags` (and of the list extras); the inner field name is not part of type equality
TAGS_TYPE = pa.list_(S)
# protocol-bound: the outcomes that have their own remove key (contracts/README.md, Enums)
NO_MATCH, REVIEW = "no_match", "review"
# protocol-bound: the decision flag and the manifest column of an occurrence kept in doubt
UNCERTAIN = "uncertain"
# protocol-bound: the S8 and manifest column of the tags with VLM-written keyword text (T-CTXGEN)
GENERATED_TAGS = "generated_tags"
_REBUILD = "rebuild it with S9 (`curation.export.run_export`) from the stored decisions"

# the column types of the manifest (contracts/README.md#manifest-s9); `content_id` is null for a file never decoded
_EXTRA_FIELDS: dict[str, pa.Field] = {
    "outcome": pa.field("outcome", S, nullable=False),
    "reasons": pa.field("reasons", TAGS_TYPE, nullable=False),
    "content_id": pa.field("content_id", S, nullable=True),
    "run_id": pa.field("run_id", S, nullable=False),
    "config_hash": pa.field("config_hash", S, nullable=False),
}
_REQUIRED_FIELDS = (
    pa.field("relative_path", S, nullable=False),
    pa.field("remove", pa.bool_(), nullable=False),
    pa.field("tags", TAGS_TYPE, nullable=False),
    # T-NOREVIEW (decision 291, PM answer 3): always written, so a reader never meets a missing column; true when S8
    # kept the occurrence in doubt (its decision flag `uncertain`), filterable at training time
    pa.field(UNCERTAIN, pa.bool_(), nullable=False),
    # T-CTXGEN (Step 0 Q3): always written; the subset of `tags` whose keyword text the VLM wrote (S8 `generated_tags`),
    # `[]` when none, so a consumer can filter or re-check them
    pa.field(GENERATED_TAGS, TAGS_TYPE, nullable=False),
)


# T-AESSCORE (decision 379): the ranking column, present only when `aesthetic` is on; float32, null where no score exists
_AESTHETIC_FIELD = pa.field(AESTHETIC_COLUMN, pa.float32(), nullable=True)


def manifest_schema(extra_columns: Sequence[str] = (), *, aesthetic: bool = False) -> pa.Schema:
    """The required columns, the ranking column when `aesthetic` is on, then the chosen optional ones in contract order."""
    unknown = [c for c in extra_columns if c not in _EXTRA_FIELDS]
    if unknown:
        raise ManifestError(
            f"unknown manifest columns {unknown}; optional ones are {list(MANIFEST_EXTRA_COLUMNS)}"
        )
    extras = [_EXTRA_FIELDS[c] for c in MANIFEST_EXTRA_COLUMNS if c in extra_columns]
    ranking = [_AESTHETIC_FIELD] if aesthetic else []
    return pa.schema([*_REQUIRED_FIELDS, *ranking, *extras])


def remove_of(outcome: str, flags: Iterable[str], settings: ExportSettings) -> bool:
    """The `remove` value of one decision (contracts/README.md, Enums): the outcome is in `export.remove.outcomes`, or it
    is `no_match` / `review` and the matching key is true, or the row carries a flag of `export.remove.flags`."""
    if outcome in settings.remove_outcomes:
        return True
    if outcome == NO_MATCH and settings.remove_no_match:
        return True
    if outcome == REVIEW and settings.remove_unresolved_review:
        return True
    return any(f in settings.remove_flags for f in flags)


def _remove_column(outcome: pa.ChunkedArray, flags: pa.ChunkedArray, settings: ExportSettings) -> pa.Array:
    """`remove_of` over whole columns (vectorised; a test checks it equals the row function)."""
    gone = set(settings.remove_outcomes)
    if settings.remove_no_match:
        gone.add(NO_MATCH)
    if settings.remove_unresolved_review:
        gone.add(REVIEW)
    mask = pc.is_in(outcome, value_set=pa.array(sorted(gone), S)).to_numpy(zero_copy_only=False).astype(bool)
    if settings.remove_flags and len(flags):
        combined = flags.combine_chunks()
        flat = pc.list_flatten(combined)
        parents = pc.list_parent_indices(combined).to_numpy(zero_copy_only=False)
        listed = pa.array(sorted(settings.remove_flags), S)
        hit = pc.is_in(flat, value_set=listed).to_numpy(zero_copy_only=False).astype(bool)
        mask[np.unique(parents[hit])] = True
    return pa.array(mask, pa.bool_())


def _has_flag(flags: pa.ChunkedArray, name: str) -> pa.Array:
    """Per row: does its `flags` list hold `name` (vectorised)."""
    mask = np.zeros(len(flags), dtype=bool)
    if len(flags):
        combined = flags.combine_chunks()
        parents = pc.list_parent_indices(combined).to_numpy(zero_copy_only=False)
        hit = pc.equal(pc.list_flatten(combined), name).to_numpy(zero_copy_only=False).astype(bool)
        mask[np.unique(parents[hit])] = True
    return pa.array(mask, pa.bool_())


def _check_tags(tags: pa.ChunkedArray | pa.Array, where: str) -> None:
    """Refuse what the contract forbids in a `tags` column whose type is already list<string>."""
    if tags.null_count:
        raise ManifestError(
            f"{where}: column 'tags' has {tags.null_count} null rows; `[]` is the only untagged value"
        )
    arr = tags.combine_chunks() if isinstance(tags, pa.ChunkedArray) else tags
    flat = pc.list_flatten(arr)
    if flat.null_count:
        raise ManifestError(f"{where}: column 'tags' holds {flat.null_count} null elements")
    if len(flat) and pc.any(pc.equal(pc.utf8_length(flat), 0)).as_py():
        raise ManifestError(f"{where}: column 'tags' holds an empty element")
    lengths = pc.list_value_length(arr).to_numpy(zero_copy_only=False)
    for i in np.flatnonzero(lengths > 1):
        row = arr[int(i)].as_py()
        if len(set(row)) != len(row):
            raise ManifestError(f"{where}: column 'tags' row {int(i)} repeats an element: {row!r}")


def _check_generated(table: pa.Table, where: str) -> None:
    """Refuse a `generated_tags` column that is not list<string>, has a null row or element, or holds in some row a tag
    that row's `tags` does not hold (it is a subset by definition; a mismatch means the file was edited or mis-built)."""
    if GENERATED_TAGS not in table.column_names:
        raise ManifestError(f"{where}: no column {GENERATED_TAGS!r}")
    col = table[GENERATED_TAGS]
    if not _is_string_list(col.type):
        raise ManifestError(f"{where}: column {GENERATED_TAGS!r} has type {col.type}, expected list<string>")
    if col.null_count:
        raise ManifestError(
            f"{where}: column {GENERATED_TAGS!r} has {col.null_count} null rows; `[]` is the only empty value"
        )
    arr = col.combine_chunks()
    if pc.list_flatten(arr).null_count:
        raise ManifestError(f"{where}: column {GENERATED_TAGS!r} holds null elements")
    tags = table["tags"].combine_chunks()
    for i in np.flatnonzero(pc.list_value_length(arr).to_numpy(zero_copy_only=False) > 0):
        extra = set(arr[int(i)].as_py()) - set(tags[int(i)].as_py())
        if extra:
            raise ManifestError(
                f"{where}: column {GENERATED_TAGS!r} row {int(i)} holds {sorted(extra)} that column 'tags' does not"
            )


def build_manifest(
    source_id: str,
    decisions: Sequence[pa.Table],
    settings: ExportSettings,
    *,
    where: Sequence[str] = (),
    scores: Mapping[str, float] | None = None,
) -> pa.Table:
    """The manifest of `source_id` from its `decisions` shard tables, in the given (listing) order. `where` names each
    table for messages (the storage key). A decisions table that breaks its own contract is refused, never repaired.
    `scores` (content id -> aesthetic score) is required exactly when `settings.aesthetic` is on; a row whose content id
    has no score (a file never decoded, or no vector) gets null."""
    if (scores is None) == (settings.aesthetic is not None):
        raise ManifestError("`scores` must be given exactly when the aesthetic column is on")
    schema = manifest_schema(settings.extra_columns, aesthetic=settings.aesthetic is not None)
    parts: list[pa.Table] = []
    for n, table in enumerate(decisions):
        name = where[n] if n < len(where) else f"decisions table {n}"
        parts.append(_manifest_part(source_id, table, settings, schema, name, scores))
    if not parts:
        return schema.empty_table()
    return pa.concat_tables(parts)


def _manifest_part(
    source_id: str,
    table: pa.Table,
    settings: ExportSettings,
    schema: pa.Schema,
    name: str,
    scores: Mapping[str, float] | None = None,
) -> pa.Table:
    needed = ("content_id",) if scores is not None else ()
    for col in ("occurrence_id", "outcome", "tags", "flags", "reasons", *needed, *settings.extra_columns):
        if col not in table.column_names:
            raise ManifestError(f"{name}: the decisions table has no column {col!r}")
    tags_type = table.schema.field("tags").type
    if not _is_string_list(tags_type):
        raise ManifestError(f"{name}: column 'tags' has type {tags_type}, expected list<string>")
    _check_tags(table["tags"], name)
    _check_generated(table, name)
    occ = table["occurrence_id"]
    sources = pc.struct_field(occ, "source_id")
    if len(table) and (sources.null_count or not pc.all(pc.equal(sources, source_id)).as_py()):
        raise ManifestError(f"{name}: rows of another source than {source_id!r}")
    paths = pc.struct_field(occ, "relative_path")
    outcome = table["outcome"]
    for col, arr in (
        ("relative_path", paths),
        ("outcome", outcome),
        ("flags", table["flags"]),
        ("reasons", table["reasons"]),
    ):
        if arr.null_count:
            raise ManifestError(f"{name}: column {col!r} has null rows")
    # every enum-valued column S9 reads (remove rule and report) holds only contract values (contracts/README.md, Enums)
    _check_enum(outcome, OUTCOMES, "outcome", paths, name)
    _check_enum(table["flags"], FLAGS, "flags", paths, name)
    _check_enum(table["reasons"], REASON_CODES, "reasons", paths, name)
    columns: dict[str, Any] = {
        "relative_path": paths,
        "remove": _remove_column(outcome, table["flags"], settings),
        "tags": table["tags"].cast(TAGS_TYPE),
        UNCERTAIN: _has_flag(table["flags"], UNCERTAIN),
        GENERATED_TAGS: table[GENERATED_TAGS].cast(TAGS_TYPE),
    }
    if scores is not None:
        columns[AESTHETIC_COLUMN] = pa.array(
            [scores.get(c) if c is not None else None for c in table["content_id"].to_pylist()], pa.float32()
        )
    for col in settings.extra_columns:
        field = _EXTRA_FIELDS[col]
        arr = table[col]
        if not field.nullable and arr.null_count:
            raise ManifestError(f"{name}: column {col!r} has null rows")
        columns[col] = arr.cast(field.type)
    return pa.Table.from_pydict(columns, schema=schema)


def _check_enum(
    arr: pa.ChunkedArray, allowed: Sequence[str], col: str, paths: pa.ChunkedArray, name: str
) -> None:
    """Refuse a value outside `allowed` in a string or list<string> column, naming the value and the row's path."""
    data = arr.combine_chunks()
    is_list = pa.types.is_list(data.type)
    values = pc.list_flatten(data) if is_list else data
    if not len(values):
        return
    bad = np.flatnonzero(
        ~pc.is_in(values, value_set=pa.array(list(allowed), S)).to_numpy(zero_copy_only=False).astype(bool)
    )
    if not len(bad):
        return
    first = int(bad[0])
    row = int(pc.list_parent_indices(data)[first].as_py()) if is_list else first
    raise ManifestError(
        f"{name}: column {col!r} holds the unknown value {values[first].as_py()!r} in row {row} "
        f"({paths[row].as_py()!r}); allowed: {', '.join(allowed)}"
    )


def _is_string_list(t: pa.DataType) -> bool:
    """`list<string>` whatever the inner field's name or nullability (N159; `large_list` and other value types fail)."""
    return bool(pa.types.is_list(t) and pa.types.is_string(t.value_type))


def encode(table: pa.Table, fmt: str) -> bytes:
    """The bytes of a manifest in `export.format` (Parquet or an Arrow IPC file)."""
    import pyarrow.parquet as pq

    sink = io.BytesIO()
    if fmt == "parquet":
        pq.write_table(table, sink)
    elif fmt == "arrow":
        with pa.ipc.new_file(sink, table.schema) as w:
            w.write_table(table)
    else:
        raise ManifestError(f"unknown manifest format {fmt!r}")
    return sink.getvalue()


# ---- the reader ---------------------------------------------------------------------------------------------------
_READ_TYPES: Mapping[str, Any] = {
    "relative_path": pa.types.is_string,
    "remove": pa.types.is_boolean,
    "tags": _is_string_list,
    UNCERTAIN: pa.types.is_boolean,
    GENERATED_TAGS: _is_string_list,
    AESTHETIC_COLUMN: pa.types.is_float32,
    "outcome": pa.types.is_string,
    "reasons": _is_string_list,
    "content_id": pa.types.is_string,
    "run_id": pa.types.is_string,
    "config_hash": pa.types.is_string,
}
_EXPECTED = {
    "relative_path": "string",
    "remove": "bool",
    "tags": "list<string>",
    UNCERTAIN: "bool",
    GENERATED_TAGS: "list<string>",
    AESTHETIC_COLUMN: "float32",
    "reasons": "list<string>",
}


def check_manifest(table: pa.Table, *, name: str) -> pa.Table:
    """Validate a manifest table read from `name`; returns it unchanged or raises `ManifestError`."""
    for col in ("relative_path", "remove", "tags", UNCERTAIN, GENERATED_TAGS):
        if col not in table.column_names:
            raise ManifestError(f"{name}: the manifest has no column {col!r}; {_REBUILD}")
    for col in table.column_names:
        if col not in _READ_TYPES:
            raise ManifestError(f"{name}: unknown manifest column {col!r}; {_REBUILD}")
        found = table.schema.field(col).type
        if not _READ_TYPES[col](found):
            want = _EXPECTED.get(col, "string")
            raise ManifestError(f"{name}: column {col!r} has type {found}, expected {want}; {_REBUILD}")
        if col not in ("content_id", AESTHETIC_COLUMN) and table[col].null_count:
            raise ManifestError(f"{name}: column {col!r} has {table[col].null_count} null rows; {_REBUILD}")
    _check_tags(table["tags"], name)
    _check_generated(table, name)
    return table


def read_manifest(file: bytes | str | PathLike[str] | Any, *, name: str | None = None) -> pa.Table:
    """Read and validate a manifest from bytes, a local path, or a seekable binary file-like (Parquet or Arrow IPC file,
    told apart by its first bytes). `name` is what the messages call the file (default: the path)."""
    if isinstance(file, bytes | bytearray | memoryview):
        label = name or "the manifest"
        handle: Any = io.BytesIO(bytes(file))
    elif isinstance(file, str | PathLike):
        label = name or str(file)
        handle = io.BytesIO(Path(file).read_bytes())
    else:
        label = name or "the manifest"
        handle = file
    try:
        table = read_table(handle, name=label)
    except StorageError as exc:
        raise ManifestError(f"{label}: {exc}") from exc
    return check_manifest(table, name=label)
