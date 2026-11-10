[NEW TASK: T-TOOL-1] Make the agent tooling (`tools/agent-workflow`) pass on Python 3.11 and on Linux: the defects the first CI run revealed (decision 77).

Kind: code
R-IDs: R-040
Task file: tasks/active/T-TOOL-1-ci-portability.md
Approach note: none: a fix task with CI evidence instead of a scout; read `.github/workflows/ci.yml` (the step `Tests of tools/agent-workflow`) and grep `.tmp/ci-run-1/failed.log` in the main checkout before anything else
Test sets: not applicable: the tooling's own suite `tools/agent-workflow/tests` is the subject; no pipeline class suite is touched
Root cause: the agent tooling and its tests were only ever run on one machine (Windows, Python 3.12), so they use an API that exists only from Python 3.12, assume Windows path and link behaviour, and some tests depend on the state of the machine they run on instead of building their own
Class sweep: before any fix, list every use of an API or syntax newer than Python 3.11 and every test or code path that assumes Windows (separators, drive letters, junctions, PowerShell, process creation time, case-insensitive paths) or reads live machine state (real locks, real worker results, real CLI stores) under `tools/agent-workflow`; the list goes in the task file with one decision per entry

## Brief header

- **Goal:** the step `Tests of tools/agent-workflow` is green on all four CI jobs (ubuntu-latest and windows-latest, Python 3.11 and 3.12), with no guard weakened and no test deleted.
- **Done check:** in the task file, a table with one row per failing test of the CI run (and one row for the Python 3.11 class): root cause in one line, whether the defect is in the code or in the test, the fix, and how it was verified here or why it can only be proven by the next CI run. Locally: every test you touched or fixed passes; `ruff check` and `ruff format --check` with `tools/agent-workflow/ruff.toml` pass.
- **Scope:** `tools/agent-workflow/` (code, hooks, tests, README), your task file. You work in the Git worktree `.tmp/worktrees/tool-fix` on branch `tool-fix` (your working directory); the main checkout's hooks are live for other workers, so never edit files in the main checkout.
- **Out of scope:** `tools/ci/`, `.github/`, `src/`, `tests/`, `pyproject.toml`, `requirements*.txt` (if the fix needs one of them, stop and report); loosening any guard (decision 91 is a separate task); installing anything; any Git write (the PM commits and merges); the remaining tooling defects that CI did not reveal (a later task).
- **Output:** report under 15 lines in the ORCHESTRATION 8.4 format; details in the task file under `## Report`.
- **Step budget:** about 60 tool calls. **Run limit:** 120 minutes. CPU only, no network, no paid calls.
- **Trivial:** no. Write Step 0 (unknowns, plan, finish line) at the top of `## Step 0` in the task file, then continue without waiting: the plan below is approved, and a point you cannot decide becomes a question in the report while you do the rest.

## Evidence

CI run 42885233242 on commit `f29d642`. The failed-step logs are in the main checkout at `D:/Project_github/image-curation-pipeline/.tmp/ci-run-1/failed.log` (18855 lines: grep it, never read it whole). Each line starts with the job name and the step name separated by tabs, for example `checks (ubuntu-latest, Python 3.12)<TAB>Tests of tools/agent-workflow<TAB>...`. Only this step is yours; `Tests of tests/profile` belongs to another worker.

1. **Python 3.11, both systems (about 93 failures per job):** `AttributeError: module 'ntpath' has no attribute 'isjunction'` and the same for `posixpath`. `os.path.isjunction` exists only from Python 3.12; it is used in `cli_worker.py` (1 place), `codex_backend.py` (4) and `usage_snapshot.py` (1). The supported floor is Python 3.11 (`docs/dependencies-and-environments.md`, the CI matrix). Give the tooling one shared helper that answers "is this a link or a junction" on both versions and both systems without following the link, and use it everywhere; then sweep for the rest of the class (other 3.12-only library calls or syntax). Ruff's `target-version` is a lead, not a proof: say what you checked and how.
2. **Linux, Python 3.12 (10 failures):**
   - `test_brief_lint.py::test_a_task_file_outside_the_checkout_is_refused_and_never_read`
   - `test_codex_hooks.py::test_shell_shared_guards_refuse[Set-Content src/file.txt bad]`
   - `test_cli_worker_identity.py::test_the_same_pid_and_creation_time_is_ours_within_the_tolerance` (`TimeoutExpired`)
   - `test_cli_worker_live.py::test_a_live_lock_owner_is_never_broken_however_old_the_lock` (`DID NOT RAISE SystemExit`)
   - `test_purge_tmp.py::test_remove_link_reports_success_only_when_the_entry_is_really_gone`
   - `test_pm_invariants.py::test_read_of_the_result_silences_it_until_it_changes`
   - `test_tool_guard.py::test_fix_round_1_probes[F14-3]`
   - `test_recall.py::test_link_leaving_the_root_is_skipped` and `::test_secrets_directory_is_refused_everywhere` (`NotADirectoryError`)
   - `test_write_guard_nested.py::test_mixed_separators_exact_case`
3. **Windows runner, Python 3.12 (2 failures):** `test_cli_worker_live.py::test_a_live_lock_owner_is_never_broken_however_old_the_lock` and `test_pm_invariants.py::test_read_of_the_result_silences_it_until_it_changes` (`assert '001.result.md' in ''`). The second also fails on the dev machine; a third, `test_setup_project.py::test_apply_binds_a_copy_and_is_idempotent`, fails only on the dev machine. Tests that pass or fail depending on the machine are the third arm of the root cause: make each build the state it needs.

## Rules for the fixes

- Decide per failure whether the code or the test is wrong, from the code, and write the reason. Python tools and hooks must behave the same on Windows and Linux (AGENTS.md section 4); a guard that refuses a path on Windows must refuse the equivalent path on Linux. A test of something that exists on one system only (a junction, a PowerShell command line, a drive letter) is skipped on the other with a reason naming the system, never deleted and never weakened; where the behaviour has a Linux equivalent (a symbolic link for a junction), test that instead of skipping.
- A change to the decision logic of any guard or hook (`hooks/`, `tool_guard.py`, the write guard, `purge_tmp.py`, `recall.py` containment) is listed in the report under "guard logic changed" with before and after; it gets a second reviewer. No change may let through a command or path that is refused today.
- You cannot run Linux or Python 3.11 here (check once whether a Python 3.11 interpreter already exists on this machine with `py -0p`; use it read-only if it does, install nothing). For what you cannot run: reason from the code and the CI traceback, simulate where it is honest to do so (for example a test that removes `os.path.isjunction` to exercise the helper's fallback), and mark the row "proven by next CI run".
- Worktree rule: run only the tests of the files you touched and the failing tests, each through `tools/agent-workflow/test_slot.py` with the main checkout's interpreter (`D:/Project_github/image-curation-pipeline/.venv/Scripts/python.exe`) and a `--basetemp` under your worktree's `.tmp/`; the PM runs the whole tooling suite once after merging. If the suite cannot run from a worktree at all, report why at once instead of working around it.
- Mutation testing: 3 to 10 mutants on the changed lines of code (not of tests); list them with killed or survived.
- Remove your own `.tmp/` trees before the report, keeping small reports the task file cites.

## Step 0

## Report
