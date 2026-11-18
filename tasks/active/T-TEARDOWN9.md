# T-TEARDOWN9: loopback double launch interruption (F9) and the concepts fixture teardown

## Task brief

- **Task name:** T-TEARDOWN9 (R-031, R-008; decisions 75, 77, 318)
- **Responsible role:** developer (test-only)
- **Task difficulty and assigned model:** Claude Code, Sonnet 5.5 (as assigned by the brief)
- **Reasoning effort and reason:** not set by me; small, known RCA
- **Current status:** in progress
- **What was already done:** T-TESTFIX F1 to F8 (`tasks/active/T-TESTFIX.md`); F9 recorded only.
- **Expected output:** F9 and the concepts `make_double` fixed with before and after evidence; audit listed; checks clean. Scope: `tests/vlm/doubles.py`, `tests/vlm/test_vlm_double_lifecycle.py`, `tests/concepts/conftest.py`, one concepts fixture test file, this task file. Out of scope: source changes, other flakes.
- **Constraints and security cautions:** no `.secrets/`, no git writes, no installs, CPU loopback doubles only.
- **What must not be repeated:** do not close the listening socket from another thread while the serving thread may be inside `handle_request`; do not mark state before the operation that makes it true; no retries or timeout bumps; no global thread scan.
- **Ignored evidence paths:** None (no review brief).

### Step 0 (known RCA from a review; continues without stopping)

1. **Unknowns:** whether a launched-but-not-yet-running thread (interruption inside `Thread.start`'s wait) can be told apart from a serving one: not needed, because the serving thread sets a `_serving` event first and checks `stop_event` after it, so a close here is safe whenever `_serving` is still unset.
2. **Questions:** none open.
3. **Plan:** (a) add `_serving` event + stop-and-decide in `start()`'s failure path, mark `_started` when the thread lives; (b) `tests/concepts/conftest.py` uses `doubles.stop_all` like `tests/vlm/conftest.py`; (c) tests: F9 repro (interruption after real launch, loop inside `handle_request`), launched-not-serving variant, concepts fixture test; (d) audit, mutants, checks, suites. Finish line: tests fail before and pass after; mypy (both platforms), ruff clean.

### Research required before code

None external: project-owned test helpers; the one library fact (CPython `Thread.start` waits on the private `_started` event after the native launch, so an interruption can land after the launch) is source-verified in the installed `threading.py` (Steps).

### Configuration impact

None: test-only change; every literal touched is `test-only` (`STOP_WAIT_S`, `POLL_S`, `WAKE_TIMEOUT_S` unchanged). No source, profile or config change, so no audit row applies.

## Steps

1. RCA confirmed. F9: installed `threading.py` (3.12.10, line 994-999): `_start_new_thread` then `self._started.wait()`, so an interruption can land after the native launch; the old `except BaseException: server_close()` then closes the listener under a serving thread. Concepts: `conftest.py` looped `d.stop()` per double (own budget each) and scanned `threading.enumerate()` by name.
2. Fix in `tests/vlm/doubles.py`: `_serving` event set first in `_serve`; failed `start()` sets `stop_event`, marks `_started` when the thread lives, closes the socket only while `_serving` is unset (Dekker order: thread sets `_serving` then reads the event; start sets the event then reads `_serving`). `tests/concepts/conftest.py`: `doubles.stop_all(made, doubles.STOP_WAIT_S)`, assert on the named leaks, no thread scan, unused `threading` import removed.
3. New tests: two F9 tests in `tests/vlm/test_vlm_double_lifecycle.py` (interruption with the loop inside `handle_request`; interruption with the thread launched but held before serving); `tests/concepts/test_make_double_fixture.py` (foreign same-name thread does not fail the teardown; a stalled double is named alone, the other one is stopped, one budget).
4. Before evidence (new tests on HEAD `doubles.py` and HEAD concepts conftest, restored and `cmp`-verified): **4 failed, 13 passed** (both F9 tests and both concepts tests fail). After: 17 passed.
5. Mutants (scratch copies under `.tmp/td9/mut/`, 6 mutants plus a no-op baseline): baseline survives (17 passed); killed: no `stop_event.set()` in the failure path, unconditional close, `_started` never marked, `_serving` never set, concepts global thread scan restored, concepts leaks ignored. Survivors: none.
6. Bug-class audit (`rg -n "Double\(|ThreadingHTTPServer|serve_forever" tests`): `Double(` starts only in `tests/vlm/conftest.py` (already `stop_all`), `tests/concepts/conftest.py` (fixed here) and `tests/vlm/test_vlm_double_lifecycle.py` (the lifecycle tests, which stop in `finally`); `_InputsDouble`/`TextDouble` are not servers. `tests/gpu_pass/fake_hub.py` (`FakeHub`, two `ThreadingHTTPServer` with `serve_forever` threads) is listed, not changed: it has no global thread scan and a different lifecycle (`shutdown()` after `serve_forever` has run), and the same-class gap (a launch failure in `__init__` leaves the sockets open) needs a different design; see Noticed.
7. Host crash: the first suite runs were cut off (10-minute background limit, then a desktop-app crash); no result was taken from them. One run at a time from then on (decision 323).

### Checks (final bytes, each run once)

- `ruff check` on `tests/vlm tests/concepts tests/fit/test_fit_vlmheld.py`: `All checks passed!`; `ruff format --check`: `59 files already formatted`. `python -m mypy` and `python -m mypy --platform linux`: `Success: no issues found in 576 source files` each (the new test file also clean when checked alone). Sources are unchanged since these checks.
- Suite `tests/vlm tests/concepts tests/fit/test_fit_vlmheld.py`, `-n 2`, `test_slot.py`, base temp `.tmp/td9/bt`: **2 failed, 1439 passed, 1 skipped in 548.13 s**. Both failures are `tests/concepts/test_s3_overlap.py::test_fault[die]` and `[hang]`: `StorageKeyError` "path ... is 260 / 261 characters, over the Windows limit of 259" (the deep worktree base temp; these tests do not use `Double`, they import `gp_doubles`). Rerun of that file with the shorter base temp `.tmp/t9/b`: **7 passed in 26.54 s**. Net on the final bytes: 1441 passed, 1 skipped, 0 failed. The base temp the brief prescribed is too long for that file on Windows (environment, not a defect of this change).
- Before/after of the new tests: 4 failed / 13 passed on the old `doubles.py` and old concepts conftest, 17 passed on the new files. Mutants: 6 of 6 killed, baseline survives (Steps 4 and 5).
- Not applicable (test-only, no `src/` or `configs/` edit): configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites. `not_run`: Ubuntu and remote CI.
- Temp: `.tmp/td9` (449 MB written, mostly pytest base temp) and `.tmp/t9` (11 MB) deleted by `rm -rf` of my own two directories (no links); `purge_tmp.py` not used. About 0.46 GB written in total. No process of mine is left running.

## Worker completion

- Behaviour: a failed `Thread.start()` of `Double` no longer closes the listener under a serving thread (F9); the `tests/concepts` `make_double` stops its doubles with `stop_all` and names only its own leaks.
- Changed files: `tests/vlm/doubles.py`, `tests/vlm/test_vlm_double_lifecycle.py` (+2 tests), `tests/concepts/conftest.py`, `tests/concepts/test_make_double_fixture.py` (new, 2 tests), this task file. Git: uncommitted (the PM commits).
- Configuration audit: not applicable; no operational value touched (the retained literals `STOP_WAIT_S`, `POLL_S`, `WAKE_TIMEOUT_S` are `test-only` and unchanged).

## Noticed, not done

- `tests/gpu_pass/fake_hub.py` (`FakeHub`): a failure while starting its second serving thread in `__init__` would leave the sockets open, and `close()` calls `shutdown()` without a bound. No global thread scan. Not changed (different lifecycle, out of scope).
- The prescribed base temp `.tmp/td9/bt` makes `tests/concepts/test_s3_overlap.py::test_fault[*]` exceed the 259-character Windows limit; a shorter base temp passes.

## Handoff

- **Current status:** done and verified on the final bytes; nothing committed.
- **What was already done:** F9 fixed with a serving-event handshake; concepts fixture moved to `stop_all`; 4 new tests; 6 mutants killed; mypy on both platforms and ruff clean; suite 1441 passed, 1 skipped (2 path-length errors cleared by a shorter base temp).
- **What the next agent must do:** the PM reviews and commits; CI on both platforms is `not_run`.
- **What must not be repeated:** do not close the listening socket from the launching thread once a serving thread may exist; do not scan threads by name in a fixture; do not use a long base temp for `tests/concepts` on Windows; run one test command at a time on the shared machine.
