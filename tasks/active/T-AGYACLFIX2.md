# T-AGYACLFIX2: the per-turn ACL reset never grants access the folder lacks

## Task brief

- **Task name:** T-AGYACLFIX2 (R-040; decisions 588, 590, 593, 605)
- **Responsible role:** developer (Claude Sonnet 5.5); host effort not set by me
- **Current status:** in progress
- **Expected output:** goal: `settle_dacl` (restore and recovery) never writes back a before DACL holding an allow ACE the post-removal
  DACL lacks; identity re-checked right before `reset`; five reviewer P3s closed. Done check: red-first tests pass through
  `test_slot.py`, ruff/mypy clean, 3-6 mutants killed. Scope: `tools/agent-workflow/agy_backend.py`,
  `tools/agent-workflow/tests/test_agy_aclfix.py`, N222 and its index row, this file. No agy turn, no live ACL change outside
  worktree `.tmp/` scratch, no GPU/network, no Git write.
- **Constraints:** PM decision pending user review: the scope is the reviewers' fix list (decision 78).
- **What must not be repeated:** the T-AGYACLFIX probes; the live matrix.
- **Ignored evidence paths:** None (no review brief).

### Step 0

1. **Unknowns / failure modes:** (a) an accepted rule that refuses the live T12 shape (five extra `ID` ACEs in `after`, none
   missing) must not happen; (b) N222 claim 4 says stale `ID` ACEs are dropped by the OS write: a before `ID` allow ACE the parent
   no longer grants is then absent from `after` and the new rule refuses (fail closed, both SDDLs reported); (c) `restore_turn_acl`
   must never raise `SystemExit` (it catches `Exception`), so the identity guard raises an ordinary exception that recovery converts
   to `refuse`; (d) ACE type parsing: only `D`, `OD`, `XD` are deny; any other or unparsable ACE counts as allow (fail closed).
2. **Questions:** none blocking. Proposed answer for (b): fail closed, documented in N222.
3. **Plan:** class audit; red tests (findings 1, 2, T12 shape, property); fix `agy_backend.py`; N222 + index; lint/mypy; test sets
   through `test_slot.py`; mutants on a scratch copy. Finish line: the Done check above.

### Research required before code

None new: re-uses N222 (claims 1-8) and the T-AGYACLFIX task file; the change is project-owned ACE-string logic. The class audit below
is the research.

### Configuration impact

None: no operational value, config key or profile field changes. Retained literals in the changed path: the SDDL deny type tokens
`D`/`OD`/`XD` (protocol-bound, SDDL grammar) and the `ID` flag token (protocol-bound, already present).

## Class audit (S31): every place a DACL is written from recorded data

| Writer | Data source | Can it widen access? | Action |
|---|---|---|---|
| `WinDacl.grant` | live DACL re-written + one fixed `ACE_FORM` ACE for the record SID (`CAPABILITY_SID`-validated) | yes, by design: the turn grant (decision 593); undone by remove | none |
| `WinDacl.remove` | live DACL minus one ACE equal to the grant ACE | no (the OS re-inheritance adds the parent's real ACEs, not recorded data) | none |
| `WinDacl.reset` via `settle_dacl` in `restore_turn_acl` | `entry["before"]` (in memory, read from the live DACL at grant) | only through `ID` ACEs added back | guard (fix 1, 2) |
| `WinDacl.reset` via `settle_dacl` in `recover_turn_acl` | `before` read from the record file (untrusted bytes: `D:` prefix only checked) | yes: any extra allow ACE with `ID` passed `reinherited_only` | guard (fix 1, 2) |
| `reset` in tests | test-owned SDDL | n/a | none |

One choke point (`settle_dacl`) serves both callers, so the guard and the identity check live there.

## Steps

- Step 1: task file, class audit written.
- Step 2: 14 red tests written first (TypeError/no refusal before the fix); fix in `settle_dacl` (+ `reset_widens`, `DaclRace`); both
  callers pass the recorded identity; recovery converts `DaclRace` to `refuse`.
- Step 3: the real-Win32 tests needed new forms: stale inherit-only `ID` ACEs the scratch parent does not produce are dropped by the
  OS write and are now (correctly) refused; forms now harvest the parent's real `ID` ACEs via `icacls /inheritance:e` on the scratch
  folder, minus the last one (the measured defect); added `test_real_stale_inherited_allow_is_refused_and_the_record_kept`.
- Step 4: N222 (claim 7 Source/Class, guard section, accepted parent-deny behaviour) and index row updated.

## Result

- `test_agy_aclfix.py`: 39 passed. Importer set (`test_no_window`, `test_agy_probe`, `test_agy_review1`, `test_cli_worker_agy`,
  `test_agy_build2`, `test_agy_build5`, `test_agy_deny`, `test_agy_aclfix`): 409 passed, `-n 2`, via `test_slot.py`.
- `ruff check`: All checks passed; `ruff format --check`: 2 files already formatted; mypy: 8 errors, identical to the unchanged
  `HEAD` copy (ctypes pointer typing at 2608-2638 and `_plain_entry` line 2802), none in changed lines.
- Mutants (scratch copy, `-x` on `test_agy_aclfix.py`): drop widen guard, empty deny set, identity `==`, present inverted, recovery
  catch of `DaclRace` removed, deny test inverted: 6/6 killed.
- `not_run`: tests outside the importer set; configs sweep and `test_config_key_effect` (no config key); live agy turn.
- Noticed, not done: path-based writes keep a check-then-write window after the identity re-check (documented in N222).

## Fix round 1 (review P3-1, P3-2: the reset rule is an exact ordered subsequence check)

**Step 0 (review fix list accepted by the PM):** (1) P3-1: `reset_widens` checked that each `before` allow exists somewhere in
`after`, `reinherited_only` only the order of explicit ACEs, so an inherited allow moved ahead of an explicit deny (or an
inherited deny and allow swapped) was accepted; (2) P3-2: a `before` omitting an `ID` deny the folder holds was accepted.
Plan: one rule `reset_is_exact` replaces both; N222 reworded; tests red-first on restore and recovery; importer set; mutants.
Unknown to check: does the live T12 shape still reset (result below: only partly).

- **Rule** (`agy_backend.py` `reset_is_exact`, called by `settle_dacl`): headers equal after `dacl_equal`'s normalisation (`AI`
  ignored) and `before`'s ACE list == `after`'s ACE list minus inherited (`ID`) allow ACEs (`A`, `OA`, `XA`, `ZA`), same order;
  a non-six-field ACE refuses. Greedy match (exact). `reinherited_only`, `reset_widens`, `SDDL_DENY_TYPES` removed.
- **T12 ACE types** (`mxt12.after.sddl.txt` vs `mxt12.acl...json` `before`): the five extras are 4 inherited ALLOWs
  (`A;ID` `BA`, `SY`, `AU` 0x1301bf, `BU` 0x1200a9) and 1 inherited DENY (`D;OICIID;FA` for the parent's deny SID, which `before`
  holds only as the explicit `D;OICI;FA`). The exact rule therefore REFUSES the live T12 shape (the deny is not removable); the
  allows-only form still resets. The archived `after` also has the explicit ACEs in another order than `before`. **PM decision
  pending user review:** I kept the brief's strict rule (fail closed, record kept); a narrower rule that drops an extra `ID` deny only when
  `before` holds the same deny as an explicit ACE would still reset T12 but was not adopted. Stale inherited allow: still refused.
- **Tests** (`test_agy_aclfix.py`): red-first cases for reorder, swapped inherited deny/allow, dropped `ID` deny and a
  parent-gained deny on restore and recovery (the old rules accepted all of them); the rule tables (`test_reset_exact_rule`,
  `_review_cases`, `_extras`); the property is two-way against a brute-force subsequence oracle. Changed existing tests:
  the double's `RE_INHERITED` is allows only (its inherited deny is now refused; `PARENT_DENY` + `re_inherited` param cover it);
  three `test_reinherited_only_rule` rows flipped to False (inherited reorder, stale inherited allow dropped from `after`, and
  the new deny row); `..._property` now appends inherited allows after the unchanged inherited ACEs; the old widens table and
  property were replaced; `test_the_t12_shape_still_resets` split into the allow-shape reset and the deny-shape refusal.

## Fix round 2 (PM ruling, pending user review: adopt the explicit-twin rule so the T12 shape resets)

Step 0 (accepted): probe the explicit-order difference first, then add the twin rule, red-first tests, N222 claim 9.

- **Probe** (scratch `.tmp/aclfix2c/probe.py`, real Win32, `WinDacl.reset/grant/remove` as the turn does; removed): the explicit ACE
  order is unchanged after grant+remove for four forms (the T12 order, allows-before-deny, canonical, and a plain `os.mkdir`
  folder), and `icacls /remove:g` does not reorder either. So the hypothesis "`SetNamedSecurityInfoW` writes canonical order" is
  NOT supported; the rule keeps refusing any explicit reorder (the brief's "otherwise" branch). A plain `os.mkdir` folder here
  reproduces the T12 shape (explicit copies + four `OICIIOID`; after: five extra `ID` ACEs = the parent's deny + four allows) and
  the new rule resets it (`dacl_equal` False, `reset_is_exact` True). The archived `after` has another explicit order and `O:`/`G:`
  prefixes `WinDacl.sddl` never returns, so it came from another reader/writer (unknown).
- **Rule:** `reset_is_exact` now also drops an inherited `D`/`OD` ACE whose explicit twin (same type, rights, objects, trustee,
  flags apart from `ID`) is an earlier kept ACE (`_twin_key`, `_redundant_inherited_deny`). Order-change effect on access: not
  accepted, so not analysed.
- **Archived pair as a fixture** (`T12_BEFORE`, `T12_AFTER`, copied verbatim, `O:`/`G:` prefix dropped): does NOT reset (explicit
  reorder only); with `before`'s explicit order it resets; without the explicit twin it is refused.
- **Red-first** (scratch `.tmp/aclfix2c/red.py`, no `git stash`; `reinherited_only` copied from `git show 6c0f5fd6`, plus the round-0
  `reset_widens` text): against the base rule 36 tests fail, against the round-0 rule 30 fail, among them the round-1 regressions
  (reorder, swapped inherited deny/allow, dropped `ID` deny, parent deny, on restore and recovery; the review cases; the property).
  Unmodified copy: 72 passed.
- **Baseline error explained:** the one error of the round-1 no-op baseline is a session-teardown `FileNotFoundError` for
  `<worktree>/.tmp/tests/protected_names.py`: `tests/aw_helpers.py:144` resolves `parents[3] / "tests" / "protected_names.py"`, and
  the scratch copy sits two levels deeper than `tools/agent-workflow/tests`, so `parents[3]` is `.tmp`. A copy-location artifact, not a
  code or test defect (round 1's kills were real `FAILED` assertions).
- **Tests:** `test_agy_aclfix.py` 72 passed; importer set (8 files, `-n 2`, `test_slot.py`) 443 passed; ruff check/format clean;
  mypy 8 errors, identical to `HEAD`. Changed existing tests: `PARENT_DENY` now has an explicit twin in `EXPLICIT`, so the rule row
  and the double's parent-deny case flip to "resets"; `FOREIGN_DENY` (no twin) carries the refusals; the round-1 T12 shape test
  is replaced by the archived-pair fixture and `test_restore_and_recovery_reset_a_parent_deny_that_has_an_explicit_twin`.
- **Mutants** on the new lines (scratch copy, `-x`): twin not required, rights ignored, trustee ignored, inherited ACEs counted as
  twins, explicit denies droppable, `ID` kept in the twin flags: 6/6 killed (N4 first survived, killed by the added row
  `D:(D;ID;FA;;;WD)` / duplicate inherited deny).
- `not_run`: tests outside the importer set; configs sweep and `test_config_key_effect` (no config key); any live agy turn; a real
  Win32 restore test of the fresh-folder shape in the suite (the probe is the experiment evidence; its environment dependence made
  an in-suite test unreliable).
- Round 1's "refuses the live T12 shape" statement is superseded by this section.

## Configuration audit

No operational value added. `SDDL_DENY_TYPES` = protocol-bound (SDDL grammar); the `ID` flag token = protocol-bound.
