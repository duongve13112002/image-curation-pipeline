# N111 `os.replace`, `os.fsync` and `flock(2)`: what the posix backend and scratch rely on

- **Source:** Python 3.12 `os` documentation <https://docs.python.org/3.12/library/os.html> (`os.replace`, `os.rename`, `os.fsync`; read 2026-11-11) and the `flock(2)` manual page <https://man7.org/linux/man-pages/man2/flock.2.html> (read 2026-11-11); the T-005a tests `tests/storage/test_storage_posix.py` and `test_storage_scratch.py` (Windows 11, Python 3.12.10)
- **Class:** documented for the quoted statements; **experiment** for the Windows retry on an open handle (observed `PermissionError` from `os.replace`); Linux behaviour of the same tests is `not_run` locally (CI covers `ubuntu-latest`)
- **Checked:** 2026-11-11
- **Used in:** src/curation/storage/posix.py, src/curation/storage/scratch.py, docs/storage-backends.md (Durability limits, Scratch)

## What this project relies on

- **`os.replace(src, dst)`:** "If `dst` exists and is a file, it will be replaced silently if the user has permission. The operation may fail if `src` and `dst` are on different filesystems. If successful, the renaming will be an atomic operation (this is a POSIX requirement)." The temporary file is therefore created in the destination folder. The page makes no Windows statement for `os.replace`; the replace can raise `PermissionError` while another process holds the target open, so the posix backend retries a bounded number of times (`storage.posix.replace_retries`).
- **`os.rename` on Windows** raises `FileExistsError` when the destination exists, which is why `os.replace` is used.
- **`os.fsync(fd)`:** calls `fsync()` on Unix and `_commit()` on Windows; flush a buffered file first (`f.flush()`, then `os.fsync(f.fileno())`). The layer flushes every data file before its rename. **Not documented:** that a rename is durable after the directory is flushed on every filesystem; the layer flushes the directory on Linux where it can, and on Windows and NFS makes no durability claim for the directory entry (after a power loss the shard may simply be redone; a reader never sees a partial result).
- **`flock(2)`:** "`flock()` places advisory locks only"; "duplicate file descriptors (created by, for example, `fork(2)` or `dup(2)`) refer to the same lock"; "Up to Linux 2.6.11, `flock()` does not lock files over NFS"; "Since Linux 2.6.12, NFS clients support `flock()` locks by emulating them as `fcntl(2)` byte-range locks on the entire file". Scratch leases use `flock` on Linux and delete sharing on Windows as a **one-node** mechanism only; no durable result and no shard ownership depends on them.

## Not verified

Directory-fsync behaviour on NFS, CephFS and PVC backends; `flock` semantics on the user's PVC; the Windows `os.replace` error cases beyond the observed `PermissionError`.
