# T-CIFIX-39: tests/review red on CI run 43332658057

Kind: code. R-IDs: R-034, R-040. Worktree `.tmp/worktrees/tcifix` (from main `7c94cca`). Step 0: the brief fixed scope, budget and
method and asked for no plan stop; no open question (the three causes below were decidable from source and log).

## Configuration impact

No user-facing value is added, changed or hardcoded. `review.agents.max_capture_bytes` stays the profile value that bounds the
output (read in `_wait` through `watch`, unchanged). New literals: `MEET_S = 30` and `0.01` poll in `tests/review/cli_double.py`
(`test-only`). No `configs/` or pinned file changed, so no config-key, sweep or digest-pin run.

## Root cause per failure

1. **`test_output_over_the_bound_is_flagged_...` and `test_run_child_keeps_only_the_first_bytes_...` (ubuntu 3.11/3.12): code
   defect in `process._wait` (POSIX branch).** The loop checks `_exited` first, then sleeps `POLL_S`, then checks the stdout file
   size and returned `OUTPUT_LIMIT` without asking again. A child that writes over the bound and exits during that sleep (the
   test children write 101 / 5000 bytes and exit at once) was exited at the size check but reported as `output_limit`. The
   docstring promises "a child that has exited is `exit` whatever it wrote"; Windows kept it only because `proc.wait` returns
   the exit first, and the same window existed there after a `TimeoutExpired`. Evidence: the CI diff is exactly
   `'output_limit' != 'exit'` with `returncode 0, gone True`; the fixed read order in `process.py` `_wait`. Not an off-by-one
   (the exact-bound case is `>`), not a late EOF (output goes to files, no pipe), not a kill race (`tree_stopped False`).
   Fix: after the size is seen over the bound, ask again: `EXIT if _exited(proc) else OUTPUT_LIMIT`.
2. **`test_two_providers_run_at_the_same_time` (windows 3.12): test-double defect.** Dispatch is not the cause: `_assign` submits
   A to batch 1 and B to batch 2 in one pass before any wait. The two doubles record themselves with `open("a")` on one file;
   on Windows an append seeks to the end and writes in two steps, so two writers that start together both write at offset 0 and
   one line (`"A 1\n"` and `"B 2\n"` are the same length) overwrites the other. The failure shows `['A 1']` in the log, the first
   operand of the `and`. Evidence (experiment, this machine, Windows): two processes starting together at a shared clock time
   lost a line in 34 of 40 rounds. The CI sighting is consistent with it but is not proven from the log alone (class:
   source-verified plus experiment). The test also never proved overlap, it relied on the dispatch.
   Fix: the double records one file per line, taken with an exclusive create (`record` / `recorded`), and `--meet N` makes each
   call answer only after N calls have recorded (it fails after 30 s otherwise), so a pass proves both calls ran at once.

## Changes

- `src/curation/review/process.py`: `_wait` re-checks the exit after the size check (3 lines, comment).
- `tests/review/cli_double.py`: collision-free `record`/`recorded`, `--meet`; `tests/review/test_rvw_run.py`: `called` uses
  `recorded`, the concurrency test uses `--meet 2` and also asserts no failed batch.
- New tests: `test_rvw_process.py::test_a_child_that_exits_between_the_exit_check_and_the_size_check_is_an_exit_not_a_flood`
  (deterministic on both platforms, patched `_size`/`_exited`, a labelled double child); `test_rvw_double.py` (3 writers
  starting together, 8 rounds; order of sequential lines).
- Assertions loosened: none. Retries or sleeps added to hide a race: none (the `--meet` wait is a rendezvous with a deadline).

## Pre-mortem of the new code (other platform)

- POSIX recheck: `_exited` uses `os.waitid(WNOWAIT)`, so it does not reap and the group id stays reserved; if the child still
  runs when the size is read over the bound, `OUTPUT_LIMIT` is kept (the flood test, `-k floods`, covers it; it needs a live
  child, so a Linux run is the proof, see `not_run`). A child that exits right after the recheck is torn down as before
  (`_teardown` finds nothing alive: `tree_stopped False`).
- Windows: the recheck uses `proc.poll()` through `_exited`; a child exiting in the gap is `exit` with `stdout_truncated`
  True, so `run.py` still refuses its answer (the over-the-bound answer test passes).
- `record` uses `O_EXCL` creation: atomic on NTFS and POSIX. A reader may see a just-created empty file: `recorded` skips it,
  and the tests read after the runner has ended every child. A `--meet` call that never meets exits 1 after 30 s (the test
  then fails with a failed batch, it cannot hang: provider `timeout_s` is 60).
- The unit test's fake child raises `TimeoutExpired` for the Windows branch; on POSIX the patched `_exited` is used. Both
  branches reach the same recheck.

## Checks (all run once on the final bytes, Windows 3.12 venv, `-n 2`, through `test_slot.py`)

- `pytest tests/review -n 2 -q`: 314 passed, 3 skipped (the skips are the POSIX-only cases).
- `ruff check src tests/review`: All checks passed. `ruff format --check src/curation/review tests/review`: 22 files already
  formatted. `mypy` on the 3 touched typed files: no issues. `eol_check --fix`: clean.
- Mutants (`-o pythonpath=<mutant src>`), all killed: M1 recheck removed (`return OUTPUT_LIMIT`): the new unit test fails;
  M2 recheck inverted: the new unit test and the flood test fail; M3 `_assign` serialised (`and not futures`): the concurrency
  test fails after the 30 s rendezvous; M4 the double's `record` back to a plain append: `test_rvw_double` fails (a line lost).
- Tests importing a changed module: only `tests/review` (no other test imports `review.process` or `cli_double`).

## Configuration audit

| Row | Value | Class | Config / example profile | Override test | Refusal test |
|---|---|---|---|---|---|
| `review.agents.max_capture_bytes` (the bound read by `_wait`) | profile value | configurable | existing, unchanged | existing (`..._exactly_the_bound_is_not`, flood test) | existing (`agent_settings` refusals) |
| `POLL_S`, `CANCEL_POLL_S` in `process.py` | unchanged | protocol-bound (wait slices) | unchanged | n/a | n/a |
| `MEET_S = 30`, `0.01` poll in the double | new | test-only | n/a | n/a | the unmet rendezvous fails the call |

No hidden default, ignored setting or unclassified literal in the changed path.

## not_run

- The Linux cases (the two ubuntu failures) cannot run on this Windows machine: the POSIX `_wait` branch is verified by
  reasoning from source plus the platform-neutral deterministic unit test (patched `_size`/`_exited`, run here); a real Linux CI
  run is the proof. `test_config_key_effect`, configs sweep, digest-pin suite: not run (no `configs/` or pinned file changed).
  `test_evidence_hash_scopes`, `test_json_depth`: absent.

## Noticed, not done

- `docs/execution.md` line 56 says a longer standard output "also ends the call as `output_limit`"; after the fix a child that
  has already exited ends as `exit` with the stream flagged truncated (still a failed try). A half-line precision at acceptance.

## Handoff

- **Current status:** fix and tests complete in worktree `tcifix`, uncommitted (PM commits); `tests/review` 314 passed on Windows.
- **What was already done:** root cause per failure; `_wait` recheck; collision-free double log, `--meet` rendezvous; 3 new tests;
  4 mutants killed; scratch under `.tmp/T-CIFIX-39/` removed except this task file.
- **What the next agent must do:** commit; run CI on both OSes (the ubuntu run is the only proof of the POSIX branch); decide the
  one-line `docs/execution.md` precision at acceptance.
- **What must not be repeated:** do not add retries or sleeps to the runner or tests; do not append to one shared file from
  concurrent test children on Windows (use `record`); do not read a size and then trust an earlier exit check.
