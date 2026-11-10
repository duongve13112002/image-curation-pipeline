[NEW TASK: T-TOOL-5] Make the Linux jobs of the CI workflow green: fix the two repository defects that CI window 4 revealed (CI-5 in the anchored file tool, CI-6 in a `tools/ci` test), without weakening any refusal.

Kind: code
R-IDs: R-040
Task file: tasks/active/T-TOOL-5-ci4-linux.md
Approach note: none: the failing lines are in `.tmp/ci-run-4/failed.short.log` in your worktree (copied there by the PM; read the whole file first); the two root-cause leads below come from reading `tools/agent-workflow/anchored_fs.py` and `tools/ci/gh_ci.py`
Test sets: not applicable: PM tooling under `tools/agent-workflow` and `tools/ci`; no pipeline class suite is touched; run only the tests of the files you change
Root cause: (CI-5, lead to confirm from the source) `anchored_fs.require_platform` (about line 209) decides whether the platform has descriptor-relative operations by looking up the CURRENT attributes `os.open`, `os.stat`, `os.unlink`, `os.rmdir`, `os.mkdir`, `os.listdir` in `os.supports_dir_fd`, `os.supports_follow_symlinks` and `os.supports_fd`. Those sets hold the original built-in functions, so a test that replaces one of them with a denying wrapper makes the membership test false and the tool refuses with "this platform lacks descriptor-relative file operations" before it reaches the denied operation. On Windows the function returns early, so the tests passed here and the POSIX branch of every test that patches an `os` function was never executed before this CI run. (CI-6, lead to confirm) `test_interrupt_during_wait_cancels_our_run_and_ends_private` raises `KeyboardInterrupt` from the FIRST `time.sleep` that `gh_ci` calls, assuming that sleep is the poll in `wait_completed`; `gh_ci` also sleeps in `wait_visibility` and in the run lookup of `dispatch`, before a run id is bound, so when one of those polls first (a slower runner) nothing is cancelled and the test fails. It failed on one of four jobs and passed in window 3: the order depends on timing.
Class sweep: write these lists under `## Step 0` BEFORE changing code, then fix every row. (a) Every place in `tools/agent-workflow` and `tools/ci` where code decides by the identity of a function or module attribute that a test may replace (`in os.supports_*`, `is`, registries keyed by function). (b) Every test double in `tests/test_agy_purge.py` and `tests/test_anchored_fs.py` that replaces an `os` or `pathlib` function: for each, the exact call the POSIX branch of `anchored_fs.py` makes (positional and keyword arguments: a single name plus `dir_fd=`, a descriptor instead of a path for `os.listdir`, `follow_symlinks=False`), whether the double accepts that call, whether its match on the argument (for example `str(path).endswith(...)`) still selects the intended entry when the argument is a single name or a descriptor, whether it can recurse into itself, and whether the message the test asserts (full path) is what the POSIX branch prints. (c) Every test in `tools/ci/tests` that injects a fault by call order or call count (first sleep, n-th command) rather than by state: which earlier calls can take that slot under load.

## Brief header

- **Goal:** the steps "Tests of tools/agent-workflow" and "Tests of tools/ci" pass on `ubuntu-latest` and `windows-latest` with Python 3.11 and 3.12. The anchored file tool still refuses on a platform that really lacks the operations, and still reaches the denied operation (and names its path) when a test denies one.
- **Evidence (CI run 42918268929 on `1f6f6e2`; both Windows jobs green; `tests/profile`, lint, mypy, schema drift green on all four):**
  - **CI-5:** `ubuntu-latest`, Python 3.11 and 3.12: 12 failed, 3288 passed, 76 skipped. `tests/test_agy_purge.py`: `test_done_read_error_names_the_done_file`, `test_inspection_errors_other_than_missing_are_a_refusal_with_the_path[40, 9, 20, 13, 5, 22]`, `test_a_true_enoent_is_absent_for_that_artifact_only` (2 == 0), `test_denied_listing_is_a_refusal_with_the_path`, `test_denied_inspection_is_a_refusal_with_the_path`, `test_a_failed_removal_is_reported_and_the_others_go_on` (2 == 3); `tests/test_anchored_fs.py::test_remove_tree_collects_failures_and_keeps_the_directory` (`anchored_fs.Unsafe: this platform lacks descriptor-relative file operations; nothing was touched`). Every one prints that same refusal.
  - **CI-6:** `ubuntu-latest`, Python 3.12 only: `tools/ci/tests/test_gh_ci.py::test_interrupt_during_wait_cancels_our_run_and_ends_private`: `assert [] == ['1001']`; captured log: "interrupted: restoring private", "repository is private (verified by read-back)" and no dispatch line.
- **Required behaviour:**
  1. **CI-5:** the platform capability is a fact about the interpreter and the system, established from the real functions (for example once, when the module is loaded), never from whatever is bound to the `os` attributes at call time. The operations themselves keep going through the `os` attributes, so a test that denies one still takes effect. The refusal stays: add a test that makes the capability absent (for example an emptied `os.supports_dir_fd` before the capability is established, or the decision function called with the sets as arguments) and asserts the refusal and that nothing was touched; it must run on Linux and say `not_run` on Windows honestly if it cannot run there.
  2. **Sweep list (b):** fix every double that would fail or select the wrong entry on POSIX once the refusal no longer hides it. You cannot run Linux here: reason from the installed standard-library source and the POSIX branch of `anchored_fs.py`, write the reasoning per test in the list, and mark each "proven by next CI run".
  3. **CI-6:** the test interrupts the wait for completion itself: the fault is tied to the state (a run id is bound and the completion poll is waiting), never to the count of sleeps. If the sweep shows that `gh_ci` itself loses a bound run on an interrupt in some window (a real defect, not a test defect), say so with the line and fix it only if the fix is a few lines; otherwise report it.
  4. Sweep list (c): fix every other order-dependent fault injection you find in `tools/ci/tests`.
- **Pre-mortem (PM):** the dangerous outcome is a capability check that passes where the operations are missing, so that the tool falls back to path-based operations: there must be no such fallback, and the new test proves the refusal. A capability established at import must not be bypassable by the tests' own patches (establish it from the original functions, before any test can patch them). Nothing in this task may make a path deletable that is refused today.
- **Scope:** `tools/agent-workflow/anchored_fs.py` (only `require_platform` and what it needs), `tools/agent-workflow/tests/test_agy_purge.py`, `tests/test_anchored_fs.py`, `tools/ci/tests/test_gh_ci.py` (other `tools/ci/tests` files only for list (c)), `tools/ci/gh_ci.py` only under item 3, `tools/agent-workflow/README.md` only if a message changes, this task file.
- **Out of scope:** every other tool and hook; the Windows branch of `anchored_fs.py`; the real stores under the user's home; the T-TOOL-4 list; Git writes.
- **Done check:** (1) the three sweep lists are in this file and every row is fixed or justified; (2) the capability refusal test exists; (3) on Windows the changed test files pass through `test_slot.py`, and `ruff check` and `ruff format --check` with the tool's `ruff.toml` pass on the changed files; (4) every test of the evidence list has a written POSIX trace ending in the expected assertion; (5) 3 to 6 mutants on the changed lines, listed with killed or survived (a mutant that only Linux can kill is listed as such).
- **Output:** Step 0 (the sweep lists, unknowns, at most 5 ranked questions, plan, finish line) under `## Step 0`, then continue without waiting: the fix list is approved by the PM. Report under 15 lines in the ORCHESTRATION 8.4 format; details under `## Report`.
- **Step budget:** about 40 tool calls. **Run limit:** 60 minutes. CPU only, no network, no paid calls, no installs.
- **Trivial:** no.

## Rules

- You work in the worktree and branch you are started in; never edit the main checkout, whose hooks are live. Run only the tests of the files you touch, through `tools/agent-workflow/test_slot.py` with `<main checkout>/.venv/Scripts/python.exe` and a `--basetemp` under your worktree's `.tmp/`.
- Python 3.11 and 3.12, Windows and Linux: nothing newer than 3.11; cite the installed standard-library source for each behaviour you rely on (`os.supports_dir_fd`, `os.supports_fd`, `os.supports_follow_symlinks`: what the sets contain and how membership is decided).
- A test denies the real lowest operation the code reaches; never replace a whole helper of the tool with a raising double.
- Research evidence: one row per standard-library behaviour you rely on.
- Before the report, remove what you created under `.tmp/` except small cited files.

## Step 0

**Unknowns (none blocks work; no question asked):** (1) Linux cannot run here: every POSIX claim below is a trace from the source, "proven by next CI run". (2) The CI-6 lead is incomplete: see list (c).

**Configuration impact:** none. No user or deployment value is added; `require_platform` keeps its literal message (`protocol-bound`: wire text asserted by tests); the six `os` function names it checks are `artifact-bound` (the OS API surface this tool needs).

**Research evidence**

| Behaviour relied on | Source (installed 3.12.10; same code in 3.11) | Class |
|---|---|---|
| `os.supports_dir_fd`, `os.supports_fd`, `os.supports_follow_symlinks` are plain `set`s of the built-in function objects bound when `os` is imported (`_set.add(_globals[fn])` inside `_add`, `Lib/os.py` lines 102-182); membership is by object identity/hash of the function | `Lib/os.py` 102-182 | source-verified |
| `supports_dir_fd` holds `open`, `stat`, `unlink`, `rmdir`, `mkdir` on Linux (`HAVE_OPENAT`, `HAVE_FSTATAT`, `HAVE_UNLINKAT` for unlink and rmdir, `HAVE_MKDIRAT`); `supports_fd` holds `listdir` (`HAVE_FDOPENDIR`); `supports_follow_symlinks` holds `stat` (`HAVE_FSTATAT`) | `Lib/os.py` 109-123, 135, 171 | source-verified |
| POSIX `Popen._wait(timeout)` busy-polls with `time.sleep(delay)` through the shared `time` module, so `monkeypatch.setattr(gh_ci.time, "sleep", ...)` replaces `subprocess`'s sleep too; the Windows `_wait` waits on a handle and never sleeps | `Lib/subprocess.py` 2021-2047 | source-verified |
| `os.listdir(fd)` is the descriptor form that `supports_fd` advertises | `Lib/os.py` 135 | source-verified |

### Sweep list (a): decisions by the identity of a replaceable function or module attribute

| # | Place | Decision | Verdict |
|---|---|---|---|
| a1 | `anchored_fs.py:213-219` `require_platform` | `fn in os.supports_*` with the CURRENT `os.open`, `os.stat`, `os.unlink`, `os.rmdir`, `os.mkdir`, `os.listdir` | **defect (CI-5)**: fix: originals bound at import, decision made once |
| a2 | `anchored_fs.py` 306, 345, 368, 369, 488 `getattr(os, "O_*", 0)` | integer flag constants, not functions; no test replaces them | justified, unchanged |
| a3 | `tests/test_cli_worker_codex.py:2206` `kwargs["stdin"] is subprocess.DEVNULL` | identity of a constant (an int) in an assertion, not a decision in code | justified |
| a4 | `tools/ci/gh_ci.py`, `tools/agent-workflow/*.py` other decisions | grep for `in/is/==` against `os`/`shutil`/`subprocess`/`time`/`signal` attributes and for function-keyed dicts found no other | none |

### Sweep list (b): doubles of `os` functions in the two test files, against the POSIX branch

POSIX calls made by `anchored_fs.py`: `lstat` = `os.stat(name, dir_fd=fd, follow_symlinks=False)` (line 257); `names` = `os.listdir(fd)` (270, an `int`); `open_dir` = `os.open(name, flags, dir_fd=fd)` (308); `read_file` = `os.open(name, flags | O_NOFOLLOW, dir_fd=fd)` (350); `unlink` = `os.unlink(name, dir_fd=fd)` (390); `open_root` = `os.open(base, flags)` (488). `os.lstat` is never called on POSIX. Error text uses `self.child(name)` = `os.path.join(self.path, name)`, a full path, because every `Dir.path` is the full chain path from `open_chain(stack, str(home), STORE_PARTS)` / `open_chain(stack, str(root), RESULTS_PARTS)` and `open_dir` joins the child name onto it.

| # | Double | Accepts the POSIX call? | Match on the argument | Recursion | Asserted text vs POSIX print | Result |
|---|---|---|---|---|---|---|
| b1 | `test_agy_purge.py:329` `deny(path, *a, **k)` for `os.open` (`test_done_read_error_names_the_done_file`) | yes: `name` positional, `dir_fd=` in `**k` | `str(path).endswith("<JOB>.done")` on the single name `"<JOB>.done"`: still selects it; other opens (`.json`, directories, base) do not end that way | no: calls `real_open` (captured at import) | raises `PermissionError(13, "denied")` inside `read_file`'s `try`, caught as `OSError` (359) and printed as `f"{path}: cannot be read: ..."` with `path = results.child(name)` = full `.../_results/<JOB>.done`: equals `done_path` | passes once the refusal no longer hides it; **proven by next CI run** |
| b2 | `deny_names` `wrap(real_lstat)` for `os.lstat` and `wrap(real_stat)` for `os.stat` (`inner(path, *a, **k)`), used by 9 tests | yes for `os.stat(name, dir_fd=, follow_symlinks=False)`; `os.lstat` is simply unused on POSIX | `os.path.basename(str(name)).endswith(".lock")` on a single name: selects `<CID>.lock` only | no: `real` is the import-time function | the double raises with the single name; `Dir.kind` wraps it as `f"{self.child(name)}: cannot be inspected: ..."`: full `.../presence/<CID>.lock` = `str(lock)` | see b3-b5 |
| b3 | `test_inspection_errors_other_than_missing...[6 codes]` (b2 with `OSError(code)`) | as b2 | as b2 | no | `kind` raises `Unsafe` (not ENOENT) with the full path → `EXIT_REFUSED`; `snapshot` equal: the plan counts entries before deleting (same flow as Windows) | **proven by next CI run** |
| b4 | `test_a_true_enoent...` (b2 with `FileNotFoundError(ENOENT)`) | as b2 | as b2 | no | `kind` returns `"absent"` for the lock only; `.exists()` on `brain/<CID>` goes through `os.stat(Path)`: basename not `.lock`, real stat; exit 0 | **proven by next CI run** |
| b5 | `test_denied_inspection...` (b2 with `PermissionError`) | as b2 | as b2 | no | as b3 | **proven by next CI run** |
| b6 | `test_agy_purge.py:598` `listdir(arg=".")` for `os.listdir` (`test_denied_listing...`) | yes: one positional `int` | `isinstance(arg, int)` branch: `os.fstat(arg)` identity against `sub_id` taken from the real `stat(sub)`; the descriptor held for `sub` is opened by `open_dir` (`O_NOFOLLOW`), so same device and inode: selects `sub` only; other directories list through `real_listdir(fd)` | no: `os.fstat` and `real_listdir` are not patched | `names()` prints `f"{self.path}: cannot be listed: ..."` with `self.path` = `.../brain/<CID>/sub` = `str(sub)` | **proven by next CI run** |
| b7 | `test_agy_purge.py:631` `unlink(path, *a, **k)` (`test_a_failed_removal...`) | yes: `dir_fd=` in `**k`, forwarded to `real_unlink` | `os.path.basename("<CID>.db-wal") == wal.name` on the single name: selects it | no | `remove_tree` catches `OSError` and appends `failure_text(path, exc)` with `path = child(name)` = full `wal` path; the tool prints `NOT removed <that>`: `f"NOT removed {wal}"` is a prefix of it; others go on; exit 3 | **proven by next CI run** |
| b8 | `test_anchored_fs.py:71` and `76` `deny`/`deny_stat` for `os.lstat`/`os.stat` (`test_only_a_true_missing_entry_is_absent`) | yes (`os.stat(name, dir_fd=, follow_symlinks=False)`) | `basename == "f.txt"` on the name | no | `Dir.kind` full path | already green on Linux in CI run 4 (root opened before the patch); no change |
| b9 | `test_anchored_fs.py:198` `unlink(path, *a, **k)` (`test_remove_tree_collects_failures...`) | yes | `basename == "keep.txt"` | no (`real_unlink` bound before the patch) | `failed[0]` = `failure_text(child("keep.txt"), exc)` contains `keep.txt`; `gone.txt` removed; directory kept | **proven by next CI run** |
| b10 | `test_agy_purge.py:41` module-level `real_*` bindings | taken at import, before any patch | n/a | n/a | n/a | fine |

No `pathlib` function is replaced in either file. The root cause is the same for b1-b7 and b9 (the refusal hid every one); the doubles themselves need no change. One robustness gap in the doubles is fixed anyway: none found, so no double changes (justified by the traces above).

### Sweep list (c): fault injection by call order or count in `tools/ci/tests`

| # | Test | Slot | What can take it under load | Verdict |
|---|---|---|---|---|
| c1 | `test_gh_ci.py::test_interrupt_during_wait_cancels_our_run_and_ends_private`: raise from the FIRST `time.sleep` | `gh_ci.time` IS the global `time` module, so the patch also replaces `subprocess`'s sleep: on POSIX `Popen._wait(timeout)` calls `time.sleep` whenever a child (the fake `gh`) has not exited at the first poll; the first sleep was then inside `gh repo edit` before dispatch (no dispatch line, no run id), not in `wait_completed`. `wait_visibility` and `find_run` can also take it. Windows `_wait` never sleeps, so it passed here | **defect (CI-6)**: fix: patch only `gh_ci`'s `time` name (a namespace copy), and raise only when the state file shows a bound run (phase `running`, `run_id` set) and once |
| c2 | `fake_cli.py` `fail.<key>` = int, `hang.call` = n | counts calls of ONE named kind (`edit_private`, `dispatch`, `run_view`), kept in the fake's own state file | only calls of that kind count; the tool's own sequence decides, no timing | justified |
| c3 | `run_completes_after_views`, `run_appears_after_lists`, `stale_reads` | counters per kind of call | deterministic count; but the default `run_wait_timeout_seconds=0.5`, `run_appearance_timeout_seconds=0.3`, `visibility_poll_timeout_seconds=0.2` bound the polling by wall clock, so a slow runner could time out before the count is reached (a timing risk, not an order dependence; `test_stale_read_back` already raised its limit) | noticed, not done (outside the brief: no failure seen) |
| c4 | `test_round1.py:95` `delay_seconds: {"run view": 4}` with `command_timeout_seconds=1` | delay by kind of call | every `run view` is delayed; not a slot | justified |
| c5 | `test_foreign_unfinished_run...` wraps `Tool.dispatch` | wraps the method, injects after `dispatch` returns (state-based) | n/a | justified |

**Real defect in `gh_ci` itself?** No. An interrupt between `gh workflow run` returning and `run_id` binding (`dispatch`, lines 465-478) leaves `run_id` local `None`, but `state["dispatched"]` was written before the call (465-466) with the correlation value, so `restore` -> `own_run_from_state` (572-573, 504-516) finds the run by correlation when exactly one matches. The only residue is more than one match or a failed lookup, which `restore` already logs; not changed.

**Plan (finish line = Done check 1-5)**
1. `anchored_fs.py`: bind the originals at import, add a pure `operations_listed(...)`, compute `_PLATFORM_READY` once, `require_platform` reads it.
2. `test_anchored_fs.py`: tests for the pure decision (runs on Windows with the real sets), an import-time test with emptied `os.supports_dir_fd` (POSIX only; `not_run` on Windows with a skip reason), and one proving a patched `os.open` no longer changes the capability.
3. `test_gh_ci.py`: state-based interrupt, patching only `gh_ci.time`.
4. Run both test files through `test_slot.py`, `ruff check`, `ruff format --check`; 3-6 mutants on a scratch copy.
5. Report.

## Report

**Current status:** both fixes written; Windows checks green; the Linux jobs are `not_run` here and proven only by the next CI run.

**Changes**
- `tools/agent-workflow/anchored_fs.py`: `_DIR_FD_OPS`, `_FOLLOW_OP`, `_FD_OP` bound at import (the original built-ins that `os.supports_*` hold); pure `operations_listed(supports_dir_fd, supports_follow_symlinks, supports_fd)`; `_PLATFORM_READY` computed once at load (`IS_WINDOWS or (O_NOFOLLOW and O_DIRECTORY and operations_listed(...))`); `require_platform` only reads it. Same message; no fallback exists. Operations still go through the `os` attributes, so a denying double still takes effect.
- `tests/test_anchored_fs.py`: `test_operations_listed_accepts_a_full_platform`, `..._refuses_when_one_operation_is_absent[7]`, `test_replacing_os_functions_does_not_change_the_capability` (the CI-5 regression), `test_a_platform_without_the_capability_is_refused_and_nothing_is_touched` (forces `_PLATFORM_READY=False`, counts `os.open`: zero calls, tree unchanged; runs on both OSes), `test_emptied_os_supports_sets_make_a_fresh_load_refuse` (real emptied `os.supports_dir_fd`, fresh private load; POSIX only: `not_run` on Windows, skip reason printed).
- `tools/ci/tests/test_gh_ci.py`: the interrupt now fires once, when the state file shows phase `running` with `run_id == 1001` (the completion poll), and patches only the name `gh_ci.time` with a namespace, not the process-wide `time` module. Root cause is not what the brief's lead said: POSIX `subprocess.Popen._wait` calls `time.sleep` (`Lib/subprocess.py` 2047) through the shared module whenever the fake `gh` has not exited at the first poll, so the first "sleep" was inside `gh repo edit`, before any run existed. Windows `_wait` never sleeps.
- `gh_ci.py` unchanged: no run is lost on an interrupt (state carries `dispatched` and the correlation value before the call; `restore` finds the run by correlation).
- The doubles in `test_agy_purge.py` and `test_anchored_fs.py` need no change (list (b) traces b1-b9: single-name and descriptor arguments, `dir_fd=` in `**k`, no recursion, full-path messages).

**POSIX traces of the 12 evidence failures:** b1 (`.done` read), b3 x6 (inspection codes), b4 (ENOENT), b5, b6 (listing), b7 (failed removal), b9 (`test_remove_tree...`): each ends in the asserted line (full path in the refusal, exit 0 or 3, `keep.txt` in `failed`) once `require_platform` stops refusing; all "proven by next CI run".

**Checks run (Windows, through `test_slot.py`, main-checkout venv, Python 3.12.10):** `test_anchored_fs.py` + `test_agy_purge.py`: 135 passed, 4 skipped (before the format-only change; after it `test_anchored_fs.py` alone: 35 passed, 3 skipped); `tools/ci/tests/test_gh_ci.py`: 39 passed. `ruff check` and `ruff format --check` with each tool's `ruff.toml` on the 3 changed Python files: "All checks passed!", "already formatted" (after one `ruff format` of the new tests).

**Mutants (scratch copy, `test_anchored_fs.py`):** M1 `operations_listed` reads the current `os` attributes: killed. M2 drop the `listdir` check: killed. M3 `require_platform` never refuses: killed. M5 `and`->`or` on the follow-symlinks check: killed. M4 `_PLATFORM_READY` constant true: survived on Windows (the import-time branch is skipped there); only `test_emptied_os_supports_sets...` kills it, on Linux. `gh_ci` test: a mutant that goes back to the global `time.sleep` is killable only on Linux: `not_run`.

**Research evidence:** see the table under Step 0 (4 rows, source-verified, installed 3.12.10).

**Configuration audit:** no user or deployment value added or changed: nothing to configure; retained literals: the refusal message (`protocol-bound`, asserted verbatim), the `os` function names (`artifact-bound`), the fake run id 1001 in the test (`test-only`).

**not_run:** Linux execution of everything (no Linux here); `test_emptied_os_supports_sets_make_a_fresh_load_refuse` on Windows; Python 3.11 runs.

**Noticed, not done:** (1) `tools/ci/tests/conftest.py` default wall-clock limits (`run_wait_timeout_seconds=0.5`, `run_appearance_timeout_seconds=0.3`, `visibility_poll_timeout_seconds=0.2`) can time out tests with count-based fakes on a slow runner (list c3). (2) `tests/conftest.py:116` `getattr(os, name)` not inspected.

**What the next agent must do:** the PM runs the next CI window; if a Linux test of the 12 still fails, read its message first (the refusal text must be gone). **What must not be repeated:** patching `time.sleep` on the shared `time` module; deciding capability from current `os` attributes.

## Round 1

Lists were derived while reading the tests; the edits followed in the same session (the sweep was not written before the first edit: recorded honestly).

**List (a): terms of `_PLATFORM_READY` and the test that fails when the term is removed**

| Term | Test that fails without it | Where it runs |
|---|---|---|
| `IS_WINDOWS or` | none needed: on Windows dropping it would refuse (all Windows tests fail at `open_root`) | Windows |
| `hasattr(os, "O_NOFOLLOW")` | `test_a_missing_capability_makes_a_fresh_load_refuse[O_NOFOLLOW]` (F1, new) | Linux only: `not_run` here |
| `hasattr(os, "O_DIRECTORY")` | `...[O_DIRECTORY]` (F1, new) | Linux only: `not_run` here |
| `_DIR_FD_OPS` in `supports_dir_fd` | `test_operations_listed_refuses_when_one_operation_is_absent[open/stat/unlink/rmdir/mkdir]`; `...[supports_dir_fd]` fresh load | both / Linux |
| `_FOLLOW_OP in supports_follow_symlinks` | `...[follow]` (mutant M5 killed) | both |
| `_FD_OP in supports_fd` | `...[listdir]` (mutant M2 killed) | both |

**List (b): `test_gh_ci.py` tests whose outcome depends on a short wall-clock default (`conftest.py`: `run_wait_timeout_seconds` 0.5, `run_appearance_timeout_seconds` 0.3, `visibility_poll_timeout_seconds` 0.2, `cancel_wait_timeout_seconds` 0.2)**

| Test | Depends on | Verdict |
|---|---|---|
| `test_green_run_ends_private_with_exit_zero` (completes on view 3) | `wait_completed` must make two views plus a sleep inside 0.5 s, else it cancels (`EXIT_TIMEOUT`) | **fixed**: `run_wait_timeout_seconds=30` |
| `test_run_bound_by_correlation_when_dispatch_prints_no_url` (appears after list 2; the preflight list is call 1) | three `run list` subprocesses inside 0.3 s | **fixed**: `run_appearance_timeout_seconds=30` |
| `test_interrupt_during_wait_cancels_our_run_and_ends_private` (F2) | the completion-poll sleep must be reached before 0.5 s | **fixed**: `run_wait_timeout_seconds=30` |
| `test_wait_timeout_override_changes_when_the_run_is_cancelled` (30 views, 5 s) | 30 subprocess calls inside 5 s: tight on a loaded runner | **fixed**: 60 s (still proves the override: the 0.5 s default would cancel) |
| `test_failed_run...` (2 views), `test_foreign_unfinished_run...` (2), `test_head_mismatch...` (1), `test_overrides_reach_the_command_lines` | `wait_completed` makes its view before it checks the deadline (`gh_ci.py` 521-527), so the completing view needs no sleep or time | no dependence; unchanged |
| `test_stale_read_back_is_not_a_failure` | already 30 s | unchanged |
| `test_private_switch_fails_once_then_succeeds` | a shorter visibility limit only ends the first read-back sooner; the retry is count-based | unchanged |
| `test_run_that_never_appears`, `test_public_read_back_that_never_flips`, `test_wait_limit_cancels...`, `test_cancel_that_never_finishes...`, `test_slow_gh_call...`, `test_private_switch_fails_every_retry...` | the timeout is their purpose, or the result is the same on a slow runner | keep the short limits |

Choice: per-test overrides, not new defaults in `conftest.py`: raising the defaults would make the timeout-purpose tests wait 30 s each, so the per-test change is the smaller one.

**Items**
- **F1 fixed:** `test_emptied_os_supports_sets_make_a_fresh_load_refuse` is now `test_a_missing_capability_makes_a_fresh_load_refuse[supports_dir_fd | O_NOFOLLOW | O_DIRECTORY]` (`monkeypatch.delattr` before the fresh load). POSIX only: `not_run` on Windows (3 skips), proven by next CI run.
- **F2 fixed:** the three tests and one tight limit above.
- **F3 fixed:** the "nothing opened" test also counts `af._win_open` on Windows.

**Checks (Windows, Python 3.12.10, `test_slot.py`):** `test_anchored_fs.py`: 35 passed, 5 skipped (3 new F1 skips, the POSIX descriptor test, a link-privilege skip); `test_gh_ci.py`: 39 passed. `ruff check`: "All checks passed!" for both files; `ruff format --check`: "1 file already formatted" for both (after shortening one trailing comment that the formatter wanted to reflow).

**Mutants (scratch copies, removed):** F3 MB (`open_root` opens the base before `require_platform`): killed on Windows (`1 failed, 23 passed`; it survived before). F1 MA (drop both `hasattr` flag checks): survived on Windows (`35 passed, 5 skipped`), killable only on Linux by the two new cases: `not_run`. F2: the interrupt test with a 1 s `gh run view` delay: with the 0.5 s default it FAILS, with `run_wait_timeout_seconds=30` it PASSES: the fix is exercised.

**not_run:** Linux and Python 3.11; the two F1 flag cases on Windows.

**Noticed, not done:** none new.

## Review record (PM, 2026-11-11)

Security module (the capability check of a deletion tool): two reviewers of different families, neither wrote the change.

- **Review of `6f5a344..1cb66fe`: PASS by both.** Gemini 3.8 Flash high (reading): no finding; all 12 POSIX traces checked against the test doubles; the CI-6 cause confirmed in the POSIX `subprocess` source. Claude Opus 5.5 high (probes): the refusal holds (every descriptor-relative call of the POSIX branch is covered, no path fallback, every entry point goes through `require_platform`), no wrong trace; the changed files on Windows: 135 passed, 4 skipped and 39 passed. Three non-blocking findings, tests only: F1 P3 (no test for a missing `O_NOFOLLOW` or `O_DIRECTORY`), F2 P3 (the interrupt test could time out at the 0.5 s default before the completion poll sleeps), F3 P4 (the "nothing opened" counter saw only the POSIX open).
- **Follow-up (not a counted fix round):** the implementer fixed F1 to F3 in the two test files (no change to `anchored_fs.py` or `gh_ci.py`); the delta is 40 lines of tests. PM decision pending the user's review: the PM read that delta itself instead of a third reviewer run (tests only, the reviewer's own minimal fixes; checked that a fresh load of `anchored_fs.py` reads the two flags only through `hasattr`), and ran the changed test files once on main after the merge.
- **Accepted.** `not_run`: Linux and Python 3.11 (the 12 tests of CI-5, the three fresh-load cases, the CI-6 test): proven by next CI run.
