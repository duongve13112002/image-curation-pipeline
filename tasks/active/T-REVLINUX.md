# T-REVLINUX: no orphan review-run child on Linux (decision 475)

## Brief header

- Kind: code. R-IDs: R-034, R-040. Decisions 464, 470, 474, 475. Lead: T-HANG re-review 2 finding 1 (L1) and finding 3 (docs).
- Worktree `.tmp/worktrees/revlinux` (branch revlinux, base 790406ff). User-approved scope: Step 0 then build without stopping.

## Step 0 (before any edit)

Unknowns (resolved by reading current bytes, no question blocks the build):
1. How the hard supervisor holds children: `cancel.children.starting(kind, label)` lists a start before it happens; `Slot.adopt(handle)` captures the handle; the forced exit (`Children.close`, `Children.sweep`) kills every listed child by handle; `cancel.outstanding` lists it at the second press. Source-verified `src/curation/cancel.py:351-748`.
2. Parent-death mechanism already in the project: `cancel.contain_children` (hard entry, `cli/main.py:439`) selects PDEATHSIG on Linux, the Job Object on win32; `cancel.external_argv(argv)` wraps an executable in a fresh interpreter that arms `prctl(PR_SET_PDEATHSIG, SIGKILL)`, checks its parent and `execv`s the target (same PID). Used by `gpu_pass/devices.py`, `timing.py`. Outside the hard entry it returns `argv` unchanged.
3. Today's review child: win32 is created inside a per-call kill-on-close job (covered). POSIX `_Group.spawn` (`review/process.py:265-275`) uses `start_new_session=True` only: not listed with `cancel.children`, not parent-death-bound. The identity record (`on_start`, `review/run.py:624`) runs after the spawn.
4. Conflict to avoid: the registry's observer calls `handle.wait()` and would reap the root early; the runner sweeps the group BEFORE it reaps (the group id must stay reserved). So the registered handle must observe exit without reaping.
5. Which questions remain for the user: none blocking (see Questions).

Plan (smallest change, POSIX `_Group` only, Windows path untouched):
1. `_Group.spawn`: resolve `argv[0]` the way `Popen` would (the child's `PATH`, or relative to `cwd`), pass it through `cancel.external_argv` (PDEATHSIG guard at the Linux hard entry; unchanged elsewhere; `Uncontained` is an `OSError`, so a refused launch is `spawn_failed`), and spawn inside `cancel.children.starting("review agent", <name>)`, adopting a `_Custody` handle right after `Popen` returns, so the child is listed before `on_start` (the identity write) can run.
2. `_Custody`: `wait`/`poll` use `os.waitid(..., WNOWAIT)` (no reap); `kill` is `killpg(pgid, SIGKILL)` while the root is not reaped (whole group, like `_Group.kill`).
3. Tests in `tests/review/test_rvw_hard_exit.py`: Linux-only reproduction (stub provider under the hard entry, stalled identity write, forced `os._exit`, child gone within cutoff plus slack); control (normal stop ends the child, both platforms); registration before the identity write (both platforms).
4. Docs: `docs/execution.md` gap sentence removed; module docstring; new note N211; N170 row; note index.

Finish line: the three tests pass here (Linux one `not_run` on win32 with a skip reason), importer sets green, 3-10 mutants killed, ruff/format/mypy (win32, linux) clean on changed files.

## Task brief

See the PM message of 2026-11-24 (T-REVLINUX).

### Research required before code

Done: `review/process.py`, `review/run.py:604-633`, `cancel.py` (registry, containment, guard), `cli/main.py:439`, `docs/execution.md:74`, N170, `tests/review/test_rvw_process.py`.

### Configuration impact

No new profile key, no changed key, no new typed timeout. The change reuses `agents.kill_wait_s`, `timeout_s` and the existing forced cutoff unchanged. Retained literals introduced: the registry kind `"review agent"` (protocol-bound: a report label), `os.WNOWAIT`/`WEXITED`/`WNOHANG`, `CLD_EXITED`, `SIGKILL` (protocol-bound). Test-only: the test slack and sleeps.

## Completion report

Progress: step 1 fix in `review/process.py` done; step 2 tests done (4 pass, 2 skip on win32); step 3 docs done; step 4 mutants not finished (slot queue, below).

Behaviour: on POSIX, `_Group.spawn` resolves `argv[0]` as `Popen` would, wraps it with `cancel.external_argv` (PDEATHSIG guard at the Linux hard entry; argv unchanged elsewhere), and spawns inside `cancel.children.starting("review agent", name)`, adopting a `_Custody` handle (non-reaping `waitid(WNOWAIT)` observe, `killpg` kill while unreaped) before `on_start` runs. Windows Job path untouched. `docs/execution.md` gap sentence replaced; N211 added and indexed; N170 residual row updated.

Checks (exact):
- `ruff check` (changed .py): `All checks passed!`; `ruff format --check`: `2 files already formatted`; mypy `--platform win32` and `--platform linux`: `Success: no issues found in 2 source files`. `curation` import origin: the worktree `src/curation/__init__.py`.
- Importer set (tests/review, test_hang_bounds, test_unbounded_waits, cli/test_fix3_structure, cli/test_curate_fup3, cli/test_curate_modes, cli/test_decide_e2e, decision/test_s8_rootfree, ground_truth/{test_cli_profile_path,test_keyword_review,test_review_truth,test_silver}, profile/test_t013c_profile, vlm/test_hang_dispatch): `916 passed, 5 skipped in 225.30s`.
- New file first version: `4 passed, 2 skipped` (skips = Linux reproduction, reason shown).

not_run:
- Linux reproduction `test_a_forced_exit_during_a_stalled_identity_write_leaves_no_review_child[sweep|exit]`: win32 host; runs on CI `ubuntu-latest`.
- Linux-only mutants (unguarded launch, `_Custody.kill` reap check, `_observe` returncode shortcut): not_run on win32.

QA feedback round (2026-11-24):
- Step 1, rerun of `test_rvw_hard_exit.py` on the bytes left by attempt 1: `4 passed, 2 skipped in 4.46s` after about 455 s in the slot queue.
- Step 2, mutants on a scratch copy loaded by a pytest plugin (`.tmp/revlinux/mutants-report.txt`): M3 no argv restore, M4 no adopt, M5 drop resolution were killed. M1 no separator branch survived because on win32 `/` is `os.altsep`, so `sub/tool` still took the branch. M2 parent PATH survived because this process's PATH found the same python. Two test cases were added to `test_the_executable_is_resolved_as_popen_would_resolve_it`: a native-separator relative name, and a tool only the child's `PATH` names. After that, ruff, format and mypy (win32, linux) were clean; the final file gave `4 passed, 2 skipped in 5.04s`; M1 and M2 were rerun and killed (`1 failed, 3 passed, 2 skipped`). Result: 5 of 5 killed.
- Step 3: not needed. Only the test file changed and `src/` bytes are unchanged since the 916-passed importer run.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Hard-supervisor registry | `src/curation/cancel.py:351-748` | raw | `starting` lists before start, `adopt` captures, `sweep` kills by handle; no pidfd for a non-Popen handle, so `handle.kill()` is used | source-verified |
| Parent-death guard | `cancel.py:780-856` | raw | `external_argv` guard arms PDEATHSIG and `execv`s, same PID; unchanged argv outside hard entry; `Uncontained` is OSError | source-verified |
| PDEATHSIG across execve/setsid, thread semantics; waitid WNOWAIT | man pages (N170 sources), N211 | not re-read (no network) | as N211 | documented / assumption (setsid) |
| `start_new_session` on win32 | installed CPython 3.12.10 (N170), test run | experiment | ignored on win32; `_Group` runs there in the test | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Kill wait, call timeout, forced cutoff | `agents.kill_wait_s`, provider `timeout_s`, `runtime.teardown_timeout_s` (unchanged) | existing | existing | existing tests (unchanged) | configurable |
| Registry kind `"review agent"` | none (report label) | n/a | n/a | n/a | protocol-bound |
| `WEXITED`, `WNOWAIT`, `WNOHANG`, `CLD_EXITED`, `SIGKILL` | none | n/a | n/a | n/a | protocol-bound |
| Refused launch when containment is inactive | `cancel.contain_children` state | `Uncontained` -> `spawn_failed` | n/a | existing `external_argv` tests | safety-bound |
| `CUTOFF_S`, `SLACK_S`, stub sleeps | test file | n/a | n/a | n/a | test-only |

## Handoff

- **Current status:** fix, tests and docs are done; lint, format and mypy are clean; the importer set and the final new test file pass on win32; mutants: 5 of 5 killed. Only the Linux reproduction and the Linux-only mutants are not_run (win32 host; CI `ubuntu-latest`).
- **What was already done:** Step 0; `review/process.py` (`_Custody`, `_resolve`, registered and guarded `_Group.spawn`, docstrings); `tests/review/test_rvw_hard_exit.py`; `docs/execution.md`; N211 plus the index entry; N170 row.
- **What the next agent must do:** confirm the Linux reproduction on CI `ubuntu-latest`; delete `.tmp/revlinux/mutants-report.txt` after review.
- **What must not be repeated:** do not run the whole importer set again (it passed on the current source bytes; only the new test file changed after it); do not call `subprocess.run(timeout=600)` around `test_slot.py` while the shared slot is busy.

Noticed, not done: descendants of a root that the parent death signal kills (an abrupt SIGKILL of the launcher, with no sweep) stay (stated in N211 and N170); a fix would need a subreaper, which is out of scope.

## Fix round 1 (review 2, Gemini Carbon: F1, F2 P2; F3-F5 P3)

### Step 0: root cause (S31)

- **F1 root cause.** `run_child` guarantees `_teardown` only for statements after `container.spawn` returned. The branch moved fallible custody work (`slot.adopt` -> `Children.adopt` -> `Child.capture`) inside `_Group.spawn`, after `Popen`, so a child exists before the guarantee starts and the caller never receives its handle. Second half: `Child.capture` publishes `handle` before its last fallible step (the observer thread start), so `starting`'s `finally` cannot tell a failed adoption from a finished one.
- **F2 root cause.** `_Custody` is the handle of the whole process group, but it answers "exited" (`poll`, `wait`) from the root alone. Every supervisor consumer of `Child.code` (kill, signal, sweep wait, forget) reads that as "nothing left to kill", which holds only for a single-process handle.

### Class audit (a): statements between `Popen` returning and the teardown guarantee (`f23acc46`)

| Site | Can raise | Teardown and reap still happen on `f23acc46`? |
|---|---|---|
| `process.py:340` `self._pgid = proc.pid` | nothing | n/a |
| `process.py:342` `_Custody(proc)` | nothing (attribute stores) | n/a |
| `cancel.py:571-572` `Slot.adopt` | what `Children.adopt` raises | no |
| `cancel.py:478-483` `capture`: `pidfd_open` | `OSError` (not reached for `_Custody`: not a `Popen`; reached for sampler/probe `Popen` handles) | review: n/a; if reached, `run_child` would return `spawn_failed` with the child running and no teardown |
| `cancel.py:484` publish pid/handle/state | nothing | n/a |
| `cancel.py:485-486` `self.kill()` when revoked | nothing (flag and event stores) | n/a |
| `cancel.py:487` `_thread.start_new_thread(self._observe)` | `RuntimeError` | **no**: group not killed, root not reaped, `START_FAILED` not set (handle already published), `_signal` thread left waiting (F1a) |
| `cancel.py:697-704` `Children.adopt` closed admission | `Cancelled` (after `child.kill()`, asynchronous) | **no**: kill only requested, root never reaped, group members not confirmed gone (F1b) |
| `cancel.py:673-679` `starting` `finally` | nothing new | sees a handle: no `START_FAILED` |
| `process.py:343` `return proc`; `process.py:526` assignment | nothing | n/a |
| `process.py:527-530` `except ContainmentError / OSError / ValueError` | returns `spawn_failed` | an `OSError` raised after `Popen` would be reported as a spawn failure with a live child |
| `process.py:531-532` `outcome = EXIT`; `try:` | nothing | guarantee starts here |
| `winjob.py:385-404` `Job.spawn` (comparison) | `_WinChild`, `append` | **yes**: `_owned(release, drop_unowned)` is registered before `CreateProcessW`, the child is inside the job from creation, and `run_child`'s `finally: container.close()` closes the job (kill on close); no zombie to reap on Windows |

### Class audit (b): where the supervisor treats a review child as finished

| Site | Reads | Live group member can remain on `f23acc46`? |
|---|---|---|
| `process.py:262-275` `_Custody._observe` (`poll`, `wait`) | root `waitid(WNOWAIT)` | **yes**: the source of the defect |
| `cancel.py:516-519` `Child._observe` `handle.wait()` -> `code` | `_Custody.wait` | yes (inherits) |
| `cancel.py:530` follow-up `exit_code(handle)` | `_Custody.poll` | yes (inherits) |
| `cancel.py:440` `_signal` returns when `code is not None` | `code` | yes: no `killpg` |
| `cancel.py:555` `Child.kill` issues only while `code is None` | `code` | yes: F2 |
| `cancel.py:724-729` `sweep` wait loop | `code` | yes: stops waiting |
| `cancel.py:739-747` `sweep` report lines | `exit_code()`, `kill_returned` | reports only (no kill decision); wrong only through `code` |
| `cancel.py:611-630` `_forget_finished` | `exit_code()` | yes: drops the record, so a later sweep cannot see it |
| `cancel.py:417` `_publish` exit-record `exited` bit | `code` | report only, wrong through `code` |
| `process.py:288` `_Custody.kill` `returncode is None` | the runner's reap | no: the runner reaps only after its own group kill (`_teardown`); afterwards the id is not ours (F3 is the race inside this row) |
| `process.py:272` `ChildProcessError` -> `returncode` | the runner's reap | same as the row above |

### Fix (one per class)

- **(a)** `_Group` keeps the root it started (`root`) from the instant `Popen` returns; `run_child` catches every exception of `spawn` and, when the scope has a root, runs `_teardown` on it (kill the group, reap, check empty, bounded by `kill_wait_s`) and re-raises, as it already does for an `on_start` failure; only an exception with no root becomes `spawn_failed`. `Child.capture` publishes the handle and starts the observer under `publications`, and rolls the publication back (closing a pidfd it opened) when the thread start fails, so `starting` records `START_FAILED`; the revoked kill runs after the commit.
- **(b)** `_Custody` answers "exited" only when the root has exited AND its group holds no live member, while the root is unreaped (after the runner's reap the id is not ours: the reap's code is the answer). `wait` polls the group every `POLL_S` after the root exit; `poll` answers None while a member lives.
- F3: not fixed, reason below. F4, F5: fixed (small).

### Progress

- Step 1: RCA and class audit written (above). Step 2: fix in `process.py` (`_Custody._observe` / `_root_code`, `_Group.root`, `run_child` spawn handler, `_resolve` abspath, `_is_path`, empty-command and guard refusal) and `cancel.py` (`Child.capture` publish-with-observer and take-back). Step 3: tests; lint, format, mypy clean. Step 4: old-code check, 8 mutants, importer set.

### Findings handled

| Finding | Result | Where |
|---|---|---|
| F1 (P2) | fixed: every exception of `spawn` after the root exists ends (group kill), reaps and checks the scope within `kill_wait_s`, then re-raises; a failed observer start takes the adoption back, so `starting` records `START_FAILED` and releases the kill thread; a pidfd it opened is closed | `process.py` `_Group.__init__`/`spawn`, `run_child`; `cancel.py` `Child.capture` |
| F2 (P2) | fixed: `_Custody` answers exited only once the root exited and its group holds no live member (while unreaped); every supervisor reader of `code` (audit b) inherits it | `process.py` `_Custody._observe` |
| F3 (P3) | **not fixed**: closing the window needs the reap and the supervisor kill under one lock; the reap is `Popen.wait`, whose own serialization is the private `Popen._waitpid_lock` (CPython internals), or a reap routed through `_Custody`, which changes the `Container`/`Child` protocol of all callers. The window is the microseconds between `waitpid` and `returncode`, and a hit needs the kernel to hand the same PID to a new group leader inside it (sequential PID allocation: a full wrap). Recorded as a residual | - |
| F4 (P3) | fixed: a relative path is made absolute against `cwd`; under the guard an unresolved bare name is refused (`FileNotFoundError` -> `spawn_failed`) instead of being searched on this process's PATH; an empty command is `spawn_failed` (`ValueError`), as on Windows | `process.py` `_resolve`, `_Group.spawn` |
| F5 (P3) | fixed for `execution.md:74` (exit counts only an empty group; a listing failure ends and reaps), `:77` (POSIX review calls refused as `spawn_failed`), `:94` and N170:40 (Linux hard entry: the root ends with the launcher, descendants stay). Not changed: the claim that a first-press stop during a stalled identity write ends by the death signal only; not verified on current bytes in this round | `docs/execution.md`, N170 |

### Tests (fix round 1)

- New or changed in `tests/review/test_rvw_hard_exit.py`: `early` mode of the Linux launcher test (F2: the root exits, the descendant runs, a forced sweep kills it); `test_a_fault_after_the_start_in_the_posix_scope_reaps_the_child_and_records_the_start[thread|closed]` (both platforms; F1); `test_a_fault_after_the_start_kills_the_whole_group[thread|closed]` (Linux only, skip reason given); `test_the_custody_counts_the_child_as_exited_only_when_its_group_is_empty` (both; F2); `test_an_empty_command_is_a_spawn_failure_in_the_posix_scope`, `test_under_the_guard_a_name_not_on_the_childs_path_is_refused` and a relative-cwd row in the resolve test (F4).
- On `f23acc46` sources (scratch copy, `-o pythonpath=` pointing at it): the 6 platform-neutral new tests fail, the 3 earlier ones pass (`6 failed, 3 passed, 5 skipped`). On the fix: `9 passed, 5 skipped`.
- Mutants (scratch copy, `.tmp/f1/mutants-report.txt`): 8 of 8 killed (no teardown of a started root; root not kept; handle not taken back; poll ignores the group; group asked after the reap; relative resolved path; no empty-command guard; no guard refusal).
- `ruff check`, `ruff format --check`, `mypy --platform win32` and `--platform linux` on the 3 changed Python files: `All checks passed!`, `3 files already formatted`, `Success: no issues found in 3 source files` (twice).
- Importer set once after the last fix (`tests/review/`, every `test_*.py` that imports `curation.cancel` or `curation.review.process`, `tests/test_unbounded_waits.py`, `tests/cli/test_fix3_structure.py`; `-n 2`, through `test_slot.py`, free RAM 13.6 GB, commit 18.4 GB): `967 passed, 11 skipped, 2 warnings in 1122.52s`. `tests/test_hang_bounds.py` with `PYTHONPATH` unset: `23 passed in 16.30s`.
- `not_run`: the Linux reproduction (`[sweep|exit|early]` launcher modes, the Linux group-kill tests) on this win32 host; CI `ubuntu-latest` runs it (batch CI 28/11). The configs sweep, `test_config_key_effect` and the digest-pin suites: no `configs/` key, comment or pinned digest input changed.

### Configuration audit (fix round 1)

No new or changed profile key. Retained literals in the changed lines: `POLL_S` (existing, safety-bound), `errno.ENOENT` (protocol-bound), the refusal texts (protocol-bound, report text), test sleeps and the 30 s ready wait of the doubles (test-only). `kill_wait_s` (configurable, existing `review.agents.kill_wait_s`) now also bounds the post-start failure teardown; its existing override and refusal tests are unchanged.

### Handoff (fix round 1)

- **Current status:** F1, F2, F4, F5 fixed; F3 recorded as a residual with its reason; tests, old-code check and 8/8 mutants done on win32; Linux paths `not_run` (CI `ubuntu-latest`).
- **What was already done:** RCA and class audit; the fix in `review/process.py` and `cancel.py`; tests in `tests/review/test_rvw_hard_exit.py`; `docs/execution.md` and N170.
- **What the next agent must do:** confirm on CI `ubuntu-latest` the `early` launcher mode and `test_a_fault_after_the_start_kills_the_whole_group`; review the delta only; decide whether F3 needs the protocol change; delete `.tmp/f1/mutants-report.txt` after review.
- **What must not be repeated:** do not rerun the importer set on the same bytes; do not point PYTHONPATH alone at a scratch copy (the ini `pythonpath = ["src"]` wins; use `-o pythonpath=`).
