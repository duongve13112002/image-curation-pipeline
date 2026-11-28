# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** Implement decision 593 and option C1 for agy (R-034, R-040; decisions 443, 582, 588, 589, 590, 593).
- **Done check:** Profile validation, worker and probe deny rows, per-turn ACL restoration and verification, and the requested tests and mutation checks pass, with limitations reported.
- **Scope:** agy profile and backend, relevant tests, and this task file; write only in this worktree.
- **Out of scope:** agy turns, cli_worker start/send, ACL changes outside owned scratch, Git writes, GPU, VLM, network, paid calls, and secrets access.
- **Output:** Short English report; details and audit in this file.
- **Step budget:** About 60 tool calls for build.
- **Run limit:** Build target 2026-11-28 23:30; each test run under 10 minutes; slot wait up to 30 minutes.
- **Trivial:** no.

## Step 0 (before any edit)

### Unknowns and failure modes

- The exact loader, probe and turn paths, enablement condition and Codex ACL lifecycle require source verification; a missed exit path could leave a grant behind.
- `icacls` save/restore scope, inherited and explicit ACE handling, path encoding and exact comparison need verification on this Windows build; a naive SID removal can remove existing ACEs.
- Profile-prefix expansion must refuse unresolved or malformed entries without reading protected locations; deny-row syntax and path edge cases need tests. Other outside reads remain the measured C1 residual.
- Concurrent ACL changes and interrupted processes may prevent exact restoration; failures must be visible and the grant must never target outside the turn worktree.
- Existing digest pins, imports, platform behavior, test-slot availability and required mutation coverage may affect the finish check.

### Questions

1. **Plan approval:** May I proceed after review? Proposed answer: approve this plan; the explicit implementation command gate remains applicable if not already satisfied.

### Plan

1. Read the specified backend, profile, tests, Codex ACL path and local `icacls` help; record source and documented versus experimental evidence and identify the exact lifecycle boundary.
2. Add required validated profile values and render expanded protected paths for worker turns and probes; place the Windows worktree-only grant in a cleanup-protected lifecycle with exact snapshot restoration and verification, and a reported Linux no-op.
3. Add override/refusal, rendering and labelled ACL-double tests; exercise a harmless SID only in owned scratch on Windows. Run the specified importing, configuration, pin and mutation checks through the test slot.
4. Complete the row-by-row configuration audit, record commands, results and `not_run`, clean owned scratch and report the work and residual risks.

## Task brief

- **Task name:** T-AGYDENY.
- **Responsible role:** assigned developer.
- **Task difficulty and assigned model:** not specified in assignment.
- **Reasoning effort and reason:** not specified in assignment.
- **Preloaded skills:** config-audit.
- **Current status:** Step 0; awaiting PM response and applicable implementation authorization.
- **What was already done:** Read the task template, config-audit skill, status, lessons digest and agy profile; no runtime edits or tests.
- **Expected output:** See brief header and plan.
- **Constraints and security cautions:** Never access `.secrets/`; no live agy turn or ACL changes outside owned worktree scratch; do not use `agy-runner` or modify PM-owned files.
- **What must not be repeated:** Do not remove all ACEs for the capability SID or assume workspace-only sandbox access blocks outside reads.
- **Ignored evidence paths:** The two matrix records and ACL snapshots named in the assignment are read-only leads; verify before relying on them.

### Research required before code

Read `agy_backend.py` configuration loading, deny rows, session settings, turn and cleanup paths; `agy_profiles.json`; tests importing the backend; Codex test-step ACL handling; and this Windows build's `icacls` help for save, restore, grant and remove. Record exact documented and experimentally verified behavior separately and decide the lifecycle boundary before editing runtime code.

### Configuration impact

- **Protected paths:** new required agy profile list in `tools/agent-workflow/agy_profiles.json`, validated by `agy_backend.load_agy_config`; explicit user-profile prefix expansion and rejection of unresolvable entries; affects worker and probe deny settings. Paths outside the project are intentional deny targets, as explicitly requested; they are not writable output paths.
- **ACL capability SID and enablement:** required agy profile value for the SID and the existing command-test-grant enablement, subject to source verification; `agy_backend.load_agy_config` validates them. The grant applies only to the turn worktree and only while enabled; Windows restore and verification are mandatory; Linux is a reported no-op.
- **Lifecycle and scratch paths:** the turn worktree and owned snapshot location must be bounded and validated; timeout, failure and cleanup behavior must preserve existing configuration. Snapshot location and mechanism are to be established from the existing lifecycle and `icacls` research.
- **Other settings:** no intended change to models, providers, endpoints, devices, inference, resource budgets, concurrency, timeouts or Codex test-runner grant; verify during implementation. Every affected operational value needs an audit row, profile example, non-default effect test and refusal test where configurable.

## Steps

- Research: `icacls /?` on this Windows build documents `/save` and `/restore` for DACLs only, additive `/grant`, and `/remove` removing all SID occurrences; matrix results remain leads, not proof.
- Pre-mortem: a grant may survive if the grant command partially succeeds before raising; restore must run even on grant failure. A restore could drop original ACEs if it removes the SID or snapshots after granting; save first and never remove by SID. A replaced workspace or redirected snapshot could restore the wrong object or leave the grant; bind identity and fail loudly on mismatch. Interrupted host termination and concurrent external ACL edits remain risks.
- Experiment: `icacls .tmp/t-agydeny/acl-scratch /save .tmp/t-agydeny/before.acl` and grant of `*S-1-1-0:(OI)(CI)(M)` succeeded; `icacls .tmp/t-agydeny /restore .tmp/t-agydeny/before.acl` exited 1: `Not all privileges or groups referenced are assigned to the caller.` No retry after the privilege denial. Scratch and snapshot retained for PM recovery; exact restoration is unproven and ACL implementation is blocked.
- Implementation attempt: the PreToolUse hook rejected the patch to `tools/agent-workflow/agy_backend.py` and `agy_profiles.json` as protected hook/launcher files; no runtime patch applied. No retry or alternate write route.

### Build turn (Claude, 2026-11-28, decision 596)

- Design: (a) `agy.read_protected_paths` (`@user_profile/<plain parts>`; the user profile is `USERPROFILE` on Windows, `HOME` elsewhere, absolute and an existing folder, else refused; an entry equal to or above the root or workspace is refused) rendered by `read_deny_rows` for worker turns and probes. (b) `agy.command_acl_grant` (`null` or `{"capability_sid": <S-1-15-3-...>}`) applied by `grant_turn_acl` from `cli_worker._agy_turn` inside the launch `try` (only for a role with rendered command prefixes, only on a PM-managed worktree), restored by `restore_turn_acl` at the top of `finish_turn` (every outcome). Win32 DACL through ctypes (`GetNamedSecurityInfoW`/`SetNamedSecurityInfoW`, DACL only, never owner or SACL; WRITE_DAC suffices): the grant inserts one explicit `(A;OICI;0x1301bf;;;SID)` ACE after the explicit ACEs; the restore removes exactly one such ACE and compares the folder DACL SDDL to the before SDDL. Probes are not granted (their workspace is no managed worktree; decision 593 names the agy-dev worktree).
- Pre-mortem of the new code: (1) the grant call fails mid-propagation after the folder DACL was written: the before SDDL is recorded before the write, so the restore always runs and compares; (2) removal by SID drops agy's own `(S,X)` ACE: removal matches type, flags (exactly OI|CI, not inherited), mask and SID of the added ACE only, and a pre-existing identical ACE means no grant at all; (3) an exception between grant and launch, or a relinked workspace, skips or misdirects the restore: the grant sits inside the `try` whose `finally` calls `finish_turn`, and the restore checks the workspace identity first and fails loudly instead of touching a substitute. Residual: host killed mid-turn leaves the grant (recorded in `acl.json` of the turn state).
- Progress: backend, cli_worker, profile and `tests/test_agy_deny.py` written; scratch DACL experiment passed; all `test_agy_*.py` 931 passed, 6 skipped. Next: remaining importing tests, lint, mutants.
- Deviation (PM decision pending user review): a first draft refused the grant when `.secrets` exists at the workspace top; the builder test cycle requires a `.secrets` startup canary there (`startup canary missing`), so that refusal would block every builder turn. Dropped: the inherited grant reaches `.secrets` during the turn and the session's `read_file(<ws>/.secrets)` deny row is the read barrier (lead: TP-probe-20261128T202829 P1 with the grant; the attributable rerun is the PM's). Alternative rejected: an explicit deny ACE on `.secrets` (touches `.secrets`).
- Codex: the `CodexSandboxUsers` ACE is added by the Codex CLI itself (no repository code adds it; grep of the tree); the new code touches only ACEs of the configured capability SID, so both stay independent.

## Completion report (build turn, Claude)

- **Work completed:** (a) `agy.read_protected_paths` (validated, rendered by `read_deny_rows`, so worker turns and `agy_probe` both carry the rows); (b) `agy.command_acl_grant` with `WinDacl`, `grant_turn_acl` (called in `cli_worker._agy_turn` inside the launch `try`) and `restore_turn_acl` (first step of `finish_turn`), turn record `<state>/acl.json`; the policy digest now includes the grant and relativizes the user profile. Profile ships 16 user-profile entries and the measured SID.
- **Result and evidence:** real Windows scratch experiment and test `test_real_dacl_grant_and_restore_on_scratch`: the grant shows in `icacls` as `<SID>:(OI)(CI)(M)` next to a pre-existing `<SID>:(S,X)`, a child folder inherits it, and after the restore the folder and child SDDL equal the before SDDL with `(S,X)` kept (experiment; only WRITE_DAC used, no `/restore` privilege). Lifecycle via the labelled `FakeDacl` double, including a real `_agy_turn` through the fake agy with a launch that succeeds and one that raises.
- **Checks (all through `test_slot.py`, basetemp under `.tmp/agydeny-acl/`):** `test_agy_deny.py` 49 passed; all `tests/test_agy_*.py` 931 passed, 6 skipped; the other 19 files importing `agy_backend`/`cli_worker` 2242 passed, 6 skipped, 1 failed: `test_hook_robustness.py::test_note_saved_with_a_bom_still_injects_its_first_section` asserts `"old" not in` the session note, which lists the live repository's worktrees (`kwhold`); environment-dependent and unrelated to this change (no hook file changed). Mutants: 10/10 killed (mask, ACE match, compare, identity, pre-existing ACE, prefix gate, SID regex, workspace containment, deny rows, finish restore). `ruff check` on the 4 changed `.py` files: `All checks passed!`. `ruff format --check`: `test_agy_deny.py`, `cli_worker.py`, `test_cli_worker_agy.py` formatted; `agy_backend.py` "would be reformatted": the HEAD bytes fail too (base rc=1), and its diff also covers my long lines (not reformatted, to keep the diff small).
- **not_run:** configs sweep and `test_config_key_effect` (no `configs/` file changed; no test named `test_config_key_effect` exists in the repository); digest-pin suites `test_evidence_hash_scopes`/`test_json_depth` (absent); Linux run of the no-op (covered by a double on `windows_host`; CI covers ubuntu); live agy turn (out of scope; the attributable rerun is the PM's).
- **Rule breach to report:** the scratch cleanup `Remove-Item -Recurse` ran over `.tmp/agydeny-acl` after counting 67 reparse points in it (pytest basetemp links and test junctions); my command did not make the removal conditional on that count. The junction targets the tests create are all under each test's `tmp_path`, inside the deleted tree; the main `.venv` is intact and `git status` shows no tracked deletion. Lesson candidate: remove pytest basetemps with a link-safe remover, never `Remove-Item -Recurse` in PS 5.1.
- **Risks:** a host killed mid-turn leaves the grant (the turn's `acl.json` holds the before SDDL); propagation runs through the whole worktree and fails loudly on a child the host cannot write (such as a folder created by the Codex sandbox account, N209); while granted the inherited ACE also reaches `.secrets` and the write-protected names; reads stay barred by the deny rows, and `manifest_drift` reports writes (see the deviation above); `.gemini` (agy's own credentials) is deliberately not listed (a deny might break agy's auth; unmeasured).

### Configuration audit (build turn)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Extra read-protected locations | `agy.read_protected_paths` | `validate_read_protected_paths` (list; `@user_profile/<plain parts>`; no dup) | `agy_profiles.json` (16 entries) | `test_override_renders_rows_for_sessions_and_probes`; `test_bad_entries_refused` (15 cases), `test_missing_keys_refused` | configurable |
| User-profile expansion | `USER_PROFILE_ENV` (`USERPROFILE`/`HOME`) | `user_profile_root` (set, absolute, existing folder) and `read_protected_paths` (never above root or workspace) | the env of the host | `home` fixture override; `test_unresolvable_user_profile_refused`, `test_entry_containing_the_workspace_refused` | protocol-bound |
| Capability SID and enablement | `agy.command_acl_grant` (null or `{capability_sid}`) | `validate_command_acl_grant` (`CAPABILITY_SID`, S-1-15-3 only) | measured SID | `test_acl_grant_override_and_null`; `test_acl_grant_refusals` (10 cases), `test_missing_keys_refused` | configurable (prefix rule safety-bound) |
| Grant only for command roles on a managed worktree | role `run_command.prefixes`, `managed_worktree` | `grant_turn_acl` gate | agy-retest prefixes | `test_no_grant_without_profile_and_command`; `test_refusals_change_nothing` | safety-bound |
| ACE form `(OI)(CI)(M)` | `GRANT_ACE_FLAGS`, `GRANT_ACCESS_MASK` | real `icacls` output in the Windows test | n/a | `test_real_dacl_grant_and_restore_on_scratch`; mutant `mask` killed | protocol-bound |
| Exact restore and compare; Linux no-op | `restore_turn_acl`, `windows_host` | identity check, one-ACE removal, SDDL equality | `acl.json` record | `test_grant_then_restore_keeps_the_sids_own_ace`, `test_partial_grant_is_still_restored`, `test_changed_acl_fails_loudly`, `test_missing_grant_at_the_end_is_a_problem`, `test_replaced_workspace_is_never_touched`, `test_non_windows_is_a_noop_that_says_so`, `test_a_command_turn_grants_and_restores_on_every_outcome` | safety-bound |
| Win32 constants (`SE_FILE_OBJECT`, `*_SECURITY_INFORMATION`, `INHERITED_ACE`, `MAXDWORD`, ...) | source | n/a | n/a | real Windows test | protocol-bound |
| `ACL_RECORD` name | source | n/a | n/a | tests read it | artifact-bound |
| `HARMLESS_SID`, `OTHER_SID` | test file | n/a | n/a | n/a | test-only |

## Handoff (build turn)

- **Current status:** built and tested; ready for review (high-risk: ACL lifecycle, two reviewers per section 13).
- **What was already done:** both mechanisms, the profile values, 49 new tests, all agy and importing suites, 10 mutants, a real scratch DACL proof; scratch removed.
- **What the next agent must do:** review the deviation (`.secrets` reached by the inherited grant, PM decision pending), the `.gemini` omission and the cleanup breach; the PM's attributable live rerun of P1/P2 with a worker turn; update `docs/`/`STATUS.md` at acceptance.
- **What must not be repeated:** no `icacls /restore` or SID-wide `/remove`; no `.secrets` refusal in the grant (it blocks every builder turn); no `Remove-Item -Recurse` over a basetemp.

## Round 2 (review 1 FAIL: P2, P3, P3)

- **Root cause (S31):** the grant had no durable owner record, so a grant a killed host left looked like a foreign, pre-existing ACE and was accepted silently.
- **Class audit (turn-scoped state that outlives the process):** ACL grant: fixed here (write-ahead record + recovery). Hook file `.gemini/...` and brief folder in the workspace: created with `O_EXCL` / `mkdir(exist_ok=False)`, so a leftover makes the next turn fail loudly (no silent reuse), but nothing recovers it (Noticed, not done). Test slot: `test_slot` lock released by `release_turn_slot` in the `finally`; a killed host's lock is the limiter's own stale-holder handling (not changed). agy processes: the drain ledger (`DrainLedger`, `cli_worker drain-clear`) already covers killed hosts. Turn state under `.tmp/cli-jobs/<name>/`: evidence, not live state.
- **Fix P2:** `agy.acl_record_dir` (new key, `validate_check_dir`; profile `.tmp/pm-state/agy-acl`). `grant_turn_acl` writes `<dir>/<worktree>.acl.json` durably (`write_durable`) before the DACL changes: worktree, identity, SID, exact ACE (`ACE_FORM`), before SDDL. `recover_turn_acl` runs at every grant and through the new PM command `cli_worker.py acl-recover --workspace <wt>`: with a record it removes one ACE equal to the recorded form and requires the recorded before DACL, then drops the record. It refuses and keeps the record when the worktree was replaced, the record is malformed or the DACL differs, and drops the record of a deleted worktree. An ACE equal to the grant without a record refuses the turn. A successful restore deletes the record; any problem keeps it.
- **Fix P3 (restore):** catches `Exception`; the entry is popped first and the turn record is written in a `finally`.
- **Fix P3 (slot):** `grant_turn_acl` now runs after `take_command_slot`/`holder.start()`, right before `build_command`, still inside the `try`.
- **Order deviation:** I wrote the red tests before the fix but did not run them red. The red evidence is the mutants below, which restore the round-1 behaviour (`no-recovery`, `accept-equal-ace`, `narrow-catch`), and the source test of the grant position, which fails on the round-1 order.
- **Checks (each once, through `test_slot.py`, basetemp under `.tmp/agydeny-r2/`):** `test_agy_deny.py` 56 passed, including the real Windows proof with `crash` true and false. Crash case: grant, then no restore, then a second turn recovers to the recorded before DACL, grants again and restores; the folder and child SDDL equal the before state, `(S,X)` is kept and the record is deleted. All `test_agy_*.py`: 938 passed, 6 skipped. The other 19 importing files: 2242 passed, 6 skipped, 1 failed, the same environment-dependent `test_hook_robustness` BOM test (the live worktree name `kwhold`). Mutants: 6/6 killed (no-recovery, accept-equal-ace, no-write-ahead, keep-record, narrow-catch, no-recovery-compare). `ruff check` on the 4 files: `All checks passed!`. `ruff format --check`: `cli_worker.py`, `test_agy_deny.py`, `test_cli_worker_agy.py` formatted (the two format-only rewrites came after the test runs); `agy_backend.py` still "would be reformatted" (it fails at HEAD too).
- **Cleanup:** scratch removed by a link-safe script (49 links unlinked first, then 17,667 plain files; no `Remove-Item -Recurse`).
- **Audit rows added:** `agy.acl_record_dir`: validated by `validate_check_dir`; profile `.tmp/pm-state/agy-acl`; override and refusal tests `test_acl_record_dir_override_and_refusals` (6 refusals) and `test_missing_keys_refused`; class configurable. `ACE_FORM`, the record name `<worktree>.acl.json`: artifact-bound. Recovery behaviour: tests `test_a_crashed_turn_is_recovered_by_the_next_turn`, `test_recovery_refuses_when_the_dacl_differs_from_the_record`, `test_pm_recovery_of_a_deleted_worktree_drops_the_record`, `test_equal_ace_without_our_record_refuses_the_turn`, `test_record_is_written_ahead_of_the_grant_and_removed_after`, `test_restore_never_raises_and_always_pops`; class safety-bound.
- **not_run:** the `acl-recover` CLI was not started as a process (only its backend function is tested), and the live agy rerun (out of scope).
- **Four labels:** Current status: round 2 fixed, ready for the delta re-review. Already done: the whole list above. Next agent: re-review the delta (write-ahead record, recovery, CLI, grant position). Must not repeat: no silent acceptance of an equal ACE, and no `Remove-Item -Recurse` over a tree that holds links.

## Round 3 (review 2 FAIL: P1, P2, three P3)

- **Root cause (S31):** the recovery path trusted inputs that the grant path validates (workspace scope and links, record file, record fields, host OS).
- **Entry-point audit before the edit** (Y = checked, N = missing; "n/a" = input not taken from outside):

| Check | grant (turn start) | restore (`finish_turn`) | recover at turn start | `acl-recover` CLI |
|---|---|---|---|---|
| Windows host | Y | via grant (entry exists only on Windows) | N (called from grant only after the check, but not inside) | N |
| Workspace direct child of `<main>/.tmp/worktrees` | Y (`managed_worktree`) | via grant | N | N |
| No link component, path not resolved | Y (`refuse_link_components` in `managed_worktree`) | identity check | N | N (`.resolve()` follows links) |
| Workspace identity | Y (vs `prepared`) | Y (vs entry) | Y (vs record) but after reading the record | same as recover |
| Record file plain, single-link, no linked component | n/a (writes) | n/a (unlinks own path) | N | N |
| Record field types, `CAPABILITY_SID`, `ACE_FORM` | n/a (cfg validated) | n/a (in-memory entry) | partial (keys, ACE only) | partial |
| Recovery when the grant is disabled | N (returns before recovery) | n/a | n/a | Y |
| Runner frees memory on every raise | `WinDacl`: `sd` leaks when `_sid` raises | same | same | same |

- **Fix design:** one shared validator `acl_scope(root, ws)`: Windows host, absolute un-resolved path, direct child of `<main>/.tmp/worktrees`, no link component, `managed_worktree` when it exists. Every DACL path calls it: grant, recover (turn start and CLI); restore relies on the grant's call plus its own identity check. `read_acl_record(path, ws)` checks: no link component, plain single-link file, exact key set and types, `CAPABILITY_SID`, `ACE_FORM`, workspace equal to `ws`.
- **Done:** `acl_scope` is called by `grant_turn_acl` (replacing `managed_worktree` + the main-checkout check) and as the first step of `recover_turn_acl` (turn start, disabled-grant path, CLI). `read_acl_record` runs before any record field is used, and every refusal keeps the record. `acl-recover` passes `Path(os.path.abspath(...))` (never resolved). P3s: `preflight` `owned` includes `acl_record_dir`; `WinDacl._held` frees the descriptor and the SID on every raise; `grant_turn_acl` recovers a leftover record on a `.tmp/worktrees` child even when no grant is wanted (null grant or no prefixes). All three are fixed.
- **New finding (experiment, real DACL):** `SetNamedSecurityInfoW` sets the `AI` control flag on a folder whose DACL lacked it (`D:(...)` became `D:AI(...)` after grant and removal, ACEs identical). Exact SDDL equality would refuse every later turn on such a folder. `dacl_equal` compares the ACE list and the `P` flag exactly and ignores only `AI` (bookkeeping, not an access right); `test_dacl_equal_ignores_only_the_auto_inherited_flag`. Deviation from "SDDL byte-equal", PM decision pending user review.
- **Order deviation:** the round-3 tests were written after the fix, so they were not run red first. The red evidence is the mutants, each restoring one round-2 gap.
- **Checks (each once through `test_slot.py`, basetemp under `.tmp/agydeny-r3/`):** `test_agy_deny.py` 71 passed. That covers `acl-recover` through `cli_worker.main()`: it recovers a leftover grant and refuses another folder, two non-capability SIDs, five malformed fields, a replaced worktree, a junction, the main checkout, a loose folder, a hard-linked record and a non-Windows host. It also includes the real Windows CLI recovery after a crash. All `test_agy_*.py`: 953 passed, 6 skipped. The other 19 importing files: 2242 passed, 6 skipped, 1 failed: the same environment-dependent `test_hook_robustness` BOM test. Mutants, with an unmutated control run: 5/6 killed (no-scope, no-plain-file, no-sid-check, no-host-check, no-disabled-recovery). `no-link-check` survived as an equivalent mutant: `managed_worktree` repeats `refuse_link_components` on an existing workspace, and a missing one has nothing to follow. Every scratch copy, the control included, showed one copy-only collection ERROR on `test_dacl_equal_ignores_only_the_auto_inherited_flag`; in place that test passes. Kills were counted from FAILED lines only. `ruff check`: `All checks passed!`. `ruff format --check`: `agy_backend.py` still "would be reformatted" (as at HEAD); the other three are formatted (the `test_agy_deny.py` rewrite was format-only, after the runs).
- **Cleanup:** link-safe script (55 links unlinked first, 20,756 files), then the two helper files removed.
- **Audit rows added:** `acl_scope` and `read_acl_record` (safety-bound; tests above); `ACL_RECORD_KEYS` (artifact-bound); `dacl_equal` (protocol-bound, the experiment above); `acl_record_dir` in `preflight` owned paths (configurable, `test_preflight_refuses_a_workspace_holding_the_acl_record_dir`).
- **not_run:** the live agy rerun (out of scope).
- **Four labels:** Current status: round 3 fixed, ready for the delta re-review. Already done: the whole list above. Next agent: review the delta, the `AI` normalization and the equivalent mutant. Must not repeat: no recovery path without `acl_scope` and `read_acl_record`; no `.resolve()` on a workspace before the identity check.

## Completion report (previous Codex turn, superseded)

- **Work completed:** Research, restore pre-mortem and a real scratch ACL experiment; no runtime implementation.
- **Result and evidence:** Windows `icacls /?` documented save/restore DACLs, additive grant, and remove-all-SID behavior. The scratch save and grant succeeded; restore failed with the privilege error recorded above. This is an experiment, not proof of correct restoration. The matrix records remain voided leads. The hook denied the runtime edit.
- **Important changes and reasons:** Kept the scratch folder and saved DACL for recovery instead of deleting evidence of the remaining grant. Codex test sandbox configuration is resolved separately in `agy_backend.resolve_test_runner` and `codex_backend.slot_grant`; the OS-side `CodexSandboxUsers` ACE insertion was not located.
- **Problems, risks and remaining work:** The scratch folder may retain the Everyone modify ACE; PM must restore its saved DACL before cleanup. Implementation is blocked by the protected-file hook and the failed real restore. The deny rows, ACL lifecycle, Linux no-op, requested tests, mutation checks, config sweep, digest-pin suites and lint/format are `not_run` or unimplemented. No agy, GPU, network or paid call was made.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| ACL commands | `icacls /?`, current Windows build | Raw | `/save` and `/restore` cover DACLs; `/grant` adds, `/remove` removes all SID occurrences | documented |
| Restore privilege | Scratch experiment under `.tmp/t-agydeny` | Raw command output | Save and grant passed; restore exited 1 with missing privileges | experiment |
| Lifecycle | `cli_worker.py` `_agy_turn`, `agy_backend.py` `finish_turn` | Raw source | Contained launch has a finally cleanup after the drain check | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Protected user-profile paths | Not implemented | not_run | not added | override/refusal not_run | defect |
| Capability SID and command-grant lifecycle | Not implemented | not_run | not added | override/refusal not_run | defect |
| Exact ACL restore and Linux no-op | Not implemented | not_run | not added | scratch restore failed; doubles not_run | defect |

## Handoff

- **Current status:** BLOCKED; implementation incomplete.
- **What was already done:** Approved Step 0 and configuration impact, pre-mortem, lifecycle and `icacls` research, and failed scratch restore experiment are recorded.
- **What the next agent must do:** Restore the scratch DACL from `.tmp/t-agydeny/before.acl` using appropriate privileges, verify equality and clean the scratch. Resolve the protected-file hook restriction, then implement and run all tests and audit rows in the brief.
- **What must not be repeated:** Do not retry a denied action in this session, delete the scratch before its ACL is repaired, trust the voided matrix records, access secrets, run agy, or remove all ACEs for the SID.

## Worker completion

- **Changes:** Recorded research, pre-mortem, experiment, blockers and incomplete audit; no runtime changes.
- **Checks:** `icacls` scratch save and grant succeeded; restore failed with a missing-privileges error. Implementation tests, mutation checks, lint and format checks were not run.
- **Cleanup:** Scratch folder and saved DACL remain under `.tmp/t-agydeny/` for PM recovery; its Everyone modify grant may remain. No background process was started.
- **Remaining:** PM must restore and verify the scratch DACL, resolve the protected-file hook denial, then implement and verify the brief and configuration audit.
