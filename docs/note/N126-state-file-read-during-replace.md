# N126 A state file read or stat-ed while another writer replaces it (Windows)

- **Source:** experiment of T-007a (script kept out of the repository; the method is below), Windows 11 Home 10.0.26300, Python 3.12.10, a local NTFS volume under the project root; layer code `src/curation/storage/posix.py` (`_retrying`, `read`, `read_range`, `stat`) read at this commit. No documentation is quoted. Extends [N111](N111-os-replace-fsync-flock.md) (the `os.replace` retry) to the reader side.
- **Class:** **experiment** for the Windows counts; the Linux statement is **argued from the semantics of an atomic rename, not measured**: `rename(2)` swaps the directory entry in one step, a reader holds either the old or the new inode, and there is no sharing-violation error (that error comes from Windows share modes). The next CI run (`ubuntu-latest`) exercises the code path only with the retry forced on; it does not measure a race.
- **Checked:** 2026-11-11
- **Used in:** src/curation/decode/shard.py (the stage has no retry of its own), src/curation/decode/index.py, tests/stages/test_pass.py (`test_the_layers_read_retry_absorbs_a_state_file_refused_during_a_replace`), docs/implementation-notes.md

## Method

One thread replaces a 600-byte file in a loop (`write` a temporary file, `os.replace` it onto the final name; the replace itself raised `PermissionError` 29,340 times and was repeated). In parallel, for 15 s: two threads call `os.stat(final)` in a loop and two threads call `open(final, "rb").read()` in a loop. Every `PermissionError` and `FileNotFoundError` is counted.

## Observed

| Call | Calls | `PermissionError` | `FileNotFoundError` |
| --- | --- | --- | --- |
| `os.stat` | 765,109 | **0** | 0 |
| `open` + `read` | 88,446 | 8,955 (10.1 %) | 0 |

## Consequence

- The layer retries exactly the call that fails: `PosixBackend.read` and `read_range` (`posix.py:186-211`, Windows only, bounded by `storage.posix.replace_retries`). `stat` (`posix.py:213`) has no retry and none was needed in 765,109 tries; this stays an observation on one machine, not a guarantee, and a failure of `stat` would surface as a `PermissionError` to the stage, unretried.
- The decode pass therefore has no retry of its own for state files (`ShardRunner.run`, `index.write_index`): the three former call sites (`resume_check`, the redo check, `sweep_orphans`) read state files only through `read_state` (`stat`, then the retried `read`) and data files through `read_range`.
- `runtime.retry_limit` is still the bound for the retries of the INPUT files in `reading.py` and for worker restarts in `pool.py`; it no longer touches state files.
