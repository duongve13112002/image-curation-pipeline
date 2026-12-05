"""The apply plan (T-013b): every file operation, decided from the current manifests and the profile before anything is
touched, and identical on Linux and Windows for the same inputs.

- A kept row goes to `<output_root>/<tag folder>/<file name>` for each tag, or to `<output_root>/<untagged_folder>/`
  when it has none (decision 66). Tag folder names are the tags made safe (`naming.safe_name`); every replacement is
  reported; two tags that map to one folder name (casefold), or a tag folder equal to the untagged folder, refuse the
  plan (never merged).
- Two kept files that land on one name in one folder (casefold) all get the suffix `~<8 hex of sha256(source id NUL
  relative path)>` before the extension (Q2); the suffix depends on the row only, so a resumed plan is the same plan.
- A removed row goes to `<quarantine_root>/<apply_run_id>/<source_id>/<relative_path>` (two such paths that differ only
  in case, possible on a case-sensitive input, get the same row suffix on the file name), or is deleted when
  `apply.remove_mode` is `delete` and the row has a `content_id` (a row without one is quarantined: Q5, R-001).
- A row naming a configured concept file, or with a relative path that is not a plain relative path, is skipped and
  reported; it is never touched.
"""

from __future__ import annotations

import hashlib
import os
import time
import uuid
from collections import defaultdict
from collections.abc import Generator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from curation import cancel
from curation.profile.config import canonical_bytes

from .currency import CurrentExport
from .errors import ApplyRefused
from .fsops import ensure_dir, is_link, native
from .naming import collision_key, safe_name, too_long, with_suffix
from .settings import ApplySettings

# artifact-bound: bumped when the layout of the plan, the journal or the destination rule changes (in the plan id)
CODE_VERSION = "apply.v4"  # v4: portable quarantine names
KINDS = ("copy", "move", "quarantine", "delete", "skip")  # protocol-bound: the operations of one row
_SUFFIX_HEX = 8  # protocol-bound: Q2, the collision suffix length
# protocol-bound: width of the compact casefold destination key the collision passes keep instead of the paths
# (PF-009). Two different destinations share a key with probability about n^2 / 2^129; the first pass then adds a
# deterministic suffix and the second refuses the plan, so a key collision never merges two files.
_KEY_BYTES = 16
_SPOOL_PREFIX = ".plan-spool-"  # protocol-bound: private spool name in the journal root until `Plan.publish`
_SPOOL_RETRY_INTERVAL_S = 0.05  # safety-bound: short bounded pause between sharing-violation attempts
_WIN_SHARING_VIOLATION = 32  # protocol-bound: Windows ERROR_SHARING_VIOLATION
# protocol-bound: the manifest columns planning reads
_COLUMNS = ("relative_path", "remove", "tags", "content_id")

PLAN_SCHEMA = pa.schema(
    [
        pa.field("op_id", pa.string(), nullable=False),
        pa.field("source_id", pa.string(), nullable=False),
        pa.field("relative_path", pa.string(), nullable=False),
        pa.field("kind", pa.string(), nullable=False),
        pa.field("source", pa.string()),
        pa.field("destinations", pa.list_(pa.string()), nullable=False),
        pa.field("tags", pa.list_(pa.string()), nullable=False),
        pa.field("content_id", pa.string()),
        pa.field("note", pa.string(), nullable=False),
    ]
)


@dataclass(frozen=True, slots=True)
class Op:
    op_id: str
    source_id: str
    relative_path: str
    kind: str
    source: Path | None
    destinations: tuple[Path, ...]
    tags: tuple[str, ...]
    content_id: str | None
    note: str = ""


def _op(row: dict[str, Any]) -> Op:
    return Op(
        op_id=row["op_id"],
        source_id=row["source_id"],
        relative_path=row["relative_path"],
        kind=row["kind"],
        source=None if row["source"] is None else Path(row["source"]),
        destinations=tuple(Path(d) for d in row["destinations"]),
        tags=tuple(row["tags"]),
        content_id=row["content_id"],
        note=row["note"],
    )


@dataclass(slots=True)
class Plan:
    """The operations live in the Parquet file `path` (PLAN_SCHEMA, plan order), never as one Python list (PF-009):
    `batches` streams them. Until `publish` the file is a private spool in the journal root; `discard` removes it."""

    plan_id: str
    apply_run_id: str
    path: Path
    rows: int
    folder_replacements: dict[str, str]  # tag -> folder name, only where a character was replaced
    file_name_replacements: int
    suffixed: int
    current: CurrentExport
    settings: ApplySettings
    notes: dict[str, int] = field(default_factory=dict)
    kinds: dict[str, int] = field(default_factory=dict)
    folders: dict[str, int] = field(default_factory=dict)
    unverified: int = 0

    def batches(self, size: int) -> Generator[list[Op], None, None]:
        """The operations in plan order, at most `size` per list (a row group boundary may end a list early)."""
        with pq.ParquetFile(native(self.path)) as pf:
            for batch in pf.iter_batches(batch_size=size):
                yield [_op(row) for row in batch.to_pylist()]

    @property
    def ops(self) -> list[Op]:
        """Every operation as one list: for small plans and tests only; the executor streams `batches`."""
        return [op for chunk in self.batches(self.settings.chunk_ops) for op in chunk]

    def table(self) -> pa.Table:
        with pq.ParquetFile(native(self.path)) as reader:
            return reader.read()

    def publish(self, target: Path) -> None:
        """Make the spool durable and move it onto `target` (the journal's plan file) in one rename."""
        with open(native(self.path), "r+b") as fh:  # Windows fsync needs a writable handle
            os.fsync(fh.fileno())
        os.replace(native(self.path), native(target))
        self.path = target

    def discard(self) -> None:
        """Remove the spool when it was never published (a refused or interrupted run)."""
        if self.path.name.startswith(_SPOOL_PREFIX):
            try:
                _unlink_spool(self.path, self.settings.spool_unlink_timeout_s)
            except FileNotFoundError:
                pass

    def summary(self) -> dict[str, Any]:
        kinds = {k: self.kinds.get(k, 0) for k in KINDS}
        folders = self.folders
        unverified = self.unverified
        return {
            "plan_id": self.plan_id,
            "apply_run_id": self.apply_run_id,
            "mode": self.settings.mode,
            "remove_mode": self.settings.remove_mode,
            "output_root": str(self.settings.output_root),
            "quarantine_root": str(self.settings.quarantine_root),
            "latest_run_id": self.current.latest.get("run_id"),
            "latest_attempt_id": self.current.latest.get("attempt_id"),
            "sources": list(self.current.manifests),
            "manifest_sha256": dict(self.current.manifest_sha256),
            "checks": dict(self.current.checks),
            "manifest_config_hashes": dict(self.current.config_hashes),
            "manifest_run_ids": dict(self.current.run_ids),
            "rows_per_kind": kinds,
            "files_per_folder": dict(sorted(folders.items())),
            "folder_replacements": dict(sorted(self.folder_replacements.items())),
            "file_name_replacements": self.file_name_replacements,
            "collision_suffixed_destinations": self.suffixed,
            "rows_per_note": dict(sorted(self.notes.items())),
            "unverified_rows": unverified,  # no content_id: size verification only (Q5)
        }


def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def _segments(relative_path: str) -> list[str] | None:
    """The components of a manifest relative path, or None when it is not a plain relative path."""
    if not relative_path or relative_path.startswith("/"):
        return None
    parts = relative_path.split("/")
    for p in parts:
        if p in ("", ".", ".."):
            return None
        if os.name == "nt" and ("\\" in p or ":" in p):
            return None  # one name on POSIX, a separator or a drive on Windows
    return parts


def _unlink_spool(path: Path, timeout_s: float) -> None:
    started = time.monotonic()
    while True:
        try:
            os.unlink(native(path))
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) != _WIN_SHARING_VIOLATION:
                raise
            remaining = timeout_s - (time.monotonic() - started)
            if remaining <= 0:
                message = (
                    f"{exc.strerror or 'sharing violation'}; spool unlink exceeded {timeout_s:g} seconds"
                )
                exc.strerror = message
                if exc.filename is None:
                    exc.filename = str(path)
                exc.args = (exc.errno, message)
                raise
            time.sleep(min(_SPOOL_RETRY_INTERVAL_S, remaining))


def sweep_spools(journal: Path, timeout_s: float) -> int:
    """Remove the private spools (`.plan-spool-*.parquet`, directly in `journal`) that killed planners left. Call it
    only while holding the journal lock: the lock admits one planner, so every spool found then is abandoned.
    Regular files only; a link or junction with that name is left alone and nothing is entered. Returns the count."""
    removed = 0
    try:
        entries = list(os.scandir(native(journal)))
    except FileNotFoundError:
        return 0
    for entry in entries:
        if not (entry.name.startswith(_SPOOL_PREFIX) and entry.name.endswith(".parquet")):
            continue
        if entry.is_symlink() or is_link(Path(entry.path)) or not entry.is_file(follow_symlinks=False):
            continue
        try:
            _unlink_spool(Path(entry.path), timeout_s)
            removed += 1
        except FileNotFoundError:
            continue
    return removed


def _key(*parts: object) -> bytes:
    """Compact key of a destination: a fixed-width digest of its unambiguous `repr`."""
    return hashlib.blake2b(repr(parts).encode("utf-8"), digest_size=_KEY_BYTES).digest()


def _manifest_rows(table: pa.Table, size: int) -> Iterator[tuple[Any, ...]]:
    """(relative_path, remove, tags, content_id) per row, converted to Python one batch of `size` rows at a time."""
    for batch in table.select(list(_COLUMNS)).to_batches(max_chunksize=size):
        yield from zip(*(batch.column(i).to_pylist() for i in range(len(_COLUMNS))), strict=True)


def _folder_names(settings: ApplySettings, current: CurrentExport) -> tuple[dict[str, str], dict[str, str]]:
    tags: dict[str, None] = {}
    for table in current.manifests.values():
        for _, remove, row_tags, _ in _manifest_rows(table, settings.chunk_ops):
            cancel.check("apply plan")  # the tag pass stops at its next row (R1-4)
            if not remove:
                tags.update(dict.fromkeys(row_tags))
    folder: dict[str, str] = {}
    problems: list[str] = []
    for tag in tags:
        mapped = safe_name(tag, settings.replacement)
        if mapped.problem is not None:
            problems.append(f"tag {tag!r}: {mapped.problem}")
        folder[tag] = mapped.name
    if problems:
        raise ApplyRefused("no safe folder name for: " + "; ".join(problems))
    by_key: dict[str, list[str]] = defaultdict(list)
    for tag, name in folder.items():
        by_key[collision_key(name)].append(tag)
    clashes = [tags_ for tags_ in by_key.values() if len(tags_) > 1]
    if clashes:
        raise ApplyRefused(
            "tags that map to one folder name (case-insensitive) are refused, never merged: "
            + "; ".join(" and ".join(repr(t) for t in c) for c in clashes)
        )
    untagged = collision_key(settings.untagged_folder)
    if untagged in by_key:
        raise ApplyRefused(
            f"tag {by_key[untagged][0]!r} maps to the untagged folder {settings.untagged_folder!r}; rename one"
        )
    replaced = {t: n for t, n in folder.items() if n != t}
    return folder, replaced


def build_plan(settings: ApplySettings, current: CurrentExport) -> Plan:
    folder, replaced = _folder_names(settings, current)
    plan_id = (
        "sha256:"
        + hashlib.sha256(
            canonical_bytes(
                {
                    "code": CODE_VERSION,
                    "attempt_id": current.latest.get("attempt_id"),
                    "manifests": current.manifest_sha256,
                    "settings": settings.plan_key(),
                }
            )
        ).hexdigest()
    )
    apply_run_id = "apply-" + plan_id[len("sha256:") :][:16]
    # Two streaming passes over the manifests (PF-009): the first keeps only the compact keys of destinations that
    # more than one row reaches; the second suffixes those, checks the final destinations and writes the operations
    # to the spool batch by batch. Keys compare casefolded components, so a case-insensitive disk never merges two
    # files (quarantine paths included: two relative paths that differ only in case exist on a case-sensitive input).
    once: set[bytes] = set()
    shared: set[bytes] = set()
    for row in _rows(settings, current, folder, apply_run_id):
        cancel.check("apply plan")  # a recorded Ctrl+C ends planning here; nothing was written yet
        for key in {_key(str(base), *map(collision_key, comps)) for base, comps in row["dests"]}:
            (shared if key in once else once).add(key)  # one row reaching a key twice counts once
    del once
    ensure_dir(settings.journal, settings.journal)
    spool = settings.journal / f"{_SPOOL_PREFIX}{uuid.uuid4().hex}.parquet"
    plan = Plan(
        plan_id=plan_id,
        apply_run_id=apply_run_id,
        path=spool,
        rows=0,
        folder_replacements=replaced,
        file_name_replacements=0,
        suffixed=0,
        current=current,
        settings=settings,
    )
    try:
        # `use_compliant_nested_type=False` keeps PLAN_SCHEMA's list child name `item` through the round trip
        with pq.ParquetWriter(native(spool), PLAN_SCHEMA, use_compliant_nested_type=False) as writer:
            buffer: list[dict[str, Any]] = []
            for out in _final_rows(plan, folder, shared):
                cancel.check("apply plan")  # the spool is discarded below
                buffer.append(out)
                if len(buffer) == settings.chunk_ops:
                    writer.write_batch(pa.RecordBatch.from_pylist(buffer, schema=PLAN_SCHEMA))
                    buffer = []
            cancel.check("apply plan")  # also before a short final batch (R1-4)
            if buffer or not plan.rows:  # an empty plan still has a readable file with the schema
                writer.write_batch(pa.RecordBatch.from_pylist(buffer, schema=PLAN_SCHEMA))
    except BaseException:
        plan.discard()
        raise
    return plan


def _final_rows(plan: Plan, folder: dict[str, str], shared: set[bytes]) -> Iterator[dict[str, Any]]:
    """Second pass: the plan rows in order, suffixed where `shared`; counts the summary into `plan` as it goes."""
    settings = plan.settings
    seen: dict[bytes, bytes] = {}  # final destination key -> op id bytes
    notes: dict[str, int] = defaultdict(int)
    kinds: dict[str, int] = defaultdict(int)
    folders: dict[str, int] = defaultdict(int)
    for row in _rows(settings, plan.current, folder, plan.apply_run_id):
        suffixes = 0
        for base, comps in row["dests"]:
            if _key(str(base), *map(collision_key, comps)) not in shared:
                continue
            new = with_suffix(comps[-1], _digest(row["sid"], row["rel"])[:_SUFFIX_HEX])
            if too_long(new):
                row["kind"], row["note"], row["dests"] = "skip", "file_name_too_long_after_suffix", []
                suffixes = 0
                break
            comps[-1] = new
            suffixes += 1
        plan.suffixed += suffixes
        plan.file_name_replacements += row["renamed"]
        dests: list[Path] = []
        op_bytes = bytes.fromhex(row["op_id"])
        for base, comps in row["dests"]:
            path = base.joinpath(*comps)
            where = _key(*(collision_key(p) for p in path.parts))
            if seen.setdefault(where, op_bytes) != op_bytes:
                raise ApplyRefused(
                    f"two rows still share the destination {path} after the collision suffix "
                    f"({seen[where].hex()} and {row['op_id']}); rename one of the source files"
                )
            dests.append(path)
        if row["note"]:
            notes[row["note"]] += 1
        kinds[row["kind"]] += 1
        if row["kind"] in ("copy", "move"):
            for d in dests:
                folders[d.parent.name] += 1
        if row["kind"] != "skip" and row["content"] is None:
            plan.unverified += 1
        plan.rows += 1
        yield {
            "op_id": row["op_id"],
            "source_id": row["sid"],
            "relative_path": row["rel"],
            "kind": row["kind"],
            "source": None if row["source"] is None else str(row["source"]),
            "destinations": [str(d) for d in dests],
            "tags": list(row["tags"]),
            "content_id": row["content"],
            "note": row["note"],
        }
    plan.notes, plan.kinds, plan.folders = dict(notes), dict(kinds), dict(sorted(folders.items()))


def _rows(
    settings: ApplySettings, current: CurrentExport, folder: dict[str, str], apply_run_id: str
) -> Iterator[dict[str, Any]]:
    """Every manifest row with its kind, note and destinations before the collision suffix; deterministic, so both
    passes see the same rows. A destination is (root, components below it)."""
    for sid, table in current.manifests.items():
        src_cfg = settings.source(sid)
        for rel, remove, tags, content in _manifest_rows(table, settings.chunk_ops):
            row: dict[str, Any] = {
                "op_id": _digest(sid, rel)[:24],
                "sid": sid,
                "rel": rel,
                "tags": tuple(tags),
                "content": content,
                "note": "",
                "source": None,
                "kind": "skip",
                "dests": [],
                "renamed": 0,
            }
            parts = _segments(rel)
            if parts is None:
                row["note"] = "bad_relative_path"
            elif parts[-1] in src_cfg.concept_names or rel in src_cfg.concept_paths:
                row["note"] = "concept_file"
            else:
                row["source"] = src_cfg.root.joinpath(*parts)
                _destinations(row, settings, folder, sid, parts, remove, apply_run_id)
            yield row


def _destinations(
    row: dict[str, Any],
    settings: ApplySettings,
    folder: dict[str, str],
    sid: str,
    parts: list[str],
    remove: bool,
    apply_run_id: str,
) -> None:
    if remove:
        if settings.remove_mode == "delete" and row["content"] is not None:
            row["kind"] = "delete"
            return
        row["kind"] = "quarantine"
        if settings.remove_mode == "delete":
            row["note"] = "unverified_quarantined_not_deleted"
        mapped = [safe_name(p, settings.replacement) for p in (sid, *parts)]
        if any(p.problem is not None for p in mapped):
            row["kind"], row["note"] = "skip", "quarantine_name_unsafe"
            return
        row["renamed"] = sum(p.replaced for p in mapped)
        row["dests"] = [(settings.quarantine_root, [apply_run_id, *(p.name for p in mapped)])]
        return
    fname = safe_name(parts[-1], settings.replacement)
    if fname.problem is not None:
        row["note"] = "file_name_unsafe"
        return
    row["renamed"] = int(fname.replaced)
    row["kind"] = settings.mode
    names = [folder[t] for t in row["tags"]] or [settings.untagged_folder]
    row["dests"] = [(settings.output_root, [f, fname.name]) for f in names]
