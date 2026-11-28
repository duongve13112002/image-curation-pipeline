# T-NOWIN: no console windows from the agent tooling on Windows

- **Goal:** every production process launch in `tools/agent-workflow/*.py` and `tools/agent-workflow/hooks/*.py` passes the shared hidden-console flag (`CREATE_NO_WINDOW` on win32, 0 elsewhere), so worker CLI turns, their hook children and the hooks' git calls open no visible console window (decision 562, R-040, decision 324).
- **Done check:** the new tests in `tests/test_no_window.py` pass (helper, per-launch-path, capture/exit-code, AST sweep); the tests of every changed module pass; ruff check, ruff format --check, mypy win32 and linux clean on changed files.
- **Scope:** `hooks/no_window.py` (new), the launch sites listed under Steps, `tests/test_no_window.py` (new), `tools/agent-workflow/README.md` (one row), this file.
- **Out of scope:** `.tmp/pm-scripts`, `pm-supervisor.ps1` (reported only), test-only launches, refactors.
- **Step budget:** about 70 tool calls. **Run limit:** CPU only, no network, no GPU. **Trivial:** no.

## Step 0

### Unknowns and failure modes
1. Hypothesis (unverified, the user's observation decides): a console child of a console-less parent gets a new visible console; with `CREATE_NO_WINDOW` the worker CLI gets a hidden console that its own console children (cmd, node, hooks, git) inherit. If a grandchild is launched with `CREATE_NEW_CONSOLE` by the CLI itself, it would still show a window: outside this repository.
2. POSIX `Popen` raises `ValueError` for a non-zero `creationflags` (source-verified, `subprocess.py:854-855`): the helper must return 0 off Windows, else every Linux launch breaks.
3. Hooks run as `python -B -I` (no script directory on `sys.path`), so the helper must be loaded by file path (`importlib.util.spec_from_file_location`), standard library only.
4. Injected runners (`runner: Any = subprocess.run` in `agy_backend`, `codex_backend`, `codex_hooks`, `usage_snapshot`) launch through a parameter: the sweep must follow parameters whose default is a `subprocess` launcher; test fakes all accept `**kwargs` (checked), so an added keyword breaks none.
5. Merge with branch `agybuild` (edits `cli_worker.py`, `test_slot.py`): keep one keyword line per site plus one loader block per file.

### Questions (ranked; default applied, user away)
1. Where does the helper live? Default: new `hooks/no_window.py` (stdlib only), loaded by file path from both folders; `pm_invariants.WINDOWS_NO_WINDOW` becomes an alias of the helper's constant.
2. Should the helper accept extra flags? Default: yes, `creationflags(extra=0)` ORs them in, and refuses `DETACHED_PROCESS` and `CREATE_NEW_CONSOLE` (PM note 4; README sandbox rule).
3. Are `os.system`/`os.popen`/`asyncio` launches allowed? Default: no; the sweep fails on them (none exist today).

### Plan
1. Task file (this). 2. Red-first `tests/test_no_window.py`: helper (win32, linux, extra OR, refusals), cli_worker turn launch and `kill_tree`, `test_slot` call, `pm_invariants._run_lines`, capture/exit-code unchanged with the flag (live on Windows), AST sweep over every spawn site (no fixed list). 3. Helper, then each call site. 4. Changed tests once, 3-10 mutants on a scratch copy, ruff, mypy win32/linux. 5. Live check of the cli_worker launch path with a fake CLI; audit, labels, purge scratch.

## Configuration impact

None configurable: `CREATE_NO_WINDOW` (`0x08000000`) is a Win32 process-creation flag value (protocol-bound), and hiding the console of a background tool child is not a deployment or user choice: no profile or hook-config key is added, because a visible console for an unattended child has no valid use here (it only steals focus) and a key would add a hidden-default surface. `DETACHED_PROCESS` (`0x8`) and `CREATE_NEW_CONSOLE` (`0x10`) are referenced only to refuse them (safety-bound: README sandbox rule, 0xc0000142 popup). No `src/` profile, schema, hash or digest pin changes.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| `subprocess.CREATE_NO_WINDOW` value and availability | `.venv` Python 3.12.10 `subprocess` (probe `.tmp/T-NOWIN/probe_flag.py`), docs.python.org/3/library/subprocess.html#windows-constants | raw | `0x8000000`, in `__all__` on Windows; documented as Windows-only (absent on POSIX) | source-verified (win32) / documented (POSIX absence) |
| POSIX `creationflags` | installed `subprocess.py:854-855` (`_execute_child` POSIX branch) | raw | `if creationflags != 0: raise ValueError("creationflags is only supported on Windows ...")` | source-verified |
| Existing flag | `hooks/pm_invariants.py:61,248-251` | raw | `WINDOWS_NO_WINDOW = 0x08000000`, `creationflags=flags` only on win32 | source-verified |
| Detached children | `tools/agent-workflow/README.md:111` | raw | a sandboxed job never starts a detached child (`DETACHED_PROCESS` fails 0xc0000142, popup) | documented (project) |
| Child-inherits-hidden-console | MS docs "Process Creation Flags" (CREATE_NO_WINDOW: console app run without a console window; ignored with CREATE_NEW_CONSOLE/DETACHED_PROCESS) | summary, not re-read this session | inheritance by grandchildren | assumption |

## Steps

1. Research and Step 0 (this file). Experiment `.tmp/T-NOWIN/probe_handles.py` (venv 3.12.10, from the agent Bash tool, whose processes have no console window): a `CREATE_NO_WINDOW` child with no redirection lost its stdout and stderr; with explicit std handles both arrived (class: experiment). Hence the sweep also requires an explicit stream on every launch, and `test_slot` passes `stdin/stdout/stderr` explicitly.
2. Red first: `tests/test_no_window.py` 11 failed, 12 passed before any call-site edit (helper tests green, every launch and the sweep red).
3. Built `hooks/no_window.py` (`creationflags(extra=0, platform=None)`, OR with existing flags, refuses `DETACHED_PROCESS`, `CREATE_NEW_CONSOLE`, negative and non-int). Every production launch passes `creationflags=no_window.creationflags()`: 27 sites in 20 files (counted by hand from the grep; the sweep asserts at least 20). Hooks already on `sys.path` (`shell_targets`, `tool_guard`, `tool_health`, `worker_progress`, `prepush_mark`) import it; the rest load it by path (`_load_no_window`, `python -I` runs); `codex_hook_probe` reuses `backend.no_window`.
4. Checks on the final bytes: new tests 24 passed; ruff check `All checks passed!`; ruff format --check clean after fixes; mypy (`.tmp/T-NOWIN/mypy_diff.sh`, base 8ab65c46 versus worktree, same 20 files): win32 54 = 54, linux 60 = 60 errors, none new; the two new files `Success: no issues found in 2 source files` on both platforms.
5. PM notes 1-2 applied: flag inside the single worker launch (`launch_turn`, every backend); sweep also refuses `import subprocess as x`, `from subprocess/os import ...`, `os.spawn*`, `os.posix_spawn*` (self-test covers aliases). Pitfall "copy without hooks/" was real here: tests that run copies (`test_push_guard`, `test_pm_supervisor`, `test_test_slot.copy_script`, `test_tool_guard` crash test) now copy `hooks/no_window.py` too. `test_slot` passes a stream only when it has an OS handle (`_inheritable`): pytest's stdin raised `io.UnsupportedOperation` (rc 127 in 5 tests).
6. Tests of every changed module (36 files, `-n 2`): first run 15 failed, 23 errors, 3088 passed; all but one traced to the two causes above. Rerun of the 5 affected files on the final bytes: 726 passed. Remaining failure `test_decisions_applied::test_the_shipped_index_resolves_in_this_checkout`: `DECISIONS_INDEX.md:229 decision 558: malformed applied: marker`, a data defect in the PM-owned index, not touched by this change.
7. Mutants (`.tmp/T-NOWIN/mutants.py`, scratch copy, through `test_slot`): baseline green, 7/7 killed (platform inverted, extra dropped, CREATE_NEW_CONSOLE allowed, bool accepted, worker launch without flag, test_slot stdout not explicit, pm_invariants flag 0). ruff check `All checks passed!`, format clean; mypy win32 54 = 54, linux 60 = 60 (no new), new files clean.

## Changed line ranges at merge-sensitive sites

- `cli_worker.py`: loader 171-182 (new, after `sibling()`); `kill_tree` taskkill call 749-754 (one line became six); `launch_turn` `Popen` 1405-1406 (two added lines: comment, `creationflags`).
- `test_slot.py`: `import importlib.util` line 28; loader 38-51 (new, after the imports); new `_inheritable` before `main()`; the `subprocess.call` in `main()` (one line became a ten-line call with explicit streams).

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `CREATE_NO_WINDOW = 0x08000000` | none (Win32 constant) | equals `subprocess.CREATE_NO_WINDOW` on win32 (`test_helper_sets_the_flag_on_windows_only`) | n/a | platform input win32/linux/darwin tested; n/a for a constant | protocol-bound |
| `DETACHED_PROCESS 0x8`, `CREATE_NEW_CONSOLE 0x10` (forbidden mask) | none | `creationflags(extra)` raises `ValueError` | n/a | refusal: `test_helper_refuses_detached_new_console_and_bad_values` | safety-bound |
| `extra` flags kept by OR | call argument | non-negative int, not bool | n/a | override: `test_helper_keeps_existing_flags_by_or` (0x200 + 0x08000000); refusal: -1, True, 1.0, "0" | test-only input `PROCESS_GROUP` |
| explicit streams on `test_slot` child | none | sweep requires a stream keyword on every launch | n/a | `test_test_slot_command_passes_the_flag`, live `test_test_slot_child_output_reaches_the_caller` | protocol-bound (Windows console handle rule, measured) |
| `pm_invariants.WINDOWS_NO_WINDOW` | alias of the helper constant | `test_pm_invariants_reuses_the_helper_constant` | n/a | n/a | protocol-bound |

No profile key: see `Configuration impact`.

## not_run

- The visible-window effect itself: the user's observation (agent `not_run`; the agent's Bash processes have no console window, so the probe could only show the output-loss side).
- A real console parent (user terminal) running `test_slot.py` with explicit console handles into a hidden-console child: assumption that inherited console handles still work across consoles (Windows 8+ real console handles); not measurable from the agent shell.
- Linux execution of the new tests (CI covers `ubuntu-latest`); mypy `--platform linux` ran.
- `.tmp/pm-scripts` and `pm-supervisor.ps1`: out of scope, not edited (see Noticed).

## Noticed, not done

- `pm-supervisor.ps1` and `.tmp/pm-scripts/*.ps1` launches (PowerShell `Start-Process`/`&` from a console-less parent) can still open windows; outside this Python sweep.
- Test-only launches (`tests/*.py`) carry no flag; they run under `test_slot` (now hidden console) so they share its console.

## Handoff

- **Current status:** built and checked; one pre-existing data failure (decision 558 marker in `DECISIONS_INDEX.md`, PM-owned).
- **What was already done:** helper `hooks/no_window.py`, 27 launch sites in 20 files, `tests/test_no_window.py` (24 tests incl. AST sweep and live launches), README row.
- **What the next agent must do:** PM: commit `hooks/no_window.py` together with the call sites (every changed module loads it at import); user: confirm no console windows on the dev machine.
- **What must not be repeated:** do not pass `CREATE_NO_WINDOW` to a launch without an explicit stream (output is lost, measured); do not reintroduce a per-file flag literal.

## Merge with agybuild (main `78323bd5` into `0735a5b7`, 2026-11-27)

Resolutions (edits only; the PM stages and commits):
- `agy_backend.py` `check_version`: both kept, `creationflags=no_window.creationflags()` and `**where` (pinned cwd/env).
- `codex_hooks.py` `check_version`: both kept, flag and `**where`.
- `usage_snapshot.py` `antigravity_snapshot`: both kept, flag and `**placed`.
- `agy_probe.py`: main's `pid_state` (ctypes OpenProcess/GetExitCodeProcess, no spawn) replaces nowin's `tasklist` `pid_alive`; no caller of `pid_alive` remains there.
- Added sites agybuild introduced: `check_matrix_record` `runner(... --version)` and the POSIX `Popen` in `run_contained` get the helper (0 on POSIX).
- `_win_spawn` (CreateProcessW, `CREATE_SUSPENDED` + Job list): **no `CREATE_NO_WINDOW`; deviation from the brief, PM decision pending user review.** Microsoft "Process Creation Flags" (https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags, class documented): flags combine "in any combination, except as noted"; only CREATE_NEW_CONSOLE / DETACHED_PROCESS exclusions, so the OR is legal. Experiment (`.tmp/T-NOWIN/probe_conhost.py`, 5 runs each, base python `-c pass`): with the flag the new hidden console's `conhost.exe` is a Job member still alive at the post-exit `_win_active` count, `survivors_killed` 5/5; without it `job_empty` 5/5. With the flag the agy suite failed broadly (`agy process containment survivors_killed`). Conservative choice: the Job child inherits the host's console, which the host's own launch already hides (decision 562), so `agy_contain.py` (it calls `run_contained`, no spawn of its own) and every contained child stay hidden while their host is. Alternative for the PM: keep the flag and make the containment count recognise the child's own console host (needs a design decision; a name match would be an escape route).
- `tests/test_no_window.py`: sweep extended to raw `CreateProcessW` calls (dwCreationFlags must be the helper result or a name a helper call assigns in the same function); `_win_spawn` is the one named exemption, tested both ways; live Windows test: a contained child shares the host's console and the Job drains `job_empty`; injected-runner test updated to agybuild's `check_version(..., timeout, cwd, env)` signature and covers `codex_hooks.check_version`.

Tests (through the root `test_slot.py`, `-n 2`): `test_no_window.py test_agy_*.py test_cli_worker*.py test_test_slot.py test_codex*.py test_fs_links.py test_tool_guard.py test_pm_supervisor.py test_push_guard.py`: 2 failed, 2345 passed, 8 skipped (the 2 = `test_injected_runners_get_the_flag`, old `check_version` signature); after the fix `test_no_window.py` 28 passed, 0 skipped. ruff check: `All checks passed!`; ruff format --check: `5 files already formatted`; mypy `--platform win32` and `linux`: `Success: no issues found in 5 source files`. Mutants (scratch copy, `.tmp/T-NOWIN/mutants.py`): flag added to `_win_spawn`, flag dropped on the POSIX Popen, on agy `check_version`, on the matrix `--version` runner, `**where` dropped in codex `check_version`: 5/5 killed by the expected assertion; the unmutated control shows one `FileNotFoundError` error in the live test that occurs only in the deep scratch path (worktree run clean).

Audit delta: no configuration value added; retained literals `RAW_CREATE`, `RAW_FLAGS_ARG` protocol-bound, `RAW_CREATE_INHERITS` test-only; flag values stay in `hooks/no_window.py`.

Matrix-task input (no re-measure now, the matrix was never run): of the files `tool_sha256` binds (`agy_backend.py`, `cli_worker.py`, `hooks/agy_guard.py`, `codex_backend.py`, `test_slot.py`, `agy_contain.py`), `agy_backend.py`, `cli_worker.py`, `codex_backend.py` and `test_slot.py` differ from main; `agy_guard.py`, `agy_contain.py` unchanged. `hooks/no_window.py` is loaded by four bound files but is not itself bound: a change to it would not invalidate a matrix record.

- **Current status:** conflicts resolved, no markers left; checks green on final bytes; `_win_spawn` flag left out pending PM decision.
- **What was already done:** four files resolved, two agybuild sites flagged, sweep extended to raw CreateProcessW, live inheritance test, conhost probe evidence.
- **What the next agent must do:** PM: decide on the `_win_spawn` flag (keep inheritance or design a console-host-aware count); consider binding `hooks/no_window.py` in `tool_sha256`; stage, commit, run the full suite.
- **What must not be repeated:** do not add `CREATE_NO_WINDOW` to the Job launch without changing the containment count (5/5 false `survivors_killed`).

## Fix round 1 (review 1 agy FAIL: three P2, one P3; R-040, decisions 557, 560, 562)

Root cause (S31): `hooks/no_window.py` became an import-time dependency of pinned modules without joining their pin lists; `_win_spawn` assumed a hidden host console without checking.

### Class audit (lists that pin, hash or copy executed tool files; launches relying on an inherited console)

| List or launch | Pinned/copied files that load `no_window` | Had `hooks/no_window.py` | Action |
|---|---|---|---|
| `codex_hooks.TRUST_FILES` (`trusted_paths` link/writability check, `fingerprint` hash) | `codex_hooks.py`, `hooks/tool_guard.py`, `hooks/shell_targets.py`, `hooks/tool_health.py` | no | added (P2-1) |
| `agy_backend.MATRIX_FILES` (`tool_sha256` of `agy.matrix_record`) | `agy_backend.py`, `cli_worker.py`, `codex_backend.py`, `test_slot.py` | no | added (P2-2). No matrix record was ever recorded, so nothing to re-record. |
| `tests/test_cli_worker_codex.py:86` copy loop | iterates `TRUST_FILES` | follows the list | none (covered by P2-1) |
| `test_push_guard.py:565`, `test_pm_supervisor.py:32`, `test_tool_guard.py:788-793`, `test_test_slot.copy_script` | copy `no_window.py` already (first build) | yes | none |
| `setup_project.py` | copies only `.agents/skills` (`copytree` :731); no tool-file manifest | n/a | none |
| `.agents/`, docs (`TRUST_FILES`/`MATRIX_FILES`/`tool_sha256` grep: no match) | no lists | n/a | none |
| `_win_spawn` (CreateProcessW in the Job) | the only launch that inherits the host's console | n/a | `_win_host_console` (P2-3) |
| every `subprocess` launch | own hidden console via `CREATE_NO_WINDOW` (sweep) | n/a | none |

### Research evidence (round 1)

| Question | Source | Finding | Class |
|---|---|---|---|
| Console-less test | learn.microsoft.com/windows/console/getconsoleprocesslist | "If the return value is zero, the function has failed, because every console has at least one process associated with it"; buffer too small returns the required count | documented |
| Attach to another console | learn.microsoft.com/windows/console/attachconsole | at most one console; already attached ERROR_ACCESS_DENIED, target without console ERROR_INVALID_HANDLE, no such process ERROR_INVALID_PARAMETER; "A console is closed when the last process attached to it terminates or calls FreeConsole" | documented |
| Window check | learn.microsoft.com/windows/console/getconsolewindow | NULL when no console; under a pseudoconsole the HWND is for message queues only, not displayed | documented |
| Flags | learn.microsoft.com/windows/win32/procthread/process-creation-flags | CREATE_NO_WINDOW: console app run without a console window, ignored with CREATE_NEW_CONSOLE or DETACHED_PROCESS; DETACHED_PROCESS: does not inherit the parent's console | documented |
| Options from a console-less host | `.tmp/T-NOWIN/probe_consoleless.py` (host = base python started with DETACHED_PROCESS; console count 0), result `cl/result2.json` | current code: child gets its own console (ids = child only), `survivors_killed` 2/2; CREATE_NO_WINDOW on the Job child: no window, `survivors_killed` 5/5; host attaches a hidden helper console first: no window, child shares the host's console, `job_empty` 5/5, host std handles unchanged | experiment |
| Venv launcher pitfall | same probe, first run (`cl/result.json`) | a venv `python.exe` started with DETACHED_PROCESS starts the base python, which opens its own visible console: the probe and test use `sys._base_executable` | experiment |
| PM lead: is `survivors_killed` a race? | `.tmp/T-NOWIN/probe_delay.py`, `cl/delay_on.json`, `cl/delay_off.json` (console host, child `python -c pass`, n=30 each) | flag on: Job non-empty at child exit 30/30, empty by itself after min 1.6 / median 2.83 / max 3.02 ms, 30/30 within 5 s; flag off: 0/30 non-empty, 0.07 / 0.07 / 0.12 ms | experiment |

### Option chosen (P2-3)

Both options pass both checks on the numbers: (A) host takes a hidden console (built): no window and `job_empty` 5/5 from a console-less host, plus the live test; (B) CREATE_NO_WINDOW on the Job child plus a bounded drain wait before the survivor count: no window 5/5, Job self-drains in at most 3.02 ms (30/30). Built: (A), because it keeps the post-exit count strict (no time window in which a real survivor goes unreported), adds no profile key and has no conhost per contained run. Cost: a console-less host keeps one hidden console for its lifetime and starts one stdlib-only helper once. (B) needs a new validated profile key (`agy` window, example, override and refusal tests) threaded through every `run_contained` caller. **PM decision pending user review** (A built; switching to (B) is a contained change in `run_contained`).

`_win_host_console(k32)` (called first in `_win_spawn`): GetConsoleProcessList > 0 → nothing changes (console-sharing path kept). 0 → start `[_base_executable, -I, -c, "import sys; sys.stdin.read()"]` with `no_window.creationflags()` and explicit streams, poll AttachConsole(helper pid) (retry only on ERROR_INVALID_HANDLE, bounded by `CONSOLE_SETUP_SECONDS`), close the helper's stdin, wait (kill on timeout), restore the three std handles. Any other failure raises `OSError` (no visible-console fallback). A module lock makes it once per process.

### P3 sweep (tests/test_no_window.py)

Now refused: `from os import *`, `from asyncio import *` / `create_subprocess_*`, aliased `import asyncio`, `asyncio.create_subprocess_exec/_shell` calls and bare references, bare `os.system`/`os.popen`/`os.startfile`/`os.spawn*` references, a `**kwargs` spread counted as the explicit stream (`from subprocess import *` was already refused, now tested). `raw_create_findings`: the `_win_spawn` exemption applies to that module-level function only; nested functions, lambdas, classes are own scopes; a flags name counts only when every binding in its own function is a helper call (rebinding, `|=`, parameter, borrowing from an enclosing function all fail). Production sweep stays clean (every `**` launch also passes an explicit stream).

### Steps and checks (round 1)

1. Red first: new tests, before the pin fixes: 4 failed, 34 passed (`test_every_pinned_importer...[agy_backend.MATRIX_FILES]`, `[codex_hooks.TRUST_FILES]`, `test_matrix_binds_the_helper_file`, `test_codex_trust_fingerprint_and_paths_cover_the_helper`). Deviation: `_win_host_console` was edited before its tests were written; its red evidence is mutant 1 (the call removed → the live console-less test FAILS), and the probe's `inherit` row (current code from a console-less host: own console, `survivors_killed`). The P3 tests were written with the sweep change; their red evidence is mutants 7 and 8.
2. Test sets once on the final bytes (root `test_slot.py`, `-n 2`): `test_no_window.py test_agy_*.py test_cli_worker*.py test_codex*.py test_test_slot.py test_tool_guard.py test_setup_project*.py test_fs_links.py test_pm_supervisor.py test_push_guard.py`: **2369 passed, 8 skipped**, 0 failed (292.7 s).
3. Mutants (`.tmp/T-NOWIN/mutants_r1.py`, scratch copies): 8/8 killed, each by a FAILED in the expected test: host console skipped (live console-less test), helper without CREATE_NO_WINDOW (production sweep), attach retried on any error (refusal test), std handles not restored (attach test), TRUST_FILES without the helper, MATRIX_FILES without the helper (pin tests), `**kwargs` as stream, exemption reaching nested scopes (P3 tests). Every scratch run, the control included, also shows 1 ERROR: `aw_helpers.py:148` FileNotFoundError for `<copy>/tests/protected_names.py` (the copy holds only `tools/agent-workflow`), a scratch artifact; the control has no FAILED.
4. ruff check `All checks passed!`; ruff format --check `4 files already formatted`; mypy `--platform win32` and `--platform linux`: `Success: no issues found in 4 source files` (`agy_backend.py codex_hooks.py tests/test_no_window.py tests/test_agy_fix1.py`).

### Configuration audit delta

| Value | Path | Validation | Example | Tests | Class |
|---|---|---|---|---|---|
| `hooks/no_window.py` in `TRUST_FILES`, `MATRIX_FILES` | code lists | pin tests | n/a | `test_every_pinned_importer_of_no_window_has_it_pinned_too`, `test_codex_trust_fingerprint_and_paths_cover_the_helper`, `test_agy_fix1` mismatched-hash refusal | artifact-bound |
| `ERROR_INVALID_HANDLE = 6`, `STD_HANDLE_IDS` | none | MS docs | n/a | attach and refusal unit tests | protocol-bound |
| `CONSOLE_SETUP_SECONDS = 10`, `CONSOLE_POLL_SECONDS = 0.05` | none | bounded wait for a stdlib helper (like `DRAIN_SECONDS`) | n/a | refusal test (no retry) | protocol-bound (bound) |
| helper argv `sys._base_executable -I -c ...` | none | the running interpreter | n/a | attach unit test, live test | artifact-bound |
| `DETACHED_PROCESS 0x8` in the live test | test only | n/a | n/a | n/a | test-only |

No profile key added (option B would add one).

### not_run

- Linux execution of the new tests (all Windows-only ones skip there); mypy `--platform linux` ran.
- A `pythonw.exe` host (GUI image, no console): `_base_executable` would be `pythonw.exe`, which owns no console, so `_win_host_console` raises after `CONSOLE_SETUP_SECONDS` (no window, contained runs refused). Not measured; no current launcher uses `pythonw` (assumption).
- The visible-window effect as the user sees it: the tests assert `IsWindowVisible` false and a shared console (no new console exists).
- Scratch purge: `purge_tmp.py purge-children <wt>/.tmp/T-NOWIN m1 bt bt2 tmp mypyc ruffc mut` refused each target ("busy worker cwd" = this worktree); not removed by hand (basetemps may hold link-test junctions). PM: rerun it once this worker is idle (about 424 MB; keep `cl/`, `probe_*.py`, `mutants_r1.py`, `run_final.txt`).

### Recorded for the agy contract task (no fix here)

agy 1.5.18 emitted an unknown step type `checkpoint` (`step_update`, state DONE) that `agy_backend` treats as a malformed step record.

### Noticed, not done

- Bound modules load more siblings than `MATRIX_FILES` binds (`cli_worker.sibling`: `fs_links`, `usage_snapshot`, `brief_lint`, `hooks/guard_config.py`; `agy_backend`: `agy_purge.py`): the same pin-gap class for files other than `no_window.py`.

- **Current status:** three P2 and the P3 fixed; checks green on the final bytes; option (A) for P2-3 built, PM decision pending.
- **What was already done:** pins in `TRUST_FILES` and `MATRIX_FILES`, `_win_host_console`, sweep gaps closed, 10 new tests (pins, fingerprint, sweep, host console unit and live), probes with numbers for both options.
- **What the next agent must do:** PM: choose (A) or (B) for P2-3; consider the sibling pin gaps above; commit; record the matrix with `hooks/no_window.py` bound when it is first run.
- **What must not be repeated:** never start a console-less test host through the venv launcher (it opens a visible console); never count Job members at the child's exit instant with CREATE_NO_WINDOW on the child without a drain wait.
