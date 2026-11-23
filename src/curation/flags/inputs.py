"""The tables S5 and the representative stage read, as plain arrays, and the readers that fill them from storage.

`Inputs` is what the stages compute on (no storage); `StorageFlagInputs` produces it through the decode-pass index and
the GPU-pass reader, so a stale or half-finished earlier stage is refused instead of read (R-031). A different
`InputProvider` may feed the stages from memory in a test. S5 reads only stored tables: features, files, scores and the
S4 tables (`clusters`, `dup_edges`); it never decodes an image and never calls a model (R-002)."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Any, Protocol, TypeVar

import numpy as np
from numpy.typing import NDArray

from curation.decode import IndexStale
from curation.decode.index import index_digest, read_index
from curation.decode.shard import STAGE as DECODE_STAGE
from curation.dedup.errors import DedupError
from curation.dedup.tables import CLUSTERS_FILE, CLUSTERS_STAGE, EDGES_FILE, KIND_POSSIBLE
from curation.gpu_pass.errors import GpuPassError, GpuPassInputError, GpuPassStale
from curation.gpu_pass.plan import STAGE as GPU_STAGE
from curation.gpu_pass.plan import plan_jobs
from curation.gpu_pass.reader import check_current
from curation.gpu_pass.tables import SCORES_FILE
from curation.storage import ShardState, Storage, StorageError, shard_id_for
from curation.storage.pool import BoundedPool, Unsettled

from .errors import FlagsInputError
from .settings import FlagsSettings
from .tables import ALL_SHARD

F64 = NDArray[np.float64]
I64 = NDArray[np.int64]
B8 = NDArray[np.bool_]
T = TypeVar("T")
S4Check = Callable[[], ShardState]  # the pinned S4 clusters state when S4 is current, else an error


@dataclass
class ScoreColumn:
    """One signal of `scores`: a value per image that has one (the first row read wins for a repeated content id)."""

    node: I64
    value: F64
    extra: list[str | None]
    model_id: str


@dataclass
class ClusterData:
    cluster_id: list[str]  # per node
    edge_a: I64
    edge_b: I64
    edge_possible: B8  # `kind == possible`
    phash_dist: F64  # nan where the edge carries none
    sscd_cos: F64  # nan where one end has no descriptor


@dataclass
class Inputs:
    content_ids: list[str]  # one node per distinct content id, in features order
    width: I64  # -1 where unknown
    height: I64
    size_bytes: I64
    blur_lap: F64  # nan where unknown
    bytes_per_pixel: F64
    aspect: F64
    below_min_side: B8
    zero_variance: B8
    ai_meta: list[tuple[str, ...]]
    scores: dict[str, ScoreColumn]
    occ_source: list[str]  # one entry per file that has a content id
    occ_path: list[str]
    occ_node: I64
    occ_status: list[str]
    clusters: ClusterData | None  # None while S4's clusters phase has not committed


class InputProvider(Protocol):
    def digest(self) -> str:
        """Hash of the manifests of the shard outputs the inputs are read from (cheap: no table is read)."""
        ...

    def clusters_attempt(self) -> str | None:
        """The attempt id of the committed S4 `clusters` state, or None while that phase has not committed."""
        ...

    def load(self) -> Inputs: ...


def _put(h: Any, part: str) -> None:
    raw = part.encode("utf-8", errors="surrogatepass")
    h.update(len(raw).to_bytes(8, "big"))
    h.update(raw)


# (source id, decode index digest, per S2 shard: shard id, input digest, attempt id, stage hash)
SourceParts = tuple[str, str, Sequence[tuple[str, str, str, str]]]


def inputs_digest(sources: Sequence[SourceParts], clusters_attempt: str | None) -> str:
    """The digest of the stored inputs of S5: every source's decode index and S2 shard states, then the S4 clusters
    attempt. One recipe for the eager reader (states read as it goes) and the lazy chain (pinned states)."""
    h = hashlib.sha256()
    _put(h, "flags.inputs.v1")
    for source, decode, shards in sources:
        _put(h, source)
        _put(h, decode)
        for shard in shards:
            for part in shard:
                _put(h, part)
    _put(h, "no clusters" if clusters_attempt is None else clusters_attempt)
    return "sha256:" + h.hexdigest()


def _file(state: ShardState, name: str) -> str | None:
    return next((f.key for f in state.files if f.key.rpartition("/")[2] == name), None)


def _pooled(store: Storage, workers: int, fn: Callable[[Any], T], items: Sequence[Any]) -> list[T]:
    pool = BoundedPool(
        workers,
        "flags-input",
        map_timeout_s=store.settings.map_timeout_s,
        teardown_timeout_s=store.settings.teardown_timeout_s,
        writer_gate=store.read_pool.writer_gate,
    )
    try:

        def load(item: Any) -> T:
            with store.lease():
                return fn(item)

        return pool.map(load, items, preserve=(FlagsInputError,))
    except Unsettled:
        raise
    except StorageError as exc:
        failure = FlagsInputError(str(exc))
        for note in getattr(exc, "__notes__", ()):
            failure.add_note(note)
        raise failure from None
    finally:
        pool.fence(time.monotonic())  # map owns the last observation; cleanup cannot replenish its clock


class StorageFlagInputs:
    """Reads stage inputs and pins one S4 state for the lifetime of this reader."""

    def __init__(self, store: Storage, settings: FlagsSettings, *, s4: S4Check | None = None) -> None:
        self.store, self.settings = store, settings
        self._s4 = s4

    # ---- freshness ------------------------------------------------------------------------------------------
    def _read_clusters_state(self) -> ShardState | None:
        try:
            return self.store.read_state(CLUSTERS_STAGE, shard_id_for(CLUSTERS_STAGE, ALL_SHARD))
        except Exception as exc:  # an unreadable state file is a stale input, not a crash of the stage
            raise FlagsInputError(f"{CLUSTERS_STAGE} state: {exc}; run S4 again") from exc

    @cached_property
    def _checked_clusters(self) -> ShardState | None:
        # Both eager phases share this reader. Check the S4 chain once and use the same state for both.
        if self._read_clusters_state() is None:
            return None
        if self._s4 is None:
            raise FlagsInputError("committed S4 clusters require the S4 currency check")
        try:
            return self._s4()
        except (DedupError, GpuPassError, IndexStale, LookupError, StorageError) as exc:
            raise FlagsInputError(f"S4 clusters are not current: {exc}; run S4 again") from exc

    def clusters_state(self) -> ShardState | None:
        checked = self._checked_clusters
        if self._read_clusters_state() != checked:
            raise FlagsInputError("S4 clusters changed while S5 was reading them; run S5 again")
        return checked

    def clusters_attempt(self) -> str | None:
        state = self.clusters_state()
        return None if state is None else state.attempt_id

    def digest(self) -> str:
        s = self.settings
        sources: list[SourceParts] = []
        for source in s.source_ids:
            try:
                check_current(self.store, s.gpu_pass, source)
                jobs = plan_jobs(self.store, s.gpu_pass, [source])
                decode = index_digest(read_index(self.store, source))
            except (GpuPassStale, GpuPassInputError, IndexStale, LookupError) as exc:
                raise FlagsInputError(f"source {source!r}: {exc}; run the earlier stage first") from exc
            shards: list[tuple[str, str, str, str]] = []
            for job in jobs:
                state = self.store.read_state(GPU_STAGE, job.shard_id)
                if state is None:
                    raise FlagsInputError(f"source {source!r}: shard {job.shard_id} has no GPU-pass state")
                shards.append((job.shard_id, job.input_digest, state.attempt_id, state.stage_hash))
            sources.append((source, decode, shards))
        clusters = self.clusters_state()
        return inputs_digest(sources, None if clusters is None else clusters.attempt_id)

    # ---- tables ---------------------------------------------------------------------------------------------
    def _decode_tables(self, source: str, name: str) -> list[Any]:
        try:
            entries = read_index(self.store, source)
        except (LookupError, IndexStale) as exc:
            raise FlagsInputError(f"source {source!r}: {exc}; run the earlier stage first") from exc

        def one(entry: Any) -> Any:
            state = self.store.read_state(DECODE_STAGE, entry.shard_id)
            if state is None or state.attempt_id != entry.attempt_id:
                raise FlagsInputError(
                    f"source {source!r}: shard {entry.shard_id} is not the attempt the index lists; "
                    "run the earlier stage first"
                )
            key = _file(state, f"{name}.parquet")
            if key is None:
                raise FlagsInputError(f"source {source!r}: shard {entry.shard_id} lists no {name}.parquet")
            return self.store.read_table(state, key)

        return _pooled(self.store, self.settings.workers, one, entries)

    def _score_tables(self, source: str) -> list[Any]:
        s = self.settings
        try:
            check_current(self.store, s.gpu_pass, source)
            jobs = plan_jobs(self.store, s.gpu_pass, [source])
        except (GpuPassStale, GpuPassInputError, IndexStale) as exc:
            raise FlagsInputError(f"source {source!r}: {exc}; run the earlier stage first") from exc

        def one(job: Any) -> Any:
            state = self.store.read_state(GPU_STAGE, job.shard_id)
            key = None if state is None else _file(state, SCORES_FILE)
            if state is None or key is None:
                raise FlagsInputError(f"source {source!r}: shard {job.shard_id} has no {SCORES_FILE}")
            return self.store.read_table(state, key)

        return _pooled(self.store, s.workers, one, jobs)

    def load(self) -> Inputs:
        s = self.settings
        node_of: dict[str, int] = {}
        ids: list[str] = []
        blur: list[float] = []
        bpp: list[float] = []
        aspect: list[float] = []
        below: list[bool] = []
        zero: list[bool] = []
        meta: list[tuple[str, ...]] = []
        for source in s.source_ids:
            for table in self._decode_tables(source, "features"):
                cols = {n: table.column(n).to_pylist() for n in table.column_names}
                for i, cid in enumerate(cols["content_id"]):
                    if (
                        cid in node_of
                    ):  # the same bytes in two shards or sources: one node, the first row wins
                        continue
                    node_of[cid] = len(ids)
                    ids.append(cid)
                    blur.append(_num(cols["blur_lap"][i]))
                    bpp.append(_num(cols["bytes_per_pixel"][i]))
                    aspect.append(_num(cols["aspect"][i]))
                    below.append(bool(cols["below_min_side"][i]))
                    zero.append(bool(cols["zero_variance"][i]))
                    meta.append(tuple(cols["ai_meta_source"][i] or ()))
        n = len(ids)
        width = np.full(n, -1, dtype=np.int64)
        height = np.full(n, -1, dtype=np.int64)
        size = np.full(n, -1, dtype=np.int64)
        seen = np.zeros(n, dtype=bool)
        occ_source: list[str] = []
        occ_path: list[str] = []
        occ_node: list[int] = []
        occ_status: list[str] = []
        for source in s.source_ids:
            for table in self._decode_tables(source, "files"):
                cols = {k: table.column(k).to_pylist() for k in table.column_names}
                for i, cid in enumerate(cols["content_id"]):
                    node = node_of.get(cid) if cid is not None else None
                    if node is None:  # a file without pixels (non-image, corrupt): not an image of this stage
                        continue
                    occ_source.append(cols["source_id"][i])
                    occ_path.append(cols["relative_path"][i])
                    occ_node.append(node)
                    occ_status.append(cols["status"][i])
                    if not seen[node]:  # identical bytes: width, height and size are the same for every file
                        seen[node] = True
                        width[node] = -1 if cols["width"][i] is None else cols["width"][i]
                        height[node] = -1 if cols["height"][i] is None else cols["height"][i]
                        size[node] = -1 if cols["size_bytes"][i] is None else cols["size_bytes"][i]
        return Inputs(
            content_ids=ids,
            width=width,
            height=height,
            size_bytes=size,
            blur_lap=np.asarray(blur, dtype=np.float64),
            bytes_per_pixel=np.asarray(bpp, dtype=np.float64),
            aspect=np.asarray(aspect, dtype=np.float64),
            below_min_side=np.asarray(below, dtype=bool),
            zero_variance=np.asarray(zero, dtype=bool),
            ai_meta=meta,
            scores=self._scores(node_of),
            occ_source=occ_source,
            occ_path=occ_path,
            occ_node=np.asarray(occ_node, dtype=np.int64),
            occ_status=occ_status,
            clusters=self._clusters(node_of, ids),
        )

    def _scores(self, node_of: dict[str, int]) -> dict[str, ScoreColumn]:
        nodes: dict[str, list[int]] = {}
        values: dict[str, list[float]] = {}
        extras: dict[str, list[str | None]] = {}
        models: dict[str, str] = {}
        taken: dict[str, set[int]] = {}
        for source in self.settings.source_ids:
            for table in self._score_tables(source):
                cols = {k: table.column(k).to_pylist() for k in table.column_names}
                for i, cid in enumerate(cols["content_id"]):
                    node = node_of.get(cid)
                    if node is None:
                        raise FlagsInputError(f"a score of {cid} has no features row (inconsistent inputs)")
                    signal, model = cols["signal"][i], cols["model_id"][i]
                    if models.setdefault(signal, model) != model:
                        raise FlagsInputError(
                            f"signal {signal!r} was written by two models ({models[signal]}, {model}); "
                            "run S2 again so the tables come from one model"
                        )
                    if node in taken.setdefault(signal, set()):
                        continue
                    taken[signal].add(node)
                    nodes.setdefault(signal, []).append(node)
                    values.setdefault(signal, []).append(float(cols["value"][i]))
                    extras.setdefault(signal, []).append(cols["extra"][i])
        return {
            sig: ScoreColumn(
                np.asarray(nodes[sig], dtype=np.int64),
                np.asarray(values[sig], dtype=np.float64),
                extras[sig],
                models[sig],
            )
            for sig in sorted(nodes)
        }

    def _clusters(self, node_of: dict[str, int], ids: list[str]) -> ClusterData | None:
        state = self.clusters_state()
        if state is None:
            return None
        ckey, ekey = _file(state, CLUSTERS_FILE), _file(state, EDGES_FILE)
        if ckey is None or ekey is None:
            raise FlagsInputError(f"{CLUSTERS_STAGE} lists no {CLUSTERS_FILE} or {EDGES_FILE}; run S4 again")
        clusters = self.store.read_table(state, ckey)
        edges = self.store.read_table(state, ekey)
        cid_col = clusters.column("content_id").to_pylist()
        if set(cid_col) != set(node_of):
            raise FlagsInputError(
                f"the S4 clusters cover {len(set(cid_col))} images, the decode tables hold {len(node_of)}; "
                "run S4 again on the current tables"
            )
        cluster_id = [""] * len(ids)
        for cid, cluster in zip(cid_col, clusters.column("cluster_id").to_pylist(), strict=True):
            cluster_id[node_of[cid]] = cluster
        try:
            a = np.asarray([node_of[c] for c in edges.column("a").to_pylist()], dtype=np.int64)
            b = np.asarray([node_of[c] for c in edges.column("b").to_pylist()], dtype=np.int64)
        except KeyError as exc:
            raise FlagsInputError(
                f"an S4 edge names {exc.args[0]}, which has no features row; run S4 again"
            ) from exc
        return ClusterData(
            cluster_id=cluster_id,
            edge_a=a,
            edge_b=b,
            edge_possible=np.asarray(
                [k == KIND_POSSIBLE for k in edges.column("kind").to_pylist()], dtype=bool
            ),
            phash_dist=np.asarray(
                [_num(v) for v in edges.column("phash_dist").to_pylist()], dtype=np.float64
            ),
            sscd_cos=np.asarray([_num(v) for v in edges.column("sscd_cos").to_pylist()], dtype=np.float64),
        )


def _num(value: Any) -> float:
    return float("nan") if value is None else float(value)
