"""Verdict import (R-034, decision 72): read every `verdicts-<n>.parquet` of a run, check it against the batch of the same
number and add the rows to `agent_reviews`. Idempotent and order independent: the accumulated rows are keyed by (run,
batch, occurrence) and sorted, so importing the same files again, or the files in another order, commits nothing and a
changed file commits the same bytes whatever came first. One importer at a time (decision 92: the shard has one writer).

Refused, with the file named (a verdict is final evidence and is never repaired by guessing): other columns than the
contract's, an occurrence outside the batch or repeated, a `batch_id` that is not the batch's, an unknown verdict or
source, `keep` without tags (unless the batch row lists no concept: a free-style item) or tags that are not keywords of the
run, an agent verdict without its agent name, a verdict whose `agent` is listed in the batch's `exclude_agents` (R-007), and a
verdict file with no batch. Each stored verdict carries the batch row's `content_id`: S8 applies it only to that content."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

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
    check_row,
    key_of,
    merged,
)
from curation.storage import Storage, shard_id_for

from .export import BATCH_FILE, VERDICT_FILE, numbered, read_parquet, review_prefix
from .settings import ReviewSettings


@dataclass(slots=True)
class ImportReport:
    committed: bool = False
    files: list[str] = field(default_factory=list)  # verdict files read
    n_rows: int = 0  # rows in those files
    n_new: int = 0  # accumulated rows new or changed by this import
    n_unsure: int = 0
    notes: list[str] = field(default_factory=list)


def _rows_of(raw: bytes, batch: pa.Table, name: str, book: TagBook, run_id: str) -> list[dict[str, Any]]:
    try:
        table = pq.read_table(pa.BufferReader(raw))
    except (pa.ArrowException, OSError) as exc:
        raise DecisionInputError(f"{name}: not a readable Parquet file ({exc})") from exc
    if list(table.column_names) != list(JUDGE_COLUMNS):
        raise DecisionInputError(
            f"{name}: columns must be exactly {list(JUDGE_COLUMNS)}, got {list(table.column_names)}"
        )
    try:
        table = table.cast(JUDGE_SCHEMA)
    except (pa.ArrowException, ValueError) as exc:
        raise DecisionInputError(f"{name}: a column has the wrong type ({exc})") from exc
    in_batch = {key_of(r): r for r in batch.select(["occurrence_id", "content_id", "concepts"]).to_pylist()}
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
        check_row(row, name=f"{name}: occurrence {k}", tags_required=bool(in_batch[k]["concepts"]))
        if row["source"] == AGENT:
            if row["agent"] is None:
                raise DecisionInputError(f"{name}: occurrence {k}: an agent verdict names its `agent`")
            if row["agent"] in excluded:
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
    files = numbered(store, prefix, VERDICT_FILE)
    stage_hash = digest_parts(
        "agent_reviews.stage.v2", rs.verdict_schema
    )  # v2: the table gained `content_id`
    book = TagBook(inputs.concept_keywords(), dsettings.compare)
    fresh: list[dict[str, Any]] = []
    for n in sorted(files):
        if n not in batches:
            raise DecisionInputError(f"{files[n]}: there is no batch-{n}.parquet of the same run to answer")
        rows = _rows_of(store.backend.read(files[n]), read_parquet(store, batches[n]), files[n], book, run_id)
        fresh.extend({**r, "stage_hash": stage_hash} for r in rows)
        report.files.append(files[n])
    report.n_rows = len(fresh)
    existing = inputs.verdicts()
    rows_all = merged(existing, fresh)
    before = {(r["run_id"], r["batch_id"], *key_of(r)): r for r in existing}
    report.n_new = sum(1 for r in rows_all if before.get((r["run_id"], r["batch_id"], *key_of(r))) != r)
    report.n_unsure = sum(1 for r in rows_all if r["verdict"] == UNSURE)
    body = json.dumps(rows_all, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    digest = digest_parts("agent_reviews.input.v1", hashlib.sha256(body).hexdigest())
    shard = shard_id_for(REVIEWS_STAGE, "all")
    verdict = store.resume_check(REVIEWS_STAGE, shard, stage_hash, digest)
    if verdict.done:
        return report
    table = pa.Table.from_pylist(rows_all, schema=REVIEWS_SCHEMA)
    with store.shard_writer(REVIEWS_STAGE, shard, stage_hash, digest) as writer:
        writer.write_parquet(REVIEWS_FILE, table)
    report.committed = True
    return report
