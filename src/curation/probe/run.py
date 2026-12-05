"""Entry of the probe stage (T-032, decision 461): `run_probe` runs the plan and block nodes of every folder-mode source on
the S3 scheduler (`concepts.schedule.run_nodes`): one worker pool for the stage, the device discovery and free-VRAM
baseline of `gpu_pass.devices` on `runtime.gpus` (one GPU or several) or `concepts.probe.cpu_processes` CPU workers,
the same timeouts, retries, VRAM return check and teardown as S3 and S2. It runs after S3 (it reads the committed
`concepts` table and the S2 shards that S3 read) and S4 (the near-duplicate clusters the folds follow)."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from curation.concepts.inputs import read_files_rows, read_listed_table, s2_digest
from curation.concepts.reader import open_chain, read_concepts
from curation.concepts.schedule import Execution, Node, Snapshot, run_nodes
from curation.concepts.settings import ConceptsSettings
from curation.dedup import current_clusters
from curation.dedup.settings import DedupSettings
from curation.dedup.tables import CLUSTERS_FILE
from curation.gpu_pass import devices
from curation.gpu_pass.adapters import AdapterFactory, default_adapter_factory
from curation.gpu_pass.launch import WorkerLauncher
from curation.storage import Storage

from .errors import ProbeConfigError, ProbeStale
from .settings import ProbeSettings
from .stage import (
    OK_STATUS,
    ProbePopulationCache,
    ProbeTask,
    SourceInputs,
    block_digest,
    blocks_of,
    build_plan,
    nearest_concepts,
    unit_rows,
    write_plan,
)
from .tables import STAGE_BLOCK, STAGE_PLAN, STEP, block_shard_id, plan_shard_id, stage_hash


@dataclass
class ProbeReport:
    """`executions` receives the scheduler's one `PassReport`; `sources` the per-source counts."""

    stage_hash: str = ""
    executions: list[Any] = field(default_factory=list)
    sources: dict[str, dict[str, int]] = field(default_factory=dict)


def cluster_map(store: Storage, dedup: DedupSettings) -> tuple[dict[str, str], str]:
    """content id -> S4 cluster id, and the clusters attempt (`DedupStale` when S4 is not current)."""
    state = current_clusters(store, dedup)
    t = read_listed_table(store, state, CLUSTERS_FILE, ["content_id", "cluster_id"])
    return dict(zip(t["content_id"].to_pylist(), t["cluster_id"].to_pylist(), strict=True)), state.attempt_id


def source_inputs(
    store: Storage, concepts: ConceptsSettings, source_id: str, clusters_attempt: str
) -> SourceInputs:
    """The pinned inputs of one source: the current S3 chain (`ConceptsStale` otherwise) and the S2 shards it read."""
    chain = open_chain(store, concepts, source_id)
    table = read_concepts(store, chain)
    folders = sorted(
        zip(table["folder"].to_pylist(), (int(o) for o in table["concept_ordinal"].to_pylist()), strict=True),
        key=lambda p: p[1],
    )
    refs = tuple(chain.ctx.refs)
    attempt = chain.concepts.attempt_id
    return SourceInputs(source_id, refs, tuple(folders), attempt, clusters_attempt, s2_digest(refs))


def run_probe(
    store: Storage,
    concepts: ConceptsSettings,
    probe: ProbeSettings,
    dedup: DedupSettings,
    *,
    run_id: str,
    adapter_factory: AdapterFactory = default_adapter_factory,
    backend_name: str | None = None,
    launcher: WorkerLauncher | None = None,
    vram_probe: devices.VramProbe | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    observe: Callable[[Snapshot], None] | None = None,
) -> ProbeReport:
    """Run (or resume) the probe of every folder-mode source. `backend_name` defaults to `torch` on a GPU and `numpy`
    on the CPU; `launcher`, `vram_probe`, `sleep`, `clock` and `observe` are test seams (labelled doubles)."""
    if not probe.enabled:
        raise ProbeConfigError("concepts.probe.enabled is false: the probe stage must not run")
    shash = stage_hash(concepts.main.identity(), probe.stage_view())
    report = ProbeReport(stage_hash=shash)
    if not concepts.sources:
        return report
    cluster_of, clusters_attempt = cluster_map(store, dedup)
    srcs = [source_inputs(store, concepts, s.id, clusters_attempt) for s in concepts.sources]
    dim = int(concepts.main.output_dim or 0)
    budget = concepts.gpu.vram_budget_gb * 1024 if probe.compute == "gpu" else None
    nodes: list[Node] = []
    for i, src in enumerate(srcs):
        counts = report.sources.setdefault(src.source_id, {"concepts": len(src.folders)})
        nodes += _source_nodes(store, probe, src, i, shash, cluster_of, dim, budget, counts)
    # the pool runs on the probe's own device choice; every other pool value (devices, VRAM budget, timeouts, retries,
    # teardown) is the S3 one, so the probe obeys the same lifecycle rules
    pool_run = replace(concepts.run, compute=probe.compute, cpu_processes=probe.cpu_processes)
    pool_settings = replace(concepts, run=pool_run)
    ex = Execution(
        store,
        pool_settings,
        run_id,
        adapter_factory,
        backend_name or ("torch" if probe.compute == "gpu" else "numpy"),
        launcher,
        vram_probe,
        sleep,
        clock,
        report,
        observe,
        stage=STAGE_BLOCK,
        safe_point=STEP,
    )
    run_nodes(ex, nodes, needs_models=False)
    return report


def _source_nodes(
    store: Storage,
    probe: ProbeSettings,
    src: SourceInputs,
    index: int,
    shash: str,
    cluster_of: dict[str, str],
    dim: int,
    budget: float | None,
    counts: dict[str, int],
) -> list[Node]:
    pshard, pdigest = plan_shard_id(src.source_id), src.plan_digest()

    def plan_start() -> list[Any]:
        if store.resume_check(STAGE_PLAN, pshard, shash, pdigest).done:
            counts["plan_resumed"] = 1
            return []
        if not src.folders:
            table = build_plan({}, (), cluster_of, probe, shash, {})
            shared = ProbePopulationCache().shared_table(probe.population_cache_max_bytes, dim)
            write_plan(store, pshard, shash, pdigest, table, shared)
            counts["plan_written"] = 1
            return []
        import numpy as np

        task = ProbeTask(src, pshard, "", "", "", shash, 0, 0, probe, dim, budget)
        population = ProbePopulationCache()
        try:
            population.load(store, task)
            members: dict[int, set[str]] = {o: set() for o in src.ordinals}
            ordinal_of = dict(src.folders)
            for ref, embedded in zip(src.refs, population.shard_ids, strict=True):
                table = read_files_rows(store, ref)
                for cid, folder, status in zip(
                    table["content_id"].to_pylist(),
                    table["folder"].to_pylist(),
                    table["status"].to_pylist(),
                    strict=True,
                ):
                    if status == OK_STATUS and cid in embedded and folder in ordinal_of:
                        members[ordinal_of[folder]].add(cid)
            near = None
            if probe.hard_count > 0:
                cents: dict[int, Any] = {}
                for ordinal, ids in members.items():
                    vectors = population.vectors(sorted(ids))
                    if vectors:
                        units = unit_rows(np.stack(list(vectors.values())).astype(np.float64))
                        total = units.sum(axis=0)
                        norm = float(np.linalg.norm(total))
                        if norm > 0:
                            cents[ordinal] = total / norm
                near = nearest_concepts(cents, probe)
            table = build_plan(members, src.folders, cluster_of, probe, shash, near)
            shared = population.shared_table(probe.population_cache_max_bytes, dim)
            write_plan(store, pshard, shash, pdigest, table, shared)
        finally:
            population.close()
        counts["plan_written"] = 1
        return []

    def blocks_start() -> list[Any]:
        state = store.read_state(STAGE_PLAN, pshard)
        if state is None or state.stage_hash != shash or state.input_digest != pdigest:
            raise ProbeStale(f"the probe plan of source {src.source_id!r} is not committed for these inputs")
        tasks: list[Any] = []
        ordinals, plan_attempt = src.ordinals, state.attempt_id
        for lo, hi in blocks_of(ordinals, probe.concept_block):
            shard, digest = (
                block_shard_id(src.source_id, lo, hi),
                block_digest(plan_attempt, ordinals, lo, hi),
            )
            if store.resume_check(STAGE_BLOCK, shard, shash, digest).done:
                counts["blocks_resumed"] = counts.get("blocks_resumed", 0) + 1
                continue
            tasks.append(
                ProbeTask(src, pshard, plan_attempt, shard, digest, shash, lo, hi, probe, dim, budget)
            )
        counts["blocks_queued"] = len(tasks)
        return tasks

    return [
        Node((index, 0), f"{src.source_id}:probe-plan", plan_start),
        Node((index, 1), f"{src.source_id}:probe-blocks", blocks_start, deps=((index, 0),)),
    ]
