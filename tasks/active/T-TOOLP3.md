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

## Worker completion

- [x] Changes: shared slot directory for every limiter copy, built-in one-directory Codex grant, five P3s fixed, README and tests updated
- [x] Checks: 1386 passed 4 skipped on the changed-module test set, ruff and format clean, mypy no new error, 8 of 8 mutants killed; not_run: live Codex sandbox taking the slot
- [x] Cleanup: scratch under `.tmp/toolp3/` and `.tmp/b` removed at the end, no process left
- [x] Remaining: PM live check of a real Codex worker taking the slot; PM commits

## Handoff labels

- **Current status:** code, tests and README done in the worktree `toolp3`; not committed.
- **What was already done:** all of the above.
- **What the next agent must do:** the PM reviews, commits, and runs the live Codex slot check after retiring and restarting Codex workers.
- **What must not be repeated:** the 8 mutants, the path map and the pointer-resolution check.
