# T-CIFIX5: CI run 44479574318 (commit e1b9f8d) red on Windows only

Decision 76: defects CI reveals in this repository's code are fixed unasked. Decision 347 applies if a fix touches the paid-call ledger or journal code.

## Observed (from `gh run view 44479574318 --log-failed`)

| Job | Result | Failure |
|---|---|---|
| tests (windows-latest, 3.11, pipeline) | failure | `experiments/aesthetic/test_qjudger_anthropic.py::test_one_ledger_is_cumulative_over_smoke_and_pilot_and_stops_at_exactly_the_budget`: `PermissionError: [WinError 5] Access is denied` on `...popen-gw0\test_one_ledger_is_cumulative_0\calls.json` |
| tests (windows-latest, 3.12, pipeline) | failure | the same test plus `test_requests_in_flight_are_all_counted_before_they_are_sent_and_the_budget_holds` (same `PermissionError` on `calls.json`), `test_failure_with_requests_in_flight_saves_answers_and_sends_nothing_new` (`assert 2 == 3`), `test_a_unit_waiting_to_retry_sends_nothing_after_another_unit_stopped_the_run` (`assert 1 == 2`); a `ConnectionAbortedError [WinError 10053]` in the log |
| tests (windows-latest, 3.12, profile) | failure | the step "Tests of profile" timed out after 20 minutes (3.11 profile passed) |
| every ubuntu job, the other Windows jobs | success | |

The previous CI runs 44445801895 (`31a0147`) and 44436824327 (`f14710b`) were green; T-QJCLOUD (merged `9138550`), T-P3BATCH5, T-AESAADB part 2 and T-AESFLAG landed since.

## Invariants (paid-call code)

- The ledger counts every attempt before it is sent and is never exceeded under concurrency or restart; an answered paid call is never lost; an unsent item is re-asked.
- A fix may not weaken a test's assertion to pass; a test-only race is fixed in the test harness, a product race in the product.

## Configuration impact (no new setting)

No `configs/` key and no profile key is added or changed, so the configs sweep and `tests/profile/test_config_key_effect.py` are not run (not applicable); no digest-pinned input changed. The reader's lock wait reuses the existing `qjudger.timeout_seconds`, the value `_admit` already uses for the same lock.

| Literal / value in the changed path | Class | Note |
|---|---|---|
| `wait_seconds=cfg["timeout_seconds"]` in `judge_pilot` (two reads) | configurable | existing validated profile value; non-default override and refusal covered by `test_pilot_reads_the_ledger_under_its_lock_and_refuses_while_another_run_holds_it` (timeout 1.0, refused after the wait) |
| `".lock"` suffix in `read_ledger_calls_locked` | protocol-bound | the same name `_admit` uses; a test holds that exact file |
| `wait_seconds=20` in the test double | test-only | far above one admission; barrier wait is also 20 |
| `0.2 / 0.3 / 1.0` waits in the new tests | test-only | |

## Root causes (S31; written before any fix)

**Step 0 / unknowns:** none blocking. Plan: (1) ledger race, (2) timeout evidence, (3) sibling sweep, (4) tests, mutants, 20-run loop, lint.

### 1. `PermissionError [WinError 5]` at `qjudger_client.py:131` (`os.replace(calls.json.new, calls.json)`)
- The CI traceback (3.12) shows the writer: `_admit` -> `os.replace`. The other opener of `calls.json` in those tests is the test double: `serving().do_POST` -> `_ledger_now` -> `read_ledger_calls` (plain `read_text`) at every request receipt, under `double.lock` only, never under the ledger's file lock. A Python read handle on Windows has no `FILE_SHARE_DELETE`, so replacing the target while it is open is refused. Workers admit and send concurrently (concurrency 2-3), so one worker's `os.replace` meets the server thread reading another worker's request.
- The two assertion failures (`2 == 3`, `1 == 2`) follow from the same race, not from a separate ordering assumption: the refused replace raises in that unit's `_admit`, `stop` is set and the unit sends nothing, so `len(double.seen)` is one short. The `10053 ConnectionAbortedError` is the server answering a client that already stopped.
- Production exposure: `_admit` reads and replaces under `owned_lock(<ledger>.lock)` (flock / msvcrt, per open description, so it also excludes threads). But `judge_pilot._judge_pilot` reads the ledger (`ledger_before`, `ledger_after`) with the plain unlocked reader while another run may share the ledger (stated in `_admit`). On Windows that unlocked read can make the other run's replace fail (its paid run stops; no overcharge, the replace precedes the send) or fail itself against a replace in progress. Harness race = the cause seen in CI; the unlocked production reader is the same race class and is fixed too.
- Fix: `read_ledger_calls_locked` (the reader takes the ledger lock, wait = existing `qjudger.timeout_seconds`); `judge_pilot` uses it; the test double's `_ledger_now` uses it and loses its swallow-and-retry loop. No new constant, no weakened assertion.

### 2. 20-minute timeout of Windows 3.12 `profile`
- Not a hang: the log shows a progress line of 72 tests about every 30 s up to 99% (07:55:06) and 13 more tests at the cut (07:55:43). Same tree, same count in every run: `tests/profile` = 2247 passed, 3 skipped.
- pytest-reported durations of that tree: this run win3.12 cut at >1200 s, win3.11 1008 s, ubuntu3.11 1173 s, ubuntu3.12 875 s; run 44445801895: win3.12 443 s, win3.11 791 s, ubuntu3.11 729 s, ubuntu3.12 795 s; run 44436824327: win3.12 677 s, win3.11 695 s, ubuntu3.11 459 s, ubuntu3.12 785 s. The same unchanged tree spans 443-1173 s (2.6x); `git diff --stat 31a0147 e1b9f8d -- tests/profile` is empty.
- Verdict (hang vs slowness): slowness; see the proposal below. Runner slowness, not this repository's tests growing. The step cap (`ci.yml` line 210, 20 min) leaves ubuntu3.11 at 19m33 of 20. Applied by the PM (PM decision pending user review): the shard step `timeout-minutes` 20 to 25 and the tests job 30 to 35 (install headroom); the alternative was splitting `tests/profile` into two shards.

### 3. Sibling sweep (same race class, ledger and journal code of `experiments/aesthetic/`)
- `dataset_fetch.py` download ledger: read once and replaced only inside one `owned_lock` held for the whole run, no other reader: clean.
- `judge_pilot._atomic_write` journal units: distinct files per unit, written by worker threads; no reader runs concurrently (`_load_units` reads before scoring): clean. Tests read the journal or ledger only after `score` returns (`test_qjudger_client.py` ledger read, `test_qjudger_anthropic.py` final reads): clean.
- `judge_pilot` ledger reads: the only unlocked production reader, fixed above. `test_qjudger_anthropic.py` double: fixed above.

## Changes
- `qjudger_client.py`: `read_ledger_calls_locked`. `judge_pilot.py`: both ledger reads use it with `cfg["timeout_seconds"]`.
- `test_qjudger_anthropic.py`: `_ledger_now` reads under the lock (retry loop removed); new `test_double_reads_the_ledger_only_while_no_admission_is_in_progress`.
- `test_qjudger_client.py`: Windows-only mechanism test (an open read handle makes `_admit`'s replace raise `PermissionError`; skipped off Windows), locked read waits for a writer in its critical section, locked read refuses after the wait and reads 0 without a ledger.
- `test_judge_pilot.py`: pilot refuses while another run holds the ledger lock and waits when it is held briefly; `ledger_after` waits for a sharing run's admission (7 -> 9).

## Evidence
| Check | Result |
|---|---|
| Importing tests, `-n 2` through `test_slot.py` (anthropic, client, judge_pilot) | 153 passed, 2 skipped (the existing "symbolic links are unavailable" skips), 20 consecutive runs (loop script in `.tmp/T-CIFIX5/`, since `pytest --count` is not installed); ruff formatting of two test files (whitespace only) landed during the loop, after run 1 |
| Other importers (`test_locking`, `test_score_cli`, `test_config_effect`, `test_config_stage_effect`) | 123 passed |
| Mutants (8, scratch copy, changed lines): reader without lock, reader ignoring wait, reader locking another file, pilot before/after read unlocked, double unlocked, double without wait, pilot wait fixed at 0 | 8 killed, each by a real assertion failure (not a collection error) |
| `ruff check`, `ruff format --check`, `mypy` on the 5 changed files | All checks passed; 5 files already formatted; no issues found in 5 source files |
| Deterministic repro | `test_an_open_read_handle_makes_the_admission_replace_fail_on_windows` shows the mechanism; the lock-ordering tests above fail on the mutants (equivalent to the unfixed code) |
| Configs sweep, `test_config_key_effect.py`, digest-pin suites | not applicable: no `configs/` key and no pinned digest input changed |

## Configuration audit
No user value is added; the one reused value is audited in the Configuration impact table, with its override and refusal tests.

## Not run / not done
- CI itself was not re-run (forbidden). Whether the Windows CI runner turns green is `not_run` until the PM's next CI run.
- `.github/workflows/ci.yml` edited by the PM after the worker's handoff: step cap 25 min, job cap 35 min (`tools/ci/tests/test_workflow_and_assert.py` 15 passed).
- Reviews: Gemini Flash PASS (P3: this file contradicted the diff, fixed here); Opus PASS (`.tmp/pm-state/reviews/cifix-rv.md`), open P3: a missing ledger directory now raises a bare `FileNotFoundError` from the lock at `experiments/aesthetic/qjudger_client.py:79` instead of reading 0.
- The 3.12 Windows ordering failures were reasoned from the log plus the mechanism test, not reproduced on this Windows machine before the fix (the local run does not hit the race on its own).

## Noticed, not done
- A reader outside this repository (antivirus, indexer) could still briefly hold `calls.json` open on Windows; no evidence of it, so no retry was added.

## Handoff labels
- **Current status:** fix implemented and verified locally on Windows; uncommitted in worktree `cifix`.
- **What was already done:** root causes, locked reader, harness fix, 5 new tests, 8 mutants killed, 20-run loop, lint clean, importing suites green.
- **What the next agent must do:** the PM reviews the diff, commits, and decides on the profile step timeout (25 min or split); then let the next CI run confirm the three Windows 3.12 failures are gone.
- **What must not be repeated:** do not re-add a swallow-and-retry loop in the test double, and do not read the ledger without its lock while a client may be admitting.
