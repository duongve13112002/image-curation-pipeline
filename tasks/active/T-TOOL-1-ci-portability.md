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

CI run 42885233242 on commit `f29d642`. The failed-step logs are in the main checkout at `<main checkout>/.tmp/ci-run-1/failed.log` (18855 lines: grep it, never read it whole). Each line starts with the job name and the step name separated by tabs, for example `checks (ubuntu-latest, Python 3.12)<TAB>Tests of tools/agent-workflow<TAB>...`. Only this step is yours; `Tests of tests/profile` belongs to another worker.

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
- Worktree rule: run only the tests of the files you touched and the failing tests, each through `tools/agent-workflow/test_slot.py` with the main checkout's interpreter (`<main checkout>/.venv/Scripts/python.exe`) and a `--basetemp` under your worktree's `.tmp/`; the PM runs the whole tooling suite once after merging. If the suite cannot run from a worktree at all, report why at once instead of working around it.
- Mutation testing: 3 to 10 mutants on the changed lines of code (not of tests); list them with killed or survived.
- Remove your own `.tmp/` trees before the report, keeping small reports the task file cites.

## Step 0

- **Unknowns:** (1) which row of a multi-row test failed on Linux (the CI log shows the assertion, not the row); (2) whether a Windows-syntax test is better skipped or run with the Linux expectation. Decided: (1) from the code path; (2) run with the Linux expectation plus a forward-slash twin (the brief prefers an equivalent over a skip). No question needs the PM.
- **Plan:** (a) one `fs_links.is_link` helper (lstat) replacing `os.path.isjunction`, plus a sweep of other 3.12-only APIs; (b) per failing test decide code or test from the code; (c) class sweep list; (d) mutants; (e) clean up.
- **Finish line:** every CI-failing test has a row below; touched tests pass locally; `ruff check` and `ruff format --check` clean; no `isjunction` left.

## Report

### Configuration impact / audit

No runtime configuration value is added, removed or ignored: this task changes tooling portability only. Literals touched: the lstat reparse-point test (`protocol-bound`, a Windows file attribute); no deployment choice is introduced. Audit rows: not applicable (no user value).

### Failure table (CI run 42885233242)

| # | Test / class | Root cause (one line) | Defect in | Fix | Verified |
|---|---|---|---|---|---|
| 1 | Python 3.11, ~93 tests per job (`os.path.isjunction`) | `os.path.isjunction` / `Path.is_junction` exist from 3.12 only | code | new `fs_links.is_link` (lstat: symlink or reparse point); used by `cli_worker.is_link`, `codex_backend.is_link` (4 places), `usage_snapshot.newest_sessions`; `codex_hooks.no_links` used `hasattr(part, "is_junction")`, which on 3.11 silently let a junction pass: now an lstat test (`_is_link`, kept self-contained because the file is trust-pinned) | here (3.12) with `isjunction`/`is_junction` deleted by the fixture (`test_fs_links.py`) and an AST test that no tool or test names them; 3.11 itself: proven by next CI run |
| 2 | `test_brief_lint::test_a_task_file_outside_the_checkout_is_refused_and_never_read` (Linux) | row `..\name.md` is a file name inside the checkout on POSIX, so it was neither refused nor read | code | `read_task_file` reads `\` as `/` before resolving (same verdict on both systems; stricter only) | Windows: passes (no behaviour change there); Linux: next CI run (mutant M8 survives here for that reason) |
| 3 | `test_codex_hooks::test_shell_shared_guards_refuse[Set-Content src/file.txt bad]` (Linux) | the Codex hook parses Bash on Linux, where `Set-Content` is no command | test | the PowerShell row is skipped off Windows (reason names it); a Bash write `echo bad > src/file.txt` runs on both | both rows pass here (Windows); Linux: next CI run |
| 4 | `test_cli_worker_identity::test_the_same_pid_and_creation_time_is_ours_within_the_tolerance` (Linux, `TimeoutExpired`) | `kill_tree` signals `os.killpg(pid)`; the test's sleeper was no process-group leader (the real launch uses `start_new_session`) | test | `Sleeper` starts with `start_new_session` on POSIX, as `cli_worker.py` starts a worker | Windows: passes; Linux: next CI run |
| 5 | `test_cli_worker_live::test_a_live_lock_owner_is_never_broken_however_old_the_lock` (Linux + Windows runner) | a legacy lock (`<pid> tok`) older than the machine's boot is rightly broken; a fresh CI VM booted less than 300 s before the lock's age | test (reads the machine's uptime) | the lock carries the owner's real creation time (current format); legacy-lock behaviour keeps its boot-time-double tests | passes here; CI: next run |
| 6 | `test_purge_tmp::test_remove_link_reports_success_only_when_the_entry_is_really_gone` (Linux) | the stand-in was an empty plain directory: only Windows `rmdir` removes one, `unlink` cannot | test | the test builds a real link (junction on Windows, symlink on Linux) and checks the target survives | Windows: passes; Linux: next CI run |
| 7 | `test_pm_invariants::test_read_of_the_result_silences_it_until_it_changes` (all runners, dev machine) | the rewrite time was `NOW + 30` (module import time) but the Read marker carries the later wall-clock time of the Read | test (wall clock) | the rewrite time is built from the marker's own mtime | passes here (was failing here) |
| 8 | `test_tool_guard::test_fix_round_1_probes[F14-3]` (Linux) | `.tmp\scratch\x` is one file name in the root on POSIX, outside the allowlist: the guard correctly refuses | test (Windows syntax) | Linux expects `B` for the backslash form; new twin `F14-3f` (forward slashes, expects `A`) runs everywhere | passes here; Linux: next CI run |
| 9 | `test_recall::test_link_leaving_the_root_is_skipped`, `::test_secrets_directory_is_refused_everywhere` (Linux, `NotADirectoryError`) | cleanup helper `unlink_dir` used `os.rmdir`, which refuses a POSIX symlink; the assertions before it had passed | test helper | `os.rmdir` on Windows, `os.unlink` elsewhere | passes here; Linux: next CI run |
| 10 | `test_write_guard_nested::test_mixed_separators_exact_case` (Linux) | same as row 8: backslash is no separator on POSIX | test (Windows syntax) | Linux expects `B` for `.cache\tmp/sub\f`; the forward-slash form is asserted `A` on both | passes here; Linux: next CI run |
| 11 | `test_setup_project::test_apply_binds_a_copy_and_is_idempotent` (dev machine only) | the dev machine's checkout lies under a directory that `.agents/project.json` lists as a previous-project token, and the copy sits inside it; the fallback file walk read the rendered, Git-ignored `.claude/settings.local.json` (holds the absolute path) | code (fallback differs from the Git branch, which never lists ignored files) | `tracked_text_files` fallback drops `.claude/settings.local.json` | passes here (was failing here) |
| 12 | Windows runner: rows 5 and 7 | see rows 5 and 7 | test | see rows 5 and 7 | next CI run |

### Guard logic changed (second reviewer required)

- `brief_lint.read_task_file` (brief lint, task-file containment): before, `\` was a separator only where the OS says so; after, `\` is folded to `/` first on every system. Stricter only (a path that stayed inside on Linux, such as `..\x`, is now judged as the walk out it names). Nothing that was refused is let through.
- `codex_hooks.no_links` (trust-pinned host path guard): before, `part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction())`; after, an lstat test (symlink or reparse point, absent path = not a link). On 3.12 the same set plus other reparse points (stricter); on 3.11 it now catches a junction, which it did not (a real hole, not only a test failure). Nothing that was refused is let through.
- `cli_worker.is_link`, `codex_backend` scratch and session-file link refusals, `usage_snapshot.newest_sessions`: same replacement (`fs_links.is_link`); strictly equal or stricter than `is_symlink() or isjunction()` (any reparse point counts, as in `purge_tmp._is_link`).
- No change to `hooks/`, `tool_guard.py`, the write guard, `purge_tmp.py` or `recall.py` decision code. Tests of the write guard changed only in their Linux expectations (rows 8, 10): the guard behaviour is unchanged.

### Class sweep (one decision per entry)

**Python newer than 3.11**
| Entry | Decision |
|---|---|
| `os.path.isjunction` x6 (`cli_worker`, `codex_backend` x4, `usage_snapshot`) | fixed: `fs_links.is_link` |
| `Path.is_junction` behind `hasattr` (`codex_hooks.no_links`) | fixed: silent hole on 3.11; lstat test |
| Syntax (PEP 695 `type`/generics, PEP 701 f-strings, `except*`) | none: `ruff check --target-version py311` over the whole tree passes (ruff reports version-specific syntax errors; its `target-version` is already `py311`); also a grep for `type X =`, `def f[T]`, `class C[T]`: none |
| Library names added in 3.12/3.13 (`Path.walk`, `batched`, `splitroot`, `walk_up`, `rmtree(onexc=)`, `delete_on_close`, `full_match`, `with_segments`, `glob(case_sensitive=)`, `process_cpu_count`, `typing.override`, `sys.monitoring`, `copy.replace`, `warnings.deprecated`, `isreserved`) | none found by grep over code, hooks and tests. Limit of this check: a grep list and the stdlib's documented "added in" notes, no 3.11 interpreter (`py -0p`: only 3.12 here) |
| `PureWindowsPath.is_reserved()` in `hooks/codex_guard.py` | kept: deprecated in 3.13 only; works on 3.11 and 3.12 |
| `shutil.rmtree(onerror=)` in `purge_tmp.py` | kept: deprecated in 3.12, works through 3.13 (later removal is a different task) |

**Windows assumptions in tests** (13 files name `powershell`, `.exe`, `Scripts/python` or a drive; the CI run shows only these failing)
| Entry | Decision |
|---|---|
| PowerShell-syntax rows in `test_codex_hooks`, `test_tool_guard`, `test_write_guard_nested` | changed as rows 3, 8, 10: Linux expectation plus a forward-slash twin |
| Junction-only tests in `test_purge_tmp.py` (5 `skipif nt`) | kept skipped on Linux, reason names NTFS; they pass in CI today. Noticed, not done: a symlink twin for each |
| `skipif nt/win32` in `test_agy_sanitize`, `test_cli_worker_live`, `test_codex_hook_probe`, `test_eol_check` | kept: not failing, reason given |
| `os.rmdir` on a link (`test_recall.unlink_dir`) | fixed, row 9 |
| `tests/test_cli_worker_codex.py` World fixture builds both `Scripts/python.exe` and `bin/python` | kept: builds its own venv layout, not machine state |

**Live machine state**
| Entry | Decision |
|---|---|
| machine uptime read through `boot_time()` (legacy lock) | fixed, row 5 |
| wall clock vs module-level `NOW` (`test_pm_invariants`) | fixed, row 7; other rows of that file set only file times at or before `NOW` and passed in CI |
| the checkout's own path inside a foreign token (`test_setup_project`) | fixed in code, row 11 |
| real locks / real worker registry / real CLI stores | none found failing: the fixtures monkeypatch `REGISTRY`, `LOCK`, `JOBS` to `tmp_path`; `test_audit_extract.py:154` reads `Path.home()` only to compare a default, and writes nothing |

### Checks run (worktree, CPU, via `test_slot.py`, project `.venv` Python 3.12.10)

- `test_fs_links, test_setup_project, test_brief_lint, test_purge_tmp, test_recall, test_write_guard_nested, test_pm_invariants`: 465 passed, 1 skipped (the POSIX symlink test).
- `test_cli_worker_identity, test_cli_worker_live, test_codex_hooks, test_tool_guard, test_cli_worker_codex, test_cli_worker, test_codex_hook_probe`: 1195 passed, 1 skipped (which test was not identified; none of the rows added here is skipped on Windows).
- `ruff check --config tools/agent-workflow/ruff.toml tools/agent-workflow`: `All checks passed!`; `ruff format --check`: `84 files already formatted`.
- The whole tooling suite was not run (worktree rule); the PM runs it after merging.

### Mutants (on a scratch copy; `.tmp/T-TOOL-1/mutate.py`)

| Mutant | Result |
|---|---|
| M1 `fs_links`: drop the `S_ISLNK` bit | SURVIVED here (Windows: a symlink also has the reparse bit); killed on Linux by `test_dangling_and_file_symlinks_are_links`: proven by next CI run |
| M2 drop the reparse-point bit | killed |
| M3 `lstat` error answers True | killed |
| M4 `cli_worker.is_link` returns False | killed |
| M5 `codex_backend.is_link` returns False | killed |
| M6 `usage_snapshot` keeps links in the walk | killed |
| M7 `codex_hooks._is_link` returns False | killed |
| M8 `brief_lint` without the backslash fold | SURVIVED here (Windows resolves `..\` itself); killed on Linux by the existing row `..\name`: proven by next CI run |
| M9 `setup_project` fallback keeps local settings | killed |

### Open / not run / noticed, not done

- `not_run`: Python 3.11 and Linux (none on this machine); rows 2-6, 8-10 and mutants M1, M8 are proven only by the next CI run.
- Noticed, not done: symlink twins for the five NTFS-junction-only tests in `test_purge_tmp.py`; `purge_tmp._is_link` and `codex_hooks._is_link` duplicate `fs_links.is_link` (the second on purpose: trust-pinned file).
- Task file: the two absolute `D:/...` paths in the brief were replaced by `<main checkout>` because `test_the_real_checkout_has_no_failures` flags that previous-project token in a live file.
- Noticed, not done: `ruff check --config tools/agent-workflow/ruff.toml tools/agent-workflow` run from the repository root reports `I001` in the untouched `hooks/tool_monitor.py` (isort's first-party detection depends on the working directory); run from `tools/agent-workflow` with `--config ruff.toml .` it passes, which is how the clean result above was taken. Check which form CI uses.
- Scratch left: `.tmp/T-TOOL-1/bt*` (pytest basetemps) remain because `purge_tmp.py purge-children` refuses fixture folders named `pm-state` and `runs`, and `guard-repo` holds a junction to its root, so nothing was removed by hand. They are Git-ignored and go with the worktree (`purge_tmp.py archive-remove`). `.tmp/T-TOOL-1/mutate.py` is kept (cited above). No process of this worker is left running.
- Question for the PM: none.
- Git: no Git write made by this worker; changes are uncommitted in the worktree `tool-fix`.

## Round 1 (QA feedback: F1 to F4, review in `.tmp/T-TOOL-1-review/review.md`)

Progress: code fixed (helper, pinned copy, three callers, `brief_lint`), tests added, 11 mutants run, checks below.

### Meaning of the helper now (verified)

`Path.is_symlink() or os.path.isjunction()` of Python 3.12 is: a symbolic link from `S_ISLNK(st_mode)`, a junction from `st_reparse_tag == IO_REPARSE_TAG_MOUNT_POINT` (installed `ntpath.py:283-289`, source-verified) and, from `pathlib.is_symlink` (`pathlib.py:909-923`, `_ignore_error` at `:52`), "missing" = errno ENOENT, ENOTDIR, EBADF, ELOOP or winerror 21, 123, 1921; every other `OSError` propagates. `fs_links.link_kind` / `is_link` have exactly that meaning. Probe on this machine (3.12.10, `.tmp/T-TOOL-1/probe.py`): `os.stat_result` has `st_reparse_tag`; `stat.IO_REPARSE_TAG_MOUNT_POINT` = 0xA0000003; a real junction reports tag 0xA0000003, `S_ISLNK` False, `S_ISDIR` True (source-verified here). **Python 3.11:** the installed 3.12 `ntpath` itself guards with `hasattr(os.stat_result, 'st_reparse_tag')`, and I have no 3.11 interpreter or network to read its documentation: the field's presence on 3.11 is **not verified**. Chosen for that case (field absent, reparse attribute present): the stricter reading "link", with the removal branch fixed so a non-directory entry is unlinked, never `rmdir`-ed (`fs_links.remove_link`). The tag constant has a literal fallback (`0xA0000003`, artifact-bound).

### Findings

| Finding | Where fixed | How verified |
|---|---|---|
| F1 P2 errors passed the guard | `fs_links.is_link`: missing family and NUL are False, every other error propagates. Pinned copy `codex_hooks.is_link` is the same code (test compares the two ASTs); `codex_hooks.no_links` turns an uninspectable component (leaf or any parent) into a `ValueError` refusal | `test_fs_links.py`: errno and winerror families, EACCES/EPERM/EIO propagate, `no_links` refuses a PermissionError at the leaf, at the parent and at a grandparent; mutants X4, X6 killed |
| F2 P2 non-link reparse point called a link | `link_kind` = symlink by mode, junction by tag; other tags are ordinary entries; `fs_links.remove_link` picks `rmdir` only when `lstat` says directory (junction), else `unlink`; `cli_worker` removal sites (`remove_tree_no_follow`, `clean_scratch`) use it instead of `is_symlink() ? unlink : rmdir` | synthetic `lstat` table (11 rows: POSIX symlink, Windows dir and file symlink, junction, cloud placeholder file and dir, tag not reported, regular file, directory, POSIX file, POSIX dir) on both implementations; removal call per row; tree removal with a regular file read as a link; real junction removal keeps the target; mutants X1, X2, X3, X5, X7 killed |
| F3 P2 fold replaced the checked path | `brief_lint.read_task_file`: `_spellings` = raw plus folded when different; every spelling must pass containment (a refusal of either stands); two different existing objects are refused as ambiguous; the one that exists is read | `test_brief_lint.py`: spellings unit test, `..\x` refusals on every system, injected-spellings test (runs on Windows: ambiguous, second leaves, raw leaves, same object, only one exists, neither exists), Linux-only regression with `task\report.md` a symlink out and `task/report.md` an ordinary file (skipped on Windows: no backslash file names), Linux ambiguity and literal-backslash-alone tests; mutants X8, X9, X10 killed (the two Windows survivors M1 and M8 are now killed here) |
| F4 P3 Windows symlinks untested | file, dangling file, directory and dangling directory symlink test runs on every system and skips only when `os.symlink` fails, with that reason; the symlink mode bit is covered by the synthetic table everywhere | on this machine symlink creation is not permitted (Windows without privilege), so these 2 tests skip here with that reason; the mode bit rows run and mutant X1 is killed; the symlink tests themselves are proven by a CI run on a runner that allows them |

### Class sweep: old Python 3.12 result vs new result, per row of the reviewer's table

Callers: A `cli_worker.is_link` (tree-child deletion, transcript folder, log and session-directory filters, scratch entries); B `codex_backend.is_link` (rollback identity check, scratch admission, session-root guard, subdirectory pruning); C `usage_snapshot` walk; D `codex_hooks.no_links` (pinned); E `purge_tmp._is_link` (not changed).

| Row | Old (3.12) | New | Equal or stricter, reason |
|---|---|---|---|
| missing path | False | False | equal (A, B, C, D) |
| NUL in path | False | False | equal |
| broken symlink | True (mode) | True (mode) | equal |
| Windows directory symlink | True (mode) | True (mode) | equal |
| junction | True (tag) | True (tag) | equal; on 3.11 the old code raised (A, B, C) or passed silently (D): now a link, stricter |
| reparse point that is neither | False | False (tag known); True only when the interpreter reports no tag (3.11 unverified) | equal; the unreported-tag case is stricter on purpose and cannot break removal: `remove_link` unlinks a non-directory |
| permission or I/O error | A, B: propagated (`is_symlink`); C: False, the walk then skipped the directory; D: propagated | A, B: propagate; C: the directory is pruned (same outcome, no error escapes); D: `ValueError` refusal | A, B equal; C equal in outcome; D equal (refused) and now the guard's own message |
| linked parent, ordinary leaf | leaf only for A, B, C; D visits every parent | unchanged: leaf only for A, B, C; D visits every parent (tested) | equal |

`read_task_file`, old (raw spelling only) vs new (raw and folded):

| Input | Old | New |
|---|---|---|
| `tasks/T.md` (no backslash) | read, or refused if outside | the same (one spelling) |
| `..\x` on Windows | outside, refused | outside, refused (both spellings resolve alike) |
| `..\x` on Linux | literal file inside, not refused (a CI failure) | refused (folded spelling leaves the checkout) |
| `task\r.md` on Linux, literal symlink out, `task/r.md` ordinary | refused (raw leaves) | refused (raw leaves; the raw check is kept) |
| `task\r.md` on Linux, literal file and a different `task/r.md` | read the literal file | refused as ambiguous (stricter: two objects) |
| `task\r.md` on Linux, only the literal file | read it | read it (folded does not exist) |
| `tasks\T.md` on Linux, only `tasks/T.md` | not found, nothing read | read the folded one |
| neither exists | nothing read, no problem | the same |

### Guard logic changed (round 1, second reviewer required)

- `fs_links.is_link` / `codex_hooks.is_link` (pinned): before round 1 any `OSError` was False and any reparse attribute was a link; now missing is False, other errors propagate, and a link is a symbolic link or a junction. Against the old 3.12 behaviour: equal, except where noted above as stricter (3.11 only).
- `codex_hooks.no_links`: an uninspectable component is a `ValueError` refusal (the old code aborted with the `OSError`); a reparse point that is no link is no longer refused (equal to the 3.12 behaviour before this task, where only a junction by tag or a symlink was refused).
- `brief_lint.read_task_file`: raw and folded spellings both checked, ambiguity refused. Stricter than the old code for every input; the only newly accepted object is the folded-only file, which the old code did not find at all (no refusal was lifted).
- `cli_worker` removal: `remove_link` replaces `is_symlink() ? unlink : rmdir`; for a symlink and a junction the call is the same as before; for a non-directory entry it is `unlink` (the old code would have called `rmdir`).
- `usage_snapshot`: an inspection error prunes the directory.

### Checks (worktree, Windows, 3.12.10, via `test_slot.py`)

- `test_fs_links, test_brief_lint, test_codex_hooks`: 391 passed, 5 skipped (2 symlink creation not permitted here; 3 Linux-only backslash-file tests).
- `test_cli_worker, test_cli_worker_codex, test_codex_hooks, test_codex_hook_probe, test_brief_lint, test_cli_worker_live, test_cli_worker_identity, test_setup_project` (run after the code change): 837 passed, 4 skipped.
- `ruff check --config ruff.toml .` from `tools/agent-workflow`: `All checks passed!`; `ruff format --check --config ruff.toml .`: `84 files already formatted`.
- `not_run`: Linux, Python 3.11, the two symlink-creation tests (this account cannot create symlinks), the three Linux-only backslash tests, a live cloud or deduplicated reparse file (covered by synthetic `lstat` results only: a double, not live evidence).

### Mutants (scratch copy, `.tmp/T-TOOL-1/mutate.py`): 11 run, 11 killed

X1 drop the symlink-mode branch; X2 any tag is a junction; X3 unreported tag is no link; X4 permission error reads as not a link; X5 `remove_link` always `rmdir`; X6 pinned `no_links` skips an uninspectable component; X7 pinned copy: any tag is a junction; X8 `_spellings` returns the raw spelling only; X9 no ambiguity check; X10 only the raw spelling checked; X11 snapshot walk does not prune on error. All killed here (M1 and M8, which survived in round 0 on Windows, are X1 and X8).

### Noticed, not done

- `purge_tmp._is_link` still answers "any reparse point" (not part of this task's call sites; its `_remove_link` tries `rmdir` then `unlink`, so a file is removed). Aligning it with `fs_links` is a separate change to a guard.
- The pre-existing gaps the reviewer lists (session-root ancestor links, `usage_snapshot` root not checked) are unchanged.
- Scratch: `.tmp/T-TOOL-1/bt*` still present (same reason as above); `.tmp/T-TOOL-1/mutate.py` and `probe.py` kept. No process left running; no Git write.

## Round 2 (QA feedback: F5, `.tmp/T-TOOL-1-review/retest1.md`)

### F5 P2: an inspection error aborted cleanup and the turn bookkeeping

Rule applied: the helper `fs_links.is_link` and `codex_hooks.no_links` are untouched (a guard refuses on an inspection error). Every cleanup or scan boundary records the entry as failed (`path: PermissionError: ...`), never enters or removes it, and goes on. The post-turn bookkeeping of `run_codex_turn` runs whatever cleanup does.

Fixes:
- `cli_worker.py`: `failure_line`, `entry_kind` (link, dir or file; may raise). `remove_tree_no_follow` and `clean_scratch` classify each entry inside `try/except OSError` (failure recorded, entry skipped, loop continues; the directory with a failed child is kept; a retire keeps the scratch directory while anything failed). `clean_scratch` also records an unreadable scratch directory. `purge_transcript` checks folder, log and session directory per entry (and the folder iteration) the same way and records an unlistable projects folder.
- `codex_backend.session_files(home, thread_id, failed=None)`: an uninspectable root, directory or file is appended to `failed` and skipped (a directory is not entered); `purge_session` passes its list. With `failed=None` the error still propagates (documented in the docstring).
- `cli_worker.run_codex_turn`: `clean_scratch` sits in `try/except Exception`; an abort becomes a `leftovers` line, printed as the existing `WARNING: scratch not fully removed`, and the result, usage, registry, ledger and status code after it run.

### Call-site table (every `is_link`, `remove_link`, pinned copy)

| Call site | Kind | Inspection error | Bookkeeping after it |
|---|---|---|---|
| `fs_links.is_link`, `codex_hooks.is_link` | helper | propagates (unchanged) | n/a |
| `codex_hooks.no_links` (+ `trusted_paths`, `fingerprint`, image and receipt paths, probe) | guard | `ValueError` refusal (unchanged) | n/a |
| `codex_backend.prepare_scratch` (root and worker admission) | guard | propagates before the worker starts; `run_codex_turn` marks the worker `error refused` and re-raises (existing `except (SystemExit, OSError, ValueError)`) | status written |
| `codex_backend` rollback identity check (`is_link(path)` in the `except BaseException` handler) | guard inside a handler | caught by its own `except OSError`, noted on the original exception, which is re-raised | n/a |
| `cli_worker.entry_kind` in `remove_tree_no_follow` | cleanup | recorded, entry skipped, loop continues (new) | caller records |
| `cli_worker.entry_kind` in `clean_scratch`; `scratch.exists()`, `is_link(scratch)`, `iterdir()` | cleanup | recorded, entry skipped, loop continues; unreadable scratch returned as one failure (new) | `run_codex_turn` and `retire` report the list |
| `cli_worker.remove_link` (both removal sites) | cleanup action | inside `remove_entry`'s `except OSError` (already) | unchanged |
| `cli_worker.purge_transcript`: folder filter, log, session directory, `iterdir`, glob | scan | recorded in `failed`, entry skipped (new) | `retire` prints `NOT removed` and exits 1 after saving the retired status (the status is saved before cleanup) |
| `codex_backend.session_files` (root, subdirectories, files) | scan | recorded in `failed`, not entered (new); `failed=None` propagates | `retire` as above |
| `usage_snapshot.is_link_or_unreadable` | scan | pruned (round 1) | snapshot continues |

Cleanup calls that sit before bookkeeping: `run_codex_turn` (`clean_scratch`, before result, usage, registry, ledger: now guarded). `retire` runs cleanup after `status = retired` is saved (checked, no change). The Claude `run_turn` path has no cleanup call. No other cleanup precedes bookkeeping (grep of `clean_scratch`, `purge_session`, `purge_transcript`: lines in `run_codex_turn` and `retire` only).

### Tests (an injected `lstat` denial, a double and not a real ACL)

`test_cli_worker_codex.py`: `clean_scratch` with `a-denied.txt`, `m-dir/inner.txt`, `z-ok.txt` (failure reported, the others removed, the denied one untouched, retire keeps the directory); unreadable scratch; recursive removal with denied children at two depths; end-to-end turn with the fake leaving a file that is denied (worker `idle`, turn 1, ledger row `ok`, result file written, warning names the file, file untouched); end-to-end turn whose cleanup raises `OSError` (same bookkeeping, `scratch cleanup aborted` on stderr); Codex session scan with a denied directory (the other session purged, directory not entered, `failed` names it, `failed=None` propagates) and a denied sessions root. `test_cli_worker.py`: transcript purge with a denied folder, log and session directory (the healthy folder purged, 3 failures, denied entries untouched) and an unlistable projects folder.

### Checks

- `test_cli_worker, test_cli_worker_codex, test_fs_links, test_cli_worker_live, test_cli_worker_identity, test_codex_hooks`: 761 passed, 3 skipped; after the last comment edit `test_cli_worker_codex`: 330 passed, 1 skipped.
- `ruff check --config ruff.toml .` (from `tools/agent-workflow`): `All checks passed!`; `ruff format --check --config ruff.toml .`: `84 files already formatted`.
- `not_run`: Linux, Python 3.11, a real ACL denial (only an `lstat` double), a real cleanup abort.

### Mutants (scratch copy, `.tmp/T-TOOL-1/mutate2.py`): 8 run, 8 killed

Y1 recursion raises on an inspection error; Y2 `clean_scratch` entry raises; Y3 `run_codex_turn` cleanup not guarded; Y4 transcript folder error raises; Y5 session scan always raises; Y6 unreadable scratch raises; Y7 unlistable projects folder raises; Y8 `entry_kind` reads an error as a plain file.

### Guard logic changed

None: no hook, guard, `no_links`, `purge_tmp` or `recall` code changed in round 2. The scan and cleanup code now records instead of raising; it never removes an entry it could not inspect.

### Noticed, not done

- A cleanup exception that is not an `OSError` is also reported rather than raised in `run_codex_turn` (deliberate: the worker must be finalized); it is not hidden, the type and message are printed.
- Same as before: `purge_tmp._is_link` alignment; session-root ancestor links; scratch `bt*` folders under `.tmp/T-TOOL-1`.

### CI-3: `test_project_config.py::test_malformed_bindings_are_refused_by_field[path6-pkg.config-needs python.package]` (CI run 42894668263)

- Cause (test): every case mutated the live `.agents/project.json`; the case "module `pkg.config` needs `python.package`" holds only while the live `python.package` is null. Main now binds `python.package: curation`, so nothing raised. No code defect: `project_config.py` refuses as documented.
- Fix (test only): `_base(package, module)` builds the two dependent values itself; `_mutated` starts from it. The refusal of a module without a package is its own test with `package=None` set in the case (`test_a_runtime_module_needs_a_package`); the second case `test_a_runtime_module_with_a_package_is_accepted` (packages `pkg` and `curation`) proves the same module value is accepted with a package; the remaining malformed-binding cases run with both package states (`package-null`, `package-curation`); `test_the_binding_loads_with_and_without_a_package` writes both variants to a copy under `tmp_path` and loads them. The values the file depends on are stated at the top of the test module.
- Evidence: 34 passed on this branch (binding: package null). Probe `.tmp/T-TOOL-1/ci3.py`, a scratch copy whose `.agents/project.json` is main's binding (`package: curation`, `runtime_config_module: null`, read from main, not edited): fixed test 34 passed; the test as committed in `a040a78` 1 failed, 16 passed (the CI failure reproduced). `ruff check` `All checks passed!`; `ruff format --check` `84 files already formatted`.
- Class sweep (tests that read the live binding or another live file): `test_project_config.py` fixed as above (`test_the_checked_in_binding_loads` asserts only `root`, a non-empty name and branch, the agent key set: no package value). `test_run_approval_gate.py::_BINDING = project_config.load()`: `test_an_unbound_runtime_module_is_a_clear_setup_error` and `test_a_real_profile_records_and_checks_clean` read `runtime_config_module` but guard themselves with a named skip, so they cannot fail with the binding; their coverage does depend on it (noticed, not changed: a copy-based version needs the gate to take a root). `test_setup_project.py`: `test_previous_project_tokens_are_found_outside_excluded_paths` uses `foreign_bindings[0]` of a copy and needs the list non-empty (stated by the test's own use; not changed); `test_apply_binds_a_copy_and_is_idempotent` changes `git.integration_branch` itself and checks only that; `setup_project.py` checks that the package directory `<src_dir>/<package>` exists when a package is bound (line 149), and its tests run on copies of the checkout; whether those tests pass with `package: curation` was not run here (`not_run`; the PM's suite run after merging shows it).
