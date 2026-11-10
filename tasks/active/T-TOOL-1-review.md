[EVALUATE: T-TOOL-1] Review the tooling portability fix: revision `2459eb3` (the head of `tool-fix`) against its base `3c6d732`. You did not write it.

Kind: review
R-IDs: R-040
Task file: tasks/active/T-TOOL-1-review.md
Test sets: not applicable: a review of PM tooling under `tools/agent-workflow`; the pipeline class suites are not touched, and the reviewer runs only the tests of the changed files

## What changed and why

The first CI run (run 42885233242) was red in `tools/agent-workflow/tests`: about 93 failures per Python 3.11 job (`os.path.isjunction` exists only from 3.12), 10 Linux-only failures and 2 machine-dependent ones. The implementer's table (root cause, code or test, fix, how verified) is in `tasks/active/T-TOOL-1-ci-portability.md` under `## Report`. The change touches 18 files, 324 insertions and 30 deletions: a new helper `tools/agent-workflow/fs_links.py`, its use in `cli_worker.py`, `codex_backend.py`, `usage_snapshot.py`, a copy in `codex_hooks.py`, a separator fold in `brief_lint.read_task_file`, one skip in `setup_project.tracked_text_files`, and eight test files.

## Check (delta only: `git diff 3c6d732 2459eb3`)

1. **Guards may only get stricter.** Three guard decisions changed: `brief_lint.read_task_file` (backslash read as a separator on every system), `codex_hooks.no_links` (link test from `lstat`), and every caller of the old `is_link` or `os.path.isjunction`. For each: is there any path or command refused before the change that is accepted after it? Is there a path that is now refused although it is legitimate (for example a reparse point that is not a link, such as a cloud-sync placeholder or a deduplicated file, since the helper treats every reparse point as a link)? Say what the old code did for that case.
2. **The helper is right on both systems and both Python versions.** `lstat` never follows; what happens for a missing path, a path with an embedded NUL, a path component that is a link while the leaf is not (do the callers check parents?), a broken symlink, a Windows directory symlink versus a junction. `stat.FILE_ATTRIBUTE_REPARSE_POINT` and `st_file_attributes`: do they exist on Linux and on Python 3.11? Cite the documentation or say assumption.
3. **Tests were fixed, not weakened.** For each of the eight changed test files: does the test still fail if the behaviour it protects is broken on Windows? Is every new skip tied to a system with a reason, and is there a Linux twin where the behaviour has one? Is any expectation changed so that a real Linux defect in the code is hidden (the write-guard tests changed only their Linux expectations: are those expectations what the guard should do on Linux)?
4. **Nothing else of the class is left:** any other use of an API or syntax newer than Python 3.11 under `tools/agent-workflow` (`Path.walk`, `itertools.batched`, `typing.override`, PEP 695 and PEP 701 syntax, `shutil.rmtree(onexc=)`, `Path.is_junction`), and any import of the new helper that fails when a tool runs as `python -B -I` from another directory.
5. **The two machine-dependent tests** (`test_pm_invariants.py::test_read_of_the_result_silences_it_until_it_changes`, `test_cli_worker_live.py::test_a_live_lock_owner_is_never_broken_however_old_the_lock`) and `setup_project.tracked_text_files`: is the root cause the one the table states, and does the fix remove the dependence on the machine or only move it?

## Rules

- Read-only: no file changes except your own review file, no Git writes, no installs, no network. You may run only the tests of the changed files, through `tools/agent-workflow/test_slot.py` with the interpreter `<main checkout>/.venv/Scripts/python.exe` and a `--basetemp` under `.tmp/T-TOOL-1-review/`; at most 3 mutants of your own. Linux and Python 3.11 cannot run here: reason from the code and mark such points "proven by next CI run".
- Findings carry severity (P0 to P4), file:line, reproduction or reasoning, observed versus expected and a minimal fix. Only proven P0 to P2 defects block. Verdict PASS or FAIL on the last line.
- Write the whole review to `.tmp/T-TOOL-1-review/review.md` in your working directory and repeat the verdict and the finding titles in your reply (under 15 lines).

## Review record (PM, 2026-11-11)

Two reviewers because guard logic changed. Neither could run Linux or Python 3.11: those points are proven only by the next CI run.

| Reviewer | Verdict | Findings |
|---|---|---|
| Antigravity, Gemini 3.8 Flash high (`review-tool1-01`, read-only, no commands) | PASS | P4: the helper treats every Windows reparse point as a link (stricter than Python 3.12's `isjunction`) |
| Codex, `codex-review` role (`tool-review-cx`, ran the tests of the changed files once) | FAIL | F1 P2: the helper turns every `OSError` into "not a link", so an entry that cannot be inspected passes `no_links` (the old `Path.is_symlink` re-raised `PermissionError`). F2 P2: a reparse point that is not a link (cloud placeholder, deduplicated file) is a "link"; `remove_entry` then uses `rmdir` on a regular file and cleanup fails. F3 P2: the backslash fold in `brief_lint.read_task_file` checks `task/report.md` where the brief names a literal `task\report.md` (Linux), so an earlier refusal can become a pass. F4 P3: the new tests skip file and dangling symbolic links on Windows as POSIX-only |

PM decision: all four Codex findings accepted (F2 covers the Gemini P4); fix round 1 sent to the implementer; the retest covers the delta only and goes to the Codex reviewer.

### Retests (Codex, delta only)

| Retest | Delta | Result |
|---|---|---|
| 1 | `2459eb3..a040a78` | F1, F2, F3, F4 FIXED. New F5 P2: the link helper now propagates inspection errors again, and `clean_scratch`, `remove_tree_no_follow` and the transcript and session scans call it outside their error handling, so one uninspectable entry aborts cleanup and, in `run_codex_turn`, the turn bookkeeping. Verdict FAIL |
| 2 | `a040a78..ff968da` | CI-3 FIXED (`test_project_config.py` no longer depends on the live `python.package`; revealed by CI run 42894668263). F5 PARTLY: the per-entry boundaries and the turn bookkeeping are fixed; open: F6 P2 (`os.walk` without `onerror` in `codex_backend.session_files` and `Path.glob` in `cli_worker.purge_transcript` swallow a directory listing error, so a purge can report nothing while transcripts remain), F7 P2 (`scratch_problem` and path resolution before the cleanup `try`, and `retire`, which calls `clean_scratch` without a wrapper, still exit by traceback), F8 P3 (the transcript log and the session directory share one `try`, so one failure skips the healthy sibling and names only the folder). Verdict FAIL |

**PM decision on retest 2 (2026-11-11, pending the user's review):** T-TOOL-1 is accepted at `ff968da` for its goal, the tooling suite on Python 3.11 and Linux, after two fix rounds. F6, F7 and F8 are accepted as findings and moved to T-TOOL-3 (cleanup error boundaries of `cli_worker.py` and `codex_backend.py`: audit of the whole class first, then one fix, own review): each is in code this task did not change, is no worse than at the task's base `3c6d732` (the reviewer says so for F5's origin and cites unchanged code for F6 and F7), and none bypasses a guard or deletes anything it should not. A third round on the same worker (299K tokens of context) would repeat the piecemeal loop standing rule S31 forbids. `not_run` by every reviewer and the implementer: Linux and Python 3.11, proven only by the CI run after the merge. The Codex run also reported 5 failures and 5 errors caused by its sandbox (no access to `.secrets`, process kill and listing denied): not findings against the change.
