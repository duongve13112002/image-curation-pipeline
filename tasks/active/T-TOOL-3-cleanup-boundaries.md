[NEW TASK: T-TOOL-3] Close the cleanup error boundaries of the worker tooling: a listing or inspection error during a purge, a scratch cleanup or a retirement is always reported with its path and never stops the independent work around it.

Kind: code
R-IDs: R-040
Task file: tasks/active/T-TOOL-3-cleanup-boundaries.md
Approach note: none: the three findings, their source lines and minimal fixes are in `tasks/active/T-TOOL-1-review.md` (retest 2) and, in full, in `<main checkout>/.tmp/T-TOOL-1-review/codex-retest2.md`
Test sets: not applicable: PM tooling under `tools/agent-workflow`; no pipeline class suite is touched; run only the tests of the files you change
Root cause: T-TOOL-1 made the link helper raise on an entry it cannot inspect (correct for the guards), and its two fix rounds put the error boundary only around the per-entry loops. Three kinds of call stay outside it: directory listings that swallow their own errors in the standard library (`os.walk` without `onerror`, `Path.glob`), inspections that run before the loop (`scratch_problem`, path resolution), and the caller `retire`, which has no boundary of its own. The tests of those rounds replaced whole functions with raising doubles instead of denying the real operation, so they could not see it. The gaps are older than T-TOOL-1 and were found by its reviewer.
Class sweep: every directory enumeration and every inspection (`exists`, `is_dir`, `is_file`, `stat`, `lstat`, `resolve`, `is_link`, `iterdir`, `glob`, `rglob`, `os.walk`, `os.scandir`, `os.listdir`) on a cleanup, purge, scan or retirement path of `tools/agent-workflow/cli_worker.py`, `codex_backend.py`, `purge_tmp.py` and `usage_snapshot.py`. List every site in a table (file:line, call, inside a boundary or not, what the caller sees on an error) BEFORE changing anything; fix the whole class in one change.

## Brief header

- **Goal:** after this task no cleanup path can (a) report "nothing found" or exit 0 while an error hid transcripts or scratch, (b) exit by traceback, or (c) skip a healthy, independent artifact because a sibling failed. A refusal to touch something uninspectable stays a refusal: nothing new becomes deletable.
- **Done check:** (1) the sweep table is in this file and every "outside" row is fixed or justified; (2) for each of F6, F7 and F8 a test denies the real underlying operation (the directory listing, the pre-loop `stat` or `resolve`, one of two sibling artifacts) while metadata stays readable, and asserts the exact failed path in the report, a non-zero summary where the tool has one, the healthy sibling cleaned, and the independent later steps of `retire` done; (3) the changed files' tests pass through `test_slot.py`; `ruff check` and `ruff format --check` with `tools/agent-workflow/ruff.toml` pass.
- **Findings to fix (verbatim source: retest 2):**
  - **F6 P2:** `codex_backend.session_files` (`os.walk` without `onerror`, about line 1306) and `cli_worker.purge_transcript` (`sorted(base.glob('*'))`, about line 1108) lose a listing error inside the standard library, so `purge_session` and `purge_transcript` return nothing with an empty failed list and `retire` prints "no ... found" with exit 0. Also `session_files(..., failed=None)` must raise as its documentation says.
  - **F7 P2:** `clean_scratch` calls `scratch_problem` before its `try` (`cli_worker.py` about 1437 to 1444; `codex_backend.py` about 983 to 993); `retire` (about line 1923) calls `clean_scratch` with no boundary and exits by traceback before the session purge and the report; `purge_transcript` resolves the projects base before its scan `try` and evaluates `log.resolve` outside `remove_entry`'s `try` (about 1103 and 1129).
  - **F8 P3:** in `purge_transcript` the transcript log and the session directory share one `try` (about 1121 to 1127): one failure skips the healthy sibling and the message names only the folder.
  - **CI-4 (revealed by CI run 42906280252, the only red step left: `ubuntu-latest`, Python 3.11 and 3.12, 1 failed, 3142 passed, 73 skipped; both Windows jobs green):** `tests/test_cli_worker.py::test_purge_transcript_records_an_uninspectable_entry_and_purges_the_others` ends in `RecursionError` on Linux. The test helper `deny_lstat` (about line 547) calls `resolve` inside its replacement of `lstat`, and on POSIX `resolve` itself calls `lstat` (trace: `cli_worker.py:1103 in purge_transcript` -> `test_cli_worker.py:547 in lstat`, repeated). Fix the helper so it never calls an operation that reaches the patched one (compare without resolving, or resolve the deny set once before patching and call the saved original inside), and sweep every test double in the changed test files for the same loop. The failing lines are in `<main checkout>/.tmp/ci-run-3/failed.log`. Linux cannot run here: reason from the installed standard-library source for POSIX (`posixpath.realpath`, `pathlib`) and mark it "proven by next CI run".
- **Scope:** `tools/agent-workflow/cli_worker.py`, `codex_backend.py`, `purge_tmp.py`, `usage_snapshot.py` (only cleanup, purge, scan and retirement paths), their test files, `tools/agent-workflow/README.md` if a reported message changes, this task file.
- **Out of scope:** `fs_links.py`, `codex_hooks.py`, `tool_guard.py`, `shell_targets.py` and every other hook (their refusal behaviour was reviewed and must not change; if the sweep shows a defect there, report it, do not fix it); the new Antigravity purge tool of T-TOOL-2 except to reuse a helper it already has; anything that widens what can be deleted; the real stores under the user's home (tests build their own under `tmp_path`); Git writes.
- **Output:** Step 0 (the sweep table, unknowns, at most 5 ranked questions, plan, finish line) under `## Step 0`, then continue without waiting: the fix list is approved by the PM. Report under 15 lines in the ORCHESTRATION 8.4 format; details under `## Report`.
- **Step budget:** about 50 tool calls. **Run limit:** 90 minutes. CPU only, no network, no paid calls.
- **Trivial:** no.

## Rules

- You work in the worktree and branch you already hold; never edit the main checkout, whose hooks are live. Run only the tests of the files you touch, through `tools/agent-workflow/test_slot.py` with `<main checkout>/.venv/Scripts/python.exe` and a `--basetemp` under your worktree's `.tmp/`.
- A test denies the real operation: patch the lowest call the code reaches (`os.scandir`, `os.lstat`, `os.stat`, `Path.resolve` for one path) or use real permissions where the platform allows; never replace `glob`, `os.walk` or a whole helper with a raising double. Where a real denial is not possible on Windows, say so and mark the Linux twin "proven by next CI run".
- Python 3.11 and 3.12, Windows and Linux: nothing newer than 3.11 (`Path.walk`, `os.path.isjunction`, `onexc`); cite the installed standard-library source for each behaviour you rely on.
- The broad `except Exception` around the turn cleanup in `run_codex_turn` was accepted by the reviewer; keep its reporting (`scratch cleanup aborted: <path>: <Type>: <message>`).
- Mutation testing: 3 to 10 mutants on the new boundaries; list them with killed or survived.
- Research evidence: one row per standard-library behaviour (`os.walk` error handling, `Path.glob` error handling, what `Path.resolve` raises on a denied component, on the installed Python).

## Step 0

**Unknowns / questions (none blocks; defaults chosen, PM may overrule):**
1. `purge_tmp.py` hides listing errors in places that decide protection or archiving (`_find_protected`, `_protected_paths`, `_archive_reports`). I fail those closed (refuse naming the path), never open. Default: refuse. [PM decision pending user review]
2. `retire` catches `SystemExit` of a purge step (bad stored id) as a failed line so the rest and the report still run. Default: yes.
3. A missing projects directory or sessions directory stays "nothing to purge" (no failure); any other listing error is a failure.

**Sweep table (state BEFORE the change; "boundary" = an `except` that records the path and goes on).**

| # | file:line (before) | call | boundary? | what the caller saw on an error |
|---|---|---|---|---|
| 1 | cli_worker 1047 | `os.scandir` in `remove_tree_no_follow` | inside | failed line, dir kept |
| 2 | cli_worker 1037 | `entry_kind` (`is_link`, `is_dir`) | callers' loops inside | failed line, entry untouched |
| 3 | cli_worker 1103 | `projects.resolve()` in `purge_transcript` | **outside** | traceback (RuntimeError on a loop) |
| 4 | cli_worker 1108 | `base.glob("*")` | try, but `glob` swallows `OSError` itself (3.12 `pathlib.py:206`) | empty list, empty failed, retire prints "no transcript found", exit 0 |
| 5 | cli_worker 1114 | `is_dir`, `is_link`, `resolve` of folder | inside (RuntimeError not caught) | failed line (RuntimeError: traceback) |
| 6 | cli_worker 1122-1124 | log and session dir inspection in ONE try | inside, shared | F8: sibling skipped, message names the folder only |
| 7 | cli_worker 1129 | `log.resolve()` as argument of `remove_entry` | **outside** | traceback |
| 8 | cli_worker 1137 | `folder.iterdir()` | inside | failed line |
| 9 | cli_worker 1437 | `scratch_problem` (resolve, is_dir, exists) | **outside** | traceback out of `clean_scratch`, `retire` (no boundary) dies before purge and report |
| 10 | cli_worker 1445-1447 | `exists`, `is_link`, `iterdir` of scratch | inside | failed line |
| 11 | cli_worker ~1923 | `retire` calls `clean_scratch`, `purge_session`, `purge_transcript` | **outside** | traceback or SystemExit; later steps and report skipped, registry already saved |
| 12 | cli_worker 1507 | `run_codex_turn` cleanup | broad `except Exception` (accepted) | `scratch cleanup aborted: ...` |
| 13 | codex_backend 983-992 | `scratch_problem`: `cwd.resolve`, `root.resolve`, `is_dir`, `exists` | **outside** (callers: `clean_scratch`, `prepare_scratch`) | traceback |
| 14 | codex_backend 966 | `_marker_owner` `is_file` | inside | read as "no marker": refusal with the path (justified) |
| 15 | codex_backend 1303 | `sessions` `is_dir`/`is_link` | `inspect` | failed line, or raise when `failed` is None |
| 16 | codex_backend 1306 | `os.walk(sessions)` | none: `os.walk` swallows scandir errors (no `onerror`, 3.12 `os.py` walk) and an `is_dir()` error turns a directory into a file entry | nothing listed, empty failed; `failed=None` does NOT raise as documented |
| 17 | codex_backend 1308-1313 | `is_link`, `is_file` per entry | `inspect` | failed line |
| 18 | codex_backend 1001-1010 | `_marked_directory` rollback `stat`, `resolve`, `is_link` | `except OSError` (RuntimeError not) | preparation, not cleanup: justified, not changed |
| 19 | codex_backend 1021-1042 | `prepare_scratch` | n/a | creation path, not cleanup: not changed (it only gains the new `scratch_problem` refusal text) |
| 20 | usage_snapshot 144 | `os.walk(sessions)` in `newest_sessions` | none (no `onerror`) | candidates silently missing, snapshot says `ok` from older data |
| 21 | usage_snapshot 145 | `is_link_or_unreadable` | prunes silently | directory dropped, no trace |
| 22 | usage_snapshot 150 | `path.stat()` | `except OSError: continue` | file dropped, no trace |
| 23 | usage_snapshot 166, 241 | `sessions.is_dir`, `claude file stat` | inside `guarded` / try | `unknown` |
| 24 | purge_tmp 57 | `_walk` = `os.walk` no `onerror` (used by 25, 26, 27) | none | silent |
| 25 | purge_tmp 189 `_find_protected` | walk of the target | none | a nested protected dir behind an unlistable directory is not seen: target judged deletable (fails open) |
| 26 | purge_tmp 263 `_archive_reports` | walk, `stat`, copy | walk none; `stat` `continue`; copy none | reports silently not archived and the worktree removed anyway; copy error = traceback |
| 27 | purge_tmp 115 `_size` | walk, `lstat` | suppressed | informational GB figure only: justified |
| 28 | purge_tmp 84 `_protected_paths` | `root.glob(pattern)` | `glob` swallows | manifest-bound files unprotected (fails open) |
| 29 | purge_tmp 128/146 `_busy_cwds` | `registry.exists`, `Path(cwd).resolve` | outside | traceback instead of the existing refusal |
| 30 | purge_tmp 63/97/152 | `_inside_project`, `_holds_protected`, `_busy_conflict` `resolve` | outside (per target) | traceback, later targets skipped |
| 31 | purge_tmp 323-324 `purge_children` | `parent.iterdir()`, `child.is_dir()` | none | traceback; one bad child stops the rest; exit 0 on summary |
| 32 | purge_tmp 357-362 `purge_older` | `os.scandir(parent)`, `entry.stat` | scandir none; `stat` `continue` | traceback; a failed `stat` is silently skipped, exit 0 |
| 33 | purge_tmp 44/162 `_is_link`, `_is_placeholder` | `lstat`, `scandir` | return False on error | uninspectable = not a link / not a placeholder; every later operation on it fails and is reported by the removal result: justified |
| 34 | purge_tmp 213-236 `_remove` | `isdir`, `rmtree(onerror)` | inside | "left partially" |
| 35 | cli_worker 173/215/449/575/802/822/858/1173/1540/1971-1974; codex_backend 470-609/1084-1189 | launch, config, liveness, registry, log numbering, guard resolution | n/a | not cleanup/purge/scan/retire paths. Noticed: 1173 `job_dir.glob` (log numbering) swallows listing errors |

**Plan:** (1) `codex_backend`: own `scandir` walk in `session_files` (raises with `failed=None`), `scratch_problem` returns a refusal naming the uninspectable path. (2) `cli_worker`: `purge_transcript` (scandir, resolve inside try, log/dir independent), `retire` steps isolated. (3) `usage_snapshot`: report skipped paths. (4) `purge_tmp`: fail-closed listings, per-target boundary, exit 1 on a listing error. (5) tests that deny `os.scandir`/`os.stat`/`os.lstat` for one path, fix `deny_lstat` (CI-4), mutants, lint.
**Finish line:** the Done check of the brief.

## Configuration impact

No user or deployment setting changes. New literals, all classified: `"candidate-manifest*.json"` and the `.tmp/<dir>` layout in `purge_tmp._manifest_files` (`artifact-bound`: the same two glob patterns that were there, only the listing is explicit); `"rollout-"`/`".jsonl"` in `usage_snapshot.newest_sessions` (`artifact-bound`: unchanged); the step labels `scratch cleanup`, `Codex session purge`, `transcript purge` (`protocol-bound`: report text); exit code 1 on a reported error (`protocol-bound`, as `retire` and `archive-remove` already did). No profile value is added or pinned: `Configuration audit` rows are not applicable (no user value touched).

## Sweep outcome (after the change)

| # | Result |
|---|---|
| 3, 5, 7 | fixed: `purge_transcript` resolves the base inside the scan `try` (`OSError` and `RuntimeError`), no `log.resolve()` |
| 4 | fixed: `os.scandir` (a missing projects dir stays "nothing to purge", any other error is a failed line) |
| 6 | fixed: log and session dir are inspected and removed independently, each failure names its own path |
| 9, 13 | fixed: `scratch_problem` catches `OSError`/`RuntimeError` and returns a refusal naming the path it was inspecting |
| 11 | fixed: `retire` runs each step through `isolated_step` (`<step> aborted: <path>: <Type>: <message>`; `SystemExit` included) |
| 16 | fixed: explicit `os.scandir` walk; `failed=None` raises |
| 20-22 | fixed: `newest_sessions(..., skipped)`; the snapshot carries `unreadable` instead of looking complete |
| 24-26, 28 | fixed, fail closed: unlistable nested dir refuses the tree; unarchivable report refuses its tree; `.tmp` unlistable refuses the purge; an unlistable manifest directory is reported (exit 1) and the rest goes on |
| 29-32 | fixed: registry, `resolve` and per-child inspections are inside a boundary; listing error of the parent is reported, exit 1 |
| 1, 2, 8, 10, 12, 15, 17, 23, 34 | already inside a boundary: unchanged |
| 14, 27, 33 | justified (see table) |
| 18, 19, 35 | not cleanup paths: unchanged. Noticed, not done: `cli_worker.py` log numbering `job_dir.glob` swallows a listing error (can reuse a log number); `purge_tmp._is_link` reads an `lstat` error as "not a link" |

Research evidence (installed Python 3.12.10, `Lib/` read; 3.11 is the same for these lines unless noted):

| Behaviour | Source | Class |
|---|---|---|
| `os.walk` hands a `scandir` error to `onerror` only when given, else `return`s silently; an `entry.is_dir()` `OSError` makes the entry a *file* | `os.py` walk (`scandir_it = scandir(top)` ... `except OSError as error: if onerror is not None`) | source-verified |
| `Path.glob("*")` selector: `except OSError: pass` around `scandir` | `pathlib.py` `_WildcardSelector._select_from` (about line 200) | source-verified |
| `Path.resolve(strict=False)` raises `RuntimeError("Symlink loop ...")` on ELOOP, and swallows other `stat` errors; on POSIX `posixpath._joinrealpath` swallows a non-strict `lstat` error and itself calls `os.lstat` | `pathlib.py` resolve (about 1228), `posixpath.py` `_joinrealpath` | source-verified (POSIX: proven by next CI run) |
| `Path.exists`/`is_dir` re-raise an `OSError` that is not ENOENT/ENOTDIR/EBADF/ELOOP (a `PermissionError` propagates) | `pathlib.py` `_ignore_error`, `is_dir` | source-verified |

CI-4: `deny_lstat` of `test_cli_worker.py` is replaced by the shared fixture `deny_os` (`tests/conftest.py`): it compares normalised strings and calls the saved original, never `resolve` (on POSIX `resolve` -> `os.lstat`, the recursion in the CI trace). Every other `os.*`/`Path.*` double of the four changed test files was read: `deny_lstat` of `test_cli_worker_codex.py` (name compare), `lstat_failing` (`Path(path) == failing`), `no_private_leaf` (`path != private`, then the saved original), `Path.lstat` doubles (`path == leaf`), and the new `resolve` doubles (`self == root`) call nothing that reaches the patched operation. Proven by next CI run on `ubuntu-latest` (cannot run here).

## Report

**Current status:** F6, F7, F8 and CI-4 fixed in the worktree, not committed (the PM commits). Windows, Python 3.12.10 only.
**Checks (run once on the final bytes):** `test_slot.py` + pytest on `test_purge_tmp.py`, `test_fs_links.py`, `test_cli_worker.py`, `test_cli_worker_codex.py`: 569 passed, 3 skipped. `ruff format --check` (ruff.toml): "84 files already formatted". `ruff check`: 1 error, `hooks/tool_monitor.py:28` I001 import order, a file this task does not touch (out of scope, pre-existing); no finding in the changed files.
**Tests that deny the real operation (never `glob`/`os.walk`/a whole helper):** F6 `os.scandir` of the projects folder / a session directory / the sessions root, with metadata readable; F7 `os.stat` of the scratch directory (pre-loop `exists`) and a `Path.resolve` double for one path raising `OSError`/`RuntimeError`; F8 `os.lstat` of the log, of the session directory, of the folder; `retire` end to end (exit 1, exact `NOT removed <path>`, the independent scratch/session steps done); `purge_tmp` and usage snapshot twins. Where the Linux twin differs (POSIX `resolve` -> `os.lstat`, real permission denial) it is "proven by next CI run".
**Mutants (12, scratch copy):** M1 session_files drops listing error, M2 `failed=None` stops raising, M3 `scratch_problem` hides an error, M4 missing projects dir becomes a failure, M5 failed sibling skips the session dir, M6 `isolated_step` lets `SystemExit` through, M7 retire drops the scratch result, M8 `_walk` records `NotADirectoryError`, M9 nested unlistable dir no longer refuses, M10 unarchived reports no longer stop removal, M11 usage walk drops listing error, M12 purge exit code ignores problems: all 12 killed, none survived. Note: the probe ran `test_slot.py` from the scratch copy, so its slot directory is the copy's, not the shared one.
**not_run:** Linux and Python 3.11 (CI-4 fix and POSIX behaviour: proven by next CI run); real ACL denial (not possible without changing permissions); the full suite (not run in worktrees, by rule).
**Behaviour changes to review (PM decision pending user review):** `purge_tmp` now fails closed where it failed open (nested unlistable dir, unarchivable report: the tree is kept, exit 1; `.tmp` itself unlistable or an unreadable manifest/registry: SystemExit refusal naming the path); an unlistable sibling manifest directory only warns and exits 1; `purge-children`/`purge-older` exit 1 when a listing or inspection error was reported; `retire` catches `SystemExit` of a purge step (bad stored id) and reports it as `<step> aborted`; the usage snapshot gains an `unreadable` list when a path could not be read.
**Noticed, not done:** `hooks/tool_monitor.py` import order (ruff I001); `cli_worker.py` log-number `job_dir.glob` swallows a listing error; `purge_tmp._is_link` returns False on an `lstat` error (justified in the sweep); `prepare_scratch` and `_marked_directory` inspections (creation path).
**What the next agent must do:** review once (two reviewers are not required: no guard changed); confirm the CI-4 test on `ubuntu-latest`. **What must not be repeated:** replacing `glob`/`os.walk` or a helper with a raising double; calling `resolve` inside an `os.lstat` double.

## Round 1 (QA feedback on `8f4ef9f`: R1 to R5)

Sweep lists, written BEFORE the change (line numbers of `8f4ef9f`).

**(a) Protection sets in `purge_tmp.py`: can a recorded error leave the set incomplete while a removal still follows in the same run?**

| # | Site | On an error | Removal follows? | Verdict |
|---|---|---|---|---|
| a1 | `_manifest_files` `.tmp` `scandir` (~134) | `SystemExit` refusal | no | closed, ok |
| a2 | `_manifest_files` child `is_dir`/`scandir` (~146-153) | warning + `problems`, goes on | **yes** (R1) | **fix: `SystemExit` refusal** |
| a3 | `_protected_paths` `.git` `exists` (~92) | `SystemExit` | no | ok |
| a4 | manifest `read_text` `OSError` (~101) | `SystemExit` | no | ok |
| a5 | manifest not JSON (`ValueError`, ~105) | skipped, binds nothing | **yes** | **fix: `SystemExit` refusal** (a manifest that cannot be parsed binds files we cannot see). A JSON object without a usable `files` list still binds nothing: unchanged |
| a6 | manifest entry `resolve` (~113) | `SystemExit` | no | ok |
| a7 | `_busy_cwds` registry `exists`/read/`resolve` (~184-210) | `SystemExit` | no | ok |
| a8 | `_find_protected` -> `_walk(errors)` -> `_refusal` "cannot list" (~298) | target refused | no (that target) | closed; exit code gap = (b) |
| a9 | `_is_placeholder` `scandir` `OSError` (~230) | False = not a placeholder = protected | no | closed |
| a10 | `_walk` ignores `NotADirectoryError`/`FileNotFoundError` | nothing to list there | n/a | justified: a plain file or a vanished entry has no content to protect |
| a11 | `_refusal` catch `(OSError, RuntimeError)` (~284) | target refused "cannot inspect" | no (that target) | closed; exit code gap = (b); untested = R4 |
| a12 | `_holds_protected` in both loops | child kept + `problems` | no | ok |
| a13 | `_archive_reports` `problems` (~328) | tree refused | no | ok |
| a14 | `_is_link` returns False on `lstat` error | entered, then listing/`stat` fails and is recorded | no | justified (unchanged) |
| a15 | `_size` suppress | informational GB only | n/a | justified |

**(b) Refusals, kept trees and reported problems: do they reach the exit code?** (`main`: `1 if problems else 0`; `archive_remove` returns its refusal count.)

| # | Case | Exit before | Verdict |
|---|---|---|---|
| b1 | `archive_remove` any refusal (protected, busy, cannot list/inspect, reports not archived) | 1 | ok |
| b2 | `purge_children`/`purge_older`: parent cannot be listed | 1 | ok |
| b3 | per-child inspection error (loop `try`) | 1 | ok |
| b4 | `_refusal` reason "cannot list <nested>" / "cannot inspect <path>" (R2) | **0** | **fix: reaches `problems`** |
| b5 | `_refusal` reason "protected tree" / "busy worker cwd", "holds a manifest-bound file", recent entries | 0 | policy refusal, not an error: **kept at 0**; README states it |
| b6 | `_remove` failed: "left partially" / "could not remove" | 0 | unchanged, reported on the line; README states it (not an inspection or listing error) |
| b7 | manifest or `.tmp` listing, registry, `.git`: `SystemExit` | 1 | ok |

**(c) "no ... found" / "nothing to ..." texts: printable after a failure of the same step?**

| # | Site | Verdict |
|---|---|---|
| c1 | `cli_worker.py` ~1986 `no transcript found` | **fix (R3): only when the step added no failure** |
| c2 | `cli_worker.py` ~1977 `no Codex session file found` | **fix (R3)** (also covers a thread-less worker: printed, nothing recorded, no failure) |
| c3 | `cli_worker.py` ~1127 missing projects dir -> `return removed` (comment "nothing to purge") | legit: `FileNotFoundError` is the only error treated as "nothing" |
| c4 | `clean_scratch` `not exists and not is_link` -> `return failed` | legit (a real "absent") |
| c5 | `usage_snapshot` `no sessions directory` | `is_dir` False only; an error raises into `guarded` ("failed: ...") |
| c6 | `usage_snapshot` `no token_count row in the newest sessions` | **fix: says "readable sessions" and keeps `unreadable` when paths were skipped** |
| c7 | `purge_tmp.py` | no such text; summaries ("removed N entries", "freed ~X GB") are not printed after a listing failure (early `return 1`) |

Plan: (1) `_manifest_files`/`_protected_paths` fail closed (a2, a5); (2) `_refusal` feeds `problems` (b4); (3) `retire` prints "no ... found" only without a new failure, `isolated_step` keeps partial deletions via a `removed` list the purge helpers fill (R3, R5); (4) usage reason (c6); (5) tests for R1 to R5, 3 to 6 mutants.

**Fixes, finding by finding**

| Finding | Where fixed | Test that fails without it |
|---|---|---|
| R1 P2 | `purge_tmp._manifest_files`: a `.tmp/<dir>` that cannot be listed or inspected raises `SystemExit("refusing: cannot list <path>...")` before any removal; `_protected_paths`: a manifest that is not JSON refuses too (a5). `problems` parameter of both removed. Module docstring and README updated | `test_a_manifest_directory_that_cannot_be_listed_refuses_the_whole_purge[purge-children, purge-older]` (real `os.scandir` denial of `.tmp/review`; message with the exact path; nothing removed, the bound file survives), `..._cannot_be_inspected_...` (`os.stat`), `test_a_manifest_that_is_not_json_refuses_the_purge`. The earlier test that locked in the warning is replaced |
| R3 P2 | `cli_worker.print_purge_result`; `retire` counts `failed` before each purge step and prints "no ... found" only when the step added no failure | `"no transcript found" not in out` in `test_retire_reports_an_unlistable_projects_folder_and_exits_non_zero`, `"no Codex session file found" not in out` in its Codex twin; positive twin `test_retire_says_nothing_found_only_when_no_step_failed` |
| R2 P3 | `_refusal(target, busy, problems)` and `_checked_refusal` append "cannot list"/"cannot inspect" reasons to `problems`; both purge commands pass it. Chosen: a refusal for a protected name or a busy worker, "holds a manifest-bound file" and a removal that left something behind keep exit 0 (policy or reported-on-its-line, not an inspection/listing error); README and docstring say so | `test_a_refusal_for_a_nested_directory_that_cannot_be_listed_exits_non_zero[purge-children, purge-older]` (exit 1, sibling purged), `test_a_refusal_for_a_protected_tree_alone_keeps_exit_zero` |
| R4 P4 | no code change; three boundaries now tested | `test_purge_transcript_records_a_folder_that_cannot_be_resolved_and_purges_the_others[OSError, RuntimeError]`; `test_a_check_that_cannot_run_is_a_refusal_naming_the_path_and_the_rest_goes_on` (the 2nd `resolve` of one target raises, so only `_refusal`'s own boundary can catch it; sibling purged, exit 1); `test_scratch_problem_names_the_worker_path_when_only_its_resolution_fails` |
| R5 P4 | `isolated_step(call(removed))` returns the `removed` list when the step raises; `purge_transcript` and `purge_session` take an optional `removed` list they fill | `test_isolated_step_keeps_what_the_step_deleted_before_it_raised`; `test_retire_reports_the_session_file_it_deleted_before_a_later_one_aborted_the_step` (two rollout files, `Path.unlink` of the second raises `RuntimeError`: `deleted <first>`, `NOT removed Codex session purge aborted: ... RuntimeError: boom`, exit 1) |
| c6 | `usage_snapshot`: the unknown reason says "readable sessions (N path(s) not read)" when paths were skipped | covered by the existing `unreadable` assertion (reason not asserted: wording only) |

**Checks (final bytes, once):** `test_slot.py` + pytest on `test_purge_tmp.py`, `test_fs_links.py`, `test_cli_worker.py`, `test_cli_worker_codex.py`: 582 passed, 3 skipped (Windows, Python 3.12.10). `ruff format --check`: "84 files already formatted". `ruff check`: 1 error, `hooks/tool_monitor.py:28` I001, a hook file out of scope and untouched (same as round 0). `hooks/`, `fs_links.py`, `codex_hooks.py`: no change.
**Mutants (8, scratch copy, relevant test files each):** N1 manifest directory skipped again (R1), N2 "no ... found" after a failure (R3), N3 nested refusal not fed to the exit code (R2), N4 `isolated_step` drops partial deletions (R5), N5 folder boundary loses `RuntimeError` (R4), N6 `_refusal` boundary catches the wrong errors (R4), N7 `scratch_problem` names the root (R4), N8 non-JSON manifest skipped again: all 8 killed, none survived. As before, the probe runs `test_slot.py` from the scratch copy (its own slot directory).
**not_run:** Linux, Python 3.11 (proven by next CI run); real ACL denial; the full suite (not run in worktrees, by rule).
**Behaviour changes to review (PM decision pending user review):** protection discovery now refuses the whole run for an unlistable or uninspectable `.tmp/<dir>` and for a manifest that is not JSON (the latter was skipped before: stricter, nothing newly deletable); nothing else became deletable. **Noticed, not done:** unchanged from round 0, plus: a JSON manifest without a usable `files` list still binds nothing (kept).

## Review record (PM, 2026-11-11)

High-risk (deletion paths): two reviewers of different families, neither wrote the change.

- **Review of `8f4ef9f`: FAIL by both.** Claude Opus 5.5 high (probes) and Gemini 3.8 Flash high (reading). R1 P2: an unlistable manifest directory only warned and the purge went on (a probe deleted a manifest-bound file). R3 P2: "no ... found" printed after a listing error. R2 P3: exit 0 when a nested unlistable tree was refused. R4 P4: three untested boundaries (three surviving mutants). R5 P4: `isolated_step` dropped the paths already deleted. All accepted; fix round 1 of 3 = `d1a9caa`.
- **Delta retest `8f4ef9f..d1a9caa`: PASS by both.** Claude Opus: R1 to R5 fixed, proven by probes for `purge-children` and `purge-older`; the three changed test files 511 passed, 1 skipped; `ruff check` and `ruff format --check` clean on the changed files; its three mutants killed; `hooks/`, `fs_links.py`, `codex_hooks.py` unchanged. Gemini: R1 to R5 fixed by reading, no new finding.
- **Residuals (not blocking, on the T-TOOL-4 list):** P4, older than this task: a manifest whose `files` value is a number or `null` ends in a `TypeError` traceback at `purge_tmp.py:114-115` (before any removal, nothing is deleted). P4 note: a manifest caught half-written blocks purges until it is complete.
- **Accepted at `d1a9caa`.** `not_run`: Linux and Python 3.11 (proven by next CI run), real ACL denial. PM decision pending the user's review: protection discovery refuses the whole run for an unlistable or uninspectable `.tmp/<dir>` and for a non-JSON manifest (stricter than before, nothing newly deletable).

Other tests adapted because they relied on the fail-open behaviour: the purge-children child-inspection and parent-listing tests now use a directory that is not a manifest-scan directory (`.tmp/box`, `.tmp/box/inner`), as a purge of a direct child of `.tmp` is now refused earlier when that child is unlistable.
