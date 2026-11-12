# T-FUP-A: tooling rows of the review follow-up list

Status: done, rows 1, 3, 4 fixed; row 2 closed (needs D7 or a user binding decision). Not committed (the PM commits). Brief: the PM's `[NEW TASK: T-FUP-A]` message (worktree `fupa`, main 5eb953a); Step 0 approved by `[QA FEEDBACK: T-FUP-A]`.

## Brief header

- **Goal:** close the four tooling rows of `tasks/active/T-FUP-p3-follow-ups.md` named in the brief, in order: T-TOOL-4 re-review P3 (a)-(e), T-020d extends gap, CI window 26 supervisor race, `tools/env_report.py` format.
- **Done check:** each row fixed with a test that fails before the fix, or closed with a cited reason; test sets pass (`-n 2` through `test_slot.py`; `test_pm_supervisor.py` 5 times alone); `ruff check tools/agent-workflow` and `ruff format --check tools/agent-workflow` clean (plus `tools/env_report.py`).
- **Scope:** `tools/agent-workflow/purge_tmp.py`, `tools/agent-workflow/README.md` (purge residual line), `tools/agent-workflow/pm-supervisor.ps1`, `tools/agent-workflow/run_approval_gate.py` (row 2 only if approved), their tests, `tools/env_report.py`, this file.
- **Out of scope:** the other T-FUP rows; D7 recording; P1-P3/P6-P8 of T-TOOL-4; `T-FUP-p3-follow-ups.md` (PM ticks it).
- **Output:** reply under 15 lines with the four labels; details here.
- **Step budget:** about 80 tool calls after approval.
- **Run limit:** no GPU, network, Git writes, `.secrets/`; scratch `.tmp/T-FUP-A/`.
- **Trivial:** no.

R-IDs: R-031; decisions 73, 153; AGENTS.md sections 6 and 13.

## Step 0

### 1. Unknowns and failure modes

- Row 3: the CI log of run 43223957645 is not saved locally (`.tmp/ci-window-26.log` holds only the dispatch lines); no network, so the failing output (whether an `EVENT cli_status_*` line was printed) cannot be read. The cause below is derived from the code, and its Linux half rests on PowerShell 7 source I cannot read offline (see Q2).
- Row 3: a fix that only works on Windows PowerShell 5.1 (the local shell) and not on pwsh 7 (ubuntu CI), or the reverse; the local machine has no pwsh and no WSL.
- Row 1 (e): changing the exit behaviour of `purge-children` / `purge-older` / `archive-remove` could break existing tests that expect exit codes.
- Row 1 (d): trusting the worktree ledger must stay limited to *skipping from the archive*, never to deletion (round 1 finding 1).
- Row 4: AGENTS/footer rule 15 forbids shell writes to tracked files, so `ruff format` cannot run in place: the diff is applied with Edit, then `ruff format --check` proves it.

### 2. Confirmed causes (from the code, before any change)

**Row 1, T-TOOL-4 P3 (a)-(e)**
- (a) NOT fully closed by T-TOOL-4L. The ctime binding is on the *marker file*: `_marker_stamp` = identity + `st_ctime_ns` (`purge_tmp.py:602-605`), compared at `:677`, so a re-created tree with a reused inode and a copied or re-made marker never verifies (replay closed). The *removal* path compares only `(st_dev, st_ino)`: `_checked_identity` (`:451-454`) -> `_remove` (`:460-468`) -> `_remove_tree` `now = _identity(held.stat())` (`:535-537`), with `_identity` = `[st_dev, st_ino]` (`:590-593`). What remains: on ext4/tmpfs, a delete + re-create between `_checked_identity` and `open_dir` that reuses the inode passes; after `open_dir` the held fd pins the inode, and the final `rmdir` only removes an empty directory. Adding the directory ctime there is rejected: on POSIX a directory's ctime changes whenever an entry inside is added or removed (false refusals), and on NTFS a by-name and a by-handle creation time can differ (T-TOOL-4L experiment, `:648-649`). Proposed close: one residual line (README + `_remove_tree` docstring) naming this window, together with (b).
- (b) Confirmed: the residual "a held directory's contents may change after the scan" is not in `tools/agent-workflow/README.md` (grep: no `purge_tmp` residual line) nor in the docstring. Fix: one line each.
- (c) Confirmed: `base_temp_list` checks only `target/.git` (`:901-902`); `adopt` refuses only a root `.git` (`:952`) and `_holds_checkout_state` too (`:610`). Fix: `list` prints a `nested checkouts` section (count + first paths, from the inventory rows whose name is `.git`), so the PM sees them in the listing whose digest `adopt` binds. `adopt` is not changed to refuse them: pytest base temps legitimately hold test repositories.
- (d) Confirmed: `_archive_reports` skips a subdirectory only when `_base_temp_problem(..., _LedgerCache())` is None (`:1020`), and `_LedgerCache` reads the PM ledger only (`:570-587`), so a worker base temp marked in the worktree ledger is walked and its reports copied. Fix (Q3): for archiving only, also skip a directory verified by the worktree's own ledger (`<worktree>/.tmp/pm-state/base-temps.jsonl`); deletion trust unchanged.
- (e) Confirmed: `_consume` (`:689-701`) calls `_append_ledger` (`:704-710`) unguarded after a successful `_remove` at `:1092-1093`, `:1144-1148`, `:1191-1192`; an `OSError` propagates as a traceback, stops the remaining targets and leaves the nonce without a `removed` line. Replay is already blocked by the marker stamp (a gone tree's marker cannot be re-created with the bound ctime, `:602-605`), so the remaining defect is the crash and the silent unrecorded nonce. Fix: `_consume` reports each failed append, the command continues with the other targets and exits 1.

**Row 2, T-020d extends gap**
- Confirmed: the per-profile SHA-256 gate of T-020d is a Git-ignored script (`runs/a4-public/preflight.py`) hashing the five profile files only; `run_approval_gate.py` cannot record (D7: `python.runtime_config_module` is `null`, `.agents/project.json`; `resolve_values` exits 2, `run_approval_gate.py:147-151`). No tracked gate hashes the `extends` chain.
- Can it be fixed without D7? **Yes technically**: the project loader already returns every chain file with its SHA-256 (`load_profile(...).files`, `SourceFile(name, sha256)`, `src/curation/profile/load.py:89,192`), which needs neither `.settings` nor `model_dump`. A `record-files` / `check-files` pair would record the chain's `{path: sha256}` once and `check-files` re-hashes the recorded files by path without importing the loader (so it still runs when new main configs break the worktree code, the incident's exact case). But `record-files` needs a binding to that loader, i.e. a new `.agents/project.json` / `project_config.py` key, which is a binding change the D7 answer ("no binding change") did not allow. So this row waits for Q1; until then I stop on it.

**Row 3, CI window 26 supervisor race**
- The second run in the test (`-CliStallMinutes 0`, `max_minutes="0"`) skips the loop and polls exactly once (`pm-supervisor.ps1:169-174`); the first run (`-ExitOnEvent`) polls every second until an event, so it masks a bad poll. With the test registry (`launcher_pid` = pytest's PID, no `launcher_created`, no `last_used`) `entry_process_state` gives `unknown` -> `launcher_alive` null (`cli_worker.py:713-724`, `:1300`), so `w1=running` is missing only if `Get-CliRows` returns `$null` or no rows.
- `Get-CliRows` (`:78-84`) runs `Start-Process -RedirectStandardOutput <file>`, `WaitForExit(45000)`, then reads the file. Windows PowerShell 5.1 implements the redirection with `StartWithCreateProcess` + `GetSafeFileHandleForRedirection` (reflection probe, `.tmp/T-FUP-A/startproc_members.ps1`: no output-writer field): the child writes straight into the file, so the file is complete at exit and Windows never fails (CI: ubuntu only). PowerShell 7 on Unix (assumption until Q2: `StartProcessCommand` `#if UNIX` sets `RedirectStandardOutput`, calls `BeginOutputReadLine` and a handler writes each line to the file) copies the output asynchronously, and .NET `Process.WaitForExit(int)` does not wait for asynchronous output handlers (documented in the `WaitForExit(Int32)` remarks: call `WaitForExit()` after it returns true). So the single poll can read an empty file (rows `@()`, no event, heartbeat without `w1=running`, matching the CI symptom) or a partial one (`cli_status_unreadable`).
- Not the registry: `status` only reads it, and the two runs never overlap (`finish` waits for the first). Not the launcher PID: pytest's PID stays alive for the test.
- Fix: one bounded helper replaces both `Start-Process` calls (`Get-CliRows`, `Get-CodexStatus`): `System.Diagnostics.Process` with redirected stdout/stderr read by `ReadToEndAsync`, one 45 s deadline covering exit AND both streams' end (kill on timeout, as now); the captured text is then written to the same `.out` files (diagnostics and the marker another test polls). No retry, no sleep; same code path on 5.1 and 7.
- Test that fails before the fix on Windows too: the copied `cli_worker.py` in the test tree is replaced by a labelled double that writes the first half of the JSON, hands its stdout to a grandchild that writes the rest about 1 s later, and exits at once. Before the fix the supervisor reads the file at the child's exit (half JSON on Windows, empty on Linux) -> no `w1=running`; after it, the read waits for the stream's end.

**Row 4:** confirmed, `ruff format --diff tools/env_report.py` (ruff 0.17.4) joins implicit string concatenations at `:240-243`, `:286-287`, `:369-370`, `:377-378` and more.

### 3. Questions (ranked)

1. Row 2: approve a new binding (proposal: `python.profile_files_loader` in `.agents/project.json`, validated in `project_config.py`, value `curation.profile.load:load_profile` called as `loader(path, project_root=root)` and read through `.files`) plus `record-files` / `check-files` in `run_approval_gate.py`? Proposed answer: yes, as a separate commit after rows 1, 3, 4; if no, row 2 closes as "needs D7 or a binding decision" with the citation above.
2. Row 3: may I read the PowerShell 7 `StartProcessCommand` source (github.com/PowerShell/PowerShell, one file) and the .NET `WaitForExit(Int32)` doc page to turn the Linux half from assumption into documented/source-verified? Proposed answer: yes, read-only fetch; otherwise the row ships with that claim labelled `assumption` and the Windows test as evidence.
3. Row 1 (d): fix (skip worktree-ledger-marked base temps from the archive only) or close as "no safety effect, accepted"? Proposed: fix.
4. Row 1 (a): close with the residual line (no code change)? Proposed: yes.
5. Row 1 (e): a failed `removed` append makes the command exit 1 and continue with the remaining targets; `base-temp list` turns its unguarded listing append (`:930`) into a clean `refusing:` without printing the digest. Proposed: yes.

### 4. Plan (one commit-sized change per row, in order)

1. Row 1: (b)+(a) residual lines; (c) nested checkouts in `list`; (d) archive skip; (e) `_consume` and the listing append. Tests in `test_purge_tmp.py`, each failing before (run once on the scratch copy of the old file).
2. Row 2: only after Q1 = yes; else close with the citation.
3. Row 3: helper in `pm-supervisor.ps1`; new test in `test_pm_supervisor.py`; show it fails on the old script (scratch copy), passes on the new; then `test_pm_supervisor.py` 5 times alone.
4. Row 4: apply the `ruff format` diff with Edit.
5. Test sets once with `-n 2` via `test_slot.py`: `test_purge_tmp.py`, `test_anchored_fs.py`, `test_agy_purge.py`, `test_pm_supervisor.py`, `test_run_approval_gate.py`, `test_brief_lint.py` (imports `purge_tmp`/`run_approval_gate`). Mutants: one per fixed row on `.tmp/T-FUP-A/` copies. Lint exactly as CI plus `tools/env_report.py`.

Class sweeps to list with results: every `_append_ledger` caller (`:693`, `:769` guarded by its `except BaseException`, `:930`); every reader of `extends`/`overlay_of` (`load.py:_read_chain`, `paths.py:95`, the gate); every `Start-Process ... -Redirect*` read in `pm-supervisor.ps1` (`:63`, `:79`); every supervisor test that runs the script twice or polls once (`max_minutes="0"`: four tests).

### Research required before code

- PowerShell 7 `Start-Process` redirection on Unix (Q2); .NET `Process.WaitForExit(Int32)` vs `WaitForExit()` with redirected streams; `StreamReader.ReadToEndAsync` / `Task.Wait(int)` on .NET Framework 4.x (5.1) and .NET 8+ (pwsh 7).

### Configuration impact

None for runtime: tooling only. The 45 s status bound is an existing literal (`pm-supervisor.ps1:65,82`), kept as is (class: safety-bound, bounded call); no new user value unless Q1 adds the binding key (then a config audit row with override and refusal tests).

## Steps

1. Row 3 research: read the two approved pages (PowerShell `Process.cs`, .NET `WaitForExit`); both confirm the Step 0 cause. Note N164 written, index updated.
   Next: helper in the supervisor.
2. Row 3 fix: `Invoke-Bounded` in `pm-supervisor.ps1` replaces both `Start-Process -Redirect*` calls; new test fails on the old script (`cli_status_unreadable Unterminated string`, half JSON read), 12/12 pass on the new one.
   Next: row 1.
3. Row 1: residual line in README and `_remove_tree` docstring ((a), (b)); nested checkouts in `list` (c); worktree-ledger archive skip (d); `_consume` and listing append (e). 6 new tests fail on the old file (scratch copy), pass on the new.
   Next: row 4.
4. Row 4: the 22 `ruff format` hunks of `tools/env_report.py` applied with Edit; `ruff format --check tools/env_report.py`: `1 file already formatted`.
   Next: test sets, mutants, lint.
5. Checks: test set once with `-n 2` (488 passed, 10 skipped), `test_pm_supervisor.py` 5 times alone (12 passed each), 5 mutants killed, lint clean. Scratch removed.

## Completion report

- **Work completed:** rows 1, 3, 4 fixed; row 2 closed per the PM's answer 1.
- **Result and evidence:** see the table per row and the checks below.
- **Important changes and reasons:** below, per row.
- **Problems, risks and remaining work:** row 2 open for the user; N164 number may collide with notes added in parallel by `fupb`/`fupc` (both had N163 as the last note at start); the row 3 fix is verified on Windows PowerShell 5.1 only (Linux runs in CI).

### Per row

| Row | Confirmed cause | Change | Test (fails before, passes after) |
| --- | --- | --- | --- |
| T-TOOL-4 (a) | ctime binding covers marker verification only (`_marker_stamp`, `purge_tmp.py:602-605`, compared at `:677`); the removal compares `(st_dev, st_ino)` only (`_checked_identity` `:451-454`, `_remove_tree` `:535-537`), so an ext4/tmpfs delete + re-create between check and `open_dir` can pass | closed, no code change (PM answer 4): residual line in `tools/agent-workflow/README.md` (purge row) and the `_remove_tree` docstring | none (documentation; PM-approved close) |
| (b) | residual only in the T-TOOL-4 task file | same residual line (README + docstring) | none (documentation) |
| (c) | `list` and `adopt` see only a root `.git` (`:901`, `:952`) | `base-temp list` prints a `nested checkouts (not protected once adopted)` section (a `.git` below the root, names under `.secrets` hidden); `adopt` unchanged (test repos are legitimate in base temps) | `test_the_listing_names_checkouts_nested_inside_the_tree` |
| (d) | `_archive_reports` trusts the PM ledger only, so a worker-marked base temp's reports were archived | `_LedgerCache(root)` reads another checkout's ledger; `_archive_reports` also skips a tree verified by the worktree's own ledger; deletion trust unchanged (`_refusal` still uses the PM ledger; `test_a_worktree_ledger_never_blesses_a_tree` passes) | `test_reports_inside_a_base_temp_the_worker_marked_are_not_archived` |
| (e) | `_consume` appended unguarded after a removal; an `OSError` became a traceback that stopped the other targets | `_consume` returns problem lines; `archive-remove`, `purge-children`, `purge-older` print them, go on and exit 1; `base-temp list` turns a failed listing append into `refusing: the listing line was not written ...; no digest printed` | `test_a_removed_line_that_cannot_be_written_is_reported_and_the_rest_goes_on[purge-children/purge-older/archive-remove]`, `test_a_listing_line_that_cannot_be_written_refuses_and_prints_no_digest` |
| T-020d extends gap | the T-020d SHA-256 gate is a Git-ignored script hashing the five profiles only; `run_approval_gate.py` cannot record (D7: `python.runtime_config_module` null, `run_approval_gate.py:147-151`) | **closed: needs D7 or a user binding decision** (PM answer 1). `load_profile(...).files` already gives every chain file (`extends`/`overlay_of`) with its SHA-256 (`src/curation/profile/load.py:89,192`); `record-files`/`check-files` in the gate would need a binding to that loader, which the D7 answer did not allow. No code changed. | none |
| CI window 26 | the second run (`max_minutes="0"`) polls once; on Unix `Start-Process -RedirectStandardOutput` copies output to the file asynchronously (`BeginOutputReadLine` + `StdOutputHandler`) and `WaitForExit(45000)` does not wait for that copy (N164), so the read can find an empty file (no rows, heartbeat without `w1=running`) or a partial one; Windows writes through a file handle (`StartWithCreateProcess`). Not the registry, not the launcher PID. | `Invoke-Bounded`: `System.Diagnostics.Process` with redirected stdout/stderr read by `ReadToEndAsync`; exit and both streams' end awaited under one 45 s deadline (kill on timeout, as before); captured text still written to the `.out` / `.out.err` files; used by `Get-CliRows` and `Get-CodexStatus`. No retry, no sleep. | `test_one_poll_reads_the_status_output_only_after_the_stream_ended` (a labelled double finishes its JSON from a grandchild after its own exit; old script: `EVENT cli_status_unreadable Unterminated string`, no `w1=running`) |
| env_report format | 22 hunks of implicit-concatenation joins (ruff 0.17.4) | applied with Edit | `ruff format --check tools/env_report.py` -> `1 file already formatted` |

### Class sweep

| Sibling | Result |
| --- | --- |
| `_append_ledger` caller `_consume` (`archive_remove`, `purge_children`, `purge_older`) | fixed (e), all three covered by the parametrized test |
| `_append_ledger` caller `_mark` | already guarded: `except BaseException` removes the marker and re-raises (`test_a_failed_mark_leaves_no_marker_and_no_ledger_line`); `base-temp create/adopt` then exit with the error, nothing marked; unchanged |
| `_append_ledger` caller `base_temp_list` | fixed (e), clean refusal, no digest |
| Ledger readers: `_LedgerCache()` in `_base_temp_check` callers (`_refusal`, `base_temp_list`, `_latest_listing`) | unchanged: PM ledger only; only `_archive_reports` reads the worktree ledger, to skip |
| Root-only `.git` checks: `_holds_checkout_state` (`:610`), `adopt` (`:952`), `list` (`:901`) | `list` now also shows nested ones; the two refusals stay root-only by design (a nested test repo is legitimate) |
| Readers of `extends`/`overlay_of`: `load.py:_read_chain`, `paths.py:95` (`check_parent_profile`), the gate (none), T-020d `preflight.py` (not tracked) | no tracked gate reads the chain; row 2 closed |
| `Start-Process ... -Redirect*` reads in `pm-supervisor.ps1`: `Get-CodexStatus` (`:63`), `Get-CliRows` (`:79`) | both now through `Invoke-Bounded`; no other `Start-Process` in the script |
| Supervisor tests that poll once (`max_minutes="0"`) or run twice on one registry: the stall test (2nd run), `test_retired_and_idle_workers_...`, `test_an_unusable_interpreter_...`, the new test | all through the new helper; 5 clean runs of the file |

### Checks (commands from the worktree root, env per footer rule 1, through `test_slot.py`)

- Test set once: `pytest -q -n 2 test_purge_tmp.py test_anchored_fs.py test_agy_purge.py test_pm_supervisor.py test_run_approval_gate.py test_brief_lint.py` -> `488 passed, 10 skipped in 145.26s` (skip reasons not listed individually; none of the new tests skips). No test imports `env_report`.
- `test_pm_supervisor.py` alone, 5 runs: `12 passed` each (34.3 s, 24.4 s, 14.9 s, 15.6 s, 15.5 s).
- Before-fix: the 7 new tests on scratch copies of the old `purge_tmp.py` / `pm-supervisor.ps1`: 7 failed; on the new files: 7 passed.
- Mutants (`.tmp/T-FUP-A/mutants.py`, scratch copy): 5 of 5 killed: row 3 stream-wait budget 0; (c) root `.git` only; (d) no worktree-ledger skip; (e) `purge-children` drops the problem; (e) listing append unguarded.
- Lint (worktree root, no `--config`): `ruff check tools/agent-workflow` -> `All checks passed!`; `ruff format --check tools/agent-workflow` -> `88 files already formatted`; `ruff check tools/env_report.py` -> `All checks passed!`; `ruff format --check tools/env_report.py` -> `1 file already formatted`.
- `not_run`: Linux / pwsh 7 run of the supervisor tests (no pwsh or WSL here; CI covers ubuntu); the configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites (not applicable, brief).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
| --- | --- | --- | --- | --- |
| How `Start-Process -RedirectStandardOutput` writes the file on Unix and Windows | PowerShell `Process.cs` (`master`, 2026-11-12), N164 | fetch summary quoting the lines | Unix: `BeginOutputReadLine` + `StdOutputHandler` writes and flushes each line; Windows: `StartWithCreateProcess` with a file handle | source-verified |
| Windows PowerShell 5.1 redirection | 5.1.26100.9711 reflection (`.tmp/T-FUP-A/startproc_members.ps1`) | raw | `StartWithCreateProcess`, `GetSafeFileHandleForRedirection`, no writer field | source-verified |
| Does `WaitForExit(Int32)` wait for async output handlers | .NET docs, doc commit `f6dc559d`, N164 | raw | no; call `WaitForExit()` after it (unbounded) | documented |
| `ReadToEndAsync`, `Task.WaitAll(Task[], int)` on .NET Framework 4.x and .NET 8+ | the 5.1 run of the suite (12 passed) | experiment | available and working on 5.1; pwsh 7 not run here | experiment (5.1 only) |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Supervisor status call bound, 45000 ms (existing, both calls) | none (script literal, unchanged value) | n/a | n/a | n/a (no new user value) | safety-bound (bounded call, never blocks the loop) |
| `nested checkouts` section title, `.git` name | none | n/a | n/a | n/a | protocol-bound (Git's directory name) |

No runtime configuration changed; no new user value.

## Noticed, not done

- `Get-CodexStatus` joins `node` arguments with spaces and no quoting (a `cwd` with spaces breaks), as `Start-Process` did before; kept identical.

## Handoff

- **Current status:** rows 1, 3, 4 fixed and tested; row 2 closed as "needs D7 or a user binding decision"; not committed.
- **What was already done:** see Per row, Checks and Class sweep above; note N164 added.
- **What the next agent must do:** PM: review, commit (files: `tools/agent-workflow/{purge_tmp.py,pm-supervisor.ps1,README.md}`, the two test files, `tools/env_report.py`, `docs/note/N164-...md`, `docs/note/README.md`, this file), check N164 does not collide with `fupb`/`fupc`, tick the T-FUP rows, ask the user about row 2; the next CI run is the Linux evidence for row 3.
- **What must not be repeated:** the cause analysis per row, the two network reads, the before-fix runs and mutants.
