"""The concept tree of S3 for every folder-mode source: neighbour pairs, one labelling request per pair, resumable per
block of pairs, then the contradictions and the agent review batches.

Per source (each step commits its own shard, so a killed run resumes at the first unfinished one, R-031):
1. the neighbour pairs, one shard (`concept_pairs`): the K nearest concepts of every concept by text embedding, never all
   pairs, each unordered pair once with a < b;
2. the labels, one shard per block of `concepts.tree.pair_block` pairs (`concept_relations` and
   `concept_relation_calls`): the `relation_labeler` role answers each pair through the S7 client;
3. when every block is committed: the contradictions of the effective graph and, with `concepts.tree.agent_review`,
   the review batches (contradictions and pairs with no label; `review.py`).

A block is committed only when every pair of it has an outcome of its own: a label, or a recorded failure (refused,
invalid answer, malformed body, a 4xx rejection of that pair) that is counted and never repaired. A budget, quota, key
(401, 402, 403), transport or provider-outage stop
leaves the block uncommitted and ends the stage cleanly; the calls already paid for that block are paid again on the
rerun (the ledger gives no refunds), which is the price of `pair_block` (profile value: a small block loses less).
Blocks run one after the other; the requests of one block run concurrently through the client's pool
(`vlm.backends.<name>.max_concurrency`).

The parent owns no result: every result is a committed shard, found again from storage by `open_tree`."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow as pa

from curation.storage import ShardState, Storage
from curation.vlm import MalformedResponse, Outcome, ProviderRejected, VlmClient, VlmRequest, VlmResult
from curation.vlm.client import BACKEND_STOP_STATUSES
from curation.vlm.types import OK

from ..compute import commit_shard
from ..errors import ConceptsStale
from ..inputs import file_key, read_listed_table
from ..loader import pool_mats
from ..queries import KIND_KEYWORD
from ..tables import FILE_TEXT, vectors_of
from .graph import Contradiction, find_contradictions
from .merge import labels_of, merge_decisions
from .neighbors import find_neighbors
from .pairs import canonical_pairs
from .paths import check_paths
from .plan import (
    CODE_VERSION,
    ConceptInfo,
    TreeInputs,
    backend_identity,
    block_digest,
    block_shard_id,
    blocks_of,
    pairs_digest,
    pairs_shard_id,
    pairs_stage_hash,
    relations_stage_hash,
)
from .prompt import build_prompt
from .reader import (
    TreeChain,
    TreeSource,
    locate,
    open_tree,
    pairs_state,
    read_relations,
    read_verdicts_checked,
)
from .relations import (
    CALLS_SCHEMA,
    FILE_CALLS,
    FILE_PAIRS,
    FILE_REASK,
    FILE_RELATIONS,
    FILE_REPORT,
    REASK_STATUSES,
    RELATIONS_SCHEMA,
    STAGE_PAIRS,
    STAGE_RELATIONS,
    STATUS_MALFORMED,
    STATUS_NOT_ALLOWED,
    STATUS_OK,
    STATUS_REJECTED,
    relation_rows,
)
from .review import export_review

SKIP_SINGLE_CONCEPT = (
    "single_concept"  # protocol-bound: the reason in the report of a source with one concept
)
NO_ANSWER_NOTE = "no request of this run has been answered yet: check the endpoint and the model"
# Resume reasons that mean committed work exists but no longer matches (everything else is "never ran").
RECOMPUTE_REASONS = ("stage_hash_mismatch", "input_digest_mismatch")


@dataclass
class TreeSourceReport:
    source_id: str
    n_concepts: int = 0
    n_pairs: int = 0
    engine: str = ""
    n_blocks: int = 0
    pairs_done_before: bool = False
    blocks_done_before: int = 0
    blocks_ran: int = 0
    blocks_reasked: int = (
        0  # committed blocks recommitted because failures recorded against another backend were asked again
    )
    n_reasked: int = 0  # pairs asked again for that reason
    n_labelled: int = 0  # model rows in the committed blocks of this run
    n_unlabelled: int = (
        0  # pairs without a label in the blocks of this run (their calls are in the audit table)
    )
    calls_sent: int = 0  # attempts that reached the transport in this run, probe included
    skipped: str | None = None  # why the source has no pairs (`single_concept`)
    stopped: str | None = None  # the error that stopped the stage, with the block left uncommitted
    contradictions: list[Contradiction] = field(default_factory=list)
    review_batches: list[str] = field(default_factory=list)  # keys written this run
    client_warnings: list[str] = field(default_factory=list)  # distinct warnings of the client's life
    notes: list[str] = field(default_factory=list)


@dataclass
class TreeReport:
    sources: dict[str, TreeSourceReport] = field(default_factory=dict)

    @property
    def stopped(self) -> bool:
        return any(r.stopped for r in self.sources.values())


class _Stop(Exception):
    """A request ended with an error that no other request can fix: the block is not committed."""

    def __init__(self, error: Exception, note: str = "") -> None:
        super().__init__(f"{type(error).__name__}: {error}" + (f" ({note})" if note else ""))


def concept_vectors(store: Storage, inputs: TreeInputs, src: TreeSource) -> np.ndarray:
    """One unit vector per concept: the normalised mean of its query kinds (name, name and description). Only the
    text tower's own output is used; the tree never touches an image."""
    n = src.n_concepts
    dim = int(inputs.settings.text.output_dim or 0)
    table = read_listed_table(store, src.text, FILE_TEXT, ["concept_ordinal", "kind", "vector"])
    vectors = vectors_of(table["vector"], dim)
    by_kind: dict[str, np.ndarray] = {}
    for i, (kind, ordinal) in enumerate(
        zip(table["kind"].to_pylist(), table["concept_ordinal"].to_pylist(), strict=True)
    ):
        if kind == KIND_KEYWORD:
            continue
        by_kind.setdefault(kind, np.zeros((n, dim), np.float32))[ordinal] = vectors[i]
    if not by_kind or any(not np.any(m, axis=1).all() for m in by_kind.values()):
        raise ConceptsStale("concept_text lacks a vector for some concept")
    return pool_mats(by_kind, "mean")[0]


def run_concept_tree(store: Storage, inputs: TreeInputs, client: VlmClient, *, run_id: str) -> TreeReport:
    """The concept tree of every folder-mode source. `client` is an S7 client built for `inputs.vlm`. The refusals of
    the inputs (S3 not current, a role the tree cannot use) come before any request is sent."""
    report = TreeReport()
    located = [(s, locate(store, inputs, s)) for s in inputs.settings.sources]
    check_paths(store, [s.id for s, _ in located], run_id)  # before any request is paid
    for source, src in located:
        rep = report.sources[source.id] = TreeSourceReport(source.id, n_concepts=src.n_concepts)
        if report.stopped:
            rep.notes.append("not started: an earlier source stopped the stage")
            continue
        _run_source(store, inputs, client, src, rep, run_id)
    return report


def _run_source(
    store: Storage, inputs: TreeInputs, client: VlmClient, src: TreeSource, rep: TreeSourceReport, run_id: str
) -> None:
    tree = inputs.tree
    pairs = _ensure_pairs(store, inputs, src, rep)
    with store.open_parquet(pairs, file_key(pairs, FILE_PAIRS)) as pf:
        rep.n_pairs = int(pf.metadata.num_rows)
    if src.n_concepts < 2:
        rep.skipped = SKIP_SINGLE_CONCEPT
        return
    blocks = blocks_of(rep.n_pairs, tree.pair_block)
    rep.n_blocks = len(blocks)
    hash_ = relations_stage_hash(inputs)
    backend_id = backend_identity(inputs)
    todo: list[tuple[int, int, str, str, ShardState | None]] = []  # (lo, hi, shard, digest, state to repair)
    recompute: dict[str, int] = {}
    for lo, hi in blocks:
        shard = block_shard_id(src.source_id, lo, hi)
        digest = block_digest(pairs.attempt_id, src.digest, lo, hi)
        verdict = store.resume_check(STAGE_RELATIONS, shard, hash_, digest)
        if not verdict.done:
            todo.append((lo, hi, shard, digest, None))
            if verdict.reason in RECOMPUTE_REASONS:
                recompute[verdict.reason] = recompute.get(verdict.reason, 0) + 1
            continue
        rep.blocks_done_before += 1
        if verdict.state is not None and _asked_another_backend(store, verdict.state, backend_id):
            todo.append((lo, hi, shard, digest, verdict.state))
    if recompute:
        why = ", ".join(f"{n} {reason}" for reason, n in sorted(recompute.items()))
        rep.notes.append(
            f"committed label blocks are asked again because they no longer match the inputs ({why}): the profile, the "
            f"concept text, the pairs or the stage code version ({CODE_VERSION}) changed since they were committed"
        )
    if todo:
        ab = read_listed_table(store, pairs, FILE_PAIRS, ["a", "b"])
        pair_list = list(zip(ab["a"].to_pylist(), ab["b"].to_pylist(), strict=True))
        proof = _Proof()
        for lo, hi, shard, digest, held in todo:
            try:
                if held is None:
                    tables = _label_block(inputs, client, src.infos, pair_list[lo:hi], hash_, rep, proof)
                else:
                    tables = _reask_block(
                        store, inputs, client, src, held, pair_list[lo:hi], hash_, rep, proof
                    )
            except _Stop as stop:
                rep.stopped = str(stop)
                break
            blobs = _reask_marker(tables[FILE_CALLS], backend_id)
            commit_shard(store, STAGE_RELATIONS, shard, hash_, digest, tables, blobs)
            if held is None:
                rep.blocks_ran += 1
            else:
                rep.blocks_reasked += 1
        rep.client_warnings = sorted({f"{b}:{w.code}:{w.field or ''}" for b, w in client.run_warnings()})
    if rep.stopped:
        return
    chain = open_tree(store, inputs, src.source_id)
    _contradictions_and_review(store, inputs, chain, rep, run_id)


def _asked_another_backend(store: Storage, state: ShardState, backend_id: str) -> bool:
    """True for a committed block that holds failures a backend fault could have caused (`REASK_STATUSES`) and that
    were recorded against another backend identity than the current one. Blocks without failures carry no marker."""
    name = next((f.key for f in state.files if f.key.rpartition("/")[2] == FILE_REASK), None)
    if name is None:
        return False
    marker = json.loads(store.read_listed(state, name).decode("utf-8"))
    return bool(marker["backend_id"] != backend_id)


def _reask_marker(calls: pa.Table, backend_id: str) -> dict[str, bytes]:
    """The marker blob of a block, present when any pair of it ended in a status of `REASK_STATUSES`."""
    if not any(s in REASK_STATUSES for s in calls["status"].to_pylist()):
        return {}
    return {FILE_REASK: json.dumps({"backend_id": backend_id}, sort_keys=True).encode("utf-8")}


def _reask_block(
    store: Storage,
    inputs: TreeInputs,
    client: VlmClient,
    src: TreeSource,
    held: ShardState,
    block: Sequence[tuple[int, int]],
    stage_hash: str,
    rep: TreeSourceReport,
    proof: _Proof,
) -> Mapping[str, pa.Table]:
    """The tables of a committed block with its re-askable failures asked again. Every answer the block holds stays as
    it is (an answer does not depend on the URL it came from); only the pairs whose failure was recorded against
    another backend identity are sent, and their new rows replace the old ones."""
    backend_id = backend_identity(inputs)
    relations = read_listed_table(store, held, FILE_RELATIONS).cast(RELATIONS_SCHEMA)
    calls = read_listed_table(store, held, FILE_CALLS).cast(CALLS_SCHEMA)
    stale = {
        (a, b)
        for a, b, status, held_id in zip(
            calls["a"].to_pylist(),
            calls["b"].to_pylist(),
            calls["status"].to_pylist(),
            calls["backend_id"].to_pylist(),
            strict=True,
        )
        if status in REASK_STATUSES and held_id != backend_id
    }
    asked = [p for p in block if p in stale]
    rep.n_reasked += len(asked)
    fresh = _label_block(inputs, client, src.infos, asked, stage_hash, rep, proof)
    keep = pa.array(
        [(a, b) not in stale for a, b in zip(calls["a"].to_pylist(), calls["b"].to_pylist(), strict=True)]
    )
    order = [("a", "ascending"), ("b", "ascending")]
    return {
        FILE_RELATIONS: pa.concat_tables([relations, fresh[FILE_RELATIONS]]).sort_by(order),
        FILE_CALLS: pa.concat_tables([calls.filter(keep), fresh[FILE_CALLS]]).sort_by(order),
    }


def _ensure_pairs(store: Storage, inputs: TreeInputs, src: TreeSource, rep: TreeSourceReport) -> ShardState:
    tree = inputs.tree
    shard = pairs_shard_id(src.source_id)
    hash_ = pairs_stage_hash(inputs.settings, tree, src.n_concepts)
    digest = pairs_digest(src.text.attempt_id, src.digest)
    if store.resume_check(STAGE_PAIRS, shard, hash_, digest).done:
        rep.pairs_done_before = True
    else:
        vectors = concept_vectors(store, inputs, src)
        _, ids, engine = find_neighbors(vectors, tree)
        table = canonical_pairs(vectors, ids, hash_, tree.search.block_rows * max(1, ids.shape[1]))
        report = {
            "source_id": src.source_id,
            "n_concepts": src.n_concepts,
            "neighbors_asked": tree.neighbors,
            "neighbors_used": int(ids.shape[1]),
            "engine": engine,
            "n_pairs": table.num_rows,
            "reason": SKIP_SINGLE_CONCEPT if src.n_concepts < 2 else None,
        }
        blob = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8")
        commit_shard(store, STAGE_PAIRS, shard, hash_, digest, {FILE_PAIRS: table}, {FILE_REPORT: blob})
    state = pairs_state(store, inputs, src)
    rep.engine = json.loads(store.read_listed(state, file_key(state, FILE_REPORT)).decode("utf-8"))["engine"]
    return state


@dataclass
class _Proof:
    """Whether any request of this run has been answered (a result of any status, `refused` and `schema_invalid`
    included). A 4xx or malformed body is believed to be about one pair only after that: before it, a wrong route and a
    poison pair look the same (`_ask`)."""

    answered: bool = False


def _label_block(
    inputs: TreeInputs,
    client: VlmClient,
    infos: Sequence[ConceptInfo],
    block: Sequence[tuple[int, int]],
    stage_hash: str,
    rep: TreeSourceReport,
    proof: _Proof,
) -> Mapping[str, pa.Table]:
    """Ask the role about every pair of `block` and return the tables of the shard, or raise `_Stop`."""
    tree = inputs.tree
    requests = [
        VlmRequest(
            request_id=f"tree:{a}:{b}",
            role=tree.role,
            prompt_text=build_prompt(
                infos[a].keywords,
                infos[a].description,
                infos[b].keywords,
                infos[b].description,
                tree.relations,
            ),
        )
        for a, b in block
    ]
    outcomes = _ask(client, requests, rep, proof)
    backend_id = backend_identity(inputs)
    answers: list[Mapping[str, Any] | None] = []
    calls: list[dict[str, Any]] = []
    for (a, b), outcome in zip(block, outcomes, strict=True):
        row, answer = _classify(inputs, outcome, a, b, stage_hash, backend_id)
        calls.append(row)
        answers.append(answer)
    rep.n_labelled += sum(1 for x in answers if x is not None)
    rep.n_unlabelled += sum(1 for x in answers if x is None)
    cols = {f.name: [r[f.name] for r in calls] for f in CALLS_SCHEMA}
    return {
        FILE_RELATIONS: relation_rows(block, answers, stage_hash),
        FILE_CALLS: pa.table(cols, schema=CALLS_SCHEMA),
    }


def _pair_failure(outcome: Outcome) -> str | None:
    """The status of a failure that belongs to this pair alone, else None; valid only for a role that has answered in
    this run (`_ask` guarantees it before it returns). Only an attempt that reached the transport can be the pair's own:
    an error with no attempt is the client handing another request's error on (a tripped breaker). Per pair: a 2xx body
    of the wrong shape, and a 4xx answer other than the statuses that refuse the whole backend (400, 404, 413, 422 ...:
    the same text is rejected on every rerun). Stage-wide, so never here: budget, ledger, key, 401/402/403, 3xx, rate
    limit or outage after the retries, transport, configuration and bugs."""
    error = outcome.error
    if error is None or outcome.attempts_sent < 1:
        return None
    if isinstance(error, MalformedResponse):
        return STATUS_MALFORMED
    if (
        isinstance(error, ProviderRejected)
        and 400 <= error.status < 500
        and error.status not in BACKEND_STOP_STATUSES
    ):
        return STATUS_REJECTED
    return None


def _ask(
    client: VlmClient, requests: Sequence[VlmRequest], rep: TreeSourceReport, proof: _Proof
) -> list[Outcome]:
    """One outcome per request, or `_Stop`. Until some request of this run has been answered, the pairs are asked one
    alone, in order (the first of a role is the capability probe anyway). A failure that looks like the pair's own (a
    4xx, a malformed body) is held, because a wrong route or a wrong model fails the same way; the next pair is asked.
    An answer proves the role (`proof.answered`), the held failures are then the pairs' own and the rest of the block
    runs concurrently. A block with no answer at all stops the stage with nothing committed: a wrong backend costs at
    most one block of calls (`pair_block`, the documented price of a stop), and a poison text shared by several
    leading pairs (two folders with the same concept text) cannot stall the stage, which a fixed count of held
    failures would. The proof comes from answers of this run only, never from a stored probe record, which holds no
    base URL. Any other error (budget, key, outage, transport, a bug) stops at once."""
    outcomes: list[Outcome] = []
    rest = list(requests)
    held: Exception | None = None
    while rest and not proof.answered:
        got = client.run(rest[:1])
        rep.calls_sent += got[0].attempts_sent
        outcomes.append(got[0])
        rest = rest[1:]
        failure = got[0].error
        if failure is None:
            proof.answered = True
            continue
        if _pair_failure(got[0]) is None:
            raise _Stop(failure)
        held = failure
    if held is not None and not proof.answered:  # the block ran out of pairs before one was answered
        raise _Stop(held, NO_ANSWER_NOTE)
    if rest:
        got = client.run(rest)
        rep.calls_sent += sum(o.attempts_sent for o in got)
        outcomes.extend(got)
    return outcomes


def _classify(
    inputs: TreeInputs,
    outcome: Outcome,
    a: int,
    b: int,
    stage_hash: str,
    backend_id: str,
) -> tuple[dict[str, Any], Mapping[str, Any] | None]:
    """One pair: its audit row and its answer (None when there is no usable label). Raises `_Stop` for an error that
    only a later run can fix (budget, quota, key, provider outage, transport, a bug). `_ask` has already proven the
    role, so a 4xx or malformed body here is the pair's own (`_pair_failure`)."""
    base: dict[str, Any] = {
        "a": a,
        "b": b,
        "relation": None,
        "request_hash": None,
        "scoring_mode": None,
        "provider": None,
        "model_id": None,
        "prompt_id": inputs.role.prompt_id,
        "schema_hash": inputs.schema_hash,
        "warnings": [],
        "attempts": outcome.attempts_sent,
        "latency_ms": None,
        "probe": False,
        "error": None,
        "backend_id": backend_id,
        "stage_hash": stage_hash,
    }
    if outcome.error is not None:
        # An answer the provider gave for this pair alone is counted, never retried: the pair has no label, goes to
        # review, and the block commits. Anything else can only be fixed by a later run (`_pair_failure`).
        status = _pair_failure(outcome)
        if status is not None:
            base.update(status=status, error=f"{type(outcome.error).__name__}: {outcome.error}")
            return base, None
        raise _Stop(outcome.error)
    result: VlmResult = outcome.result  # type: ignore[assignment]  # exactly one of result and error is set
    base.update(
        request_hash=result.request_hash,
        scoring_mode=result.scoring_mode,
        provider=result.provider,
        model_id=result.model_id,
        schema_hash=result.raw.get("schema_hash", inputs.schema_hash),
        warnings=sorted({w.code for w in result.warnings}),
        attempts=result.attempts,
        latency_ms=result.latency_ms,
        probe=result.probe,
    )
    if result.status != OK:
        base["status"] = result.status  # refused, schema_invalid: recorded, never repaired
        return base, None
    parsed = result.parsed
    relation = parsed.get("relation") if isinstance(parsed, dict) else None
    if not isinstance(relation, str):
        base["status"] = "schema_invalid"
        return base, None
    base["relation"] = relation
    if relation not in inputs.tree.relations:
        base["status"] = STATUS_NOT_ALLOWED
        return base, None
    base["status"] = STATUS_OK
    return base, {"relation": relation}


def _contradictions_and_review(
    store: Storage, inputs: TreeInputs, chain: TreeChain, rep: TreeSourceReport, run_id: str
) -> None:
    verdicts, stale = read_verdicts_checked(store, inputs, chain.src)
    if stale:
        rep.notes.append(
            f"{stale} held verdict rows were written for other concept text or relations and are not applied; "
            f"import_verdicts replaces them"
        )
    decisions = merge_decisions(read_relations(store, chain), [verdicts])
    rep.contradictions = find_contradictions(labels_of(decisions), chain.src.n_concepts)
    if inputs.tree.agent_review:
        rep.review_batches = export_review(store, inputs, chain, run_id)
