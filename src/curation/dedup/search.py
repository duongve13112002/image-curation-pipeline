"""Nearest-neighbour engines over the centred SSCD descriptors, behind one interface (`Searcher`).

`search(queries, k)` returns, for each query node, the `k` most similar nodes of the search space by cosine (inner
product of centred unit vectors), best first, padded with score -inf and node -1 when the space is smaller. A query
that is itself in the space finds itself first; the caller removes it.

- `NumpyExact` and `TorchExact`: blocked matrix product with a running top-k, exact. Used only below
  `dedup.candidate_search.exact_below_occurrences`, where the n x n work is small; above it the stage never falls back
  to all pairs (R-032): it uses the approximate engine or refuses.
- `FaissIndex`: an approximate index from the `faiss` package (`index_factory` string, probes and training rows from the
  profile); the scores of the pairs it proposes are recomputed exactly afterwards, so only recall is approximate.
"""

from __future__ import annotations

from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

from .centering import F32
from .corpus import Corpus
from .errors import DedupConfigError
from .settings import DedupSettings

I64 = NDArray[np.int64]
NO_NODE = -1


class Searcher(Protocol):
    name: str

    def search(self, queries: I64, k: int) -> tuple[F32, I64]: ...


def _merge_topk(best_s: F32, best_i: I64, scores: F32, ids: I64, k: int) -> tuple[F32, I64]:
    """Keep the `k` best of the running result and one new block of candidates (numpy)."""
    all_s = np.concatenate([best_s, scores], axis=1)
    all_i = np.concatenate([best_i, np.broadcast_to(ids, (scores.shape[0], ids.shape[0]))], axis=1)
    kk = min(k, all_s.shape[1])
    part = np.argpartition(-all_s, kk - 1, axis=1)[:, :kk]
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

    def search(self, queries: I64, k: int) -> tuple[F32, I64]:
        q = self.corpus.centered(queries)
        best_s = np.zeros((len(queries), 0), dtype=np.float32)
        best_i = np.zeros((len(queries), 0), dtype=np.int64)
        for lo in range(0, len(self.space), self.block_rows):
            nodes = self.space[lo : lo + self.block_rows]
            scores = q @ self.corpus.centered(nodes).T
            best_s, best_i = _merge_topk(best_s, best_i, scores, nodes, k)
        return _finish(best_s, best_i, k)


class TorchExact:
    """The same blocked product on a torch device (a CUDA GPU in production, `cpu` in tests); torch is imported here only."""

    def __init__(self, corpus: Corpus, space: I64, block_rows: int, device: str) -> None:
        import torch

        self.torch = torch
        self.corpus, self.space, self.block_rows, self.device = corpus, space, block_rows, device
        self.name = f"exact_torch_{device.split(':')[0]}"

    def search(self, queries: I64, k: int) -> tuple[F32, I64]:
        torch = self.torch
        q = torch.from_numpy(self.corpus.centered(queries)).to(self.device)
        best_s = torch.empty((len(queries), 0), dtype=torch.float32, device=self.device)
        best_i = torch.empty((len(queries), 0), dtype=torch.int64, device=self.device)
        for lo in range(0, len(self.space), self.block_rows):
            nodes = self.space[lo : lo + self.block_rows]
            block = torch.from_numpy(self.corpus.centered(nodes)).to(self.device)
            scores = q @ block.T
            ids = torch.from_numpy(nodes).to(self.device).expand(len(queries), -1)
            all_s, all_i = torch.cat([best_s, scores], dim=1), torch.cat([best_i, ids], dim=1)
            best_s, pos = torch.topk(all_s, min(k, all_s.shape[1]), dim=1)
            best_i = torch.gather(all_i, 1, pos)
        return _finish(best_s.cpu().numpy(), best_i.cpu().numpy(), k)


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
    fit `runtime.vram_budget_gb`) happens before the first training or add. The one that cannot is a factory with no GPU
    implementation: only the clone knows, and it runs last (`DedupConfigError` naming the factory, review F4)."""

    def __init__(self, corpus: Corpus, space: I64, settings: DedupSettings) -> None:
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
        if gpu_ids is not None:
            options = faiss.GpuMultipleClonerOptions()
            options.shard = settings.gpu_layout == "shard"
            try:
                index = faiss.index_cpu_to_gpus_list(index, co=options, gpus=gpu_ids)
            except RuntimeError as exc:
                # review F4: only the clone knows whether this factory has a GPU implementation (a probe clone of the
                # untrained index is unverified on the real library, N156), so this refusal comes after train and add
                raise DedupConfigError(
                    f"the GPU copy of the faiss index {settings.index_factory!r} failed after the corpus was trained "
                    f"and added ({exc}): the factory may have no GPU implementation (dedup.candidate_search.index."
                    "factory), or a device ran out of memory; use another factory or compute: cpu"
                ) from exc
        self.index: Any = index

    @staticmethod
    def _gpu_plan(faiss: Any, index: Any, n_vectors: int, settings: DedupSettings) -> list[int]:
        """The device ids to use, or a refusal (no silent CPU fallback)."""
        if not hasattr(faiss, "index_cpu_to_gpus_list") or not faiss.get_num_gpus():
            raise DedupConfigError(
                "dedup.candidate_search.compute is gpu but the installed faiss has no GPU support "
                "(faiss-cpu, or no visible device); install the GPU build (Linux x86_64 `faiss-gpu`, "
                "docs/dependencies-and-environments.md) or set compute to cpu (never a silent fallback)"
            )
        visible = faiss.get_num_gpus()
        ids = list(settings.gpus) if settings.gpus is not None else list(range(visible))
        bad = [i for i in ids if i >= visible]
        if bad:
            raise DedupConfigError(
                f"runtime.gpus {bad} are not visible to faiss (it sees {visible} device(s), ids 0..{visible - 1})"
            )
        if (
            settings.gpu_layout is None
        ):  # the settings refuse this already; a hand-built object must not slip through
            raise DedupConfigError("dedup.candidate_search.index.gpu_layout is required when compute is gpu")
        need = estimate_gpu_index_bytes(
            n_vectors, faiss.extract_index_ivf(index).code_size, len(ids), settings.gpu_layout
        )
        if need > settings.vram_budget_gb * GIB:
            raise DedupConfigError(
                f"the estimated GPU index ({need / GIB:.2f} GiB per device for {n_vectors} vectors, layout "
                f"{settings.gpu_layout}, {len(ids)} device(s); an estimate that excludes the library's scratch memory) "
                f"exceeds runtime.vram_budget_gb ({settings.vram_budget_gb}): use shard with more GPUs, a compressed "
                "factory, or a larger budget"
            )
        return ids

    def search(self, queries: I64, k: int) -> tuple[F32, I64]:
        scores, ids = self.index.search(self.corpus.centered(queries), k)
        nodes = np.where(ids >= 0, self.space[np.maximum(ids, 0)], NO_NODE)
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
    """The exact blocked engine of the profile's compute (numpy on `cpu`, torch on the first configured GPU)."""
    if settings.compute == "cpu":
        return NumpyExact(corpus, space, settings.block_rows)
    return TorchExact(corpus, space, settings.block_rows, _cuda_device(settings))


def is_approximate(n_descriptors: int, settings: DedupSettings) -> bool:
    """True when a corpus of this size is searched with the approximate index (never the all-pairs fallback)."""
    return n_descriptors >= settings.exact_below_occurrences


def make_searcher(corpus: Corpus, space: I64, settings: DedupSettings) -> Searcher:
    """The exact engine below `exact_below_occurrences` descriptors, the approximate one at or above it."""
    if not is_approximate(len(space), settings):
        return make_exact_searcher(corpus, space, settings)
    return FaissIndex(corpus, space, settings)


def _cuda_device(settings: DedupSettings) -> str:
    try:
        import torch
    except ImportError as exc:
        raise DedupConfigError("dedup.candidate_search.compute is gpu but torch is not installed") from exc
    if not torch.cuda.is_available():
        raise DedupConfigError(
            "dedup.candidate_search.compute is gpu but no CUDA device is available (set compute to cpu "
            "explicitly if that is what you want; there is no silent fallback)"
        )
    gpu = settings.gpus[0] if settings.gpus else 0
    return f"cuda:{gpu}"
