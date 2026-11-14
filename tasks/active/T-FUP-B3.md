# T-FUP-B3: storage pool thread lifetime and review-runner residuals

R-IDs: R-031, R-034. Start gate: decision 86 (PM-approved; continue after Step 0). Backlog rows 1, 6, 7, 8 of `.tmp/pm-state/T-FUP-BACKLOG.table.md`.

## Step 0

- **Unknowns and failure modes:**
  - Row 6: whether the bound-method initializer is the only strong path from a worker thread to the pool. Source read (`concurrent/futures/thread.py`, Python 3.12.10): workers hold the executor by `weakref.ref` with a wake-up callback, but also hold `initializer`; the executor itself holds `_initializer`; `self._mark_worker` holds the pool, which holds the executor. So the pool and executor can never be collected. A fix must not change `map` (a worker of this pool runs a nested `map` inline).
  - Row 7: cause unknown (hidden folder, path depth, or a key rule). Needs a run under a `.tmp/<task>` basetemp.
  - Row 1: the mutant keyed by the top folder segment survived; a test needs a folder at depth >= 2 whose top segment is also a concept of another folder.
  - Row 8: whether a zero handle after a reported success can pass unnoticed into `STARTUPINFO` and the handle list.
- **Questions:** none blocking.
- **Plan:**
  1. Row 6: initializer closes over the `threading.local` only (never `self`), so an unreferenced pool and its executor can be collected and the workers end through the stdlib weakref callback; test: unreferenced `BoundedPool` / `Storage`, `gc.collect()`, its named threads end; nested-map inline behaviour still holds. Audit the class: every other bound method handed to a thread or executor.
  2. Row 7: reproduce, trace the key, fix or refuse clearly.
  3. Row 1: nested own-folder test; row 8: decide from the Win32 contract, fail closed if a zero can pass.
  4. Targeted mutants 3 to 6 on a scratch copy; test sets from the brief.
- **Finish line:** the new tests pass, the mutants die, the named test sets pass, lint and format clean.

### Configuration impact

None: no operational value is added or changed. Pool sizes stay `storage.read.parallel_reads` / `storage.write.parallel_writes`; no retained literal changes class. Row 7 may add a path-length refusal only if the cause is a limit, and it would take that limit from the existing storage key rule, not a new literal.

## Steps

1. **Row 6 (design):** root cause source-verified in `concurrent/futures/thread.py` (3.12.10): workers hold the executor by weakref, but `initializer=self._mark_worker` is held by the thread args and by the executor (`_initializer`), and it holds the pool, which holds the executor: never collectable. Fix at the cause: `pool.py` `_worker_marker(local)` closes over the `threading.local` only. Rejected: a `__del__`/finalizer (it would still be reachable from the threads, so never run) and "every owner closes" (57 test files open a `Storage` without closing; all 9 `Storage.open` sites in `src` already close).
2. **Row 7:** reproduced (`--basetemp` of 64 chars: `StorageKeyError ... 287 characters, over the Windows limit of 259`). Cause is path depth, not a hidden folder: `keys.check_windows_length` (MAX_PATH 259, already a clear refusal) vs the longest silver shard key (tail 166 under the root) and a root that grows with the shared `mktemp("r")` counter (`r0` to `r300+`, plus `popen-gwN` under xdist and `\p`). In a full `tests/review` run the silver tests really hit it. Fix: the silver file's own `root` fixture (own counter prefix `j`, no `\p`) and an early plain refusal when the root is over `259 - 166` (a first version with the shared root refused 33 tests in a full run: kept as evidence of the cause, then replaced).
3. **Row 1:** `test_the_own_folder_concept_of_a_nested_folder_is_the_whole_folder_path_not_a_segment` (concepts `pets/dogs` and `pets`, a deeper folder with no row).
4. **Row 8:** `winjob.py` `_inheritable`: `DuplicateHandle` success with an unwritten handle became 0 and went to `CloseHandle` and the child's handle list (it would have failed later in `UpdateProcThreadAttribute`/`CreateProcessW`, not silently, but not at the cause). Now a refusal `OSError("... returned no handle")`; a real failed duplicate was already refused by the return value. Test with the labelled `Faulty` double (`failure=1`), 3 positions, handle count unchanged.

### Class audits

- **Bound method to a thread or executor (row 6):** `src` threads with `target=self._run`/`_produce` (`decode/pool.py:138`, `storage/scratch.py:146`, `gpu_pass/fetch.py:402`, `gpu_pass/shard.py:137`) are daemon loops with an explicit stop (`close`, `with` block or `_stop`), the `self` reference is the point of the loop and each has an owner that stops it; `launch.py:53` is a spawned process (pickled entry, no shared reference). Every other `ThreadPoolExecutor` in `src` is a local with `with` or `shutdown`. `DecodePool` (`decode/pool.py`) has the same shape as the old `BoundedPool` (a thread holding `self`) but owns worker processes and has an explicit `close`; not changed (Noticed, not done).
- **Basetemp depth (row 7):** a Windows path over 259 can only come from a key through `check_windows_length` (posix backend) or the scratch cache check (`scratch.py:199`). Only the silver shard keys (tail 166) came near the limit in `tests/review`; the other review and storage tests passed at the same depth (35 of 36 silver tests passed at a root of 95).

## Results

- `pytest tests/storage tests/review -n 2` (limiter, before the last fixture change): `903 passed, 7 skipped, 33 errors` (the 33 were the silver refusals from the shared `r` root, step 2). After the change: `pytest tests/review tests/stages -n 2`: `656 passed, 4 skipped`; `tests/storage` ran inside the first run (green apart from those 33); `test_storage_pool.py` + `test_rvw_silver_judge.py` again after the last edit: `46 passed`.
- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `516 files already formatted`; `mypy` on the 6 changed files: `Success: no issues found in 6 source files`; `eol_check`: clean.
- **Mutants (scratch copy, `-o pythonpath`):** M1 bound-method initializer: killed (`2 failed, 8 passed`). M2 marker never marks: killed (`1 failed, 9 passed`; the first version of the nested test deadlocked a one-worker pool and hung pytest at exit, so it now uses two workers and compares thread names). M3 old `int(handle or 0)`: first run a no-op (matched line 275, a different `if not handle`: not counted), second run killed (`5 failed`). M4 own folder by top segment: killed (`1 failed, 5 passed`). 4 mutants, all killed (1 run discarded and redone).
- Config audit: no operational value changed. Literals: `LONGEST_TAIL_CHARS = 166` test-only (measured); `WINDOWS_MAX_PATH_CHARS` unchanged (protocol-bound).
- `not_run`: Linux (Windows only here); `tests/profile` (no `configs/` file changed); full-suite; the 4-minute single-process reproduction on a deeper checkout.

## Noticed, not done

- `DecodePool` (`decode/pool.py`) holds `self` from its monitor thread like the old `BoundedPool` did; unclosed pools keep a thread and worker processes (callers close it).
- 57 test files still open a `Storage` without `close()`; with the fix their threads end at collection, but the backend/scratch objects are closed only by GC.

## Handoff

- **Current status:** rows 1, 6, 7, 8 done in the worktree `tb3`; nothing committed; changed: `src/curation/storage/pool.py`, `src/curation/review/winjob.py`, `tests/storage/test_storage_pool.py`, `tests/review/test_rvw_{export,process,silver_judge}.py`, this file.
- **What was already done:** causes found and fixed, 7 new tests (3 pool, 1 own-folder, 3 duplicate positions), 4 mutants killed, lint/format/mypy clean.
- **What the next agent must do:** the PM reviews and commits; no CI run was made.
- **What must not be repeated:** do not use a finalizer or `__del__` on the pool; do not size a silver-test root from the shared `r` counter; do not write the nested-map test with a one-worker pool (a regression would hang pytest at exit).
