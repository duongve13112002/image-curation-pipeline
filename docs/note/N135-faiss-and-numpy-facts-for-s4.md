# N135 What the installed faiss-cpu 1.16.0, numpy 2.4.6 and torch 2.14.0 do, as S4 uses them

- **Source:** probes run by the T-011 implementer in the project `.venv` (Windows, Python 3.12) on 2026-11-12; scripts were scratch files under `.tmp/T-011/build/` (removed after the task), so the statements below are the record
- **Class:** experiment (every row is a measured behaviour of the installed version, nothing from documentation or memory)
- **Verified by:** the T-011 implementer; rows 2 to 5 are exercised by tests in `tests/dedup/test_engines.py` and `tests/dedup/test_mih.py` (row 4 by the refusal of a factory without `nprobe`, row 5 by the brute-force comparison); row 7 by `tests/dedup/test_dedup_settings.py`; rows 1, 6 and 8 and the padding in row 3 are probe or resolver results only, with no test pinning them
- **Checked:** 2026-11-12
- **Used in:** S4 (`src/curation/dedup/search.py`, `mih.py`), `requirements-cpu.txt`, `requirements-base.txt`, `docs/dependencies-and-environments.md`

## Rows

| # | Statement (installed version) | Where S4 relies on it |
| --- | --- | --- |
| 1 | `faiss-cpu` 1.16.0 installs from a `win_amd64` wheel on Python 3.12; its licence field is MIT and it requires `numpy` and `packaging` | `requirements-cpu.txt` |
| 2 | The CPU build reports `faiss.get_num_gpus() == 0`; the GPU index functions are not usable there. **T-011b correction (probe 2026-11-12, same `.venv`):** the *name* `faiss.index_cpu_to_gpus_list` exists on the CPU build (`hasattr` is true) while `faiss.GpuMultipleClonerOptions` does not, so `get_num_gpus()` is the test that matters and it runs before any index work (N156 row 8) | `FaissIndex` refuses a GPU request on a CPU-only build (no silent CPU fallback) |
| 3 | `faiss.index_factory(d, "IVF<k>,Flat", faiss.METRIC_INNER_PRODUCT)` returns an untrained index; `train` then `add` then `search` gives the inner-product top-k, padding missing hits with id `-1` and score about `-3.4e38` | the index adapter drops padded ids |
| 4 | `faiss.ParameterSpace().set_index_parameter(index, "nprobe", v)` works for an IVF index and raises `RuntimeError` for `Flat` and `HNSW` factories | the adapter accepts IVF factories only and says so |
| 5 | `numpy.bitwise_count` exists in numpy 2.4.6 and counts the set bits of every element of an unsigned array | the popcount of the XOR in `mih.hamming` |
| 6 | `torch.bitwise_count` does **not** exist in torch 2.14.0+cu130 | the hash channel is numpy-only; the GPU is used for the embedding channel only |
| 7 | The imported module has `faiss.__version__`, a `str`, equal to `"1.16.0"` (the distribution metadata of `faiss-cpu` says the same); other builds may name the distribution `faiss-gpu` or `faiss` (conda), so the version is read from the module first (T-011 fix round 1; probe run 2026-11-12 in the same `.venv`; covered by `test_the_faiss_version_is_read_from_the_imported_module`) | `stagehash.faiss_version`, the library versions in the pairs stage hash |
| 8 | `pip install --dry-run --no-deps --only-binary=:all: --platform ... --python-version ...` against PyPI resolves `faiss-cpu==1.16.0` to `faiss_cpu-1.16.0-cp310-abi3-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl` for Linux on Python 3.11 and 3.12, and to `cp311-cp311-win_amd64` and `cp312-cp312-win_amd64` for Windows. **Measured by the PM on 2026-11-12 (reported in the QA brief of round 1); the implementer had no network and did not repeat it.** A wheel existing is not an install proof: the first CI run is that proof | `requirements-cpu.txt`, `.github/workflows/ci.yml` |

## Not verified

- That the Linux wheel installs and imports on `ubuntu-latest` (row 8 shows it resolves, not that it runs): the first CI run is the check. A missing or broken wheel would FAIL the install step and with it the whole job; the tests would not skip. The adapter tests keep `importorskip("faiss")` only for a developer machine that did not install the CPU profile.
- Any GPU behaviour of faiss (`index_cpu_to_gpus_list`, the 2048 limit on k and nprobe): read from the v1.16.0 sources and the wiki in [N156](N156-faiss-gpu-index-api-v1-16-0.md), `not_run` as behaviour because no faiss GPU wheel exists for Windows and CI has no GPU ([N155](N155-faiss-gpu-distributions-per-platform.md)). The profile rule `dedup_search_limits` carries the 2048 bound as a safety limit only when `compute` is `gpu`.
- Since T-011b `faiss-cpu` is listed in `requirements-cpu.txt` (and, on every platform except Linux x86_64, in `requirements-gpu.txt`); the shared packages moved to `requirements-base.txt`. The versions in rows 1 and 8 are unchanged.
