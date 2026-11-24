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
