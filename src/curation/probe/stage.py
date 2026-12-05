"""The probe stage's work (T-032, decision 461): the per-source plan (parent) and one block of concept models (worker).

Plan (`concept_probe_plan`, one shard per folder-mode source, written by the parent on the CPU): the positives of every
concept (the distinct embedded contents of its folder, each with the fold of its S4 cluster) and its sampled negatives
(`folds.negatives`: other folders' contents, never a member's near-duplicate). Block (`concept_probe`, one shard per
`concepts.probe.concept_block` concepts, a worker task on the configured device): for every concept of the block and
every fold f, one L2 logistic model trained on the concept's positives outside fold f against its negatives, all models
of the block in one batched fit (`solver`); every positive is then scored by the model of its own fold, so an image's
logit never comes from a model trained on it (cross-fitting, R-005). Each shard is idempotent per (stage, shard, stage
hash, input digest) and has one writer; its state lives on the store (R-031, decision 92)."""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pyarrow as pa

from curation.concepts.compute import TaskResult, commit_shard
from curation.concepts.errors import ConceptsStale
from curation.concepts.inputs import ShardRef, file_key, read_embeddings, read_files_rows, read_listed_table
from curation.gpu_pass.errors import VramBudgetExceeded
from curation.gpu_pass.plan import STAGE as GPU_STAGE
from curation.storage import ShardState, Storage

from .errors import ProbeStale
from .folds import fold_of, hard_negatives, negatives, permutation
from .settings import ProbeSettings
from .solver import make_solver
from .tables import (
    FILE_MODELS,
    FILE_PLAN,
    FILE_SCORES,
    MODELS_SCHEMA,
    PLAN_SCHEMA,
    SCORES_SCHEMA,
    STAGE_BLOCK,
    STAGE_PLAN,
    digest_of,
)

OK_STATUS = "ok"  # protocol-bound: `files.status` of a decoded still
FILE_POPULATION = "probe_population.parquet"  # protocol-bound: attempt-bound shared S2 index


@dataclass(frozen=True)
class SourceInputs:
    """What the probe reads of one source, pinned by attempt ids (small; sent with every task)."""

    source_id: str
    refs: tuple[ShardRef, ...]
    folders: tuple[tuple[str, int], ...]  # (folder, concept ordinal) in ascending ordinal
    concepts_attempt: str
    clusters_attempt: str
    s2_digest: str

    @property
    def ordinals(self) -> tuple[int, ...]:
        return tuple(o for _, o in self.folders)

    def plan_digest(self) -> str:
        return digest_of("probe-plan", self.concepts_attempt, self.s2_digest, self.clusters_attempt)


def blocks_of(ordinals: Sequence[int], width: int) -> list[tuple[int, int]]:
    """Positions [lo, hi) of consecutive blocks of `width` concepts (the last one may be shorter)."""
    return [(lo, min(lo + width, len(ordinals))) for lo in range(0, len(ordinals), width)]


def block_digest(plan_attempt: str, ordinals: Sequence[int], lo: int, hi: int) -> str:
    return digest_of("probe-block", plan_attempt, str(lo), str(hi), *(str(o) for o in ordinals[lo:hi]))


def _embedded_ids(store: Storage, ref: ShardRef) -> set[str]:
    state = store.read_state(GPU_STAGE, ref.job.shard_id)
    if state is None or state.attempt_id != ref.gpu_attempt_id:
        raise ConceptsStale(f"S2 shard {ref.job.shard_id} changed while the probe ran")
    table = read_listed_table(store, state, "embedding.parquet", ["content_id"])
    return set(table["content_id"].to_pylist())


def members_of(store: Storage, src: SourceInputs) -> dict[int, set[str]]:
    """Concept ordinal -> the distinct embedded contents with an `ok` occurrence in its folder (two folders holding
    one content make it a member of both)."""
    ordinal_of = dict(src.folders)
    out: dict[int, set[str]] = {o: set() for o in src.ordinals}

    def one(ref: ShardRef) -> list[tuple[int, str]]:
        embedded = _embedded_ids(store, ref)
        t = read_files_rows(store, ref)
        return [
            (ordinal_of[f], c)
            for c, f, s in zip(
                t["content_id"].to_pylist(), t["folder"].to_pylist(), t["status"].to_pylist(), strict=True
            )
            if s == OK_STATUS and c in embedded and f in ordinal_of
        ]

    for pairs in store.map_reads(one, list(src.refs)):
        for o, c in pairs:
            out[o].add(c)
    return out


def centroids(
    store: Storage, src: SourceInputs, members: Mapping[int, set[str]], dim: int
) -> dict[int, np.ndarray]:
    """Concept ordinal -> the unit mean of its members' unit S2 vectors (T-032X arm a), streamed over the S2
    shards: each distinct content counts once (in S2 plan order), and only one running sum per concept is held."""
    owners: dict[str, list[int]] = {}
    for o, cs in members.items():
        for c in cs:
            owners.setdefault(c, []).append(o)
    if not src.refs or not owners:
        return {}

    def sum_shard(ref: ShardRef, allowed: set[str] | None) -> dict[int, np.ndarray]:
        cids, x = read_embeddings(store, ref, dim)
        part: dict[int, np.ndarray] = {}
        units = unit_rows(np.asarray(x, dtype=np.float64))
        seen: set[str] = set()
        for i, c in enumerate(cids):
            if c in seen or (allowed is not None and c not in allowed):
                continue
            seen.add(c)
            for o in owners.get(c, ()):
                part[o] = part.get(o, np.zeros(dim)) + units[i]
        return part

    if len(src.refs) == 1:
        parts = store.map_reads(lambda r: sum_shard(r, None), list(src.refs))
    else:
        wanted = set(owners)
        shard_cids = store.map_reads(
            lambda r: _embedded_ids(store, r) & wanted,
            list(src.refs),
        )
        first_shard: dict[str, int] = {}
        for idx, cids in enumerate(shard_cids):
            for c in cids:
                first_shard.setdefault(c, idx)
        assigned: list[set[str]] = [set() for _ in src.refs]
        for c, idx in first_shard.items():
            assigned[idx].add(c)
        items = [(ref, allow) for ref, allow in zip(src.refs, assigned, strict=True) if allow]
        parts = store.map_reads(lambda item: sum_shard(item[0], item[1]), items)

    sums: dict[int, np.ndarray] = {}
    for part in parts:
        for o, v in part.items():
            sums[o] = sums.get(o, np.zeros(dim)) + v
    return {o: v / n for o, v in sums.items() if (n := float(np.linalg.norm(v))) > 0}


def nearest_concepts(cents: Mapping[int, np.ndarray], probe: ProbeSettings) -> dict[int, list[int]]:
    """Concept ordinal -> its `hard_negatives.neighbors` nearest other concepts by centroid cosine, best first, through
    the configured S3 FAISS index, with candidate scores recomputed exactly (R-032)."""
    from curation.concepts.errors import ConceptsConfigError
    from curation.concepts.tree.neighbors import (
        NO_NODE,
        _import_faiss,
        approximate_neighbors,
        effective_k,
    )

    ords = sorted(cents)
    if len(ords) < 2:
        return {o: [] for o in ords}
    search = probe.hard_search
    vectors = np.stack([cents[o] for o in ords]).astype(np.float32)
    k = effective_k(len(ords), probe.hard_neighbors)
    faiss = _import_faiss()
    try:
        index = faiss.index_factory(vectors.shape[1], search.index_factory, faiss.METRIC_INNER_PRODUCT)
        ivf = faiss.extract_index_ivf(index)
    except RuntimeError as exc:
        raise ConceptsConfigError(
            "concepts.tree.search.index.factory must name a non-exhaustive IVF index"
        ) from exc
    if search.nprobe >= ivf.nlist:
        raise ConceptsConfigError(
            "concepts.tree.search.index.nprobe must be less than the number of lists in "
            "concepts.tree.search.index.factory; probing every list is exhaustive"
        )
    _, ids = approximate_neighbors(vectors, k, search)
    return {o: [ords[j] for j in row if j != NO_NODE] for o, row in zip(ords, ids.tolist(), strict=True)}


def build_plan(
    members: Mapping[int, set[str]],
    folders: Sequence[tuple[str, int]],
    cluster_of: Mapping[str, str],
    probe: ProbeSettings,
    stage_hash: str,
    near: Mapping[int, Sequence[int]] | None = None,
) -> pa.Table:
    """The plan table (pure): positives with their folds, then each concept's negatives, in ascending ordinal. With
    `near` (T-032X arm a: ordinal -> nearest other concepts), each concept also gets up to `hard_negatives.count` hard
    negatives drawn, in the same seeded order, from the members of its nearest concepts only; the near-duplicate rule
    of the random draw applies to them too."""
    if probe.hard_count > 0 and near is None:
        raise ValueError("concepts.probe.hard_negatives.count > 0 needs the nearest concepts (`near`)")
    pool = set().union(*members.values()) if members else set()
    order = permutation(pool, probe.seed)
    rank = {c: i for i, c in enumerate(order)} if near is not None else {}
    ords: list[int] = []
    cids: list[str] = []
    pos: list[bool] = []
    folds: list[int | None] = []
    for folder, o in folders:
        own = sorted(members.get(o, ()))
        for c in own:
            ords.append(o)
            cids.append(c)
            pos.append(True)
            folds.append(fold_of(cluster_of.get(c, c), probe.seed, probe.folds))
        groups = {cluster_of.get(c, c) for c in own}
        drawn = negatives(
            folder, order, set(own), groups, cluster_of, probe.seed, probe.negatives_per_concept
        )
        if near is not None and probe.hard_count > 0:
            hard_pool = set().union(*(members.get(n, set()) for n in near.get(o, ())))
            hard_order = sorted(hard_pool, key=rank.__getitem__)
            drawn = drawn + hard_negatives(
                folder, hard_order, set(own) | set(drawn), groups, cluster_of, probe.seed, probe.hard_count
            )
        for c in sorted(drawn):
            ords.append(o)
            cids.append(c)
            pos.append(False)
            folds.append(None)
    n = len(ords)
    return pa.table(
        {
            "concept_ordinal": pa.array(ords, pa.int32()),
            "content_id": pa.array(cids, pa.string()),
            "positive": pa.array(pos, pa.bool_()),
            "fold": pa.array(folds, pa.int32()),
            "stage_hash": pa.array([stage_hash] * n, pa.string()),
        },
        schema=PLAN_SCHEMA,
    )


def write_plan(
    store: Storage, shard: str, stage_hash: str, digest: str, table: pa.Table, population: pa.Table
) -> str:
    attempt, _ = commit_shard(
        store, STAGE_PLAN, shard, stage_hash, digest, {FILE_PLAN: table, FILE_POPULATION: population}
    )
    return attempt


@dataclass(frozen=True)
class ProbeTask:
    """One `concept_probe` block (a worker task of the S3 pool)."""

    src: SourceInputs
    plan_shard: str
    plan_attempt: str
    shard: str
    digest: str
    stage_hash: str
    lo: int
    hi: int
    probe: ProbeSettings
    dim: int
    vram_budget_mb: float | None  # `runtime.vram_budget_gb` in MiB for a GPU worker; None on the CPU

    @property
    def shard_id(self) -> str:
        return self.shard


@dataclass(frozen=True)
class ModelSpec:
    ordinal: int
    fold: int
    train_pos: tuple[int, ...]  # row indexes into the block's matrix
    neg: tuple[int, ...]
    fitted: bool


def unit_rows(x: np.ndarray) -> np.ndarray:
    """L2-normalised float64 rows; a zero vector is refused (it has no direction to score)."""
    xs = np.asarray(x, dtype=np.float64)
    norms = np.linalg.norm(xs, axis=1)
    if xs.shape[0] and not np.all(norms > 0):
        raise ProbeStale("an S2 embedding of the probe block is a zero vector")
    return xs / norms[:, None] if xs.shape[0] else xs


def block_models(
    plan_rows: Sequence[dict[str, object]],
    ordinals: Sequence[int],
    row_of: Mapping[str, int],
    probe: ProbeSettings,
) -> list[ModelSpec]:
    """Every (concept, fold) model of a block, in (ordinal, fold) order (pure). A model with fewer than
    `min_positives` training positives, or no negative, is listed as not fitted: its fold's positives get a null logit."""
    pos: dict[int, list[tuple[int, int]]] = {o: [] for o in ordinals}
    neg: dict[int, list[int]] = {o: [] for o in ordinals}
    for r in plan_rows:
        o, c = int(r["concept_ordinal"]), str(r["content_id"])  # type: ignore[call-overload]
        if r["positive"]:
            pos[o].append((row_of[c], int(r["fold"])))  # type: ignore[call-overload]
        else:
            neg[o].append(row_of[c])
    out: list[ModelSpec] = []
    for o in ordinals:
        for f in range(probe.folds):
            train = tuple(i for i, g in pos[o] if g != f)
            fitted = len(train) >= probe.min_positives and len(neg[o]) > 0
            out.append(ModelSpec(o, f, train, tuple(neg[o]), fitted))
    return out


def batch_targets(models: Sequence[ModelSpec], n_rows: int) -> tuple[np.ndarray, np.ndarray]:
    """(y, s) of the fitted models: labels and balanced weights (half the mass on each class)."""
    fitted = [m for m in models if m.fitted]
    y = np.zeros((len(fitted), n_rows))
    s = np.zeros((len(fitted), n_rows))
    for k, m in enumerate(fitted):
        y[k, list(m.train_pos)] = 1.0
        s[k, list(m.train_pos)] = 0.5 / len(m.train_pos)
        s[k, list(m.neg)] = 0.5 / len(m.neg)
    return y, s


class ProbePopulationCache:
    """One worker's bounded source population, tied to its S2 attempt identities."""

    def __init__(self) -> None:
        self.key: tuple[str, str, int] | None = None
        self.arrays: list[np.ndarray] = []
        self.shared_batches: list[pa.RecordBatch] = []
        self.rows: dict[str, tuple[int, int]] = {}
        self.shard_ids: list[set[str]] = []
        self.plan_attempt: str | None = None
        self.plan_rows: dict[int, list[tuple[int, dict[str, Any]]]] = {}
        self.retained = 0
        self.peak_retained = 0

    def close(self) -> None:
        self.key = None
        self.arrays.clear()
        self.shared_batches.clear()
        self.rows.clear()
        self.shard_ids.clear()
        self.plan_attempt = None
        self.plan_rows.clear()
        self.retained = 0
        self.peak_retained = 0

    def load(self, store: Storage, task: ProbeTask) -> None:
        key = (task.src.source_id, task.src.s2_digest, task.dim)
        if self.key == key:
            for ref in task.src.refs:
                state = store.read_state(GPU_STAGE, ref.job.shard_id)
                if state is None or state.attempt_id != ref.gpu_attempt_id:
                    self.close()
                    raise ProbeStale(f"S2 shard {ref.job.shard_id} changed while the probe ran")
            return
        self.close()
        retained = sys.getsizeof(self.arrays) + sys.getsizeof(self.rows)
        try:
            if retained > task.probe.population_cache_max_bytes:
                raise ProbeStale(
                    "concepts.probe.population_cache_max_bytes is too small for the S2 population"
                )
            for ref in task.src.refs:
                cids, x = read_embeddings(store, ref, task.dim)
                self.arrays.append(x)
                shard_ids = set(cids)
                self.shard_ids.append(shard_ids)
                retained += sys.getsizeof(shard_ids) + sum(sys.getsizeof(cid) for cid in shard_ids)
                retained += sys.getsizeof(x) + (x.nbytes if not x.flags.owndata else 0)
                if (
                    retained + sys.getsizeof(self.rows) + sys.getsizeof(self.arrays)
                    > task.probe.population_cache_max_bytes
                ):
                    raise ProbeStale(
                        "concepts.probe.population_cache_max_bytes is too small for the S2 population"
                    )
                for row, cid in enumerate(cids):
                    if cid not in self.rows:
                        location = (len(self.arrays) - 1, row)
                        self.rows[cid] = location
                        retained += (
                            sys.getsizeof(cid) + sys.getsizeof(location) + sum(map(sys.getsizeof, location))
                        )
                        if (
                            retained + sys.getsizeof(self.rows) + sys.getsizeof(self.arrays)
                            > task.probe.population_cache_max_bytes
                        ):
                            raise ProbeStale(
                                "concepts.probe.population_cache_max_bytes is too small for the S2 population"
                            )
            self.key = key
            self.retained = retained + sys.getsizeof(self.rows) + sys.getsizeof(self.arrays)
        except BaseException:
            self.close()
            raise

    def shared_table(self, limit: int, dim: int) -> pa.Table:
        """Materialize the first vector per content for the committed plan attempt."""
        cids = list(self.rows)
        estimate = len(cids) * dim * np.dtype(np.float32).itemsize + sum(sys.getsizeof(c) for c in cids)
        if self.retained + estimate > limit:
            raise ProbeStale("concepts.probe.population_cache_max_bytes is too small for the shared index")
        flat = np.empty((len(cids), dim), dtype=np.float32)
        for i, cid in enumerate(cids):
            array, row = self.rows[cid]
            flat[i] = self.arrays[array][row]
        vectors = pa.FixedSizeListArray.from_arrays(pa.array(flat.reshape(-1)), dim)
        return pa.table({"content_id": pa.array(cids, type=pa.string()), "vector": vectors})

    def load_shared(self, store: Storage, state: ShardState, task: ProbeTask) -> None:
        """Read the parent's committed index; workers do not reopen S2 shards."""
        key = (task.src.source_id, task.plan_attempt, task.dim)
        if self.key == key:
            return
        self.close()
        limit = task.probe.population_cache_max_bytes
        error = "concepts.probe.population_cache_max_bytes is too small for the shared index row group"
        try:
            with store.open_parquet(state, file_key(state, FILE_POPULATION)) as pf:
                if pf.metadata.num_rows * task.dim * np.dtype(np.float32).itemsize > limit:
                    raise ProbeStale(error)
                retained = sys.getsizeof(self.rows) + sys.getsizeof(self.shared_batches)
                for group in range(pf.metadata.num_row_groups):
                    group_metadata = pf.metadata.row_group(group)
                    group_bytes = group_metadata.total_byte_size
                    if retained + group_bytes > limit:
                        raise ProbeStale(error)
                    self.peak_retained = max(self.peak_retained, retained + group_bytes)
                    for batch in pf.iter_batches(
                        row_groups=[group],
                        batch_size=max(1, min(group_metadata.num_rows, limit // (task.dim * 4))),
                    ):
                        retained += batch.get_total_buffer_size() + sys.getsizeof(batch) - batch.nbytes
                        if retained + group_bytes > limit:
                            raise ProbeStale(error)
                        array = len(self.shared_batches)
                        ids = batch.column("content_id")
                        for i in range(batch.num_rows):
                            cid = ids[i].as_py()
                            location = (array, i)
                            # Reserve dictionary growth before retaining each Python index entry.
                            retained += sys.getsizeof(cid) + sys.getsizeof(location) + sys.getsizeof(i)
                            retained += 2 * sys.getsizeof({cid: location})
                            if retained + group_bytes > limit:
                                raise ProbeStale(error)
                            self.rows[cid] = location
                        retained += sys.getsizeof([batch])
                        if retained + group_bytes > limit:
                            raise ProbeStale(error)
                        self.shared_batches.append(batch)
                        self.retained = retained
                        self.peak_retained = max(self.peak_retained, retained + group_bytes)
                self.retained = retained
            self.key = key
        except BaseException:
            self.close()
            raise

    def plan(
        self, store: Storage, state: ShardState, task: ProbeTask, wanted: set[int]
    ) -> list[dict[str, Any]]:
        if self.plan_attempt != task.plan_attempt:
            self.plan_rows.clear()
            self.plan_attempt = None
            table = read_listed_table(store, state, FILE_PLAN)
            plan_bytes = sys.getsizeof(self.plan_rows)
            try:
                for i in range(len(table)):
                    row = table.slice(i, 1).to_pylist()[0]
                    ordinal = row["concept_ordinal"]
                    bucket = self.plan_rows.get(ordinal)
                    if bucket is None:
                        bucket = self.plan_rows[ordinal] = []
                        plan_bytes += sys.getsizeof(bucket) + sys.getsizeof(ordinal)
                    before = sys.getsizeof(bucket)
                    bucket.append((i, row))
                    plan_bytes += (
                        sys.getsizeof(row)
                        + sum(sys.getsizeof(k) + sys.getsizeof(v) for k, v in row.items())
                        + sys.getsizeof(bucket[-1])
                        + sys.getsizeof(i)
                        + sys.getsizeof(bucket)
                        - before
                    )
                    if (
                        self.retained + plan_bytes + sys.getsizeof(self.plan_rows)
                        > task.probe.population_cache_max_bytes
                    ):
                        raise ProbeStale(
                            "concepts.probe.population_cache_max_bytes is too small for the probe plan"
                        )
                self.plan_attempt = task.plan_attempt
            except BaseException:
                self.close()
                raise
        return [
            row
            for _, row in sorted(
                (pair for o in wanted for pair in self.plan_rows.get(o, ())), key=lambda p: p[0]
            )
        ]

    def vectors(self, contents: Sequence[str]) -> dict[str, np.ndarray]:
        if self.shared_batches:
            return {
                c: self.shared_batches[a].column("vector")[i].values.to_numpy(zero_copy_only=False)
                for c in contents
                if (loc := self.rows.get(c)) is not None
                for a, i in [loc]
            }
        return {
            c: self.arrays[a][i] for c in contents if (loc := self.rows.get(c)) is not None for a, i in [loc]
        }


def run_block(
    store: Storage, task: ProbeTask, backend_name: str, device: str, cache: ProbePopulationCache | None = None
) -> TaskResult:
    """Fit and score one block; one committed shard."""
    result = TaskResult(task.shard, "concept_probe")
    if store.resume_check(STAGE_BLOCK, task.shard, task.stage_hash, task.digest).done:
        result.skipped = True
        return result
    state = store.read_state(STAGE_PLAN, task.plan_shard)
    if state is None or state.attempt_id != task.plan_attempt:
        raise ProbeStale(f"the probe plan of source {task.src.source_id!r} changed while the probe ran")
    ordinals = task.src.ordinals[task.lo : task.hi]
    wanted = set(ordinals)
    population = cache if cache is not None else ProbePopulationCache()
    population.load_shared(store, state, task)
    plan = population.plan(store, state, task, wanted)
    contents = sorted({r["content_id"] for r in plan})
    row_of = {c: i for i, c in enumerate(contents)}
    vectors = population.vectors(contents)
    lost = [c for c in contents if c not in vectors]
    if lost:
        raise ProbeStale(
            f"{len(lost)} probe plan content(s) have no S2 vector (first {lost[0]}): rerun score"
        )
    xs = unit_rows(np.stack([vectors[c] for c in contents])) if contents else np.zeros((0, task.dim))
    models = block_models(plan, ordinals, row_of, task.probe)
    fitted = [m for m in models if m.fitted]
    coef: dict[tuple[int, int], tuple[np.ndarray, float]] = {}
    iterations: int | None = None
    max_grad: float | None = None
    if fitted:
        solver = make_solver(backend_name, device, task.probe.precision)
        y, s = batch_targets(models, len(contents))
        p = task.probe
        fit = solver.fit(xs, y, s, l2=p.l2, max_iter=p.max_iter, tolerance=p.tolerance)
        if task.vram_budget_mb is not None and fit.peak_mb is not None and fit.peak_mb > task.vram_budget_mb:
            raise VramBudgetExceeded(
                f"probe block {task.shard} peaked at {fit.peak_mb:.0f} MiB, above runtime.vram_budget_gb "
                f"({task.vram_budget_mb:.0f} MiB): lower concepts.probe.concept_block"
            )
        result.peak_vram_mb = fit.peak_mb
        iterations, max_grad = fit.iterations, fit.max_grad
        for k, m in enumerate(fitted):
            coef[(m.ordinal, m.fold)] = (fit.coef[k], float(fit.intercept[k]))
    s_ord: list[int] = []
    s_cid: list[str] = []
    s_fold: list[int] = []
    s_logit: list[float | None] = []
    for r in plan:
        if not r["positive"]:
            continue
        o, f, c = int(r["concept_ordinal"]), int(r["fold"]), r["content_id"]
        model = coef.get((o, f))
        s_ord.append(o)
        s_cid.append(c)
        s_fold.append(f)
        # the host float64 product: the score of a fitted model is the same whichever device fitted it
        s_logit.append(None if model is None else float(xs[row_of[c]] @ model[0] + model[1]))
    n = len(s_ord)
    scores = pa.table(
        {
            "concept_ordinal": pa.array(s_ord, pa.int32()),
            "content_id": pa.array(s_cid, pa.string()),
            "fold": pa.array(s_fold, pa.int32()),
            "logit": pa.array(s_logit, pa.float64()),
            "stage_hash": pa.array([task.stage_hash] * n, pa.string()),
        },
        schema=SCORES_SCHEMA,
    )
    mt = pa.table(
        {
            "concept_ordinal": pa.array([m.ordinal for m in models], pa.int32()),
            "fold": pa.array([m.fold for m in models], pa.int32()),
            "n_positives": pa.array([len(m.train_pos) for m in models], pa.int32()),
            "n_negatives": pa.array([len(m.neg) for m in models], pa.int32()),
            "fitted": pa.array([m.fitted for m in models], pa.bool_()),
            "iterations": pa.array([iterations if m.fitted else None for m in models], pa.int32()),
            "max_grad": pa.array([max_grad if m.fitted else None for m in models], pa.float64()),
            "stage_hash": pa.array([task.stage_hash] * len(models), pa.string()),
        },
        schema=MODELS_SCHEMA,
    )
    files = {FILE_SCORES: scores, FILE_MODELS: mt}
    committed = commit_shard(store, STAGE_BLOCK, task.shard, task.stage_hash, task.digest, files)
    result.attempt_id, result.sweep_note = committed
    result.statuses["scored"] = sum(v is not None for v in s_logit)
    result.statuses["null"] = sum(v is None for v in s_logit)
    result.statuses["models"] = len(fitted)
    return result
