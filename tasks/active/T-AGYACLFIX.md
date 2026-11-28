# T-AGYACLFIX - the workspace ACL restore leaves extra inherited ACEs

Template: `.agents/policy/AGENT_TASK_TEMPLATE.md`. R-IDs: R-040; decisions 588, 590, 593, 596, 605. Step 0: not applicable
(defect in T-AGYDENY code under its implementation command, decision 596). Trivial: no. Kind: code.

## Task brief

- **Task name:** T-AGYACLFIX. **Role:** developer (Claude Code, Sonnet 5.5; effort not set by me).
- **Goal:** the restore of a turn's workspace DACL leaves the DACL equal to the before DACL by `dacl_equal`, on every
  restore path, or refuses loudly with the exact difference.
- **Done check:** `test_agy_aclfix.py` (red on the old behaviour, mutants M1-M7 killed) and every test importing
  `agy_backend` pass; ruff clean.
- **Scope:** `tools/agent-workflow/agy_backend.py`, its tests, `docs/note/`, this file. ACL changes only on scratch folders under
  this worktree's `.tmp/`. **Out of scope:** `dacl_equal` (not widened), children's DACLs, matrix tooling.
- **Current status:** done, awaiting PM review. **What must not be repeated:** the PM's archived mxt12 record; ACL probes
  on other worktrees.

### Research required before code (answered)

Read `grant_turn_acl` (`agy_backend.py` ~2760), `restore_turn_acl` (~2960), `recover_turn_acl` (~2905), `WinDacl.remove`/`_write`
(~2680-2740), `dacl_api`. Win32 claims with URL and class: `docs/note/N222-win32-dacl-reinheritance-on-restore.md`.

### Configuration impact

None. No user value is added or changed: the fix adds no setting, threshold, path or timeout. Retained literals in the changed
path: Win32 constants `SDDL_REVISION_1`, `DACL_SECURITY_INFORMATION` (protocol-bound, already present); the SDDL tokens
`ID` / `AI` (protocol-bound, SDDL grammar). No profile key changes, so `test_config_key_effect` and the configs sweep are
not applicable.

## Root cause (S31)

1. **One restore path, not two.** A normal turn (`finish_turn` -> `restore_turn_acl`, `agy_backend.py` ~2960) and an
   interrupted or crashed turn (next turn's `grant_turn_acl` -> `recover_turn_acl` ~2905, or `cli_worker acl-recover`)
   both call `WinDacl.remove` -> `_write` -> `SetNamedSecurityInfoW(DACL | UNPROTECTED)` (~2689). The `STATUS_CONTROL_C_EXIT` of
   T12 is not a cause; in T12 the tooling's own restore (`restore_turn_acl`) ran.
2. **The write re-inherits.** `SetNamedSecurityInfoW` with the unprotected flag recomputes the inherited ACEs of a DACL
   that is not auto-inherited (no `AI`, effective inherited ACEs stored without the `ID` flag). Measured on scratch folders
   (`probe1.py`): the `grant` write already adds the five `ID` ACEs, the removal keeps them, `AI` is set, so
   after != before. T1-T11 worktrees already held their inherited ACEs with `ID` (only `AI` missing), so nothing was added;
   mxt12's before DACL lacked them. A fresh folder in this tree has the same legacy form, so it is a state of the workspace,
   not of the interrupt path. Evidence and docs: N222.
3. **Exact restore is possible**, not by `SetNamedSecurityInfoW` (it always re-inherits) but by a verbatim root write
   (`SetFileSecurityW` from the recorded SDDL): measured equal, no `AI`, children untouched.

## Fix

- `WinDacl.reset(path, sddl)` (verbatim DACL write, `agy_backend.py` after `WinDacl.remove`).
- `reinherited_only(before, after)`: same header (ignoring `AI`) and same explicit ACEs in order; only `ID` ACEs differ.
- `settle_dacl(api, ws, before)`: after the removal, when `dacl_equal` is false and `reinherited_only` is true, `reset`, re-read.
  Both `restore_turn_acl` and `recover_turn_acl` call it, then compare with the unchanged `dacl_equal`; any other difference
  (explicit ACE added, removed, reordered, protection changed) is not reset and refuses with both SDDL strings as before.
  `acl.json` of the turn gets `reset: true|false`.

## Steps

- RCA + probes (`.tmp/T-AGYACLFIX/probe1..3.py`, scratch removed): reproduced on a fresh and a flat folder; reset exact.
- Code + tests: `tests/test_agy_aclfix.py` (23 tests: double for both paths, rule table, Hypothesis property, 3 real Windows
  tests on scratch, skipped off Windows). Real-test forms include an `AU` ACE so the scratch stays deletable.

## Completion report

- **Tests (all via `test_slot.py`, `-n 2`, basetemp under `.tmp/T-AGYACLFIX/`, removed):**
  `test_agy_aclfix.py` + `test_agy_deny.py` + `_build2` + `_build5` + `_probe` + `_review1` + `test_cli_worker_agy` +
  `test_no_window`: 393 passed; `test_agy_build`, `_fix2`, `_matrix`: 95 passed. ruff check and format: clean.
- **Red-first:** M1 (`settle_dacl` never resets = the old behaviour) fails 2 tests; the new tests were written against the double
  and the old restore semantics. No separate run on the pre-fix file (not_run; M1 is its equivalent).
- **Mutants (scratch copy, 7):** M1 never reset, M2 explicit differences ignored, M3 header ignored, M4 wrong flag token, M5
  recover skips settle, M6 restore skips settle, M7 returns the pre-reset DACL: all KILLED.
- **Digest pins:** none fixed to `agy_backend.py` found; `MATRIX_FILES` computes its sha256 at run time (nothing to update).
  `test_evidence_hash_scopes`, `test_json_depth` absent.
- **Configuration audit:** no row (no user value added); see Configuration impact.
- **not_run:** a live agy turn (forbidden), full suite (worktree rule), the pre-fix run of the new tests.

### Research evidence

| Claim | Class | Source |
|---|---|---|
| inheritable ACEs propagate on DACL set; inherited ACEs after explicit | documented | N222 claim 1 |
| `SetFileSecurity` obsolete, not inherited by children, needs WRITE_DAC | documented | N222 claim 3 |
| legacy-form DACL re-inherits on `SetNamedSecurityInfoW`; verbatim reset exact | experiment | N222 claims 4-6 |

### Risks and noticed, not done

- `SetFileSecurityW` is documented obsolete; the replacement (`SetSecurityInfo`/`NtSetSecurityDescriptor` on a handle) was not measured.
- Children of the workspace keep re-inherited copies after grant + restore (also before this change; N222 claim 8); not compared, not reset.
- Un-protecting a protected folder via `SetFileSecurityW` rewrote a child (N222 claim 7); `settle_dacl` never does that (header must match).
- mxt12's existing extra ACEs are not touched (PM archived the record).

### Four labels

- **Current status:** implemented and tested, uncommitted in worktree `aclfix`.
- **What was already done:** RCA, fix, tests, mutants, note N222.
- **What the next agent must do:** PM review and commit; decide whether to measure the handle-based replacement for `SetFileSecurityW`.
- **What must not be repeated:** re-running ACL probes on `mxt*` worktrees; widening `dacl_equal`.
