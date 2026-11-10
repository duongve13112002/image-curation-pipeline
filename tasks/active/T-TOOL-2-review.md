[EVALUATE: T-TOOL-2] Review the Antigravity conversation purge tool: revision `82a7c72` (the head of `tool2`) against its base `549e7ca`. You did not write it.

Kind: review
R-IDs: R-040
Task file: tasks/active/T-TOOL-2-review.md
Test sets: not applicable: a review of PM tooling under `tools/agent-workflow`; the pipeline class suites are not touched, and the reviewer runs only the tests of the changed files

## What changed and why

Decision 91 (user, 2026-11-11) allows deleting the chat history of finished agents. For Antigravity the store is outside the project root, where the shell guard blocks every delete, for the orchestrator and for workers alike. Instead of loosening the guard, one project Python tool was added: `tools/agent-workflow/agy_purge.py` (`record`, `purge`; dry run by default, `--delete` deletes) with `tests/test_agy_purge.py`; `gemini-review.ps1` and `gemini-launch.ps1` record each finished job in a ledger under `.tmp/pm-state/`; `tests/test_tool_guard.py` gained two cases; README and `.agents/ORCHESTRATION.md` (section 4 step 3, section 13) name the tool. The brief with the approved design (items 1 to 7 and the refusal list) and the implementer's report (`## Report`: research evidence, Configuration audit, mutants, one defect found and fixed, one open question) are in `tasks/active/T-TOOL-2-agy-purge.md` at the reviewed revision. This is high-risk work: deletion outside the project root.

## Check (delta only: `git diff 549e7ca 82a7c72`)

1. **Nothing but the three artifacts of one recorded conversation can be removed.** Try to make the tool remove or follow anything else: an ID that is not a canonical UUID (case, braces, URN form, surrounding white space, Unicode look-alikes, a trailing newline), a prefix or a longer string, separators and `..` in the job ID or the conversation ID, a job ID that differs from a real one only in case (the implementer reports this defect as fixed: confirm on both systems by reasoning or test), device names and alternate data streams on Windows, a result file that names another ID, an empty or missing `conversation_id`, a job without its `.done` marker, a result file that is a link, a ledger line planted by another process. For each: refused or not, and where in the code.
2. **Containment and links.** The store root and each of `brain`, `conversations`, `presence` as a symbolic link or a junction; a link inside `brain/<id>/` pointing outside (only the link may go); the time between the check and the removal of an entry (what a concurrent process can swap in, and what the tool does then); a side file name that is longer than the exact names the tool builds (`<id>.db-wal`, `-shm`, `-journal`): is any pattern or prefix match used anywhere? How is the store root found, and can an environment variable or a file a worker can write move it?
3. **Errors never read as success.** A listing or inspection error (the class of findings F6 to F8 in `tasks/active/T-TOOL-1-review.md`): is every directory listing and every `exists`, `is_dir`, `lstat`, `resolve` inside a boundary that reports the exact path and exits non-zero? Do the new tests deny the real operation or replace a whole helper with a raising double? Are the four exit codes distinguishable and correct when one artifact is removed and another fails?
4. **Who may run it.** The implementer applied the only worker marker that exists today (an environment variable set by the launcher) and reports that a process can unset it and that Codex and Antigravity workers carry none. Judge the residual risk given checks 1 and 2 (what is the worst a worker can do with this tool?) and say whether it blocks, with the smallest sufficient rule if it does.
5. **The recording step.** The two script edits: can a failing `record` call break a job or change its exit code; is the ledger append safe when several read-only jobs finish at once; does a job that never finished get a line; is anything from the reply written to the ledger beyond the IDs, workspace, times and status?
6. **The guard is unchanged and still refuses.** `git diff 549e7ca 82a7c72 -- tools/agent-workflow/hooks` must be empty; the two new guard tests name an Antigravity store path and fail if the guard were loosened.
7. **Tests, documents, portability.** Do the refusal tests of the brief all exist and would each fail if its check were removed (pick at most 3 mutants of your own)? Python 3.11 and Linux: any API newer than 3.11, any Windows-only assumption in the Python tool? Do README and ORCHESTRATION say exactly what the tool does, including the stated residual (a record under `.tmp/` is not proof against a process that can write there)?

## Rules

- Read-only: no file changes except your own review file, no Git writes, no installs, no network. Never run the tool against the real store and never list or read the real Antigravity store or anything under the user's home; tests build their own store under a temporary folder. You may run only the tests of the changed files, through `tools/agent-workflow/test_slot.py` with the interpreter `<main checkout>/.venv/Scripts/python.exe` and a `--basetemp` under `.tmp/T-TOOL-2-review/` that you remove afterwards; at most 3 mutants of your own. Linux and Python 3.11 cannot run here: reason from the code and mark such points "proven by next CI run".
- Findings carry severity (P0 to P4), file:line, reproduction or reasoning, observed versus expected and a minimal fix. Only proven P0 to P2 defects block. Verdict PASS or FAIL on the last line.
- Write the whole review to `.tmp/T-TOOL-2-review/review.md` in your working directory and repeat the verdict and the finding titles in your reply (under 15 lines).

## Review record (PM, 2026-11-11)

Two reviewers of different families (high-risk). Neither could run Linux or Python 3.11; neither touched the real store.

| Reviewer | Verdict | Findings |
|---|---|---|
| Antigravity, Gemini 3.8 Flash high (`review-tool2-01`, read-only, no commands) | FAIL | P2: a failing `record` call changes the exit code the caller of `gemini-review.ps1` and `gemini-launch.ps1` sees. P3: ledger append without coordination. P3: a `.done` read error names the `.json` path. Checks 1, 2, 3, 4, 6, 7 judged sound from the code |
| Codex, `codex-review` role (`tool2-review-cx`; baseline 567 passed; 14 probes on synthetic trees; 3 mutants, M3 survived) | FAIL | F1 P1: the store root follows `HOME` and `USERPROFILE` (`Path.home()`), and the ancestor `.gemini` is not inspected. F2 P1: a parent or leaf swapped for a junction between the check and the removal is followed, so unrelated data is removed (two deterministic probes). F3 P2: the ledger path follows links and writes outside the project. F4 P2: loop and bad-descriptor inspection errors read as "nothing to do". F5 P2: six concurrent writers corrupt the ledger (120 rows expected, 115 valid). F6 P3: `record` accepts a job that never finished. F7 P3: same as Gemini's third. F8 P3: same as Gemini's first; its probe disproved that the recorder's stderr ends the script under `Stop` |

PM decision: every finding accepted. The reviewers disagree on static containment (Gemini judged it sound; Codex proved F1, F2 and F4 with probes): the proven result stands. The worker refusal by environment marker is accepted as protection against accidental use only, to be documented as such (the approved design named this residual). Fix round 1 of 3 sent to the implementer with the whole list; the delta retest goes to Codex if its weekly quota allows, otherwise to a fresh reviewer of another family, and is named in this record. The tool is not run against the real store before the retest passes.

## Retest record, fix round 1 (PM, 2026-11-11)

Fix: `6025fe9` on `tool2` (delta `82a7c72..6025fe9`): account home from the operating system's record, anchored removal in the new `anchored_fs.py`, one exclusively created ledger file per event, strict absence, `agy-record.ps1`. The Codex reviewer could not take the retest: its provider's content filter refused the retest message, and the PM did not reword the message to get past a provider safeguard. The retest went to a fresh Claude reviewer (Opus 5.5 high; the implementer was Sonnet 5.5) and to Gemini.

| Reviewer | Verdict | Result |
|---|---|---|
| Antigravity, Gemini 3.8 Flash high (`retest-tool2-01`, by reading only) | PASS | F1 to F8 FIXED. New P3: `anchored_fs.open_root` does not close its handle or descriptor when the check after the open raises |
| Claude Opus 5.5 high (`tool2-retest-cl`; changed-file tests 685 passed, 3 skipped; 28 probes on synthetic trees; 7 PowerShell cases with stand-in recorders; 3 mutants, MR2 survived) | PASS | F1 to F8 FIXED on Windows: both swap schedules of the first review and seven new ones left the outside data intact; six writers gave 120 valid ledger files. New, none blocking: N1 P3 no automated test of `agy-record.ps1`; N2 P4 the warning spans several lines when the recorder writes to stderr; N3 P4 handle, descriptor or buffer not released on three error paths (the same item as Gemini's P3); N4 P4 `anchored.NotFound` not caught around the ledger write; N5 P4 the docstrings say no path string is re-resolved, which on Windows holds only because every directory is held, and the final-path check has no test (MR2); N6 P4 no `O_NONBLOCK` on the POSIX read |

`not_run` by both: Linux and Python 3.11 (the POSIX descriptor path is reasoned from the code: proven by the next CI run), the two real `.ps1` scripts end to end, the real store.

PM decision: accepted at `6025fe9` after one counted fix round; merged into `main`. N1 to N6 are residuals for the tooling follow-up (T-TOOL-4), none can remove a path outside the store. The purge of recorded conversations (decision 91) runs on this Windows machine, where the anchored path was exercised by probes; on Linux the tool stays unused until a CI run has passed its tests.
