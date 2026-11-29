# T-AGYACLFIX3: first agy-dev turn on a fresh worktree fails "workspace ACL differs after the turn"

Kind: code. R-IDs: R-040; decisions 590, 593, 596, 609, 613. Worktree `aclfix3` (branch at `14ed3dfe`). S46 must-fix: continue after Step 0.

## Step 0

1. **Unknowns and failure modes**
   - The PM reading may be wrong (the refusal may come from another ACE). Check: walk the greedy match of `reset_is_exact` on the measured pair by hand.
   - The rule the brief proposes (multiset match) contradicts existing `test_agy_aclfix.py` cases that encode order
     (`:212`, `:225`, `:233`, `:257`, `:308`, `:403`, `:618`): "existing tests unchanged and green" and the multiset rule cannot both hold.
   - Reorder safety: the reset writes `before` in its own order (`WinDacl.reset` = `SetFileSecurityW`, verbatim, `agy_backend.py:2737-2749`), not the OS's order, so `before`'s order must not let an allow win over a deny.
   - Child inheritance: an inheritable ACE of `before` reaches new children in `before`'s order; the property model checks a child view too.
   - The tool-hash map (`agy_backend.py:168`) covers `agy_backend.py`: any change invalidates the matrix record.
2. **Questions** (none block; PM decision proposals)
   1. Rule narrower than the brief's? Proposed: yes. Canonicalise `before` (stable partition: explicit ACEs, then inherited ACEs, which is the OS's canonical reorder) and keep the existing ordered-subsequence rule against it; when canonicalising changed the order, also require that no allow in `before` precedes a deny. It meets every guarantee of the brief and keeps all existing refusals (explicit reorder, inherited reorder, deny reorder).
   2. The oracle of the existing property test `:618` (written as "ordered subsequence of `before` as is") must follow the new rule; any rule that resets the measured pair breaks it. Proposed: change only that oracle, say so.
3. **Plan**: (a) confirm the root cause; (b) change `reset_is_exact` (and the `settle_dacl` docstring); (c) tests: measured pair, allow-before-deny refusal, extra explicit allow / dropped deny / deny missing from `before` refusals, access-model property test; (d) run the test sets through `test_slot.py`; (e) 3-5 mutants on a scratch copy; (f) report. Finish: all named test files green, mutants killed.

## Steps

1. Root cause confirmed by hand on the measured pair: greedy match `agy_backend.py:2925-2931` (old) matches ACEs 1-2, then `after[3]` `(A;;FA;;;SY)` is explicit and not `before[3]` `(A;OICIIOID;GA;;;BA)`: refused. Changed `reset_is_exact` (canonical `wanted` + `_deny_first`), `settle_dacl` docstring.
2. Tests: new `tests/test_agy_aclfix3.py`; oracle of `test_agy_aclfix.py::test_every_accepted_reset_is_an_ordered_subsequence_lacking_only_inherited_allows` follows the rule. Next: run sets (slot limiter queue: max 1, slot-0 held since 07:37 by another session), then mutants via `.tmp/aclfix3/mut/mutplug.py`.
3. Test sets green; mutants 5/5 killed (after fixing the scratch plugin to patch every loaded copy of `agy_backend`). Scratch `.tmp/aclfix3/` removed (0 reparse points).

## Completion report

- **Work completed:** `reset_is_exact` (`tools/agent-workflow/agy_backend.py:2909`) now matches `before` in its canonical order (a stable partition: explicit ACEs, then inherited ones). A `before` that is not already canonical must also pass the new `_deny_first` check: no allow ahead of a deny, and only plain allow or deny types. The `settle_dacl` docstring is updated.
- **Root cause (confirmed from source and the measured pair):** the old greedy match (old `:2925-2931`) matched ACEs 1-2, then met explicit `(A;;FA;;;SY)` while it wanted `(A;OICIIOID;GA;;;BA)`. That ACE is neither an inherited allow nor a twin-redundant deny, so the reset was refused, `dacl_equal` failed and the caller at `:3081` reported "differs".
- **Rule and why it is safe:** writing `before` grants no more than `after`.
  - The canonical `before` is an ordered subsequence of `after`, and every dropped ACE is an inherited allow (dropping an allow only removes grants) or an inherited deny whose explicit twin comes earlier (dropping it changes nothing). That is the existing proof.
  - A deny-first `before` grants exactly its allows minus its denies. That is the least any ordering of the same ACEs can grant, so it is at most what the canonical order grants.
  - Child view: inheritable ACEs keep the same argument (a twin has the same `OI`/`CI`/`IO` flags).
- **Why narrower than the brief's multiset rule:** it meets the brief's four guarantees. It also keeps the existing refusals the multiset rule would drop: explicit reorder, inherited reorder, deny/allow swap, the T12 explicit reorder (`test_agy_aclfix.py:212`, `:225`, `:233`, `:257`, `:308`, `:403`).
  - Difference: a `before` that is already canonical with an allow ahead of a deny is still accepted as before (the existing property `:303` requires it). Only a `before` that needs the reorder must be deny-first.
- **Deviation:** the oracle of `test_agy_aclfix.py::test_every_accepted_reset_is_an_ordered_subsequence_lacking_only_inherited_allows` changed. Any rule that resets the measured pair breaks it, because it is two-way "ordered subsequence of `before` as is". The other existing tests are unchanged.

### Checks
- `test_slot.py -- python -m pytest -p no:cacheprovider -q -n 2` on `test_agy_aclfix3.py test_agy_aclfix.py test_agy_deny.py test_agy_bootstrap.py test_agy_review1.py`: **227 passed, 1 skipped in 29.92s**. Only `test_agy_aclfix.py` and `test_agy_aclfix3.py` name `reset_is_exact`/`settle_dacl`; there is no other `test_agy_deny*.py` file.
- `ruff check` (3 files): `All checks passed!`; `ruff format --check`: `3 files already formatted`.
- New tests (`tests/test_agy_aclfix3.py`):
  - The measured pair (SID sanitized) resets and ends `dacl_equal`.
  - The same shape resets through `restore_turn_acl` with the `LegacyDacl` double.
  - 8 refusals: a non-canonical `before` with an allow ahead of the deny (x2), an extra explicit allow, a dropped explicit deny, an inherited deny with no twin, a deny missing from `before`, an explicit reorder, and a non-allow/deny type in a reordered `before`.
  - Hypothesis (`ci` profile) property on an access-check model of the six-field strings, for 7 trustee tokens, the object view and the child view: no accepted `before` grants a bit that `after` lacks.
- Mutants (scratch plugin that redefines the functions in memory; the source file was never written): M1 deny-first check removed, M2 no canonicalisation, M3 `allow_seen` dropped, M4 other ACE types accepted, M5 inherited-first partition: **5/5 killed**.
- Matrix record: `agy_backend.py` is in the tool-hash map (`agy_backend.py:168`, `tool_hashes` `:1257`), so this change invalidates `.tmp/pm-state/agy-matrix.json` (not touched).
- `not_run`: `test_real_*` Win32 tests ran inside `test_agy_aclfix.py` (the one skip is unrelated to this change: the reason was not inspected). No live folder ACL, as the brief requires.

### Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Reset acceptance rule (canonical order, deny-first) | None: no config key | n/a | n/a | refusal tests in `test_agy_aclfix3.py` | safety-bound (ACL access invariant) |
| `SDDL_ALLOW_TYPES`/`SDDL_DENY_TYPES` (reused) | None | n/a | n/a | M4 refusal test | protocol-bound (SDDL ACE types) |

### Research evidence
| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Does the reset write verbatim (no OS reorder)? | `agy_backend.py:2737-2749` (`WinDacl.reset`, `SetFileSecurityW`); `test_real_reset_writes_the_sddl_verbatim_and_touches_no_child` | raw | verbatim, children untouched | source-verified + experiment (existing test) |
| Access-check order: first ACE that decides a bit wins | existing N222 note / module docstrings | summary | modelled in the property test | assumption (model) |
| Re-inherit lists explicit, then inherited | measured pair in the brief | raw | explicit first, then inherited | experiment |

## Handoff
- **Current status:** done; uncommitted in worktree `aclfix3`.
- **What was already done:** fix, tests, mutants, lint, scratch cleanup.
- **What the next agent must do:** PM review and commit; rerun the live agy matrix (record invalidated by the tool hash).
- **What must not be repeated:** the multiset rule (it drops existing refusals); patching `sys.modules` only in mutant plugins (each test module loads its own `agy_backend` copy).

## Review 1

Reviewer: security review 1 of 2 (fresh agent, read-only; no live ACL touched). Verdict: **PASS** (0 P0-P2; 4 P3 limits).

**Pre-mortem answer.** The reset writes `before` verbatim, so the final DACL is `before`, never a union. The only way to end with an extra right is to write a `before` that grants a bit `after` lacks. The rule rules that out:
1. `canonical(before)` is `after` minus inherited allows and twin-redundant inherited denies, so it grants at most `after` (dropping an allow only lowers grants; a dropped deny has an earlier explicit twin that denies the same bits).
2. A `before` that differs from its canonical order must be deny-first, and a deny-first list grants exactly allows minus denies, the least any order of the same ACEs grants, so `before <= canonical(before) <= after`.
3. An already-canonical `before` is its own subsequence (the unchanged old proof).
An explicit-vs-inherited swap that puts an inherited deny ahead of an explicit allow makes the written DACL stricter than `after`, never looser.

**Step 1 attempts (all refused or harmless):**
- allow moved ahead of a deny: refused by `_deny_first` when non-canonical; when already canonical it is a subsequence of `after` (unchanged old rule).
- inherited deny dropped: needs an earlier matched explicit twin (same type, flags minus `ID`, rights, objects, trustee), else refused; an explicit deny can never be dropped.
- inheritance flags (OI/CI/IO/NP) changed: the ACE string differs, so no match, and `before` keeps an unmatched wanted ACE: False.
- generic right (GA) vs specific: equality is textual and the argument is order-based, so it holds under any per-ACE mask mapping (my probe maps GA to FA, GR to read).
- object ACE (OA/OD): handled as plain types; the bound holds per (trustee, bit, object type). Callback, conditional and resource-attribute ACEs (XA/ZA/XD/RA) split on `(` into a 7-field or `)`-bearing fragment and are refused by `_ace_fields`; `S:` sections likewise.
- duplicate ACEs: greedy match is exact; my probe universe had duplicates.
- empty `before` (`D:` / `D:P`): accepted only when every `after` ACE is an inherited allow (writes an empty DACL, grants nothing); any explicit ACE in `after` is refused.
- the grant ACE left in `after` (explicit, not in `before`): refused.

**Step 2, property model.** Faithful for the deny-first first-match walk, object view (`IO` skipped), child view (`OI`/`CI` only), 7 trustee tokens, partial mask overlap. Gaps (none exploitable): no `NP`; no generic-to-specific mapping; no object-type ACEs; no CREATOR OWNER substitution; no OWNER RIGHTS (P3-1); no AppContainer two-pass check (an intersection of two first-match passes, so per-pass bounds cover it); `before` is a permutation of a sub-multiset of `after` plus at most 2 random ACEs, so most draws are refused and the accepted reordered share is small (not asserted).
My probe (independent model: GA mapped to FA, GR to read, NP, 9 ACE kinds, `after` up to 4 ACEs, every ordered selection of `after`'s ACEs as `before`, object and child views, 3 token sets): **26,546 accepted pairs, 13,582 of them reordered, 0 escapes** (scratch `.tmp/r1/probe.py`, run through the slot, removed).

**`test_agy_aclfix.py` oracle change:** justified, not weaker. The old two-way oracle (`before` an ordered subsequence of `after` as is) cannot hold for the measured pair under any rule that fixes it. The new oracle stays two-way and brute-force (`_is_ordered_subsequence_lacking_only_removable`), and equals the old one whenever `before` is already canonical; it differs only for a non-canonical `before` (canonical match plus the deny-first condition). Residual: the deny-first condition is written like the code (a mirror); `test_agy_aclfix3.py` supplies the independent access model.

**Step 3 run:** `test_slot.py -- python -m pytest -q -p no:cacheprovider -n 2 --basetemp .tmp/r` on `test_agy_aclfix3.py test_agy_aclfix.py`: **84 passed in 3.16s** (0 skipped here). Own mutants: none beyond the probe (implementer's 5/5 accepted, not rerun).

**Limits (P3, decision 613; no fix round):**
- P3-1 `agy_backend.py:2877`: dropping an inherited allow for trustee `OW` (OWNER RIGHTS) restores the owner's implicit READ_CONTROL/WRITE_DAC, which a bit model does not capture. Pair: `before=D:`, `after=D:AI(A;ID;0x1;;;OW)`. Pre-existing (the old rule dropped inherited allows too); affects only the folder owner (the user), not the worker (the grant is Modify, no WRITE_DAC). Impact: none measured.
- P3-2 `agy_backend.py:2927-2930`: a non-canonical `before` is now refused when `after` keeps `before`'s own non-canonical order and differs by a droppable ACE (the old rule accepted it). The observed re-inherit order is explicit-first, so this is fail-closed (a loud turn failure), no access gained.
- P3-3 `WinDacl.reset` (`agy_backend.py:2748`) writing an inherited-before-explicit order verbatim has no live test (`test_real_*` use `LEGACY_BEFORE`/`LEGACY_INTERLEAVED`): `not_run`, live ACL work was forbidden here. If the OS reordered on write, the caller reports "differs" and keeps the record (fail-closed), but for a deny-first `before` with an explicit allow behind an inherited deny the stored result would be the looser canonical order. Suggest one live scratch test at acceptance.
- P3-4 the aclfix3 property does not assert its accepted-and-reordered share (no `assume`/counter); the exhaustive probe covers it once.

Cleanup: `.tmp/r` and `.tmp/r1` removed after this write.

## Review 2 (agy `gemini-4-neon-high`, `agy-review`; recorded by the PM because `agy_guard` denied the reviewer's `edit_file` and `run_command`)

- **Verdict PASS, 0 P0-P2, 5 P3 Limits (decision 613, no fix round).** Pre-mortem: `settle_dacl` writes `before` verbatim only when `reset_is_exact` holds and then `dacl_equal(before, actual_after)` must hold; no explicit ACE is ever droppable, so a leftover explicit worker grant is always refused; a non-canonical `before` must pass `_deny_first`, so it grants allows minus denies, the least any order of the same ACEs grants. All seven adversarial cases refused or harmless (allow ahead of deny, dropped inherited deny without explicit twin, changed OI/CI/IO/NP, generic vs mapped rights, object and conditional ACEs, duplicates, empty `before`). The `test_agy_aclfix.py` oracle change is justified, not weaker.
- P3 limits: (1) `OW` inherited allow drop (same as Review 1 P3-1, pre-existing); (2) the narrow non-canonical refusal (Review 1 P3-2, fail-closed); (3) no live `WinDacl.reset` test of an interleaved `before` (Review 1 P3-3); (4) the property model merges the child-file (OI) and child-directory (CI) views, has no generic mapping and does not assert the reordered share; (5) the oracle allow tuple omits `ZA` (unreachable under `_pool`).
- Checks: its pytest and probes `not_run` (guard); evidence relied on: implementer 227 passed, 1 skipped, mutants 5/5; Review 1 slot run 84 passed and its 26,546-pair probe with 0 escapes.
- Agreement with Review 1: same verdict and P3-1 to P3-4; adds the OI/CI conflation and the `ZA` tuple. Noticed, not done: `WinDacl._write` (`agy_backend.py:2691`) inserts the temporary grant before trailing explicit ACEs on an interleaved `before` (harmless after OS canonicalization).
- PM acceptance: two reviewers of different families PASS; merged. The agy matrix record must be rerun because `agy_backend.py` is in the tool-hash map.
