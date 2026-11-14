# T-CIFIX-44: Windows handle-count test red on CI 44

Kind: code (test fix). R-IDs: R-034, R-040. Worktree `.tmp/worktrees/tcifix44` (from main `1c226ea`). Builds on T-CIFIX-39 and
T-CIFIX-42 (not redone).

## Step 0

- Unknowns: which handles were released inside the window (only the count is in the CI log). No question blocks; PM approved
  continuing without a stop.
- Plan: (1) read the log and the F5 tests, (2) measure what the worker process holds and what it frees, (3) fix once at the cause,
  (4) mutants and 30-run loops, (5) report. Finish line: the loop shows 0 failures after the fix, a one-handle leak mutant fails
  the fixed test.

## Configuration impact

No user-facing value added, changed or hardcoded; no `configs/` or pinned file changed (no config-key, sweep or digest-pin run).
New literals: none in `src`. Test-only helper `handles_at_window_start` (no constant).

## Root cause (S31)

CI log: `[gw1]`, `assert 521 == 530`; the warm-up and the four calls all fail at the spawn (`Faulty` fails every `_kernel32()` call,
so no child, no thread, no reader is created by `call`: `process.py` captures to files, there are no reader threads). The count is
process-wide (`GetProcessHandleCount`, kernel32; documented as the number of handles open in the process), so any release inside
the window shows.

Evidence on this machine (probe plugin `.tmp/T-CIFIX-44/probe/hprobe.py`, `tests/review -n 2`, handle count and live threads at
each test start, before and after `gc.collect()`):

- Tests that run before `test_rvw_process.py` in a worker leave **cyclic garbage that holds handles**: `gc.collect()` at the start
  of a test freed 1 handle after each `test_rvw_import` verdict-file test and 3 after each `test_rvw_export` test (delta 1 / 3 per
  test, accumulating until the automatic collector runs). Those files sort before `test_rvw_process.py`, so a worker can reach the
  F5 tests with several of them pending (3 x 3 = 9 is the CI delta). The automatic collector runs by allocation counts, i.e. at a
  time that depends on how xdist chunked the tests: it fits "CI 43 passed, CI 44 failed".
- Not the cause (excluded): reader threads or handles of `call` (none exist; the failing path creates nothing); `Faulty`
  (pass-through, owns nothing); a leak (a leak adds handles; the count fell); xdist (its handles are stable: constant counts in
  the F5 range in 3 probe runs, gc delta 0 there once the heap was collected).
- Related finding, not the cause: unclosed `Storage` objects of `test_rvw_run` tests leave their `storage-read`/`storage-write`
  pool threads alive for the rest of the process (196 to 566 threads, about 20 handles per test): `BoundedPool` passes
  `initializer=self._mark_worker`, so each worker thread holds the pool and the executor, and the executor's weakref callback never
  fires. Stable (not released in the window); listed under Noticed.
- Not proven: that the 9 handles of CI 44 were exactly this garbage (the CI log has only the counts). The mechanism is shown
  (garbage with handles pending at test start, freed by the collector) and reproduced deterministically by the new test; a late
  exit of an earlier test's thread inside the window is not excluded by measurement (probe of a pool shutdown tail: 0 of 200 idle
  rounds; the loaded variant did not finish in the budget).

## Class audit

`native_handles` is compared across a window in 10 tests of `tests/review/test_rvw_process.py` (F5 group: the 9-case parametrised
test, `after_the_process_was_created`, `registration_keeps_the_guard`, `registration_itself`, `job_is_being_set_up`,
`closing_the_job`, `failed_look`, `cannot_start`, `output_file_cannot_be_opened`). Grep of `native_handles`, `GetProcessHandleCount`,
`/proc/self/fd` over `src`, `tests`, `tools`: only this file. All 10 had the same exposure; all use the one helper now.

## Fix (once, at the cause)

`handles_at_window_start()` replaces `before = native_handles()` in all 10 sites: `gc.collect()` (pending garbage of earlier tests
is freed before the window), then `gc.disable()`; the autouse fixture `_collector_restored` re-enables it when the test ends. Inside
the window only refcount frees and what the code under test does change the count; a handle held by a reference cycle made by the
call itself still counts as a leak (shown by the new test). The final comparison stays `==`; no sleep, no retry, no new bound.
`test_the_window_starts_after_the_garbage_of_earlier_tests_and_runs_without_the_collector` pins the helper (pending cycle with an
open file freed before the window; collector off; a cycle made in the window keeps its handle).

## Pre-mortem of the new code

- **POSIX (fd variant):** `/proc/self/fd` is read the same way; file objects in cycles close at the collector, so the same pending-
  garbage race existed there and the same helper covers it. The `listdir` itself opens one fd that is counted at both reads (same
  on both sides). Risk: a Linux-only difference in the helper test: `open` there is exactly one fd; the test asserts only `>`/`==`
  relations between its own reads, not an absolute count. Cannot run here (`not_run`).
- **gc left disabled by a failing test:** the autouse fixture restores it in teardown, also after a failure (a generator fixture's
  teardown runs after an assertion error); another worker test is never affected.
- **Under CI load:** the collector is off for a few hundred ms only; memory growth is bounded by four `call`s.
- **Still possible, not removed:** a thread of an earlier test ending inside the window (see "not proven"). It would show the same
  way; the helper does not wait for it (waiting would be a sleep). No such thread was found in the neighbours (`thread.join` in
  `test_rvw_run`, pools shut down with `wait=True`).

## Checks

See "Results" below.

## Noticed, not done

- `curation.storage.pool.BoundedPool` keeps itself alive through worker threads (`initializer=self._mark_worker` bound method), so a
  `Storage` that is never `close()`d leaks its threads for the life of the process; the review tests that open a `Storage` without
  closing it leave up to ~560 threads in a worker. Product/test hygiene outside this task.
- `tests/review/test_rvw_silver_judge.py` failed in 3 of my 3 probe runs with `StorageKeyError` (my `TEMP`/basetemp under
  `.tmp/T-CIFIX-44`, i.e. a path under a hidden folder, is the likely trigger; not investigated, not seen in CI).

## Results

**Resumed and finished (QA feedback).** The earlier "interrupted" notes below are superseded by this block.

- `ruff check src tests`: `All checks passed!`. `ruff format --check src tests`: `514 files already formatted` (after moving one comment
  and wrapping one def in the new test). `mypy tests/review/test_rvw_process.py`: `Success: no issues found in 1 source file`.
  `eol_check --fix`: `clean`.
- `pytest tests/review -n 2` (limiter, before the two format-only edits): `1 failed, 353 passed, 3 skipped`. The one failure is
  `test_rvw_silver_judge.py::test_two_judges_...` (`StorageKeyError: path ... is 264 characters, over the Windows limit of 259`): a
  path-length effect of this worktree's deep location plus `--basetemp` (it also failed in all 3 probe runs); the file is untouched by
  this task. Not run on main/short path, so "environment" is reasoned from the error text, not verified. After the format edits
  `test_rvw_process.py -n 2`: `44 passed, 2 skipped`. No `src` file changed, so no other test imports a changed module.
- **Mutants (scratch copies, all killed):** M1 (`winjob._inheritable` skips registering the first stream duplicate: one leaked handle
  per failed spawn, `-o pythonpath=<mutant src>`): the fixed F5 tests fail (`assert 266 == 262`, `276 == 268`, ...). A first M1 variant
  that issued an extra `DuplicateHandle` shifted the `Faulty` call numbers and failed on `spawn_failed != timeout`; discarded as a bad
  mutant. M2 (no `gc.disable()`): the helper test fails (`assert not True`). M3 (no `gc.collect()` in the helper): the helper test fails.
  Not run: a mutant for `_collector_restored` (the fixture cannot be called directly; the restore is verified by reasoning only).
- **Loops (30 runs, `-n 2`, `test_rvw_export` + `test_rvw_import` + `test_rvw_process`):** before the fix 0 failed of 30, after the fix 0 failed of
  30. **The loop does not show the fix works**: the failure never reproduced locally, even without the fix. The proof is the
  deterministic helper test (a pending cycle with an open file is freed before the window, the collector is off inside it, a cycle
  made inside the window keeps its handle) plus the leak mutant that fails the fixed tests.
- Not run: Linux/POSIX file-descriptor variant (reasoned in the pre-mortem). Scratch removed; kept: `.tmp/T-CIFIX-44/hprobe2.log`,
  `probe/hprobe.py` (the cited probe and its output), `loop_before.log`, `loop_after.log`.

## Handoff labels (final)

- **Current status:** done in worktree `tcifix44`, uncommitted; only `tests/review/test_rvw_process.py` and this file changed.
- **What was already done:** cause by mechanism, class audit, `handles_at_window_start` + `_collector_restored` + one pinning test,
  leak mutant and helper mutants killed, lint/format/mypy/eol clean, loops 0/30 both sides (no proof value).
- **What the next agent must do:** commit; on the next CI run confirm windows 3.12 `tests/review` is green; treat the
  `silver_judge` path-length failure as a location artefact unless it shows on CI; optionally fix the `BoundedPool` self-reference.
- **What must not be repeated:** no sleeps, retries or `<=` loosening of the handle comparison; do not claim the loop proves the fix.

## Earlier note (superseded): interrupted by the usage limit

- Done and run: `pytest tests/review/test_rvw_process.py -n 2` on the fixed file: 43 passed, 2 skipped, 1 failed (my first draft of the new
  helper test asserted an absolute `base + 1`; fixed afterwards to relative asserts, **not re-run**).
- Loop BEFORE the fix (original file, neighbours `test_rvw_export`, `test_rvw_import`, `test_rvw_process`, `-n 2`, 30 runs): **0 failed
  of 30** (the failure needs the collector to run inside the window; it did not reproduce locally, so the cause is by mechanism and
  deterministic test, not by a reproduced CI failure).
- Loop AFTER the fix (same files, 30 runs; log line `after: 0 failed runs of 30` appeared just as I stopped the job, so this is
  the final line of the loop): **0 failed of 30**. This is not a proof of the fix, since the BEFORE loop was also 0 of 30.
- `not_run`: mutant M1 (one leaked duplicate handle; scratch `.tmp/T-CIFIX-44/mut1/src`,
  stopped unfinished, so "fails the fixed test" is NOT shown), helper mutants (no `gc.collect`, no `gc.disable`), ruff, format,
  mypy, eol_check, Linux cases.
- Scratch `.tmp/T-CIFIX-44/` (probes, orig copy, mut1, logs) left in place for the next agent.

## Handoff labels

- **Current status:** fix and helper test written in worktree `tcifix44`, uncommitted; checks incomplete (above).
- **What was already done:** root cause by mechanism (cyclic garbage with handles left by earlier tests, freed by the collector inside the
  window), class audit (10 sites, one file), `handles_at_window_start` plus `_collector_restored` in `tests/review/test_rvw_process.py`.
- **What the next agent must do:** run the changed file once and confirm the helper test passes; run the 30-run loop after the fix; run
  mutant M1 (must fail the fixed F5 tests) and the two helper mutants; ruff, format, mypy; then remove `.tmp/T-CIFIX-44/`.
- **What must not be repeated:** no sleeps, retries or `<=` loosening; do not re-derive the cause.
