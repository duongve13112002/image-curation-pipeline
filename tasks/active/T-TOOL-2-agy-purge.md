[NEW TASK: T-TOOL-2] Delete the chat history of finished Antigravity jobs by exact ID (decision 91), without loosening the shell guard.

Kind: feature
R-IDs: R-040
Task file: tasks/active/T-TOOL-2-agy-purge.md
Approach note: .tmp/T-D91/premortem.md
Test sets: not applicable: PM tooling under `tools/agent-workflow`; no pipeline class suite is touched; the tool's own refusal and deletion tests are written by this task

## Brief header

- **Goal:** the orchestrator can delete the stored conversation of a finished Antigravity job it started, by exact conversation ID, with one project Python tool; nothing else outside the project root becomes deletable and the shell guard is unchanged.
- **Done check:** the refusal tests listed below pass; the deletion test passes on a fake store built by the test; a shell delete outside the project root is still refused by `tool_guard` (existing test still green, one new test names an Antigravity store path); the task file has the Configuration impact and the row-by-row Configuration audit; `ruff check` and `ruff format --check` with `tools/agent-workflow/ruff.toml` pass.
- **Scope:** `tools/agent-workflow/` (one new module and its tests, `gemini-review.ps1` and `gemini-launch.ps1` only to record the job, README, `guard_config.py` or the project binding only if a configured value needs a home), `.agents/ORCHESTRATION.md` section 4 step 3 and section 13 (the Antigravity lines only), your task file.
- **Out of scope:** any change to the decision logic of `tool_guard.py`, `shell_targets.py` or any other hook (if you find you need one, stop and report); the Claude and Codex purge code (it already works by exact ID); running the tool against the real store (the PM does that after review, with the IDs it logged); reading, listing or searching the real Antigravity store; any Git write.
- **Output:** report under 15 lines in the ORCHESTRATION 8.4 format; details in the task file under `## Report`.
- **Step budget:** about 45 tool calls. **Run limit:** 90 minutes. CPU only, no network, no paid calls.
- **Trivial:** no, and high-risk (deletion outside the project root). The design below is approved by the PM after a pre-mortem (decision 91, user 2026-11-11: "Tui cho bạn nới hook nha để xóa lịch sử chò truyện với claude code cil antigrvity và codex nha"): write Step 0 (unknowns, at most 5 ranked questions, plan, finish line) under `## Step 0` and continue without waiting; a point that would widen what can be deleted is a question in the report, never a guess.

## Design (PM decision after the pre-mortem; the reasons are in the approach note)

The user allowed loosening the guard; the pre-mortem shows the same goal is reached with less risk by not loosening it: workers and the orchestrator share one shell guard, so any exception there is an exception for every worker. The deletion is done by project Python, like `purge_transcript` in `cli_worker.py` and `purge_session` in `codex_backend.py`.

1. **One tool** (a module under `tools/agent-workflow/` with a command line), which deletes for one conversation ID exactly these artifacts under the Antigravity CLI store: `brain/<id>/` (a tree), `conversations/<id>.db` with its SQLite side files of the same full name, and `presence/<id>.lock`. Verify the layout from the code and documents in this repository (the registry note says: "delete brain/<id>/, conversations/<id>.db, presence/<id>.lock under ~/.gemini/antigravity-cli by exact ID"); you may not list the real store to find out. An artifact that does not exist is reported as absent, not as an error.
2. **The ID** is accepted only as a canonical UUID (parse it, compare with its canonical text, as `purge_transcript` does). No pattern, prefix, wildcard or path separator can reach the file system.
3. **Ownership:** the tool deletes only a conversation recorded for a job of this checkout: the job's result file `.tmp/agy-work/_results/<JobId>.json` holds `conversation_id`, and its `.done` marker says the job finished. The tool takes the job ID (not a free path), reads that record, and refuses when the record is missing, unfinished, unparsable or names another ID than the one given. From now on `gemini-review.ps1` and `gemini-launch.ps1` also append one line per job to a ledger under `.tmp/pm-state/` (job ID, conversation ID, workspace, start and end time, status), and the tool marks a purged job there. State the residual honestly in the README: a record under `.tmp/` is not proof against a process that can write there; the second barrier is that the orchestrator passes job IDs it logged itself.
4. **Containment:** resolve the store root once (the same way the existing purge code finds the Claude and Codex stores; if it can be configured today, it is a validated value, never an environment variable an agent can set); refuse when the root or any of the three parent folders is a link or junction; delete trees without following links (reuse `remove_tree_no_follow`); check each entry immediately before removing it.
5. **Who may run it:** find how `cli_worker.py retire --purge-transcript` is kept from workers today and apply the same rule; a worker session must be refused. Add the refusal test.
6. **Dry run first:** the default prints what would be deleted (full paths) and deletes nothing; deletion needs an explicit flag. Exit codes distinguish done, nothing to do, refused and failed.
7. **Documents:** ORCHESTRATION section 4 step 3 and section 13 name the tool for Antigravity instead of a hand deletion; the README gains the command and its refusals.

## Refusal tests (write these first)

A non-UUID, an upper-case or braced UUID that is not canonical, a prefix of a recorded ID, an ID with a separator or `..`; a job with no result file; a job without its `.done` marker; a result file whose `conversation_id` differs from the requested one or is empty; a store root, `brain`, `conversations` or `presence` that is a link (and a junction on Windows); a link inside `brain/<id>/` pointing outside (the link is removed, its target is untouched); a neighbour conversation whose ID shares a prefix (untouched); a run from a worker session; a run without the deletion flag (nothing deleted). Then the positive test on a fake store, and one property test (Hypothesis, derandomized profile) that no input string other than a recorded canonical UUID causes a removal.

## Rules

- You work in the worktree `.tmp/worktrees/tool2` on branch `tool2`; never edit the main checkout, whose hooks are live. Run only the tests of the files you touch, through `tools/agent-workflow/test_slot.py` with `<main checkout>/.venv/Scripts/python.exe` (the main checkout is the repository root two levels above `.tmp/worktrees/`) and a `--basetemp` under your worktree's `.tmp/`.
- The link test is `fs_links.is_link` (merged with T-TOOL-1): it raises when an entry cannot be inspected. In this tool an entry or a folder that cannot be inspected or listed is a refusal for that conversation, reported with its exact path and a non-zero exit, never "absent" and never a traceback (the open findings F6 to F8 in `tasks/active/T-TOOL-1-review.md` show the class: a listing or inspection error must not read as nothing to delete). Add a test that denies the real listing and one that denies the real inspection.
- Tests build their own store under `tmp_path` and never touch the real home; the tool takes the store root from one function that tests replace.
- Mutation testing: 3 to 10 mutants on the checks of items 2 to 5; list them with killed or survived.
- Research evidence: one row for `uuid.UUID` canonical form and one for removing a junction or link without following it on Windows and Linux in the installed Python (documented or experiment).
- The approach note is advice from a read-only pre-mortem (`<main checkout>/.tmp/T-D91/premortem.md`); where it and this brief differ, the brief wins.

## Step 0

**Unknowns (ranked; none blocks, defaults chosen):**
1. Worker rule: `cli_worker.py retire --purge-transcript` has NO explicit worker refusal in code today; the only worker marker is the env flag `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` that `cli_worker.py` sets for Claude workers (hooks key on it). Default: refuse when that flag is `1` (same marker). Residual: a process can unset its own env; Codex/agy workers carry no marker. Question for PM: a stronger rule (e.g. registry session id) needs plumbing that does not exist.
2. Store root: not configurable today (`CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"`). Default: `Path.home() / ".gemini" / "antigravity-cli"` from one function `store_root()`, no env var read by the tool beyond what `Path.home()` does. Widening to a profile value is a PM choice.
3. SQLite side files: `-wal`, `-shm`, `-journal` appended to the full `<id>.db` name (SQLite documented names); nothing else.
4. Ledger: `.tmp/pm-state/agy-jobs.jsonl`, written by `agy_purge.py record` (called by both ps1 scripts) and by a purge (`event: purged`). Purge does not require a ledger line (older jobs have none); ownership = result file + `.done`.
5. Exit codes: 0 done (or dry run that lists something), 1 nothing to do, 2 refused, 3 failed.

**Plan:** (1) tests first (refusals, positive, Hypothesis); (2) `agy_purge.py` (plan phase inspects everything and refuses before any removal; delete phase re-checks each entry; trees via `cli_worker.remove_tree_no_follow`); (3) ps1 `record` hooks; (4) README + ORCHESTRATION sec. 4 step 3 and sec. 13; (5) ruff, mutants, report.
**Finish line:** the Done check of the brief, plus 3-10 mutants listed.

## Configuration impact

- Store root (path outside the project root): function `agy_purge.store_root()`, default `~/.gemini/antigravity-cli` (artifact-bound location of the Antigravity CLI), replaced in tests; containment validated (root and `brain`, `conversations`, `presence` must not be links). No env var, no CLI option can redirect it.
- Job ID: argv, validated `^[A-Za-z0-9._-]{1,64}$` (same pattern as `gemini-review.ps1 -Model/-JobId` conventions), not all dots.
- Conversation ID: argv, canonical UUID only.
- Result/ledger locations: under the project root (`.tmp/agy-work/_results`, `.tmp/pm-state`), derived from the tool's own location like every other tool; tests pass a different root through one parameter.
- Deletion needs `--delete`; default is a dry run. No timeout, retry, device or model values.

## Report

**Result:** `tools/agent-workflow/agy_purge.py` (new) deletes, for one canonical-UUID conversation of a finished job of this checkout, `brain/<id>/`, `conversations/<id>.db` (+ `-wal`, `-shm`, `-journal`) and `presence/<id>.lock`; dry run by default, `--delete` deletes; exit 0 done / 1 nothing to do / 2 refused / 3 failed. `record` subcommand appends the ledger `.tmp/pm-state/agy-jobs.jsonl` (called from `gemini-review.ps1` after the `.done` marker, and from `gemini-launch.ps1` after `invoke-job`); a purge appends `event: purged`. `tool_guard.py`, `shell_targets.py` and every hook are unchanged.

**Checks (actual):** `pytest tools/agent-workflow/tests/test_agy_purge.py` through `test_slot.py`: 61 passed. `test_tool_guard.py` + `test_agy_lib.py`: 560 passed (new `D91-01`, `D91-02` cases: `rm -rf ~/.gemini/antigravity-cli/brain/<id>` and `Remove-Item ... $HOME\.gemini\antigravity-cli\conversations\x.db` stay blocked). `ruff format --check tools/agent-workflow`: "86 files already formatted". `ruff check` on my files: "All checks passed!"; on the whole folder one pre-existing I001 in `hooks/tool_monitor.py:28` (not touched). Not run: the full suite (worktree rule), the `.ps1` edits (no PowerShell test exists for them; `test_agy_lib.py` passed), any Linux run (symlink variants of the link tests run in CI; here Windows junctions), the real store (out of scope).

**Mutants (11, on a scratch copy, removed after):** M1 canonical text not compared killed; M2 worker flag value changed killed; M3 ownership mismatch ignored killed; M4 exact-case name check dropped killed; M5 link folder allowed in plan killed (after asserting the message); M6 dry run deletes killed; M7 recheck before removal dropped killed; M8 `-wal` side file dropped killed; M9 dot-only job id allowed killed (after adding the `..` record test); M10 failure not an exit code killed; M11 `.done` marker not required killed (after asserting the message). First round: M5, M9, M11 survived (M5 and M11 were masked by a second check that refuses with another message; M9 had no matching record); tests tightened, second round all killed.

**Defect found by the property test and fixed:** on Windows the file system is case-insensitive, so job id `PREMORTEM-D91-01` reached `premortem-d91-01.json` and deleted. The tool now lists `_results` and requires the exact file name (`test_job_id_must_match_the_record_name_exactly_in_case`).

**Question for the PM (widens nothing, no guess made):** `cli_worker.py retire --purge-transcript` has no worker refusal in code today. The only worker marker is `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` (set by `cli_worker.py` for Claude workers); I applied that. It is an environment variable (a process can unset it) and Codex/agy workers carry none. A stronger rule needs new plumbing (e.g. a worker registry check by session id); not built.

**Noticed, not done:** `hooks/tool_monitor.py:28` I001 import order (pre-existing ruff error); `scripts/agy-runner/` not touched (out of scope), so `invoke-job.ps1` itself writes no ledger line.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| `uuid.UUID` canonical form | Python 3.12.10 `uuid.UUID.__init__` / `__str__` (docs.python.org/3/library/uuid.html), same pattern as `purge_transcript` (`cli_worker.py:1098`) and `purge_session` (`codex_backend.py:1304`) | experiment | `UUID()` accepts upper case, braces, `urn:uuid:` and bare hex; `str()` always returns the lowercase hyphenated form, so `str(UUID(s)) == s` accepts exactly the canonical form; checked in `test_property_inputs_include_every_uuid_text_form` and the parametrised refusals | documented + experiment |
| Remove a link or junction without following it | `fs_links.remove_link` / `cli_worker.remove_tree_no_follow` (tests of T-TOOL-1), Python 3.12.10 on Windows 11 | experiment | `test_link_inside_the_tree_is_removed_and_its_target_is_untouched` removes a junction inside `brain/<id>/` (`rmdir` of the entry) and the outside file survives; on POSIX the same test uses a symlink (`unlink`); not run on Linux here, CI covers it | experiment (Windows), source-verified (POSIX) |
| SQLite side-file names | sqlite.org/tempfiles.html (`-journal`, `-wal`, `-shm` appended to the database file name) | summary | the three suffixes; the exact files agy creates were not listed (real store off limits) | documented, layout of agy assumed from the registry note |
| Antigravity store layout | registry note in the brief (`brain/<id>/`, `conversations/<id>.db`, `presence/<id>.lock` under `~/.gemini/antigravity-cli`); `scripts/agy-runner/agy-job.ps1:39` confirms `%USERPROFILE%\.gemini\antigravity-cli` | file read | layout not verified against the real store (not allowed) | assumption |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Store root outside the project | `agy_purge.store_root()` (one function; tests replace it); no option, no variable | root and `brain`, `conversations`, `presence` refused when a link or not a directory | n/a (user home, like the Claude store) | override: every test replaces `store_root`; refusal: `test_store_root_and_the_three_folders_must_not_be_links` | `~/.gemini/antigravity-cli`: artifact-bound |
| Folder names `brain`, `conversations`, `presence`, suffix `.db`, `.lock` | constants `STORE_FOLDERS` and in `build_plan` | exact names only | n/a | refusal: `test_artifact_of_the_wrong_type_is_refused` | artifact-bound |
| SQLite suffixes `-wal -shm -journal` | `SQLITE_SIDE_SUFFIXES` | n/a | n/a | `test_delete_removes_exactly_the_conversation` (all four files) | protocol-bound |
| Conversation ID | argv | canonical lowercase UUID | n/a | `test_non_canonical_conversation_ids_are_refused` (15 forms) and the property test | protocol-bound |
| Job ID | argv | `^[A-Za-z0-9._-]{1,64}$`, not dots only, exact result name | n/a | `test_bad_or_unknown_job_ids_are_refused`, `test_dot_only_job_ids...`, `test_job_id_must_match...in_case` | protocol-bound (pattern of the agy scripts) |
| Result and ledger locations | `RESULTS_REL`, `LEDGER_REL` under the project root (`main(root=...)` only in Python, not on the command line) | links in `.tmp`, `agy-work`, `_results` refused | n/a | `test_result_folder_that_is_a_link_is_refused`; ledger path in `test_record_appends...` | artifact-bound |
| Worker marker | `WORKER_ENV_FLAG` (same as the hooks) | `== "1"` refuses | n/a | `test_worker_session_is_refused`, `test_worker_marker_of_the_real_environment_is_read` | safety-bound |
| Deletion consent | `--delete` flag | absent = dry run | n/a | `test_dry_run_is_the_default_and_deletes_nothing` | safety-bound |
| Exit codes 0-3 | `EXIT_*` | n/a | n/a | asserted in all tests | protocol-bound |
| Timeouts, retries, devices, models, thresholds | none introduced | n/a | n/a | n/a | n/a |

## Handoff

- **Current status:** implemented and self-reviewed; not committed (PM commits).
- **What was already done:** module, 61 tests, 2 guard cases, 11 mutants all killed, two `.ps1` hooks, README section, ORCHESTRATION sec. 4 step 3 and sec. 13.
- **What the next agent must do:** review; then the PM runs `agy_purge.py purge` (dry run, then `--delete`) with the logged job IDs; older jobs have a result file but no ledger line (the tool does not need one).
- **What must not be repeated:** do not loosen `tool_guard`; do not list the real store; do not add a prefix or glob form of the ID.

## Round 1

### Class sweep (written before any code change; lines are of `82a7c72`)

Classes: (a) path from the environment or an unchecked ancestor; (b) check on a path, then an operation on the same path string; (c) a file under `.tmp/` opened for writing by path; (d) an `OSError` mapped to "absent".

| Site | Class | Fix |
|---|---|---|
| `agy_purge.py:77` `store_root` = `Path.home()` (env `HOME`/`USERPROFILE`), `.gemini` never inspected | a | account home from the OS account record (`pwd` / `SHGetKnownFolderPath`), chain opened from it with every component no-follow |
| `agy_purge.py:91-107` `kind_of` (check) and its users at `116`, `131`, `182`, `192`, `198`, `214` (operation later on the path string) | b | replaced by `anchored_fs.Dir.kind(name)` on a held directory |
| `agy_purge.py:99-103` `kind_of` maps `MISSING_ERRNOS` (ELOOP, EBADF, ENOTDIR) and winerror 21/123/1921 to "absent" | d | `anchored_fs`: only `ENOENT` is absent, every other error is `Unsafe` with the path |
| `agy_purge.py:120-125` `os.scandir(results)`, `134-135` `read_text` after `131` kind check | b | results folder held by handle; `Dir.read_file` opens no-follow and checks identity |
| `agy_purge.py:161-175` `count_tree` (scandir + `kind_of` per path, recursion by path) | b | `Dir.count_entries` through held directories |
| `agy_purge.py:206-226` `delete_plan` (`kind_of` then `remove_tree_no_follow(path)`, `unlink(path)`) | b | `Dir.remove_tree` / `Dir.unlink` relative to held directories (descriptor on POSIX, handle without delete-share on Windows) |
| `agy_purge.py:236-240` `append_ledger`: `mkdir(parents)` + `open("a")` by path, shared file, no link check | b, c | one exclusive-create file per event below a held chain `.tmp`, `pm-state`, `agy-ledger` (no links) |
| `agy_purge.py:133-139` `.done` read error labelled with the `.json` path | diagnostics (F7) | each file read in its own boundary |
| `cli_worker.py:1042-1068` `remove_tree_no_follow`, `1084-1144` `purge_transcript`; `codex_backend.py:1294-1329` `session_files`, `purge_session` (`unlink(path)`) | b (reported, not fixed: out of scope) | next task can reuse `anchored_fs` |
| `fs_links.py:28-29` `MISSING_*` used as "absent" by callers that delete | d (reported, not fixed) | deletion callers need their own policy |

### Findings table (fix round 1)

| Finding | Where fixed | Test |
|---|---|---|
| F1 store identity | `anchored_fs.os_account_home` (`pwd.getpwuid` / `SHGetKnownFolderPath`), `agy_purge.account_home`, chain `home > .gemini > antigravity-cli > folder` opened no-follow (`open_chain`) | `test_environment_variables_do_not_move_the_store`, `test_home_function_reads_the_account_record_not_the_environment`, `test_account_home_does_not_follow_the_environment`, `test_store_ancestors_and_folders_must_not_be_links[.gemini]` |
| F2 swaps | new `anchored_fs.py` (`Dir`: held descriptor / handle, `remove_tree`, `count_entries`, `read_file`), `agy_purge.build_plan` and `delete_plan` use it | `test_parent_swapped_after_the_plan_never_reaches_the_victim`, `test_parent_swapped_before_it_is_opened_is_refused`, `test_leaf_swapped_after_the_last_check_is_never_followed`, `test_tree_entry_swapped_during_the_plan_is_refused`, `test_an_entry_that_changed_after_planning_is_not_removed`, `test_windows_held_chain_cannot_be_renamed_or_replaced`, `test_remove_tree_*`, `test_count_entries_never_enters_a_link_and_refuses_a_swap` (POSIX twin `test_posix_held_descriptor_keeps_the_original_after_a_swap`: proven by next CI run) |
| F3 ledger links | `agy_purge.write_event` (chain `.tmp > pm-state > agy-ledger` no-follow, exclusive create) | `test_ledger_folders_that_are_links_are_refused_and_nothing_is_written_outside[pm-state, agy-ledger]`, `test_tmp_that_is_a_link_is_refused_for_the_ledger`, `test_event_file_that_is_a_link_is_refused`, `test_purge_whose_ledger_cannot_be_written_...`, bounds: `test_record_refuses_unbounded_or_malformed_fields`, `test_record_bounds_what_a_result_may_put_in_an_event`, `test_property_record_writes_only_bounded_valid_events` |
| F5 ledger concurrency | one exclusive-create file per event (no shared file, no lock) | `test_many_processes_recording_at_once_leave_one_valid_file_per_event` (6 processes x 12 events of 40 sizes; same test on Linux in CI) |
| F4 absence | `anchored_fs.Dir.kind`: only `ENOENT` is absent | `test_inspection_errors_other_than_missing_are_a_refusal_with_the_path[ELOOP, EBADF, ENOTDIR, EACCES, EIO, EINVAL]`, `test_a_true_enoent_is_absent_for_that_artifact_only`, `test_only_a_true_missing_entry_is_absent`, `test_denied_listing_...`, `test_denied_inspection_...` |
| F6 record needs `.done` | `agy_purge.record` (`read_done` first; `result_unreadable` event) | `test_record_of_a_job_that_never_ran_is_refused` (replaces the ghost-succeeds test), `..._without_done_marker_is_refused`, `test_unreadable_result_of_a_finished_job_gets_its_own_event` |
| F7 `.done` path | `read_member` reads each file in its own boundary and the message names the file | `test_done_read_error_names_the_done_file` (full path asserted) |
| F8 ps1 exit code | new `agy-record.ps1` (`Record-AgyJob`: restores `$LASTEXITCODE`, catches, one `Write-Warning`), `exit 0` or the job code on every path of both scripts | hand run (below); no PowerShell harness exists in the repository |
| result file link (M3) | `anchored_fs.Dir.read_file` | `test_result_file_that_is_a_directory_link_is_refused`, `test_result_file_that_is_a_file_symlink_is_refused` (skipped here: no symlink privilege; runs in CI), `test_read_file_refuses_a_link_a_swap_and_an_oversized_file` |
| partial absence reported | `build_plan` returns absent paths, printed as `absent <path>` | `test_absent_artifacts_are_reported_one_by_one` |
| docs | README section, ORCHESTRATION section 4 step 3 and section 13 | n/a |

### Design of the anchored removal and what it guarantees

- **POSIX (not run here, proven by next CI run):** descriptors, `O_NOFOLLOW | O_DIRECTORY` relative to the parent descriptor, `os.stat/unlink/rmdir/mkdir` with `dir_fd`, `os.listdir(fd)`, `fstat` identity against the entry chosen, identity re-checked before the `rmdir` of an emptied directory. `require_platform()` refuses when the `os.supports_*` sets lack these functions.
- **Windows (run here):** each directory from the account home (or the project root) down is a handle from `CreateFileW(FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS)` asking `FILE_LIST_DIRECTORY`, sharing read and write only. Verified by handle: a directory, no reparse point (any kind), final path = parent's final path + name. Held directories and ancestors cannot be renamed or deleted (experiment: winerror 32 and 5). A leaf not yet held can be swapped before its open; the open then refuses it. Operations name an entry inside a held directory and never follow a final link.
- **Guaranteed:** only the three artifacts of the recorded conversation are removed; a link entry is removed as an entry; a swap at any moment gives a refusal or a recorded failure, never a removal outside the bound store. **Not guaranteed / residual:** the account home itself is trusted (from the OS record); a process that can write `.tmp/agy-work/_results/` can make the tool remove that one conversation; the worker marker is an environment variable. On Windows an entry between the final `kind` look and the `DeleteFileW` of a plain file can be replaced by another entry of the same folder; the call removes that entry (never follows it). Where handles or descriptors cannot be opened (a share, a file system without them) the tool refuses.

### Research evidence (round 1)

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Account home independent of the environment, Windows | `.tmp/tool2/exp1.py` run in an isolated child with `USERPROFILE`, `HOME` set to a fake folder; learn.microsoft.com `SHGetKnownFolderPath`, `FOLDERID_Profile` | experiment + summary | `Path.home()` followed the variables (True); `SHGetKnownFolderPath(FOLDERID_Profile)` did not (False) and returned an existing directory | experiment |
| Account home, POSIX | docs.python.org/3/library/pwd.html (`pwd.getpwuid(os.getuid()).pw_dir` reads the account database) | summary | independent of `$HOME`; not run here | documented (run by next CI) |
| Open a directory without following a reparse point, and what sharing prevents (Windows) | `CreateFileW` docs (`FILE_FLAG_OPEN_REPARSE_POINT`, `FILE_FLAG_BACKUP_SEMANTICS`, share modes); `.tmp/tool2/exp1.py` | summary + experiment | with `FILE_LIST_DIRECTORY` and no `FILE_SHARE_DELETE`, `os.rename` of the held directory and of its parent failed (winerror 32, 5) and `rmdir` was blocked; an attribute-only handle (`FILE_READ_ATTRIBUTES`) did NOT block the rename, so the access mask matters | experiment |
| Descriptor-relative removal (POSIX) | docs.python.org/3/library/os.html (`os.supports_dir_fd`, `os.supports_fd`, `O_NOFOLLOW`, `O_DIRECTORY`, `dir_fd`) | summary | the functions the module needs; the module checks the sets at run time and refuses otherwise | documented; not run here |
| Exclusive creation | docs.python.org (`os.open` `O_CREAT | O_EXCL`; `O_NOFOLLOW`) and the tests | summary + experiment | create fails when the name exists, a directory junction included (Windows answers `PermissionError`, mapped to `FileExistsError` by `lexists`) | experiment (Windows), documented (POSIX) |
| Concurrent mkdir of the ledger chain | the failing first concurrency run (a recorder exited 3) | experiment | `os.mkdir` of an existing folder raises `FileExistsError`; `open_chain` now tolerates it and still verifies the folder | experiment |

### Configuration audit (corrections and additions, round 1)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Account home / store root (replaces the round-0 row that claimed no environment redirection) | `anchored_fs.os_account_home()` via `agy_purge.account_home()`; no option, no variable | OS account record; every component below it opened no-follow | n/a | override: `world` replaces `os_account_home`; refusal: `test_environment_variables_do_not_move_the_store`, `test_store_ancestors_and_folders_must_not_be_links` | `.gemini/antigravity-cli` artifact-bound |
| Ledger location and format | `LEDGER_PARTS` under the project root; `new_event_name` | links refused, exclusive create | n/a | override: `test_event_file_that_is_a_link_is_refused` (name replaced); refusal: link tests above | artifact-bound |
| Ledger field bounds: job and workspace 1-64 `[A-Za-z0-9._-]`; start 10-40 chars `[0-9T:.+Z-]`; status 1-32 `[A-Za-z0-9_.-]` else `INVALID`; `.done` code 1-9 digits; result file at most 16 MiB | `JOB_ID`, `WORKSPACE`, `STARTED`, `STATUS`, `DONE_CODE`, `MAX_RECORD_BYTES` | fullmatch, refused or `INVALID` | n/a | `test_record_refuses_unbounded_or_malformed_fields`, `test_record_bounds_what_a_result_may_put_in_an_event`, `test_read_file_refuses_a_link_a_swap_and_an_oversized_file` | protocol-bound (patterns of the agy scripts) and bound (limits keep one event below 1 KiB; stated, not a deployment choice) |
| Absence policy | `anchored_fs.Dir.kind` | only `ENOENT` is absent | n/a | `test_a_true_enoent_is_absent_for_that_artifact_only`; refusal: the six-errno test | safety-bound |
| Windows handle access/share masks, reparse and attribute constants | `_ACCESS`, `_SHARE`, `_OPEN_REPARSE`, `_BACKUP`, `_REPARSE_ATTR`, `_DIRECTORY_ATTR` | fixed Win32 values | n/a | mutant F2-b (share delete) killed; `test_windows_held_chain_cannot_be_renamed_or_replaced` | artifact-bound (Win32 documented values) |
| Scheduling hook `anchored_fs.checkpoint` | none (does nothing in production) | n/a | n/a | the F2 tests replace it | test-only seam |

### Mutants (round 1, on a scratch copy `.tmp/tool2/mut`, removed after; script `.tmp/tool2/mutate2.py`)

10 mutants, all killed: F1-a account home read from `HOME`/`USERPROFILE` (killed by the two environment tests); F1-b `.gemini` not inspected (store opened from `.gemini`; killed); F2-a leaf reparse refusal dropped and links classed as directories (killed); F2-b held handles share delete (killed); F2-c entry kind not re-checked before removal (killed); F3-a event file not exclusive (`O_TRUNC` instead of `O_EXCL`; killed); F3-b workspace not validated (killed); F4 every inspection error read as absent (killed); F6 `.done` not required (killed); result-file-link read accepts a link (killed via the message assertion). Not run: POSIX-only mutants (no Linux host here). Equivalent-by-design note: dropping only one of the two link barriers (kind check or reparse refusal at open) survives by construction, since the other still refuses; F2-a drops both.

### Checks run

- `ruff format --check` (four changed Python files): `4 files already formatted`; `ruff check`: `All checks passed!` (with `tools/agent-workflow/ruff.toml`).
- pytest through `test_slot.py`, `-n 2`: `test_anchored_fs.py`, `test_agy_purge.py`, `test_tool_guard.py`, `test_agy_lib.py`: `685 passed, 3 skipped` (skips: POSIX twin on Windows; two file-symlink tests, no symlink privilege here).
- PowerShell by hand (`.tmp/tool2/handtest.ps1`, `powershell -File`, `$ErrorActionPreference='Stop'`, the real helper with the real recorder): failed record after an ok job: warning printed, `LASTEXITCODE` 0, process exit 0; failed record after a failed job (exit 5): warning, exit 5; missing interpreter: warning, exit 0; success: event file written (checked, then removed). `not_run`: the two real scripts end to end (they need `agy`, a workspace and a provider call); `test_agy_lib.py` passed.
- `not_run`: any Linux or Python 3.11 run (POSIX descriptor code, symlink-file tests: proven by next CI run), the full suite (worktree rule), the real home and store.

### Noticed, not done

- Same class in `cli_worker.py` (`remove_tree_no_follow`, `purge_transcript`: `unlink(path)` after `is_link(path)`, `glob`/`resolve` on the projects folder) and `codex_backend.py` (`session_files`, `purge_session`): path-based check then operation. `anchored_fs` is written to be reused for the next task; `fs_links.MISSING_*` includes ELOOP/EBADF, wrong for any deletion caller.
- Pre-existing `ruff check` I001 in `hooks/tool_monitor.py:28` (not touched).
- `invoke-job.ps1` (out of scope) still writes no ledger line itself; `gemini-launch.ps1` records after it.
