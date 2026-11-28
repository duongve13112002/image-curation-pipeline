# T-SUITEFIX-1129: two storage tests failed in the 29/11 full suite

Kind: code (test-only class; no `src/` change). R-IDs: R-031, R-040; decisions 76, 288, 600. Worktree `suitefix` (base `d4329b3a`).

## Step 0 (continued without a stop: decision 76 pre-approves fixing suite defects)

- Unknowns: (1) why `storage-read_1` is missing from the guard message; (2) why the park times out in the ticket test.
- Plan: reproduce both, name the root cause, fix the whole class, red-first evidence, mutants, lint. Finish line: both files green alone x5 and `tests/storage -n 2` x2.

## Configuration impact

None. No config key, profile field, default or literal in `src/` changes; the configs sweep and `test_config_key_effect` are therefore not run. New literals are `test-only` (`0.3 s`, `0.5 s` waits in new tests). Digest pins: no pinned file changed. `test_evidence_hash_scopes` and `test_json_depth` do not exist in the repository.

## Root causes (evidence)

1. **Guard test** (`test_an_open_storage_is_named_and_a_closed_one_is_clean`): NOT `ThreadPoolExecutor` reuse (the pool is the project's `BoundedPool`; names are a per-pool serial and a worker never ends before `stop`). `BoundedPool` starts each worker with `_thread.start_new_thread(thread.start, ())`; until it begins to run, `threading.enumerate()` lists it but `is_alive()` is False. `pool_threads.pool_threads()` filtered on `is_alive()`, so workers still starting were invisible (probe: after `map`, read pool had serial 4 and count 4 but only `read_1`, `read_4` alive; failing message listed `read_4` and `write_1..4`). Real guard defect (false negative; also a false blame when such a worker starts after the snapshot). Test-support code, fixed in `tests/pool_threads.py`: starting workers count and are waited for.
2. **Ticket test** (`...across_a_drain[read-ahead]`): not a timing assumption on the clock and not a product defect. Reproduced 3 of 5 `pytest tests/storage -n 2` runs (also in the full suite); 0 of 6 alone under 12 CPU burners. Trace (in-memory, last run): the owner parked at t, the TEST thread reached `_atomic` only at t+5.015 s, the instant the owner's own `resume.wait(5 s)` ran out, so the lock was free and the double judged "stamp outside the lock". The test thread was blocked on the process-wide `cancel.publications` held by the parked owner (a deliberate part of the double). The only code that takes that lock on the test thread there is the weakref finalizer of a pool an earlier test dropped unclosed, run by a cyclic collection triggered on the test thread. Mechanism now pinned by a deterministic test. In production the lock is held for short sections, so no admitted unit can run after its window (R-031 semantics intact); the unit-never-runs assertions still pass and still kill the base behaviour.

## Change

- `tests/pool_threads.py`: `_pending`, `pool_threads()` includes workers not yet started, `_join_all` waits for them to start before joining.
- `tests/storage/test_pool_thread_guard.py`: new `_SlowStart` double and `test_a_worker_that_has_not_begun_to_run_is_seen_named_and_waited_for`; the original assertion is unchanged (it is valid once the guard sees all workers).
- `tests/storage/test_map_unit_tickets.py`: `_quiet_collection` / `no_collection` fixture (finalize dropped pools, then pause the cyclic collector while a submitter is parked) used by the drain and gave-up tests; two new tests prove the mechanism and the remedy.

## Class audit

- Exact thread-name or count assertions: only `test_pool_thread_guard.py` (pins `storage-read_1`, `storage-write_1`, which are always created first); `tests/cli/test_curate_cancel.py:115` waits for names to vanish (not affected). Other repository code with `is_alive()` filters on pool threads: none found.
- Park with the global condition held and a wall-bounded `resume.wait(PARK)`: `_SubmitPark` users in `test_map_unit_tickets.py` (fixed); `test_map_unit_checks.py` parks at `_Gate.__enter__` before taking the lock and in a worker `lease` without the lock, so no lock is held and the same stall cannot occur (not changed).
- Noticed, not done: the 5 s `PARK` wall bound of this family of tests is still a harness constant; not the cause here.

## Evidence

- Red: guard test failed alone, deterministically (PM rerun, and 5 of 5 here, message missing `read_1`); ticket test failed 3 of 5 `tests/storage -n 2`. Green: guard + ticket files, 5 runs together (18 passed each) and 2 runs of `tests/storage -n 2` (756 passed, 4 skipped each); then each file alone 5 times (see report).
- Mutants (scratch copies, all killed): m1 drop pending from `pool_threads`; m2 drop pending from `_join_all` result; m3 remove `gc.disable()`; m4 remove the pre-`gc.collect()`; m5 invert `_pending`.
- `ruff check`: All checks passed; `ruff format --check`: 3 files already formatted; mypy win32 and `--platform linux`: no issues in 3 files.
- Also run: `tests/test_unbounded_waits.py`, `tests/storage/test_storage_pool.py` (importers of the changed modules) green.

## Configuration audit

No user value is added or changed: no rows. `not_run`: configs sweep, `test_config_key_effect`, digest pins (no config key or pinned file changed); the full suite (PM reruns it).

## Handoff

- Current status: fixed and verified as above; nothing committed (PM commits).
- What was already done: both root causes, class audit, fixes, mutants, lint.
- What the next agent must do: PM reruns the full suite; accept.
- What must not be repeated: do not weaken the name pins or the `ran == []` assertions; do not raise `PARK` to hide it.
