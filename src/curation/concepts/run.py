"""Stage S3 over every folder-mode source: discover the concepts, encode their texts, build the prototypes, measure the
exact statistics, score every S2 shard, and compute folder health. Free-style sources skip the stage.

The steps of a source (each commits its own shards, so a killed run resumes at the first unfinished one, R-031):
1. discovery of the concepts and their keywords, before any model or GPU work (a keyword may hold any character:
   decision 152);
2. `concept_text`: the queries and keyword texts encoded by a worker (stage hash: the text tower only, so adding images
   never re-encodes text);
3. `concepts`: the concepts table, the prototypes and the concept report (written by the parent: no GPU);
4. `concept_stats`: one shard per block of columns, on the workers; at the same time, with references, the reference
   selection (parent), `reference_nearest` (workers), `concept_references` (parent), then `reference_stats` (workers);
5. `concept_scores`: one shard per S2 shard, on the workers, reading the statistics read-only (decision 92);
6. `reference_scores` (workers, after `concept_scores` and `reference_stats`) and `concept_health` (parent, after the
   scores).
Steps 2-6 of every source are nodes of one graph run by `schedule.run_nodes` on one worker pool (T-RESOPT-CONCEPTS): a
node starts when the nodes it reads are done, so independent steps and sources overlap (`concepts.run.overlap`).
The parent owns no result: every result is a committed shard, found again from storage by `current_chain`."""

from __future__ import annotations

import importlib.util
import json
import threading
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow as pa

from curation.decode.index import index_digest, read_index
from curation.decode.listing import INFO_REFERENCE_ENTRY, REFERENCE_ENTRY
from curation.decode.settings import DecodeConfigError, check_info_roots, check_source_roots
from curation.gpu_pass import devices
from curation.gpu_pass.adapters import AdapterFactory, default_adapter_factory
from curation.gpu_pass.adopt import adoption_of as gpu_adoption_of
from curation.gpu_pass.errors import GpuPassInputError
from curation.gpu_pass.launch import WorkerLauncher
from curation.gpu_pass.plan import STAGE as GPU_STAGE
from curation.gpu_pass.plan import plan_reference_jobs
from curation.gpu_pass.run import PassReport
from curation.gpu_pass.stagehash import stage_hash_of
from curation.ground_truth.config import FolderModeSettings
from curation.storage import ShardState, StageAdoption, Storage, adopt_preflight

from .adopt import adoption_of
from .compute import NO_TEXT_ENCODER, commit_empty_scores, commit_shard, run_text_task
from .discover import Discovery, ReferenceFile, SourceInput, discover
from .errors import ConceptsConfigError, ConceptsInputError, ConceptsMemoryError, ConceptsStale
from .health import folder_counts_of, health_table
from .inputs import (
    ShardRef,
    committed,
    folder_counts,
    plan_s2,
    population_rows,
    read_embeddings,
    read_listed_table,
    s2_digest,
)
from .plan import (
    Hashes,
    RefStatsBlock,
    SourceContext,
    concepts_shard_id,
    digest_of,
    health_shard_id,
    queries_digest,
    ref_nearest_shard_id,
    references_shard_id,
    scores_digest,
    stage_hash,
    stats_blocks,
    text_shard_id,
)
from .prototypes import build_prototypes
from .queries import KIND_KEYWORD, QueryRow, build_queries, concept_text_hashes
from .references import (
    Selection,
    assemble_references,
    embedding_wanted,
    reference_rows,
    select_references,
    unit_rows,
)
from .refnear import inputs_digest as near_inputs_digest
from .refnear import read_nearest
from .refnear import task_digest as near_task_digest
from .refnear import write_inputs as write_near_inputs
from .refstage import ReferenceContext, ref_scores_digest, ref_stats_blocks
from .schedule import Execution, Node, Snapshot, run_nodes
from .settings import ConceptsSettings
from .tables import (
    CONCEPTS_SCHEMA,
    FILE_CONCEPTS,
    FILE_HEALTH,
    FILE_PROTOTYPES,
    FILE_REFERENCE_CENTROIDS,
    FILE_REFERENCE_VECTORS,
    FILE_REFERENCES,
    FILE_REPORT,
    FILE_TEXT,
    REFERENCES_SCHEMA,
    STAGE_CONCEPTS,
    STAGE_HEALTH,
    STAGE_REF_NEAREST,
    STAGE_REF_SCORES,
    STAGE_REF_STATS,
    STAGE_REFERENCES,
    STAGE_SCORES,
    STAGE_STATS,
    STAGE_TEXT,
    fixed_list,
    prototype_table,
    reference_centroids_schema,
    reference_vectors_schema,
)
from .worker import (
    RefNearTask,
    RefScoreTask,
    RefStatsTask,
    ScoreTask,
    StatPartTask,
    StatsTask,
    Task,
    TextTask,
)


@dataclass
class SourceReport:
    source_id: str
    n_concepts: int = 0
    n_keywords: int = 0
    n_images: int = 0
    stats_block_width: int = 0
    done_before: list[str] = field(default_factory=list)  # stage names that were already committed (resume)
    ran: list[str] = field(default_factory=list)  # stage names this run executed
    notes: list[str] = field(default_factory=list)
    keyword_sources: dict[str, int] = field(default_factory=dict)  # `keywords_source` -> concepts
    # the reference images per concept (decisions 273, 274; `Discovery.reference_report`); empty when disabled
    references: dict[str, object] = field(default_factory=dict)
    # stage -> counts (`current`, `kept_stale`, `no_parts`, `redo`, `ran_new`); only for a stage listed in
    # `runtime.adopt_stale_config` (T-ADOPTSTALE)
    adopted: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass
class ConceptsReport:
    sources: dict[str, SourceReport] = field(default_factory=dict)
    # the one worker pool of the stage (T-RESOPT-CONCEPTS); empty when no task ran on a worker
    executions: list[PassReport] = field(default_factory=list)


@dataclass(frozen=True)
class Prepared:
    """What a source's steps start from; computed before any model or GPU work."""

    source: SourceInput
    refs: tuple[ShardRef, ...]
    discovery: Discovery
    queries: tuple[QueryRow, ...]
    n_images: int
    s2: str
    hashes: Hashes
    counts_digest: str
    # T-REFINFO B3: the reference jobs' S2 shards; None when the stage does not run (disabled, or no concept of the
    # source has a reference folder)
    reference_refs: tuple[ShardRef, ...] | None = None
    reference_basis: str = ""


def prepare_source(store: Storage, settings: ConceptsSettings, source: SourceInput) -> Prepared:
    # T-REFINFO B2: no info tree may overlap any source root (this source lists its own root: another source's info tree
    # inside it would become image rows), another info tree or the data root; checked again after resolving links now,
    # before any view is built. `source` stands for its own entry of the profile's list.
    everyone = [(s.id, s.root, s.info_root) for s in settings.rules.sources if s.id != source.id]
    try:
        # T-ROOTOVERLAP: the sources' roots are disjoint (the same function as S0 and the profile rule)
        # in profile order, so the error names the two sources in the order S0 and the profile rule name them
        listed = [(s.id, source.root if s.id == source.id else s.root) for s in settings.rules.sources]
        if all(i != source.id for i, _ in listed):
            listed.append((source.id, source.root))  # a source the profile does not list: last
        check_source_roots(store.project_root, listed)
        check_info_roots(
            store.project_root,
            store.settings.data_root,
            [*everyone, (source.id, source.root, source.info_root)],
        )
    except DecodeConfigError as exc:
        raise ConceptsInputError(str(exc)) from None
    refs = plan_s2(store, settings, source.id)
    counts = folder_counts(store, refs)
    if not counts:
        raise ConceptsInputError(f"source {source.id!r} has no folder that holds images")
    refuse_reference_images(settings, source.id, counts)
    view = store.input_view(source.root, what=f"input.sources[{source.id}].root")
    info_view = None
    if source.info_root is not None:
        info_view = store.input_view(source.info_root, what=f"input.sources[{source.id}].info_root")
    generated = None
    ctx = settings.create_context
    if ctx is not None and ctx.enabled:
        # T-CTXGEN (decision 330 Q2): refused while a target folder has no committed generated text
        from .context import generated_texts

        generated = generated_texts(store, settings, ctx, source)
    discovery = discover(
        view, source, settings.rules, counts, reference_files(store, settings, source), info_view, generated
    )
    queries = tuple(build_queries(discovery.concepts, settings.queries, settings.query_text))
    # S3's image population: the embedded contents of the concept folders (decision 307: root files are free-style)
    n_images = sum(store.map_reads(lambda r: population_rows(store, r), list(refs)))
    if n_images == 0 and discovery.concepts:
        raise ConceptsInputError(f"source {source.id!r}: S2 holds no embedding of a concept folder's image")
    hashes = Hashes(
        *(
            stage_hash(settings, s)
            for s in (
                STAGE_TEXT,
                STAGE_CONCEPTS,
                STAGE_STATS,
                STAGE_SCORES,
                STAGE_HEALTH,
                STAGE_REFERENCES,
                STAGE_REF_STATS,
                STAGE_REF_SCORES,
                STAGE_REF_NEAREST,
            )
        )
    )
    reference_refs: tuple[ShardRef, ...] | None = None
    basis = ""
    if settings.rules.folder_mode.reference.enabled and discovery.references:
        reference_refs = plan_reference_s2(store, settings, source, discovery)
        basis = reference_basis(store, settings, source, discovery)
    return Prepared(
        source,
        tuple(refs),
        discovery,
        queries,
        n_images,
        s2_digest(refs),
        hashes,
        digest_of(
            *(
                f"{f}={n}"
                for f, n in sorted(
                    counts.items(), key=lambda kv: kv[0].encode("utf-8", errors="surrogatepass")
                )
            )
        ),
        reference_refs,
        basis,
    )


def refuse_reference_images(settings: ConceptsSettings, source_id: str, counts: Mapping[str, int]) -> None:
    """S3 reads `input.folder_mode.reference_folder` and `keyword_compare` itself, S0's stage hash does not hold them: a
    decode pass made with other values lists a reference folder as an image folder, and it would become a concept here.
    Such a folder (any segment of its path names the reference folder) is a refusal, never a silent concept."""
    ref = settings.rules.folder_mode.reference
    clash = [f for f in sorted(counts) if any(ref.is_reference(s) for s in f.split("/"))]
    if clash:
        shown = ", ".join(repr(f) for f in clash[:3])
        raise ConceptsInputError(
            f"source {source_id!r}: {len(clash)} folder(s) listed as image folders by the decode pass are reference "
            f"folders under the current input.folder_mode.reference_folder / keyword_compare settings (e.g. {shown}); "
            "run the decode pass again with these settings"
        )


def reference_files(
    store: Storage, settings: ConceptsSettings, source: SourceInput
) -> tuple[ReferenceFile, ...]:
    """The files of the source's reference shards (`references.reference_rows`): a decode pass made without the info
    tree is refused, never read as "the info tree has no reference"."""
    return reference_rows(store, settings.rules, source)


def reference_basis(
    store: Storage, settings: ConceptsSettings, prep_source: SourceInput, disc: Discovery
) -> str:
    """What the `concept_references` shard is computed from besides the S2 attempts and the concepts attempt (F3 of
    the B2 fix round): the plan (per concept its origin, `used` and every decodable reference by path, content and
    natural rank), both reference index digests and the info tree in use."""
    parts = ["references.basis.v1", prep_source.info_root or "<no info tree>"]
    places = [REFERENCE_ENTRY] + ([INFO_REFERENCE_ENTRY] if prep_source.info_root is not None else [])
    for place in places:
        try:
            parts += [place, index_digest(read_index(store, prep_source.id, place))]
        except LookupError as exc:
            raise ConceptsInputError(f"source {prep_source.id!r}: {exc}; run the decode pass first") from exc
    for c in disc.references:
        parts += [c.folder, c.origin, str(c.used), str(len(c.images))]
        for f in c.images:
            parts += [f.relative_path, str(f.content_id)]
    return digest_of(*parts)


def plan_reference_s2(
    store: Storage, settings: ConceptsSettings, source: SourceInput, disc: Discovery
) -> tuple[ShardRef, ...]:
    """The S2 shards of the source's reference jobs (`gpu_pass.plan.plan_reference_jobs` over the winning origin of
    each concept), each committed under the current S2 stage hash; anything else is a refusal before any work."""
    expected = stage_hash_of(settings.gpu)
    adopt = gpu_adoption_of(settings.gpu)
    try:
        jobs = plan_reference_jobs(store, source.id, embedding_wanted(settings.rules, disc.references))
    except (GpuPassInputError, LookupError) as exc:
        raise ConceptsInputError(f"source {source.id!r}: {exc}") from exc
    refs: list[ShardRef] = []
    for job in jobs:
        try:
            state = committed(store, GPU_STAGE, job.shard_id, expected, job.input_digest, adopt)
        except ConceptsStale as exc:
            raise ConceptsInputError(
                f"S2 is not current for the reference images of source {source.id!r} ({exc}); run the GPU pass first"
            ) from exc
        refs.append(ShardRef(job, state.attempt_id, job.decode_input_digest))
    return tuple(refs)


def n_keywords_of(queries: tuple[QueryRow, ...]) -> int:
    return sum(1 for q in queries if q.kind == KIND_KEYWORD)


def block_width(settings: ConceptsSettings, n_images: int) -> int:
    """Columns per statistics block: as many as `host_memory_gb` holds (`auto`), or `concepts.stats.concept_block`, which
    must fit the same budget (set it lower to spread the blocks over more devices). One column of float32 scores over
    all images is `4 x n_images` bytes; a column that does not fit is refused, never approximated (R-037). The width
    depends only on the profile and the image count, so a reader finds the same blocks as the run."""
    budget = settings.host_memory_gb * 1024**3
    # a source without a concept (decision 307: all its images in the root) has no column; one image keeps the width
    # defined, and no statistics block is planned for zero concepts
    per_column = 4 * max(n_images, 1)
    fit = int(budget // per_column)
    if fit < 1:
        raise ConceptsMemoryError(
            f"the exact median of one concept needs {per_column} bytes ({n_images} images x 4); "
            f"concepts.stats.host_memory_gb allows {budget:.0f}: raise it"
        )
    if settings.concept_block is not None:
        if settings.concept_block > fit:
            raise ConceptsMemoryError(
                f"concepts.stats.concept_block ({settings.concept_block}) needs {settings.concept_block * per_column} bytes, "
                f"more than concepts.stats.host_memory_gb allows ({budget:.0f}); at most {fit} columns fit"
            )
        return settings.concept_block
    return fit


# ---- the chain of committed shards -----------------------------------------------------------------------------
def attempt(store: Storage, stage: str, shard: str, stage_hash_: str, digest: str) -> str:
    return committed(store, stage, shard, stage_hash_, digest).attempt_id


def text_plan(prep: Prepared) -> tuple[str, str]:
    return text_shard_id(prep.source.id), digest_of("text", queries_digest(prep.queries))


def concepts_plan(prep: Prepared, text_attempt: str) -> tuple[str, str]:
    return concepts_shard_id(prep.source.id), digest_of(
        "concepts", prep.s2, prep.discovery.files_digest, prep.counts_digest, text_attempt
    )


def references_plan(prep: Prepared, concepts_attempt: str) -> tuple[str, str]:
    """(shard id, input digest) of `concept_references`: the concepts attempt (ordinals), the reference basis and the
    reference S2 attempts; never the image S2 shards, so an image change alone redoes it only through `concepts`."""
    refs = prep.reference_refs or ()
    return references_shard_id(prep.source.id), digest_of(
        "references",
        concepts_attempt,
        prep.reference_basis,
        *(p for r in refs for p in (r.job.shard_id, r.job.input_digest, r.gpu_attempt_id)),
    )


def make_context(
    settings: ConceptsSettings, prep: Prepared, text_attempt: str, concepts_attempt: str
) -> SourceContext:
    n_concepts = len(prep.discovery.concepts)
    n_keywords = n_keywords_of(prep.queries)
    blocks = stats_blocks(
        prep.source.id,
        n_concepts,
        n_keywords,
        block_width(settings, prep.n_images),
        concepts_attempt,
        prep.n_images,
    )
    return SourceContext(
        prep.source.id,
        prep.refs,
        prep.n_images,
        n_concepts,
        n_keywords,
        text_plan(prep),
        concepts_plan(prep, text_attempt),
        blocks,
        prep.hashes,
    )


@dataclass(frozen=True)
class Chain:
    """The committed shards of one source, found again from storage (the reader's view of a finished run)."""

    ctx: SourceContext
    text: ShardState
    concepts: ShardState
    stats: tuple[ShardState, ...]
    scores: tuple[ShardState, ...]  # in S2 shard order
    health: ShardState
    # T-REFINFO B4: None when the CURRENT plan has no reference (disabled, or no concept with a reference folder), even
    # if shards of an earlier plan are still committed: they are never read
    references: ReferenceChain | None = None


@dataclass(frozen=True)
class ReferenceChain:
    references: ShardState  # `concept_references`
    stats: tuple[ShardState, ...]  # `reference_stats`, in block order
    scores: tuple[ShardState, ...]  # `reference_scores`, in S2 shard order
    context: ReferenceContext


def reference_counts(store: Storage, r_state: ShardState) -> tuple[int, int]:
    """(selected reference vectors, concepts with at least one) of a committed `concept_references` shard."""
    table = read_listed_table(store, r_state, FILE_REFERENCE_VECTORS, ["concept_ordinal"])
    return table.num_rows, len(set(table["concept_ordinal"].to_pylist()))


def ref_stats_plan(
    settings: ConceptsSettings, prep: Prepared, r_state: ShardState, n_ref_concepts: int
) -> tuple[RefStatsBlock, ...]:
    """The `reference_stats` blocks: the `concept_stats` column budget (`block_width`) over the reference concepts."""
    width = block_width(settings, prep.n_images)
    return ref_stats_blocks(prep.source.id, n_ref_concepts, width, r_state.attempt_id, prep.s2, prep.n_images)


def reference_context(
    store: Storage, settings: ConceptsSettings, prep: Prepared, concepts_attempt: str
) -> tuple[ReferenceContext, ShardState, tuple[ShardState, ...], int] | None:
    """(context, `concept_references` state, `reference_stats` block states, selected reference count) of the current
    plan; None when the plan has no reference. Raises `ConceptsStale` when a named shard is missing or of other inputs."""
    if prep.reference_refs is None:
        return None
    h = prep.hashes
    r_shard, r_digest = references_plan(prep, concepts_attempt)
    r_state = committed(store, STAGE_REFERENCES, r_shard, h.references, r_digest)
    n_refs, n_ref_concepts = reference_counts(store, r_state)
    blocks = ref_stats_plan(settings, prep, r_state, n_ref_concepts)
    s_states = tuple(
        committed(store, STAGE_REF_STATS, b.shard_id, h.ref_stats, b.input_digest) for b in blocks
    )
    engine = settings.references.ann.engine_name(n_refs)
    stats = tuple((b.shard_id, b.input_digest) for b in blocks)
    return ReferenceContext((r_shard, r_digest), stats, engine), r_state, s_states, n_refs


def ref_scores_digests(
    prep: Prepared,
    concepts_attempt: str,
    stats_attempts: list[str],
    score_states: list[ShardState],
    r_state: ShardState,
    s_states: Sequence[ShardState],
    engine: str,
) -> list[str]:
    ref_stats = [s.attempt_id for s in s_states]
    return [
        ref_scores_digest(
            r, concepts_attempt, stats_attempts, s.attempt_id, r_state.attempt_id, ref_stats, engine
        )
        for r, s in zip(prep.refs, score_states, strict=True)
    ]


def current_chain(store: Storage, settings: ConceptsSettings, prep: Prepared) -> Chain:
    """Every shard of the source, each checked for this stage hash and the digest of the inputs it names. Raises
    `ConceptsStale` at the first one that is missing or was written for other inputs."""
    h = prep.hashes
    t_shard, t_digest = text_plan(prep)
    text = committed(store, STAGE_TEXT, t_shard, h.text, t_digest)
    c_shard, c_digest = concepts_plan(prep, text.attempt_id)
    concepts = committed(store, STAGE_CONCEPTS, c_shard, h.concepts, c_digest)
    ctx = make_context(settings, prep, text.attempt_id, concepts.attempt_id)
    stats = tuple(committed(store, STAGE_STATS, b.shard_id, h.stats, b.input_digest) for b in ctx.stats)
    attempts = [s.attempt_id for s in stats]
    adopt = adoption_of(settings)  # `concept_scores` only: the other S3 stages are global and always rerun
    scores = tuple(
        committed(
            store,
            STAGE_SCORES,
            r.job.shard_id,
            h.scores,
            scores_digest(r, concepts.attempt_id, attempts),
            adopt,
        )
        for r in prep.refs
    )
    health = committed(
        store,
        STAGE_HEALTH,
        health_shard_id(prep.source.id),
        h.health,
        digest_of("health", concepts.attempt_id, *(s.attempt_id for s in scores)),
    )
    found = reference_context(store, settings, prep, concepts.attempt_id)
    if found is None:
        return Chain(ctx, text, concepts, stats, scores, health)
    rctx, r_state, s_states, _ = found
    c_attempt, engine = concepts.attempt_id, rctx.engine
    digests = ref_scores_digests(prep, c_attempt, attempts, list(scores), r_state, s_states, engine)
    ref_scores = tuple(
        committed(store, STAGE_REF_SCORES, r.job.shard_id, h.ref_scores, d)
        for r, d in zip(prep.refs, digests, strict=True)
    )
    found_chain = ReferenceChain(r_state, s_states, ref_scores, rctx)
    return Chain(ctx, text, concepts, stats, scores, health, found_chain)


def _pending(
    store: Storage,
    stage: str,
    items: list[tuple[str, str]],
    stage_hash_: str,
    adopt: StageAdoption | None = None,
) -> list[int]:
    """Indexes of the (shard, digest) items that are not committed for this stage hash and digest (or, for a listed
    stage, committed under another config hash)."""
    return [
        i
        for i, (shard, digest) in enumerate(items)
        if not store.resume_check(stage, shard, stage_hash_, digest, adopt).done
    ]


# ---- the stage -------------------------------------------------------------------------------------------------------
def run_concepts(
    store: Storage,
    settings: ConceptsSettings,
    *,
    run_id: str,
    adapter_factory: AdapterFactory = default_adapter_factory,
    backend_name: str | None = None,
    launcher: WorkerLauncher | None = None,
    probe: devices.VramProbe | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    observe: Callable[[Snapshot], None] | None = None,
) -> ConceptsReport:
    """Run S3 over every folder-mode source. `backend_name` defaults to `torch` on a GPU and `numpy` on the CPU;
    `launcher`, `probe`, `sleep`, `clock`, `adapter_factory` and `observe` are for tests (labelled doubles)."""
    try:
        return _run_sources(
            Execution(
                store,
                settings,
                run_id,
                adapter_factory,
                backend_name or ("torch" if settings.run.compute == "gpu" else "numpy"),
                launcher,
                probe,
                sleep,
                clock,
                ConceptsReport(),
                observe,
            )
        )
    except BaseException as exc:
        failure = exc.with_traceback(None)
    finally:
        del store, settings, adapter_factory, launcher, probe, sleep, clock, observe
    try:
        raise failure
    finally:
        del failure


def _run_sources(ex: Execution) -> ConceptsReport:
    store, settings = ex.store, ex.settings
    prepared = [
        prepare_source(store, settings, s) for s in settings.sources
    ]  # refusals come before any GPU work
    nodes: list[Node] = []
    for index, prep in enumerate(prepared):
        nodes += _source_nodes(ex, index, prep)
    # decision 122: the text tower is checked once, before the first worker, when any source still has text to encode
    needs_models = any(prep.queries and not _text_done(store, prep) for prep in prepared)
    run_nodes(ex, nodes, needs_models=needs_models)
    report: ConceptsReport = ex.report
    return report


def keyword_source_warning(fm: FolderModeSettings, keyword_sources: dict[str, int]) -> str | None:
    """Never silent (R-011, R-013): a profile that reads concept text files, and no text file was read while some
    concepts fell back to the folder name. Legitimate for a source without text files (so a warning, with the counts);
    a wrong input root never gets here, `Storage.input_view` refuses it. None when any text file was read."""
    if (
        fm.text_enabled
        and "text_file" in fm.precedence
        and keyword_sources.get("text_file", 0) == 0
        and keyword_sources.get("folder_name", 0) > 0
    ):
        return (
            f"warning: no concept text file was read ({', '.join(fm.text_names)}); "
            f"{keyword_sources['folder_name']} concept(s) use the folder name"
        )
    return None


_CANONICAL = (
    STAGE_TEXT,
    STAGE_CONCEPTS,
    STAGE_REF_NEAREST,
    STAGE_REFERENCES,
    STAGE_STATS,
    STAGE_REF_STATS,
    STAGE_SCORES,
    STAGE_REF_SCORES,
    STAGE_HEALTH,
)  # the report order of a source's stages, whatever finished first
# the node order inside a source: canonical and topological (every dependency has a lower phase)
P_TEXT, P_CONCEPTS, P_REFS, P_PARTS, P_STATS, P_REF_PARTS, P_REF_STATS, P_SCORES, P_REF_SCORES, P_HEALTH = (
    range(10)
)


@dataclass
class _RefWork:
    """The reference selection the parent holds between the `reference_nearest` tasks and `concept_references`."""

    vectors: dict[str, np.ndarray]
    plan: list[tuple[int, Any]]
    sel: Selection
    rows: list[tuple[int, str]]
    items: list[tuple[str, str]]  # (shard, digest) of every `reference_nearest` shard
    ran: bool  # the inputs shard or a nearest shard was written in this run


@dataclass
class _Flow:
    """What the nodes of one source hand each other; a node sets its fields before its dependents start."""

    prep: Prepared
    rep: SourceReport
    marks: dict[str, bool] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)  # report bookkeeping only, never storage
    text_attempt: str = ""
    concepts_attempt: str = ""
    ctx: SourceContext | None = None
    stats_attempts: list[str] = field(default_factory=list)
    score_digests: list[str] = field(default_factory=list)
    score_states: list[ShardState] = field(default_factory=list)
    refs: _RefWork | None = None

    def mark(self, stage: str, ran: bool) -> None:
        """`stage` ran in this run (True) or was found committed (False); the lists keep the canonical order."""
        with self.lock:
            self.marks[stage] = ran
            self.rep.ran = [s for s in _CANONICAL if self.marks.get(s) is True]
            self.rep.done_before = [s for s in _CANONICAL if self.marks.get(s) is False]

    @property
    def context(self) -> SourceContext:
        assert self.ctx is not None  # set by the concepts node, which every other node depends on
        return self.ctx


def _text_done(store: Storage, prep: Prepared) -> bool:
    t_shard, t_digest = text_plan(prep)
    return store.resume_check(STAGE_TEXT, t_shard, prep.hashes.text, t_digest).done


def _init_report(ex: Execution, prep: Prepared) -> SourceReport:
    sid = prep.source.id
    rep = ex.report.sources[sid] = SourceReport(sid)
    rep.n_concepts = len(prep.discovery.concepts)
    rep.n_keywords = n_keywords_of(prep.queries)
    rep.n_images = prep.n_images
    rep.keyword_sources = dict(sorted(Counter(c.keywords_source for c in prep.discovery.concepts).items()))
    note = keyword_source_warning(ex.settings.rules.folder_mode, rep.keyword_sources)
    if note is not None:
        rep.notes.append(note)
    if ex.settings.rules.folder_mode.reference.enabled:
        rep.references = prep.discovery.reference_report()
        rep.notes.extend(prep.discovery.reference_notes)
    rep.notes.extend(prep.discovery.info_notes)  # info tree collisions and info-only folders (T-REFINFO B2)
    return rep


def _source_nodes(ex: Execution, index: int, prep: Prepared) -> list[Node]:
    """The nodes of one source (phases `P_*`). A `make` returns its pending worker tasks, `[]` when all are committed
    (the stage is then reported as done before), or None when it wrote the stage itself and reported it."""
    store, settings = ex.store, ex.settings
    sid = prep.source.id
    rep = _init_report(ex, prep)
    flow = _Flow(prep, rep)
    h = prep.hashes

    def node(
        phase: int,
        stage: str,
        make: Callable[[], list[Task] | None],
        deps: tuple[int, ...] = (),
        after: Callable[[], None] | None = None,
    ) -> Node:
        count = [0]

        def start() -> list[Task]:
            tasks = make()
            count[0] = -1 if tasks is None else len(tasks)
            if count[0] == 0:
                flow.mark(stage, False)
            return list(tasks or [])

        def finish() -> None:
            if count[0] > 0:
                flow.mark(stage, True)
            if after is not None:
                after()

        return Node((index, phase), f"{sid}/{stage}", start, finish, tuple((index, d) for d in deps))

    # 2. text (workers; decision 307: no concept, so no text to encode and no model to load: an empty shard, parent)
    def text_make() -> list[Task] | None:
        t_shard, t_digest = text_plan(prep)
        if _text_done(store, prep):
            return []
        if prep.queries:
            return [TextTask(t_shard, t_digest, h.text, prep.queries)]
        run_text_task(store, settings, t_shard, t_digest, h.text, (), NO_TEXT_ENCODER, settings.run.compute)
        flow.mark(STAGE_TEXT, True)
        return None

    def text_after() -> None:
        t_shard, t_digest = text_plan(prep)
        flow.text_attempt = attempt(store, STAGE_TEXT, t_shard, h.text, t_digest)

    # 3. concepts (parent)
    def concepts_make() -> list[Task] | None:
        c_shard, c_digest = concepts_plan(prep, flow.text_attempt)
        done = store.resume_check(STAGE_CONCEPTS, c_shard, h.concepts, c_digest).done
        if not done:
            _write_concepts(store, settings, prep, flow.text_attempt, c_shard, c_digest)
        flow.mark(STAGE_CONCEPTS, not done)
        flow.concepts_attempt = attempt(store, STAGE_CONCEPTS, c_shard, h.concepts, c_digest)
        flow.ctx = make_context(settings, prep, flow.text_attempt, flow.concepts_attempt)
        return None

    # 3b. reference selection (parent, sequential per concept; T-REFINFO B3), the nearest other centroid of every
    # reference row (workers, `reference_nearest`), then the `concept_references` shard (parent)
    def refs_start() -> list[Task]:
        r_shard, r_digest = references_plan(prep, flow.concepts_attempt)
        if store.resume_check(STAGE_REFERENCES, r_shard, h.references, r_digest).done:
            flow.mark(STAGE_REFERENCES, False)
            return []
        flow.refs, tasks = _select_references(ex, flow.context, prep, r_digest)
        return tasks

    def refs_finish() -> None:
        work = flow.refs
        if work is None:  # found committed
            return
        flow.mark(STAGE_REF_NEAREST, work.ran)
        states = [committed(store, STAGE_REF_NEAREST, s, h.ref_nearest, d) for s, d in work.items]
        nearest = read_nearest(store, states, work.rows)
        r_shard, r_digest = references_plan(prep, flow.concepts_attempt)
        missing = _write_references(ex, prep, work, nearest, r_shard, r_digest)
        flow.refs = None  # the vectors are not needed again
        flow.mark(STAGE_REFERENCES, True)
        if missing:
            rep.notes.append(
                f"warning: {missing} reference image(s) have no S2 embedding (unreadable thumbnail) and are "
                "not selected"
            )

    # 4. statistics blocks of the concepts (workers)
    def parts_make() -> list[Task]:
        blocks = flow.context.stats
        if not _pending(store, STAGE_STATS, [(b.shard_id, b.input_digest) for b in blocks], h.stats):
            return []
        return [StatPartTask(flow.context, ref, blocks) for ref in prep.refs]

    def stats_make() -> list[Task]:
        blocks = flow.context.stats
        rep.stats_block_width = block_width(settings, prep.n_images)
        todo = _pending(store, STAGE_STATS, [(b.shard_id, b.input_digest) for b in blocks], h.stats)
        return [StatsTask(flow.context, blocks[i]) for i in todo]

    def stats_after() -> None:
        flow.stats_attempts = [
            attempt(store, STAGE_STATS, b.shard_id, h.stats, b.input_digest) for b in flow.context.stats
        ]

    # 4b. statistics blocks of the reference centroids (workers, T-REFINFO B4): they read `concept_references` only
    def ref_parts_make() -> list[Task]:
        r_plan = references_plan(prep, flow.concepts_attempt)
        r_state = committed(store, STAGE_REFERENCES, r_plan[0], h.references, r_plan[1])
        blocks = ref_stats_plan(settings, prep, r_state, reference_counts(store, r_state)[1])
        if not _pending(store, STAGE_REF_STATS, [(b.shard_id, b.input_digest) for b in blocks], h.ref_stats):
            return []
        return [StatPartTask(flow.context, ref, blocks, r_plan, r_state.attempt_id) for ref in prep.refs]

    def ref_stats_make() -> list[Task]:
        r_plan = references_plan(prep, flow.concepts_attempt)
        r_state = committed(store, STAGE_REFERENCES, r_plan[0], h.references, r_plan[1])
        r_blocks = ref_stats_plan(settings, prep, r_state, reference_counts(store, r_state)[1])
        todo = _pending(store, STAGE_REF_STATS, [(b.shard_id, b.input_digest) for b in r_blocks], h.ref_stats)
        return [RefStatsTask(flow.context, r_plan, r_blocks[i], r_blocks, r_state.attempt_id) for i in todo]

    # 5. scores (workers)
    def scores_make() -> list[Task] | None:
        digests = flow.score_digests = [
            scores_digest(r, flow.concepts_attempt, flow.stats_attempts) for r in prep.refs
        ]
        adopt = adoption_of(settings)
        items = [(r.job.shard_id, d) for r, d in zip(prep.refs, digests, strict=True)]
        summary = adopt_preflight(
            store, STAGE_SCORES, items, h.scores, adopt
        )  # refuses before any scoring write
        todo = _pending(store, STAGE_SCORES, items, h.scores, adopt)
        if adopt is not None:
            rep.adopted[STAGE_SCORES] = {**summary.as_dict(), "ran_new": len(todo)}
        if todo and not prep.discovery.concepts:
            # decision 307: a source whose images all sit in its root has no concept and no S3 image, so every shard
            # is committed empty here (no worker, no model): its files are free-style, as a free-style source's
            for i in todo:
                commit_empty_scores(store, settings, h.scores, prep.refs[i].job.shard_id, digests[i])
            flow.mark(STAGE_SCORES, True)
            return None
        return [ScoreTask(flow.context, prep.refs[i], digests[i]) for i in todo]

    def scores_after() -> None:
        adopt = adoption_of(settings)
        flow.score_states = [
            committed(store, STAGE_SCORES, r.job.shard_id, h.scores, d, adopt)
            for r, d in zip(prep.refs, flow.score_digests, strict=True)
        ]

    # 5b. reference evidence (workers, T-REFINFO B4): only when the CURRENT plan has references
    def ref_scores_make() -> list[Task] | None:
        return _run_reference_evidence(
            ex, prep, flow.context, flow.concepts_attempt, flow.stats_attempts, flow.score_states, rep
        )

    # 6. folder health (parent)
    def health_make() -> list[Task] | None:
        hl_shard = health_shard_id(sid)
        hl_digest = digest_of("health", flow.concepts_attempt, *(s.attempt_id for s in flow.score_states))
        if store.resume_check(STAGE_HEALTH, hl_shard, h.health, hl_digest).done:
            flow.mark(STAGE_HEALTH, False)
            return None
        scored, coherent = folder_counts_of(
            store, flow.score_states, rep.n_concepts, settings.health.coherence_rank_fraction
        )
        table = health_table(scored, coherent, settings.health, settings.main.model_ref, h.health)
        commit_shard(store, STAGE_HEALTH, hl_shard, h.health, hl_digest, {FILE_HEALTH: table})
        flow.mark(STAGE_HEALTH, True)
        return None

    nodes = [
        node(P_TEXT, STAGE_TEXT, text_make, after=text_after),
        node(P_CONCEPTS, STAGE_CONCEPTS, concepts_make, (P_TEXT,)),
        Node((index, P_PARTS), f"{sid}/stats-parts", parts_make, None, ((index, P_CONCEPTS),)),
        node(P_STATS, STAGE_STATS, stats_make, (P_PARTS,), stats_after),
        node(P_SCORES, STAGE_SCORES, scores_make, (P_STATS,), scores_after),
        node(P_HEALTH, STAGE_HEALTH, health_make, (P_SCORES,)),
    ]
    if prep.reference_refs is not None:
        nodes += [
            Node(
                (index, P_REFS), f"{sid}/{STAGE_REFERENCES}", refs_start, refs_finish, ((index, P_CONCEPTS),)
            ),
            Node((index, P_REF_PARTS), f"{sid}/ref-parts", ref_parts_make, None, ((index, P_REFS),)),
            node(P_REF_STATS, STAGE_REF_STATS, ref_stats_make, (P_REF_PARTS,)),
            node(P_REF_SCORES, STAGE_REF_SCORES, ref_scores_make, (P_SCORES, P_REF_STATS)),
        ]
    return nodes


def _run_reference_evidence(
    ex: Execution,
    prep: Prepared,
    ctx: SourceContext,
    concepts_attempt: str,
    stats_attempts: list[str],
    score_states: list[ShardState],
    rep: SourceReport,
) -> list[Task]:
    """The `reference_scores` tasks (one per pending S2 image shard); `reference_stats` is its own node."""
    store, settings = ex.store, ex.settings
    h = prep.hashes
    found = reference_context(store, settings, prep, concepts_attempt)
    assert found is not None  # prep.reference_refs is set
    rctx, r_state, s_states, n_refs = found
    attempts = (concepts_attempt, stats_attempts, score_states)
    digests = ref_scores_digests(prep, *attempts, r_state, s_states, rctx.engine)
    items = [(r.job.shard_id, d) for r, d in zip(prep.refs, digests, strict=True)]
    todo = _pending(store, STAGE_REF_SCORES, items, h.ref_scores)
    if not todo:
        return []
    if n_refs > 1 and importlib.util.find_spec("faiss") is None:
        raise ConceptsConfigError(
            f"source {prep.source.id!r} has {n_refs} selected reference vectors, but the "
            "package `faiss` is not installed; the stage refuses instead of comparing all pairs (R-032)"
        )
    text_digests = [scores_digest(r, concepts_attempt, stats_attempts) for r in prep.refs]
    return [RefScoreTask(ctx, rctx, prep.refs[i], text_digests[i], digests[i]) for i in todo]


def _select_references(
    ex: Execution, ctx: SourceContext, prep: Prepared, digest: str
) -> tuple[_RefWork, list[Task]]:
    """The reference selection (parent) and the `reference_nearest` inputs shard; returns the selection and the pending
    nearest tasks (the workers write one shard per S2 reference shard)."""
    store, settings, h = ex.store, ex.settings, prep.hashes
    dim = int(settings.main.output_dim or 0)
    vectors: dict[str, np.ndarray] = {}
    for cids, mat in store.map_reads(
        lambda r: read_embeddings(store, r, dim), list(prep.reference_refs or ())
    ):
        for cid, v in zip(cids, mat, strict=True):
            vectors.setdefault(cid, v)  # one content has one vector; the first shard in plan order is kept
    ordinal_of = {c.folder: i for i, c in enumerate(prep.discovery.concepts)}
    plan = [(ordinal_of[c.folder], c) for c in prep.discovery.references]
    sel = select_references(plan, vectors, order=settings.rules.folder_mode.reference.order, dim=dim)
    rows = sel.rows(plan)
    i_shard, i_digest = ref_nearest_shard_id(prep.source.id, "inputs"), near_inputs_digest(digest)
    ran = False
    if not store.resume_check(STAGE_REF_NEAREST, i_shard, h.ref_nearest, i_digest).done:
        write_near_inputs(store, sel, rows, dim, h.ref_nearest, i_shard, i_digest)
        ran = True
    i_attempt = attempt(store, STAGE_REF_NEAREST, i_shard, h.ref_nearest, i_digest)
    refs = prep.reference_refs or ()
    items = [
        (ref_nearest_shard_id(prep.source.id, r.job.shard_id), near_task_digest(i_attempt, r)) for r in refs
    ]
    todo = _pending(store, STAGE_REF_NEAREST, items, h.ref_nearest)
    tasks: list[Task] = [RefNearTask(ctx, (i_shard, i_digest), refs[i], *items[i]) for i in todo]
    work = _RefWork(vectors, list(plan), sel, rows, items, ran or bool(todo))
    return work, tasks


def _write_references(
    ex: Execution,
    prep: Prepared,
    work: _RefWork,
    nearest: Mapping[tuple[int, str], tuple[int, float] | None],
    shard: str,
    digest: str,
) -> int:
    """The `concept_references` shard: one row per decodable reference of the winning origin, the selected unit vectors
    and the centroids. Returns how many asked-for references had no S2 embedding."""
    store, settings = ex.store, ex.settings
    dim = int(settings.main.output_dim or 0)
    plan, sel, vectors = work.plan, work.sel, work.vectors
    result = assemble_references(
        plan, sel, nearest, mad_scale=settings.mad_scale, outlier_z=settings.references.outlier_z
    )
    model_id, hash_ = settings.main.model_ref, prep.hashes.references
    rows = result.rows
    n = len(rows)
    refs_table = pa.table(
        {
            "concept_ordinal": pa.array([r.concept_ordinal for r in rows], pa.int32()),
            "content_id": [r.content_id for r in rows],
            "relative_path": [r.relative_path for r in rows],
            "origin": [r.origin for r in rows],
            "natural_rank": pa.array([r.natural_rank for r in rows], pa.int32()),
            "selected": [r.selected for r in rows],
            "loo_cos": pa.array([r.loo_cos for r in rows], pa.float64()),
            "loo_z": pa.array([r.loo_z for r in rows], pa.float64()),
            "nearest_other_ordinal": pa.array([r.nearest_other_ordinal for r in rows], pa.int32()),
            "misplaced": pa.array([r.misplaced for r in rows], pa.bool_()),
            "far": pa.array([r.far for r in rows], pa.bool_()),
            "model_id": [model_id] * n,
            "stage_hash": [hash_] * n,
        },
        schema=REFERENCES_SCHEMA,
    )
    chosen = sorted((r for r in rows if r.selected), key=lambda r: (r.concept_ordinal, r.selection_rank or 0))
    units = unit_rows(np.stack([vectors[r.content_id] for r in chosen])) if chosen else np.zeros((0, dim))
    m = len(chosen)
    vec_schema = reference_vectors_schema(dim)
    vec_table = pa.table(
        {
            "concept_ordinal": pa.array([r.concept_ordinal for r in chosen], pa.int32()),
            "content_id": [r.content_id for r in chosen],
            "natural_rank": pa.array([r.natural_rank for r in chosen], pa.int32()),
            "selection_rank": pa.array([r.selection_rank for r in chosen], pa.int32()),
            "vector": fixed_list(units, np.float32, dim, m),
            "model_id": [model_id] * m,
            "stage_hash": [hash_] * m,
        },
        schema=vec_schema,
    )
    k = len(result.centroid_ordinals)
    cent_table = pa.table(
        {
            "concept_ordinal": pa.array(list(result.centroid_ordinals), pa.int32()),
            "n_references": pa.array(list(result.centroid_counts), pa.int64()),
            "vector_sum": fixed_list(result.centroid_sums, np.float64, dim, k),
            "model_id": [model_id] * k,
            "stage_hash": [hash_] * k,
        },
        schema=reference_centroids_schema(dim),
    )
    commit_shard(
        store,
        STAGE_REFERENCES,
        shard,
        hash_,
        digest,
        {
            FILE_REFERENCES: refs_table,
            FILE_REFERENCE_VECTORS: vec_table,
            FILE_REFERENCE_CENTROIDS: cent_table,
        },
    )
    return result.missing_embeddings


def _write_concepts(
    store: Storage, settings: ConceptsSettings, prep: Prepared, text_attempt: str, shard: str, digest: str
) -> None:
    """The concepts table, the prototypes and the concept report, committed as one shard by the parent."""
    disc = prep.discovery
    n = len(disc.concepts)
    dim = int(settings.main.output_dim or 0)
    t_shard, t_digest = text_plan(prep)
    text_state = committed(store, STAGE_TEXT, t_shard, prep.hashes.text, t_digest)
    flags = read_listed_table(store, text_state, FILE_TEXT, ["concept_ordinal", "truncated"])
    truncated = np.zeros(n, bool)
    for ordinal, flag in zip(
        flags["concept_ordinal"].to_pylist(), flags["truncated"].to_pylist(), strict=True
    ):
        if ordinal is not None and flag:
            truncated[ordinal] = True
    folder_to_ordinal = {c.folder: i for i, c in enumerate(disc.concepts)}
    sums, counts = build_prototypes(store, prep.refs, folder_to_ordinal, n, dim)
    hashes = concept_text_hashes(prep.queries, n)
    model_id, text_id, hash_ = settings.main.model_ref, settings.text.model_ref, prep.hashes.concepts
    concepts = pa.table(
        {
            "concept_ordinal": pa.array(range(n), pa.int32()),
            "source_id": [c.source_id for c in disc.concepts],
            "folder": [c.folder for c in disc.concepts],
            "folder_name": [c.folder_name for c in disc.concepts],
            "keywords": [list(c.keywords) for c in disc.concepts],
            "keywords_source": [c.keywords_source for c in disc.concepts],
            "keyword_problems": [list(c.keyword_problems) for c in disc.concepts],
            "description": [c.description or None for c in disc.concepts],
            "n_files": pa.array([c.n_files for c in disc.concepts], pa.int64()),
            "text_hash": hashes,
            "query_truncated": truncated.tolist(),
            "model_id": [model_id] * n,
            "text_model_id": [text_id] * n,
            "stage_hash": [hash_] * n,
        },
        schema=CONCEPTS_SCHEMA,
    )
    protos = prototype_table(range(n), counts.tolist(), sums, model_id, hash_)
    report = disc.report(settings.rules.folder_mode.compare)
    report["truncated_queries"] = [disc.concepts[i].folder for i in np.nonzero(truncated)[0].tolist()]
    report["n_images"] = prep.n_images
    blob = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8")
    commit_shard(
        store,
        STAGE_CONCEPTS,
        shard,
        hash_,
        digest,
        {FILE_CONCEPTS: concepts, FILE_PROTOTYPES: protos},
        {FILE_REPORT: blob},
    )
