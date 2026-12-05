"""Nearest-neighbour engines over the centred SSCD descriptors, behind one interface (`Searcher`).

`search(queries, k)` returns, for each query node, the `k` most similar nodes of the search space by cosine (inner
product of centred unit vectors), best first, padded with score -inf and node -1 when the space is smaller. A query
that is itself in the space may occur among equal-score candidates; ties use the smallest relative path.

- `NumpyExact` and `TorchExact`: blocked matrix product with a running top-k, exact. Used only below
  `dedup.candidate_search.exact_below_occurrences`, where the n x n work is small; above it the stage never falls back
  to all pairs (R-032): it uses the approximate engine or refuses.
- `FaissIndex`: an approximate index from the `faiss` package (`index_factory` string, probes and training rows from the
  profile); the scores of the pairs it proposes are recomputed exactly afterwards, so only recall is approximate.
"""

from __future__ import annotations

import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

from curation import cancel, teardown
from curation.gpu_pass import devices as gpu_devices
from curation.gpu_pass.environment import set_cuda_device_order

from .centering import F32
from .corpus import Corpus
from .errors import DedupConfigError, DedupError
from .settings import DedupSettings

I64 = NDArray[np.int64]
NO_NODE = -1


class Searcher(Protocol):
    name: str

    def search(self, queries: I64, k: int) -> tuple[F32, I64]: ...


def _duplicate_canonicals(corpus: Corpus, nodes: I64, block_rows: int, ranks: I64) -> dict[int, int]:
    """Map duplicate nodes to their lowest-path member using exact centred-descriptor bytes."""
    groups: dict[tuple[str, tuple[int, ...], bytes], list[int]] = {}
    for lo in range(0, len(nodes), block_rows):
        part = nodes[lo : lo + block_rows]
        for node, vector in zip(part, corpus.centered(part), strict=True):
            identity = (vector.dtype.str, vector.shape, vector.tobytes())
            groups.setdefault(identity, []).append(int(node))
    return {
        node: canonical
        for group in groups.values()
        if len(group) > 1
        for canonical in [min(group, key=lambda n: ranks[n])]
        for node in group
    }


def _merge_topk(best_s: F32, best_i: I64, scores: F32, ids: I64, k: int, ranks: I64) -> tuple[F32, I64]:
    """Keep the `k` best of the running result and one new block of candidates (numpy)."""
    all_s = np.concatenate([best_s, scores], axis=1)
    all_i = np.concatenate([best_i, np.broadcast_to(ids, (scores.shape[0], ids.shape[0]))], axis=1)
    kk = min(k, all_s.shape[1])
    part = np.lexsort((ranks[all_i], -all_s), axis=1)[:, :kk]
    return np.take_along_axis(all_s, part, axis=1), np.take_along_axis(all_i, part, axis=1)


def _finish(best_s: F32, best_i: I64, k: int) -> tuple[F32, I64]:
    """Sort best first and pad to `k` columns."""
    order = np.argsort(-best_s, axis=1, kind="stable")
    s, i = np.take_along_axis(best_s, order, axis=1), np.take_along_axis(best_i, order, axis=1)
    if s.shape[1] < k:
        pad = k - s.shape[1]
        s = np.pad(s, ((0, 0), (0, pad)), constant_values=-np.inf)
        i = np.pad(i, ((0, 0), (0, pad)), constant_values=NO_NODE)
    i = np.where(np.isneginf(s), NO_NODE, i)
    return s.astype(np.float32), i.astype(np.int64)


class NumpyExact:
    name = "exact_numpy"

    def __init__(self, corpus: Corpus, space: I64, block_rows: int) -> None:
        self.corpus, self.space, self.block_rows = corpus, space, block_rows
        self.ranks = _path_ranks(corpus)

    def search(self, queries: I64, k: int) -> tuple[F32, I64]:
        q = self.corpus.centered(queries)
        best_s = np.zeros((len(queries), 0), dtype=np.float32)
        best_i = np.zeros((len(queries), 0), dtype=np.int64)
        duplicate = _duplicate_canonicals(self.corpus, self.space, self.block_rows, self.ranks)
        canonical_scores: dict[int, F32] = {}
        for lo in range(0, len(self.space), self.block_rows):
            nodes = self.space[lo : lo + self.block_rows]
            if any(duplicate.get(int(n)) == int(n) for n in nodes):
                scores = q @ self.corpus.centered(nodes).T
                canonical_scores.update(
                    {
                        int(n): scores[:, j].copy()
                        for j, n in enumerate(nodes)
                        if duplicate.get(int(n)) == int(n)
                    }
                )
        for lo in range(0, len(self.space), self.block_rows):
            nodes = self.space[lo : lo + self.block_rows]
            scores = q @ self.corpus.centered(nodes).T
            for j, node in enumerate(nodes):
                if int(node) in duplicate:
                    scores[:, j] = canonical_scores[duplicate[int(node)]]
            best_s, best_i = _merge_topk(best_s, best_i, scores, nodes, k, self.ranks)
        return _finish(best_s, best_i, k)


class TorchExact:
    """The same blocked product on a torch device (a CUDA GPU in production, `cpu` in tests); torch is imported here only."""

    def __init__(self, corpus: Corpus, space: I64, block_rows: int, device: str) -> None:
        import torch

        self.torch = torch
        self.corpus, self.space, self.block_rows, self.device = corpus, space, block_rows, device
        self.ranks = _path_ranks(corpus)
        self.name = f"exact_torch_{device.split(':')[0]}"

    def search(self, queries: I64, k: int) -> tuple[F32, I64]:
        torch = self.torch
        q = torch.from_numpy(self.corpus.centered(queries)).to(self.device)
        best_s = np.zeros((len(queries), 0), dtype=np.float32)
        best_i = np.zeros((len(queries), 0), dtype=np.int64)
        duplicate = _duplicate_canonicals(self.corpus, self.space, self.block_rows, self.ranks)
        canonical_scores: dict[int, F32] = {}
        for lo in range(0, len(self.space), self.block_rows):
            nodes = self.space[lo : lo + self.block_rows]
            if any(duplicate.get(int(n)) == int(n) for n in nodes):
                block = torch.from_numpy(self.corpus.centered(nodes)).to(self.device)
                scores = (q @ block.T).cpu().numpy()
                canonical_scores.update(
                    {
                        int(n): scores[:, j].copy()
                        for j, n in enumerate(nodes)
                        if duplicate.get(int(n)) == int(n)
                    }
                )
        for lo in range(0, len(self.space), self.block_rows):
            nodes = self.space[lo : lo + self.block_rows]
            block = torch.from_numpy(self.corpus.centered(nodes)).to(self.device)
            scores = (q @ block.T).cpu().numpy()
            for j, node in enumerate(nodes):
                if int(node) in duplicate:
                    scores[:, j] = canonical_scores[duplicate[int(node)]]
            best_s, best_i = _merge_topk(best_s, best_i, scores, nodes, k, self.ranks)
        return _finish(best_s, best_i, k)


class MultiTorchExact:
    """Distribute query rows over the selected devices, preserving their original order."""

    name = "exact_torch_cuda"

    def __init__(
        self, corpus: Corpus, space: I64, block_rows: int, devices: tuple[str, ...], timeout_s: float
    ) -> None:
        self.devices = devices
        self.timeout_s = timeout_s
        self._unusable = False
        self._engines = tuple(TorchExact(corpus, space, block_rows, device) for device in devices)

    def search(self, queries: I64, k: int) -> tuple[F32, I64]:
        if self._unusable:
            raise DedupError("dedup exact search engine cannot be reused after an unsettled worker")
        if not len(queries):
            return self._engines[0].search(queries, k)
        parts = np.array_split(queries, min(len(queries), len(self._engines)))
        pool = ThreadPoolExecutor(max_workers=len(parts))
        futures = []
        try:
            for engine, part in zip(self._engines, parts, strict=False):
                future = pool.submit(engine.search, part, k)
                futures.append(future)
                future.add_done_callback(teardown.wake)
            teardown.await_settled(
                "dedup",
                "exact search blocks",
                lambda: (
                    all(f.done() for f in futures)
                    or any(f.done() and f.exception(timeout=0) is not None for f in futures)
                ),
                lambda: cancel.stop_cutoff(self.timeout_s),
            )
            for future in futures:
                if future.done() and future.exception(timeout=0) is not None:
                    future.result(timeout=0)
            cancel.check("dedup exact search")
            results = [future.result(timeout=0) for future in futures]
        except BaseException as exc:
            pool.shutdown(wait=False, cancel_futures=True)
            entered = time.monotonic()
            try:
                teardown.await_settled(
                    "dedup",
                    "running exact search blocks",
                    lambda: all(f.done() for f in futures),
                    lambda: teardown.close_deadline(self.timeout_s, entered),
                )
            except teardown.OperationCutoff:
                self._unusable = True
                raise DedupError(
                    "dedup exact search workers did not settle; engine cannot be reused"
                ) from exc
            except cancel.Cancelled:
                self._unusable = True
                raise
            raise
        pool.shutdown(wait=False)
        return np.concatenate([r[0] for r in results]), np.concatenate([r[1] for r in results])


def _path_ranks(corpus: Corpus) -> I64:
    paths = corpus.raw.min_path if corpus.raw.min_path is not None else corpus.raw.first_path
    order = sorted(range(corpus.n), key=lambda i: (paths[i], corpus.content_ids[i]))
    ranks = np.empty(corpus.n, dtype=np.int64)
    ranks[order] = np.arange(corpus.n, dtype=np.int64)
    return ranks


# protocol-bound: faiss GPU inverted lists store 64-bit ids (`GpuClonerOptions.indicesOptions = INDICES_64_BIT`, v1.16.0, N156)
GPU_ID_BYTES = 8
GIB = 1 << 30


def estimate_gpu_index_bytes(n_vectors: int, code_size: int, devices: int, layout: str) -> int:
    """ESTIMATE (a lower bound) of the bytes the index holds on EACH device: the stored codes plus 64-bit ids, per vector.
    `replicate` puts every vector on every device; `shard` splits them evenly. Not counted: the coarse quantizer
    (`nlist x dim` floats) and the scratch memory the library reserves per device (512 MiB to 1.5 GiB by device size).
    Source: v1.16.0 `GpuClonerOptions.h` (float32 storage by default, 64-bit ids) and the wiki "Faiss on the GPU" (N156)."""
    rows = n_vectors if layout == "replicate" or devices < 2 else -(-n_vectors // devices)
    return rows * (code_size + GPU_ID_BYTES)


class FaissIndex:
    """An approximate index over the whole search space, built once per process (`index_factory`, trained on an evenly
    spaced sample of `train_rows` rows, filled block by block). On `compute: gpu` the filled CPU index is copied to the
    configured GPUs; every refusal that does not need the data (no GPU support, a bad device id, an index that does not
    fit `dedup.candidate_search.vram_reservation_gb`) happens before the first training or add. The one that cannot is a factory with no GPU
    implementation: only the clone knows, and it runs last (`DedupConfigError` naming the factory, review F4)."""

    def __init__(self, corpus: Corpus, space: I64, settings: DedupSettings) -> None:
        if settings.compute == "gpu":
            _ensure_cuda_order(settings)
        faiss = _import_faiss()
        self.corpus, self.space = corpus, space
        self.name = f"faiss:{settings.index_factory}"
        dim = settings.dim
        index = faiss.index_factory(dim, settings.index_factory, faiss.METRIC_INNER_PRODUCT)
        try:
            # on the CPU index: `GpuIndexIVF::copyFrom` copies `nprobe` from it (N156); the GPU-aware `GpuParameterSpace`
            # would be needed after the move, and it handles replicas but not shards
            faiss.ParameterSpace().set_index_parameter(index, "nprobe", settings.nprobe)
        except RuntimeError as exc:  # faiss 1.16: raised for an index with no `nprobe` (Flat, HNSW)
            raise DedupConfigError(
                f"dedup.candidate_search.index.factory {settings.index_factory!r} has no nprobe parameter, so "
                "index.nprobe would be ignored: use an IVF factory"
            ) from exc
        gpu_ids = self._gpu_plan(faiss, index, len(space), settings) if settings.compute == "gpu" else None
        if not index.is_trained:
            sample = space[
                np.unique(
                    np.linspace(0, len(space) - 1, min(settings.train_rows, len(space))).astype(np.int64)
                )
            ]
            index.train(corpus.centered(sample))
        for lo in range(0, len(space), settings.block_rows):
            index.add(corpus.centered(space[lo : lo + settings.block_rows]))
        self.gpu_resources: list[Any] = []
        if gpu_ids is not None:
            options = faiss.GpuMultipleClonerOptions()
            options.shard = settings.gpu_layout == "shard"
            try:
                self.gpu_resources = [faiss.StandardGpuResources() for _ in gpu_ids]
                for resource in self.gpu_resources:
                    resource.setTempMemory(int(settings.gpu_scratch_gb * GIB))
                index = faiss.index_cpu_to_gpu_multiple_py(
                    self.gpu_resources, index, co=options, gpus=gpu_ids
                )
            except RuntimeError as exc:
                # review F4: only the clone knows whether this factory has a GPU implementation (a probe clone of the
                # untrained index is unverified on the real library, N156), so this refusal comes after train and add
                raise DedupConfigError(
                    f"the GPU copy of the faiss index {settings.index_factory!r} failed after the corpus was trained "
                    f"and added ({exc}): the factory may have no GPU implementation (dedup.candidate_search.index."
                    "factory), or a device ran out of memory; use another factory or compute: cpu"
                ) from exc
        self.index: Any = index
        self.ranks = _path_ranks(corpus)

    @staticmethod
    def _gpu_plan(faiss: Any, index: Any, n_vectors: int, settings: DedupSettings) -> list[int]:
        """The device ids to use, or a refusal (no silent CPU fallback)."""
        _ensure_cuda_order(settings)
        required = ("index_cpu_to_gpu_multiple_py", "StandardGpuResources", "GpuMultipleClonerOptions")
        if any(not hasattr(faiss, name) for name in required) or not faiss.get_num_gpus():
            raise DedupConfigError(
                "dedup.candidate_search.compute is gpu but the installed faiss has no GPU support "
                "(faiss-cpu, or no visible device); install the GPU build (Linux x86_64 `faiss-gpu`, "
                "docs/dependencies-and-environments.md) or set compute to cpu (never a silent fallback)"
            )
        visible = faiss.get_num_gpus()
        physical, ids = _gpu_identity_map(settings, visible)
        bad = [p for p, i in zip(physical, ids, strict=True) if i < 0 or i >= visible]
        if bad:
            raise DedupConfigError(
                f"runtime.gpus {bad} are not visible to faiss (it sees {visible} device(s), ids 0..{visible - 1})"
            )
        _verify_cuda_uuids(settings, physical, ids)
        if (
            settings.gpu_layout is None
        ):  # the settings refuse this already; a hand-built object must not slip through
            raise DedupConfigError("dedup.candidate_search.index.gpu_layout is required when compute is gpu")
        need = estimate_gpu_index_bytes(
            n_vectors, faiss.extract_index_ivf(index).code_size, len(ids), settings.gpu_layout
        )
        need += int(settings.gpu_scratch_gb * GIB)
        if need > settings.vram_reservation_gb * GIB:
            raise DedupConfigError(
                f"the estimated GPU index ({need / GIB:.2f} GiB per device for {n_vectors} vectors, layout "
                f"{settings.gpu_layout}, {len(ids)} device(s); includes configured scratch but excludes the coarse quantizer) "
                f"exceeds dedup.candidate_search.vram_reservation_gb ({settings.vram_reservation_gb}): use shard with more GPUs, a compressed "
                "factory, or a larger budget"
            )
        return ids

    def search(self, queries: I64, k: int) -> tuple[F32, I64]:
        scores, ids = self.index.search(self.corpus.centered(queries), k)
        nodes = np.where(ids >= 0, self.space[np.maximum(ids, 0)], NO_NODE)
        ranks = self.ranks
        for row in range(len(nodes)):
            valid = np.flatnonzero(nodes[row] != NO_NODE)
            if not len(valid):
                continue
            candidates = nodes[row, valid]
            duplicate = _duplicate_canonicals(self.corpus, candidates, len(candidates), ranks)
            if not duplicate:
                continue
            canonical_pos = {int(nodes[row, j]): j for j in valid}
            for j in valid:
                node = int(nodes[row, j])
                if node in duplicate:
                    scores[row, j] = scores[row, canonical_pos[duplicate[node]]]
            order = np.lexsort((ranks[candidates], -scores[row, valid]))
            scores[row, valid] = scores[row, valid[order]]
            nodes[row, valid] = nodes[row, valid[order]]
        return scores.astype(np.float32), nodes.astype(np.int64)


def _import_faiss() -> Any:
    try:
        import faiss
    except ImportError as exc:
        raise DedupConfigError(
            "dedup.candidate_search.method is faiss but the package `faiss` is not installed (faiss-cpu in the CPU "
            "profile, faiss-gpu on Linux in the GPU profile); the corpus is above exact_below_occurrences, so the stage refuses instead of comparing all pairs"
        ) from exc
    return faiss


def make_exact_searcher(corpus: Corpus, space: I64, settings: DedupSettings) -> Searcher:
    """The exact blocked engine of the profile's compute and selected devices."""
    if settings.compute == "cpu":
        return NumpyExact(corpus, space, settings.block_rows)
    devices = _cuda_devices(settings)
    if len(devices) == 1:
        return TorchExact(corpus, space, settings.block_rows, devices[0])
    return MultiTorchExact(corpus, space, settings.block_rows, devices, settings.gpu_pass.teardown_timeout_s)


def is_approximate(n_descriptors: int, settings: DedupSettings) -> bool:
    """True when a corpus of this size is searched with the approximate index (never the all-pairs fallback)."""
    return n_descriptors >= settings.exact_below_occurrences


def make_searcher(corpus: Corpus, space: I64, settings: DedupSettings) -> Searcher:
    """The exact engine below `exact_below_occurrences` descriptors, the approximate one at or above it."""
    if not is_approximate(len(space), settings):
        return make_exact_searcher(corpus, space, settings)
    return FaissIndex(corpus, space, settings)


def _ensure_cuda_order(settings: DedupSettings) -> None:
    try:
        _gpu_identity_map(settings, 0)
        set_cuda_device_order()
    except RuntimeError as exc:
        raise DedupConfigError(str(exc)) from exc


def _gpu_identity_map(settings: DedupSettings, visible: int) -> tuple[list[int], list[int]]:
    """Map configured physical indices to CUDA ordinals under the inherited mask."""
    selected = getattr(settings, "gpus", None)
    mask = os.environ.get("CUDA_VISIBLE_DEVICES")
    if mask is None:
        physical = list(selected) if selected is not None else list(range(visible))
        return physical, physical.copy()
    tokens = mask.split(",")
    if any(token.lower().startswith(("gpu-", "mig-")) for token in tokens):
        raise DedupConfigError("CUDA_VISIBLE_DEVICES UUID-form masks are unsupported")
    if selected is None:
        raise DedupConfigError("CUDA_VISIBLE_DEVICES requires explicit runtime.gpus")
    expected = [str(gpu) for gpu in selected]
    if len(set(tokens)) != len(tokens):
        raise DedupConfigError("CUDA_VISIBLE_DEVICES contains duplicate devices")
    if set(tokens) != set(expected):
        raise DedupConfigError(
            "CUDA_VISIBLE_DEVICES disagrees with runtime.gpus; restart with a matching mask"
        )
    return list(selected), [tokens.index(gpu) for gpu in expected]


def _normalized_gpu_uuid(value: str) -> str:
    identity = value.lower()
    if identity.startswith("mig-"):
        raise ValueError("MIG GPU identities are not supported by this stage")
    return identity.removeprefix("gpu-")


def _verify_cuda_uuids(settings: DedupSettings, physical: list[int], ordinals: list[int]) -> None:
    """Check the driver mapping against the physical IDs used by the VRAM guard."""
    try:
        import torch

        executable = shutil.which("nvidia-smi")
        if executable is None:
            raise RuntimeError("nvidia-smi is unavailable")
        gpu = settings.gpu_pass
        output = gpu_devices._run(
            [executable, "--query-gpu=index,uuid", "--format=csv,noheader,nounits"],
            gpu.vram_check.query_timeout_s,
            teardown_s=gpu.teardown_timeout_s,
        )
        found: dict[int, str] = {}
        for row in output.splitlines():
            if not row.strip():
                continue
            parts = [part.strip() for part in row.split(",")]
            if len(parts) != 2:
                raise ValueError(f"nvidia-smi identity row has {len(parts)} fields, expected 2")
            index, uuid = parts
            key = int(index)
            if key in found or not uuid:
                raise ValueError("duplicate or empty GPU identity")
            found[key] = _normalized_gpu_uuid(uuid)
        for physical_id, ordinal in zip(physical, ordinals, strict=True):
            actual = str(torch.cuda.get_device_properties(ordinal).uuid)
            if physical_id not in found or _normalized_gpu_uuid(actual) != found[physical_id]:
                raise RuntimeError(f"CUDA device {ordinal} UUID does not match runtime.gpus {physical_id}")
    except (ImportError, OSError, RuntimeError, ValueError, AttributeError) as exc:
        raise DedupConfigError(f"GPU identity verification failed: {exc}") from exc


def _cuda_devices(settings: DedupSettings) -> tuple[str, ...]:
    _ensure_cuda_order(settings)
    try:
        import torch
    except ImportError as exc:
        raise DedupConfigError("dedup.candidate_search.compute is gpu but torch is not installed") from exc
    if not torch.cuda.is_available():
        raise DedupConfigError(
            "dedup.candidate_search.compute is gpu but no CUDA device is available (set compute to cpu "
            "explicitly if that is what you want; there is no silent fallback)"
        )
    visible = torch.cuda.device_count()
    physical, ids = _gpu_identity_map(settings, visible)
    if not ids or any(i < 0 or i >= visible for i in ids):
        raise DedupConfigError(f"exact GPU search requires visible runtime.gpus devices: {physical}")
    _verify_cuda_uuids(settings, physical, ids)
    return tuple(f"cuda:{gpu}" for gpu in ids)
