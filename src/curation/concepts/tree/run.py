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
(`vlm.backends.<name>.max_concurrency`). A cooperative stop (`curation.cancel`) is read before every block, every
proof request and the block's wave after its proof, and before the stage returns: the wave in flight finishes (a block
whose wave ran commits), no further one is admitted, and `Cancelled` leaves the stage.

The parent owns no result: every result is a committed shard, found again from storage by `open_tree`."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow as pa

from curation import cancel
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
# safety-bound: the pairs asked before the first answer are ordered by how little their concepts failed, so one
# rejected concept costs at most two failures before a pair without it is asked; three failures are therefore not one
# rejected concept. The cap on failures held before the first answer is `max(pair_block, this)` (`_prove`).
MIN_FAILURES_BEFORE_STOP = 3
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
    # decision 327: the backend of every role of the client, marked when it is the `vlm.backends.main` default
    role_backends: list[dict[str, Any]] = field(default_factory=list)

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
    report = TreeReport(role_backends=inputs.vlm.role_backends())
    located = [(s, locate(store, inputs, s)) for s in inputs.settings.sources]
    check_paths(store, [s.id for s, _ in located], run_id)  # before any request is paid
    # One proof for the run: the backend and the role are the same for every source, so an answer any source got is an
    # answer of this backend. The pending pairs and the pairs asked for the proof are per source (concept ordinals).
    proof = _Proof()
    for source, src in located:
        rep = report.sources[source.id] = TreeSourceReport(source.id, n_concepts=src.n_concepts)
        if report.stopped:
            rep.notes.append("not started: an earlier source stopped the stage")
            continue
        # safe point: a recorded stop admits no further source, before its pairs are built or read
        cancel.check(f"{STAGE_RELATIONS} {source.id}")
        _run_source(store, inputs, client, src, rep, run_id, proof)
    # safe point on every return path (every block done, a single-concept source, a budget stop, a stop recorded
    # during the last block or the review step): a recorded stop is the shared interruption, never a successful step
    cancel.check(f"{STAGE_RELATIONS} report")
    return report


def _run_source(
    store: Storage,
    inputs: TreeInputs,
    client: VlmClient,
    src: TreeSource,
    rep: TreeSourceReport,
    run_id: str,
    proof: _Proof,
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
        if verdict.state is not None and _reask_due(store, verdict.state, backend_id, tree.rejected_reasks):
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
        proof.pending, proof.known = [], {}  # per source: they hold this source's concept ordinals
        plans: dict[str, _Reask] = {}
        for (
            lo,
            hi,
            shard,
            _,
            held,
        ) in todo:  # the pairs this run will ask, in block order: the proof picks from them
            if held is None:
                proof.pending.extend(pair_list[lo:hi])
            else:
                plans[shard] = _reask_plan(store, inputs, held)
                proof.pending.extend(p for p in pair_list[lo:hi] if p in plans[shard].needs_proof)
        for lo, hi, shard, digest, held in todo:
            # safe point (`curation.cancel`): a recorded stop admits no further block; the blocks committed stay, the
            # client is closed by its owner (`run_tree_stage`) and the step reports the shared interruption
            cancel.check(f"{STAGE_RELATIONS} {shard}")
            try:
                if held is None:
                    tables = _label_block(inputs, client, src.infos, pair_list[lo:hi], hash_, rep, proof)
                else:
                    tables = _reask_block(
                        inputs, client, src.infos, plans[shard], pair_list[lo:hi], hash_, rep, proof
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


def _reask_due(store: Storage, state: ShardState, backend_id: str, reasks: int) -> bool:
    """True for a committed block that has something to ask again: failures recorded against another backend identity
    than the current one (`REASK_STATUSES`), or a `provider_rejected` pair with fewer than `reasks` re-asks spent
    (`concepts.tree.rejected_reasks`). The marker keeps this cheap: blocks without failures carry none, and no calls
    table is read here."""
    name = next((f.key for f in state.files if f.key.rpartition("/")[2] == FILE_REASK), None)
    if name is None:
        return False
    marker = json.loads(store.read_listed(state, name).decode("utf-8"))
    spent = marker["min_reasks"]
    return bool(marker["backend_id"] != backend_id or (spent is not None and spent < reasks))


def _reask_marker(calls: pa.Table, backend_id: str) -> dict[str, bytes]:
    """The marker blob of a block, present when any pair of it ended in a status of `REASK_STATUSES`: the backend
    identity of the commit and the fewest re-asks spent on a `provider_rejected` pair (null when there is none)."""
    statuses = calls["status"].to_pylist()
    if not any(s in REASK_STATUSES for s in statuses):
        return {}
    spent = [r for s, r in zip(statuses, calls["reasks"].to_pylist(), strict=True) if s == STATUS_REJECTED]
    body = {"backend_id": backend_id, "min_reasks": min(spent) if spent else None}
    return {FILE_REASK: json.dumps(body, sort_keys=True).encode("utf-8")}


@dataclass
class _Reask:
    """What a committed block asks again in this run: its tables and, per pair, the `reasks` its new row carries."""

    relations: pa.Table
    calls: pa.Table
    stale: dict[tuple[int, int], int]
    # The pairs whose failure was recorded against another backend identity: they need an answer of this run before
    # they are believed. A `provider_rejected` pair of the current identity does not: the row exists only because this
    # identity answered in the run that committed it (the identity holds the base URLs, the stored probe record does not).
    needs_proof: set[tuple[int, int]]


def _reask_plan(store: Storage, inputs: TreeInputs, held: ShardState) -> _Reask:
    backend_id = backend_identity(inputs)
    limit = inputs.tree.rejected_reasks
    relations = read_listed_table(store, held, FILE_RELATIONS).cast(RELATIONS_SCHEMA)
    calls = read_listed_table(store, held, FILE_CALLS).cast(CALLS_SCHEMA)
    stale: dict[tuple[int, int], int] = {}
    needs_proof: set[tuple[int, int]] = set()
    for a, b, status, held_id, spent in zip(
        calls["a"].to_pylist(),
        calls["b"].to_pylist(),
        calls["status"].to_pylist(),
        calls["backend_id"].to_pylist(),
        calls["reasks"].to_pylist(),
        strict=True,
    ):
        if status in REASK_STATUSES and held_id != backend_id:
            stale[(a, b)] = 0  # another backend: a fresh count
            needs_proof.add((a, b))
        elif status == STATUS_REJECTED and spent < limit:
            stale[(a, b)] = spent + 1
    return _Reask(relations, calls, stale, needs_proof)


def _reask_block(
    inputs: TreeInputs,
    client: VlmClient,
    infos: Sequence[ConceptInfo],
    plan: _Reask,
    block: Sequence[tuple[int, int]],
    stage_hash: str,
    rep: TreeSourceReport,
    proof: _Proof,
) -> Mapping[str, pa.Table]:
    """The tables of a committed block with its re-askable failures asked again. Every answer the block holds stays as
    it is (an answer does not depend on the URL it came from); only the pairs in `plan.stale` are sent, and their new
    rows replace the old ones and carry the re-asks spent (`reasks`)."""
    asked = [p for p in block if p in plan.stale]
    rep.n_reasked += len(asked)
    trusted = not any(
        p in plan.needs_proof for p in asked
    )  # only rejections of this identity: no new proof needed
    fresh = _label_block(inputs, client, infos, asked, stage_hash, rep, proof, trusted=trusted)
    rows = fresh[FILE_CALLS].to_pylist()
    for row in rows:
        row["reasks"] = plan.stale[(row["a"], row["b"])]
    fresh_calls = pa.Table.from_pylist(rows, schema=CALLS_SCHEMA)
    calls = plan.calls
    keep = pa.array(
        [
            (a, b) not in plan.stale
            for a, b in zip(calls["a"].to_pylist(), calls["b"].to_pylist(), strict=True)
        ]
    )
    order = [("a", "ascending"), ("b", "ascending")]
    return {
        FILE_RELATIONS: pa.concat_tables([plan.relations, fresh[FILE_RELATIONS]]).sort_by(order),
        FILE_CALLS: pa.concat_tables([calls.filter(keep), fresh_calls]).sort_by(order),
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
    poison pair look the same (`_prove`). One `_Proof` serves the whole run (`run_concept_tree`): every source uses the
    same client, role and backend, so an answer any source got proves the backend for the sources after it. `pending`
    and `known` hold concept ordinals and are reset for every source (`_run_source`)."""

    answered: bool = False
    # The pairs this run will ask in the current source, in block order: the proof chooses its pairs among them.
    pending: list[tuple[int, int]] = field(default_factory=list)
    # Outcomes of pairs asked alone for the proof (held failures and the answer), kept for the block of each pair so a
    # paid call is not paid again.
    known: dict[tuple[int, int], Outcome] = field(default_factory=dict)


def _request(inputs: TreeInputs, infos: Sequence[ConceptInfo], a: int, b: int) -> VlmRequest:
    return VlmRequest(
        request_id=f"tree:{a}:{b}",
        role=inputs.tree.role,
        prompt_text=build_prompt(
            infos[a].keywords,
            infos[a].description,
            infos[b].keywords,
            infos[b].description,
            inputs.tree.relations,
        ),
    )


def _label_block(
    inputs: TreeInputs,
    client: VlmClient,
    infos: Sequence[ConceptInfo],
    block: Sequence[tuple[int, int]],
    stage_hash: str,
    rep: TreeSourceReport,
    proof: _Proof,
    *,
    trusted: bool = False,
) -> Mapping[str, pa.Table]:
    """Ask the role about every pair of `block` and return the tables of the shard, or raise `_Stop`. `trusted`: the
    block holds only rejections of the current backend identity, which answered when they were committed."""
    if not proof.answered:
        _prove(inputs, client, infos, block, rep, proof, trusted=trusted)
    ask = [p for p in block if p not in proof.known]
    got: list[Outcome] = []
    if ask:  # the backend answered: the rest of the block runs concurrently
        # safe point immediately before the block's wave (T-VLMGATE fix round 1): a stop recorded while the proof was
        # answered admits no other pair; the block is not committed, so a rerun pays the proof request again
        cancel.check(f"{STAGE_RELATIONS} block")
        got = client.run([_request(inputs, infos, a, b) for a, b in ask])
        rep.calls_sent += sum(o.attempts_sent for o in got)
    by_pair = {p: proof.known.pop(p) for p in block if p in proof.known}
    by_pair.update(zip(ask, got, strict=True))
    outcomes = [by_pair[p] for p in block]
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
    this run (`_prove` guarantees it before a block is labelled). Only an attempt that reached the transport can be the pair's own:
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


def _next_proof_pair(
    candidates: Sequence[tuple[int, int]],
    known: Mapping[tuple[int, int], Outcome],
    failed: Mapping[int, int],
) -> tuple[int, int] | None:
    """The pair to ask next before the first answer: the candidate not asked yet whose concepts have failed least
    (the highest failure count of its two concepts, then the sum, then its position). Nothing is ever removed from the
    candidates, so a small source (every pair touches a failed concept) still has its pairs asked. With no failure yet
    this is the first candidate."""
    best: tuple[int, int] | None = None
    best_key = (0, 0)
    for pair in candidates:
        if pair in known:
            continue
        fa, fb = failed.get(pair[0], 0), failed.get(pair[1], 0)
        key = (max(fa, fb), fa + fb)
        if best is None or key < best_key:
            best, best_key = pair, key
            if key == (0, 0):
                break  # no failed concept: nothing can rank below it
    return best


def _prove(
    inputs: TreeInputs,
    client: VlmClient,
    infos: Sequence[ConceptInfo],
    block: Sequence[tuple[int, int]],
    rep: TreeSourceReport,
    proof: _Proof,
    *,
    trusted: bool,
) -> None:
    """Until some request of this run has been answered, ask pairs one alone (the first of a role is the capability
    probe anyway) and set `proof.answered` at the first answer, or raise `_Stop`. A failure that looks like the pair's
    own (a 4xx, a malformed body) is held, because a wrong route, a wrong model and a rejected concept text fail the
    same way. Each next pair is chosen among the pending pairs of the whole source, in any block, by how little its
    concepts have failed (`_next_proof_pair`): a hub concept that leads the first block, or `pair_block` 1, or a
    3-concept source cannot stall the stage, because a pair without the rejected concept is reached after at most two
    failures. Held failures are the pairs' own once an answer comes. The proof stops after `max(pair_block,
    MIN_FAILURES_BEFORE_STOP)` held failures, or when every pair was asked and failed (a source with fewer pairs than
    the cap), with nothing committed and a note that names the held concept texts as a possible cause besides the
    endpoint: a wrong route costs at most that many calls.
    The proof comes from answers of this run only, never from a stored probe record, which holds no base URL. Any other
    error (budget, key, outage, transport, a bug) stops at once. `trusted` (see `_label_block`) asks the pairs of
    `block`, ordered the same way, until the first answer, has no cap and commits what fails."""
    candidates = block if trusted else proof.pending
    limit = max(inputs.tree.pair_block, MIN_FAILURES_BEFORE_STOP)
    failed: dict[int, int] = {}  # concept -> held failures that showed it
    held: list[Exception] = []
    while True:
        pair = _next_proof_pair(candidates, proof.known, failed)
        if pair is None:  # every pair was asked and failed (a source with fewer pairs than the cap)
            break
        a, b = pair
        cancel.check(f"{STAGE_RELATIONS} proof")  # safe point: every proof request is admitted alone
        got = client.run([_request(inputs, infos, a, b)])[0]
        rep.calls_sent += got.attempts_sent
        proof.known[pair] = got
        if got.error is None:
            proof.answered = True
            return
        if _pair_failure(got) is None:
            raise _Stop(got.error)
        held.append(got.error)
        for c in pair:
            failed[c] = failed.get(c, 0) + 1
        if not trusted and len(held) >= limit:
            break
    if trusted:
        return
    if (
        not held
    ):  # unreachable while `pending` holds the pairs of every block this run asks; never commit unproven
        raise _Stop(RuntimeError("no pending pair is left to prove the backend with"))
    texts = "; ".join(" | ".join(infos[c].keywords) for c in sorted(failed))
    raise _Stop(
        held[-1],
        "no request of this run has been answered yet: check the endpoint and the model, or the text of the "
        f"concepts every failed request showed: {texts}",
    )


def _classify(
    inputs: TreeInputs,
    outcome: Outcome,
    a: int,
    b: int,
    stage_hash: str,
    backend_id: str,
) -> tuple[dict[str, Any], Mapping[str, Any] | None]:
    """One pair: its audit row and its answer (None when there is no usable label). Raises `_Stop` for an error that
    only a later run can fix (budget, quota, key, provider outage, transport, a bug). `_prove` has already proven the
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
        "reasks": 0,  # a re-ask of a rejected pair sets the count on the row it replaces (`_reask_block`)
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
