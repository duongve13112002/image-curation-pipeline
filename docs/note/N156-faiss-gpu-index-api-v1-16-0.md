# N156 The faiss 1.16.0 GPU index API that S4 relies on (read from the library sources)

- **Source:** `https://raw.githubusercontent.com/facebookresearch/faiss/v1.16.0/` files `faiss/python/gpu_wrappers.py`, `faiss/gpu/GpuClonerOptions.h`, `faiss/gpu/GpuIndexIVF.cu`, `faiss/gpu/GpuAutoTune.cpp`, `faiss/gpu/utils/DeviceDefs.cuh`; the wiki page `https://github.com/facebookresearch/faiss/wiki/Faiss-on-the-GPU` (raw markdown); read on 2026-11-12. The installed build is `faiss-cpu` 1.16.0, which has no GPU code, so none of the GPU behaviour below was run
- **Class:** source-verified (the tag's source files and the wiki, read raw; not executed); the last row is an experiment on the installed CPU build
- **Verified by:** the T-011b implementer; tests use a labelled fake `faiss` (`tests/dedup/test_t011b_faiss_gpu.py`) and prove only the order and arguments of the calls
- **Checked:** 2026-11-12
- **Used in:** `src/curation/dedup/search.py` (`FaissIndex`), `src/curation/profile/rules.py` (`dedup_search_limits`)

## Rows

| # | Statement | Where S4 relies on it |
| --- | --- | --- |
| 1 | `index_cpu_to_gpus_list(index, co=None, gpus=None, ngpu=-1)`: `gpus` is a list of device ids; with `gpus=None` and `ngpu=-1` it uses `range(get_num_gpus())`; it builds one `StandardGpuResources` per id and calls `index_cpu_to_gpu_multiple_py(res, index, co, gpus)` (`gpu_wrappers.py`, v1.16.0) | the profile's `runtime.gpus` list is passed as `gpus`; `auto` becomes `range(get_num_gpus())` in S4 itself so the refusal of an unknown id is ours |
| 2 | `GpuMultipleClonerOptions.shard` defaults to `false`: "Whether to shard the index across GPUs, versus replication across GPUs" (`GpuClonerOptions.h`); the wiki: by default an `IndexReplicas` is built, `shard = true` builds an `IndexShards`. `common_ivf_quantizer` is a separate option, left at its default | `index.gpu_layout` (`replicate` or `shard`) sets `shard` explicitly; there is no hidden default |
| 3 | `GpuClonerOptions` defaults: `indicesOptions = INDICES_64_BIT` (8-byte ids on the GPU), `useFloat16 = false` (float32 storage for `GpuIndexIVFFlat`), `useFloat16CoarseQuantizer = false` (`GpuClonerOptions.h`) | the VRAM estimate: `n x (code_size + 8)` bytes per device |
| 4 | `GpuIndexIVF::copyFrom(const IndexIVF*)` runs `validateNProbe(index->nprobe, ...)` and then `nprobe = index->nprobe` (`GpuIndexIVF.cu`): the GPU index takes `nprobe` from the CPU index it is cloned from (`validateNProbe` is called on it; its body was not read, so where exactly the 2048 limit is enforced is taken from row 6, not from here) | `nprobe` is set on the CPU index before the clone |
| 5 | `GpuParameterSpace::set_index_parameter` sets `nprobe` for an `IndexReplicas` (per replica) and for a `GpuIndexIVF`; it has no `IndexShards` branch and otherwise falls through to the base `ParameterSpace::set_index_parameter`, which was not read (`GpuAutoTune.cpp`); a plain `ParameterSpace` on a GPU index is not documented | why `nprobe` is not set after the move (a choice that avoids the open question, not a proven necessity) |
| 6 | "`k` and `nprobe` must be <= 2048 for all indices"; `GPU_MAX_SELECTION_K` is 2048 for CUDA 9.2 and newer (1024 only for older toolkits) (wiki; `DeviceDefs.cuh`) | profile rule `dedup_search_limits`: `k + 1` and `nprobe` at most 2048 on `compute: gpu` (safety-bound) |
| 7 | `StandardGpuResources` reserves temporary memory by default: 512 MiB (GPUs of 4 GiB or less), 1024 MiB (8 GiB or less), at most 1536 MiB otherwise (wiki) | not counted in the estimate, which is therefore a lower bound; stated in the refusal message |
| 8 | On the installed `faiss-cpu` 1.16.0 (Windows, Python 3.12): `faiss.index_cpu_to_gpus_list` exists as a name, `faiss.get_num_gpus()` returns 0 and `faiss.GpuMultipleClonerOptions` does not exist; `ParameterSpace().set_index_parameter(index, "nprobe", v)` works on an untrained `IVF4,Flat`, `IVF4,SQ8`, `IVF4,PQ2` and `PCA4,IVF4,Flat` index and raises `RuntimeError` for `Flat` and `HNSW8`; `faiss.extract_index_ivf(index).code_size` is 32, 8, 2 and 16 bytes for the four IVF factories at dimension 8 and raises `RuntimeError` for `Flat` and `HNSW8` | the refusal tests `get_num_gpus()`, not `hasattr`; the estimate reads `code_size` from the untrained index, before any train or add |

## The VRAM estimate (an estimate, labelled so everywhere)

Per device: `rows x (code_size + 8)` bytes, `rows = n` for `replicate` and `ceil(n / devices)` for `shard`, with `code_size` read from the index the factory built (row 8). It excludes the coarse quantizer (`nlist x dim` floats) and the library's scratch memory (row 7), so the real need is higher. It is compared with `runtime.vram_budget_gb` (GiB) per device. The value is a lower bound, never a measurement: the first Linux GPU run should record the measured VRAM beside it (run guide in `docs/dependencies-and-environments.md`).

## Not verified

Every GPU behaviour: that the clone succeeds, that `nprobe` survives it, that results of `shard` equal those of `replicate` on an approximate index, and the measured VRAM. `not_run`: no GPU build exists for Windows (N155) and CI has no GPU.
