# T-TOOL-4: small defects of the agent tooling (list, not yet a brief)

Kind: code
R-IDs: R-040
Status: list collected by the PM from reviews and CI windows of 2026-11-11; decision 96 (the user): done in parallel with the pipeline tasks where no files are shared and quota allows; it never delays a pipeline task. An approach scout triages the list first (decision 582); the developer brief follows as a new section of this file.

None of these blocks the pipeline. Items marked **guard** or **delete** change a safety guard or a deletion path: they are high-risk (pre-mortem, two reviewers) and go in their own part.

## A. CI tool and its tests (`tools/ci`)

- A1. `gh_ci.py`: one transient API error while polling (an HTTP 500 from `gh run view`) cancelled a whole run (run 42905227280). The poll must retry a transient error within a profile-bound limit before it gives up.
- A2. `gh_ci.py` about line 184: `gh_json` drops the command's stderr from the error it raises.
- A3. `gh_ci.py` about line 486: every run logs "run <id> does not show the correlation value in its title" although the workflow sets `run-name: CI ${{ inputs.correlation_id }}`; find out whether the check or the workflow is wrong.
- A4. `tools/ci/tests/conftest.py`: the test defaults hold wall-clock limits of 0.5, 0.3 and 0.2 s; T-TOOL-5 raised them per test where a slow runner could miss an injected fault; sweep the rest.

## B. Antigravity launchers and purge ledger

- B1. `gemini-ws.ps1` must refuse a task file that is empty or not in the given commit (it wrote an empty note once and the job returned nothing).
- B2. `gemini-review.ps1`: `-LintWaive` is needed for every one-line prompt; let it lint the note the prompt names instead.
- B3. `agy-record.ps1` has no automated test (T-TOOL-2 retest, N1 P3); N2 to N6 (P4) are in [T-TOOL-2-review.md](T-TOOL-2-review.md).
- B4. `scripts/agy-runner/invoke-job.ps1` writes no purge-ledger line for jobs it starts.

## C. Worker tooling, reports and lint

- C1. `pm_invariants` keeps listing worker results as unread after the PM read them.
- C2. The Codex result file keeps only the completion block of the reply.
- C3. `test_slot.py` picks the system Python on Windows in one path instead of the project interpreter.
- C4. `brief_lint.py`: the `Approach note: none: ...` line accepts only names ending in py, md, yaml, yml, json or ps1 as "the file read" (a `.log` or `.txt` evidence file is refused).
- C5. `ruff check` reports `I001` in `tools/agent-workflow/hooks/tool_monitor.py:28`.
- C6. `test_run_approval_gate.py` depends on the live project binding.
- C7. T-002 residuals: one P3 in `tools/env_report.py` (see the T-002 review record) and no CI smoke step for it.
- C8. The worker PreCompact hook rewrites the `AUTO PROGRESS` section of a task file from a reviewer's session when reviewer and developer share a worktree (seen in T-005a).
- C9. `cli_worker.py`: the job-number lookup (`job_dir.glob`) swallows a listing error.
- C10. Temp trees a Codex job creates on Windows are owned by the Codex sandbox account (`windows_sandbox: elevated`, `tools/agent-workflow/codex_profiles.json:6`), so the user's account is denied access and only an administrator shell removes them (seen: three pytest base temps of the T-TOOL-1 review; the user removed them by hand on 2026-11-11). The job must leave no temp tree behind: it removes what it created before it ends, or the launcher removes it through the same sandbox identity (assumption to verify in the installed Codex: `codex sandbox` runs as that account). The sandbox mode is not loosened.
- C11. `decisions_applied.py check` accepts an `applied:` path that exists only because it is Git-ignored on the machine running the check (decision 119 named `.tmp/pm-state/pm-continuation.md`: clean locally and in the pre-push lint, red in CI window 13); a marker must name a file tracked by Git (or present in the commit being checked).
- C12. `cli_worker.py retire --purge-transcript` deletes the whole Claude project folder of the worker's working directory, so it also removes the transcript of another live worker in the same folder (seen 2026-11-11 with `gpu-dev` and `gpu-review-cl`); purge only the retired session's own file and leave the folder unless it is empty.

## D. Guards and deletion paths (high-risk part)

- D1. **guard** The shell write guard reads `sed -n "${A},${B}p" file` as a write.
- D2. **guard** Session-root ancestor links: a link in an ancestor of the session root is not checked (from the T-TOOL-1 review).
- D3. **delete** `cli_worker.py` and `codex_backend.py` still check a path and then act on the path (check-then-use); move those removals onto the descriptor-anchored operations of `anchored_fs.py`.
- D4. **delete** `purge_tmp.py` cannot remove a test base temp that holds fixture folders named like protected trees or junctions (`.tmp/pm-bt/*` and the worktree base temps stay in `pending_cleanup`); it needs a safe path for base temps the PM created. Same class: `git worktree remove` of `tool-fix` unregistered the worktree and then stopped with "Filename too long" inside a base temp, leaving the plain folder `.tmp/worktrees/tool-fix` (long paths must be handled too).
- D5. **delete** `purge_tmp.py:114-115`: a manifest whose `files` value is a number or `null` ends in a `TypeError` traceback (before any removal); a manifest caught half-written blocks every purge until it is complete (T-TOOL-3 review record, two P4).
- D6. **guard** `process_guard` accepts any literal numeric PID, so a PID copied from a command-line search passes (2026-11-12: worker t012-s67-dev ran `taskkill /PID <n> /T /F` on PIDs from `CommandLine -like '*r2*mut*'` and killed another project's processes). Refuse tree kills (`taskkill /T`, `Stop-Process` over a child query, `kill -- -<pgid>`) and any kill in the same command as a process search (`Get-CimInstance Win32_Process`, `Get-Process`, `pgrep`, `ps`, `wmic`); a PID ledger written by the worker at spawn is the allowed source.
- D7. **gate** `run_approval_gate.py record` exits 2 here: `.agents/project.json` binds no `python.runtime_config_module` (seen 2026-11-12 for the A4 run); bind the project's profile loader so live runs can pass the gate.
