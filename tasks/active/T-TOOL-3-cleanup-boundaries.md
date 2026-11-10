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

## Configuration impact

No user or deployment setting changes; no new literal expected. If the fix needs a limit or a name, classify it (`protocol-bound`, `safety-bound`, `configurable`) here before using it.

## Report
