"""Agent review of the concept tree (R-015, R-034, decision 72): the pipeline exports batches, agent CLIs judge them,
the verdicts are imported and the effective graph changes with them.

What goes to review (PM answer 2, T-010): the pairs of every contradiction (`graph.py`) whose label is still the
model's, and every pair that has no label (its call was refused, invalid or malformed). Nothing else: a whole-graph
check would cost as many reviews as there are pairs. A pair a person or an agent has already judged (`unsure`
included) is never sent again.

Files, under `review/<run_id>/concept-tree/<source slug>/` (outside the shard folders, like every review hand-off):
`batch-<n>.parquet` written here and `verdicts-<n>.parquet` written by whoever judged batch `n`. A pair that an earlier
batch of the same run already holds is not exported twice; new batches continue the numbering, so a verdict file always
belongs to the batch of the same number."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from curation.review_paths import CONCEPT_TREE
from curation.storage import Storage
from curation.storage.tables import write_parquet

from ..compute import commit_shard
from ..errors import ConceptsInputError
from ..plan import digest_of
from .graph import contradicted_pairs, find_contradictions
from .merge import labels_of, merge_decisions, settled_pairs
from .plan import TreeInputs, review_slug, verdicts_shard_id, verdicts_stage_hash
from .reader import (
    TreeChain,
    TreeSource,
    read_calls,
    read_pairs,
    read_relations,
    read_verdicts,
    read_verdicts_checked,
)
from .relations import (
    FILE_VERDICTS,
    SOURCE_AGENT,
    SOURCE_MODEL,
    SOURCE_USER,
    STAGE_VERDICTS,
    UNSURE,
    VERDICTS_SCHEMA,
)

S = pa.string()
REASON_UNLABELLED = (
    "unlabelled"  # protocol-bound: a review reason besides the contradiction kinds of graph.py
)
BATCH_SCHEMA = pa.schema(
    [
        pa.field("batch_id", S, nullable=False),
        pa.field(
            "a", pa.int32(), nullable=False
        ),  # the lower ordinal; the verdict says how `a` relates to `b`
        pa.field("b", pa.int32(), nullable=False),
        pa.field("a_folder", S, nullable=False),
        pa.field("a_keywords", pa.list_(S), nullable=False),
        pa.field("a_description", S),
        pa.field("b_folder", S, nullable=False),
        pa.field("b_keywords", pa.list_(S), nullable=False),
        pa.field("b_description", S),
        pa.field("model_relation", S),  # the model's label, null when the pair has none
        pa.field("model_status", S),  # the status of the pair's call (`concept_relation_calls.status`)
        pa.field("reasons", pa.list_(S), nullable=False),  # unlabelled and/or the contradiction kinds
        pa.field("cosine", pa.float32(), nullable=False),
        pa.field("inputs_digest", S, nullable=False),
    ]
)
VERDICT_COLUMNS = tuple(
    f.name
    for f in VERDICTS_SCHEMA
    if f.name not in {"run_id", "inputs_digest", "stage_hash"}  # filled by the import, not by the judge
)
_BATCH_FILE = re.compile(r"batch-([0-9]+)\.parquet")
_VERDICT_FILE = re.compile(r"verdicts-([0-9]+)\.parquet")
JUDGES = (SOURCE_AGENT, SOURCE_USER)  # protocol-bound: who may sign a verdict


def review_prefix(run_id: str, source_id: str) -> str:
    return f"review/{run_id}/{CONCEPT_TREE}/{review_slug(source_id)}"


def _numbered(store: Storage, prefix: str, pattern: re.Pattern[str]) -> dict[int, str]:
    found: dict[int, str] = {}
    for page in store.list_pages(prefix):
        for item in page.items:
            folder, _, name = item.key.rpartition("/")
            m = pattern.fullmatch(name)
            if m and folder == prefix:
                found[int(m.group(1))] = item.key
    return found


def _by_pair(table: pa.Table, column: str) -> dict[tuple[int, int], Any]:
    return dict(
        zip(
            zip(table["a"].to_pylist(), table["b"].to_pylist(), strict=True),
            table[column].to_pylist(),
            strict=True,
        )
    )


def _read(store: Storage, key: str) -> pa.Table:
    return pq.read_table(pa.BufferReader(store.backend.read(key)))


def pairs_for_review(
    store: Storage, inputs: TreeInputs, chain: TreeChain
) -> tuple[dict[tuple[int, int], list[str]], pa.Table]:
    """pair -> reasons for every pair that needs a judge now, and the calls table (for the status column)."""
    relations = read_relations(store, chain)
    verdicts = read_verdicts(store, inputs, chain.src)
    decisions = merge_decisions(relations, [verdicts])
    judged = settled_pairs([verdicts])
    wanted: dict[tuple[int, int], list[str]] = {}
    doubt = contradicted_pairs(find_contradictions(labels_of(decisions), chain.src.n_concepts))
    for pair, kinds in doubt.items():
        if decisions[pair].source == SOURCE_MODEL and pair not in judged:
            wanted[pair] = list(kinds)
    pairs = read_pairs(store, chain)
    for a, b in zip(pairs["a"].to_pylist(), pairs["b"].to_pylist(), strict=True):
        if (a, b) not in decisions and (a, b) not in judged:
            wanted[(a, b)] = [REASON_UNLABELLED]
    return dict(sorted(wanted.items())), read_calls(store, chain)


def export_review(store: Storage, inputs: TreeInputs, chain: TreeChain, run_id: str) -> list[str]:
    """Write the review batches of this run that are still missing; returns the keys written."""
    wanted, calls = pairs_for_review(store, inputs, chain)
    prefix = review_prefix(run_id, chain.src.source_id)
    held = _numbered(store, prefix, _BATCH_FILE)
    already: set[tuple[int, int]] = set()
    for key in held.values():
        t = _read(store, key)
        current = set(t["inputs_digest"].to_pylist()) == {chain.src.digest}
        if current:  # a batch for older text answers nothing now
            already.update(zip(t["a"].to_pylist(), t["b"].to_pylist(), strict=True))
    todo = [p for p in wanted if p not in already]
    if not todo:
        return []
    infos = chain.src.infos
    pairs = read_pairs(store, chain)
    cosine = _by_pair(pairs, "cosine")
    status = _by_pair(calls, "status")
    model = _by_pair(read_relations(store, chain), "relation")
    written: list[str] = []
    n = max(held, default=0)
    size = inputs.tree.review_batch_pairs
    for start in range(0, len(todo), size):
        n += 1
        chunk = todo[start : start + size]
        rows: dict[str, list[Any]] = {f.name: [] for f in BATCH_SCHEMA}
        for a, b in chunk:
            ca, cb = infos[a], infos[b]
            for name, value in (
                ("batch_id", str(n)),
                ("a", a),
                ("b", b),
                ("a_folder", ca.folder),
                ("a_keywords", list(ca.keywords)),
                ("a_description", ca.description),
                ("b_folder", cb.folder),
                ("b_keywords", list(cb.keywords)),
                ("b_description", cb.description),
                ("model_relation", model.get((a, b))),
                ("model_status", status.get((a, b))),
                ("reasons", wanted[(a, b)]),
                ("cosine", cosine[(a, b)]),
                ("inputs_digest", chain.src.digest),
            ):
                rows[name].append(value)
        key = f"{prefix}/batch-{n}.parquet"
        writer = store.open_writer(key)
        try:
            write_parquet(writer, pa.table(rows, schema=BATCH_SCHEMA))
            writer.commit()
        except BaseException:
            writer.abort()
            raise
        written.append(key)
    return written


# ---- import -----------------------------------------------------------------------------------------------------
@dataclass
class ImportReport:
    committed: bool = False
    files: list[str] = field(default_factory=list)  # verdict files read
    skipped: list[str] = field(default_factory=list)  # verdict files whose batch is for older concept text
    n_new: int = 0  # rows new or changed since the last import
    n_unsure: int = 0
    notes: list[str] = field(default_factory=list)


def _current_batches(store: Storage, batches: dict[int, str], digest: str) -> list[int]:
    """The numbers of the batches of this run that were exported for the current concept text."""
    return [
        n for n, key in batches.items() if set(_read(store, key)["inputs_digest"].to_pylist()) == {digest}
    ]


def _verdict_rows(
    table: pa.Table,
    batch: pa.Table,
    name: str,
    allowed: Sequence[str],
    run_id: str,
    digest: str,
    stage_hash: str,
) -> list[dict[str, Any]]:
    """The verdict rows of one file, checked against the batch it answers. Anything wrong is refused with the file
    named: a verdict is final evidence and is never repaired by guessing."""
    missing = [c for c in VERDICT_COLUMNS if c not in table.column_names]
    extra = [c for c in table.column_names if c not in VERDICT_COLUMNS]
    if missing or extra:
        raise ConceptsInputError(
            f"{name}: columns must be exactly {list(VERDICT_COLUMNS)} (missing {missing}, unexpected {extra})"
        )
    batch_ids = set(batch["batch_id"].to_pylist())
    exported = set(zip(batch["a"].to_pylist(), batch["b"].to_pylist(), strict=True))
    seen: set[tuple[int, int]] = set()
    rows: list[dict[str, Any]] = []
    for row in table.to_pylist():
        pair = (row["a"], row["b"])
        if pair not in exported:
            raise ConceptsInputError(f"{name}: pair {pair} is not in the batch")
        if pair in seen:
            raise ConceptsInputError(f"{name}: pair {pair} appears twice")
        seen.add(pair)
        if row["batch_id"] not in batch_ids:
            raise ConceptsInputError(f"{name}: batch_id {row['batch_id']!r} is not the batch's")
        if row["verdict"] != UNSURE and row["verdict"] not in allowed:
            raise ConceptsInputError(
                f"{name}: verdict {row['verdict']!r} of pair {pair} is not one of {[*allowed, UNSURE]}"
            )
        if row["source"] not in JUDGES:
            raise ConceptsInputError(
                f"{name}: source {row['source']!r} of pair {pair} is not one of {list(JUDGES)}"
            )
        rows.append({**row, "run_id": run_id, "inputs_digest": digest, "stage_hash": stage_hash})
    return rows


def import_verdicts(store: Storage, inputs: TreeInputs, src: TreeSource, run_id: str) -> ImportReport:
    """Read every `verdicts-<n>.parquet` of the run, add the rows to the verdicts the source already holds and commit
    the shard. Idempotent: the same files give the same table and no second commit. One importer per source at a
    time (decision 92: the verdict shard has one writer)."""
    report = ImportReport()
    prefix = review_prefix(run_id, src.source_id)
    batches = _numbered(store, prefix, _BATCH_FILE)
    files = _numbered(store, prefix, _VERDICT_FILE)
    stage_hash = verdicts_stage_hash(inputs)
    fresh: list[dict[str, Any]] = []
    digests: list[str] = []
    for n in sorted(files):
        if n not in batches:
            raise ConceptsInputError(f"{files[n]}: there is no batch-{n}.parquet of the same run to answer")
        batch = _read(store, batches[n])
        if set(batch["inputs_digest"].to_pylist()) != {src.digest}:
            # The judge answered a batch that was exported for older concept text: its verdicts say nothing about the
            # current pairs. The file is skipped and counted; the valid files of the run are still imported.
            report.skipped.append(files[n])
            report.notes.append(
                f"{files[n]}: its batch was written for other concept text than the current one; skipped "
                f"(the current batches of this run are {sorted(_current_batches(store, batches, src.digest))})"
            )
            continue
        raw = store.backend.read(files[n])
        digests.append(hashlib.sha256(raw).hexdigest())
        table = pq.read_table(pa.BufferReader(raw))
        fresh.extend(
            _verdict_rows(
                table,
                batch,
                files[n],
                inputs.tree.relations,
                run_id,
                src.digest,
                stage_hash,
            )
        )
        report.files.append(files[n])
    current, stale = read_verdicts_checked(store, inputs, src)
    if (
        stale
    ):  # verdicts of earlier concept text or relations: never applied, replaced here even when nothing is new
        report.notes.append(
            f"{stale} earlier verdict rows were written for other concept text or relations and were dropped"
        )
    keyed = {(r["run_id"], r["batch_id"], r["a"], r["b"]): r for r in current.to_pylist()}
    before = dict(keyed)
    for row in fresh:
        key = (row["run_id"], row["batch_id"], row["a"], row["b"])
        if before.get(key) == row:
            continue  # the same verdict again: nothing changes
        keyed.pop(key, None)  # a changed verdict moves to the end: the later one wins
        keyed[key] = row
    if keyed == before and not stale:
        return report
    report.n_new = sum(1 for k, v in keyed.items() if before.get(k) != v)
    report.n_unsure = sum(1 for r in keyed.values() if r["verdict"] == UNSURE)
    table = pa.Table.from_pylist(list(keyed.values()), schema=VERDICTS_SCHEMA)
    digest = digest_of("concept-verdicts", src.digest, run_id, *digests)
    commit_shard(
        store, STAGE_VERDICTS, verdicts_shard_id(src.source_id), stage_hash, digest, {FILE_VERDICTS: table}
    )
    report.committed = True
    return report
