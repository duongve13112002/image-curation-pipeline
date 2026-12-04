"""Stage S4 end to end: three resumable global phases over the corpus (docs/stages/S4-dedup.md).

1. `dedup_center`: the corpus mean of the SSCD descriptors and the `nodes` table. Its input digest hashes the manifests
   of the shard outputs it reads, so a changed input set recomputes it and nothing is ever mixed between two means.
2. `dedup_pairs`: candidate pairs with both signals, one shard per block of `block_rows` query nodes, so an interrupted
   run resumes at the first unfinished block; plus the recall probe shard when the engine is approximate. This is the
   audit export experiment A7 reads (scores only, no threshold applied: R-002).
3. `dedup_clusters`: `dup_edges` and `clusters`, a pure function of the pairs and the four fitted values. While one of
   them is still a `fit_from_*` sentinel the phase is reported `not_run` and nothing is invented (R-004).

Every phase commits through the storage layer (state file last, decision 92), so two writers never share a key and no
process-local lock decides anything. The representative of a cluster needs S5 and is chosen by a later stage."""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyarrow as pa

from curation import cancel, teardown
from curation.gpu_pass.devices import VramProbe
from curation.storage import ShardState, Storage
from curation.storage.keys import shard_id_for

from .centering import corpus_mean
from .clusters import (
    G_DISSOLVED,
    G_KEPT,
    G_SPLIT,
    Thresholds,
    cluster_from_labels,
    cluster_ids,
    crop_mask,
    edge_masks,
)
from .corpus import ABSENT, DEGENERATE, Corpus, InputProvider, StorageInputs
from .errors import DedupError, DedupInputError, DedupStale
from .mih import MultiIndexHash
from .pairs import compute_block, recall_probe
from .search import Searcher, _path_ranks, is_approximate, make_searcher
from .settings import DedupSettings
from .stagehash import center_hash, clusters_hash, pairs_hash, recall_hash
from .tables import (
    CENTER_STAGE,
    CENTERING_FILE,
    CENTERING_SCHEMA,
    CLUSTERS_FILE,
    CLUSTERS_SCHEMA,
    CLUSTERS_STAGE,
    EDGES_FILE,
    EDGES_SCHEMA,
    EDGES_SCHEMA_CROP,
    KIND_CROP,
    KIND_NEAR,
    KIND_POSSIBLE,
    NODES_FILE,
    NODES_SCHEMA,
    PAIRS_FILE,
    PAIRS_META_FILE,
    PAIRS_SCHEMA,
    PAIRS_SCHEMA_CROP,
    PAIRS_STAGE,
    RECALL_FILE,
    RECALL_SCHEMA,
    RECALL_STAGE,
    REPORT_FILE,
)
from .unionfind import UnionFind
from .vram import vram_guard

SearcherFactory = Callable[[Corpus, Any, DedupSettings], Searcher]
_GUARD_NAMES = {0: "none", G_KEPT: "kept_after_guard", G_SPLIT: "split_off", G_DISSOLVED: "dissolved"}


@dataclass
class PhaseResult:
    name: str
    status: str  # `done` (written now), `resumed` (committed earlier, still valid) or `not_run`
    detail: str = ""
    counts: dict[str, Any] = field(default_factory=dict)


@dataclass
class DedupSummary:
    phases: list[PhaseResult]

    @property
    def not_run(self) -> list[PhaseResult]:
        return [p for p in self.phases if p.status == "not_run"]

    def text(self) -> str:
        """The run summary: one line per phase; `not_run` says why (it is not a failure: exit code 0)."""
        lines = []
        for p in self.phases:
            tail = f": {p.detail}" if p.detail else ""
            lines.append(f"S4 {p.name}: {p.status}{tail}")
        return "\n".join(lines)


def digest_of(*parts: object) -> str:
    h = hashlib.sha256()
    for part in parts:
        raw = str(part).encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return "sha256:" + h.hexdigest()


def ids_digest(content_ids: Sequence[str]) -> str:
    """Digest of the ordered content ids (the node order the pair files index into)."""
    h = hashlib.sha256()
    for cid in content_ids:
        raw = cid.encode("utf-8", errors="surrogatepass")
        h.update(len(raw).to_bytes(8, "big"))
        h.update(raw)
    return "sha256:" + h.hexdigest()


def pair_workers(s: DedupSettings, blocks: int) -> int:
    """Threads that run the pair blocks. `compute: cpu`: `runtime.cpu_workers`, at most one per block. `compute: gpu`: exactly
    one. The blocks share ONE searcher (one faiss GPU index and its `StandardGpuResources`, or one torch device), and
    "Faiss GPU indices are not thread-safe, even for read only functions": a `StandardGpuResources` has one user at a
    time and needs one object per calling CPU thread (faiss wiki, "Threads and asynchronous calls", docs/note/N156 row 11).
    So the single worker is a library invariant (`safety-bound`), not a deployment choice, and `cpu_workers` (a CPU count)
    never raises it. The GPU is still fed whole blocks by one thread; more throughput comes from the index itself, not
    from threads sharing it (a speed-up is not claimed without a measurement, R-008)."""
    return 1 if s.compute == "gpu" else max(1, min(s.workers, blocks))


def key_of(state: ShardState, name: str) -> str:
    return next(f.key for f in state.files if f.key.rpartition("/")[2] == name)


def run_dedup(
    store: Storage,
    settings: DedupSettings,
    *,
    provider: InputProvider | None = None,
    searcher_factory: SearcherFactory = make_searcher,
    vram_probe: VramProbe | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> DedupSummary:
    """Run the three phases (each skipped when its committed result is still valid) and return what happened.
    `vram_probe`, `sleep` and `clock` serve the VRAM check of a GPU search (`vram.py`); tests pass doubles."""
    run = _Run(store, settings, provider or StorageInputs(store, settings), searcher_factory)
    run.vram_probe, run.sleep, run.clock = vram_probe, sleep, clock
    return DedupSummary([run.center(), run.pairs(), run.clusters()])


def current_clusters(
    store: Storage, settings: DedupSettings, provider: InputProvider | None = None
) -> ShardState:
    """The committed `dedup_clusters` state, only when S4 is current end to end for `settings` and the stored inputs
    (T-030 Part 3: links L1 and L2 of the lazy freshness chain). Read-only: no corpus is loaded, nothing is written.
    `DedupStale` names the first phase that is not current; a stale S2 input is the provider's own error."""
    return _Run(store, settings, provider or StorageInputs(store, settings), make_searcher).current_clusters()


class _Run:
    def __init__(
        self, store: Storage, s: DedupSettings, provider: InputProvider, factory: SearcherFactory
    ) -> None:
        self.store, self.s, self.provider, self.factory = store, s, provider, factory
        self.input_digest = provider.digest()
        self._corpus: Corpus | None = None
        self.center_state: ShardState | None = None
        self.mean: np.ndarray[Any, Any] | None = None
        self.nodes = 0
        self.searchable = 0
        self.ids_digest = ""
        self.pair_states: list[ShardState] = []
        self.recall_state: ShardState | None = None
        self.center_shard = shard_id_for(CENTER_STAGE, "corpus")
        self.vram_probe: VramProbe | None = None
        self.sleep: Callable[[float], None] = time.sleep
        self.clock: Callable[[], float] = time.monotonic
        self.vram: dict[str, Any] = {}  # what the VRAM guard read in this run (empty: no GPU search ran)

    # ---- phase 1 -------------------------------------------------------------------------------------------
    def corpus(self) -> Corpus:
        if self._corpus is None:
            raw = self.provider.load(int(self.s.max_resident_gb * 2**30))
            self._corpus = Corpus(raw)
        return self._corpus

    def center(self) -> PhaseResult:
        s, store = self.s, self.store
        verdict = store.resume_check(CENTER_STAGE, self.center_shard, center_hash(s), self.input_digest)
        if verdict.done and verdict.state is not None:
            self.center_state = verdict.state
            self._read_center(verdict.state)
            return PhaseResult(
                "center", "resumed", counts={"nodes": self.nodes, "searchable": self.searchable}
            )
        corpus = self.corpus()
        if corpus.n == 0:
            raise DedupInputError(
                "the corpus is empty: no features row in any source (run the decode pass first)"
            )
        mean = corpus_mean(corpus.vectors, s.block_rows) if corpus.vectors.shape[0] else np.zeros(s.dim)
        corpus.apply_mean(mean, s.block_rows)
        n_desc = int(corpus.vectors.shape[0])
        searchable = int(len(corpus.ok_nodes))
        with store.shard_writer(CENTER_STAGE, self.center_shard, center_hash(s), self.input_digest) as w:
            w.write_parquet(CENTERING_FILE, self._centering_table(mean, n_desc, corpus, searchable))
            w.write_parquet(NODES_FILE, self._nodes_table(corpus))
        self.center_state, self.mean = w.result, mean
        self.nodes, self.searchable = corpus.n, searchable
        self.ids_digest = ids_digest(corpus.content_ids)
        counts = {
            "nodes": corpus.n,
            "searchable": searchable,
            "no_descriptor": int((corpus.status == ABSENT).sum()),
            "degenerate": int((corpus.status == DEGENERATE).sum()),
        }
        return PhaseResult("center", "done", counts=counts)

    def _centering_table(self, mean: Any, n_desc: int, corpus: Corpus, searchable: int) -> pa.Table:
        return pa.table(
            {
                "model_id": [self.s.descriptor.model_ref],
                "n": [n_desc],
                "nodes": [corpus.n],
                "searchable": [searchable],
                "dim": pa.array([self.s.dim], type=pa.int32()),
                "ids_digest": [ids_digest(corpus.content_ids)],
                "mean": pa.array([np.asarray(mean, dtype=np.float64).tolist()], type=pa.list_(pa.float64())),
            },
            schema=CENTERING_SCHEMA,
        )

    def _nodes_table(self, c: Corpus) -> pa.Table:
        raw = c.raw
        return pa.table(
            {
                "node": np.arange(c.n, dtype=np.int64),
                "content_id": raw.content_ids,
                "phash144": pa.array([bytes(row) for row in c.phash], type=pa.binary(c.phash.shape[1])),
                "embedding_status": [c.status_name(i) for i in range(c.n)],
                "n_occurrences": c.n_occurrences,
                "first_source_id": raw.first_source,
                "first_relative_path": raw.first_path,
                "thumb_shard": raw.thumb_shard,
                "thumb_offset": pa.array(raw.thumb_offset, type=pa.int64()),
            },
            schema=NODES_SCHEMA,
        )

    def _read_center(self, state: ShardState) -> None:
        row = self.store.read_table(state, key_of(state, CENTERING_FILE)).to_pylist()[0]
        self.mean = np.array(row["mean"], dtype=np.float64)
        self.nodes, self.searchable = int(row["nodes"]), int(row["searchable"])
        self.ids_digest = str(row["ids_digest"])

    def centered_corpus(self) -> Corpus:
        corpus = self.corpus()
        if corpus.n != self.nodes:
            raise DedupStale("the corpus changed since the centering was committed; run again")
        # the stored pairs index nodes by position: the same ids in another order would give wrong edges
        if ids_digest(corpus.content_ids) != self.ids_digest:
            raise DedupStale(
                "the corpus holds the same number of nodes but another content id order than the committed "
                "dedup_center (nodes.parquet); run again"
            )
        if corpus.mean is None:
            assert self.mean is not None
            corpus.apply_mean(self.mean, self.s.block_rows)
        return corpus

    # ---- phase 2 -------------------------------------------------------------------------------------------
    def _current(self, stage: str, shard: str, stage_hash: str, digest: str) -> ShardState | None:
        """The committed state when it matches the hash and digest (read directly: `runtime.resume: false` is a rerun
        policy and must not make a result this run just wrote look missing)."""
        state = self.store.read_state(stage, shard)
        ok = state is not None and state.stage_hash == stage_hash and state.input_digest == digest
        return state if ok else None

    def _pair_plan(self) -> tuple[str, int, Callable[[int], str], Callable[[int], str], bool]:
        """The identity of the pair blocks of the committed centering: (stage hash, block count, shard id of a block,
        input digest of a block, approximate search). One rule for the phase and for `current_clusters`."""
        s = self.s
        assert self.center_state is not None
        attempt = self.center_state.attempt_id
        approximate = is_approximate(self.searchable, s)
        stage_hash = pairs_hash(s, approximate=approximate)
        blocks = math.ceil(self.nodes / s.block_rows)

        def shard(b: int) -> str:
            return shard_id_for(PAIRS_STAGE, str(b))

        def digest(b: int) -> str:
            return digest_of("dedup_pairs.input.v1", attempt, b, s.block_rows, self.nodes)

        return stage_hash, blocks, shard, digest, approximate

    def _clusters_digest(self) -> str:
        """The input digest of the clusters phase: the centering and every pair block it reads."""
        assert self.center_state is not None
        return digest_of(
            "dedup_clusters.input.v1",
            self.center_state.attempt_id,
            *[st.attempt_id for st in self.pair_states],
        )

    def current_clusters(self) -> ShardState:
        """The committed `dedup_clusters` state when the whole S4 chain is current for these settings and inputs:
        the centering, every pair block and the clusters, each under the predicate its own phase resumes on. Anything
        else, unfitted thresholds included, is `DedupStale`; nothing is computed or written."""
        s = self.s
        unfitted = s.unfitted()
        if unfitted:
            raise DedupStale("S4 clusters cannot be current: thresholds unfitted: " + ", ".join(unfitted))
        center = self._current(CENTER_STAGE, self.center_shard, center_hash(s), self.input_digest)
        if center is None:
            raise DedupStale("dedup_center is not committed under the current hash and inputs; run S4 dedup")
        self.center_state = center
        self._read_center(center)
        stage_hash, blocks, shard, digest, _ = self._pair_plan()
        self.pair_states = []
        for b in range(blocks):
            state = self._current(PAIRS_STAGE, shard(b), stage_hash, digest(b))
            if state is None:
                raise DedupStale(
                    f"pairs block {b} is not committed under the current hash and inputs; run S4 dedup"
                )
            self.pair_states.append(state)
        clusters = self._current(
            CLUSTERS_STAGE, shard_id_for(CLUSTERS_STAGE, "all"), clusters_hash(s), self._clusters_digest()
        )
        if clusters is None:
            raise DedupStale(
                "dedup_clusters is not committed under the current hash and inputs; run S4 dedup"
            )
        return clusters

    def pairs(self) -> PhaseResult:
        s, store = self.s, self.store
        stage_hash, blocks, shard, digest, approximate = self._pair_plan()
        assert self.center_state is not None
        attempt = self.center_state.attempt_id

        todo = [
            b
            for b in range(blocks)
            if not store.resume_check(PAIRS_STAGE, shard(b), stage_hash, digest(b)).done
        ]
        probe = approximate and s.recall_queries > 0 and self.searchable > 0
        recall_shard = shard_id_for(RECALL_STAGE, "probe")
        recall_digest = digest_of("dedup_recall.input.v1", attempt, self.nodes)
        recall_todo = (
            probe and not store.resume_check(RECALL_STAGE, recall_shard, recall_hash(s), recall_digest).done
        )
        if todo or recall_todo:
            corpus = self.centered_corpus()
            with vram_guard(s, self.vram_probe, sleep=self.sleep, clock=self.clock) as vram:
                # the searcher lives and dies inside `_search`: it is released before the guard compares the VRAM
                self._search(
                    corpus, todo, recall_todo, shard, digest, stage_hash, recall_shard, recall_digest
                )
            self.vram = vram.counts()
        self.pair_states = []
        for b in range(blocks):
            state = self._current(PAIRS_STAGE, shard(b), stage_hash, digest(b))
            if state is None:
                raise DedupStale(f"pairs block {b} is not committed under the current hash and inputs")
            self.pair_states.append(state)
        self.recall_state = (
            self._current(RECALL_STAGE, recall_shard, recall_hash(s), recall_digest) if probe else None
        )
        counts: dict[str, Any] = {
            "blocks": blocks,
            "computed": len(todo),
            "resumed": blocks - len(todo),
            "approximate": approximate,
        }
        if self.vram:
            counts["vram"] = self.vram
        return PhaseResult("pairs", "done" if todo or recall_todo else "resumed", counts=counts)

    def _search(
        self,
        corpus: Corpus,
        todo: list[int],
        recall_todo: bool,
        shard: Callable[[int], str],
        digest: Callable[[int], str],
        stage_hash: str,
        recall_shard: str,
        recall_digest: str,
    ) -> None:
        s = self.s
        space = corpus.ok_nodes
        searcher = self.factory(corpus, space, s) if len(space) else None
        if todo:
            mih = MultiIndexHash(corpus.phash, s.hash_chunks, tie_ranks=_path_ranks(corpus))
            self._run_blocks(todo, corpus, mih, searcher, shard, digest, stage_hash)
        if recall_todo and searcher is not None:
            queries, truth, found = recall_probe(corpus, space, searcher, s)
            with self.store.shard_writer(RECALL_STAGE, recall_shard, recall_hash(s), recall_digest) as w:
                w.write_parquet(
                    RECALL_FILE,
                    pa.table(
                        {"query": queries, "true_neighbours": truth, "found": found}, schema=RECALL_SCHEMA
                    ),
                )

    def _run_blocks(
        self,
        todo: list[int],
        corpus: Corpus,
        mih: MultiIndexHash,
        searcher: Searcher | None,
        shard: Callable[[int], str],
        digest: Callable[[int], str],
        stage_hash: str,
    ) -> None:
        s = self.s

        def one(b: int) -> None:
            nodes = np.arange(b * s.block_rows, min((b + 1) * s.block_rows, corpus.n), dtype=np.int64)
            for attempt in range(s.retry_limit + 1):
                try:
                    block = compute_block(corpus, nodes, mih, searcher, s)
                    columns: dict[str, Any] = {
                        "a": block.a,
                        "b": block.b,
                        "phash_dist": block.phash_dist,
                        "sscd_cos": pa.array(block.cos, mask=np.isnan(block.cos), type=pa.float32()),
                        "via": block.via,
                    }
                    if (
                        block.sem_cos is not None
                    ):  # T-CROP: the extra column exists only while the option is on
                        columns["sem_cos"] = pa.array(
                            block.sem_cos, mask=np.isnan(block.sem_cos), type=pa.float32()
                        )
                    table = pa.table(columns, schema=PAIRS_SCHEMA_CROP if s.crop_enabled else PAIRS_SCHEMA)
                    meta = {**block.meta, "engine": searcher.name if searcher is not None else "none"}
                    with self.store.shard_writer(PAIRS_STAGE, shard(b), stage_hash, digest(b)) as w:
                        w.write_parquet(PAIRS_FILE, table)
                        w.write_bytes(PAIRS_META_FILE, json.dumps(meta, sort_keys=True).encode("ascii"))
                    return
                except DedupError:
                    raise
                except Exception as exc:  # noqa: BLE001 - bounded retry of a transient failure, then the cause is raised
                    if attempt == s.retry_limit:
                        raise DedupError(f"pairs block {b} failed after {attempt + 1} tries: {exc}") from exc

        pool = ThreadPoolExecutor(max_workers=pair_workers(s, len(todo)))
        seconds = s.gpu_pass.teardown_timeout_s  # runtime.teardown_timeout_s (T-HANG G2)
        futures: list[Future[None]] = []
        try:
            for b in todo:
                futures.append(pool.submit(one, b))
                futures[-1].add_done_callback(teardown.wake)
            for future in futures:  # in submit order: the first failure stops the stage
                # no stop: waits for the block (no watchdog, decision 467); a stop bounds it to stop + teardown
                teardown.await_settled(
                    PAIRS_STAGE, "pairs block", future.done, lambda: cancel.stop_cutoff(seconds)
                )
                future.result()  # done: returns or raises at once
        except BaseException as exc:
            pool.shutdown(wait=False, cancel_futures=True)  # committed blocks stay valid
            entered = time.monotonic()
            teardown.exit_settled(
                exc,
                lambda: teardown.await_settled(
                    PAIRS_STAGE,
                    "running pairs blocks",
                    lambda: all(f.done() for f in futures),
                    lambda: teardown.close_deadline(seconds, entered),
                ),
            )
            raise
        pool.shutdown(wait=False)  # every task is done: the idle workers end on their own

    # ---- phase 3 -------------------------------------------------------------------------------------------
    def clusters(self) -> PhaseResult:
        s, store = self.s, self.store
        assert self.center_state is not None
        unfitted = s.unfitted()
        if unfitted:
            return PhaseResult("clusters", "not_run", "thresholds unfitted: " + ", ".join(unfitted))
        digest = self._clusters_digest()
        stage_hash = clusters_hash(s)
        verdict = store.resume_check(CLUSTERS_STAGE, shard_id_for(CLUSTERS_STAGE, "all"), stage_hash, digest)
        if verdict.done and verdict.state is not None:
            report = json.loads(store.read_listed(verdict.state, key_of(verdict.state, REPORT_FILE)))
            return PhaseResult("clusters", "resumed", counts=report["clusters"])
        assert s.phash_hamming_max is not None and s.sscd_cosine_min is not None
        assert s.max_cluster_size is not None and s.medoid_cosine_min is not None
        t = Thresholds(
            s.phash_hamming_max,
            s.sscd_cosine_min,
            s.max_cluster_size,
            s.medoid_cosine_min,
            s.crop_sscd_cosine_min if s.crop_enabled else None,
            s.crop_semantic_cosine_min if s.crop_enabled else None,
        )
        corpus = self.centered_corpus()
        a, b, dist, cos, via, labels, meta, sem = self._read_pairs(corpus.n, t)
        near, possible = edge_masks(dist, cos, t)
        crop = crop_mask(cos, sem, near, t.crop_sscd_cosine_min, t.crop_semantic_cosine_min)
        possible = possible & ~crop  # a pair that merges as a crop copy is not also a `possible` one
        merge = near | crop
        result = cluster_from_labels(corpus, labels, a[merge], b[merge], t, s.block_rows)
        ids = cluster_ids(corpus.content_ids, result.labels)
        sizes = np.bincount(result.labels, minlength=corpus.n)[result.labels]
        report = self._report(corpus, t, result.stats, sizes, near, possible, meta, crop)
        with store.shard_writer(CLUSTERS_STAGE, shard_id_for(CLUSTERS_STAGE, "all"), stage_hash, digest) as w:
            w.write_parquet(CLUSTERS_FILE, self._clusters_table(corpus, ids, sizes, result.guard))
            w.write_parquet(
                EDGES_FILE,
                self._edges_table(corpus, a, b, dist, cos, via, near, possible, result.labels, crop, sem),
            )
            w.write_bytes(REPORT_FILE, json.dumps(report, sort_keys=True, indent=1).encode("ascii"))
        return PhaseResult("clusters", "done", counts=report["clusters"])

    def _read_pairs(
        self, n_nodes: int, t: Thresholds
    ) -> tuple[Any, Any, Any, Any, Any, Any, dict[str, Any], Any]:
        """One block at a time: its `near` pairs go straight into the union-find and only the thresholded edges
        (`near` or `possible`, at most `block_rows * (k + 1 + hash_k)` rows a block) are kept; the pairs inside the envelope
        that fail both signals are never held together. Returns the deduplicated edges, the union-find labels and
        the search counters, and (T-CROP) the semantic cosine of those edges (None while the option is off)."""
        uf = UnionFind(n_nodes)
        with_sem = self.s.crop_enabled
        kept: list[tuple[Any, ...]] = []
        metas = []
        for st in self.pair_states:
            table = self.store.read_table(st, key_of(st, PAIRS_FILE))
            a = table["a"].to_numpy().astype(np.int64)
            b = table["b"].to_numpy().astype(np.int64)
            dist = table["phash_dist"].to_numpy().astype(np.int16)
            cos = table["sscd_cos"].to_numpy(zero_copy_only=False).astype(np.float32)  # nulls become NaN
            via = table["via"].to_numpy().astype(np.int8)
            sem = table["sem_cos"].to_numpy(zero_copy_only=False).astype(np.float32) if with_sem else None
            near, possible = edge_masks(dist, cos, t)
            crop = crop_mask(cos, sem, near, t.crop_sscd_cosine_min, t.crop_semantic_cosine_min)
            uf.union_batch(a[near | crop], b[near | crop])
            edge = near | possible | crop
            kept.append(
                (a[edge], b[edge], dist[edge], cos[edge], via[edge])
                + ((sem[edge],) if sem is not None else ())
            )
            metas.append(json.loads(self.store.read_listed(st, key_of(st, PAIRS_META_FILE))))
        dtypes = (np.int64, np.int64, np.int16, np.float32, np.int8) + ((np.float32,) if with_sem else ())
        empties = [np.zeros(0, dtype=d) for d in dtypes]
        columns = [np.concatenate([empty, *(part[i] for part in kept)]) for i, empty in enumerate(empties)]
        a, b, dist, cos, via = columns[:5]
        sem_all = columns[5] if with_sem else None
        unique, first, inverse = np.unique(
            np.column_stack((a, b)), axis=0, return_index=True, return_inverse=True
        )
        merged = np.zeros(len(unique), dtype=np.int8)
        np.bitwise_or.at(
            merged, inverse, via
        )  # a pair found in two blocks by different channels keeps both bits
        return (
            a[first],
            b[first],
            dist[first],
            cos[first],
            merged,
            uf.labels(),
            {
                "saturated": sum(m["saturated"] for m in metas),
                "hash_saturated": sum(m["hash_saturated"] for m in metas),
                "queries": sum(m["queries"] for m in metas),
                "hash_queries": sum(m["hash_queries"] for m in metas),
                "engines": sorted({m["engine"] for m in metas}),
            },
            sem_all[first] if sem_all is not None else None,
        )

    def _clusters_table(self, c: Corpus, ids: list[str], sizes: Any, guard: Any) -> pa.Table:
        return pa.table(
            {
                "content_id": c.content_ids,
                "cluster_id": ids,
                "cluster_size": sizes.astype(np.int64),
                "n_occurrences": c.n_occurrences,
                "guard": [_GUARD_NAMES[int(g)] for g in guard],
                "embedding_status": [c.status_name(i) for i in range(c.n)],
            },
            schema=CLUSTERS_SCHEMA,
        )

    def _edges_table(
        self,
        c: Corpus,
        a: Any,
        b: Any,
        dist: Any,
        cos: Any,
        via: Any,
        near: Any,
        possible: Any,
        labels: Any,
        crop: Any,
        sem: Any,
    ) -> pa.Table:
        keep = np.flatnonzero(near | possible | crop)
        ids = np.array(c.content_ids, dtype=object)
        ea, eb = ids[a[keep]], ids[b[keep]]
        swap = ea > eb  # a < b by content id, so an edge has one spelling
        first, second = np.where(swap, eb, ea), np.where(swap, ea, eb)
        columns: dict[str, Any] = {
            "a": pa.array(first.tolist(), type=pa.string()),
            "b": pa.array(second.tolist(), type=pa.string()),
            "kind": [KIND_NEAR if near[i] else KIND_CROP if crop[i] else KIND_POSSIBLE for i in keep],
            "phash_dist": dist[keep],
            "sscd_cos": pa.array(cos[keep], mask=np.isnan(cos[keep]), type=pa.float32()),
            "via": via[keep],
            "in_cluster": labels[a[keep]] == labels[b[keep]],
        }
        if sem is not None:  # T-CROP: the semantic cosine column exists only while the option is on
            columns["sem_cos"] = pa.array(sem[keep], mask=np.isnan(sem[keep]), type=pa.float32())
        return pa.table(columns, schema=EDGES_SCHEMA_CROP if sem is not None else EDGES_SCHEMA)

    def _report(
        self,
        c: Corpus,
        t: Thresholds,
        stats: dict[str, int],
        sizes: Any,
        near: Any,
        possible: Any,
        meta: dict[str, Any],
        crop: Any,
    ) -> dict[str, Any]:
        s = self.s
        counts = np.bincount(
            sizes[sizes > 0]
        )  # clusters of size m have m members each: count members per size
        per_size = {int(m): int(counts[m] // m) for m in np.flatnonzero(counts) if m > 0}
        recall: dict[str, Any] | None = None
        if self.recall_state is not None:
            table = self.store.read_table(self.recall_state, key_of(self.recall_state, RECALL_FILE))
            true_total, found_total = (
                sum(table["true_neighbours"].to_pylist()),
                sum(table["found"].to_pylist()),
            )
            recall = {
                "queries": table.num_rows,
                "true_neighbours": true_total,
                "found": found_total,
                "recall": (found_total / true_total) if true_total else None,
            }
        report: dict[str, Any] = {
            "corpus": {
                "nodes": c.n,
                "searchable": self.searchable,
                "no_descriptor": int((c.status == ABSENT).sum()),
                "degenerate": int((c.status == DEGENERATE).sum()),
                "occurrences": int(c.n_occurrences.sum()),
                **{k: v for k, v in c.raw.notes.items()},
            },
            "search": {
                "engines": meta["engines"],
                "queries": meta["queries"],
                "saturated_queries": meta["saturated"],
                "hash_queries": meta["hash_queries"],
                "hash_saturated_queries": meta["hash_saturated"],
                "k": s.k,
                "hash_k": s.hash_k,
                "envelope": {
                    "phash_hamming_max": s.start_phash_hamming_max,
                    "sscd_cosine_min": s.start_sscd_cosine_min,
                },
                "recall_probe": recall,
            },
            "thresholds": {
                "phash_hamming_max": t.phash_hamming_max,
                "sscd_cosine_min": t.sscd_cosine_min,
                "max_cluster_size": t.max_cluster_size,
                "medoid_cosine_min": t.medoid_cosine_min,
            },
            "clusters": {
                "near_edges": int(near.sum()),
                "possible_edges": int(possible.sum()),
                "clusters": int(sum(per_size.values())),
                "singletons": per_size.get(1, 0),
                "largest": int(max(per_size) if per_size else 0),
                "size_histogram": {str(k): v for k, v in sorted(per_size.items())},
                **stats,
            },
        }
        if s.crop_enabled:  # T-CROP: added only while the option is on, so the off report is unchanged
            report["thresholds"]["crop_sscd_cosine_min"] = t.crop_sscd_cosine_min
            report["thresholds"]["crop_semantic_cosine_min"] = t.crop_semantic_cosine_min
            report["clusters"]["crop_edges"] = int(crop.sum())
        return report
