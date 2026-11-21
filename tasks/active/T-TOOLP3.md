# T-TOOLP3: one project-wide test slot for every runner, and the five T-CDXHOOK P3s

- **Role:** implementer (Claude Code, Sonnet 5.5), worktree `toolp3` from main `720484d`. R-008; decisions 60, 403, 329 (lite lane).
- **Goal / done check:** every copy of `test_slot.py` uses the main checkout's slot directory; a Codex worker can write exactly that directory; five P3s closed. Done: the test sets below pass, each new test fails on main (mutants).
- **Scope:** `tools/agent-workflow/` limiter, Codex backend, hook and probe, their tests, README, this file. **Out:** `src/`, `configs/`, live `.tmp/pm-state/` contents, Claude-side `tool_guard`/`process_guard` messages.

## Step 0 (lite lane, plan approved)

1. **Failure modes:** a worktree copy keeps a private lock (limit 2 vs the canonical 1); the Codex sandbox cannot write the canonical directory (errno 13); resolving the main checkout inside a sandbox that cannot read the main `.git`; widening the grant beyond one directory; a refusal text quoting a command or value; `settings_drift.py` parses `test_slot.py` source (docstring `(N normally`, `except (OSError, ValueError): return N`): both kept.
2. **Questions (none blocking):** built-in grant versus a config entry. Proposed and done: built in, because the PM's local profile copies cannot be edited here and a missing entry would silently leave the bug open; a listed entry is merged.
3. **Plan:** (1) map the start paths, (2) limiter fix, (3) sandbox grant, (4) five P3s, (5) tests, mutants, README, pre-mortem.

## Limiter start paths (before the change) and the writable-root definition

| Start path | Resolved directory | Where |
|---|---|---|
| Canonical script `<main>/tools/agent-workflow/test_slot.py` | `<main>/.tmp/pm-state/test-slots` | `test_slot.py:27-28` (`ROOT = parents[2]`), `max` read at `:36-41` (fallback 2) |
| Worktree copy (what a Claude or Codex worker named by a relative `tools/agent-workflow/test_slot.py` runs) | `<worktree>/.tmp/pm-state/test-slots`: private lock, `max` absent, limit 2 | same lines |
| Codex sandbox, canonical script | the right directory, but `mkdir`/lock create fails (errno 13): the profile grants only `:workspace` (the worktree cwd) plus `cx["write"]` | `codex_backend.py` `filesystem_table` (`:753`), grants from `resolve_worker` (`:619`), config `codex_profiles.json:9` `"extra_write_paths": []` |
| Claude worker | no path resolved by the guard: `tool_guard` only requires a `pytest_slot.launchers` name (`guard_config.json:54-56`, `tool_guard.py:1021-1040`) and runs whichever copy the command names | |

The Codex sandbox writable roots are defined in `codex_backend.py`: `write_paths` (validate and resolve grants, `:485`), `filesystem_table` (emits `"<path>"="write"` inside `permissions.<profile>.filesystem`, extends `:workspace`), `check_override` (admits only denies and stored write grants). `codex_hooks.py:211-224` refuses a hook file inside any write area (the slot directory overlaps none).

## Fix

- `test_slot.py`: `main_checkout()` reads only the checkout's own `.git` (directory: itself; file `gitdir: <main>/.git/worktrees/<name>`: the main checkout, equal to `git rev-parse --git-common-dir`'s parent), so it works in a sandbox that cannot read the main repository; `slots_dir()` is used by `_limit`, `_acquire` and `main`; unresolvable: exit 2 with a fixed text and no private lock. `SLOTS` stays as a test seam (None by default).
- `codex_backend.py`: `slot_grant(root)` (link-checked, created) is always added to the grants; `SLOT_PARTS` equals `test_slot.SLOTS_PARTS` (tested). The grant is the one directory; sibling names and the rest of `.tmp/pm-state/` stay unwritable (tested against the emitted table and the sandbox rule).
- P3 (1) `codex_hook_probe.post_model_request` reads the launch receipts and requires one per event in order (`context`, `model_request` per compaction kind with kind/status/count/attempt, `hook_failure` for the control). (2) `codex_guard.PROCESS_RULES` / `process_rule`: denial `...process guard: rule <fixed id>`. (3) `observe`: `error` str or null, `token_usage` dict or null, `input_tokens` a non-negative int (required when completed, checked when present otherwise). (4) `UINT32_MAX` bound on `attempt_number`. (5) comments reworded (`codex_guard.py` observe, `codex_hooks.py` custody error).

## Configuration impact

Tooling only; no `src/` or `configs/` change. Changed tooling settings: none added to a profile. The test-slot directory is `artifact-bound` (the limiter's lock location, `SLOT_PARTS`); `UINT32_MAX` is `protocol-bound` (N205 uint32). A profile may still list `runtime.extra_write_paths`; the slot grant is merged, not doubled.

### Configuration audit

| Value | Class | Validated config | Example profile | Non-default override test | Refusal test |
|---|---|---|---|---|---|
| slot directory (`SLOT_PARTS`, `SLOTS_PARTS`) | artifact-bound | `slot_grant`: link refused, creation error refused | n/a (fixed location, no user choice) | `test_extra_write_paths_grant_only_the_configured_limiter_folder` (listed entry merged) | `test_the_slot_grant_equals_the_limiters_own_directory_and_is_refused_through_a_link` |
| slot limit (`max`, 1-8, else 2) | unchanged | unchanged | `.tmp/pm-state/test-slots/max` | `test_a_worktree_copy_and_the_canonical_script_share...` (max 1 seen by both copies) | unchanged |
| main checkout resolution | safety-bound | `main_checkout` | n/a | relative gitdir test | `test_an_unresolvable_main_checkout_is_refused...`, `..._missing_main_repository_is_refused`, Hypothesis pointer-text property |
| `UINT32_MAX` | protocol-bound | `model_request_fields` | n/a | `test_attempt_number_is_bounded_to_uint32` (2^32-1 accepted) | same test (2^32, 10^60, -1 refused) |
| process rule ids | fixed | `PROCESS_RULES` | n/a | 4 rule cases + template table test | `unclassified` for an unknown text; marker never echoed |
| `error` / `token_usage` types | protocol-bound | `observe` | n/a | `test_schema_valid_error_and_token_usage_are_still_admitted` | `test_wrong_type_error_or_token_usage_is_refused_with_a_fixed_text` (0.169.0 and 0.171.0) |

## Steps

- Mapped the paths and the grant code; read N205, the review and the tests. Next: limiter.
- Limiter, grant, P3 code and tests written; 5 existing tests updated (they called `check_argv` without the grant that every worker now carries; `cx["write"] == []` became the slot directory). Ran the sets; ruff, format, mypy; mutants; README.

## Checks (actual)

- Test set, once, through the canonical limiter (`-n 2`, `--basetemp .tmp/b`): `tools/agent-workflow/tests/` `test_test_slot`, `test_cli_worker_codex`, `test_codex_hook_probe`, `test_codex_hooks`, `test_fs_links`, `test_guard_config`, `test_tool_guard`: **1386 passed, 4 skipped** after the test updates. (The first run showed 13 failures from the 5 outdated tests above, one `test_tool_guard::test_pm_pushing_alias_is_blocked` failure that did not recur in the second run and was not investigated, and 4 collection errors from mixing `tools/ci/tests` into one invocation: two `conftest.py` files clash.) `tools/ci/tests/test_workflow_and_assert.py`: 15 passed (separate run; it waited for the one slot). Rerun of `test_test_slot`, `test_codex_hooks`, `test_codex_hook_probe`, `test_tool_guard` after the README edit: 813 passed. `settings_drift.py`: 0 drifts (live settings `not_run`: no `.claude/settings.local.json` in the worktree).
- Real resolution: `python -B -I .tmp/toolp3/resolve_real.py tools/agent-workflow/test_slot.py` in this worktree printed `ROOT` = the worktree and `slots_dir()` = `D:\Project_github\image-curation-pipeline\.tmp\pm-state\test-slots` (the canonical directory).
- `ruff check tools/agent-workflow`: All checks passed. `ruff format --check tools/agent-workflow`: 94 files already formatted (after `ruff format` of my 6 files; main was clean).
- mypy `--platform win32` on the 5 changed sources: 1 error, `process_guard.py:1171 no-any-return` (not changed here). `--platform linux`: that error plus 5 `test_slot.py` `windll` attr-defined errors on the old `ctypes.windll` lines (pre-existing, Windows-only calls). No error on a changed line.
- Mutants (scratch copy of `tools/agent-workflow`, 3 MB, removed after): M1 private lock, M2 no grant, M3 whole `pm-state` granted, M4 no uint32 bound, M5 token_usage unchecked, M6 error unchecked, M7 one text for every rule, M8 probe skips receipt check: **all 8 killed** (each "1 failed"; the extra "1 error" is the session teardown fixture needing `tests/protected_names.py`, which the scratch copy lacks, and occurs unmutated too).

## Pre-mortem (high-risk: sandbox permissions)

- **The grant lets a Codex worker rewrite `max` or create fake lock files** in the one directory. Accepted: a directory is the smallest grant the sandbox expresses, and a worker can already hold a slot by design. It cannot reach `cli-workers.json`, the ledger, hook policy or inbox (tested). Residual: a worker could set `max` to 8 or delete a lock; a PM-owned `max` check is not added.
- **The grant sits inside the project root but outside the worktree cwd.** `write_paths` still refuses links, deny overlap and venv overlap; `trusted_paths` shows no overlap with hook files (suite green).
- **Resolution relies on the worktree `.git` pointer shape** (`<main>/.git/worktrees/<name>`). A separate-git-dir or submodule layout is refused with exit 2, never guessed. Not run: the real Codex sandbox on a worktree (no live Codex call allowed); the grant and the table are tested, an actual slot taken from a sandbox is `not_run` (PM live check: start a codex-dev worker, run `test_slot.py -- python -c pass` from its worktree).
- **Old stored workers lack the grant** until retired and restarted (README says so).
- **A refused `mkdir` of the slot directory** at worker start (`slot_grant`) refuses the start with the exception class only.
- **Windows path forms:** `slot_grant` returns `.tmp/pm-state/test-slots`; `_write_relative` normalises; `check_override` compares the resolved absolute path as before.

## Noticed, not done

- `read_receipts` ignores a receipt line of an unknown `type` (review nit, pre-existing).
- The probe's `finally` skips `policy.unlink()` if the receipt unlink raises (review nit).
- `test_pm_pushing_alias_is_blocked` failed once in the first run only.
- The Claude-side guard does not check which copy of `test_slot.py` is named; harmless now that every copy shares the directory.

## Fix round 1 (QA FEEDBACK, review `T-TOOLP3.review-opus.md`, verdict FAIL; base commit `478048d`)

**Step 0 (lite lane, continued without stopping).** Unknowns: the real Codex sandbox (no live call); whether its elevated token can open the PM's processes (assumption). Plan: (1) fail-safe `_alive` (access denied / EPERM / unknown = alive) and list every stale-lock site, (2) `main_checkout`: refuse a linked `.git`, verify git's back-pointer, check the project marker, (3) `locks/` subfolder: Codex grant only that, `max` read from the parent; legacy flat locks still count while alive, (4) README, `codex_guard` comment, N205 `TokenUsage` types, (5) tests that fail on `478048d`, mutants, lint, pre-mortem.

**Stale-lock / removal sites in `test_slot.py` (at `478048d`):** `_alive` Windows branch `:100-102` (NULL handle = dead, any error) and `:104-106` (a failed `GetExitCodeProcess` leaves 0 = dead); POSIX branch `:107-111` (any `OSError`, including `EPERM`, = dead); `_acquire` `:147-151` (the only stale unlink; an unparseable owner already `continue`s, which is safe); `main` `finally` `:~190` unlinks only the caller's own lock. No other file removes a lock (`git grep` of `slot-`, `.lock` in `tools/agent-workflow`).
**Ways a `.git` can point the limiter elsewhere:** a directory (own checkout is main); a `gitdir:` file (absolute, relative, MSYS-style, any text); a symlink or junction `.git` (follows the link); a fabricated `<repo>/.git/worktrees/<name>` without the back-pointer; the script reached through a linked path (`Path(__file__).resolve()` follows it, accepted: the real location decides).
**TokenUsage (N205):** fetched with WebFetch (a summarising tool, so "quoted via a summariser, not byte-compared") from the `rust-v0.169.0` and `rust-v0.171.0` raw schema URLs: `input_tokens`, `cached_input_tokens`, `output_tokens`, `reasoning_output_tokens`, `total_tokens` required `integer` `int64` (no `minimum`), `cache_write_input_tokens` optional int64 default 0; `error` is `NullableString`; `token_usage` is `TokenUsage` or null. Identical at both tags.

**Fixes and tests (each test fails on `478048d`):**
- F1: `_alive` treats only "no such process" (Windows error 87, POSIX `ProcessLookupError`) as dead; access denied, EPERM, an unqueryable handle and unknown errors count as alive. Tests: `test_windows_liveness_treats_denied_and_unknown_as_alive` (labelled `Kernel32Double`), `test_a_process_this_user_cannot_open_is_alive_on_real_windows`, `test_posix_liveness_only_a_missing_process_is_dead`, `test_a_live_lock_the_checker_cannot_query_is_never_deleted`. A freed slot is retaken at once (no sleep after a reclaim).
- F2: `main_checkout` compares git's back-pointer `<gitdir>/gitdir` with this checkout's resolved `.git`, then `slots_dir` requires `.agents/project.json` in the resolved main. Tests: `test_the_git_back_pointer_must_name_this_checkout` (missing, elsewhere, unrelated repository), `test_the_resolved_main_checkout_must_be_this_project`.
- F3: a `.git` symlink or reparse point is refused before anything else. Test: `test_a_linked_dot_git_is_refused_not_taken_for_a_main_checkout` (worktree and main).
- F4: locks live in `test-slots/locks/` (`LOCKS_PARTS` equals `codex_backend.LOCK_PARTS`, the single Codex write grant); `max` stays in the unwritable parent. Tests: `test_a_codex_sandbox_that_cannot_write_the_parent_still_takes_a_slot`, `test_every_codex_worker_may_write_exactly_the_lock_directory_of_pm_state`, `test_the_slot_grant_equals_the_limiters_own_directory_and_is_refused_through_a_link`. Migration: a flat `test-slots/slot-N.lock` still counts while its owner is alive (`test_a_live_lock_of_the_older_flat_layout_still_counts_until_it_ends`); a runner still on the OLD script cannot see `locks/` and must finish or be restarted (README states it).
- F5: README limits (decision 403: one pytest per project, `-n` at most 2, script default 2 when `max` is missing) and the `input_tokens` rule corrected; `codex_guard.py` comment no longer over-cites N205; N205 gained the `TokenUsage` types (labelled not byte-compared).
- Gemini P3: pointer files read with `utf-8-sig`. Test: `test_a_bom_in_the_git_pointer_files_is_ignored`.

**Checks (actual):** canonical limiter, `-n 2`, `--basetemp .tmp/b`: the 7 changed-module files (test_test_slot, test_cli_worker_codex, test_codex_hook_probe, test_codex_hooks, test_fs_links, test_guard_config, test_tool_guard) 1407 passed, 3 skipped; `tools/ci/tests/test_workflow_and_assert.py` 15 passed. ruff check and `ruff format --check` clean. mypy win32: 1 pre-existing error (`process_guard.py:1171`); linux: the same plus 4 platform-only attr-defined errors in `test_slot.py` (`WinDLL`, `get_last_error`, `windll` x2; `windll` already existed). `settings_drift.py`: 0 drifts (live settings file absent in the worktree, `not_run`).
**Mutants (7 of 7 killed, scratch copy; baseline 41 passed plus one unrelated fixture error from the copy layout):** denied counted as dead; back-pointer check removed; link check removed; `utf-8-sig` to `utf-8` (the BOM line); reclaim retake removed; legacy count removed; Codex grant widened to `test-slots`.
**Pre-mortem:** (1) a worktree copy now reads the main `.git/worktrees/<name>/gitdir`; a Codex sandbox without read access fails closed with exit 2, so Codex should use the canonical script (untested live). (2) A fake lock file inside `locks/` is an accepted risk of the single write grant. (3) Old-script runners ignore `locks/` until restarted. (4) A separate-git-dir or submodule layout is refused. (5) A BOM is now accepted, superseding round 0's "BOM refused" note.
**Progress:** code, tests and docs done; scratch removed at the end.

## Worker completion

- [x] Changes: shared slot directory for every limiter copy, built-in one-directory Codex grant, five P3s fixed, README and tests updated
- [x] Checks: round 1: 1407 passed 3 skipped on the changed-module test set, ruff and format clean, mypy no new error on win32, 7 of 7 round-1 mutants killed; not_run: live Codex sandbox taking the slot
- [x] Cleanup: scratch under `.tmp/toolp3/` and `.tmp/b` removed at the end, no process left
- [x] Remaining: PM live check of a real Codex worker taking the slot; PM commits

## Handoff labels

- **Current status:** code, tests and README done in the worktree `toolp3`; not committed.
- **What was already done:** all of the above.
- **What the next agent must do:** the PM reviews, commits, and runs the live Codex slot check after retiring and restarting Codex workers.
- **What must not be repeated:** the 8 mutants, the path map and the pointer-resolution check.
