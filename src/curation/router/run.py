"""Stage S6 end to end: one resumable shard per S3 score shard of a folder-mode source (and one per free-style source), a
cluster routed on its representative occurrence's content (docs/stages/S6-router.md).

Per cluster: the calibrated `p_present` of the own concept and of every top-K candidate (one calibrator, two heads), the
band, the VLM queue priority, the per-keyword probabilities of a `partial` image, the candidate concepts (S3 top-K above
`router.candidate_p_min` and the folders of the other cluster members, minus parent, child and related pairs) and the
folder-review flag. The representative is routed in the shard that holds its occurrence, so a cluster has one row. Every
shard commits through the storage layer (state file last, decision 92): one writer per shard, no process-local lock."""

from __future__ import annotations

import hashlib
import json
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from curation import cancel, teardown
from curation.concepts.tables import FOUND_ANN
from curation.dedup.stagehash import library_versions
from curation.probe.calibrator import ProbeCalibrator, probe_calibrator_from, read_probe_artifact
from curation.probe.settings import ProbeSettings, RouterProbe
from curation.source_mode import is_concept_folder
from curation.storage import ShardState, Storage
from curation.storage.keys import shard_id_for

from .artifact import canonical
from .bands import (
    BY_PROBE,
    GENERAL_ONLY,
    PARTIAL,
    UNCERTAIN,
    Evidence,
    band_and_signal,
    present_by_score,
    priority,
)
from .calibrator import Calibrator, ReferenceCalibrator, load_calibrator, load_reference_calibrator
from .errors import RouterInputError, RouterPopulationError
from .inputs import RouterInputs, check_health, digest_parts, free_shard_id, route_shard_id
from .settings import FOLDER, RouterSettings
from .tables import (
    INDEX_FILE,
    INDEX_SCHEMA,
    INDEX_SHARD,
    INDEX_STAGE,
    REPORT_FILE,
    ROUTING_FILE,
    STAGE,
    VIA_BOTH,
    VIA_MEMBER,
    VIA_REFERENCE,
    VIA_REFERENCE_MEMBER,
    VIA_TOPK,
    RoutingRow,
    routing_table,
)

# bump when a table layout or a rule changes: it enters every stage hash. v3 (T-ROOTFREE, decision 307): a representative
# directly in a folder-mode root, and every representative of a folder-mode source without a concept, takes the
# free-style row
CODE_VERSION = "router.v3"
# protocol-bound (T-032): the version of the probe hook (use A, `probe_p`); in the hash only while the probe is on
PROBE_HOOK_VERSION = "router-probe.v1"
RELATIONS_ABSENT = "RELATIONS_ABSENT"  # protocol-bound: stage warning code (contracts/README.md, Warnings)
REPRESENTATIVE_UNROUTED = "REPRESENTATIVE_UNROUTED"  # protocol-bound: a representative no score shard claimed
ORPHAN_SOURCE = "*"  # protocol-bound: the index `source_id` of the shard of unrouted representatives
ORPHAN_SHARD = "route-orphans"  # protocol-bound: the name the orphan shard's id is derived from
RERUN_S6 = "run stage S6 again (`python -m curation route`)"
# protocol-bound: `concept_relations.relation` values that remove a candidate (parent-child and related, S6 doc)
DROPPING_RELATIONS = ("parent", "child", "related")

Relations = Callable[[str], "set[frozenset[int]]"]


def related_pairs_from_table(table: pa.Table) -> set[frozenset[int]]:
    """The unordered concept-ordinal pairs of a `concept_relations` table (contract columns `a`, `b`, `relation`; a
    pair of the same source) whose merged relation drops a candidate. The caller maps `a` and `b` to ordinals."""
    out: set[frozenset[int]] = set()
    for a, b, rel in zip(
        table["a"].to_pylist(), table["b"].to_pylist(), table["relation"].to_pylist(), strict=True
    ):
        if rel in DROPPING_RELATIONS:
            out.add(frozenset((int(a), int(b))))
    return out


@dataclass(frozen=True, slots=True)
class ShardResult:
    shard: str
    source_id: str
    status: str  # `done` (written now) or `resumed` (committed earlier under this hash and these inputs)
    counts: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class RouterSummary:
    stage_hash: str
    shards: list[ShardResult]
    warnings: list[str]
    unrouted: list[str] = field(
        default_factory=list
    )  # cluster ids no score shard claimed: routed `uncertain`

    def band_counts(self) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for r in self.shards:
            for k, v in r.counts.items():
                out[k] += v
        return dict(out)


def stage_hash(
    s: RouterSettings,
    cal: Calibrator | None,
    refcal: ReferenceCalibrator | None = None,
    probe_cal: ProbeCalibrator | None = None,
) -> str:
    ref = s.reference
    body = {
        "stage": STAGE,
        "code_version": CODE_VERSION,
        "settings": {
            "kind": s.kind,
            "features": s.features,
            "keyword_features": s.keyword_features,
            "artifact": s.artifact,
            "present_p_min": s.present_p_min,
            **({"present_auto_accept": False} if not s.present_auto_accept else {}),
            "keyword_auto_accept": s.keyword_auto_accept,
            "absent_p_max": s.absent_p_max,
            "absent_proto_cos_max": s.absent_proto_cos_max,
            "candidate_p_min": s.candidate_p_min,
            "keyword_present_p_min": s.keyword_present_p_min,
            "precision_target": s.precision_target,
            "top_k": s.top_k,
            "sources": [(x.id, x.mode) for x in s.sources],
            # T-REFINFO B5: only when on, so a profile with the toggle off hashes exactly as before
            **({"reference_ann": True} if s.reference_ann else {}),
            # T-REFFALLBACK (decision 292): only when the reference branch is on, so a run without it hashes as before
            **(
                {}
                if ref is None
                else {
                    "reference": {
                        "features": ref.features,
                        "artifact": ref.artifact,
                        "present_p_min": ref.present_p_min,
                        "absent_p_max": ref.absent_p_max,
                        "absent_proto_cos_max": ref.absent_proto_cos_max,
                        "candidate_p_min": ref.candidate_p_min,
                    }
                }
            ),
        },
        "calibrator": None
        if cal is None
        else {
            "sha256": cal.sha256,
            "model_id": cal.model_id,
            **({} if refcal is None else {"reference_sha256": refcal.sha256}),
        },
        "libraries": library_versions("numpy", "pyarrow"),
    }
    if s.probe is not None:
        # T-032: only while the probe is on, so a profile with it off hashes exactly as before
        body["probe"] = {
            **s.probe.view(),
            "calibrator": None if probe_cal is None else probe_cal.sha256,
            "code_version": PROBE_HOOK_VERSION,
        }
    import hashlib

    return "sha256:" + hashlib.sha256(canonical(body)).hexdigest()


@dataclass(frozen=True, slots=True)
class SourceCtx:
    """What one folder-mode source contributes: its concepts, folder health and keyword-text count."""

    id: str
    n_concepts: int
    n_keyword_texts: int
    folder_ordinal: dict[str, int]
    ordinal_folder: dict[int, str]
    n_keywords: dict[int, int]
    healthy: dict[int, bool]


def source_ctx(inputs: RouterInputs, source_id: str) -> SourceCtx:
    concepts = inputs.concepts(source_id)
    ordinals = [int(o) for o in concepts["concept_ordinal"].to_pylist()]
    folders = concepts["folder"].to_pylist()
    keywords = concepts["keywords"].to_pylist()
    return SourceCtx(
        id=source_id,
        n_concepts=len(ordinals),
        n_keyword_texts=inputs.n_keyword_texts(source_id),
        folder_ordinal=dict(zip(folders, ordinals, strict=True)),
        ordinal_folder=dict(zip(ordinals, folders, strict=True)),
        n_keywords={o: len(k) for o, k in zip(ordinals, keywords, strict=True)},
        healthy=check_health(inputs.folder_health(source_id), source_id),
    )


@dataclass
class RoutingPlan:
    """What S6 will write for the current inputs: the stage hash and one job per routing shard (the orphan shard, known
    only after the routing, is not in it). One rule for the run and for `routing_current`."""

    ctxs: dict[str, SourceCtx]
    cal: Calibrator | None
    refcal: ReferenceCalibrator | None
    shash: str
    base_digest: str
    reps: pa.Table | None
    reps_by_source: dict[str, list[dict[str, Any]]]
    related: dict[str, Any]
    warnings: list[str]
    jobs: list[tuple[str, str | None, str, str]]  # (source, S3 shard or None, route shard id, input digest)
    # T-032: None while the probe is off or its calibrator is not fitted
    probe_cal: ProbeCalibrator | None = None
    # T-032 RR2-1: the identity of the calibrator bytes read once at planning (`artifact_identity`), the bytes
    # `probe_cal` was parsed from; the index records this, never a later read. None while the probe is off
    probe_artifact: str | None = None


def plan_routing(
    store: Storage,
    settings: RouterSettings,
    inputs: RouterInputs,
    relations: Relations | None,
    read_representatives: bool = True,
) -> RoutingPlan:
    """The identity of the routing of the current inputs. `read_representatives=False` (the currency check) reads no
    representative row: the jobs' digests need only the input attempts."""
    ctxs: dict[str, SourceCtx] = {
        s.id: source_ctx(inputs, s.id) for s in settings.sources if s.mode == FOLDER
    }
    # decision 307: a folder-mode source without a concept (all its images in its root) is routed like a free-style one
    folder_sources = [sid for sid, ctx in ctxs.items() if ctx.n_concepts > 0]
    cal: Calibrator | None = None
    refcal: ReferenceCalibrator | None = None
    if folder_sources:
        cal = load_calibrator(store, settings, model_id=inputs.model_id())
        if settings.reference is not None:
            refcal = load_reference_calibrator(store, settings, model_id=inputs.model_id())
    probe_cal: ProbeCalibrator | None = None
    probe_artifact: str | None = None
    if settings.probe is not None:
        if probe_source(inputs) is None:
            raise RouterInputError(
                "concepts.probe.enabled is true but S6 was given no probe scores (StorageInputs.probe): a wiring "
                "defect, never a silent run without the probe"
            )
        # RR2-1: ONE read of the calibrator file; the routing parses these bytes and the index records their identity
        # (or the absence from this same read), so a refit during the run leaves an index every reader refuses
        raw = read_probe_artifact(store, settings.probe.stage)
        probe_artifact = artifact_identity(raw)
        if folder_sources:
            probe_cal = probe_calibrator_from(
                raw,
                settings.probe.stage,
                model_id=inputs.model_id(),
                required=settings.probe_calibrator_required,
            )
    shash = stage_hash(settings, cal, refcal, probe_cal)
    base_digest = inputs.digest()
    reps = inputs.representatives() if read_representatives else None
    reps_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in reps.to_pylist() if reps is not None else []:
        reps_by_source[row["source_id"]].append(row)
    related = {sid: relations(sid) for sid in folder_sources} if relations is not None else {}
    warnings = [RELATIONS_ABSENT] if relations is None and folder_sources else []
    # the relations of a source decide which candidates are dropped, so they are an input of that source's shards
    rel_digest = {
        sid: digest_parts(
            "relations.v1",
            sid,
            "absent" if relations is None else "present",
            *sorted(",".join(str(o) for o in sorted(pair)) for pair in related.get(sid, set())),
        )
        for sid in folder_sources
    }

    jobs: list[
        tuple[str, str | None, str, str]
    ] = []  # (source, S3 shard or None, route shard id, input digest)
    for src in settings.sources:
        if src.id in folder_sources:
            for shard in inputs.score_shards(src.id):
                parts = [base_digest, src.id, shard, rel_digest[src.id]]
                if settings.reads_references:
                    # T-REFINFO B5: the `reference_scores` attempt of the shard, or "none" while the source has no
                    # references; only when S6 reads them, so a profile that does not hashes exactly as before
                    parts.append(f"references:{inputs.reference_attempt(src.id, shard) or 'none'}")
                probe = probe_source(inputs)
                if settings.probe is not None and probe is not None:
                    # T-032: the probe plan and block attempts of the source; only while the probe is on
                    parts.append(f"probe:{probe.digest(src.id)}")
                jobs.append((src.id, shard, route_shard_id(src.id, shard), digest_parts(*parts)))
        else:
            jobs.append((src.id, None, free_shard_id(src.id), digest_parts(base_digest, src.id, "free")))
    return RoutingPlan(
        ctxs,
        cal,
        refcal,
        shash,
        base_digest,
        reps,
        dict(reps_by_source),
        related,
        warnings,
        jobs,
        probe_cal,
        probe_artifact,
    )


def probe_source(inputs: RouterInputs) -> Any:
    """The probe scores S6 reads (`curation.probe.reader.ProbeScores`), or None when the inputs carry none (T-032)."""
    return getattr(inputs, "probe", None)


def routing_current(
    store: Storage,
    settings: RouterSettings,
    inputs: RouterInputs,
    *,
    relations: Relations | None = None,
) -> CurrentRouting:
    """Refuse (`RouterInputError`) unless every routing shard S6 would write for the current inputs is committed under
    the hash and digest S6 would give it (T-030 Part 3: under `gpu_pass.schedule.mode: lazy` nothing made from an
    older election is read). Reads states and the calibrators; computes and writes nothing. Returns what it
    validated: the reader must find exactly those attempts in the index it reads (`RoutingReader.__call__`), so an
    index left by an earlier S6 run, or by one that stopped before its index, is refused."""
    plan = plan_routing(store, settings, inputs, relations, read_representatives=False)
    shards: list[tuple[str, str, str]] = []
    for source_id, _, shard_id, digest in plan.jobs:
        state = store.read_state(STAGE, shard_id)
        if state is None or state.stage_hash != plan.shash or state.input_digest != digest:
            raise RouterInputError(
                f"routing shard {shard_id} is not committed for the current representatives, S3 scores and profile; "
                f"{RERUN_S6}"
            )
        shards.append((source_id, shard_id, state.attempt_id))
    return CurrentRouting(plan.shash, plan.base_digest, tuple(shards))


@dataclass(frozen=True)
class CurrentRouting:
    """What `routing_current` validated: the stage hash and base input digest S6 gives the current inputs, and per
    planned routing shard (plan order, the order `write_index` lists them in) its source, shard id and the attempt
    whose hash and digest were checked. The orphan shard is not planned: the reader checks it against these."""

    shash: str
    base_digest: str
    shards: tuple[tuple[str, str, str], ...]


def orphan_digest(base_digest: str, cluster_ids: Iterable[str]) -> str:
    """The input digest of the orphan shard: the base inputs and the clusters it routes (one recipe for the writer
    and for the bound reader)."""
    return digest_parts(base_digest, "orphans", *sorted(cluster_ids))


class CurrentRoutingReader:
    """The routing reader of a lazy profile, shared by S7 and S8 (and so by S9, the review export and the apply
    check, which read through the S8 reader): `routing_current` first, then the wrapped `RoutingReader` bound to the
    attempts that check validated."""

    def __init__(
        self,
        reader: RoutingReader,
        store: Storage,
        settings: RouterSettings,
        inputs: RouterInputs,
        relations: Relations | None = None,
    ) -> None:
        self._reader, self._store, self._settings = reader, store, settings
        self._inputs, self._relations = inputs, relations

    def __call__(self) -> tuple[list[pa.Table], str]:
        current = routing_current(self._store, self._settings, self._inputs, relations=self._relations)
        return self._reader(current)


def run_router(
    store: Storage,
    settings: RouterSettings,
    inputs: RouterInputs,
    *,
    relations: Relations | None = None,
) -> RouterSummary:
    """Route every cluster. `relations(source_id)` returns the concept-ordinal pairs whose relation drops a candidate
    (the concept tree, T-010); `None` means no relations exist yet: candidates stay unfiltered (more calls, never a lost
    concept) and the summary carries the `RELATIONS_ABSENT` warning."""
    plan = plan_routing(store, settings, inputs, relations)
    ctxs, cal, refcal, shash, base_digest = plan.ctxs, plan.cal, plan.refcal, plan.shash, plan.base_digest
    reps_by_source, related, warnings, jobs = plan.reps_by_source, plan.related, plan.warnings, plan.jobs
    assert plan.reps is not None
    reps = plan.reps

    def work(job: tuple[str, str | None, str, str]) -> ShardResult:
        sid, s3_shard, shard_id, digest = job
        verdict = store.resume_check(STAGE, shard_id, shash, digest)
        if verdict.done:
            return ShardResult(shard_id, sid, "resumed")
        if s3_shard is None:
            rows = [free_row(settings, ctxs, r) for r in reps_by_source.get(sid, [])]
        else:
            assert cal is not None
            rows = route_shard(
                settings,
                cal,
                inputs,
                ctxs,
                related,
                reps_by_source.get(sid, []),
                sid,
                s3_shard,
                refcal=refcal,
                probe_cal=plan.probe_cal,
            )
        counts: dict[str, int] = defaultdict(int)
        for r in rows:
            counts[r.band] += 1
        with store.shard_writer(STAGE, shard_id, shash, digest) as writer:
            writer.write_parquet(ROUTING_FILE, routing_table(rows, shash))
            writer.write_bytes(
                REPORT_FILE, json.dumps({"counts": counts, "source_id": sid}, sort_keys=True).encode()
            )
        return ShardResult(shard_id, sid, "done", dict(counts))

    results = _route_jobs(work, jobs, settings.workers)
    unrouted = unrouted_representatives(store, reps, jobs)
    if unrouted:
        results.append(route_orphans(store, settings, ctxs, shash, base_digest, unrouted, jobs))
        warnings.append(REPRESENTATIVE_UNROUTED)
    write_index(store, shash, jobs, probe_identity(settings), plan.probe_artifact)
    return RouterSummary(shash, results, warnings, [r["cluster_id"] for r in unrouted])


def _route_jobs(
    work: Callable[[tuple[str, str | None, str, str]], ShardResult],
    jobs: list[tuple[str, str | None, str, str]],
    workers: int,
) -> list[ShardResult]:
    """The shards on a worker pool, results in job order, the first failure in that order raised (as `pool.map`).
    T-HANG F5, the G2 rule of `dedup/run.py`: a shard is waited for with no cutoff until a stop is recorded (no
    watchdog, decision 467), then until stop + `runtime.teardown_timeout_s` (the published command clock); a failure
    cancels the queued shards and waits for the running ones only until the teardown cutoff (committed shards stay
    valid, a rerun resumes). Outside a command (no clock) both waits are for the shards, as before."""
    seconds = cancel.teardown_seconds()
    pool = ThreadPoolExecutor(max_workers=max(1, min(workers, len(jobs) or 1)))
    futures: list[Future[ShardResult]] = []
    results: list[ShardResult] = []
    try:
        for job in jobs:
            futures.append(pool.submit(work, job))
            futures[-1].add_done_callback(teardown.wake)
        for future in futures:
            teardown.await_settled(STAGE, "routing shard", future.done, lambda: cancel.stop_cutoff(seconds))
            results.append(future.result())  # done: returns or raises at once
    except BaseException as exc:
        pool.shutdown(wait=False, cancel_futures=True)
        entered = time.monotonic()
        teardown.exit_settled(
            exc,
            lambda: teardown.await_settled(
                STAGE,
                "running routing shards",
                lambda: all(f.done() for f in futures),
                lambda: None if seconds is None else teardown.close_deadline(seconds, entered),
            ),
        )
        raise
    pool.shutdown(wait=False)  # every task is done: the idle workers end on their own
    return results


def unrouted_representatives(
    store: Storage, reps: pa.Table, jobs: list[tuple[str, str | None, str, str]]
) -> list[dict[str, Any]]:
    """The representatives no committed routing shard holds (R-001: a cluster never vanishes silently)."""
    from curation.concepts.inputs import read_listed_table

    routed: set[str] = set()
    for _, _, shard_id, _ in jobs:
        state = store.read_state(STAGE, shard_id)
        if state is None:
            raise RouterInputError(f"routing shard {shard_id} has no committed state after the run")
        table = read_listed_table(store, state, ROUTING_FILE, columns=["cluster_id"])
        routed.update(table["cluster_id"].to_pylist())
    return [r for r in reps.to_pylist() if r["cluster_id"] not in routed]


def route_orphans(
    store: Storage,
    settings: RouterSettings,
    ctxs: dict[str, SourceCtx],
    shash: str,
    base_digest: str,
    unrouted: list[dict[str, Any]],
    jobs: list[tuple[str, str | None, str, str]],
) -> ShardResult:
    """Route the representatives no score shard claimed as `uncertain` with no own concept (no evidence is never `absent`),
    keeping the folder concepts of their members as candidates, in a shard of their own that the index lists."""
    shard_id = shard_id_for(ORPHAN_SHARD)
    digest = orphan_digest(base_digest, (r["cluster_id"] for r in unrouted))
    jobs.append((ORPHAN_SOURCE, None, shard_id, digest))
    if store.resume_check(STAGE, shard_id, shash, digest).done:
        return ShardResult(shard_id, ORPHAN_SOURCE, "resumed")
    rows = [no_evidence_row(settings, ctxs, r, UNCERTAIN) for r in unrouted]
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[row.band] += 1
    with store.shard_writer(STAGE, shard_id, shash, digest) as writer:
        writer.write_parquet(ROUTING_FILE, routing_table(rows, shash))
        writer.write_bytes(
            REPORT_FILE, json.dumps({"counts": counts, "source_id": ORPHAN_SOURCE}, sort_keys=True).encode()
        )
    return ShardResult(shard_id, ORPHAN_SOURCE, "done", dict(counts))


# protocol-bound: the index state's hash parts that name the probe evidence (T-032): the probe settings, and the bytes
# of the probe calibrator file the routing was made with; a hash part must be a sha256 digest, so "no file" is the
# digest of a fixed token
PROBE_PART, PROBE_ARTIFACT_PART = "probe", "probe_calibrator"
PROBE_PARTS = (PROBE_PART, PROBE_ARTIFACT_PART)
ARTIFACT_ABSENT = "sha256:" + hashlib.sha256(b"probe_calibrator.absent.v1").hexdigest()


@dataclass(frozen=True)
class RoutingProbe:
    """The probe evidence a routing index must have been made with (T-032, RR1-1 to RR1-3): the one freshness rule of
    the S6 writer and of every reader (eager and lazy S7 and S8, the probe fit), since an eager reader never recomputes
    the S6 stage hash. `settings` names the probe settings S6 routes with (`RouterProbe.view()`, the hook version and
    whether a fitted cut requires the calibrator); `parts(store)` (readers) adds the identity of the calibrator file as
    it is in the store NOW, so a refit, a deleted file or a newly required one refuses an index made before it;
    `recorded(artifact)` (the writer) adds the identity S6 planned with (`RoutingPlan.probe_artifact`, RR2-1)."""

    stage: ProbeSettings
    settings: str

    def parts(self, store: Storage) -> dict[str, str]:
        return self.recorded(probe_artifact_identity(store, self.stage))

    def recorded(self, artifact: str) -> dict[str, str]:
        return {PROBE_PART: self.settings, PROBE_ARTIFACT_PART: artifact}


def routing_probe(probe: RouterProbe | None, required: bool) -> RoutingProbe | None:
    """The one constructor of `RoutingProbe` (None while the probe is off): `probe_identity` and `probe_identity_of`
    both end here, so the writer and the readers cannot name the same probe differently."""
    if probe is None:
        return None
    body = {**probe.view(), "code_version": PROBE_HOOK_VERSION, "calibrator_required": required}
    return RoutingProbe(probe.stage, "sha256:" + hashlib.sha256(canonical(body)).hexdigest())


def probe_identity(settings: RouterSettings) -> RoutingProbe | None:
    """The probe evidence of a profile whose full router settings are loaded (the S6 writer, S7)."""
    return routing_probe(settings.probe, settings.probe_calibrator_required)


def probe_identity_of(config: Any) -> RoutingProbe | None:
    """The same identity from the probe-specific settings alone (eager S8, the probe fit, RR1-4): a value S6 or the fit
    owns, such as a `router.precision_target` sentinel, never refuses a reader of the routing."""
    from curation.probe.errors import ProbeConfigError
    from curation.probe.settings import DecisionProbe, calibrator_required
    from curation.profile import thaw

    from .errors import RouterConfigError

    values = thaw(config.values)
    try:
        probe, decision = RouterProbe.from_values(values), DecisionProbe.from_values(values)
    except ProbeConfigError as exc:
        raise RouterConfigError(str(exc)) from None
    return routing_probe(probe, calibrator_required(probe, decision))


def probe_artifact_identity(store: Storage, stage: ProbeSettings) -> str:
    """sha256 of the bytes of `concepts.probe.calibrator_artifact` in the store, or `ARTIFACT_ABSENT` without the file. The bytes, not
    the parsed document: the identity of whatever S6 found, whether or not S6 used it (a source without concepts)."""
    return artifact_identity(read_probe_artifact(store, stage))


def artifact_identity(raw: bytes | None) -> str:
    """The `probe_calibrator` hash part of calibrator bytes already read (`read_probe_artifact`; None: no file)."""
    return ARTIFACT_ABSENT if raw is None else "sha256:" + hashlib.sha256(raw).hexdigest()


def _probe_parts(state: ShardState) -> dict[str, str]:
    return {k: v for k, v in (state.parts() or {}).items() if k in PROBE_PARTS}


def write_index(
    store: Storage,
    shash: str,
    jobs: list[tuple[str, str | None, str, str]],
    probe: RoutingProbe | None = None,
    artifact: str | None = None,
) -> None:
    """The index of the committed routing shards (the reader of S7 and S8 follows it, like the decode-pass index): one
    row per shard with the attempt that holds it. Committed last, so a reader never sees a half-finished run. `probe`
    (`probe_identity`) and `artifact` (`RoutingPlan.probe_artifact`, the calibrator bytes the shards were routed with):
    recorded as hash parts only while the probe is on, so an off index keeps its bytes. The file is never read again
    here (RR2-1): a refit between planning and this call leaves the identity of the old bytes, which every reader then
    refuses. A committed index of the same shards is kept only when it records the same probe parts; else (an index of
    an older writer, or one made before the calibrator changed) it is published again, so rerunning S6 repairs it
    (RR1-2)."""
    if probe is not None and artifact is None:
        raise RouterInputError(
            "write_index got the probe settings without the calibrator identity S6 planned with: a wiring defect"
        )
    entries = []
    for sid, _, shard_id, _ in jobs:
        state = store.read_state(STAGE, shard_id)
        if state is None:
            raise RouterInputError(f"routing shard {shard_id} has no committed state after the run")
        entries.append({"shard_id": shard_id, "source_id": sid, "attempt_id": state.attempt_id})
    digest = digest_parts(shash, *(e["attempt_id"] for e in entries))
    parts = None if probe is None or artifact is None else probe.recorded(artifact)
    if store.resume_check(INDEX_STAGE, INDEX_SHARD, shash, digest).done:
        committed = store.read_state(INDEX_STAGE, INDEX_SHARD)
        if committed is not None and _probe_parts(committed) == (parts or {}):
            return
    table = pa.Table.from_pylist(entries, schema=INDEX_SCHEMA)
    with store.shard_writer(INDEX_STAGE, INDEX_SHARD, shash, digest, hash_parts=parts) as writer:
        writer.write_parquet(INDEX_FILE, table)


def probe_rows(tables: Sequence[pa.Table]) -> int:
    """Probe values in the routing rows (each non-null `probe_p`, each `absent_by` = probe): what an index without probe
    parts must not hold to be read as probe-off (an S6 writer before the parts recorded none, RR1-2). Shards older than
    T-032 have neither column and hold none."""
    n = 0
    for t in tables:
        if "probe_p" in t.column_names:
            n += t.num_rows - t["probe_p"].null_count
        if "absent_by" in t.column_names:
            n += int(pc.sum(pc.equal(t["absent_by"], BY_PROBE)).as_py() or 0)
    return n


class RoutingReader:
    """The current `routing` tables of the S6 index for THIS profile, read for one run of S7 or S8 (R-031).

    The index is data-root wide: S6 run for other sources leaves one that is not the profile's. The first call reads the
    index, refuses it unless its non-orphan sources are the profile's `source_ids` (`RouterPopulationError`, naming both
    sets) and PINS that attempt. Every later call reads the committed index again and refuses one that is not the pinned
    attempt (`RouterPopulationError` when it is for other sources, else `RouterInputError`), so the digest and the tables
    of one run come from the one attempt that was checked. A profile source with no entry is accepted only when its decode
    index is committed and lists no shard (an empty source has no cluster to lose, R-001; S3 and S6 take their shards from
    that index); when that cannot be read the source is refused by name.

    `current` (a lazy profile, `CurrentRoutingReader`): the index must be the one of the routing `routing_current`
    just validated, see `_check_current`; None (eager) reads as before Part 3.

    `probe` (T-032): the profile's `RoutingProbe` (None while its probe is off); the index must record the same probe
    parts, the calibrator file read from the store at each call, else `RouterInputError`. An index without probe parts
    is read as probe-off only when no routing row carries probe evidence (`probe_rows`)."""

    def __init__(self, store: Storage, source_ids: Sequence[str], probe: RoutingProbe | None = None) -> None:
        self.store, self.source_ids, self.probe = store, tuple(source_ids), probe
        self._pinned: str | None = None

    def __call__(self, current: CurrentRouting | None = None) -> tuple[list[pa.Table], str]:
        from curation.concepts.inputs import read_listed_table

        store = self.store
        index_state = store.read_state(INDEX_STAGE, INDEX_SHARD)
        if index_state is None:
            raise RouterInputError("the router has no committed index: run stage S6 first")
        made = _probe_parts(index_state)
        wanted = {} if self.probe is None else self.probe.parts(store)
        if made != wanted:
            raise RouterInputError(
                "the router index was made with other concepts.probe / router.probe settings or another probe "
                f"calibrator file than this profile's (index {_named(made)}; profile {_named(wanted)}); {RERUN_S6}"
            )
        entries = read_listed_table(store, index_state, INDEX_FILE).to_pylist()
        if current is not None:
            self._check_current(index_state, entries, current)
        if index_state.attempt_id != self._pinned:
            self._check_population(entries)
            if self._pinned is not None:
                raise RouterInputError(
                    f"the router index changed during this run (attempt {self._pinned} was read first, "
                    f"{index_state.attempt_id} is committed now); run the stage again"
                )
            self._pinned = index_state.attempt_id
        tables: list[pa.Table] = []
        for e in entries:
            state = store.read_state(STAGE, e["shard_id"])
            if (
                state is None
                or state.attempt_id != e["attempt_id"]
                or state.stage_hash != index_state.stage_hash
            ):
                raise RouterInputError(
                    f"routing shard {e['shard_id']} is not the attempt the index lists (rerun S6)"
                )
            if current is not None and e["source_id"] == ORPHAN_SOURCE:
                held = read_listed_table(store, state, ROUTING_FILE, columns=["cluster_id"])
                if state.input_digest != orphan_digest(current.base_digest, held["cluster_id"].to_pylist()):
                    raise RouterInputError(
                        f"routing shard {e['shard_id']} (the unrouted representatives) was not made from the "
                        f"current representatives and S3 scores; {RERUN_S6}"
                    )
            tables.append(read_listed_table(store, state, ROUTING_FILE))
        if not made and (n := probe_rows(tables)):
            # no probe parts: probe-off only on evidence; an older S6 writer left probe-on rows unmarked (RR1-2)
            raise RouterInputError(
                f"the router index records no probe settings but {n} routing value(s) carry probe evidence (an S6 run "
                f"with concepts.probe on, from before the index recorded it); {RERUN_S6}"
            )
        return tables, digest_parts(index_state.stage_hash, index_state.attempt_id)

    @staticmethod
    def _check_current(
        index_state: ShardState, entries: list[dict[str, Any]], current: CurrentRouting
    ) -> None:
        """Bind the index that is read to what `routing_current` validated: its stage hash is the current one, its
        planned entries are exactly the validated (source, shard, attempt) triples in plan order, and at most one
        orphan entry follows them (its hash and digest are checked where its state is read). The orphan shard needs
        no plan of its own: S6 derives it from the representatives and the planned shards, which the validated
        digests bind, so an index that lists exactly these attempts was written for this routing."""
        planned = [(e["source_id"], e["shard_id"], e["attempt_id"]) for e in entries]
        orphans = [p for p in planned if p[0] == ORPHAN_SOURCE]
        if orphans:
            planned = planned[: -len(orphans)]
        if (
            index_state.stage_hash != current.shash
            or tuple(planned) != current.shards
            or len(orphans) > 1
            or any(shard != shard_id_for(ORPHAN_SHARD) for _, shard, _ in orphans)
        ):
            raise RouterInputError(
                f"the router index lists {len(planned)} routing shard(s) of another S6 run, not the "
                f"{len(current.shards)} committed for the current representatives, S3 scores and profile (S6 "
                f"stopped before it wrote its index, or the index is older); {RERUN_S6}"
            )

    def _check_population(self, entries: list[dict[str, Any]]) -> None:
        found = {e["source_id"] for e in entries} - {ORPHAN_SOURCE}
        wanted = set(self.source_ids)
        foreign = sorted(found - wanted)
        absent = {sid: self._not_empty(sid) for sid in sorted(wanted - found)}
        unexplained = {sid: why for sid, why in absent.items() if why is not None}
        if not foreign and not unexplained:
            return
        parts = [
            f"profile sources: {', '.join(sorted(wanted)) or 'none'}",
            f"sources in the index: {', '.join(sorted(found)) or 'none'}",
        ]
        if foreign:
            parts.append(f"not in the profile: {', '.join(foreign)}")
        for sid, why in unexplained.items():
            parts.append(f"source {sid!r} has no routing shard and {why}")
        raise RouterPopulationError(
            "the router index was not built for this profile's sources ("
            + "; ".join(parts)
            + "); run `python -m curation route` for this profile, then this stage again"
        )

    def _not_empty(self, source_id: str) -> str | None:
        """None when the source holds no image (its decode index is committed and lists no shard), else why it is not
        shown to be empty."""
        from curation.decode import IndexStale
        from curation.decode.index import read_index

        try:
            shards = read_index(self.store, source_id)
        except (LookupError, IndexStale) as exc:
            return f"its decode index cannot be read ({exc}), so it is not shown to hold no image"
        if shards:
            return (
                f"its decode index lists {len(shards)} shard(s), so the index lacks a source that has images"
            )
        return None


def _named(parts: Mapping[str, str]) -> str:
    if not parts:
        return "probe off"
    shown = {k: "no file" if v == ARTIFACT_ABSENT else v for k, v in parts.items()}
    return ", ".join(f"{k} {shown.get(k, 'none')}" for k in PROBE_PARTS)


def read_routing(
    store: Storage, source_ids: Sequence[str], probe: RoutingProbe | None = None
) -> tuple[list[pa.Table], str]:
    """One checked read of the current `routing` tables (one per committed shard, in index order) and a digest of the
    attempts they come from; see `RoutingReader` (a run that reads more than once uses one reader, which pins the
    attempt). A shard replaced after the index was written, a missing index, an index for other sources or one made
    with other probe evidence than `probe` (`probe_identity`, `probe_identity_of`) raises."""
    return RoutingReader(store, source_ids, probe)()


def free_row(settings: RouterSettings, ctxs: dict[str, SourceCtx], rep: dict[str, Any]) -> RoutingRow:
    """A cluster whose representative is a free-style image: general filters only, no own concept. When a member sits in a
    folder-mode folder, that folder is a candidate concept of the cluster (R-005: the folders of every member), so the
    cluster is `uncertain` with those candidates and S7 asks them; without any, it is `general_only` and never queued."""
    return no_evidence_row(settings, ctxs, rep, GENERAL_ONLY)


def no_evidence_row(
    settings: RouterSettings, ctxs: dict[str, SourceCtx], rep: dict[str, Any], band_without_candidates: str
) -> RoutingRow:
    found: dict[tuple[str, int], dict[str, Any]] = {}
    _add_member_candidates(found, ctxs, rep["members"], None, None, {}, lambda _o: False)
    candidates = _sorted_candidates(found)
    band = UNCERTAIN if candidates else band_without_candidates
    return RoutingRow(
        cluster_id=rep["cluster_id"],
        content_id=rep["content_id"],
        source_id=rep["source_id"],
        relative_path=rep["relative_path"],
        band=band,
        priority=priority(settings, None) if band == UNCERTAIN else None,
        concept_ordinal=None,
        n_keywords=None,
        p_present=None,
        proto_cos_own=None,
        folder_review=False,
        candidates=candidates,
    )


def _nan(v: float | None) -> float:
    return float("nan") if v is None else float(v)


@dataclass(frozen=True, slots=True)
class RefValues:
    """The reference evidence of one (image, concept) pair from S3 `reference_scores` (T-REFINFO B5). `present` is
    False when the concept has no selected reference other than the image's own content (`ref_centroid` null): then
    every z is null too. Decision 292: `present` chooses the branch (the reference head and cuts, or the no-reference
    ones); a z still null on a present pair (no scale) takes the reference head's fitted fill."""

    present: bool
    centroid_z: float | None
    max_z: float | None
    topm_z: float | None


NO_REFERENCES = RefValues(False, None, None, None)


def _feature_row(
    names: tuple[str, ...],
    *,
    rank: int | None,
    n: int,
    z: float | None,
    margin: float | None,
    proto: float | None,
    own: bool,
    ref: RefValues = NO_REFERENCES,
) -> list[float]:
    values = {
        "rank_fraction": float("nan") if rank is None else rank / n,
        "z": _nan(z),
        "margin": _nan(margin),
        "proto_cos": _nan(proto),
        "is_own": 1.0 if own else 0.0,
        "ref_centroid_z": _nan(ref.centroid_z),
        "ref_max_z": _nan(ref.max_z),
        "ref_topm_z": _nan(ref.topm_z),
    }
    return [values[name] for name in names]


feature_row = _feature_row  # public for the fit mode (T-022b): it must build the rows exactly as S6 does


@dataclass(frozen=True, slots=True)
class ConceptPairs:
    """The concept-head pairs of one image: its own pair (features and prototype cosine) when S3 scored the own
    concept, and the candidates (ordinal, features, text score) in order: the text top-K, then (with
    `router.candidates.reference_ann`) the concepts only the reference ANN found, in ascending ordinal."""

    own: tuple[list[float], float | None] | None
    candidates: list[tuple[int, list[float], float]]
    ann_only: frozenset[int] = frozenset()  # the candidates only the reference ANN found
    # decision 292: the pairs whose concept has references while `ref_features` is given: their features are the
    # reference head's (`ref_features`), every other pair's are `features`, exactly as without references
    own_ref: bool = False
    ref_candidates: frozenset[int] = frozenset()


def _ref_index(ref_row: Mapping[str, Any] | None) -> dict[int, int]:
    return {} if ref_row is None else {int(o): i for i, o in enumerate(ref_row["concept_ids"])}


def _ref_values(ref_row: Mapping[str, Any] | None, index: dict[int, int], ordinal: int) -> RefValues:
    if ref_row is None:
        return NO_REFERENCES  # the source has no reference chain: no concept of it has references
    i = index.get(ordinal)
    if i is None:
        raise RouterInputError(
            f"reference_scores of content {ref_row['content_id']} lacks concept {ordinal}, which S6 scores "
            "(S3 writes the own concepts and the text top-K of every image): rerun S3"
        )
    if ref_row["ref_centroid"][i] is None:
        return NO_REFERENCES
    return RefValues(True, ref_row["ref_centroid_z"][i], ref_row["ref_max_z"][i], ref_row["ref_topm_z"][i])


def concept_pairs(
    features: tuple[str, ...],
    row: Mapping[str, Any],
    ref_row: Mapping[str, Any] | None,
    own: int | None,
    *,
    n: int,
    top_k: int,
    reference_ann: bool,
    ref_features: tuple[str, ...] | None = None,
) -> ConceptPairs:
    """The one code path of S6 (`_own_features`) and the fit rows (`fit/pairs.py::router_pairs`): `row` is the image's
    `concept_scores` row, `ref_row` its `reference_scores` row (None: the source has no references, or S6 does not read
    them), `own` the ordinal of its folder's concept (None: no concept). An ANN-only candidate takes its exact text
    rank and z from `reference_scores`; its margin is null (it has no top-K neighbour), filled by the head's fill.
    `ref_features` (decision 292, None: references off): a pair whose concept has references gets these features and
    is marked in `own_ref` / `ref_candidates`; every other pair keeps `features`, so its row is that of a run without
    references."""
    index = _ref_index(ref_row)

    def feats_of(ref: RefValues, **kw: Any) -> tuple[list[float], bool]:
        on = ref_features is not None and ref.present
        return _feature_row(ref_features if on and ref_features else features, ref=ref, **kw), on

    own_pair: tuple[list[float], float | None] | None = None
    own_ref = False
    if own is not None and own in row["own_concept_ids"]:
        i = row["own_concept_ids"].index(own)
        proto = row["proto_cos_own"][i]
        own_feats, own_ref = feats_of(
            _ref_values(ref_row, index, own),
            rank=row["own_rank"][i],
            n=n,
            z=row["own_z"][i],
            margin=row["own_margin"][i],
            proto=proto,
            own=True,
        )
        own_pair = (own_feats, None if proto is None else float(proto))
    cands: list[tuple[int, list[float], float]] = []
    ann_only: set[int] = set()
    ref_cands: set[int] = set()
    ids, sc, zz = row["topk_concept_ids"][:top_k], row["topk_scores"], row["topk_z"]
    for j, cid in enumerate(ids):
        if cid == own:
            continue
        nxt = sc[j + 1] if j + 1 < len(sc) and j + 1 < len(ids) else None
        margin = None if nxt is None else float(sc[j]) - float(nxt)
        feats, on = feats_of(
            _ref_values(ref_row, index, int(cid)),
            rank=j + 1,
            n=n,
            z=zz[j],
            margin=margin,
            proto=None,
            own=False,
        )
        cands.append((int(cid), feats, float(sc[j])))
        if on:
            ref_cands.add(int(cid))
    if reference_ann and ref_row is not None:
        taken = {int(c) for c in ids} | ({own} if own is not None else set())
        for i, (cid, bits) in enumerate(zip(ref_row["concept_ids"], ref_row["found_by"], strict=True)):
            o = int(cid)
            if not bits & FOUND_ANN or o in taken:
                continue
            rank, z = ref_row["text_rank"][i], ref_row["text_z"][i]
            feats, on = feats_of(
                _ref_values(ref_row, index, o), rank=rank, n=n, z=z, margin=None, proto=None, own=False
            )
            cands.append((o, feats, float(ref_row["text_score"][i])))
            ann_only.add(o)
            if on:
                ref_cands.add(o)
    return ConceptPairs(own_pair, cands, frozenset(ann_only), own_ref, frozenset(ref_cands))


@dataclass(slots=True)
class _Pending:
    """One cluster while its probabilities are computed."""

    rep: dict[str, Any]
    ordinal: int | None = None
    n_keywords: int | None = None
    own_feat: list[float] | None = None
    ann_only: frozenset[int] = frozenset()
    own_ref: bool = False  # decision 292: the own pair takes the reference head and cuts
    ref_candidates: frozenset[int] = frozenset()
    cand_feats: list[tuple[int, list[float], float]] = field(
        default_factory=list
    )  # (ordinal, features, score)
    p_own: float | None = None
    proto_cos: float | None = None
    cand_p: dict[int, float] = field(default_factory=dict)


def route_shard(
    s: RouterSettings,
    cal: Calibrator,
    inputs: RouterInputs,
    ctxs: dict[str, SourceCtx],
    related: dict[str, set[frozenset[int]]],
    reps: list[dict[str, Any]],
    source_id: str,
    s3_shard: str,
    *,
    refcal: ReferenceCalibrator | None = None,
    probe_cal: ProbeCalibrator | None = None,
) -> list[RoutingRow]:
    if (refcal is None) != (s.reference is None):
        raise RouterInputError(
            "router.reference and the reference calibrator must come together (decision 292)"
        )
    ctx = ctxs[source_id]
    held = set(inputs.shard_files(source_id, s3_shard)["relative_path"].to_pylist())
    claimed = [r for r in reps if r["relative_path"] in held]
    # decision 307: a representative directly in the root is free-style: the free-style row (member folders only, R-005),
    # never an own concept or a text top-K candidate (S3 holds no row for it)
    free = [free_row(s, ctxs, r) for r in claimed if not is_concept_folder(FOLDER, r["folder"])]
    claimed = [r for r in claimed if is_concept_folder(FOLDER, r["folder"])]
    if not claimed:
        return free
    scores = inputs.concept_scores(source_id, s3_shard)
    wanted = pa.array(sorted({r["content_id"] for r in claimed}))
    scores = scores.filter(pc.is_in(scores["content_id"], value_set=wanted))
    by_content: dict[str, dict[str, Any]] = {}
    for row in scores.to_pylist():
        by_content.setdefault(
            row["content_id"], row
        )  # one row per S2 shard that holds the content: the first is used
    refs = _reference_rows(s, inputs, source_id, s3_shard, wanted)
    pend = [_Pending(r) for r in claimed]
    # phase A: the composite probability of the own concept and of the top-K (and reference ANN) candidates
    for p in pend:
        cid = p.rep["content_id"]
        row = by_content.get(cid)
        ref_row = None if refs is None or row is None else refs.get(cid)
        if refs is not None and row is not None and ref_row is None:
            raise RouterInputError(
                f"reference_scores of shard {s3_shard} has no row for content {cid}, which concept_scores holds: rerun S3"
            )
        _own_features(s, ctx, p, row, ref_row)
    # decision 292: each head predicts only its own branch's pairs (the no-reference ones as without references)
    for head, on in ((cal.concept, False), (None if refcal is None else refcal.concept, True)):
        if head is None:
            continue
        own_rows = [p for p in pend if p.own_feat is not None and p.own_ref == on]
        if own_rows:
            probs = head.predict(np.asarray([p.own_feat for p in own_rows], dtype=np.float64))
            for p, v in zip(own_rows, probs, strict=True):
                p.p_own = float(v)
        flat = [(p, o, f) for p in pend for o, f, _ in p.cand_feats if (o in p.ref_candidates) == on]
        if flat:
            probs = head.predict(np.asarray([f for _, _, f in flat], dtype=np.float64))
            for (p, o, _), v in zip(flat, probs, strict=True):
                p.cand_p[o] = float(v)
    if refcal is not None:
        for p in pend:  # the candidate order of `concept_pairs`, whichever head scored each
            p.cand_p = {o: p.cand_p[o] for o, _, _ in p.cand_feats}
    # T-032: the calibrated out-of-fold probe probability of each own pair (None while the probe is off or unfitted)
    logits: Mapping[tuple[str, int], float | None] = {}
    probe = probe_source(inputs)
    if s.probe is not None and probe_cal is not None and probe is not None:
        logits = probe.logits(source_id)
    # bands
    rows: list[RoutingRow] = []
    partial: list[tuple[_Pending, RoutingRow]] = []
    for p in pend:
        rep = p.rep
        absent_by: str | None = None
        p_probe: float | None = None
        if p.ordinal is None or p.n_keywords is None:
            band, folder_review = (
                "uncertain",
                False,
            )  # no concept of S3 for the folder: no evidence, never absent
            n_kw = None
        else:
            n_kw = p.n_keywords
            healthy = ctx.healthy.get(p.ordinal, True)
            if probe_cal is not None:
                p_probe = probe_cal.p(logits.get((rep["content_id"], p.ordinal)))
            band, absent_by = band_and_signal(
                s.branch(p.own_ref), Evidence(n_kw, p.p_own, p.proto_cos, p_probe, healthy)
            )
            folder_review = not healthy
        row = RoutingRow(
            cluster_id=rep["cluster_id"],
            content_id=rep["content_id"],
            source_id=rep["source_id"],
            relative_path=rep["relative_path"],
            band=band,
            priority=queue_priority(s, p.own_ref, p.p_own, p_probe),
            concept_ordinal=p.ordinal,
            n_keywords=n_kw,
            p_present=p.p_own,
            proto_cos_own=p.proto_cos,
            folder_review=folder_review,
            candidates=_candidates(s, ctxs, related, p, source_id),
            model_id=cal.model_id,
            probe_p=p_probe,
            absent_by=absent_by,
        )
        rows.append(row)
        if band == PARTIAL:
            partial.append((p, row))
    # phase B: per-keyword probabilities of the partial band (same calibrator, keyword head)
    if partial:
        _keyword_p(s, cal, inputs, ctx, partial, source_id, s3_shard)
    return rows + free


def _reference_rows(
    s: RouterSettings, inputs: RouterInputs, source_id: str, s3_shard: str, wanted: pa.Array
) -> dict[str, dict[str, Any]] | None:
    """content id -> its `reference_scores` row (the first per content, as `concept_scores`), or None when S6 does not
    read references or the source has none (then every reference feature is null and `has_references` is 0)."""
    if not s.reads_references or inputs.reference_attempt(source_id, s3_shard) is None:
        return None
    table = inputs.reference_scores(source_id, s3_shard)
    table = table.filter(pc.is_in(table["content_id"], value_set=wanted))
    out: dict[str, dict[str, Any]] = {}
    for r in table.to_pylist():
        out.setdefault(r["content_id"], r)
    return out


def _own_features(
    s: RouterSettings,
    ctx: SourceCtx,
    p: _Pending,
    row: dict[str, Any] | None,
    ref_row: dict[str, Any] | None = None,
) -> None:
    p.ordinal = ctx.folder_ordinal.get(p.rep["folder"])
    if p.ordinal is not None:
        p.n_keywords = ctx.n_keywords[p.ordinal]
    if row is None:
        return
    pairs = concept_pairs(
        s.features,
        row,
        ref_row,
        p.ordinal,
        n=ctx.n_concepts,
        top_k=s.top_k,
        reference_ann=s.reference_ann,
        ref_features=None if s.reference is None else s.reference.features,
    )
    if pairs.own is not None:
        p.own_feat, p.proto_cos = pairs.own
    p.cand_feats.extend(pairs.candidates)
    p.ann_only = pairs.ann_only
    p.own_ref = pairs.own_ref
    p.ref_candidates = pairs.ref_candidates


def queue_priority(s: RouterSettings, own_ref: bool, p_own: float | None, p_probe: float | None) -> float:
    """The S7 queue priority of a pair (highest first). Today's order (`router.probe.priority: p_own`, or the probe
    off) is `bands.priority`. With `probe_doubt` (T-032X, decision 473 arm c) a pair with a probe probability gets its
    doubt, `1 - p_probe`; a pair without one (too few positives, no concept) keeps its `p_own` priority, which is on
    the same [0, 1] scale. Pure: it orders requests and changes no band, cut or outcome."""
    if s.probe is not None and s.probe.orders_by_probe and p_probe is not None:
        return 1.0 - p_probe
    return priority(s.branch(own_ref), p_own)


def _candidates(
    s: RouterSettings,
    ctxs: dict[str, SourceCtx],
    related: dict[str, set[frozenset[int]]],
    p: _Pending,
    source_id: str,
) -> list[dict[str, Any]]:
    ctx = ctxs[source_id]
    pairs = related.get(source_id, set())

    def dropped(ordinal: int) -> bool:
        return p.ordinal is not None and frozenset((p.ordinal, ordinal)) in pairs

    found: dict[tuple[str, int], dict[str, Any]] = {}
    for ordinal, pv in p.cand_p.items():
        if pv >= s.branch(ordinal in p.ref_candidates).candidate_p_min and not dropped(ordinal):
            found[(source_id, ordinal)] = {
                "source_id": source_id,
                "concept_ordinal": ordinal,
                "folder": ctx.ordinal_folder[ordinal],
                "p_present": pv,
                "via": VIA_REFERENCE if ordinal in p.ann_only else VIA_TOPK,
            }
    _add_member_candidates(
        found, ctxs, p.rep["members"], (source_id, p.ordinal), source_id, p.cand_p, dropped
    )
    return _sorted_candidates(found)


def _add_member_candidates(
    found: dict[tuple[str, int], dict[str, Any]],
    ctxs: dict[str, SourceCtx],
    members: list[dict[str, Any]],
    own_key: tuple[str, int | None] | None,
    source_id: str | None,
    cand_p: dict[int, float],
    dropped: Callable[[int], bool],
) -> None:
    """The folders of the cluster's members are candidate concepts (R-005). `source_id` is the representative's source when
    it is a folder-mode source (then `cand_p` holds its probabilities and `dropped` its relations), else None."""
    for member in members:
        mctx = ctxs.get(member["source_id"])
        if mctx is None:
            continue  # a free-style member has no concept
        m_ord = mctx.folder_ordinal.get(member["folder"])
        if m_ord is None:
            continue
        key = (member["source_id"], m_ord)
        if key == own_key:
            continue
        same = source_id is not None and member["source_id"] == source_id
        if same and dropped(m_ord):
            continue
        if key in found:
            # the union of the provenances: a concept already reached through a member folder keeps its label when a
            # second member of the same concept arrives
            via = found[key]["via"]
            if via == VIA_REFERENCE:
                found[key]["via"] = VIA_REFERENCE_MEMBER
            elif via == VIA_TOPK:
                found[key]["via"] = VIA_BOTH
        else:
            found[key] = {
                "source_id": member["source_id"],
                "concept_ordinal": m_ord,
                "folder": member["folder"],
                "p_present": cand_p.get(m_ord) if same else None,
                "via": VIA_MEMBER,
            }


def _sorted_candidates(found: dict[tuple[str, int], dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        found.values(),
        key=lambda c: (
            c["p_present"] is None,
            -(c["p_present"] or 0.0),
            c["source_id"],
            c["concept_ordinal"],
        ),
    )


def _keyword_p(
    s: RouterSettings,
    cal: Calibrator,
    inputs: RouterInputs,
    ctx: SourceCtx,
    partial: list[tuple[_Pending, RoutingRow]],
    source_id: str,
    s3_shard: str,
) -> None:
    kws = inputs.keyword_scores(source_id, s3_shard)
    wanted = pa.array(sorted({p.rep["content_id"] for p, _ in partial}))
    kws = kws.filter(pc.is_in(kws["content_id"], value_set=wanted))
    index: dict[tuple[str, int, int], dict[str, Any]] = {}
    for r in kws.to_pylist():
        index.setdefault((r["content_id"], r["concept_ordinal"], r["keyword_index"]), r)
    feats: list[list[float]] = []
    slots: list[tuple[RoutingRow, int]] = []
    for p, row in partial:
        assert p.ordinal is not None and p.n_keywords is not None
        row.keyword_p = [
            {"keyword_index": k, "p_present": None, "present_by_score": False} for k in range(p.n_keywords)
        ]
        for k in range(p.n_keywords):
            r = index.get((p.rep["content_id"], p.ordinal, k))
            if r is None:
                continue  # S3 has no score for that keyword: its probability is null, never a guess
            feats.append(
                _feature_row(
                    s.keyword_features,
                    rank=r["rank"],
                    n=ctx.n_keyword_texts,
                    z=r["z"],
                    margin=None,
                    proto=None,
                    own=True,
                )
            )
            slots.append((row, k))
    if feats:
        probs = cal.keyword.predict(np.asarray(feats, dtype=np.float64))
        for (row, k), v in zip(slots, probs, strict=True):
            row.keyword_p[k]["p_present"] = float(v)
    for _, row in partial:
        flags = present_by_score(s, [e["p_present"] for e in row.keyword_p])
        for e, f in zip(row.keyword_p, flags, strict=True):
            e["present_by_score"] = f
