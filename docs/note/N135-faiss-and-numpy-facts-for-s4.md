# N135 What the installed faiss-cpu 1.16.0, numpy 2.4.6 and torch 2.14.0 do, as S4 uses them

- **Source:** probes run by the T-011 implementer in the project `.venv` (Windows, Python 3.12) on 2026-11-12; scripts were scratch files under `.tmp/T-011/build/` (removed after the task), so the statements below are the record
- **Class:** experiment (every row is a measured behaviour of the installed version, nothing from documentation or memory)
- **Verified by:** the T-011 implementer; rows 2 to 5 are exercised by tests in `tests/dedup/test_engines.py` and `tests/dedup/test_mih.py` (row 4 by the refusal of a factory without `nprobe`, row 5 by the brute-force comparison); rows 1 and 6 and the padding in row 3 are probe results only, with no test pinning them
- **Checked:** 2026-11-12
- **Used in:** S4 (`src/curation/dedup/search.py`, `mih.py`), `requirements-cpu.txt`, `docs/dependencies-and-environments.md`

## Rows

| # | Statement (installed version) | Where S4 relies on it |
| --- | --- | --- |
| 1 | `faiss-cpu` 1.16.0 installs from a `win_amd64` wheel on Python 3.12; its licence field is MIT and it requires `numpy` and `packaging` | `requirements-cpu.txt` |
| 2 | The CPU build reports `faiss.get_num_gpus() == 0`; the GPU index functions are not usable there | `FaissIndex` refuses a GPU request on a CPU-only build (no silent CPU fallback) |
| 3 | `faiss.index_factory(d, "IVF<k>,Flat", faiss.METRIC_INNER_PRODUCT)` returns an untrained index; `train` then `add` then `search` gives the inner-product top-k, padding missing hits with id `-1` and score about `-3.4e38` | the index adapter drops padded ids |
| 4 | `faiss.ParameterSpace().set_index_parameter(index, "nprobe", v)` works for an IVF index and raises `RuntimeError` for `Flat` and `HNSW` factories | the adapter accepts IVF factories only and says so |
| 5 | `numpy.bitwise_count` exists in numpy 2.4.6 and counts the set bits of every element of an unsigned array | the popcount of the XOR in `mih.hamming` |
| 6 | `torch.bitwise_count` does **not** exist in torch 2.14.0+cu130 | the hash channel is numpy-only; the GPU is used for the embedding channel only |

## Not verified

- The Linux and Python 3.11 wheels of `faiss-cpu` 1.16.0: the build had no network, so only the installed Windows wheel was probed. The first CI run on `ubuntu-latest` is the check; the adapter tests skip with a reason when `faiss` is missing.
- Any GPU behaviour of faiss (`index_cpu_to_gpus_list`, the 2048 limit on k and nprobe): documented by the library, `not_run` here because the CPU build has no GPU support and the build had no GPU. The profile rule `dedup_search_limits` carries the 2048 bound as a safety limit only when `compute` is `gpu`.
