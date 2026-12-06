"""Stage S8 `decisions` (docs/stages/S8-policy.md): one outcome per occurrence, a pure function of the stored tables and the
profile (R-002). One shard per decode shard (decision 92: one writer per shard, no process-local lock; two nodes that race
commit two attempts and the state file decides which one is current). Spawned workers read and decide in parallel.

A shard's input digest binds the decode shard, the `flags` and `dedup_rep` commits (so a moved representative makes every
shard stale, hazard 3), the routing index, every committed `vlm_calls` chunk, the S3 concepts, the tree's relations and the
imported verdicts: a new verdict file reruns S8 in minutes and writes the same bytes for the same inputs (R-031).

S8 never writes `remove` (S9 does) and never moves a file. A missing earlier stage is `not_run` with its reason."""

from __future__ import annotations

import json
import sys
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, ExitStack, contextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from curation.bounded_pool import PoolDeadline, ProcessPool, ordered_results
from curation.storage import ShardState, Storage, shard_id_for

from .bind import TreeRelations, bind_flags, bind_routes
from .errors import DecisionInputError, DecisionNotRun
from .inputs import DecisionInputs, ReplayDecisionInputs, ShardData, ShardRef, digest_parts
from .policy import (
    KEEP,
    NO_MATCH,
    REVIEW,
    SECOND_JUDGE,
    Decision,
    Facts,
    NoRelations,
    Policy,
    RouteFact,
    Verdict,
    apply_verdicts,
    decide,
    decide_reviewed,
    lead_verdict,
)
from .settings import FOLDER, DecisionSettings
from .tables import (
    COUNTS_FILE,
    DECISIONS_FILE,
    DECISIONS_SCHEMA,
    QUEUE_FILE,
    QUEUE_SCHEMA,
    STAGE,
    occurrence,
    table_of,
)
from .tags import TagBook
from .verdicts import REFUSED, bound_key, judge_of, key_of, panel

if TYPE_CHECKING:
    from curation.probe.settings import DecisionProbe

# protocol-bound: warning codes of the S8 report and of a queue row (contracts/README.md, Warnings)
RELATIONS_ABSENT = "RELATIONS_ABSENT"
ORPHAN_VERDICT = "ORPHAN_VERDICT"  # a verdict on an occurrence that is no longer the representative or whose content changed
STALE_VERDICT = "STALE_VERDICT"  # a `keep` verdict whose tags are not keywords of this run
PROVIDER_REFUSED = "PROVIDER_REFUSED"
CANDIDATE_STRONG_UNFITTED = (
    "CANDIDATE_STRONG_UNFITTED"  # router.candidate_strong_p_min is still `fit_from_gt` (T-CANDKEYS)
)
CANDIDATE_VLM_UNFITTED = "CANDIDATE_VLM_UNFITTED"  # decision.vlm_candidate_present_p_min or vlm_candidate_absent_p_max is still `fit_from_gt`
REVIEW_BUDGET_EXCEEDED = "REVIEW_BUDGET_EXCEEDED"
# protocol-bound: `review_queue.status`; `flagged` = kept in doubt, no verdict yet (the monitoring sample's pool, T-NOREVIEW)
PENDING, UNRESOLVED, FLAGGED = "pending", "unresolved", "flagged"
# protocol-bound: count key of the occurrences kept in doubt (`decide_counts.json`)
UNCERTAIN_COUNT = "doubt:uncertain"


@dataclass(frozen=True, slots=True)
class ShardResult:
    shard_id: str
    status: str  # `done` (written now) or `resumed` (committed earlier, still valid)
    counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DecideSummary:
    status: str  # `done` or `not_run`
    detail: str = ""  # why the stage was not run
    shards: tuple[ShardResult, ...] = ()
    counts: dict[str, int] = field(
        default_factory=dict
    )  # `outcome:<name>`, `queue:<status>`, binding and verdict counts
    warnings: dict[str, int] = field(default_factory=dict)
    review_fraction: float | None = None
    uncertain_fraction: float | None = None  # kept in doubt with the `uncertain` flag, over every occurrence

    def text(self) -> str:
        head = f"S8 decisions: {self.status}" + (f" ({self.detail})" if self.detail else "")
        lines = [head]
        lines += [f"  {k}: {v}" for k, v in sorted(self.counts.items())]
        lines += [f"  warning {k}: {v}" for k, v in sorted(self.warnings.items())]
        return "\n".join(lines)


def shard_id(ref: ShardRef) -> str:
    return shard_id_for(STAGE, ref.shard_id)


def build_policy(settings: DecisionSettings, inputs: DecisionInputs) -> tuple[Policy, list[str]]:
    """The pure policy of this run and the report warnings of its construction."""
    warnings: list[str] = []
    if settings.candidate_strong_p_min is None:
        warnings.append(
            CANDIDATE_STRONG_UNFITTED
        )  # router.candidate_strong_p_min is a sentinel: those candidates go to review
    if settings.vlm_candidate_present_p_min is None or settings.vlm_candidate_absent_p_max is None:
        warnings.append(
            CANDIDATE_VLM_UNFITTED
        )  # the candidate kind's cuts are sentinels: asked candidates stay review
    rel = inputs.relations()
    if rel is None:
        if any(s.mode == FOLDER for s in settings.sources):
            warnings.append(RELATIONS_ABSENT)  # no tag constraint (decision 136); never a lost tag
        relations: Any = NoRelations()
    else:
        relations = TreeRelations(rel)
    policy = Policy(
        vlm_present_p_min=settings.vlm_present_p_min,
        vlm_absent_p_max=settings.vlm_absent_p_max,
        vlm_candidate_present_p_min=settings.vlm_candidate_present_p_min,
        vlm_candidate_absent_p_max=settings.vlm_candidate_absent_p_max,
        router_absent_p_max=settings.router_absent_p_max,
        candidate_strong_p_min=settings.candidate_strong_p_min,
        keyword_auto_accept=settings.keyword_auto_accept,
        max_tags=settings.max_tags,
        add_parent_tag=settings.add_parent_tag,
        book=TagBook(inputs.concept_keywords(), settings.compare, inputs.generated_concepts()),
        relations=relations,
        signal_weights=settings.signal_weights,
        uncertain_action=settings.uncertain_action,
        reject_min_judges=settings.reject_min_judges,
        user_reject_final=settings.user_reject_final,
        probe=settings.probe,
    )
    return policy, warnings


@dataclass(slots=True)
class _Ctx:
    settings: DecisionSettings
    policy: Policy
    flags: Mapping[str, Any]
    routes: Mapping[str, RouteFact]
    clusters: _ClusterIndex
    verdicts: Mapping[
        tuple[str, str, str | None], Sequence[Mapping[str, Any]]
    ]  # by (source, path, content id the judge saw): one effective verdict per judge, best first
    verdict_paths: frozenset[tuple[str, str]]  # every path a verdict names, whatever content it judged
    run_id: str
    binding: dict[str, int]


class _ClusterIndex:
    """A run-owned index into the immutable cluster table; budget bounds retained index objects."""

    def __init__(self, clusters: pa.Table, max_bytes: int) -> None:
        self.table: pa.Table | None = clusters
        self.occurrences: dict[tuple[str, str], int] = {}
        self.representatives: dict[str, str] = {}
        retained = 0
        if sys.getsizeof(self.occurrences) + sys.getsizeof(self.representatives) > max_bytes:
            raise DecisionInputError(
                f"decision.run.cluster_index_max_bytes ({max_bytes}) is too small for the cluster index"
            )
        for i in range(len(clusters)):
            row = clusters.slice(i, 1).to_pylist()[0]
            occurrence = row["occurrence_id"]
            key = (occurrence["source_id"], occurrence["relative_path"])
            self.occurrences[key] = i
            retained += sys.getsizeof(key) + sum(sys.getsizeof(v) for v in key) + sys.getsizeof(i)
            if row["is_rep"]:
                cluster, content = row["cluster_id"], row["content_id"]
                self.representatives[cluster] = content
                retained += sys.getsizeof(cluster) + sys.getsizeof(content)
            size = retained + sys.getsizeof(self.occurrences) + sys.getsizeof(self.representatives)
            if size > max_bytes:
                raise DecisionInputError(
                    f"decision.run.cluster_index_max_bytes ({max_bytes}) is too small for the cluster index"
                )

    def close(self) -> None:
        self.occurrences.clear()
        self.representatives.clear()
        self.table = None


def _cluster_rows(
    clusters: _ClusterIndex, source_id: str, paths: list[str]
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Look up shard occurrences and their representatives without a global population scan."""
    if clusters.table is None:
        raise DecisionInputError("cluster index was already closed")
    by_path: dict[str, dict[str, Any]] = {}
    for path in paths:
        i = clusters.occurrences.get((source_id, path))
        if i is not None:
            by_path[path] = clusters.table.slice(i, 1).to_pylist()[0]
    rep_content = {
        cid: clusters.representatives[cid]
        for cid in {r["cluster_id"] for r in by_path.values()}
        if cid in clusters.representatives
    }
    return by_path, rep_content


def _facts(
    row: Mapping[str, Any],
    data: ShardData,
    cluster: Mapping[str, Any] | None,
    rep_content: Mapping[str, str],
    ctx: _Ctx,
) -> tuple[Facts, RouteFact | None]:
    status, content_id = row["status"], row["content_id"]
    feat = data.features.get(content_id) if content_id is not None else None
    zero = below = None
    if status == "ok":
        if feat is None:
            raise DecisionInputError(
                f"occurrence {row['relative_path']!r} is `ok` but has no `features` row (stale decode tables)"
            )
        if feat["below_min_side"] is None:
            raise DecisionInputError(
                f"features.below_min_side of {content_id} is null: integrity.min_side_px was not fitted when S1 ran; run S1 again"
            )
        zero, below = bool(feat["zero_variance"]), bool(feat["below_min_side"])
        if cluster is None:
            raise DecisionInputError(
                f"occurrence {row['relative_path']!r} has no `clusters_rep` row (stale inputs): run S4 and S5 again"
            )
        # the bytes changed after S5 ran: its cluster describes other pixels
        if cluster["content_id"] != content_id:
            raise DecisionInputError(
                f"occurrence {row['relative_path']!r} is {content_id} in the decode tables but "
                f"{cluster['content_id']} in `clusters_rep` (stale inputs): run S4 and S5 again"
            )
    is_rep = True if cluster is None else bool(cluster["is_rep"])
    route = None
    if cluster is not None and is_rep:
        route = ctx.routes.get(cluster["cluster_id"])
    facts = Facts(
        status=status,
        source_mode=ctx.settings.occurrence_mode(row["source_id"], row["relative_path"]),
        zero_variance=zero,
        below_min_side=below,
        file_flags=tuple(row.get("flags") or ()),
        is_rep=is_rep,
        exact_duplicate_of_rep=cluster is not None and rep_content.get(cluster["cluster_id"]) == content_id,
        flags=tuple(ctx.flags.get(content_id, ())) if content_id is not None else (),
        route=route,
    )
    return facts, route


def _queue_row(
    occ: dict[str, str],
    cluster: Mapping[str, Any] | None,
    content_id: str | None,
    d: Decision,
    status: str,
    verdict: str | None,
    warnings: list[str],
    ctx: _Ctx,
) -> dict[str, Any]:
    return {
        "occurrence_id": occ,
        "run_id": ctx.run_id,
        "content_id": content_id,
        "cluster_id": None if cluster is None else cluster["cluster_id"],
        "queue_reason": d.queue_reason or "",
        "reasons": list(d.reasons),
        "status": status,
        "verdict": verdict,
        "warnings": warnings,
        "stage_hash": ctx.settings.stage_hash,
    }


def _queued(d: Decision) -> bool:
    """A stored verdict may resolve the decision: in review, or kept in doubt (a sampled monitoring item)."""
    return d.outcome == REVIEW or d.uncertain


def decide_shard(data: ShardData, source_id: str, ctx: _Ctx) -> tuple[pa.Table, pa.Table, dict[str, int]]:
    """The `decisions` and `review_queue` tables of one decode shard and its counts. Pure in the shard's inputs."""
    paths = [r["relative_path"] for r in data.files]
    by_path, rep_content = _cluster_rows(ctx.clusters, source_id, paths)
    decisions: list[dict[str, Any]] = []
    queue: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    for row in data.files:
        occ = occurrence(row["source_id"], row["relative_path"])
        cluster = by_path.get(row["relative_path"])
        facts, route = _facts(row, data, cluster, rep_content, ctx)
        path_key = (row["source_id"], row["relative_path"])
        v_rows = ctx.verdicts.get((*path_key, row["content_id"]), ())
        d = decide(facts, ctx.policy)
        if v_rows:
            # a stored verdict always wins over a probe outcome (T-032 step 7): a judged item gets the probe-off decision
            # whenever that one queues it (A and C cannot settle a judged item). When it does not, a review that came
            # from use B alone keeps its verdict (RV2-1): only B queues an item the probe-off decision settles, and a
            # hard decision is never queued by either, so it keeps its priority
            off = decide_reviewed(facts, ctx.policy)
            d = off if _queued(off) or not _queued(d) else d
        # a verdict names this path but judged other bytes: it says nothing about these pixels, so it is reported and the
        # item stays queued (a re-crawl must never turn an old `reject` into a removal of a new image)
        other_content = not v_rows and path_key in ctx.verdict_paths
        # a verdict may resolve it (kept in doubt: a sampled monitoring item)
        queued = _queued(d)
        warnings: list[str] = [ORPHAN_VERDICT] if other_content and queued else []
        if other_content:
            counts[f"warning:{ORPHAN_VERDICT}"] += 1
        if queued:
            judges = [Verdict(r["verdict"], tuple(r["tags"]), judge_of(r)) for r in v_rows]
            verdict = lead_verdict(judges)
            final, state = apply_verdicts(d, judges, ctx.policy)
            if v_rows:
                counts[f"verdict:{state}"] += 1
            if state == "stale":
                warnings.append(STALE_VERDICT)
            if any(j.verdict == REFUSED for j in judges):
                warnings.append(PROVIDER_REFUSED)
            if state in ("none", "unresolved", "stale", SECOND_JUDGE):
                waiting = FLAGGED if d.uncertain else PENDING
                status = {"unresolved": UNRESOLVED, SECOND_JUDGE: SECOND_JUDGE}.get(state, waiting)
                queue.append(
                    _queue_row(
                        occ,
                        cluster,
                        row["content_id"],
                        final if state == SECOND_JUDGE else d,
                        status,
                        None if verdict is None else verdict.verdict,
                        warnings,
                        ctx,
                    )
                )
            d = final
        elif v_rows and cluster is not None and not facts.is_rep:
            counts[f"warning:{ORPHAN_VERDICT}"] += (
                1  # the verdict names an occurrence that is no longer the representative
            )
        counts[f"outcome:{d.outcome}"] += 1
        if d.uncertain:
            counts[UNCERTAIN_COUNT] += 1
        decisions.append(
            {
                "occurrence_id": occ,
                "run_id": ctx.run_id,
                "content_id": row["content_id"],
                "cluster_id": None if cluster is None else cluster["cluster_id"],
                "outcome": d.outcome,
                "tags": list(d.tags),
                "flags": list(d.flags),
                "reasons": list(d.reasons),
                "model_ids": [] if route is None else list(route.model_ids),
                "config_hash": ctx.settings.config_hash,
                "stage_hash": ctx.settings.stage_hash,
                "generated_tags": list(d.generated_tags),
            }
        )
    return table_of(DECISIONS_SCHEMA, decisions), table_of(QUEUE_SCHEMA, queue), dict(counts)


def _read_counts(store: Storage, state: ShardState) -> dict[str, int]:
    key = next(f.key for f in state.files if f.key.rpartition("/")[2] == COUNTS_FILE)
    loaded = json.loads(store.read_listed(state, key))
    return {str(k): int(v) for k, v in loaded.items()}


def committed_shards(
    store: Storage, settings: DecisionSettings, inputs: DecisionInputs
) -> list[tuple[ShardRef, ShardState]]:
    """The current committed attempt of every decode shard. A shard that is missing or was made from other inputs or
    another profile raises `DecisionNotRun` (the review export never reads a stale decision)."""
    global_digest = inputs.global_digest()
    out: list[tuple[ShardRef, ShardState]] = []
    for ref in inputs.shards():
        digest = digest_parts(global_digest, ref.shard_id, ref.attempt_id)
        v = store.resume_check(STAGE, shard_id(ref), settings.stage_hash, digest)
        if not v.done or v.state is None:
            raise DecisionNotRun(
                f"decode shard {ref.shard_id} has no current `decisions` shard: run `decide` first"
            )
        out.append((ref, v.state))
    return out


def bound_context(
    settings: DecisionSettings, inputs: DecisionInputs, run_id: str
) -> tuple[_Ctx | None, list[str], str]:
    """The policy, bound routes and S7 answers, flags, clusters and verdict panel S8 decides every shard with (one
    construction for `run_decisions` and the read-only `replay_decisions`, so the two cannot drift). Returns
    `(context, construction warnings, "")`, or `(None, warnings, reason)` when a named chunk set is missing."""
    policy, built = build_policy(settings, inputs)
    routes, binding = bind_routes(
        inputs.routing(),
        inputs.vlm_rows(),
        max_calls=settings.max_calls_per_cluster,
        scorer_prompt=settings.scorer_prompt_id,
        keyword_prompt=settings.keyword_prompt_id,
        keyword_auto_accept=settings.keyword_auto_accept,
    )
    if binding["queued"]:
        # T-VLMFITP3: a named chunk set S7 never wrote (a wrong name) would read as "every request unadjudicated";
        # refused here, before any shard is written, so it is never mistaken for a run without answers
        try:
            inputs.require_chunk_set()
        except DecisionNotRun as exc:
            return None, built, str(exc)
    verdict_rows = inputs.verdicts()
    flags = bind_flags(inputs.flags())
    verdict_panel = panel(verdict_rows, key=bound_key)
    verdict_paths = frozenset(key_of(r) for r in verdict_rows)
    ctx = _Ctx(
        settings,
        policy,
        flags,
        routes,
        _ClusterIndex(inputs.clusters(), settings.cluster_index_max_bytes),
        verdict_panel,
        verdict_paths,
        run_id,
        binding,
    )
    return ctx, built, ""


_DecisionWorker = tuple[Callable[[ShardRef], ShardData], _Ctx]
_Decide = Callable[[ShardData, str, _Ctx], tuple[pa.Table, pa.Table, dict[str, int]]]


@contextmanager
def _decision_worker(
    reader: Callable[[], AbstractContextManager[Callable[[ShardRef], ShardData]]], ctx: _Ctx
) -> Iterator[_DecisionWorker]:
    with reader() as read:
        yield read, ctx


def _decide_ref(
    worker: _DecisionWorker, ref: ShardRef, decide_one: _Decide
) -> tuple[pa.Table, pa.Table, dict[str, int]]:
    read, ctx = worker
    return decide_one(read(ref), ref.source_id, ctx)


def _replay_ref(
    worker: _DecisionWorker, ref: ShardRef, probes: Mapping[str, DecisionProbe | None], decide_one: _Decide
) -> dict[str, pa.Table]:
    read, ctx = worker
    data = read(ref)
    return {
        name: decide_one(data, ref.source_id, replace(ctx, policy=replace(ctx.policy, probe=probe)))[0]
        for name, probe in probes.items()
    }


def replay_decisions(
    settings: DecisionSettings,
    inputs: ReplayDecisionInputs,
    probes: Mapping[str, DecisionProbe | None],
    *,
    run_id: str = "replay",
) -> dict[str, pa.Table]:
    """Read-only S8 replay (T-032 Part 3, RV2-2): the `decisions` table of every decode shard under each named variant
    of the run's policy, where a variant replaces only `Policy.probe` (uses B and C). Every variant shares one bound
    context (`bound_context`), so they differ in the probe cuts alone. Nothing is written: no shard, state or log.
    A missing named chunk set raises `DecisionNotRun`."""
    ctx, _, refused = bound_context(settings, inputs, run_id)
    if ctx is None:
        raise DecisionNotRun(refused)
    with ExitStack() as resources:
        resources.callback(ctx.clusters.close)
        resources.enter_context(inputs.lease())
        refs = inputs.shards()
        stage = "S8 decision replay"
        clock = PoolDeadline.start(settings.timeout_s, settings.teardown_timeout_s)
        workers = max(1, min(settings.workers, len(refs)))
        parts: dict[str, list[pa.Table]] = {name: [] for name in probes}
        with ProcessPool(
            stage, clock, workers, partial(_decision_worker, inputs.worker_shard_reader(), ctx)
        ) as pool:
            jobs = ((ref.shard_id, _replay_ref, (ref, dict(probes), decide_shard)) for ref in refs)
            for res in ordered_results(pool, workers, jobs):
                for name, table in res.items():
                    parts[name].append(table)
        return {
            name: pa.concat_tables(ts) if ts else table_of(DECISIONS_SCHEMA, []) for name, ts in parts.items()
        }


def run_decisions(
    store: Storage, settings: DecisionSettings, inputs: DecisionInputs, *, run_id: str
) -> DecideSummary:
    """S8: decide every decode shard, or report it `resumed` when its committed attempt is still valid. `run_id` is
    written into the rows of the shards computed now; it is not part of any digest (a resumed shard keeps the run id that
    computed it)."""
    try:
        global_digest = inputs.global_digest()
        refs = inputs.shards()
    except DecisionNotRun as exc:
        return DecideSummary("not_run", str(exc))
    plan: list[tuple[ShardRef, str, str, ShardResult | None]] = []
    for ref in refs:
        digest = digest_parts(global_digest, ref.shard_id, ref.attempt_id)
        v = store.resume_check(STAGE, shard_id(ref), settings.stage_hash, digest)
        done = (
            ShardResult(ref.shard_id, "resumed", _read_counts(store, v.state))
            if v.done and v.state is not None
            else None
        )
        plan.append((ref, shard_id(ref), digest, done))
    todo = [p for p in plan if p[3] is None]
    warnings: Counter[str] = Counter()
    binding: dict[str, int] = {}
    results: dict[str, ShardResult] = {p[0].shard_id: p[3] for p in plan if p[3] is not None}
    if todo:
        bound, built, refused = bound_context(settings, inputs, run_id)
        warnings.update(dict.fromkeys(built, 1))
        if bound is None:
            return DecideSummary("not_run", refused)
        ctx, binding = bound, bound.binding
        stage = "S8 decisions"
        clock = PoolDeadline.start(settings.timeout_s, settings.teardown_timeout_s)

        with ExitStack() as resources:
            resources.callback(ctx.clusters.close)
            resources.enter_context(store.lease())
            workers = min(settings.workers, len(todo))
            setup = partial(_decision_worker, inputs.worker_shard_reader(), ctx)
            with ProcessPool(stage, clock, workers, setup) as pool:
                jobs = ((ref.shard_id, _decide_ref, (ref, decide_shard)) for ref, _, _, _ in todo)
                for (ref, shard, digest, _), (decisions, queue, shard_counts) in zip(
                    todo, ordered_results(pool, workers, jobs), strict=True
                ):
                    payload = json.dumps(shard_counts, sort_keys=True, indent=1).encode("ascii")
                    clock.check(stage, ref.shard_id)
                    with store.shard_writer(STAGE, shard, settings.stage_hash, digest) as w:
                        w.write_parquet(DECISIONS_FILE, decisions)
                        w.write_parquet(QUEUE_FILE, queue)
                        w.write_bytes(COUNTS_FILE, payload)
                        clock.check(stage, ref.shard_id)
                    results[ref.shard_id] = ShardResult(ref.shard_id, "done", shard_counts)
    ordered = tuple(results[r.shard_id] for r in refs)
    counts: Counter[str] = Counter()
    for r in ordered:
        counts.update(r.counts)
    counts.update({f"binding:{k}": v for k, v in binding.items()})
    for k in [k for k in counts if k.startswith("warning:")]:
        warnings[k.removeprefix("warning:")] += counts.pop(k)
    total = sum(v for k, v in counts.items() if k.startswith("outcome:"))
    queued = sum(v for k, v in counts.items() if k == f"outcome:{REVIEW}")
    kept = counts.get(UNCERTAIN_COUNT, 0)
    fraction = None if total == 0 else queued / total
    uncertain = None if total == 0 else kept / total
    # the budget bounds the doubt (R-036): what goes to review plus what is kept in doubt (T-NOREVIEW)
    if total and (queued + kept) / total > settings.review_budget_fraction:
        warnings[REVIEW_BUDGET_EXCEEDED] += 1
    return DecideSummary(
        "done",
        shards=ordered,
        counts=dict(counts),
        warnings=dict(warnings),
        review_fraction=fraction,
        uncertain_fraction=uncertain,
    )


__all__ = [
    "KEEP",
    "NO_MATCH",
    "DecideSummary",
    "ShardResult",
    "bound_context",
    "build_policy",
    "decide_shard",
    "replay_decisions",
    "run_decisions",
    "shard_id",
]
