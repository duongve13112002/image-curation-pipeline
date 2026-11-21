"""Verdict import (R-034, decisions 72 and 398): agents and the user submit verdict files in separate folders. Check
each file against the source of its folder and the batch of the same number. Accumulate rows by run, batch,
occurrence and source so a batch can retain both votes. One importer at a time (decision 92: the shard has one writer).

Refused, with the file named (a verdict is final evidence and is never repaired by guessing): other columns than the
contract's, an occurrence outside the batch or repeated, a `batch_id` that is not the batch's, an unknown verdict or
source, `keep` without tags (unless the batch row lists no concept: a free-style item) or tags that are not keywords of the
run, an agent verdict without its agent name, a verdict whose `agent` is listed in the batch's `exclude_agents` (R-007), and a
verdict file with no batch. T-024: the verdicts of an audit batch (removed occurrences) go to the table `audit_reviews`, never to
`agent_reviews`, so no decision reads them, and a per-reason report is written beside the batches. Each stored verdict carries the batch row's `content_id`: S8 applies it only to that content."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, NoReturn

import pyarrow as pa
import pyarrow.parquet as pq

from curation.agent_family import barred as family_barred
from curation.agent_family import family_key
from curation.decision.errors import DecisionInputError
from curation.decision.inputs import REVIEWS_FILE, REVIEWS_STAGE, DecisionInputs, digest_parts
from curation.decision.settings import DecisionSettings
from curation.decision.tags import TagBook
from curation.decision.verdicts import (
    AGENT,
    JUDGE_COLUMNS,
    JUDGE_SCHEMA,
    KEEP,
    REVIEWS_SCHEMA,
    UNSURE,
    USER,
    bound_key,
    check_row,
    effective,
    key_of,
    merged,
    stored_key,
)
from curation.review_paths import IMPORT_REFUSALS_FILE
from curation.storage import Storage, shard_id_for

from .audit import (
    AUDIT_FILE,
    AUDIT_STAGE,
    REPORT_MARKDOWN,
    REPORT_PARQUET,
    UNAUDITABLE_FILE,
    is_audit_batch,
    report_markdown,
    report_rows,
    report_table,
)
from .export import BATCH_FILE, _put, _put_table, numbered, read_parquet, review_prefix, verdict_files
from .receipts import AUDIT as RECEIPT_AUDIT
from .receipts import REVIEW as RECEIPT_REVIEW
from .receipts import record_receipts
from .settings import ReviewSettings

IMPORT_REFUSALS_SCHEMA = pa.schema(
    [
        *(
            pa.field(name, pa.string(), nullable=False)
            for name in ("file", "expected_source", "declared_source", "reason", "file_sha256")
        ),
        pa.field("refused_at", pa.string()),  # UTC ISO 8601; pre-history records carry no timestamp
    ]
)


@dataclass(slots=True)
class ImportReport:
    committed: bool = False
    files: list[str] = field(default_factory=list)  # verdict files read
    n_rows: int = 0  # rows in those files
    n_new: int = 0  # accumulated rows new or changed by this import
    n_unsure: int = 0
    notes: list[str] = field(default_factory=list)
    # T-024: the audit verdict files among `files`, their rows, rows new or changed and whether `audit_reviews` committed
    audit_files: list[str] = field(default_factory=list)
    audit_rows: int = 0
    audit_new: int = 0
    audit_committed: bool = False


def _read_verdict_table(raw: bytes, name: str) -> pa.Table:
    try:
        table = pq.read_table(pa.BufferReader(raw))
    except (pa.ArrowException, OSError) as exc:
        raise DecisionInputError(f"{name}: not a readable Parquet file ({exc})") from exc
    if list(table.column_names) != list(JUDGE_COLUMNS):
        raise DecisionInputError(
            f"{name}: columns must be exactly {list(JUDGE_COLUMNS)}, got {list(table.column_names)}"
        )
    try:
        return table.cast(JUDGE_SCHEMA)
    except (pa.ArrowException, ValueError) as exc:
        raise DecisionInputError(f"{name}: a column has the wrong type ({exc})") from exc


def _verdict_table(store: Storage, name: str, expected: str, prefix: str, user_folder: str) -> pa.Table:
    raw = store.backend.read(name)
    table = _read_verdict_table(raw, name)
    opposite = USER if expected == AGENT else AGENT
    if opposite in table["source"].unique().to_pylist():
        reason = f"{name}: source {opposite!r} is refused here; expected {expected!r}"
        if opposite == USER:
            destination = f"{prefix}/{user_folder}/{name.rpartition('/')[2]}"
            reason += f". Move legacy user verdict files to {destination} (split mixed files by source) and rerun review-import"
        _refuse(store, prefix, name, expected, opposite, reason, raw)
    # T-P3B (T-025 F2): an agent verdict names the family it counts under; a blank or whitespace-only one would count as no
    # family at all (`family_key`), so the file is refused whole, like a wrong source, and the refusal is kept in the history
    blank = [
        i
        for i, (source, agent) in enumerate(
            zip(table["source"].to_pylist(), table["agent"].to_pylist(), strict=True)
        )
        if source == AGENT and agent is not None and not family_key(agent)
    ]
    if blank:
        _refuse(
            store,
            prefix,
            name,
            expected,
            AGENT,
            f"{name}: row {blank[0]} has a blank `agent` (an agent verdict names its agent family)",
            raw,
        )
    return table


def _refuse(
    store: Storage, prefix: str, name: str, expected: str, declared: str, reason: str, raw: bytes
) -> NoReturn:
    """Append the refusal to `import-refusals.parquet` (append-only history), then fail the import with `reason`."""
    refusal = {
        "file": name,
        "expected_source": expected,
        "declared_source": declared,
        "reason": reason,
        "file_sha256": hashlib.sha256(raw).hexdigest(),
        "refused_at": datetime.now(UTC).isoformat(timespec="microseconds"),
    }
    history_key = f"{prefix}/{IMPORT_REFUSALS_FILE}"
    history = read_parquet(store, history_key).to_pylist() if store.stat(history_key) is not None else []
    history.append(refusal)
    _put_table(store, history_key, pa.Table.from_pylist(history, schema=IMPORT_REFUSALS_SCHEMA))
    raise DecisionInputError(reason)


def _rows_of(raw: bytes, batch: pa.Table, name: str, book: TagBook, run_id: str) -> list[dict[str, Any]]:
    # answer.py validates the agent runner's encoded bytes before it writes the file.
    return _checked_rows(_read_verdict_table(raw, name), batch, name, book, run_id)


def _checked_rows(
    table: pa.Table, batch: pa.Table, name: str, book: TagBook, run_id: str
) -> list[dict[str, Any]]:
    in_batch = {key_of(r): r for r in batch.select(["occurrence_id", "content_id", "concepts"]).to_pylist()}
    audit = is_audit_batch(batch)  # T-024: `keep` there means "the removal is wrong": no tag is asked for
    batch_id = set(batch["batch_id"].to_pylist())
    excluded = {a for row in batch["exclude_agents"].to_pylist() for a in row}
    digests = set(batch["inputs_digest"].to_pylist())
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for row in table.to_pylist():
        k = key_of(row)
        if k not in in_batch:
            raise DecisionInputError(f"{name}: occurrence {k} is not in the batch")
        if k in seen:
            raise DecisionInputError(f"{name}: occurrence {k} appears twice")
        seen.add(k)
        if row["batch_id"] not in batch_id:
            raise DecisionInputError(f"{name}: batch_id {row['batch_id']!r} is not the batch's")
        # a `keep` names a tag unless the item had no concept to choose from (a free-style item: contracts, `tags`)
        check_row(
            row, name=f"{name}: occurrence {k}", tags_required=bool(in_batch[k]["concepts"]) and not audit
        )
        if row["source"] == AGENT:
            if row["agent"] is None:
                raise DecisionInputError(f"{name}: occurrence {k}: an agent verdict names its `agent`")
            if family_barred([row["agent"]], excluded):
                raise DecisionInputError(
                    f"{name}: occurrence {k}: agent {row['agent']!r} wrote the answer key of this item (R-007)"
                )
        tags = list(row["tags"])
        if row["verdict"] == KEEP:
            mapped = [book.spelling(t) for t in tags]
            if any(m is None for m in mapped):
                bad = next(t for t, m in zip(tags, mapped, strict=True) if m is None)
                raise DecisionInputError(f"{name}: occurrence {k}: tag {bad!r} is not a keyword of this run")
            row["tags"] = book.distinct([m for m in mapped if m is not None])
        content_id = in_batch[k]["content_id"]  # what the judge saw: from the batch, never from the judge
        out.append(
            {
                **row,
                "run_id": run_id,
                "content_id": content_id,
                "inputs_digest": next(iter(digests)),
                "stage_hash": "",
            }
        )
    return out


def _import_audit(
    store: Storage,
    run_id: str,
    batches: dict[int, pa.Table],
    fresh: list[dict[str, Any]],
    stage_hash: str,
    report: ImportReport,
) -> None:
    """T-024: accumulate the audit verdicts in `audit_reviews` (a table S8 never reads: measurement only), then write the
    per-reason report of this run next to the batches. Same keys and merge rule as `agent_reviews`, so an import twice
    commits nothing; the report is a pure function of the batches and the effective verdicts, so it is rewritten with equal bytes."""
    shard = shard_id_for(AUDIT_STAGE, "all")
    state = store.read_state(AUDIT_STAGE, shard)
    existing: list[dict[str, Any]] = []
    if state is not None:
        key = next(f.key for f in state.files if f.key.rpartition("/")[2] == AUDIT_FILE)
        existing = store.read_table(state, key).to_pylist()
    rows_all = merged(existing, fresh)
    before = {stored_key(r): r for r in existing}
    report.audit_new = sum(1 for r in rows_all if before.get(stored_key(r)) != r)
    body = json.dumps(rows_all, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    digest = digest_parts("audit_reviews.input.v1", hashlib.sha256(body).hexdigest())
    if not store.resume_check(AUDIT_STAGE, shard, stage_hash, digest).done:
        with store.shard_writer(AUDIT_STAGE, shard, stage_hash, digest) as writer:
            writer.write_parquet(AUDIT_FILE, pa.Table.from_pylist(rows_all, schema=REVIEWS_SCHEMA))
        report.audit_committed = True
    if not batches:
        return
    batch_rows = [r for table in batches.values() for r in table.to_pylist()]
    mine = [r for r in rows_all if r["run_id"] == run_id]
    rows = report_rows(batch_rows, effective(mine, key=bound_key))
    prefix = review_prefix(run_id)
    # decision 395: the reasons whose removed rows have no thumbnail, written by the export of the run (none: no section)
    ukey = f"{prefix}/{UNAUDITABLE_FILE}"
    unauditable = read_parquet(store, ukey).to_pylist() if store.stat(ukey) is not None else []
    _put_table(store, f"{prefix}/{REPORT_PARQUET}", report_table(rows))
    _put(store, f"{prefix}/{REPORT_MARKDOWN}", report_markdown(run_id, rows, unauditable).encode("utf-8"))
    report.notes.append(f"audit report: {prefix}/{REPORT_MARKDOWN} ({len(rows)} reason(s))")


def import_verdicts(
    store: Storage,
    dsettings: DecisionSettings,
    rs: ReviewSettings,
    inputs: DecisionInputs,
    run_id: str,
) -> ImportReport:
    """Add the verdicts of every `verdicts-<n>.parquet` of the run to `agent_reviews`; nothing changes when the same files
    give the same accumulated rows."""
    report = ImportReport()
    prefix = review_prefix(run_id)
    batches = numbered(store, prefix, BATCH_FILE)
    stage_hash = digest_parts(
        "agent_reviews.stage.v2", rs.verdict_schema
    )  # v2: the table gained `content_id`
    audit_hash = digest_parts("audit_reviews.stage.v1", rs.verdict_schema)
    book = TagBook(inputs.concept_keywords(), dsettings.compare)
    fresh: list[dict[str, Any]] = []
    fresh_audit: list[
        dict[str, Any]
    ] = []  # T-024: verdicts on audit batches go to `audit_reviews`, never to S8's table
    audit_batches: dict[int, pa.Table] = {}
    for n in sorted(batches):
        table = read_parquet(store, batches[n])
        if is_audit_batch(table):
            audit_batches[n] = table
    fresh_receipts: list[dict[str, Any]] = []  # T-025 F1: provenance of the user-folder rows
    seen: set[tuple[str, int]] = set()
    ignored: list[str] = []
    for expected, n, name in sorted(verdict_files(store, prefix, rs.user_folder, ignored=ignored)):
        verdicts = _verdict_table(store, name, expected, prefix, rs.user_folder)
        if (expected, n) in seen:
            raise DecisionInputError(f"{name}: multiple {expected} verdict files answer batch {n}")
        seen.add((expected, n))
        if n not in batches:
            raise DecisionInputError(f"{name}: there is no batch-{n}.parquet of the same run to answer")
        table = audit_batches.get(n)
        batch = read_parquet(store, batches[n]) if table is None else table
        rows = _checked_rows(verdicts, batch, name, book, run_id)
        if table is not None:
            stamped = [{**r, "stage_hash": audit_hash} for r in rows]
            fresh_audit.extend(stamped)
            report.audit_files.append(name)
        else:
            stamped = [{**r, "stage_hash": stage_hash} for r in rows]
            fresh.extend(stamped)
        if expected == USER:  # T-025 F1: only this branch vouches that a row came through the user folder
            kind = RECEIPT_AUDIT if table is not None else RECEIPT_REVIEW
            fresh_receipts.extend({**r, "review_kind": kind, "file": name} for r in stamped)
        report.files.append(name)
    report.notes.extend(
        f"ignored verdict file outside the submission paths or naming contract: {key}"
        for key in sorted(ignored)
    )
    history_key = f"{prefix}/{IMPORT_REFUSALS_FILE}"
    if store.stat(history_key) is not None:
        report.notes.append(f"earlier source refusals are recorded in {history_key}")
    report.n_rows = len(fresh)
    report.audit_rows = len(fresh_audit)
    if audit_batches or fresh_audit:
        _import_audit(store, run_id, audit_batches, fresh_audit, audit_hash, report)
    existing = inputs.verdicts()
    rows_all = merged(existing, fresh)
    before = {stored_key(r): r for r in existing}
    report.n_new = sum(1 for r in rows_all if before.get(stored_key(r)) != r)
    report.n_unsure = sum(1 for r in rows_all if r["verdict"] == UNSURE)
    body = json.dumps(rows_all, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    digest = digest_parts("agent_reviews.input.v1", hashlib.sha256(body).hexdigest())
    shard = shard_id_for(REVIEWS_STAGE, "all")
    verdict = store.resume_check(REVIEWS_STAGE, shard, stage_hash, digest)
    if not verdict.done:
        table = pa.Table.from_pylist(rows_all, schema=REVIEWS_SCHEMA)
        with store.shard_writer(REVIEWS_STAGE, shard, stage_hash, digest) as writer:
            writer.write_parquet(REVIEWS_FILE, table)
        report.committed = True
    # T-025 F1, R1-1: the receipts are published last, only once every read, validation and write above succeeded (a
    # refused import leaves them unchanged), and also on the done path, so re-importing a moved legacy file that changes
    # no stored row still records its user-path provenance. A failure here leaves verdicts without receipts: unverified
    # (fail-safe) until the next import records them. `agent_reviews` and its digest are unchanged.
    record_receipts(store, fresh_receipts, digest_parts("user_path_receipts.stage.v1", rs.verdict_schema))
    return report
