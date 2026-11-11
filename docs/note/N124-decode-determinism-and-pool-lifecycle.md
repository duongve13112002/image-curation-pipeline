# N124 Decode determinism and worker-pool lifecycle

- **Source:** project tests only: `tests/stages/test_features.py` (frozen values), `tests/stages/test_pool.py` (real child processes), Windows 11, Python 3.12.10; Python `multiprocessing` and `decimal` behaviour as observed, no documentation quoted
- **Class:** experiment. The Linux half of the cross-platform determinism claim is **proven by the next CI run** (`ubuntu-latest`); until then it is `not_run`.
- **Checked:** 2026-11-11
- **Used in:** src/curation/decode/features.py, src/curation/decode/pool.py, src/curation/decode/run.py

## Determinism

- pHash uses integer arithmetic end to end: a cosine table rounded from decimal arithmetic (60 digits, no `libm`), an integer matrix product (no BLAS summation order), a median of integers. The same gradient images give the same 18 bytes; the values are frozen in `test_features.py` (`H_PHASH`, `V_PHASH`, `N_PHASH`) together with the Laplacian, Tenengrad and tone values of those images.
- A black image hashes to all zeros because the DC coefficient ties the median; this is a property of the definition, and is tested.
- The same input and profile give byte-identical `files.parquet`, `features.parquet` and tar files across runs and data roots (`test_pass.py`), and a worker process returns the same analysis as the in-process decode (`test_pool.py`). The stage hash covers the profile view, library versions, encoder parameters and `CODE_VERSION`; change `CODE_VERSION` whenever a code change alters any output byte.

## Pool lifecycle (observed on Windows)

- Workers start with the `spawn` context, send a ready message, and receive one file at a time. A deadline kill (`terminate`, then `kill` after 5 s) records `decode_timeout` for the one in-flight file and starts a replacement; a worker that dies is attributed to its in-flight file, retried up to `runtime.retry_limit` times in a fresh worker, then recorded `worker_crash`. No row is lost or duplicated (`test_pool.py`).
- No worker survives a failed or interrupted run, and workers end themselves within about a second after their parent is killed (they poll `multiprocessing.parent_process()`), tested with real child processes.
- An empty file is answered in the parent (`non_image`) because an empty message is the workers' stop signal.
- Two concurrent writers of one shard produce one committed result; on Windows a reader may see `PermissionError` while the state file is replaced; since T-005c the storage layer retries that read and the stage has no retry of its own ([N126](N126-state-file-read-during-replace.md)).

## Not verified

Linux process-kill semantics (`terminate` is `SIGTERM`); the cgroup CPU quota path on a real container (tested with patched inputs only).
