# T-CIFIX-42: `tree_stopped` true after a clean exit on CI (windows 3.12, run 43347539370)

Kind: code. R-IDs: R-034, R-040. Worktree `.tmp/worktrees/tcifix42` (from main `b3ee4b3`). Step 0: the brief fixed scope, budget and
method (root cause first, then fix once) and asked for no plan stop; no open question. Builds on T-CIFIX-39 (`_wait` POSIX race,
not redone).

## Configuration impact

No user-facing value added, changed or hardcoded. New literals in `winjob.py`: `JOB_OBJECT_BASIC_PROCESS_ID_LIST = 3`
(`protocol-bound`, Win32 info class) and `PID_SLOTS = 2` (`protocol-bound`: capacity of a query buffer; a longer list fails the
query and counts as alive). No wait bound added (the fix waits for nothing; `kill_wait_s` is unchanged). No `configs/` or pinned
file changed: no config-key, sweep or digest-pin run.

## Root cause (experiment on this machine, Windows, plus Win32 docs)

**The job's `ActiveProcesses` count lags the root's process-handle signal.** After `WaitForSingleObject` on the root handle
returned, `QueryInformationJobObject(BasicAccounting)` still reported `ActiveProcesses == 1` for 0.2 to 13 ms, and the job's
PID list named only the root itself (or was already empty). `_teardown` read `container.alive()` at that instant: True, so it
issued `TerminateJobObject` to nothing and returned `killed=True` -> `tree_stopped` True with `outcome exit, returncode 0, gone True`
(exactly the CI tuple).

Evidence: probe `probe_lag2.py` (not committed; 8 threads, 8 CPU burners, `cmd /c exit 0` children): 6 of 1200 readings had
active 1 right after the wait, 0 with a non-root PID (ids equal to the root PID or empty). Probe `probe_runchild.py` (the real
`run_child`, same load): **12 of 1200 calls returned `('exit', 0, True, True)`**, the CI signature, before the fix. Idle or with
8 threads and no burners: 0 of 380 (the window needs CPU contention, which fits one failure in many CI runs on 2-core runners).
Documentation: the Job Objects page documents `ActiveProcesses` as the count of running processes but states no ordering against
the process object's signal (class: documented for meaning, experiment for the ordering). No Microsoft source for the order was
found; it is not claimed.

Excluded: (a) another process in the job (conhost, interpreter helper, launcher): the PID list held only the root PID in all 6
samples, and a console-less (DETACHED_PROCESS) run also showed 0; (b) a test-only artefact: the lagging read is in product code
(`_teardown` -> `Job.alive`), reproduced by `run_child` itself; (c) a failed query (`active()` None -> fail closed): the count read
was 1, not an error. Local note: this machine's `.venv` python is a launcher (two processes per child), which masks the count-1
shape; CI uses a plain interpreter.

## Class audit (every read of `alive()` / the job count)

- `process._teardown` first read (`running = container.alive()`): the defect; fixed through `Job.alive`.
- `process._teardown` loop `while container.alive()` (after the kill and the reap): polls to the deadline, so the lag only costs
  milliseconds; with the fix it is also free of the root.
- `stop_recorded`, `wait_gone`, `is_same_process`: read the process identity (`OpenProcess` + `GetExitCodeProcess`, `/proc`),
  never the job count: not affected. `_wait`/`_exited`: read the root's own handle: not affected.
- POSIX `_Group.alive`: `_group_members` skips zombies, so the exited root is never counted: no lag, not affected.
- `tools/agent-workflow` (`cli_worker.py`): no job-count read (grep for `ActiveProcesses`/`.active()`/`.alive()` in `tools`, `src`,
  `tests`: only `process.py`, `winjob.py` and the test doubles).

## Fix (once, where the defect is)

`src/curation/review/winjob.py`: `Job.alive()` returns True when the count is above 1; at exactly 1 it is True unless every child of
the scope has exited AND the job's PID list (`JobObjectBasicProcessIdList`) names no process other than those children (a live
descendant is always in that list). A failed query, a running child or a list that does not fit (the query fails) all give True
(fail closed). So an exited root is never a "process left behind", and a real grandchild still gives `tree_stopped` True (its
PID is in the list). Nothing is waited for, nothing retried, no assertion loosened. `process.py`: only the `Container.alive`
docstring.

## Tests (Windows 3.12, labelled double `lagging_count`: the count reads 1 as measured)

- `test_a_root_that_exited_but_is_still_counted_by_the_job_is_not_a_process_left_behind` (the CI case through `run_child`).
- `test_a_live_descendant_is_still_alive_when_the_job_count_also_lags` (a real grandchild; count forced to 1: still alive; then
  killed and the scope empties). The existing `test_a_descendant_the_child_leaves_behind_...` keeps passing (`tree_stopped` True).
- `test_a_root_that_still_runs_is_alive_whatever_the_job_count_reads` (running root, count 1).

## Checks (once, final bytes, `-n 2`, through `test_slot.py`)

- `pytest tests/review -n 2 -q`: **317 passed, 3 skipped** (was 314 + 3 new).
- `ruff check src/curation/review tests/review`: All checks passed. `ruff format --check`: 22 files already formatted. `mypy` on
  `winjob.py` and `process.py`: no issues. `eol_check --fix`: clean.
- **Loop of the CI test, 30 runs, idle machine** (`loop_pytest.py`): before the fix 0 failed of 30; after the fix 0 failed of 30.
  (It cannot fail on an idle machine: the race needs CPU load; this is stated, not hidden.) **Stress probe** (`run_child`, 8
  threads, 8 burners, 1200 calls): before **12** not-clean, after **0**.
- Mutants (`-o pythonpath=<mutant src>`, scratch copies): M1 `alive` back to `count > 0`: killed (CI-case test). M2 drop the
  count-1 branch (`count > 1`): killed (descendant test). M3 skip the "child still running" check: first SURVIVED (the local venv
  launcher gives count 2 for a running root), so the running-root test was added; killed after. M4 ignore the PID list: killed
  (descendant test). 4 of 4 killed after the added test.

## Pre-mortem of the new code

- **POSIX:** untouched (`_Group.alive` skips zombies; `winjob` is imported on Windows only). Nothing to fail; the POSIX cases
  cannot run here (`not_run`, below).
- **Windows under load:** the exemption is evaluated per read, so a count that is 1 for longer than 13 ms still resolves
  correctly (the list decides, not time). If the list lags in the other direction (the root listed after the count dropped): the
  count is then 0, no query. If a grandchild exits at the same instant as the root: it is either listed (alive, a kill to
  nothing as before) or not; no worse than before.
- **A dead grandchild still listed** (its process object kept alive by a handle) with count 1 and a lagging root: two listed
  PIDs, not all ours: treated as alive, a harmless extra kill and `tree_stopped` True, exactly today's behaviour (not a new
  failure; not seen in the probes).
- **PID reuse:** the root handle is held until `close`, so the PID cannot be reused while the list is compared.
- **Test fragility:** the three tests force the count through a labelled double, so they do not depend on timing; the
  descendant test waits on a pidfile (30 s) and the scope-empty check is a polled 10 s deadline.

## Configuration audit

| Row | Value | Class | Config / example profile | Override test | Refusal test |
|---|---|---|---|---|---|
| `review.agents.kill_wait_s` (teardown budget) | profile value | configurable | existing, unchanged | existing | existing |
| `JOB_OBJECT_BASIC_PROCESS_ID_LIST = 3` | new | protocol-bound | n/a | n/a | n/a |
| `PID_SLOTS = 2` | new | protocol-bound (buffer capacity; overflow = alive) | n/a | n/a | the descendant test (list of 2 foreign PIDs) |

No hidden default, ignored setting or unclassified literal in the changed path.

## not_run

- Linux/POSIX cases (ubuntu CI jobs): not run here; the change does not touch the POSIX branch (reasoned from source above).
- Full-suite and config suites: not applicable (no `configs/` or pinned file changed).

## Noticed, not done

- N170 could take one row for the lag measurement (experiment; no Microsoft source for the ordering): proposed, docs once at acceptance.
- `.venv` python on this machine is a launcher (two processes per child): local runs never show count 1 for a running root.

## Handoff labels

- **Current status:** fix, three tests and checks done in worktree `tcifix42`; uncommitted (the PM commits). Scratch under `.tmp/tcifix42/` removed except this file.
- **What was already done:** T-CIFIX-39 (`_wait` recheck) is untouched and still passing; this task found a second, separate race (job count lag).
- **What the next agent must do:** commit; on the next CI run confirm windows 3.12 `tests/review` green; optionally add the N170 row.
- **What must not be repeated:** do not loosen the `tree_stopped` assertion, do not add a sleep or retry around `alive()`, do not wait for the count: the PID list decides.
