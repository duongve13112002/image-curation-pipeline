"""The worker of S3: one process per configured GPU (or per `concepts.run.cpu_processes` on the CPU). Same shape as the
S2 worker (`curation.gpu_pass.worker`): it opens its own `Storage`, takes tasks from its queue one at a time, and on
`stop` (or any failure) unloads and exits. A task is a text encoding, one statistics block (of concepts or of reference
centroids) or one scoring shard; the
loaded source data is only a cache keyed by the attempt ids of the shards it came from.

Messages to the parent (tuples), as in S2: ("ready", worker), ("done", worker, TaskResult),
("error", worker, shard or None, text, fatal), ("exit", worker, close error or None)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from curation.gpu_pass.adapters import AdapterFactory
from curation.gpu_pass.errors import ArtifactError, ModelContractError, ModelLoadError, VramBudgetExceeded
from curation.gpu_pass.host import ModelHost
from curation.gpu_pass.worker import CUDA_ORDER, _text, pin_worker_caches
from curation.storage import Storage, StorageSettings
from curation.teardown import first_terminal

from .adopt import adoption_of
from .compute import (
    ScoringInputs,
    TaskResult,
    TextEncoder,
    build_inputs,
    run_stats_task,
    run_text_task,
    score_shard,
)
from .inputs import ShardRef, committed
from .kernels import Backend, make_backend
from .loader import TextData, load_text
from .plan import RefStatsBlock, SourceContext, StatsBlock
from .queries import QueryRow
from .refnear import NearInputs, load_inputs, run_near_task
from .refscores import ReferenceSet
from .refstage import (
    ReferenceContext,
    ReferenceInputs,
    load_reference_inputs,
    load_references_of,
    run_ref_stats_task,
    score_reference_shard,
)
from .settings import ConceptsSettings
from .tables import STAGE_REF_NEAREST

# errors that every later task would hit again: the worker reports them as fatal and exits
FATAL_ERRORS = (ModelLoadError, ArtifactError, VramBudgetExceeded, ModelContractError, MemoryError)


@dataclass(frozen=True)
class TextTask:
    shard_id: str
    digest: str
    stage_hash: str
    rows: tuple[QueryRow, ...]


@dataclass(frozen=True)
class StatsTask:
    ctx: SourceContext
    block: StatsBlock

    @property
    def shard_id(self) -> str:
        return self.block.shard_id


@dataclass(frozen=True)
class ScoreTask:
    ctx: SourceContext
    ref: ShardRef
    digest: str

    @property
    def shard_id(self) -> str:
        return self.ref.job.shard_id


@dataclass(frozen=True)
class RefScoreTask:
    """One `reference_scores` shard (T-REFINFO B4): the S2 image shard, its `concept_scores` digest (the text top-K)
    and the source's reference context."""

    ctx: SourceContext
    rctx: ReferenceContext
    ref: ShardRef
    score_digest: str
    digest: str

    @property
    def shard_id(self) -> str:
        return self.ref.job.shard_id


@dataclass(frozen=True)
class RefStatsTask:
    """One `reference_stats` block (T-REFINFO B4 fix round 1): the source context, the (shard id, digest) of the
    `concept_references` shard of the current plan, and the block of reference concepts."""

    ctx: SourceContext
    references: tuple[str, str]
    block: RefStatsBlock
    blocks: tuple[RefStatsBlock, ...]
    reference_attempt: str

    @property
    def shard_id(self) -> str:
        return self.block.shard_id


@dataclass(frozen=True)
class RefNearTask:
    """One `reference_nearest` shard (B4 fix round 1b): the (shard id, digest) of the inputs shard and one S2 reference
    shard whose rows it measures against every reference centroid."""

    ctx: SourceContext
    inputs: tuple[str, str]
    ref: ShardRef
    shard: str
    digest: str

    @property
    def shard_id(self) -> str:
        return self.shard


@dataclass(frozen=True)
class StatPartTask:
    ctx: SourceContext
    ref: ShardRef
    blocks: tuple[StatsBlock, ...] | tuple[RefStatsBlock, ...]
    references: tuple[str, str] | None = None
    reference_attempt: str = ""

    @property
    def shard_id(self) -> str:
        return self.ref.job.shard_id


Task = TextTask | StatsTask | ScoreTask | RefScoreTask | RefStatsTask | RefNearTask | StatPartTask


@dataclass(frozen=True)
class ConceptsWorkerArgs:
    worker_id: int
    compute: str  # "gpu" or "cpu"
    device_index: int | None  # the `runtime.gpus` id for a GPU worker
    project_root: str
    run_id: str
    storage_settings: StorageSettings
    settings: ConceptsSettings
    backend_name: str  # "torch" or "numpy" (`kernels.make_backend`)
    adapter_factory: AdapterFactory
    writer_session: str | None = None
    writer_fence: str | None = None
    module_cache: str | None = None


def device_string(args: ConceptsWorkerArgs) -> str:
    """A GPU worker sees exactly one GPU (`CUDA_VISIBLE_DEVICES`), so its device is `cuda:0`."""
    return "cuda:0" if args.compute == "gpu" else "cpu"


def process_entry(args: ConceptsWorkerArgs, jobs: Any, results: Any) -> None:
    """Entry of a spawned process: pin the caches and the visible GPU BEFORE any library import, then work."""
    pin_worker_caches(Path(args.project_root), args.settings.gpu.cache_dir, args.module_cache)
    if args.compute == "gpu" and args.device_index is not None:
        os.environ["CUDA_DEVICE_ORDER"] = CUDA_ORDER
        os.environ["CUDA_VISIBLE_DEVICES"] = str(args.device_index)
    worker_main(args, jobs, results)


class _Cache:
    """Per-process cache of what a source's tasks share, keyed by the shards' state (never by a counter)."""

    def __init__(self) -> None:
        self.text: dict[tuple[str, str], TextData] = {}
        self.inputs: dict[tuple[str, str, str], ScoringInputs] = {}
        self.references: dict[tuple[Any, ...], ReferenceInputs] = {}
        self.ref_sets: dict[tuple[str, str, str], ReferenceSet] = {}
        self.near: dict[tuple[str, str, str], NearInputs] = {}
        self.probe: Any = None  # initialized only for probe tasks; released on worker exit


def _handle(
    task: Task,
    args: ConceptsWorkerArgs,
    store: Storage,
    backend: Backend,
    host: ModelHost,
    cache: _Cache,
) -> TaskResult:
    settings = args.settings
    if not isinstance(
        task, (TextTask, StatsTask, ScoreTask, RefScoreTask, RefStatsTask, RefNearTask, StatPartTask)
    ):
        # T-032: a probe block (`curation.probe.stage.ProbeTask`) on the same pool, device and lifecycle; imported here
        # because the probe package imports this one
        from curation.probe.stage import ProbePopulationCache, ProbeTask, run_block

        if isinstance(task, ProbeTask):
            if cache.probe is None:
                cache.probe = ProbePopulationCache()
            return run_block(store, task, args.backend_name, device_string(args), cache.probe)
        raise TypeError(f"unknown S3 task {type(task).__name__}")
    if isinstance(task, TextTask):
        adapter: TextEncoder = host.use(settings.models())[settings.text.model_id]  # type: ignore[assignment]
        budget_mb = settings.gpu.vram_budget_gb * 1024 if args.compute == "gpu" else None
        try:
            result = run_text_task(
                store,
                settings,
                task.shard_id,
                task.digest,
                task.stage_hash,
                task.rows,
                adapter,
                args.compute,
                peak_mb=host.peak_vram_mb,
                budget_mb=budget_mb,
            )
        except BaseException as primary:
            try:
                host.close()
            except BaseException as cleanup:
                selected = first_terminal(primary, cleanup)
                if selected is not primary:
                    raise selected from primary
                cleanup.__context__ = None
                cleanup.__cause__ = primary.__cause__
                primary.__cause__ = cleanup
            raise
        host.close()
        return result
    ctx = task.ctx
    if isinstance(task, StatPartTask):
        from .stat_intermediate import write_part

        if task.references is None:
            part_text = load_text(store, settings, ctx)
            shard = write_part(store, settings, ctx, task.ref, task.blocks, backend, text=part_text)
        else:
            refset = load_references_of(store, settings, ctx, task.references)
            shard = write_part(
                store,
                settings,
                ctx,
                task.ref,
                task.blocks,
                backend,
                refs=refset,
                reference_attempt=task.reference_attempt,
            )
        return TaskResult(shard, "statistics_intermediate")
    if isinstance(task, StatsTask):
        key = (ctx.source_id, ctx.text[1])
        text = cache.text.get(key)
        if text is None:
            text = cache.text[key] = load_text(store, settings, ctx)
        return run_stats_task(store, settings, ctx, task.block, text, backend)
    if isinstance(task, RefStatsTask):
        skey = (ctx.source_id, task.references[1], ctx.hashes.references)
        refs = cache.ref_sets.get(skey)
        if refs is None:
            cache.ref_sets.clear()  # one source at a time
            refs = cache.ref_sets[skey] = load_references_of(store, settings, ctx, task.references)
        return run_ref_stats_task(
            store, settings, ctx, task.block, refs, backend, task.blocks, task.reference_attempt
        )
    if isinstance(task, RefNearTask):
        nkey = (ctx.source_id, task.inputs[1], ctx.hashes.ref_nearest)
        near = cache.near.get(nkey)
        if near is None:
            cache.near.clear()  # one source at a time
            i_shard, i_digest = task.inputs
            state = committed(store, STAGE_REF_NEAREST, i_shard, ctx.hashes.ref_nearest, i_digest)
            near = cache.near[nkey] = load_inputs(store, state, int(settings.main.output_dim or 0), backend)
        return run_near_task(store, settings, ctx, task.ref, task.shard, task.digest, near, backend)
    ikey = (ctx.source_id, ctx.concepts[1], ctx.hashes.scores)
    inputs = cache.inputs.get(ikey)
    if inputs is None:
        cache.inputs.clear()  # one source at a time: the cache never holds two
        inputs = cache.inputs[ikey] = build_inputs(store, settings, ctx, backend)
    if isinstance(task, RefScoreTask):
        rkey = (ctx.source_id, task.rctx.references[1], task.rctx.stats, ctx.hashes.ref_scores)
        rin = cache.references.get(rkey)
        if rin is None:
            cache.references.clear()  # one source at a time, as the scoring inputs
            rin = cache.references[rkey] = load_reference_inputs(store, settings, ctx, task.rctx)
        adopt = adoption_of(settings)
        args_ = (task.ref, task.digest, task.score_digest, inputs, rin, backend, adopt)
        return score_reference_shard(store, settings, ctx, *args_)
    return score_shard(store, settings, ctx, task.ref, task.digest, inputs, backend)


def worker_main(args: ConceptsWorkerArgs, jobs: Any, results: Any) -> None:
    wid = args.worker_id
    store: Storage | None = None
    host: ModelHost | None = None
    cache: _Cache | None = None
    close_error: str | None = None
    try:
        root = Path(args.project_root)
        store = Storage.open(
            args.storage_settings,
            root,
            args.run_id,
            worker_session=args.writer_session,
            worker_fence=args.writer_fence,
        )
        host = ModelHost(args.adapter_factory, root, args.settings.gpu.models_dir, device_string(args))
        backend = make_backend(args.backend_name, device_string(args))
        cache = _Cache()
        results.put(("ready", wid))
        while True:
            message = jobs.get()
            if message[0] == "stop":
                break
            task: Task = message[1]
            try:
                result = _handle(task, args, store, backend, host, cache)
                result.worker_id = wid
                # T-030: `result.timing` carries the scoring shard's timing numbers; the parent writes the timing file
                results.put(("done", wid, result))
            except FATAL_ERRORS as exc:
                results.put(("error", wid, task.shard_id, _text(exc), True))
                break
            except Exception as exc:  # noqa: BLE001 - reported, the parent decides about a retry
                results.put(("error", wid, task.shard_id, _text(exc), False))
            except BaseException as exc:  # KeyboardInterrupt, SystemExit: report and leave
                results.put(("error", wid, task.shard_id, _text(exc), True))
                break
    except BaseException as exc:  # noqa: BLE001 - a failed start is fatal for this worker
        results.put(("error", wid, None, _text(exc), True))
    finally:
        for closer in (
            cache.probe.close if cache is not None and cache.probe is not None else None,
            host.close if host else None,
            (lambda: store.close(args.run_id)) if store else None,
        ):
            if closer is None:
                continue
            try:
                closer()
            except BaseException as exc:  # noqa: BLE001 - both are tried; the first failure is reported
                close_error = close_error or _text(exc)
        results.put(("exit", wid, close_error))
