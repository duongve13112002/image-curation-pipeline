# T-SLOTFIX: Windows CI test defect after T-P3B

R-IDs: R-031; decision 403. Lite lane, test-only change (no `src/`, no profile, no runtime edit).

## Brief header
- **Goal:** `test_native_windows_process_checks_ignore_module_local_platform_strings` passes on Windows with both liveness semantics asserted.
- **Done check:** test sets pass on this Windows machine; no change under `tools/agent-workflow/` outside `tests/`.
- **Scope:** `tools/agent-workflow/tests/test_cli_worker_codex.py`, this file.
- **Out of scope:** source, hooks, whole suite.
- **Trivial:** no (lite lane, Step 0 recorded, continued without stopping per brief).

## Step 0
1. Unknowns: `test_slot._alive(-1)` is True by T-P3B (impossible PID is never provably gone); `cw.pid_alive(-1)` stays False. Failure mode: a recycled PID of a finished child (negligible within one test).
2. Questions: none open (PM ruling given).
3. Plan: assert both checks with a finished child's PID (False) and `-1` separately (slot True, cw False) under the same patches; audit other callers; run test sets; 2 mutants; ruff.

## Configuration impact
Not applicable: test-only change; no configurable value, literal or profile field touched (`-1` and the child PID are `test-only`).

## Audit (S31)
Grep of `_alive(` / `pid_alive(` in `tools/agent-workflow/tests`: only this test expected False from `test_slot._alive` with an impossible PID. `test_test_slot.py` uses 4 (System, True), 99999 under a posix double, and `finished_pid()`; `cw.pid_alive` sites use real or doubled PIDs. No other fix needed.

## Steps
- Edited the test (finished-child PID for False; `-1` separately: slot True, cw False).
- Ran `test_cli_worker_codex.py` + `test_test_slot.py` through the slot limiter: 398 passed, 1 skipped; ruff check and format clean. Two mutants on scratch copies (flip `check(gone)` and flip the `-1` expectation) both failed at the flipped assertion (a scratch-layout fixture error also appears, unrelated). Scratch removed.
